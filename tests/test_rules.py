"""전략 규칙 단위 테스트. 각 규칙이 의도대로 발화하는지 검증한다.

실행:  pytest -q   또는   python -m pytest tests/
"""

from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest.sample_data import _lerp_path
from trader.data.models import DailyContext, DayData, MinuteBar, StockMeta
from trader.strategy.params import StrategyParams
from trader.strategy.strategy import evaluate

PARAMS = StrategyParams()
OPEN = 10000.0


def _bars(path: list[float], total_value: float = 800.0) -> list[MinuteBar]:
    """시가대비 배수 경로(분당)를 분봉으로 변환. 09:00부터 1분 간격, 첫 시가 고정."""
    n = len(path)
    per = total_value / n
    start = datetime.combine(date(2025, 1, 6), time(9, 0))
    bars = []
    prev = OPEN
    for i, mlt in enumerate(path):
        c = OPEN * mlt
        o = OPEN if i == 0 else prev
        hi = max(o, c) * 1.0005
        lo = min(o, c) * 0.9995
        bars.append(MinuteBar(start + timedelta(minutes=i), o, hi, lo, c, 100, per))
        prev = c
    return bars


def _daily(reverse: bool = False, smart_money: float = 0.0) -> DailyContext:
    if reverse:
        return DailyContext(date(2025, 1, 6), OPEN, OPEN * 0.97, OPEN, OPEN * 1.04,
                            smart_money_net=smart_money)
    return DailyContext(date(2025, 1, 6), OPEN, OPEN * 1.02, OPEN, OPEN * 0.97,
                        smart_money_net=smart_money)


def _day(path: list[float], cap: float = 2000.0, reverse: bool = False,
         total_value: float = 800.0, smart_money: float = 0.0) -> DayData:
    meta = StockMeta("900001", "테스트", float_market_cap=cap)
    return DayData(meta, date(2025, 1, 6), _bars(path, total_value),
                   _daily(reverse, smart_money))


def _full_session(waypoints: list[tuple[float, float]]) -> list[float]:
    """(x위치 0~1, 시가대비 배수) 웨이포인트를 390분으로 보간. x<=0.077=장 초반 30분."""
    return _lerp_path(waypoints, 390)


# 공통: 장 초반(0.05)에 +2% 스파이크를 넣어 Rule 1(변동성) 통과시킨다.
BREAK_RECOVER = [(0, 1.0), (0.05, 1.02), (0.1, 0.99), (0.3, 0.97), (0.6, 1.005), (1.0, 1.02)]


def test_break_recover_enters_with_seak_signal():
    # 시가 깼다가(0.97) 종가 시가 위로 재돌파(1.02) → Rule 4 진입
    day = _day(_full_session(BREAK_RECOVER))
    d = evaluate(day, PARAMS)
    assert d.enter is True
    assert d.score >= PARAMS.score_recover_after_break
    assert any("세력 개입" in r for r in d.reasons)


def test_hold_above_enters_with_dip_hold():
    # 상승(1.025) 후 눌림이지만 시가 위 지지(1.004) → Rule 3 진입
    day = _day(_full_session(
        [(0, 1.0), (0.05, 1.025), (0.1, 1.006), (0.4, 1.004), (0.7, 1.015), (1.0, 1.03)]))
    d = evaluate(day, PARAMS)
    assert d.enter is True
    assert any("2차 슈팅" in r for r in d.reasons)


def test_rise_then_break_below_is_blocked():
    # 상승(1.03) 후 시가 이탈하여 종가 하회(0.97) → Rule 2 진입 금지
    day = _day(_full_session(
        [(0, 1.0), (0.05, 1.03), (0.2, 1.02), (0.5, 1.0), (0.7, 0.985), (1.0, 0.97)]))
    d = evaluate(day, PARAMS)
    assert d.enter is False
    assert any("Rule 2" in r for r in d.reasons)


def test_flat_first30_is_dropped():
    # 종일 거의 무변동 → 30분 변동성 미달, Rule 1 탈락
    day = _day(_full_session([(0, 1.0), (0.5, 1.001), (1.0, 1.002)]))
    d = evaluate(day, PARAMS)
    assert d.enter is False
    assert any("변동성 부족" in r for r in d.reasons)


