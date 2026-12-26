"""Strategy CRUD with config versioning: every save snapshots the full
config, and trades reference the snapshot that produced them."""

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import false, func
from sqlalchemy.orm import Session

from qt.broker.factory import get_client
from qt.db import get_session
from qt.models import AuditLog, Strategy, StrategyConfigVersion, Trade
from qt.services.engine import MODE_RANK, STRATEGY_MODES, live_available
from qt.services.presets import PRESETS
from qt.timeutil import iso_utc

router = APIRouter(prefix="/api/strategies", tags=["strategies"])


class EntryRules(BaseModel):
    # 0 = off, matching every other optional rule. A NEGATIVE value is a real
    # threshold — "may be down today, but no worse than this" — which is why the
    # floor is -100 rather than 0. Until 2026-08-05 the comparison in
    # evaluate_entry was unguarded, so 0 meant "must not be down" and there was
    # no value at all that ignored the day's direction; a dip-buying entry could
    # not be expressed. Measured on strategy 31, where it silently blocked 321
    # symbol-days while the settings page showed no minimum.
    min_day_gain_pct: float = Field(default=3.0, ge=-100, le=100)
    max_day_gain_pct: float = Field(default=0, ge=0, le=1000)  # 0 = no ceiling; skip over-extended movers
    min_price: float = Field(default=0, ge=0)  # $/share floor for this strategy; 0 = any
    max_price: float = Field(default=0, ge=0)  # $/share cap; 0 = none (e.g. only movers under $10)
    require_above_vwap: bool = True
    require_macd_bullish: bool = False  # optional daily-MACD entry filter (off by default)
    # Optional RSI entry band (Wilder 14, computed from completed daily closes).
    # 0 = that bound is off. rsi_max caps overbought entries; rsi_min sets a floor.
    rsi_min: float = Field(default=0, ge=0, le=100)
    rsi_max: float = Field(default=0, ge=0, le=100)
    # Trend vote: buy only when the last daily close is above at least 4 of its six
    # 30-80 day averages. Fixed on purpose — see stats.TREND_LOOKBACKS.
    require_trend_up: bool = False
    # RSI as a TURN rather than a level: enter only when RSI has crossed UP
    # through this value within the last few sessions (0 = off). A band admits
    # a stock sitting at 32 and rotting there for six weeks; a crossing admits
    # it only at the moment selling pressure broke. Deliberately a separate
    # knob from rsi_min/rsi_max, which stay a static filter.
    rsi_cross_above: float = Field(default=0, ge=0, le=100)
    entry_window_start: str | None = None  # "HH:MM" US/Eastern; None = any time
    entry_window_end: str | None = None
    # Advanced execution: how far THROUGH the market to price the marketable buy
    # limit (0.5% = default). Higher = fills more reliably, worse price; 0 = a
    # passive limit AT the quote (may not fill). Paper/live only — the backtest
    # uses its own spread-cost input.
    entry_slippage_pct: float = Field(default=0.5, ge=0, le=5)

    @model_validator(mode="after")
    def _rsi_band(self) -> "EntryRules":
        if self.rsi_min and self.rsi_max and self.rsi_min >= self.rsi_max:
            raise ValueError("RSI min must be below RSI max.")
        return self


