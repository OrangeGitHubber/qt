"""Fixes from the 2026-12-17 review of the live-mode series.

Each test pins one way the live book could be left unmanaged, mislabelled or
unreachable while paper looked fine:

  * force-close sold a live position through the PAPER client
  * with no paper keys the tick returned before managing live exits
  * the panic button stopped at the first paper error and never reached live,
    and marked trades closed even when their sell failed
  * live keys could be deleted with live positions still open
  * live trades were stamped with the paper account number
  * P&L and the Slack summaries showed only the master switch's book
  * the paper track record for going live counted trades from an older config
"""

from unittest.mock import AsyncMock, patch

import pytest

from qt import security
from qt.broker.alpaca import (
    LIVE_BASE_URL,
    LIVE_SECRET_KEY_ID,
    LIVE_SECRET_KEY_SECRET,
    PAPER_BASE_URL,
    SECRET_KEY_ID,
    SECRET_KEY_SECRET,
    AlpacaClient,
    AlpacaError,
)
from qt.db import session_scope
from qt.models import Strategy, Trade
from qt.settings_service import get_setting, set_setting

TAG = "LBF"  # every symbol here starts with it, so cleanup is exact


def _keys(paper: bool, live: bool) -> None:
    with session_scope() as s:
        for k, v, on in (
            (SECRET_KEY_ID, "paper-id", paper), (SECRET_KEY_SECRET, "paper-secret", paper),
            (LIVE_SECRET_KEY_ID, "live-id", live), (LIVE_SECRET_KEY_SECRET, "live-secret", live),
        ):
            if on:
                security.set_secret(s, k, v)
            else:
                security.delete_secret(s, k)


@pytest.fixture()
def clean():
    with session_scope() as s:
        s.query(Trade).filter(Trade.status == "open").delete(synchronize_session=False)
    yield
    with session_scope() as s:
        s.query(Trade).filter(Trade.symbol.like(f"{TAG}%")).delete(synchronize_session=False)
        set_setting(s, "engine_mode", "off")
    _keys(False, False)


def _trade(mode: str, symbol: str, status: str = "open", **kw) -> int:
    with session_scope() as s:
        sid = kw.pop("strategy_id", None)
        if sid is None:
            # Our own strategy: other files delete every strategy, so borrowing
            # "the first one" breaks depending on test order.
            own = s.query(Strategy).filter(Strategy.name == f"{TAG} holder").first()
            if own is None:
                own = Strategy(name=f"{TAG} holder", asset_class="stock", universe="custom",
                               params='{"entry": {}, "exit": {}}')
                s.add(own)
                s.flush()
            sid = own.id
        row = Trade(strategy_id=sid, mode=mode, symbol=symbol, asset_class="stock",
                    qty=1, notional=100, status=status, entry_price=100.0, **kw)
        s.add(row)
        s.flush()
        return row.id


# ── force-close ──────────────────────────────────────────────────────────────
def test_force_close_sells_a_live_trade_through_the_live_account(client, clean):
    _keys(True, True)
    tid = _trade("live", f"{TAG}FC")
    used: list[str] = []

    async def _close(session, cl, trade, price, reason, market=False):
        used.append(cl.base_url)
        return True

    with patch("qt.services.execution.close_trade", _close), \
            patch.object(AlpacaClient, "stock_snapshots", AsyncMock(return_value={})):
        r = client.post(f"/api/engine/positions/{tid}/close")
    assert r.status_code == 200, r.text
    assert used == [LIVE_BASE_URL]


def test_force_close_of_a_live_trade_without_live_keys_refuses(client, clean):
    _keys(True, False)
    tid = _trade("live", f"{TAG}FN")
    with patch("qt.services.execution.close_trade", AsyncMock(return_value=True)) as close:
        r = client.post(f"/api/engine/positions/{tid}/close")
    assert r.status_code == 503, r.text
    close.assert_not_called()


