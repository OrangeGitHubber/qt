"""Scheduled background jobs (besides the engine tick itself)."""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from qt.broker.factory import get_client, places_orders
from qt.db import session_scope
from qt.models import Strategy, Trade
from qt.services import assets, notify, scoreboard
from qt.services.engine import effective_mode, get_mode

log = logging.getLogger("qt.jobs")


def _strategy_breakdown_lines(session, mode: str, since: datetime) -> str:
    """Per-strategy realized-P&L lines for a summary, newest strategies aside —
    ranked best first. Returns '' when there are no closed trades in the window
    (so the caller can append unconditionally)."""
    rows = (
        session.query(Trade.strategy_id, func.count(Trade.id), func.coalesce(func.sum(Trade.pnl), 0.0))
        .filter(Trade.mode == mode, Trade.status == "closed", Trade.exit_at >= since)
        .group_by(Trade.strategy_id)
        .all()
    )
    if not rows:
        return ""
    names = dict(session.query(Strategy.id, Strategy.name).all())
    rows = sorted(rows, key=lambda r: r[2], reverse=True)
    return "".join(
        f"\n• {names.get(sid, f'#{sid} (deleted)')}: ${pnl:,.2f} ({n} trade{'' if n == 1 else 's'})"
        for sid, n, pnl in rows
    )


# Summary sections are listed coolest-first so the order never changes.
_BOOK_ORDER = ("shadow", "paper", "live")


def _books_with_activity(session, since: datetime) -> list[str]:
    """Every book (trade mode) that opened or closed a trade since `since`, or
    still holds an open position — in a fixed order."""
    from sqlalchemy import or_

    rows = (
        session.query(Trade.mode)
        .filter(
            Trade.status != "rejected",
            or_(Trade.status == "open", Trade.entry_at >= since, Trade.exit_at >= since),
        )
        .distinct()
        .all()
    )
    present = {m for (m,) in rows if m}
    return [b for b in _BOOK_ORDER if b in present] + sorted(present - set(_BOOK_ORDER))


async def sync_assets(force: bool = False) -> None:
    """Refresh the symbol directory when empty or stale (>24h)."""
    try:
        with session_scope() as session:
            if not force and not assets.status(session)["stale"]:
                return
            client = get_client(session)
            if client is None:
                log.info("asset sync skipped: Alpaca not configured yet")
                return
            log.info("asset directory sync starting…")
            await assets.sync(session, client)
    except Exception:
        # Left stale on purpose: the hourly job retries, and the UI shows a
        # "needs sync" badge with a manual button rather than failing silently.
        log.exception("asset directory sync failed — will retry within the hour")


async def backup_database() -> None:
    """Periodic snapshot of qt.db (config, keys, journal). Best-effort."""
    try:
        from qt.paths import data_dir
        from qt.services import backup

        backup.backup_db(data_dir())
    except Exception:
        log.exception("database backup failed")


async def reconcile_open_trades() -> None:
    """Reconcile the journal against Alpaca (startup + periodically).

    ONCE PER ORDER-PLACING MODE, each against its own account. This used to read
    the single global mode and reconcile that one book with one client, which
    after per-strategy mode meant LIVE POSITIONS WERE NEVER RECONCILED — the
    book where an unnoticed orphan or a missed exit costs real money would have
    been the only one nobody checked.

    Shadow is skipped because it places no order, so there is nothing at a broker
    to compare the journal against."""
    try:
        with session_scope() as session:
            master = get_mode(session)
            if master == "off":
                return
            from qt.services import reconcile

            for run_as in ("paper", "live"):
                if not places_orders(run_as):
                    continue
                # The master switch is a ceiling on what may OPEN, not on
                # watching what is already open. A book the master has cooled
                # is reconciled only while it still holds open trades — that is
                # exactly when an unnoticed orphan or missed exit costs money.
                if effective_mode(master, run_as) != run_as and not (
                    session.query(Trade.id)
                    .filter(Trade.mode == run_as, Trade.status == "open")
                    .first()
                ):
                    continue
                client = get_client(session, run_as)
                if client is None:
                    continue  # that mode has no credentials — nothing to reconcile
                await reconcile.apply_reconciliation(session, client, run_as)
    except Exception:
        log.exception("reconciliation job failed")