class ExitRules(BaseModel):
    # Lower bounds allow 0 so a buy-and-hold DCA sleeve can turn every exit off.
    # A hard stop stays MANDATORY for normal strategies — enforced in
    # StrategyParams below, which can see whether this is a DCA sleeve.
    trailing_stop_pct: float = Field(default=5.0, ge=0, le=50)
    stop_loss_pct: float = Field(default=4.0, ge=0, le=50)
    take_profit_pct: float = Field(default=0, ge=0, le=500)  # 0 = disabled
    # Keep this share of the peak GAIN. 0 = off. An alternative to
    # take_profit_pct rather than a partner: a take-profit caps the upside,
    # this one does not — it only bounds how much of a move you hand back.
    # Bounded below 100 because 100 would mean "exit at break-even", which
    # the stop-loss already expresses, and above 0 because 0 is the off
    # switch.
    exit_giveback_pct: float = Field(default=0, ge=0, le=90)
    max_holding_hours: float = Field(default=0, ge=0, le=2400)  # 0 = disabled
    flatten_before_close: bool = False
    exit_below_vwap: bool = False
    exit_on_macd_bearish: bool = False  # optional daily-MACD exit signal (off by default)
    exit_on_trend_down: bool = False  # sell when above 2 or fewer of the six trend averages
    exit_rsi_above: float = Field(default=0, ge=0, le=100)  # 0 = off; sell when RSI >= this (overbought)
    # The two directional exits, mirroring rsi_cross_above on the way in.
    # exit_rsi_below sells when RSI drops THROUGH a floor; exit_rsi_falling
    # sells as soon as RSI turns down at all, wherever it happens to be.
    exit_rsi_below: float = Field(default=0, ge=0, le=100)  # 0 = off
    exit_rsi_falling: bool = False
    exit_on_regime_bear: bool = False  # stocks: sell to cash when SPY < its 200-day MA (live-only overlay)
    rotate_on_rank_dropout: bool = False  # basket rotation: sell when it leaves the top-N
    # Advanced execution: how far BELOW the market to price the marketable sell
    # limit (1% = default). exit_slippage_max_pct >= exit_slippage_pct enables an
    # escalating chase — each time an exit misses the fill, the buffer widens by
    # one base step up to the max, so a fast drop still gets out (still a LIMIT,
    # never a naked market order). Paper/live only — the backtest assumes fills.
    exit_slippage_pct: float = Field(default=1.0, ge=0, le=10)
    exit_slippage_max_pct: float = Field(default=1.0, ge=0, le=20)

    @model_validator(mode="after")
    def _exit_slip(self) -> "ExitRules":
        if self.exit_slippage_max_pct < self.exit_slippage_pct:
            raise ValueError("Max exit slippage can't be less than the base exit slippage.")
        return self


class DCAConfig(BaseModel):
    """Dollar-cost-averaging sleeve config. A strategy carrying this with
    interval_days > 0 buys its fixed symbol list every N days as independent
    lots, regardless of momentum — the steady baseline the momentum strategies
    must beat. Absent (None) or interval_days <= 0 = not a DCA strategy."""

    interval_days: int = Field(default=0, ge=0, le=365)  # 0 = disabled


class ATRConfig(BaseModel):
    """ATR-based stops & position sizing. Three independent switches, off by
    default. period is the ATR lookback in daily bars. stop_mult > 0 enables the
    ATR stop (the hard stop becomes stop_mult × ATR% below entry, adapting to the
    symbol's volatility). trail_mult > 0 does the same for the TRAILING stop
    (trail_mult × ATR% off the high water mark). risk_usd > 0 (which also needs
    stop_mult > 0) enables ATR sizing (each position sized so a stop-out loses
    ~risk_usd). All zero = off, and the fixed stop_loss_pct / trailing_stop_pct /
    sizing_usd are unchanged.

    Declared as an explicit nested model — like DCAConfig — because pydantic drops
    keys it doesn't know about, so without this field the atr block would not
    survive a save."""

    period: int = Field(default=14, ge=2, le=100)
    stop_mult: float = Field(default=0, ge=0, le=20)  # 0 = off (use fixed stop_loss_pct)
    risk_usd: float = Field(default=0, ge=0, le=100_000)  # 0 = off (use fixed sizing_usd)
    # 0 = off (use fixed trailing_stop_pct). Independent of stop_mult: the hard
    # stop and the trailing stop answer different questions, and a pool spanning
    # SPY and a small cap needs the TRAIL to scale even more than the stop does.
    trail_mult: float = Field(default=0, ge=0, le=20)


class MACDConfig(BaseModel):
    """Periods for the optional MACD entry/exit signals. Declared explicitly
    (like DCAConfig/ATRConfig) so pydantic doesn't drop the block on save."""

    fast: int = Field(default=12, ge=1, le=100)
    slow: int = Field(default=26, ge=2, le=200)
    signal: int = Field(default=9, ge=1, le=100)

    @model_validator(mode="after")
    def _fast_below_slow(self) -> "MACDConfig":
        if self.fast >= self.slow:
            raise ValueError("MACD fast period must be less than the slow period.")
        return self


