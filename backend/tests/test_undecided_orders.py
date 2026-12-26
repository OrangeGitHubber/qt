"""An order QT stopped watching is not an order that did not fill.

QT waited 6 seconds, cancelled, read the order ONCE and believed it. At the open
Alpaca was still working: these are the real cases, all from the paper account.

    CORD  2026-10-19  sell 29   gave up +6s "pending_new"   26 sold at +12s
    STNE  2026-10-06  sell 8.5  gave up +6s                 sold up to +111s, then
                                                            sold AGAIN from another lot
    SCHW  2026-11-13  sell 6    read "partially_filled 2"   4 more sold 0.4s later
    BHC   2026-10-29  buy  12   journalled "did not fill"   bought at +15s, an orphan

Eight positions could not be sold for months (the journal claimed units that were
gone), twenty existed that no strategy knew of, and three had gone SHORT.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from qt.broker.alpaca import AlpacaClient, AlpacaError
from qt.db import session_scope
from qt.models import Strategy, Trade
from qt.services import engine, execution
from qt.services.engine import Candidate
from qt.services.reconcile import OpenTradeView, OrderView, PositionView, apply_reconciliation, reconcile


@pytest.fixture()
def sid():
    with session_scope() as s:
        strat = Strategy(
            name="undecided", enabled=True, asset_class="stock", universe="scanner", preset="custom",
            params='{"entry":{},"exit":{"stop_loss_pct":4}}', sizing_usd=200, sleeve_usd=1000,
            max_positions=3, swing_mode=False, ignore_regime=False,
        )
        s.add(strat)
        s.flush()
        sid = strat.id
    yield sid
    with session_scope() as s:
        s.query(Trade).filter(Trade.strategy_id == sid).delete()
        s.query(Strategy).filter(Strategy.id == sid).delete()
    execution._exit_attempts.clear()
    execution._undecided_checks.clear()


class Broker:
    """Answers get_order from a script; the last answer repeats."""

    def __init__(self, *states, held="29", symbol="CORD"):
        self.states, self.sent, self.cancels, self.alerts = list(states), [], 0, []
        self.held, self.symbol = held, symbol

    def __enter__(self):
        b = self

        async def submit(self, symbol, qty, side, limit_price, client_order_id, time_in_force="day"):
            b.sent.append((side, qty))
            return {"id": f"o-{len(b.sent)}"}

        async def get(self, order_id):
            state = b.states.pop(0) if len(b.states) > 1 else b.states[0]
            if isinstance(state, Exception):
                raise state
            return {"id": order_id, **state}

        async def cancel(self, order_id):
            b.cancels += 1

        async def slack(session, category, text):
            b.alerts.append(text)

        async def positions(self):
            return [] if b.held is None else [{"symbol": b.symbol, "qty": b.held, "current_price": "5"}]

        self.patches = [
            patch.object(AlpacaClient, "submit_order", submit),
            patch.object(AlpacaClient, "get_order", get),
            patch.object(AlpacaClient, "cancel_order", cancel),
            patch.object(AlpacaClient, "list_positions", positions),
            patch.object(AlpacaClient, "list_orders", AsyncMock(return_value=[])),
            patch("qt.services.execution.notify.slack_cat", slack),
            patch("qt.services.execution.FILL_POLL_SECONDS", (0,)),
            patch("qt.services.execution.SETTLE_POLL_SECONDS", (0, 0)),
        ]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self.patches:
            p.stop()


def _client():
    return AlpacaClient(key_id="k", key_secret="s")


def _own(sid, qty=29.0, **kw):
    with session_scope() as s:
        t = Trade(**{**dict(
            strategy_id=sid, mode="paper", symbol="CORD", asset_class="stock", qty=qty, notional=qty * 5.18,
            status="open", entry_price=5.18, entry_order_id="buy-1", entry_at=datetime.now(timezone.utc),
            high_water=5.18), **kw})
        s.add(t)
        s.flush()
        return t.id


async def _sell(tid):
    with session_scope() as s:  # a fresh session each time: what survives is in the database
        return await execution.close_trade(s, _client(), s.get(Trade, tid), 4.8, "stop-loss")


def _row(tid):
    with session_scope() as s:
        t = s.get(Trade, tid)
        return {k: getattr(t, k) for k in (
            "status", "qty", "entry_price", "exit_price", "exit_order_id", "exit_reason", "pnl", "notional",
            "entry_order_id", "high_water")}


WORKING = {"status": "pending_new", "filled_qty": "0"}
SOLD_26 = {"status": "canceled", "filled_qty": "26", "filled_avg_price": "4.73"}
SOLD_ALL = {"status": "filled", "filled_qty": "29", "filled_avg_price": "4.70"}
NOTHING = {"status": "canceled", "filled_qty": "0"}


# ── selling ──────────────────────────────────────────────────────────────────


async def test_a_fill_that_lands_after_the_cancel_is_booked(sid):
    tid = _own(sid)
    with Broker(WORKING, WORKING, SOLD_26) as b:
        assert await _sell(tid) is False
    row = _row(tid)
    assert (row["status"], row["qty"]) == ("open", pytest.approx(3))
    assert row["exit_order_id"] is None and b.cancels == 1


async def test_partially_filled_is_not_the_final_answer(sid):
    """SCHW: 2 were booked from "partially_filled", and 4 more sold a moment later."""
    tid = _own(sid)
    with Broker({"status": "partially_filled", "filled_qty": "2", "filled_avg_price": "4.7"}, SOLD_ALL):
        assert await _sell(tid) is True
    assert _row(tid)["qty"] == 29 and _row(tid)["status"] == "closed"


async def test_an_undecided_sell_is_never_sent_twice(sid):
    """STNE and MRVI: the second order sold shares belonging to another strategy."""
    tid = _own(sid)
    with Broker(WORKING) as b:
        assert await _sell(tid) is False
        assert _row(tid)["exit_order_id"] == "o-1"
        assert await _sell(tid) is False
        assert await _sell(tid) is False
        assert len(b.sent) == 1, b.sent
    assert _row(tid)["status"] == "open"


async def test_it_closes_at_the_real_price_once_the_broker_decides(sid):
    tid = _own(sid)
    with Broker(WORKING) as b:
        await _sell(tid)
        b.states = [SOLD_ALL]
        assert await _sell(tid) is True
        assert len(b.sent) == 1
    row = _row(tid)
    assert (row["status"], row["exit_price"], row["exit_reason"]) == ("closed", 4.70, "stop-loss")
    assert row["pnl"] == round((4.70 - 5.18) * 29, 2)


async def test_a_late_partial_leaves_exactly_the_rest_to_sell(sid):
    tid = _own(sid)
    with Broker(WORKING) as b:
        await _sell(tid)
        b.held = "3"
        b.states = [SOLD_26, {"status": "filled", "filled_qty": "3", "filled_avg_price": "4.6"}]
        assert await _sell(tid) is True
        assert b.sent == [("sell", 29.0), ("sell", 3.0)]


async def test_a_sell_that_really_did_nothing_can_be_tried_again(sid):
    tid = _own(sid)
    with Broker(WORKING) as b:
        await _sell(tid)
        b.states = [NOTHING, SOLD_ALL]
        assert await _sell(tid) is True
        assert len(b.sent) == 2


async def test_a_completed_order_for_part_of_the_position_does_not_close_it(sid):
    """"filled" describes the ORDER. MRVI's was for 6.19 of a 12.51 position."""
    tid = _own(sid, qty=12.514392991, exit_order_id="old", exit_reason="trailing stop")
    with Broker({"status": "filled", "filled_qty": "6.192307692", "filled_avg_price": "7.82"}):
        with session_scope() as s:
            ready = await execution.settle_pending_orders(s, _client(), [s.get(Trade, tid)])
            assert len(ready) == 1
    row = _row(tid)
    assert row["status"] == "open" and row["qty"] == pytest.approx(6.322085299)
    assert row["exit_order_id"] is None and row["exit_reason"] == ""
    assert row["notional"] == pytest.approx(6.322085299 * 5.18)