def _wants_scanner_cache(session, asset_class: str) -> bool:
    """Is there an ENABLED strategy whose universe is the scanner (alone, or
    alongside the watchlist) for this asset class?

    This is what decides whether the cache gets built automatically. The old rule
    was "maintain, never bootstrap" — a no-op on an empty cache — which kept the
    daily Alpaca cost off users who never replay the scanner, at the price of a
    button they had to find and press once before a scanner strategy could be
    backtested at all. Asking the strategies instead keeps both: nobody who has
    no use for the cache pays for it, and nobody who does has to know it exists."""
    return (
        session.query(Strategy)
        .filter(
            Strategy.enabled.is_(True),
            Strategy.asset_class == asset_class,
            Strategy.universe.in_(("scanner", "both")),
        )
        .first()
        is not None
    )


async def daily_movers_sweep() -> None:
    """Keep the STOCK scanner-replay cache current: after the US close, pull the
    day's universe daily bars and re-rank the recent days' risers.

    BUILDS one from scratch when a strategy needs it and there isn't one — see
    _wants_scanner_cache — and otherwise maintains what's there. A user with no
    scanner strategy still pays no daily Alpaca cost. Skips non-trading days
    (stocks don't trade weekends/holidays) once past the build. Crypto is handled
    separately by crypto_movers_sweep, which runs every calendar day. Best-effort;
    failures are logged, not fatal."""
    try:
        from qt.services import barcache, barsweep, calendar, scanner

        with session_scope() as session:
            client = get_client(session)
            if client is None:
                return
            try:
                barcache.init_cache()
            except Exception:
                log.exception("daily movers sweep: could not open the bar cache")
                return

            # BUILD it if a strategy needs one and there is none. Deliberately
            # ahead of the trading-day gate: a year of history is just as
            # downloadable on a Sunday, and making the first build wait for
            # Monday is the same "come back later" the button was.
            #
            # "None" means no MOVERS, not no bars. An ordinary backtest caches
            # the daily bars of the symbols it tested — barfetch writes this very
            # table — so a bars check answers "already built" for a cache holding
            # three symbols and no day-by-day risers at all, which is precisely
            # the state a scanner replay cannot run on.
            sess = barcache.session()
            try:
                empty = sess.query(barcache.DailyMover).first() is None
            finally:
                sess.close()
            if empty:
                with session_scope() as s2:
                    wanted = _wants_scanner_cache(s2, "stock")
                if wanted:
                    from qt.api import barcache as barcache_api

                    await barcache_api.bootstrap(client, "stock")
                return  # built (or declined) — the maintenance pass has nothing to add

            try:
                if not await calendar.is_trading_today(client):
                    return  # holiday/weekend — no new stock bar to fetch
            except Exception:
                log.warning("daily movers sweep: calendar check failed, proceeding anyway")

            sess = barcache.session()
            try:
                # THE CONFIGURED FLOORS, not the defaults — see the note on the
                # crypto twin below. Both had this and fixing one of a pair is
                # the shape of the last several bugs in this codebase.
                with session_scope() as s2:
                    f = scanner.get_config(s2)["stocks"]
                summary = await barsweep.daily_movers_update(
                    client, sess,
                    min_change_pct=f["min_change_pct"], min_price=f["min_price"],
                    max_price=f["max_price"], min_dollar_volume=f["min_dollar_volume"],
                )
                log.info("daily movers sweep done: %s", summary)
            finally:
                sess.close()
    except Exception:
        log.exception("daily movers sweep failed")