class ExecutionConfig(BaseModel):
    """Order execution mode. Off by default = the safe, price-protected path:
    marketable LIMIT orders and whole shares (stocks). When market_orders is on,
    this strategy sends plain MARKET orders sized by dollar NOTIONAL, so a small
    $-per-trade can buy a fractional slice of an expensive name (e.g. $200 of
    BRK.B) and fills immediately — at the cost of no limit-price protection.
    Declared explicitly (like DCAConfig/ATRConfig) so pydantic keeps the block on
    save."""

    market_orders: bool = False


class StrategyParams(BaseModel):
    entry: EntryRules = EntryRules()
    exit: ExitRules = ExitRules()
    macd: MACDConfig | None = None  # present only when a MACD entry/exit toggle is on
    dca: DCAConfig | None = None  # present only for DCA sleeve strategies
    atr: ATRConfig | None = None  # present only when ATR stops/sizing are configured
    execution: ExecutionConfig = ExecutionConfig()  # order type + fractional sizing

    @model_validator(mode="after")
    def _stop_required_unless_dca(self) -> "StrategyParams":
        # A hard stop-loss is mandatory for every normal strategy. The lone
        # exception is a buy-and-hold DCA sleeve, which is allowed to run with
        # all exits off (the user may still add a stop if they want one).
        is_dca = self.dca is not None and self.dca.interval_days > 0
        if not is_dca and self.exit.stop_loss_pct <= 0:
            raise ValueError("A hard stop-loss is mandatory (stop_loss_pct must be > 0).")
        return self


class StrategyBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    # Freeform, for the human. Never read by the engine; see update_strategy for
    # why editing it does NOT create a config version.
    notes: str = Field(default="", max_length=10_000)
    # Opt out of the ACCOUNT-WIDE one-position-per-symbol rail. Never relaxes the
    # wash-sale guard or the loss cooldown — those stay portfolio-wide.
    allow_concurrent_symbol: bool = False
    asset_class: str = Field(pattern="^(stock|crypto)$")
    universe: str = Field(default="scanner", pattern="^(scanner|watchlist|both|basket|custom)$")
    basket_id: int | None = None
    symbols: list[str] = []  # for universe="custom": the hand-picked symbol list
    rank_by: str = Field(
        default="momentum_today",
        pattern="^(momentum_today|return_30d|relative_strength|rs_vs_spy|rsi|macd_strength|macd_slope)$",
    )
    top_n: int = Field(default=10, ge=1, le=50)
    rank_enabled: bool = False  # rank the pool + keep top N (basket forces this on)
    preset: str = "custom"
    params: StrategyParams = StrategyParams()
    sizing_usd: float = Field(default=200, ge=10, le=100_000)
    sleeve_usd: float = Field(default=1000, ge=10, le=1_000_000)
    max_positions: int = Field(default=3, ge=1, le=25)
    swing_mode: bool = True
    ignore_regime: bool = False
    # Provenance, set only by the optimizer's "save as draft": which strategy this
    # was searched FROM and over how many days. It is what lets a later run say
    # "this is generation 3 on the same history" — the out-of-sample guarantee is
    # spent by repetition, and nothing else in the model could see that.
    optimized_from_id: int | None = None
    optimized_days: int | None = Field(default=None, ge=1, le=3650)

    @model_validator(mode="after")
    def _sanity(self) -> "StrategyBody":
        if self.sizing_usd > self.sleeve_usd:
            raise ValueError("Per-trade size cannot exceed the strategy's sleeve budget.")
        if self.universe == "basket" and self.basket_id is None:
            raise ValueError("A basket universe needs a basket selected.")
        if self.universe == "custom" and not [s for s in self.symbols if s.strip()]:
            raise ValueError("A custom universe needs at least one symbol.")
        # rs_vs_spy ranks members by out-performance of SPY — a stock benchmark,
        # meaningless for a crypto basket. Block the combination rather than
        # silently ranking nothing.
        if self.rank_by == "rs_vs_spy" and self.asset_class != "stock":
            raise ValueError("Relative strength vs S&P 500 is a stock-only ranking.")
        # Normalize rank_enabled to where ranking is meaningful: a basket is ALWAYS
        # ranked (its whole point), while scanner/both are already ranked by the
        # scanner, so ranking there is a no-op. Only watchlist/custom carry the
        # user's opt-in choice as given.
        if self.universe == "basket":
            self.rank_enabled = True
        elif self.universe in ("scanner", "both"):
            self.rank_enabled = False
        return self

    def clean_symbols(self) -> list[str]:
        """De-duped, upper-cased, non-empty symbols (kept only for custom)."""
        if self.universe != "custom":
            return []
        return sorted({s.strip().upper() for s in self.symbols if s.strip()})


