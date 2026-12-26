"""Trade execution: shadow (journal only) and paper (real Alpaca paper
orders, marketable limit only, idempotent client order IDs)."""

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal

from sqlalchemy.orm import Session

from qt.broker.alpaca import AlpacaClient, AlpacaError
from qt.broker.factory import places_orders
from qt.models import AuditLog, Strategy, Trade
from qt.services import notify
from qt.services.engine import Candidate

log = logging.getLogger("qt.execution")

ENTRY_SLIP_PCT = 0.5  # default: buy limit 0.5% through the price = "marketable"
EXIT_SLIP_PCT = 1.0  # default: sell limit 1% through = exits must fill
FILL_POLL_SECONDS = (1, 2, 3)  # ~6s total

# Broker statuses that mean the order is SETTLED: it will never fill again, and
# it can no longer be cancelled. Whatever filled_qty it carries is final.
DEAD_STATUSES = ("canceled", "expired", "rejected")

# How long to keep asking what became of an order after cancelling it. A cancel is
# a request: at the open Alpaca has gone on filling an order for 20 seconds after
# QT gave up on it, and once for 111. An order still undecided after this is
# remembered on its trade and settled by a later tick (settle_pending_orders).
SETTLE_POLL_SECONDS = (0, 1, 2, 3)

# Ticks an order may stay undecided before someone is told.
UNDECIDED_ALERT_AFTER = 10
_undecided_checks: dict[int, int] = {}

# Alpaca will not accept an order worth less than about a dollar. An exit below
# that can NEVER be accepted, so submitting it is not a retry, it is a loop:
# close_trade is called from every 60-second tick for as long as the trade is
# open, and there was no branch that ever stopped. Dust is how a position gets
# there — a part-filled IOC entry, or the crypto fee taken in coin.
MIN_ORDER_NOTIONAL_USD = 1.0

# After this many consecutive failed exits, say so out loud — once. We keep
# retrying (liquidity comes back, and abandoning a real position is worse), but
# a position that cannot be sold is exactly the thing the user must hear about
# rather than find later in a log.
EXIT_ALERT_AFTER_ATTEMPTS = 5

# trade.id -> consecutive failed exit attempts, for the escalating exit chase.
# In-memory: resets on restart (escalation simply restarts from the base buffer).
_exit_attempts: dict[int, int] = {}


def _escalated_exit_pct(base: float, cap: float | None, attempts: int) -> float:
    """The exit marketable buffer for this attempt: start at `base`, widen by one
    base step per prior miss, capped at `cap`. cap<=base means no escalation."""
    base = max(0.0, base)
    cap = max(base, cap if cap is not None else base)
    return min(cap, base + attempts * base)


def _entry_slip_pct(strategy: Strategy) -> float:
    try:
        return float(json.loads(strategy.params).get("entry", {}).get("entry_slippage_pct", ENTRY_SLIP_PCT))
    except Exception:  # noqa: BLE001 — bad/old params: fall back to the default
        return ENTRY_SLIP_PCT


def market_mode(params: dict) -> bool:
    """Whether this strategy opted into MARKET orders + fractional sizing (off by
    default). When on, entries buy a dollar NOTIONAL at market — so a small
    $-per-trade can take a fractional slice of an expensive name — and exits sell
    at market. When off, the default price-protected marketable-limit path runs."""
    try:
        return bool(params.get("execution", {}).get("market_orders", False))
    except Exception:  # noqa: BLE001 — bad/old params: default to the safe path
        return False


def _entry_tif(asset_class: str, is_market: bool) -> str:
    """Time-in-force for an ENTRY order.

    A crypto MARKET entry goes IOC (immediate-or-cancel): take whatever is
    resting on the book right now, and let the venue kill the rest instantly.
    A crypto GTC market order does the opposite — it stays accepted and working
    after we've stopped watching, which is how RENDER/USD sat at "new" for
    minutes while every 60s cycle placed another one. There is nothing to gain
    from a market order that lingers: if it can't be bought at once, we'd rather
    be told so and re-decide on the next candidate.

    Everything else keeps the time-in-force it already had. A crypto marketable
    LIMIT has to be allowed to rest — that's the point of it — so it stays GTC,
    and stocks stay `day`.
    """
    if asset_class != "crypto":
        return "day"
    return "ioc" if is_market else "gtc"


