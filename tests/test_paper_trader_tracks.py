"""PaperTrader 트랙별 진입/슬롯 테스트."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.live.paper_trader import PaperTrader, PositionStore, WatchItem
from trader.strategy.params import StrategyParams
from trader.strategy.strategy import Decision


class _StubTrader(PaperTrader):
    """evaluate_watchlist를 스텁으로 대체해 슬롯 배분만 검증."""
    def __init__(self, decisions, **kw):
        super().__init__(**kw)
        self._decisions = decisions  # list[(WatchItem, Decision)]
    def evaluate_watchlist(self, watchlist, trade_date, record=True):
        return self._decisions


def _dec(enter, score):
    return Decision(enter=enter, score=score, price=10000, daily_vol=0.03, reasons=[])


def test_run_entry_respects_per_track_slots(tmp_path):
    store = PositionStore(tmp_path / "pos.json")
    items = [
        (WatchItem("A", "a", track="LARGE"), _dec(True, 2.0)),
        (WatchItem("B", "b", track="LARGE"), _dec(True, 1.5)),
        (WatchItem("C", "c", track="LARGE"), _dec(True, 1.0)),  # 대형 슬롯 2 초과분
        (WatchItem("D", "d", track="SMALL"), _dec(True, 2.0)),
        (WatchItem("E", "e", track="SMALL"), _dec(True, 1.0)),
    ]
    t = _StubTrader(
        decisions=items,
        client=None, params=StrategyParams(), capital=1e7,
        dry_run=True, store=store,
        track_slots={"LARGE": 2, "SMALL": 2},
    )
    bought = t.run_entry([w for w, _ in items], date(2025, 6, 2))
    # 대형 2개(A,B), 중소형 2개(D,E) — C는 대형 슬롯 초과로 제외
    assert set(bought) == {"A", "B", "D", "E"}
    assert "C" not in bought