def _snapshot(session: Session, strategy: Strategy) -> StrategyConfigVersion:
    latest = (
        session.query(func.max(StrategyConfigVersion.version_no))
        .filter(StrategyConfigVersion.strategy_id == strategy.id)
        .scalar()
        or 0
    )
    version = StrategyConfigVersion(
        strategy_id=strategy.id,
        version_no=latest + 1,
        snapshot=json.dumps(_serialize(strategy)),
    )
    session.add(version)
    session.flush()
    return version


def _serialize(s: Strategy) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "enabled": s.enabled,
        "template": bool(s.template),
        "mode": s.mode or "shadow",
        "enabled_at": iso_utc(s.enabled_at),
        "asset_class": s.asset_class,
        "universe": s.universe,
        "basket_id": s.basket_id,
        "symbols": json.loads(s.symbols) if s.symbols else [],
        "rank_by": s.rank_by,
        "top_n": s.top_n,
        "rank_enabled": s.rank_enabled,
        "preset": s.preset,
        "params": json.loads(s.params),
        "sizing_usd": s.sizing_usd,
        "sleeve_usd": s.sleeve_usd,
        "max_positions": s.max_positions,
        "notes": s.notes or "",
        "allow_concurrent_symbol": bool(s.allow_concurrent_symbol),
        "swing_mode": s.swing_mode,
        "ignore_regime": s.ignore_regime,
        # Provenance, so the UI can walk the chain and warn BEFORE a search runs
        # that this strategy is already the Nth generation off the same history.
        "optimized_from_id": s.optimized_from_id,
        "optimized_days": s.optimized_days,
    }


@router.get("/presets")
def presets() -> dict:
    return PRESETS


@router.get("")
def list_strategies(session: Session = Depends(get_session)) -> list[dict]:
    out = []
    for s in session.query(Strategy).order_by(Strategy.id).all():
        row = _serialize(s)
        row["open_trades"] = (
            session.query(func.count(Trade.id))
            .filter(Trade.strategy_id == s.id, Trade.status == "open")
            .scalar()
        )
        row["version"] = (
            session.query(func.max(StrategyConfigVersion.version_no))
            .filter(StrategyConfigVersion.strategy_id == s.id)
            .scalar()
            or 0
        )
        out.append(row)
    return out


def _validate_basket(session: Session, body: StrategyBody) -> None:
    if body.universe == "basket":
        from qt.models import Basket

        if not session.get(Basket, body.basket_id):
            raise HTTPException(status_code=422, detail="Selected basket does not exist.")


@router.post("")
def create_strategy(body: StrategyBody, session: Session = Depends(get_session)) -> dict:
    _validate_basket(session, body)
    strategy = Strategy(
        name=body.name,
        enabled=False,  # always born disabled; enabling is a deliberate act
        asset_class=body.asset_class,
        universe=body.universe,
        basket_id=body.basket_id if body.universe == "basket" else None,
        symbols=json.dumps(body.clean_symbols()),
        rank_by=body.rank_by,
        top_n=body.top_n,
        rank_enabled=body.rank_enabled,
        preset=body.preset,
        params=body.params.model_dump_json(),
        sizing_usd=body.sizing_usd,
        sleeve_usd=body.sleeve_usd,
        max_positions=body.max_positions,
        swing_mode=body.swing_mode,
        ignore_regime=body.ignore_regime,
        notes=body.notes.strip() or None,
        allow_concurrent_symbol=body.allow_concurrent_symbol,
        optimized_from_id=body.optimized_from_id,
        optimized_days=body.optimized_days,
        # `optimized_from_id` is NOT evidence of a search. A CLONE sets it too,
        # to hang the copy in its family tree, and the clone already nulls
        # `optimized_days` for exactly this reason ("no search produced this
        # one"). Stamping the timestamp off the parent link alone therefore gave
        # every copy an optimisation date it never had, and `optimizer_lineage`
        # reads it straight into the ancestry chain. The two fields now agree:
        # both are set only when a real search stands behind the row.
        optimized_at=(
            datetime.now(timezone.utc)
            if body.optimized_from_id and body.optimized_days
            else None
        ),
    )
    session.add(strategy)
    session.flush()
    _snapshot(session, strategy)
    session.add(AuditLog(category="strategy", message=f"Created strategy '{body.name}'"))
    return _serialize(strategy)


