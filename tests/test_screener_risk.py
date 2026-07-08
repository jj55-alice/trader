"""스크리너 필터 + 실시간 손절/익절 로직 테스트 (가짜 클라이언트, 오프라인)."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.live.paper_trader import (
    PaperTrader, PositionStore, WatchItem, _sessions_between,
)
from trader.strategy.params import StrategyParams
from trader.universe.screener import screen


class FakeClient:
    def __init__(self, rank_rows=None, prices=None):
        self._rank = rank_rows or []
        self._prices = prices or {}
        self.orders = []

    def volume_rank(self, blng_cls_code="3"):
        return self._rank

    def current_price(self, code):
        return self._prices.get(code, 0.0)

    def place_order(self, code, qty, price=0, side="buy"):
        self.orders.append((side, code, qty))
        return {"rt_cd": "0", "msg1": "OK"}


def _row(code, name, price, shares, value_won):
    return {
        "mksc_shrn_iscd": code, "hts_kor_isnm": name,
        "stck_prpr": str(price), "lstn_stcn": str(shares),
        "acml_tr_pbmn": str(value_won),
    }


def test_screen_filters_cap_value_and_etf():
    rows = [
        # 통과: 거래대금 600억, 시총 2000억
        _row("100000", "굿미드캡", 10000, 20_000_000, int(600e8)),
        # 탈락: 시총 6000억 (범위 밖, 500~5000억 초과)
        _row("100001", "대형주", 10000, 60_000_000, int(900e8)),
        # 탈락: 거래대금 300억 (<500)
        _row("100002", "저거래", 10000, 20_000_000, int(300e8)),
        # 탈락: ETF (이름 제외)
        _row("122630", "KODEX 레버리지", 10000, 20_000_000, int(900e8)),
    ]
    res = screen(FakeClient(rank_rows=rows), StrategyParams(), StrategyParams(), rankings=("3",))
    codes = {r.code for r in res}
    assert codes == {"100000"}
    assert res[0].trading_value == 600.0
    assert res[0].market_cap == 2000.0


class _FakeClient:
    def __init__(self, rows):
        self._rows = rows
    def volume_rank(self, blng):
        return self._rows


def _row2(code, name, price, shares, trval_won):
    return {"mksc_shrn_iscd": code, "hts_kor_isnm": name,
            "stck_prpr": price, "lstn_stcn": shares, "acml_tr_pbmn": trval_won}


def test_screen_tags_tracks():
    from trader.universe.screener import ScreenResult, screen, to_watchlist

    LARGE = StrategyParams(min_trading_value=500, min_float_cap=3000, max_float_cap=15000)
    SMALL = StrategyParams(min_trading_value=150, min_float_cap=500, max_float_cap=3000)
    EOK = 1e8
    rows = [
        # 대형: 시총 8000억, 거래대금 600억
        _row2("111", "대형종목", 10000, int(8000*EOK/10000), 600*EOK),
        # 중소형: 시총 1500억, 거래대금 200억
        _row2("222", "중소형종목", 5000, int(1500*EOK/5000), 200*EOK),
        # 탈락: 거래대금 100억(중소형 하한 미달)
        _row2("333", "미달종목", 3000, int(1000*EOK/3000), 100*EOK),
    ]
    results = screen(_FakeClient(rows), LARGE, SMALL, rankings=("3",))
    by_code = {r.code: r for r in results}
    assert by_code["111"].track == "LARGE"
    assert by_code["222"].track == "SMALL"
    assert "333" not in by_code
    wl = to_watchlist(results)
    assert {w.code: w.track for w in wl} == {"111": "LARGE", "222": "SMALL"}


def test_sessions_between_skips_weekends():
    # 2026-06-19 금 → 22 월 = 1영업일 (토·일 제외)
    assert _sessions_between(date(2026, 6, 19), date(2026, 6, 22)) == 1
    # 금 → 화 = 2영업일
    assert _sessions_between(date(2026, 6, 19), date(2026, 6, 23)) == 2
    # 월 → 화 = 1영업일
    assert _sessions_between(date(2026, 6, 22), date(2026, 6, 23)) == 1
    # 같은 날 = 0
    assert _sessions_between(date(2026, 6, 22), date(2026, 6, 22)) == 0


def test_risk_exit_stop_and_take(tmp_path, monkeypatch):
    import trader.live.paper_trader as pt
    monkeypatch.setattr(pt, "TRADE_LOG_PATH", tmp_path / "trades.jsonl")  # 실로그 오염 방지
    params = StrategyParams(stop_loss_pct=0.03, take_profit_pct=0.05)
    # A: 진입 10000 → 현재 9600 (-4%) 손절 / B: 10000 → 10600 (+6%) 익절 /
    # C: 10000 → 9900 (-1%) 유지
    client = FakeClient(prices={"A": 9600, "B": 10600, "C": 9900})
    store = PositionStore(path=tmp_path / "pos.json")
    store.open("A", date(2025, 1, 6), 10000, 10, name="A")
    store.open("B", date(2025, 1, 6), 10000, 10, name="B")
    store.open("C", date(2025, 1, 6), 10000, 10, name="C")

    trader = PaperTrader(client, params, capital=1_000_000, dry_run=False, store=store)
    # 체결 로그가 tmp 밖에 쓰이지 않도록: 로그 경로는 기본값이지만 테스트는 결과만 검증
    sold = dict(trader.run_risk_exit())
    assert "손절" in sold["A"]
    assert "익절" in sold["B"]
    assert "C" not in sold
    assert set(store.positions) == {"C"}  # A,B 청산됨