def test_reverse_arrangement_is_blocked():
    # 장중 흐름은 좋아도 일봉 역배열이면 Rule 8 차단
    day = _day(_full_session(BREAK_RECOVER), reverse=True)
    d = evaluate(day, PARAMS)
    assert d.enter is False
    assert any("역배열" in r for r in d.reasons)


def test_universe_cap_out_of_range_is_blocked():
    # 유통시총 8000억 → 허용 500~5000억 밖, Rule 7 차단
    day = _day(_full_session(BREAK_RECOVER), cap=8000.0)
    d = evaluate(day, PARAMS)
    assert d.enter is False
    assert any("유통시총" in r for r in d.reasons)


def test_universe_low_trading_value_is_blocked():
    # 누적 거래대금 300억 → 500억 미만, Rule 7 차단
    day = _day(_full_session(BREAK_RECOVER), total_value=300.0)
    d = evaluate(day, PARAMS)
    assert d.enter is False
    assert any("거래대금 부족" in r for r in d.reasons)


def test_supply_demand_adds_bonus():
    # 외인+기관 순매수 100억 → 수급 확인 가산
    base = _day(_full_session(BREAK_RECOVER), smart_money=0.0)
    pos = _day(_full_session(BREAK_RECOVER), smart_money=100.0)
    db = evaluate(base, PARAMS)
    dp = evaluate(pos, PARAMS)
    assert dp.enter and db.enter
    assert abs(dp.score - (db.score + PARAMS.score_supply_demand)) < 1e-9
    assert any("수급 확인" in r for r in dp.reasons)


def test_require_recover_gate_blocks_without_break():
    import dataclasses
    # 상승 후 시가 지지(재돌파 아님) + 게이트 ON → 진입 차단
    params = dataclasses.replace(PARAMS, require_recover_after_break=True)
    day = _day(_full_session(
        [(0, 1.0), (0.05, 1.025), (0.1, 1.006), (0.4, 1.004), (0.7, 1.015), (1.0, 1.03)]))
    d = evaluate(day, params)
    assert d.enter is False
    assert any("재돌파" in r or "세력" in r for r in d.reasons)


def test_require_recover_gate_allows_with_break():
    import dataclasses
    # 시가 깼다가 재돌파 + 게이트 ON → 진입 허용
    params = dataclasses.replace(PARAMS, require_recover_after_break=True)
    day = _day(_full_session(BREAK_RECOVER))
    d = evaluate(day, params)
    assert d.enter is True


def test_require_recover_default_off_is_backward_compatible():
    # 게이트 OFF(기본값) + 지지형 → 기존처럼 진입 가능
    day = _day(_full_session(
        [(0, 1.0), (0.05, 1.025), (0.1, 1.006), (0.4, 1.004), (0.7, 1.015), (1.0, 1.03)]))
    d = evaluate(day, PARAMS)
    assert d.enter is True


def test_net_sell_blocks_when_enabled():
    import dataclasses
    # 강한 순매도(-100억) + block_on_net_sell → 진입 차단
    params = dataclasses.replace(PARAMS, block_on_net_sell=True, net_sell_block=50.0)
    day = _day(_full_session(BREAK_RECOVER), smart_money=-100.0)
    d = evaluate(day, params)
    assert d.enter is False
    assert any("순매도" in r and "차단" in r for r in d.reasons)


def test_min_score_branch_returns_numeric_daily_vol():
    import dataclasses
    # min_score_to_enter>0 미달 분기의 Decision이 daily_vol(float)을 유지하고
    # reasons를 버리지 않는지 회귀 검증 (인자 누락 버그 방지).
    params = dataclasses.replace(PARAMS, min_score_to_enter=5.0)  # 사실상 도달 불가
    day = _day(_full_session(BREAK_RECOVER))
    d = evaluate(day, params)
    assert d.enter is False
    assert isinstance(d.daily_vol, float)   # reasons(list)가 슬롯을 침범하면 안 됨
    assert any("확신도 부족" in r for r in d.reasons)