@router.put("/{strategy_id}")
def update_strategy(
    strategy_id: int, body: StrategyBody, session: Session = Depends(get_session)
) -> dict:
    strategy = session.get(Strategy, strategy_id)
    if not strategy:
        raise HTTPException(status_code=404, detail="Strategy not found.")
    _refuse_if_template(strategy, "edited")
    _validate_basket(session, body)
    before = {k: v for k, v in _serialize(strategy).items() if k not in ("notes", "version")}
    previous_notes = strategy.notes
    strategy.name = body.name
    strategy.asset_class = body.asset_class
    strategy.universe = body.universe
    strategy.basket_id = body.basket_id if body.universe == "basket" else None
    strategy.symbols = json.dumps(body.clean_symbols())
    strategy.rank_by = body.rank_by
    strategy.top_n = body.top_n
    strategy.rank_enabled = body.rank_enabled
    strategy.preset = body.preset
    strategy.params = body.params.model_dump_json()
    strategy.sizing_usd = body.sizing_usd
    strategy.sleeve_usd = body.sleeve_usd
    strategy.max_positions = body.max_positions
    strategy.swing_mode = body.swing_mode
    strategy.ignore_regime = body.ignore_regime
    strategy.notes = body.notes.strip() or None
    strategy.allow_concurrent_symbol = body.allow_concurrent_symbol

    # A config version exists so every trade can point at the settings that
    # produced it. Notes change no behaviour, so jotting one down must not mint a
    # version — that would put a "v124" in the journal for a change that altered
    # nothing, and make the config history unreadable exactly when you need it.
    # Compare everything EXCEPT the notes.
    after = {k: v for k, v in _serialize(strategy).items() if k not in ("notes", "version")}
    if after != before:
        _snapshot(session, strategy)
        session.add(
            AuditLog(category="strategy", message=f"Updated strategy '{body.name}' (new config version)")
        )
    elif (strategy.notes or "") != (previous_notes or ""):
        session.add(AuditLog(category="strategy", message=f"Notes updated on '{body.name}'"))
    return _serialize(strategy)


def _refuse_if_template(strategy: Strategy, verb: str) -> None:
    """Templates are shipped reference configurations, not strategies you own.

    Enabling is the one the user asked for, but editing and deleting are refused
    for the same reason: a template that drifts stops being a fixed starting
    point, and one that can be deleted leaves the reference set incomplete with
    no way back short of a reinstall. Clone is the only affordance, and the clone
    is an ordinary strategy with no restrictions at all."""
    if strategy.template:
        raise HTTPException(
            status_code=400,
            detail=(
                f"'{strategy.name}' is a template and cannot be {verb}. "
                "Use Clone to make your own copy, then change that."
            ),
        )


@router.post("/{strategy_id}/toggle")
def toggle_strategy(strategy_id: int, session: Session = Depends(get_session)) -> dict:
    strategy = session.get(Strategy, strategy_id)
    if not strategy:
        raise HTTPException(status_code=404, detail="Strategy not found.")
    _refuse_if_template(strategy, "enabled")
    strategy.enabled = not strategy.enabled
    if strategy.enabled:
        # Stamped on the way ON only: "when did this go live" is the question the
        # fidelity report asks, and a pause should not erase the answer.
        strategy.enabled_at = datetime.now(timezone.utc)
    state = "ENABLED" if strategy.enabled else "paused"
    session.add(AuditLog(category="strategy", message=f"Strategy '{strategy.name}' {state}"))
    return _serialize(strategy)


