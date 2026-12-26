"""The daily trend vote: buy above most of the 30-80 day averages, sell below most.

The rule has to mean the same thing in three places (live entry, live exit, both
replay loops), read COMPLETED days only, and never act on a reading it does not have.
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from qt.api.backtest import _needs_warmup, _uses_daily_only_signals, daily_signal_names, warmup_days_for
from qt.api.strategies import StrategyParams
from qt.services import stats
from qt.services.backtest import run_backtest, run_portfolio_backtest
from qt.services.engine import (
    ET,
    MACD_LOOKBACK_DAYS,
    RISK_DEFAULTS,
    Candidate,
    _apply_daily_signals,
    _daily_exit_signals,
    _daily_lookback_days,
    evaluate_entry,
    evaluate_exit,
)
from qt.services.starter_strategies import STARTER_STRATEGIES

NOW = datetime.now(timezone.utc)
ENTRY = {"entry": {"require_trend_up": True}, "exit": {"stop_loss_pct": 20}}
EXIT = {"entry": {}, "exit": {"stop_loss_pct": 20, "exit_on_trend_down": True}}
BOTH = {"entry": {"require_trend_up": True}, "exit": {"stop_loss_pct": 50, "exit_on_trend_down": True}}
RISK = dict(RISK_DEFAULTS, max_total_exposure_usd=1e9, max_daily_loss_usd=1e9, max_daily_loss_pct=100)


def _bars(closes, end=None):
    """Daily bars whose LAST bar is `end` (default: yesterday, i.e. completed)."""
    end = end or (NOW - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    n = len(closes)
    return [
        {"t": (end - timedelta(days=n - 1 - i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
         "o": c, "h": c, "l": c, "c": c, "v": 1000, "vw": c}
        for i, c in enumerate(closes)
    ]


# ── the vote ───────────────────────────────────────────────────────────────

def test_vote_counts_each_average_separately():
    assert stats.trend_votes([100 + i for i in range(80)]) == 6
    assert stats.trend_votes([200 - i for i in range(80)]) == 0
    # High long ago, low since, small bounce: above the short averages only.
    mixed = [200.0] * 35 + [100.0] * 44 + [110.0]
    want = sum(110 > sum(mixed[-n:]) / n for n in (30, 40, 50, 60, 70, 80))
    assert want == 2 and stats.trend_votes(mixed) == want


def test_vote_needs_history_for_the_longest_average():
    assert stats.trend_votes([100 + i for i in range(79)]) is None


# ── entry / exit rules ─────────────────────────────────────────────────────

def _enter(votes, params=ENTRY):
    return evaluate_entry(params, Candidate("BTC/USD", "crypto", 100, 0.0, trend_votes=votes), NOW.astimezone(ET))


def test_entry_needs_four_votes_and_fails_closed():
    assert _enter(4)[0] and "trend up (above 4 of 6" in _enter(4)[1]
    assert not _enter(3)[0] and "trend not up" in _enter(3)[1]
    assert not _enter(None)[0] and "not enough daily history" in _enter(None)[1]


def test_entry_ignores_the_vote_when_the_rule_is_off():
    assert _enter(0, {"entry": {}, "exit": {}})[0]


def _exit(votes, params=EXIT):
    return evaluate_exit(params, False, 100, NOW - timedelta(days=3), 100, 100, None, NOW, False,
                         is_crypto=True, trend_votes=votes)


def test_exit_at_two_votes_but_three_changes_nothing():
    assert _exit(2) == (True, "trend turned down — above only 2 of 6 daily averages")
    assert _exit(3)[0] is False


def test_a_missing_vote_never_sells_and_off_means_off():
    assert _exit(None)[0] is False
    assert _exit(0, ENTRY)[0] is False


# ── live wiring ────────────────────────────────────────────────────────────

class _Client:
    def __init__(self, bars):
        self.bars, self.starts = bars, []

    async def historical_bars(self, symbols, asset_class, timeframe, start):
        self.starts.append(start)
        return {s: self.bars for s in symbols}


def _with_today(closes, today):
    return _bars(closes) + _bars([today], NOW.replace(hour=0, minute=0, second=0, microsecond=0))


async def test_live_entry_vote_uses_completed_days_only():
    # Up-trend through yesterday, a collapse in today's UNFINISHED bar.
    client = _Client(_with_today([100 + i for i in range(90)], 1.0))
    cand = Candidate("BTC/USD", "crypto", 100, 0.0)
    await _apply_daily_signals(client, SimpleNamespace(name="t", asset_class="crypto"), ENTRY, [cand])
    assert cand.trend_votes == 6


async def test_live_exit_vote_reaches_the_open_trade():
    client = _Client(_with_today([200 - i for i in range(90)], 999.0))
    strategy = SimpleNamespace(name="t", asset_class="crypto", params=json.dumps(EXIT))
    session = SimpleNamespace(get=lambda _m, _id: strategy)
    votes = (await _daily_exit_signals(session, client, [SimpleNamespace(id=7, strategy_id=1, symbol="BTC/USD")]))[4]
    assert votes == {7: 0}


@pytest.mark.parametrize("params", [ENTRY, EXIT])
def test_enough_history_is_fetched_for_the_longest_average(params):
    assert _daily_lookback_days(params, want_atr=False) == 170 > MACD_LOOKBACK_DAYS
    assert warmup_days_for(params, "crypto") == 170


@pytest.mark.parametrize("params", [ENTRY, EXIT])
def test_the_backtest_page_knows_it_is_a_daily_signal(params):
    assert _needs_warmup(params) and _uses_daily_only_signals(params)
    assert "the trend rule" in daily_signal_names(params)


# ── replay ─────────────────────────────────────────────────────────────────

FLAT, UP, DOWN = [100.0] * 80, [101.0 + i for i in range(30)], [129.0 - 2 * i for i in range(30)]
SERIES = _bars(FLAT + UP + DOWN)


def _strategy():
    return {"id": 1, "name": "t", "asset_class": "crypto", "swing_mode": False, "sizing_usd": 1000.0,
            "sleeve_usd": 1000.0, "max_positions": 1, "params": BOTH}


def _check(trades):
    assert len(trades) == 1
    assert trades[0]["exit_reason"].startswith("trend turned down")
    # The first up day is only known once it has CLOSED: buying on that bar itself
    # would be reading the future.
    assert trades[0]["entry_at"][:10] == SERIES[len(FLAT) + 1]["t"][:10]


def test_replay_buys_the_trend_and_sells_its_end():
    _check(run_backtest(_strategy(), {"BTC/USD": SERIES}, RISK, spread_pct=0, market="crypto")["trade_list"])


def test_replay_on_intraday_bars_reads_the_daily_series():
    # Starts BEFORE the turn: a first bar has no day-gain baseline and cannot trade,
    # so starting on the turn itself would hide a one-day peek at the future.
    r = run_backtest(_strategy(), {"BTC/USD": SERIES[75:]}, RISK, spread_pct=0, market="crypto",
                     daily_bars_by_symbol={"BTC/USD": SERIES})
    _check(r["trade_list"])


def test_portfolio_replay_follows_the_same_rule():
    r = run_portfolio_backtest([_strategy()], {1: {"BTC/USD": SERIES}}, RISK, starting_cash=5000, spread_pct=0)
    _check(r["trade_list"])


# ── the shipped template ───────────────────────────────────────────────────

def test_template_is_valid_and_lets_the_trend_do_the_selling():
    spec = next(s for s in STARTER_STRATEGIES if "Crypto trend" in s["name"])
    p = StrategyParams(**spec["params"])
    assert p.entry.require_trend_up and p.exit.exit_on_trend_down
    assert p.exit.trailing_stop_pct == 0 and p.exit.take_profit_pct == 0
    assert spec["symbols"] == ["BTC/USD", "ETH/USD"]
    # Room for BOTH coins even when the first fill lands above the quote.
    assert spec["sizing_usd"] * len(spec["symbols"]) * 1.05 <= spec["sleeve_usd"]