# ── tick with no paper keys ──────────────────────────────────────────────────
async def test_live_exits_run_when_only_live_keys_are_stored(clean):
    from qt.services import engine

    _keys(False, True)
    _trade("live", f"{TAG}TK")
    with session_scope() as s:
        set_setting(s, "engine_mode", "live")
    exits = AsyncMock()
    with patch.multiple(
        AlpacaClient,
        account=AsyncMock(return_value={"equity": "1000", "account_number": "LIVE-1"}),
        clock=AsyncMock(return_value={"is_open": True, "next_close": "2099-01-01T21:00:00Z"}),
    ), patch.object(engine, "_consider_entries", AsyncMock()), \
            patch.object(engine, "_manage_exits", exits):
        await engine.tick()
    calls = {c.args[2]: c.args[1].base_url for c in exits.call_args_list}
    assert calls.get("live") == LIVE_BASE_URL, calls
    with session_scope() as s:
        # Read from the live account, so it tags LIVE trades — never the paper tag.
        assert get_setting(s, "live_account_id") == "LIVE-1"
        assert get_setting(s, "current_account_id") in (None, "")


# ── the panic button ─────────────────────────────────────────────────────────
def test_a_paper_failure_does_not_stop_the_live_book_being_flattened(client, clean):
    _keys(True, True)
    _trade("live", f"{TAG}LL")
    _trade("paper", f"{TAG}PP")
    closed: list[str] = []

    async def _list(self):
        if self.base_url == PAPER_BASE_URL:
            raise AlpacaError(500, "paper is down")
        return [{"symbol": f"{TAG}LL", "qty": "1", "current_price": "101"}]

    async def _close(self, symbol, qty=None):
        closed.append(symbol)
        return {}

    with patch.object(AlpacaClient, "list_positions", _list), \
            patch.object(AlpacaClient, "close_position", _close):
        r = client.post("/api/broker/liquidate", json={"include_orphans": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert closed == [f"{TAG}LL"]
    assert body["ok"] is False and any("[paper]" in e for e in body["errors"]), body
    with session_scope() as s:
        rows = {t.mode: t.status for t in s.query(Trade).filter(Trade.symbol.like(f"{TAG}%"))}
    assert rows == {"live": "closed", "paper": "open"}, rows


def test_a_trade_whose_sell_failed_is_not_marked_closed(client, clean):
    _keys(True, False)
    _trade("paper", f"{TAG}F1")
    _trade("paper", f"{TAG}F2")

    async def _list(self):
        return [{"symbol": f"{TAG}F1", "qty": "1", "current_price": "99"},
                {"symbol": f"{TAG}F2", "qty": "1", "current_price": "99"}]

    async def _close(self, symbol, qty=None):
        if symbol == f"{TAG}F2":
            raise AlpacaError(403, "rejected")
        return {}

    with patch.object(AlpacaClient, "list_positions", _list), \
            patch.object(AlpacaClient, "close_position", _close):
        body = client.post("/api/broker/liquidate", json={}).json()
    assert body["trades_reconciled"] == 1 and body["ok"] is False, body
    with session_scope() as s:
        rows = {t.symbol: t.status for t in s.query(Trade).filter(Trade.symbol.like(f"{TAG}%"))}
    assert rows == {f"{TAG}F1": "closed", f"{TAG}F2": "open"}, rows


def test_liquidation_runs_with_only_live_keys(client, clean):
    _keys(False, True)
    _trade("live", f"{TAG}OL")
    with patch.object(AlpacaClient, "list_positions",
                      AsyncMock(return_value=[{"symbol": f"{TAG}OL", "qty": "1", "current_price": "100"}])), \
            patch.object(AlpacaClient, "close_position", AsyncMock(return_value={})):
        r = client.post("/api/broker/liquidate", json={})
    assert r.status_code == 200, r.text
    assert r.json()["books"] == ["live"] and r.json()["positions_closed"] == 1


def test_open_live_trades_with_no_live_keys_are_reported_not_ignored(client, clean):
    _keys(True, False)
    _trade("live", f"{TAG}ST")
    with patch.object(AlpacaClient, "list_positions", AsyncMock(return_value=[])):
        body = client.post("/api/broker/liquidate", json={}).json()
    assert body["ok"] is False
    assert any("[live]" in e and "NOT flattened" in e for e in body["errors"]), body


# ── deleting the live keys ───────────────────────────────────────────────────
def test_live_keys_cannot_be_dropped_silently_with_live_positions_open(client, clean):
    _keys(True, True)
    _trade("live", f"{TAG}DK")
    r = client.delete("/api/setup/alpaca/live")
    assert r.status_code == 409 and "1 LIVE position" in r.json()["detail"], r.text
    with session_scope() as s:
        assert security.get_secret(s, LIVE_SECRET_KEY_ID) is not None
    r = client.delete("/api/setup/alpaca/live?force=true")
    assert r.status_code == 200, r.text
    with session_scope() as s:
        assert security.get_secret(s, LIVE_SECRET_KEY_ID) is None


def test_live_keys_delete_freely_when_nothing_live_is_open(client, clean):
    _keys(True, True)
    assert client.delete("/api/setup/alpaca/live").status_code == 200


# ── account tagging ──────────────────────────────────────────────────────────
def test_each_book_is_tagged_with_its_own_account(clean):
    from qt.broker.factory import account_tag

    with session_scope() as s:
        set_setting(s, "current_account_id", "PAPER-1")
        set_setting(s, "live_account_id", "LIVE-1")
        assert account_tag(s, "live") == "LIVE-1"
        assert account_tag(s, "paper") == "PAPER-1"
        assert account_tag(s, "shadow") == "PAPER-1"


def test_the_paper_equity_chart_shows_no_live_trades(clean):
    from datetime import datetime, timezone

    from qt.services.scoreboard import _trades_by_day
    from qt.services.calendar import et_day

    now = datetime.now(timezone.utc)
    _trade("paper", f"{TAG}SP", entry_at=now, account_id="PAPER-1")
    # Stamped with the paper number, as live trades were before the fix.
    _trade("live", f"{TAG}SL", entry_at=now, account_id="PAPER-1")
    with session_scope() as s:
        out = _trades_by_day(s, [et_day(now)], "PAPER-1")
    syms = {r["symbol"] for day in out.values() for r in day}
    assert f"{TAG}SP" in syms and f"{TAG}SL" not in syms, syms


def test_open_positions_list_includes_the_live_account(client, clean):
    with session_scope() as s:
        set_setting(s, "current_account_id", "PAPER-1")
        set_setting(s, "live_account_id", "LIVE-1")
    _trade("paper", f"{TAG}VP", account_id="PAPER-1")
    _trade("live", f"{TAG}VL", account_id="LIVE-1")
    _trade("paper", f"{TAG}VO", account_id="OLD-ACCT")
    syms = {p["symbol"] for p in client.get("/api/engine/positions").json()["positions"]}
    assert {f"{TAG}VP", f"{TAG}VL"} <= syms and f"{TAG}VO" not in syms, syms


# ── P&L and summaries cover every book ───────────────────────────────────────
def test_strategy_pnl_can_show_a_book_other_than_the_master(client, clean):
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    with session_scope() as s:
        set_setting(s, "engine_mode", "live")
    _trade("paper", f"{TAG}PN", status="closed", exit_at=now, exit_price=110.0, pnl=10.0)
    _trade("live", f"{TAG}LN", status="closed", exit_at=now, exit_price=95.0, pnl=-5.0)
    default = client.get("/api/engine/strategy-pnl").json()
    assert default["mode"] == "live" and {"paper", "live"} <= set(default["modes"]), default
    paper = client.get("/api/engine/strategy-pnl?mode=paper").json()
    assert paper["mode"] == "paper" and paper["realized_total"] >= 10.0, paper
    daily = client.get("/api/engine/strategy-pnl-daily?mode=paper&days=0").json()
    assert daily["mode"] == "paper"


async def test_daily_summary_reports_every_active_book(clean):
    from datetime import datetime, timezone

    from qt.services import jobs, notify

    now = datetime.now(timezone.utc)
    with session_scope() as s:
        set_setting(s, "engine_mode", "live")
    _trade("paper", f"{TAG}DP", status="closed", entry_at=now, exit_at=now, pnl=3.0)
    _trade("live", f"{TAG}DL", status="closed", entry_at=now, exit_at=now, pnl=-2.0)
    sent: list[str] = []

    async def _slack(session, text):
        sent.append(text)
        return True

    with patch.object(notify, "slack", _slack), \
            patch.object(notify, "category_enabled", lambda s, k: k == "daily_summary"):
        await jobs.daily_summary()
    assert len(sent) == 1, sent
    assert "*paper*" in sent[0] and "*live*" in sent[0], sent[0]


# ── the live promotion gate follows the config ───────────────────────────────
def _new_strategy(client, name: str) -> int:
    r = client.post("/api/strategies", json={
        "name": name, "asset_class": "stock", "universe": "custom", "symbols": ["AAA"],
        "preset": "custom",
        "params": {"entry": {"min_day_gain_pct": 3.0}, "exit": {"stop_loss_pct": 4}},
        "sizing_usd": 100, "sleeve_usd": 1000, "max_positions": 3,
        "swing_mode": True, "ignore_regime": True,
    })
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _history(sid: int) -> None:
    from datetime import datetime, timedelta, timezone

    from qt.api.strategies import LIVE_MIN_CLOSED_TRADES, LIVE_MIN_DAYS_RUNNING
    from qt.services.engine import _latest_version_id

    start = datetime.now(timezone.utc) - timedelta(days=LIVE_MIN_DAYS_RUNNING + 1)
    with session_scope() as s:
        vid = _latest_version_id(s, sid)
    for i in range(LIVE_MIN_CLOSED_TRADES):
        _trade("paper", f"{TAG}H", status="closed", strategy_id=sid,
               config_version_id=vid, entry_at=start, exit_at=start, pnl=1.0)


def _edit(client, sid: int, **changes) -> None:
    row = next(r for r in client.get("/api/strategies").json() if r["id"] == sid)
    body = {k: row[k] for k in (
        "name", "asset_class", "universe", "basket_id", "symbols", "rank_by", "top_n",
        "rank_enabled", "preset", "params", "sizing_usd", "sleeve_usd", "max_positions",
        "swing_mode", "ignore_regime", "notes", "allow_concurrent_symbol",
    )}
    body.update(changes)
    r = client.put(f"/api/strategies/{sid}", json=body)
    assert r.status_code == 200, r.text


def _blocker(sid: int):
    from qt.api.strategies import live_promotion_blocker

    with session_scope() as s:
        return live_promotion_blocker(s, s.get(Strategy, sid))


def test_changing_the_config_resets_the_paper_track_record(client, clean):
    sid = _new_strategy(client, f"{TAG} gate-edit")
    _history(sid)
    assert _blocker(sid) is None
    _edit(client, sid, sizing_usd=250)
    reason = _blocker(sid)
    assert reason and "current settings" in reason, reason


def test_renaming_does_not_reset_the_paper_track_record(client, clean):
    sid = _new_strategy(client, f"{TAG} gate-rename")
    _history(sid)
    _edit(client, sid, name=f"{TAG} gate-renamed")
    assert _blocker(sid) is None


async def test_open_trade_stamps_a_live_trade_with_the_live_account(clean):
    """The path every real entry takes. Driven through the rejection branch
    (a sub-$1 market order) so no broker order is involved — the tag is
    computed before any branch, so this is the same stamp a filled trade gets."""
    from qt.services import execution
    from qt.services.engine import Candidate

    with session_scope() as s:
        set_setting(s, "current_account_id", "PAPER-1")
        set_setting(s, "live_account_id", "LIVE-1")
        strat = Strategy(
            name=f"{TAG} opener", asset_class="stock", universe="custom",
            params='{"entry": {}, "exit": {}, "execution": {"market_orders": true}}',
            sizing_usd=0.5,
        )
        s.add(strat)
        s.flush()
        cand = Candidate(symbol=f"{TAG}OT", asset_class="stock", price=10.0, change_pct=5.0)
        await execution.open_trade(s, AsyncMock(), strat, None, "live", cand, "test")
    with session_scope() as s:
        row = s.query(Trade).filter(Trade.symbol == f"{TAG}OT").one()
        assert row.mode == "live" and row.account_id == "LIVE-1", (row.mode, row.account_id)
        s.query(Trade).filter(Trade.symbol == f"{TAG}OT").delete(synchronize_session=False)
        s.query(Strategy).filter(Strategy.name == f"{TAG} opener").delete(synchronize_session=False)