# How much PAPER history a strategy must have before it may be promoted to live.
# Not a quality bar — nothing here judges whether the strategy is any good, and
# it deliberately does not require the record to be PROFITABLE. Werner's own
# measurements this session found seven mechanisms that beat nothing, so a
# profit filter would mostly select for luck, and "20 winning paper trades" is a
# number a bad strategy reaches by accident.
#
# What it does require is that this exact config has been THROUGH the machinery:
# entries filled, exits fired, reconciliation seen it. Every serious bug found on
# 2026-08-10 — an exit that liquidated another strategy's lot, a P&L path that
# could not book a loss, dust that reconciliation could not clear — surfaced only
# because trades were actually running. A strategy that has never placed an order
# has not tested the code it is about to trust with real money.
LIVE_MIN_CLOSED_TRADES = 20
LIVE_MIN_DAYS_RUNNING = 7


# Fields of a config snapshot that change no trading behaviour. A version that
# differs from the current one ONLY in these still counts towards the paper
# track record — renaming a strategy must not reset its 20 trades.
_COSMETIC_FIELDS = frozenset({
    "id", "name", "enabled", "template", "mode", "enabled_at", "notes", "version",
    "optimized_from_id", "optimized_days",
})


def _behaviour(snapshot: dict) -> dict:
    return {k: v for k, v in snapshot.items() if k not in _COSMETIC_FIELDS}


def _same_config_version_ids(session: Session, strategy: Strategy) -> list[int]:
    """Config versions of this strategy that trade EXACTLY like its current
    settings (same everything except cosmetic fields)."""
    current = _behaviour(_serialize(strategy))
    ids: list[int] = []
    for vid, snap in (
        session.query(StrategyConfigVersion.id, StrategyConfigVersion.snapshot)
        .filter(StrategyConfigVersion.strategy_id == strategy.id)
        .all()
    ):
        try:
            if _behaviour(json.loads(snap)) == current:
                ids.append(vid)
        except (TypeError, ValueError):
            continue
    return ids


def live_promotion_blocker(session: Session, strategy: Strategy) -> str | None:
    """Why this strategy may NOT go live yet, or None if it may.

    Deliberately counts trades in PAPER only. Shadow fills are assumptions — the
    execution layer never ran — so shadow history proves nothing about whether
    this strategy's orders actually fill.

    And only trades made under the CURRENT config (any version that trades the
    same way). Counting every paper trade the strategy id ever made let an edit
    to its exits or sizing go straight to live on the strength of a record the
    new config never earned."""
    version_ids = _same_config_version_ids(session, strategy)
    same_config = Trade.config_version_id.in_(version_ids) if version_ids else false()
    closed = (
        session.query(func.count(Trade.id))
        .filter(
            Trade.strategy_id == strategy.id,
            Trade.mode == "paper",
            Trade.status == "closed",
            same_config,
        )
        .scalar()
    ) or 0
    if closed < LIVE_MIN_CLOSED_TRADES:
        return (
            f"'{strategy.name}' has {closed} closed paper trade(s) with its current "
            f"settings; {LIVE_MIN_CLOSED_TRADES} are required before it can go live. "
            "This is not a check on whether the strategy is any good — it is a check "
            "that this config has actually been through the order path, because bugs "
            "there only surface once trades run. Trades made before its last "
            "settings change do not count."
        )

    first = (
        session.query(func.min(Trade.entry_at))
        .filter(
            Trade.strategy_id == strategy.id,
            Trade.mode == "paper",
            Trade.status != "rejected",
            same_config,
        )
        .scalar()
    )
    if first is not None:
        started = first if first.tzinfo else first.replace(tzinfo=timezone.utc)
        days = (datetime.now(timezone.utc) - started).days
        if days < LIVE_MIN_DAYS_RUNNING:
            return (
                f"'{strategy.name}' has only been trading on paper with its current "
                f"settings for {days} day(s); {LIVE_MIN_DAYS_RUNNING} are required. "
                "Twenty trades in an afternoon is one market condition, not a track record."
            )
    return None


class ModeBody(BaseModel):
    mode: str
    # Required to move to a HOTTER mode. Not a nag: it is the one place a
    # strategy starts spending differently, and the UI can put the consequence
    # in front of you before the request is sent.
    confirm: bool = False