async def test_no_answer_from_the_broker_changes_nothing(sid):
    tid = _own(sid, exit_order_id="old")
    with Broker(AlpacaError(500, "down")) as b:
        with session_scope() as s:
            assert await execution.settle_pending_orders(s, _client(), [s.get(Trade, tid)]) == []
        assert await _sell(tid) is False and b.sent == []
    assert _row(tid)["exit_order_id"] == "old" and _row(tid)["qty"] == 29


async def test_the_engine_settles_before_it_judges_any_exit(sid):
    """Otherwise a sold position waits for its stop to be hit again to be noticed."""
    tid = _own(sid, exit_order_id="old", exit_reason="stop-loss")
    quotes = AsyncMock(side_effect=AssertionError("nothing is left to quote"))
    with Broker(SOLD_ALL) as b, patch.object(engine, "_quotes_for", quotes):
        with session_scope() as s:
            others = s.query(Trade).filter(Trade.mode == "paper", Trade.status == "open", Trade.id != tid)
            assert others.count() == 0
            await engine._manage_exits(s, _client(), "paper", True, False)
        assert b.sent == []
    assert _row(tid)["status"] == "closed"


async def test_someone_is_told_once_when_an_order_hangs(sid):
    tid = _own(sid, exit_order_id="old")
    with Broker({"status": "pending_cancel", "filled_qty": "0"}) as b:
        for _ in range(execution.UNDECIDED_ALERT_AFTER + 5):
            with session_scope() as s:
                await execution.settle_pending_orders(s, _client(), [s.get(Trade, tid)])
        assert len(b.alerts) == 1 and "undecided" in b.alerts[0]


