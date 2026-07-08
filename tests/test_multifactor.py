"""멀티팩터 스코어 (장기 모멘텀·단기 가속) 단위 테스트."""

from __future__ import annotations

import dataclasses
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
# Rule 1 통과용: 장 초반 2% 스파이크 → 세력 개입 시나리오
BREAK_RECOVER = [(0, 1.0), (0.05, 1.02), (0.1, 0.99), (0.3, 0.97),
                 (0.6, 1.005), (1.0, 1.02)]


def _bars(path: list[float], total_value: float = 800.0) -> list[MinuteBar]:
    n = len(path)
    per = total_value / n
    start = datetime.combine(date(2025, 1, 6), time(9, 0))
    bars, prev = [], OPEN
    for i, mlt in enumerate(path):
        c = OPEN * mlt
        o = OPEN if i == 0 else prev
        bars.append(MinuteBar(start + timedelta(minutes=i), o,
                               max(o, c) * 1.0005, min(o, c) * 0.9995, c, 100, per))
        prev = c
    return bars


def _day(ma5: float, ma20: float, ma60: float) -> DayData:
    meta = StockMeta("900001", "테스트", float_market_cap=2000.0)
    ctx = DailyContext(date(2025, 1, 6), OPEN, ma5, ma20, ma60)
    bars = _bars(_lerp_path(BREAK_RECOVER, 390))
    return DayData(meta, date(2025, 1, 6), bars, ctx)


# ── 장기 모멘텀 (vs_ma60) ─────────────────────────────────────────────────────

def test_vs_ma60_bonus_when_price_above_threshold():
    # 진입가 ~10200, MA60=9500 → 이격 +7.4% > 3% 기준 → 가산
    day = _day(ma5=10300, ma20=10100, ma60=9500)
    d = evaluate(day, PARAMS)
    assert d.enter
    assert any("장기 모멘텀" in r for r in d.reasons)
    assert d.score >= PARAMS.score_vs_ma60


def test_vs_ma60_no_bonus_when_price_near_ma60():
    # MA60=10100 → 진입가 ~10200, 이격 +1% < 3% 기준 → 미가산
    day = _day(ma5=10300, ma20=10100, ma60=10100)
    d_near = evaluate(day, PARAMS)

    day_far = _day(ma5=10300, ma20=10100, ma60=9500)
    d_far = evaluate(day_far, PARAMS)

    # 가까울 때는 장기 모멘텀 reason 없음
    assert not any("장기 모멘텀" in r for r in d_near.reasons)
    # 멀 때는 있음
    assert any("장기 모멘텀" in r for r in d_far.reasons)
    # 멀 때 점수가 더 높음
    assert d_far.score > d_near.score


def test_vs_ma60_disabled_by_param():
    params = dataclasses.replace(PARAMS, use_factor_vs_ma60=False)
    day = _day(ma5=10300, ma20=10100, ma60=9500)
    d = evaluate(day, params)
    assert not any("장기 모멘텀" in r for r in d.reasons)


# ── 단기 가속 (ma_accel) ─────────────────────────────────────────────────────

def test_ma_accel_bonus_when_ma5_ahead():
    # MA5=10500, MA20=10000 → MA5/MA20=1.05 → +5% > 1% 기준 → 가산
    day = _day(ma5=10500, ma20=10000, ma60=9800)
    d = evaluate(day, PARAMS)
    assert any("단기 가속" in r for r in d.reasons)


def test_ma_accel_no_bonus_when_gap_small():
    # MA5=10050, MA20=10000 → +0.5% < 1% → 미가산
    day_small = _day(ma5=10050, ma20=10000, ma60=9800)
    d_small = evaluate(day_small, PARAMS)

    day_large = _day(ma5=10500, ma20=10000, ma60=9800)
    d_large = evaluate(day_large, PARAMS)

    assert not any("단기 가속" in r for r in d_small.reasons)
    assert any("단기 가속" in r for r in d_large.reasons)
    assert d_large.score > d_small.score


def test_ma_accel_disabled_by_param():
    params = dataclasses.replace(PARAMS, use_factor_ma_accel=False)
    day = _day(ma5=10500, ma20=10000, ma60=9800)
    d = evaluate(day, params)
    assert not any("단기 가속" in r for r in d.reasons)


# ── 두 팩터 동시 가산 ─────────────────────────────────────────────────────────

def test_both_factors_stack():
    # 두 팩터 모두 충족 시 점수 누적
    day_both = _day(ma5=10500, ma20=10000, ma60=9500)
    day_none = _day(ma5=10010, ma20=10000, ma60=10050)
    d_both = evaluate(day_both, PARAMS)
    d_none = evaluate(day_none, PARAMS)
    # 두 팩터 합산만큼 점수 차이
    expected_bonus = PARAMS.score_vs_ma60 + PARAMS.score_ma_accel
    assert d_both.score - d_none.score >= expected_bonus - 0.01