@router.post("/{strategy_id}/mode")
def set_strategy_mode(
    strategy_id: int, body: ModeBody, session: Session = Depends(get_session)
) -> dict:
    """Move ONE strategy between shadow, paper and live.

    DELIBERATELY NOT PART OF `StrategyBody`. Mode is the only field that decides
    whether real money moves, and every ordinary save would otherwise be able to
    change it — including the optimizer's "save as draft", which constructs a
    whole StrategyBody from a search result. A knob that dangerous does not
    belong on the same form as the trailing-stop percentage.

    Cooling DOWN is always allowed and never needs confirming: reaching for the
    brake must never be the thing that asks you an extra question. Heating UP
    needs `confirm`.
    """
    strategy = session.get(Strategy, strategy_id)
    if not strategy:
        raise HTTPException(status_code=404, detail="Strategy not found.")
    _refuse_if_template(strategy, "switched between modes")

    want = (body.mode or "").strip().lower()
    if want not in STRATEGY_MODES:
        raise HTTPException(
            status_code=422, detail=f"Mode must be one of {list(STRATEGY_MODES)}."
        )
    if want == "live":
        # ALL the reasons at once, not the first one. The two gates are fixed in
        # very different ways — adding credentials takes a minute, building a
        # paper track record takes a week — so reporting them one at a time sends
        # you off to do the quick one and only then tells you about the long one.
        blockers = []
        if not live_available(session):
            blockers.append(
                "No live Alpaca credentials are stored, so this strategy could not "
                "place a live order even if it were set to live. Add them under "
                "Setup — live and paper keys are different, and QT verifies them "
                "against Alpaca's live endpoint before storing them."
            )
        record = live_promotion_blocker(session, strategy)
        if record:
            blockers.append(record)
        if blockers:
            raise HTTPException(
                status_code=409,
                detail=(
                    " ".join(blockers)
                    + " (Storing keys does not start live trading on its own: this "
                    "strategy's mode and the master engine mode are both still "
                    "required, each with a confirmation.)"
                ),
            )

    current = strategy.mode or "shadow"
    if want == current:
        return _serialize(strategy)
    heating = MODE_RANK.get(want, 0) > MODE_RANK.get(current, 0)
    if heating and not body.confirm:
        raise HTTPException(
            status_code=428,
            detail=(
                f"Moving '{strategy.name}' from {current} to {want} makes it place "
                f"{'real' if want == 'live' else 'simulated broker'} orders. Confirm to proceed."
            ),
        )

    strategy.mode = want
    session.add(AuditLog(
        category="strategy",
        message=f"Strategy '{strategy.name}' mode {current.upper()} -> {want.upper()}",
        detail=("promoted" if heating else "cooled down"),
    ))
    return _serialize(strategy)


@router.delete("/{strategy_id}")
def delete_strategy(strategy_id: int, session: Session = Depends(get_session)) -> dict:
    strategy = session.get(Strategy, strategy_id)
    if not strategy:
        raise HTTPException(status_code=404, detail="Strategy not found.")
    _refuse_if_template(strategy, "deleted")
    any_trades = (
        session.query(func.count(Trade.id)).filter(Trade.strategy_id == strategy_id).scalar()
    )
    if any_trades:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Strategy has {any_trades} trade(s) in the journal — history is never deleted. "
                "Pause the strategy instead."
            ),
        )
    session.query(StrategyConfigVersion).filter(
        StrategyConfigVersion.strategy_id == strategy_id
    ).delete()
    session.add(AuditLog(category="strategy", message=f"Deleted strategy '{strategy.name}' (no trades)"))
    session.delete(strategy)
    return {"ok": True}


def _snapshot_price(snap: dict) -> float | None:
    """Best current price from an Alpaca snapshot: last trade, else today's bar."""
    price = (snap.get("latestTrade") or {}).get("p") or (snap.get("dailyBar") or {}).get("c")
    try:
        return float(price) if price else None
    except (TypeError, ValueError):
        return None