# ── never more than is held ──────────────────────────────────────────────────


async def test_a_stock_sell_is_capped_at_what_the_account_holds(sid):
    tid = _own(sid)
    with Broker({"status": "filled", "filled_qty": "3", "filled_avg_price": "2"}, held="3") as b:
        assert await _sell(tid) is True
        assert b.sent == [("sell", 3.0)]


@pytest.mark.parametrize("held", ["-10", None])
async def test_nothing_is_sold_from_a_short_or_empty_position(sid, held):
    """Whole shares sold beyond what is held OPEN a short. BAC, SCHW, TRV."""
    tid = _own(sid)
    with Broker(SOLD_ALL, held=held) as b:
        assert await _sell(tid) is False
        assert b.sent == []
    assert _row(tid)["status"] == "open"


async def test_sharing_a_symbol_does_not_shave_whole_shares(sid):
    """49 * (7 / 49) is not exactly 7 for every pair; an order for
    6.999999999999999 shares is not an order for 7."""
    assert execution.sellable_qty(8.999999999999998) == 9
    assert execution.sellable_qty(6.999999999999999) == 7


# ── buying ───────────────────────────────────────────────────────────────────


async def _buy(sid):
    with session_scope() as s:
        cand = Candidate(symbol="CORD", asset_class="stock", price=8.14, change_pct=5.0, vwap=8.0)
        return await execution.open_trade(s, _client(), s.get(Strategy, sid), None, "paper", cand, "up 5%")


def _bought(sid):
    with session_scope() as s:
        return [t.id for t in s.query(Trade).filter(Trade.strategy_id == sid)]


async def test_an_undecided_buy_is_kept_not_written_off(sid):
    with Broker(WORKING):
        assert await _buy(sid) is None
    (tid,) = _bought(sid)
    row = _row(tid)
    assert (row["status"], row["entry_price"], row["entry_order_id"]) == ("open", None, "o-1")


@pytest.mark.parametrize("final", ["filled", "canceled"])
async def test_a_late_buy_becomes_a_real_position(sid, final):
    """BHC: 12.05 shares arrived at +15s and no strategy ever watched them."""
    with Broker(WORKING) as b:
        await _buy(sid)
        b.states = [{"status": final, "filled_qty": "12.05", "filled_avg_price": "8.30"}]
        (tid,) = _bought(sid)
        with session_scope() as s:
            assert len(await execution.settle_pending_orders(s, _client(), [s.get(Trade, tid)])) == 1
    row = _row(tid)
    assert (row["status"], row["qty"], row["entry_price"], row["high_water"]) == ("open", 12.05, 8.30, 8.30)
    assert row["notional"] == pytest.approx(12.05 * 8.30)


async def test_a_buy_that_ends_empty_is_rejected(sid):
    with Broker(WORKING) as b:
        await _buy(sid)
        b.states = [NOTHING]
        (tid,) = _bought(sid)
        with session_scope() as s:
            assert await execution.settle_pending_orders(s, _client(), [s.get(Trade, tid)]) == []
    assert _row(tid)["status"] == "rejected"


async def test_the_quarter_hourly_check_does_not_write_off_a_hanging_buy(sid):
    """XRP, 2026-11-08: "pending_cancel" ever since. Not filled, and not over."""
    hanging = {"status": "pending_cancel", "filled_qty": "0"}
    with Broker(WORKING, held=None) as b:
        await _buy(sid)
        b.states = [hanging]
        listed = [{"id": "o-1", "symbol": "CORD", **hanging}]
        with patch.object(AlpacaClient, "list_orders", AsyncMock(return_value=listed)):
            with session_scope() as s:
                await apply_reconciliation(s, _client(), "paper")
    assert _row(_bought(sid)[0])["status"] == "open"


async def test_the_quarter_hourly_check_uses_the_orders_own_price(sid):
    with Broker(WORKING, held="12.05") as b:
        await _buy(sid)
        b.states = [{"status": "filled", "filled_qty": "12.05", "filled_avg_price": "8.30"}]
        with session_scope() as s:
            await apply_reconciliation(s, _client(), "paper")
    assert _row(_bought(sid)[0])["entry_price"] == 8.30  # not the position's current 5


def test_part_of_a_working_buy_is_not_taken_for_all_of_it():
    t = OpenTradeView(id=1, symbol="CORD", qty=12, entry_order_id="o9", entry_confirmed=False,
                      last_price=None, asset_class="stock")
    actions = reconcile([t], [PositionView("CORD", qty=2, current_price=8.3)],
                        [OrderView(id="o9", symbol="CORD", status="partially_filled")])
    assert [a.kind for a in actions] == ["await_entry"]