async def crypto_movers_sweep() -> None:
    """Keep the CRYPTO scanner-replay cache current — the 24/7 twin of
    daily_movers_sweep. Crypto never closes, so this runs EVERY calendar day
    (no US-trading-calendar gate), keeping weekend and holiday movers fresh
    instead of letting them lag until the next US trading day.

    Builds and maintains on the same rule as its stock twin: a crypto cache
    appears when an enabled crypto strategy replays the scanner, and never
    otherwise. The daily sweep skips the still-forming current UTC day and only
    caches completed days. Best-effort; failures are logged, not fatal."""
    try:
        from qt.services import barcache, barsweep, scanner

        with session_scope() as session:
            client = get_client(session)
            if client is None:
                return
            try:
                barcache.init_cache()
            except Exception:
                log.exception("crypto movers sweep: could not open the bar cache")
                return
            # Movers, not bars — see the note in daily_movers_sweep.
            sess = barcache.session()
            try:
                empty = sess.query(barcache.CryptoDailyMover).first() is None
            finally:
                sess.close()
            if empty:
                with session_scope() as s2:
                    wanted = _wants_scanner_cache(s2, "crypto")
                if wanted:
                    from qt.api import barcache as barcache_api

                    await barcache_api.bootstrap(client, "crypto")
                return

            sess = barcache.session()
            try:
                # THE CONFIGURED FLOORS, NOT THE DEFAULTS, and the asymmetry is
                # the reason. `load_scanner_replay_dataset` re-applies the live
                # scanner settings on the way OUT, deliberately — "Read them now
                # rather than trusting whatever was in force when the sweep ran".
                # That is only sound while the sweep stored a SUPERSET of what
                # the scanner accepts. Filtering harder on the way IN cannot be
                # undone by any amount of re-reading: the rows were never
                # written, and a day where nothing cleared the floor is absent
                # entirely.
                #
                # Measured: an owner running min_change_pct 0.0 and
                # min_dollar_volume 3,000 had a cache built at the defaults' 1.0
                # and 25,000. Quiet days were never stored, so every fidelity
                # comparison of a scanner strategy over one refused the stretch —
                # "No cached crypto movers yet" against a cache holding 1,125
                # rows.
                #
                # Older days keep whatever floors were in force when they were
                # written; the 5-day overlap re-ranks recent ones from cached
                # daily bars, and rebuilding further back needs a bootstrap.
                with session_scope() as s2:
                    cf = scanner.get_config(s2)["crypto"]
                summary = await barsweep.crypto_daily_movers_update(
                    client, sess,
                    min_change_pct=cf["min_change_pct"], min_price=cf["min_price"],
                    max_price=cf["max_price"], min_dollar_volume=cf["min_dollar_volume"],
                )
                log.info("crypto movers sweep done: %s", summary)
            finally:
                sess.close()
    except Exception:
        log.exception("crypto movers sweep failed")


async def prune_bar_cache() -> None:
    """Reclaim intraday bars past the retention window (see
    barcache.prune_intraday). Runs every day; a no-op on a cache that has none.

    The cache is disposable by design, so this can only ever cost a re-download,
    never data. Best-effort: a failure logs and the next run tries again."""
    try:
        from qt.services import barcache

        try:
            barcache.init_cache()
        except Exception:
            return  # no cache configured/reachable — nothing to prune
        sess = barcache.session()
        try:
            out = barcache.prune_intraday(sess)
            # The minute tables count too: they are the fastest-growing thing in
            # the cache and the shortest-lived, so a prune that reclaimed only
            # those is exactly the run worth seeing in the log.
            if any(
                out.get(k) for k in ("stock", "crypto", "stock_minute", "crypto_minute")
            ):
                log.info("bar cache prune: %s", out)
        finally:
            sess.close()
    except Exception:
        log.exception("bar cache prune failed")


async def sync_fee_activities() -> None:
    """Pull the fees Alpaca actually charged into the journal (see
    qt/services/fees.py).

    Fees post END OF DAY, so there is nothing to attach at fill time and this
    can only ever be a next-morning reconciliation. Runs every calendar day
    because crypto — the only asset class Alpaca charges us for — trades on
    weekends too.

    Best-effort, like every other daily job: a failure logs and the next run
    re-covers the same window. It is safe to run repeatedly (activities are
    keyed by Alpaca's own id) and it back-fills gaps after downtime on its own,
    so nothing here needs to know whether it ran yesterday."""
    try:
        from qt.services import fees

        with session_scope() as session:
            client = get_client(session)
            if client is None:
                return  # not configured yet — nothing to reconcile against
            result = await fees.sync(session, client)
            # Only worth a line when something landed; otherwise this is a daily
            # no-op on an equities-only account and would just be log noise.
            if result["new"] or result["failed_types"]:
                log.info("fee sync: %s", result)
    except Exception:
        log.exception("fee sync failed — will retry on the next run")


async def snapshot_benchmarks() -> None:
    try:
        with session_scope() as session:
            client = get_client(session)
            if client:
                await scoreboard.record_snapshot(session, client)
    except Exception:
        log.exception("benchmark snapshot failed")