@router.get("/{strategy_id}/holdings")
async def strategy_holdings(strategy_id: int, session: Session = Depends(get_session)) -> dict:
    """The open positions this strategy currently holds, with best-effort live
    prices for unrealized P&L. Degrades gracefully to entry data when the broker
    is unreachable (current_price stays null)."""
    strategy = session.get(Strategy, strategy_id)
    if not strategy:
        raise HTTPException(status_code=404, detail="Strategy not found.")

    trades = (
        session.query(Trade)
        .filter(Trade.strategy_id == strategy_id, Trade.status == "open")
        .order_by(Trade.entry_at)
        .all()
    )
    rows = [
        {
            "symbol": t.symbol,
            "asset_class": t.asset_class,
            "mode": t.mode,
            "qty": t.qty,
            "entry_price": t.entry_price,
            "notional": t.notional,
            "entry_at": iso_utc(t.entry_at),
            "current_price": None,
            "market_value": None,
            "unrealized_pnl": None,
            "unrealized_pct": None,
        }
        for t in trades
    ]

    # Live prices for unrealized P&L — best effort. A strategy is single
    # asset-class, so one batched snapshot call covers all its symbols.
    if rows:
        client = get_client(session)
        if client is not None:
            symbols = sorted({r["symbol"] for r in rows})
            is_stock = strategy.asset_class == "stock"
            try:
                snaps = await (client.stock_snapshots(symbols) if is_stock else client.crypto_snapshots(symbols))
            except Exception:  # noqa: BLE001 — never fail the holdings view on a price hiccup
                snaps = {}
            for r in rows:
                price = _snapshot_price(snaps.get(r["symbol"]) or {})
                if price and r["entry_price"]:
                    r["current_price"] = price
                    r["market_value"] = round(price * r["qty"], 2)
                    r["unrealized_pnl"] = round((price - r["entry_price"]) * r["qty"], 2)
                    r["unrealized_pct"] = round((price / r["entry_price"] - 1) * 100, 2)

    total_cost = sum((r["notional"] or 0) for r in rows)
    total_value = sum((r["market_value"] or 0) for r in rows if r["market_value"] is not None)
    total_pnl = sum((r["unrealized_pnl"] or 0) for r in rows if r["unrealized_pnl"] is not None)
    return {
        "strategy_id": strategy_id,
        "holdings": rows,
        "total_cost": round(total_cost, 2),
        "total_value": round(total_value, 2),
        "total_unrealized_pnl": round(total_pnl, 2),
    }


@router.get("/{strategy_id}/last-run")
def strategy_last_run(strategy_id: int, session: Session = Depends(get_session)) -> dict:
    """The engine's most recent entry-cycle decision trace for this strategy — a
    debug view of what it looked at and why it did (or didn't) buy. In-memory, so
    it's empty until the engine has run at least one cycle since startup."""
    strategy = session.get(Strategy, strategy_id)
    if not strategy:
        raise HTTPException(status_code=404, detail="Strategy not found.")
    from qt.services.engine import get_last_run

    trace = get_last_run(strategy_id)
    if trace is None:
        return {"ran": False, "enabled": strategy.enabled}
    return {"ran": True, **trace}


@router.get("/{strategy_id}/ranking")
async def strategy_ranking(strategy_id: int, session: Session = Depends(get_session)) -> dict:
    """The live top-N ranking of a ranked strategy's pool — every symbol with its
    rank and metric, so you can see which make the cut and which (like a name you
    expected) don't. Only meaningful for ranked universes."""
    strategy = session.get(Strategy, strategy_id)
    if not strategy:
        raise HTTPException(status_code=404, detail="Strategy not found.")

    from qt.services.engine import _RANK_LABELS, rank_pool

    if not (strategy.rank_enabled or strategy.universe == "basket"):
        reason = (
            "This strategy uses the scanner, which already surfaces the day's top movers — there's no fixed pool to rank."
            if strategy.universe in ("scanner", "both")
            else "Ranking is off — this strategy considers the whole list, so there's no top-N cut. "
            "Turn on “Rank & take top N” to rank."
        )
        return {"ranked": False, "reason": reason}

    result: dict = {
        "ranked": True,
        "rank_by": strategy.rank_by,
        "rank_label": _RANK_LABELS.get(strategy.rank_by, strategy.rank_by),
        "top_n": strategy.top_n,
        "rows": [],
        "error": None,
    }
    client = get_client(session)
    if client is None:
        result["error"] = "Alpaca isn't connected, so the live ranking can't be computed."
        return result
    try:
        result["rows"] = await rank_pool(session, client, strategy)
    except Exception as exc:  # noqa: BLE001 — never fail the view on a price hiccup
        result["error"] = f"Couldn't compute the ranking right now: {exc}"
    return result
