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


class _LiveBuyStubTrader(PaperTrader):
    """evaluate_watchlist를 스텁하고, _buy_one을 실제 라이브 매수처럼
    store.positions를 즉시 채우도록 오버라이드해 라이브 모드의 이중 카운트
    버그(글로벌 backstop이 len(store.positions)+len(bought)를 매 반복 다시
    읽어 조기 break하던 문제)를 재현/검증한다."""
    def __init__(self, decisions, **kw):
        super().__init__(**kw)
        self._decisions = decisions
    def evaluate_watchlist(self, watchlist, trade_date, record=True):
        return self._decisions
    def _buy_one(self, w, d, trade_date):
        self.store.open(w.code, trade_date, d.price, 1, name=w.name, track=w.track)
        return True


def test_run_entry_live_mode_no_double_count(tmp_path):
    """라이브 모드(dry_run=False)에서 store.open()이 매수마다 positions를
    즉시 늘려도, 글로벌 backstop이 이를 bought와 이중 카운트해 max_positions의
    절반에서 조기 종료하지 않고 정확히 한도까지 매수해야 한다."""
    store = PositionStore(tmp_path / "pos.json")
    items = [
        (WatchItem("A", "a", track="LARGE"), _dec(True, 5.0)),
        (WatchItem("B", "b", track="LARGE"), _dec(True, 4.0)),
        (WatchItem("C", "c", track="SMALL"), _dec(True, 3.0)),
        (WatchItem("D", "d", track="SMALL"), _dec(True, 2.0)),
    ]
    t = _LiveBuyStubTrader(
        decisions=items,
        client=None, params=StrategyParams(), capital=1e7,
        max_positions=4, dry_run=False, store=store,
        track_slots={"LARGE": 2, "SMALL": 2},
    )
    bought = t.run_entry([w for w, _ in items], date(2025, 6, 2))
    assert bought == ["A", "B", "C", "D"]
    assert len(bought) == 4
    assert len(store.positions) == 4


def test_run_entry_untracked_items_not_capped_to_zero(tmp_path):
    """track_slots가 설정돼 있어도, track_slots에 없는 트랙(예: 미태깅 수동
    워치리스트의 track="")은 트랙별 한도 0으로 취급되어 스킵되면 안 되고,
    전체 한도(max_positions) 안에서 정상 진입해야 한다."""
    store = PositionStore(tmp_path / "pos.json")
    items = [
        (WatchItem("A", "a", track=""), _dec(True, 3.0)),
        (WatchItem("B", "b", track=""), _dec(True, 2.0)),
        (WatchItem("C", "c", track=""), _dec(True, 1.0)),
    ]
    t = _StubTrader(
        decisions=items,
        client=None, params=StrategyParams(), capital=1e7,
        max_positions=2, dry_run=True, store=store,
        track_slots={"LARGE": 2, "SMALL": 2},
    )
    bought = t.run_entry([w for w, _ in items], date(2025, 6, 2))
    # 트랙 미태깅 종목도 전체 backstop(max_positions=2)까지는 점수순으로 진입한다
    assert bought == ["A", "B"]
    assert "C" not in bought


def test_run_entry_single_pool_backward_compat(tmp_path):
    """track_slots/track_params 미설정(기존 방식): max_positions 단일 풀로 점수순 진입."""
    store = PositionStore(tmp_path / "pos.json")
    store.positions["Z"] = {
        "name": "z", "entry_date": "2025-06-01", "entry_price": 1000,
        "qty": 1, "high_water": 1000,
    }  # 이미 보유 중인 종목 (슬롯 1개 소진)
    items = [
        (WatchItem("A", "a"), _dec(True, 3.0)),
        (WatchItem("B", "b"), _dec(True, 2.0)),
        (WatchItem("C", "c"), _dec(True, 1.0)),
        (WatchItem("D", "d"), _dec(True, 0.5)),
        (WatchItem("Z", "z"), _dec(True, 5.0)),  # 이미 보유 중 -> 재매수 제외
    ]
    t = _StubTrader(
        decisions=items,
        client=None, params=StrategyParams(), capital=1e7,
        max_positions=3, dry_run=True, store=store,
        track_params=None, track_slots=None,
    )
    bought = t.run_entry([w for w, _ in items], date(2025, 6, 2))
    # 보유중 Z 제외 후 점수 내림차순: A(3.0), B(2.0), C(1.0) — 남은 슬롯 2개(3-1)만큼만 진입
    assert bought == ["A", "B"]
    assert "Z" not in bought
    assert "D" not in bought