async def daily_summary() -> None:
    try:
        with session_scope() as session:
            mode = get_mode(session)
            if mode == "off":
                return
            if not notify.category_enabled(session, "daily_summary"):
                return  # user opted out of daily summaries
            client = get_client(session) or get_client(session, "live")
            # Skip the summary on days the market didn't trade (holidays). The
            # fixed 16:10 ET cron would otherwise post a meaningless "0 opened,
            # 0 closed" on every holiday. Half-days are fine: 16:10 is well past
            # the 13:00 close, so the data is complete. If we can't reach the
            # calendar, fall through and post anyway rather than go silent.
            if client is not None:
                from qt.services import calendar

                try:
                    if not await calendar.is_trading_today(client):
                        log.info("daily summary skipped: market closed today")
                        return
                except Exception:
                    log.warning("daily summary: calendar check failed, posting anyway")
            today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            # ONE SECTION PER BOOK. Modes are per strategy, so the master switch
            # says nothing about which book traded today: with the master on
            # live (required for any live trading) the paper strategies are
            # still trading, and reporting only `mode` made them vanish.
            sections: list[str] = []
            for book in _books_with_activity(session, today):
                closed = (
                    session.query(func.count(Trade.id), func.coalesce(func.sum(Trade.pnl), 0.0))
                    .filter(Trade.mode == book, Trade.status == "closed", Trade.exit_at >= today)
                    .one()
                )
                opened = (
                    session.query(func.count(Trade.id))
                    .filter(Trade.mode == book, Trade.entry_at >= today, Trade.status != "rejected")
                    .scalar()
                )
                open_now = (
                    session.query(func.count(Trade.id))
                    .filter(Trade.mode == book, Trade.status == "open")
                    .scalar()
                )
                line = (
                    f"*{book}*: opened {opened}, closed {closed[0]} for *${closed[1]:,.2f}* "
                    f"realized P&L; {open_now} position(s) still open."
                )
                if notify.category_enabled(session, "strategy_breakdown"):
                    line += _strategy_breakdown_lines(session, book, today)
                sections.append(line)
            if not sections:
                sections.append(f"*{mode}*: opened 0, closed 0 for *$0.00* realized P&L; 0 position(s) still open.")
            text = ":newspaper: *QT daily summary*\n" + "\n".join(sections)
            await notify.slack(session, text)
    except Exception:
        log.exception("daily summary failed")


async def weekly_summary() -> None:
    """A once-a-week recap of the last 7 days: trades closed, realized P&L, and
    win rate (plus a per-strategy breakdown if that's enabled). Opt-in — off by
    default. Not gated on the trading calendar: it's a rolling 7-day window and
    crypto trades every day, so it's meaningful whenever it's scheduled."""
    try:
        with session_scope() as session:
            mode = get_mode(session)
            if mode == "off":
                return
            if not notify.category_enabled(session, "weekly_summary"):
                return
            since = datetime.now(timezone.utc) - timedelta(days=7)
            # One section per book — see daily_summary.
            sections: list[str] = []
            for book in _books_with_activity(session, since):
                n, pnl = (
                    session.query(func.count(Trade.id), func.coalesce(func.sum(Trade.pnl), 0.0))
                    .filter(Trade.mode == book, Trade.status == "closed", Trade.exit_at >= since)
                    .one()
                )
                wins = (
                    session.query(func.count(Trade.id))
                    .filter(Trade.mode == book, Trade.status == "closed", Trade.exit_at >= since, Trade.pnl > 0)
                    .scalar()
                )
                win_rate = f"{round(wins / n * 100)}%" if n else "—"
                line = (
                    f"*{book}*: {n} trade(s) closed in the last 7 days "
                    f"for *${pnl:,.2f}* realized P&L · win rate {win_rate}."
                )
                if notify.category_enabled(session, "strategy_breakdown"):
                    line += _strategy_breakdown_lines(session, book, since)
                sections.append(line)
            if not sections:
                sections.append(f"*{mode}*: 0 trade(s) closed in the last 7 days for *$0.00* realized P&L · win rate —.")
            text = ":calendar: *QT weekly summary*\n" + "\n".join(sections)
            await notify.slack(session, text)
    except Exception:
        log.exception("weekly summary failed")