def _round_price(price: float) -> float:
    # US equities disallow sub-penny limits at >=$1; crypto is fine with more.
    return round(price, 2) if price >= 1 else round(price, 6)


def _qty_for(asset_class: str, sizing_usd: float, price: float, fractional: bool = False) -> float:
    if asset_class == "stock" and not fractional:
        return float(int(sizing_usd // price))  # whole shares
    return round(sizing_usd / price, 6)


async def _await_fill(client: AlpacaClient, order_id: str) -> tuple[dict | None, dict | None]:
    """Returns (filled_order, last_seen_order).

    The second element is what the order looked like at the moment we gave up,
    and it has to be captured HERE: the caller's next move is to cancel, which
    overwrites the broker status with "canceled" and destroys the only evidence
    of why the order didn't fill. Resting unfilled, expired, and rejected-after-
    acceptance are three different problems that look identical afterwards."""
    order = None
    for delay in FILL_POLL_SECONDS:
        await asyncio.sleep(delay)
        order = await client.get_order(order_id)
        if order.get("status") == "filled":
            return order, order
        if order.get("status") in DEAD_STATUSES:
            return None, order
    return None, order


def _is_settled(order: dict | None) -> bool:
    """Whether the broker is finished with this order, so `filled_qty` is final."""
    status = (order or {}).get("status")
    return status == "filled" or status in DEAD_STATUSES


async def _cancel_and_settle(client: AlpacaClient, order_id: str) -> dict | None:
    """Cancel an order and return its FINAL state, or None while it has none.

    Reading once, straight after the cancel, is what lost real fills: the order
    still said "pending_new, 0 filled", QT journalled "did not fill", and the shares
    changed hands seconds later. On the sell side it then sold them again."""
    try:
        await client.cancel_order(order_id)
    except AlpacaError:
        pass  # already finished, or not cancellable yet: the reads below decide
    for delay in SETTLE_POLL_SECONDS:
        await asyncio.sleep(delay)
        try:
            order = await client.get_order(order_id)
        except AlpacaError:
            continue
        if _is_settled(order):
            return order
    return None


def sellable_qty(qty: float) -> float:
    """`qty` rounded DOWN to digits that survive the trip to the broker and back.

    Alpaca reports coins to 9 decimals. A float carries only 15 digits for certain,
    so a large balance does not come back as it went in: 8490806.945863125 PEPE is
    printed by Python as 8490806.945863126. QT asked to sell that, one billionth of
    a coin more than it held, and was refused every minute from 2026-08-11 to
    2026-12-26, about 191,000 times, with the stop long since hit.

    What is left behind is worth far less than a cent and reconcile already treats
    it as nothing. Rounding to 12 decimals first removes the float's own noise, so
    a 9 that a division returned as 8.999999999999998 is still sold as 9."""
    exact = Decimal(repr(round(float(qty), 12)))
    whole_digits = max(exact.adjusted() + 1, 0)
    places = max(min(9, 15 - whole_digits), 0)
    return float(exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_DOWN))


def attributable_qty(mine: float, siblings: float, held: float) -> float:
    """How much of a shared broker position this ONE trade may sell.

    The broker reports a single net position per symbol, so `held` is every
    strategy's coins added together. Selling `held` because it is smaller than
    this trade's own quantity — which is what the code did — hands one
    strategy's stop-loss the other strategies' lots.

    MEASURED on AVAX/USD, three strategies holding it at once:
        2026-08-06 14:13  SELL FAILED — insufficient balance for AVAX
                          (requested: 15.055479, available: 0.13952706)
    By then two exits had already taken everything, and the third strategy's
    trade has been open against a position that does not exist ever since.

    PRO RATA when the broker holds less than the open trades claim between them,
    rather than first-come-first-served. Three reasons:
      * Nobody's lot gets taken. First-come lets trade A sell trade B's coins in
        full and leaves B with nothing.
      * A stop-loss still fires. Refusing to sell at all would be "safe" in the
        accounting sense and would strand a falling position, which is the one
        outcome an exit exists to prevent.
      * It is the rule the codebase already uses for the same shape of problem:
        reconcile's fee-in-kind adjustment scales every trade in the group "in
        proportion to its own size".

    With no siblings this returns min(mine, held) — exactly the old behaviour,
    so the single-strategy case is unchanged.

    ONE expression, deliberately. The first version carried an explicit
    `if held < claims else mine` branch for the surplus case, and three separate
    mutations survived because of it: the branch made the `min` unreachable, the
    `min` made the `max` unreachable, and skipping the division hid the fact that
    the zero guard was load-bearing. Removing it makes every remaining piece do
    real work — the `min` caps a surplus, the `max` refuses a negative (a short
    position at the broker), the guard prevents a division by zero.
    """
    claims = mine + siblings
    if claims <= 0:
        return 0.0
    return max(0.0, min(mine, held * (mine / claims)))


def _sibling_open_qty(session: Session, trade: Trade) -> float:
    """What the OTHER open trades on this symbol claim, in the same mode.

    `status == "open"` matches reconcile's own definition of the set that
    divides up a broker position, so the two cannot disagree about who has a
    claim on it."""
    rows = (
        session.query(Trade.qty)
        .filter(
            Trade.mode == trade.mode,
            Trade.symbol == trade.symbol,
            Trade.status == "open",
            Trade.id != trade.id,
        )
        .all()
    )
    return sum(float(q or 0.0) for (q,) in rows)


async def _broker_held_qty(client: AlpacaClient, symbol: str) -> float | None:
    """How much of `symbol` the broker actually holds right now, or None if we
    could not ask (never a guess — the caller must fall back to the journal).

    Needed because for CRYPTO the journal is knowingly a little above the broker.
    Alpaca charges crypto commission IN THE COIN it delivers, so the position that
    lands is ~0.25% smaller than the order's own filled_qty — and filled_qty is
    what open_trade journals. reconcile.adjust_qty_fee_in_kind squares the two,
    but it runs every 15 MINUTES while exits run every 60 SECONDS, so for up to
    fifteen minutes after any crypto entry the exit asks to sell coins the account
    does not have. Alpaca rejects the order, the trade stays open, and the tick
    tries again a minute later: a stop-loss that cannot fire, on a falling coin,
    for a quarter of an hour.
    """
    from qt.services.reconcile import _norm

    try:
        positions = await client.list_positions()
    except Exception as exc:  # noqa: BLE001 — AlpacaError or network; fall back
        log.warning("could not read broker positions before exiting %s: %s", symbol, exc)
        return None
    key = _norm(symbol)
    for pos in positions:
        if _norm(pos.get("symbol", "")) == key:
            try:
                # A SHORT position is negative and holds nothing we could sell.
                # abs() here would have sold a short of 10 into a short of 20.
                return max(0.0, float(pos.get("qty") or 0))
            except (TypeError, ValueError):
                return None
    return 0.0  # the broker holds none of it


async def open_trade(
    session: Session,
    client: AlpacaClient,
    strategy: Strategy,
    version_id: int | None,
    mode: str,
    cand: Candidate,
    reason: str,
    sizing_usd: float | None = None,
) -> Trade | None:
    # `sizing_usd` lets the caller override the strategy's fixed $ per trade — the
    # engine passes the ATR-derived size when ATR sizing is on. None = the fixed
    # strategy.sizing_usd, so existing callers are unaffected.
    from qt.broker.factory import account_tag

    account_id = account_tag(session, mode)  # the account THIS book trades in
    effective_sizing = strategy.sizing_usd if sizing_usd is None else sizing_usd
    is_market = market_mode(json.loads(strategy.params))
    qty = _qty_for(cand.asset_class, effective_sizing, cand.price, fractional=is_market)

    # Whole-share limit mode can't buy an expensive name with a small budget and
    # rejects here; market+fractional mode buys a dollar slice instead (bounded
    # only by Alpaca's $1 notional minimum).
    if is_market and effective_sizing < 1:
        session.add(
            Trade(
                strategy_id=strategy.id, config_version_id=version_id, mode=mode,
                account_id=account_id,
                symbol=cand.symbol, asset_class=cand.asset_class, qty=0, notional=0,
                status="rejected",
                entry_reason=f"wanted to buy ({reason}) but ${effective_sizing:,.2f} is below "
                "Alpaca's $1 minimum for a market order",
            )
        )
        return None
    if qty <= 0 and not is_market:
        session.add(
            Trade(
                strategy_id=strategy.id, config_version_id=version_id, mode=mode,
                account_id=account_id,
                symbol=cand.symbol, asset_class=cand.asset_class, qty=0, notional=0,
                status="rejected",
                entry_reason=f"wanted to buy ({reason}) but position too small: "
                f"${effective_sizing:,.0f} buys 0 whole shares at ${cand.price:,.2f} "
                "— turn on market + fractional trading to buy a slice",
            )
        )
        return None

    now = datetime.now(timezone.utc)
    trade = Trade(
        strategy_id=strategy.id, config_version_id=version_id, mode=mode,
        account_id=account_id,
        symbol=cand.symbol, asset_class=cand.asset_class, qty=qty,
        notional=qty * cand.price, status="open", entry_reason=reason,
        entry_price=cand.price, entry_at=now, high_water=cand.price,
    )

    # `places_orders`, not `mode == "paper"`. The old test meant "not paper -> do
    # nothing", which was safe while shadow was the only other mode and silently
    # wrong the moment live arrived: a live strategy would have journalled this
    # entry and placed no order.
    if places_orders(mode):
        client_order_id = f"qt-{uuid.uuid4().hex[:20]}"
        tif = _entry_tif(cand.asset_class, is_market)
        try:
            if is_market:
                # Buy a dollar notional at market — fills fast (so it doesn't
                # orphan) and lets a small budget take a fractional slice.
                order = await client.submit_market_order(
                    cand.symbol, "buy", client_order_id,
                    notional=round(effective_sizing, 2), time_in_force=tif,
                )
            else:
                limit = _round_price(cand.price * (1 + _entry_slip_pct(strategy) / 100))
                order = await client.submit_order(
                    cand.symbol, qty, "buy", limit, client_order_id, time_in_force=tif,
                )
        except AlpacaError as exc:
            trade.status = "rejected"
            trade.entry_reason = f"wanted to buy ({reason}) but order rejected: {exc}"
            session.add(trade)
            return None
        filled, last_seen = await _await_fill(client, order["id"])
        if not filled:
            # A DEAD order is finished: an IOC remainder the venue killed, an
            # expiry, a rejection. Anything else is still working and must be
            # pulled, and the pull can race a late fill: adopt whatever actually
            # filled, so QT's journal matches Alpaca instead of orphaning a real
            # position that then never shows up in the strategy's holdings.
            final = None if _is_settled(last_seen) else await _cancel_and_settle(client, order["id"])
            settled = final or last_seen or {}
            if not _is_settled(settled):
                # Still undecided. Not "did not fill": that is a guess, and when it
                # was wrong the account held a position no strategy knew about. An
                # open row WITHOUT an entry price is the journal's existing way to
                # say "ordered, not confirmed"; it also blocks a second buy.
                trade.entry_order_id = order["id"]
                trade.entry_price = None
                session.add(trade)
                session.add(AuditLog(
                    category="trade",
                    message=f"[{mode}] BUY {cand.symbol} undecided at the broker — will keep checking",
                    detail=f"broker status: {settled.get('status') or 'unknown'}",
                ))
                return None
            if float(settled.get("filled_qty") or 0) > 0:
                # Something did fill. An IOC market entry routinely comes back
                # part-filled — it took what was on the book and the venue
                # cancelled the rest — and that part is a position we really own.
                # Adopt it; the journalling below uses the filled quantity, not
                # the quantity we asked for.
                filled = settled
            else:
                # Name what the broker actually said. "did not fill" on its own
                # covers four different failures — still working, cancelled,
                # expired, rejected after acceptance — and RENDER/USD burned a
                # session precisely because the row couldn't tell them apart.
                # last_seen first: `final` is post-cancel and always says
                # "canceled", which is our own doing, not the reason.
                observed = last_seen or final or {}
                status = observed.get("status") or "unknown"
                partial = float(observed.get("filled_qty") or 0)
                trade.status = "rejected"
                trade.entry_reason = (
                    f"wanted to buy ({reason}) but {'market' if is_market else 'limit'} order "
                    f"did not fill in {sum(FILL_POLL_SECONDS)}s "
                    f"(broker status: {status}, filled {partial:g} of {qty:g})"
                )
                session.add(trade)
                return None
        trade.entry_order_id = order["id"]
        trade.entry_price = float(filled.get("filled_avg_price") or cand.price)
        trade.qty = float(filled.get("filled_qty") or qty)
        trade.notional = trade.entry_price * trade.qty
        trade.high_water = trade.entry_price

    session.add(trade)
    session.add(
        AuditLog(
            category="trade",
            message=f"[{mode}] BUY {trade.qty:g} {cand.symbol} @ ~${trade.entry_price:,.4f}",
            detail=reason,
        )
    )
    await notify.slack_cat(
        session,
        "trade_confirmations",
        f":large_green_circle: *{mode.upper()}* bought {trade.qty:g} × *{cand.symbol}* "
        f"@ ${trade.entry_price:,.4f} · reason: {reason} · strategy: {strategy.name}",
    )
    return trade


async def _alert_stuck_exit(session: Session, trade: Trade, attempts: int) -> None:
    """Say once, out loud, that a position is not getting out. Fires on the
    crossing only, so a chronically stuck trade doesn't become its own flood."""
    if attempts != EXIT_ALERT_AFTER_ATTEMPTS:
        return
    await notify.slack_cat(
        session,
        "reconciliation",
        f":warning: *{trade.mode.upper()}* has failed to exit *{trade.symbol}* {attempts} times in a row "
        f"({trade.qty:g} units). Still retrying — check whether the order can fill at all.",
    )


async def _finish_exit(session: Session, trade: Trade, exit_price: float, reason: str) -> None:
    """Close the journal row at `exit_price`, and say so."""
    trade.exit_price = exit_price
    trade.exit_at = datetime.now(timezone.utc)
    trade.exit_reason = reason
    trade.pnl = round((exit_price - (trade.entry_price or exit_price)) * trade.qty, 2)
    trade.status = "closed"

    pnl_pct = ((exit_price / trade.entry_price - 1) * 100) if trade.entry_price else 0
    emoji = ":chart_with_upwards_trend:" if trade.pnl >= 0 else ":chart_with_downwards_trend:"
    session.add(
        AuditLog(
            category="trade",
            message=f"[{trade.mode}] SELL {trade.qty:g} {trade.symbol} @ ${exit_price:,.4f} "
            f"→ P&L ${trade.pnl:,.2f} ({pnl_pct:+.2f}%)",
            detail=reason,
        )
    )
    await notify.slack_cat(
        session,
        "trade_confirmations",
        f"{emoji} *{trade.mode.upper()}* sold {trade.qty:g} × *{trade.symbol}* @ ${exit_price:,.4f} "
        f"· reason: {reason} · P&L *${trade.pnl:,.2f}* ({pnl_pct:+.2f}%)",
    )


async def _book_partial_exit(
    session: Session, trade: Trade, order: dict, price: float, reason: str
) -> None:
    """A PARTIAL exit. The units are gone from the account whatever our journal
    says, so the journal follows the account: shrink to the remainder. Left whole,
    the next tick would order the full size again, the broker would refuse it, and
    this would repeat every 60 seconds forever."""
    sold = float(order.get("filled_qty") or 0)
    sold_price = float(order.get("filled_avg_price") or price)
    remaining = trade.qty - sold
    slice_pnl = round((sold_price - (trade.entry_price or sold_price)) * sold, 2)
    trade.qty = remaining
    trade.notional = (trade.entry_price or sold_price) * remaining
    session.add(
        AuditLog(
            category="trade",
            message=f"[{trade.mode}] SELL {trade.symbol} PART-FILLED {sold:g} @ "
            f"${sold_price:,.4f} — {remaining:g} still held, retrying next cycle",
            detail=f"realized ${slice_pnl:,.2f} on the part sold; the trade's own "
            f"P&L will cover the remaining {remaining:g} only. Reason: {reason}",
        )
    )
    await notify.slack_cat(
        session,
        "trade_confirmations",
        f":large_yellow_circle: *{trade.mode.upper()}* part-sold {sold:g} × *{trade.symbol}* @ "
        f"${sold_price:,.4f} (realized ${slice_pnl:,.2f}); {remaining:g} still held.",
    )


async def _still_undecided(session: Session, client: AlpacaClient, trade: Trade, side: str, order_id: str) -> None:
    """Ask again for the cancel, and tell someone once if it drags on."""
    try:
        await client.cancel_order(order_id)
    except AlpacaError:
        pass
    checks = _undecided_checks.get(trade.id, 0) + 1
    _undecided_checks[trade.id] = checks
    if checks == UNDECIDED_ALERT_AFTER:
        await notify.slack_cat(
            session,
            "reconciliation",
            f":warning: *{trade.mode.upper()}* a {side} order for *{trade.symbol}* has been undecided at Alpaca "
            f"for {checks} checks. QT will not send another until it is settled.",
        )


async def _settle_pending_entry(session: Session, client: AlpacaClient, trade: Trade) -> bool:
    """Finish a buy whose outcome was unknown. True once it is a real position."""
    try:
        order = await client.get_order(trade.entry_order_id)
    except AlpacaError:
        return False
    if not _is_settled(order):
        await _still_undecided(session, client, trade, "buy", trade.entry_order_id)
        return False
    _undecided_checks.pop(trade.id, None)
    bought = float(order.get("filled_qty") or 0)
    if bought <= 0:
        trade.status = "rejected"
        trade.entry_reason = f"wanted to buy ({trade.entry_reason}) but the order ended {order.get('status')}, filled 0"
        return False
    trade.qty = bought
    trade.entry_price = float(order.get("filled_avg_price") or 0) or trade.high_water
    trade.notional = trade.entry_price * bought
    trade.high_water = trade.entry_price
    session.add(AuditLog(
        category="trade",
        message=f"[{trade.mode}] BUY {bought:g} {trade.symbol} @ ~${trade.entry_price:,.4f}",
        detail=f"filled after QT stopped waiting; {trade.entry_reason}",
    ))
    await notify.slack_cat(
        session,
        "trade_confirmations",
        f":large_green_circle: *{trade.mode.upper()}* bought {bought:g} × *{trade.symbol}* "
        f"@ ${trade.entry_price:,.4f} (filled late)",
    )
    return True


async def _settle_pending_exit(session: Session, client: AlpacaClient, trade: Trade) -> bool:
    """Book a sell whose outcome was unknown. True when the trade is still open
    and free to be sold again; False while undecided, or once it is closed."""
    try:
        order = await client.get_order(trade.exit_order_id)
    except AlpacaError:
        return False
    if not _is_settled(order):
        await _still_undecided(session, client, trade, "sell", trade.exit_order_id)
        return False
    _undecided_checks.pop(trade.id, None)
    sold = float(order.get("filled_qty") or 0)
    price = float(order.get("filled_avg_price") or 0) or trade.entry_price or 0.0
    reason = trade.exit_reason or "earlier sell order, settled late"
    # Compared with the TRADE, not with what the order asked for: an order for part
    # of the position that filled completely has still only sold a part.
    if sold > 0 and sold >= trade.qty * (1 - 1e-9):
        _exit_attempts.pop(trade.id, None)
        await _finish_exit(session, trade, price, reason)
        return False
    trade.exit_order_id = None
    trade.exit_reason = ""
    if sold > 0:
        await _book_partial_exit(session, trade, order, price, reason)
    return True


async def settle_pending_orders(session: Session, client: AlpacaClient, trades: list[Trade]) -> list[Trade]:
    """Settle every order left undecided earlier. Returns the trades that are real,
    open positions with nothing outstanding: the ones safe to act on."""
    ready = []
    for trade in trades:
        if places_orders(trade.mode):
            if trade.entry_order_id and trade.entry_price is None:
                if not await _settle_pending_entry(session, client, trade):
                    continue
            elif trade.exit_order_id and not await _settle_pending_exit(session, client, trade):
                continue
        ready.append(trade)
    return ready


async def close_trade(
    session: Session,
    client: AlpacaClient,
    trade: Trade,
    price: float,
    reason: str,
    *,
    slip_pct: float = EXIT_SLIP_PCT,
    slip_max_pct: float | None = None,
    market: bool = False,
) -> bool:
    exit_price = price

    # THE DANGEROUS HALF of the same bug. On `mode == "paper"` a LIVE position
    # would fall straight past every order-placing branch to the journal update
    # below — QT would mark the trade closed, book a P&L, and leave the position
    # open at the broker with no stop and nobody watching it. A live position
    # with no way to close it is the worst single outcome in this codebase.
    if places_orders(trade.mode):
        if trade.exit_order_id and not await _settle_pending_exit(session, client, trade):
            # An earlier sell is undecided, or has just turned out to have sold
            # everything. Either way a second order now would sell it twice.
            return trade.status == "closed"
        client_order_id = f"qt-x-{uuid.uuid4().hex[:18]}"
        # Exits deliberately do NOT use the IOC that crypto market ENTRIES use.
        # An entry that only half-fills is fine — we journal the half and move on.
        # An exit that only half-fills leaves the position part-sold while this
        # journal still says we hold all of it, and the next cycle would then try
        # to sell more than the broker holds.
        #
        # NOTE that GTC does not prevent that: a resting limit fills partially
        # just as readily as an IOC, and we cancel after ~6s either way, so the
        # time-in-force was never the protection this comment claimed. The actual
        # protection is below — a part-filled exit is now adopted and the journal
        # shrunk to the remainder, so no cycle can ever oversell.
        tif = "gtc" if trade.asset_class == "crypto" else "day"
        attempts = _exit_attempts.get(trade.id, 0)

        # Never ask for more than the broker can deliver, and never for more
        # than THIS trade's share of it — the broker reports one net position
        # per symbol, so a clamp to the raw held quantity sells whatever the
        # other strategies still hold. Stocks too: "the journal already matches"
        # was assumed for them and was wrong eight times, and whole shares sold
        # beyond what is held open a SHORT position.
        sell_qty = trade.qty
        held = await _broker_held_qty(client, trade.symbol)
        if held is not None:
            # `held` is the whole symbol's position — every strategy's units
            # in one number. Take only this trade's share of it.
            mine = attributable_qty(trade.qty, _sibling_open_qty(session, trade), held)
            sell_qty = sellable_qty(min(sell_qty, mine))
        if held is not None and trade.asset_class == "crypto":
            from qt.services.reconcile import CRYPTO_FEE_IN_KIND_MAX_PCT

            shortfall_pct = (trade.qty - sell_qty) / trade.qty * 100 if trade.qty else 0.0
            if 0 < shortfall_pct <= CRYPTO_FEE_IN_KIND_MAX_PCT:
                # Inside the fee band this IS the fee, and reconcile would
                # make exactly this correction on its next pass. Doing it
                # here keeps the P&L honest about what we actually sold.
                # A LARGER gap is left alone: reconcile deliberately never
                # auto-corrects unexplained drift, and neither do we — we
                # simply refuse to order more than exists.
                #
                # Aligned to SELL_QTY, not to `held`. With a sibling trade on
                # the same symbol `held` is both lots, so writing it here
                # would inflate this trade's journal to the other one's coins
                # as well — the same confusion this whole block now fixes,
                # arriving by the back door.
                trade.qty = sell_qty
                trade.notional = (trade.entry_price or price) * sell_qty

        # An order the broker must reject is not worth placing. Below the
        # minimum there is nothing to retry INTO, so this is the give-up branch
        # that did not exist: stop submitting, say so once, and leave the trade
        # open and truthful so the position can be flattened by hand.
        if sell_qty <= 0 or sell_qty * price < MIN_ORDER_NOTIONAL_USD:
            _exit_attempts[trade.id] = attempts + 1
            if attempts == 0:
                gone = "the broker holds none of it" if sell_qty <= 0 else (
                    f"{sell_qty:g} left is worth ${sell_qty * price:,.2f}, under Alpaca's "
                    f"${MIN_ORDER_NOTIONAL_USD:g} minimum"
                )
                session.add(
                    AuditLog(
                        category="trade",
                        message=f"[{trade.mode}] SELL {trade.symbol} NOT SUBMITTED — {gone}",
                        detail=f"wanted to exit ({reason}) but no sellable quantity remains",
                    )
                )
                await notify.slack_cat(
                    session,
                    "reconciliation",
                    f":warning: *{trade.mode.upper()}* cannot exit *{trade.symbol}* — {gone}. QT has stopped "
                    "retrying this order; the position needs closing by hand.",
                )
            return False
        # Market+fractional strategies sell the whole (possibly fractional)
        # position at market — fills at once, no escalating chase. Otherwise the
        # default escalating marketable-limit sell: widen the buffer with each
        # prior miss (up to slip_max_pct) so a fast drop still gets out — still a
        # limit, never a naked market order.
        pct = _escalated_exit_pct(slip_pct, slip_max_pct, attempts)
        try:
            if market:
                order = await client.submit_market_order(
                    trade.symbol, "sell", client_order_id, qty=sell_qty, time_in_force=tif,
                )
            else:
                limit = _round_price(price * (1 - pct / 100))
                order = await client.submit_order(
                    trade.symbol, sell_qty, "sell", limit, client_order_id, time_in_force=tif,
                )
        except AlpacaError as exc:
            _exit_attempts[trade.id] = attempts + 1
            session.add(
                AuditLog(
                    category="trade",
                    message=f"[{trade.mode}] SELL {trade.symbol} FAILED — will retry next cycle",
                    detail=str(exc),
                )
            )
            # A sell the broker refuses outright is the loudest version of a
            # stuck position, so it gets the same alert as one that keeps
            # missing — this branch was the silent one.
            await _alert_stuck_exit(session, trade, attempts + 1)
            return False
        filled, last_seen = await _await_fill(client, order["id"])
        if not filled:
            # Mirrors open_trade: a DEAD order is finished, anything else must be
            # pulled, and what counts is what it says once it IS finished.
            settled = last_seen if _is_settled(last_seen) else await _cancel_and_settle(client, order["id"])
            if settled is None:
                trade.exit_order_id = order["id"]
                trade.exit_reason = reason
                _exit_attempts[trade.id] = attempts + 1
                session.add(AuditLog(
                    category="trade",
                    message=f"[{trade.mode}] SELL {trade.symbol} undecided at the broker — "
                    "no second order until it is settled",
                    detail=f"broker status: {(last_seen or {}).get('status') or 'unknown'}",
                ))
                await _alert_stuck_exit(session, trade, attempts + 1)
                return False
            sold = float(settled.get("filled_qty") or 0)
            if sold >= sell_qty - 1e-9 and sold > 0:
                filled = settled  # it completed after all — book it as an exit
            elif sold > 0:
                await _book_partial_exit(session, trade, settled, price, reason)
                _exit_attempts[trade.id] = attempts + 1
                return False
            else:
                _exit_attempts[trade.id] = attempts + 1
                miss = "at market" if market else f"at {pct:.1f}%"
                session.add(
                    AuditLog(
                        category="trade",
                        message=f"[{trade.mode}] SELL {trade.symbol} did not fill {miss} "
                        f"(attempt {attempts + 1}) — will retry next cycle",
                        detail=f"broker status: {(last_seen or {}).get('status') or 'unknown'}",
                    )
                )
                await _alert_stuck_exit(session, trade, attempts + 1)
                return False
        _exit_attempts.pop(trade.id, None)  # filled — reset the escalation
        trade.exit_order_id = order["id"]
        exit_price = float(filled.get("filled_avg_price") or price)
        # Book the P&L on what the broker actually sold, never on what we asked
        # for. These differ whenever the order was clamped to the held quantity.
        actually_sold = float(filled.get("filled_qty") or 0)
        if actually_sold and actually_sold < trade.qty:
            trade.qty = actually_sold

    await _finish_exit(session, trade, exit_price, reason)
    return True
