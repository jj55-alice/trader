"""변동성 기반 포지션 사이징 테스트."""

from __future__ import annotations

import math
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.data.models import MinuteBar
from trader.strategy.sizer import intraday_vol, vol_target_qty


def _bars(prices: list[float]) -> list[MinuteBar]:
    start = datetime.combine(date(2025, 1, 6), time(9, 0))
    bars = []
    for i, p in enumerate(prices):
        bars.append(MinuteBar(start + timedelta(minutes=i), p, p, p, p, 100, 0.0))
    return bars


# ── intraday_vol ─────────────────────────────────────────────────────────────

def test_intraday_vol_fallback_on_insufficient_bars():
    assert intraday_vol([], fallback=0.02) == 0.02
    assert intraday_vol(_bars([10000]), fallback=0.02) == 0.02


def test_intraday_vol_flat_returns_fallback():
    # 종가가 모두 같으면 std=0 → fallback
    bars = _bars([10000] * 30)
    assert intraday_vol(bars, fallback=0.02) == 0.02


def test_intraday_vol_volatile_stock_higher():
    # 클리핑(0.5%~15%) 범위 안에서 비교: 0.5% vs 0.1% 진폭
    prices_hi = [10000 * (1 + 0.005 * ((-1) ** i)) for i in range(30)]
    prices_lo = [10000 * (1 + 0.001 * ((-1) ** i)) for i in range(30)]
    assert intraday_vol(_bars(prices_hi)) > intraday_vol(_bars(prices_lo))


def test_intraday_vol_clipped_range():
    # 결과는 항상 0.5%~15% 범위 내
    prices = [10000 * (1 + 0.5 * ((-1) ** i)) for i in range(30)]  # 극단적 변동
    v = intraday_vol(_bars(prices))
    assert 0.005 <= v <= 0.15


# ── vol_target_qty ───────────────────────────────────────────────────────────

def test_vol_target_qty_basic():
    # 자본 1억, 목표 vol 1%, 종목 vol 2%, 가격 10000원
    # 목표 금액 변동성 = 0.01 * 1e8 = 100만원
    # alloc = 100만 / 0.02 = 5000만원
    # max_ratio=0.20 → cap = 2000만원, qty = 2000만 / 10000 = 2000주
    qty = vol_target_qty(10000, 0.02, 1e8, target_vol_ratio=0.01, max_ratio=0.20)
    assert qty == 2000


def test_vol_target_qty_low_vol_capped_by_max():
    # vol 매우 낮으면 alloc이 커져서 max_ratio에 걸림
    qty = vol_target_qty(10000, 0.001, 1e8, target_vol_ratio=0.01, max_ratio=0.20)
    max_qty = int(math.floor(0.20 * 1e8 / 10000))
    assert qty == max_qty


def test_vol_target_qty_high_vol_floored_by_min():
    # vol 매우 높으면 alloc이 작아져서 min_ratio에 걸림
    qty = vol_target_qty(10000, 0.50, 1e8, target_vol_ratio=0.01, min_ratio=0.05)
    min_qty = int(math.floor(0.05 * 1e8 / 10000))
    assert qty == min_qty


def test_vol_target_qty_zero_price_returns_zero():
    assert vol_target_qty(0, 0.02, 1e8) == 0


def test_daily_vol_in_decision():
    """evaluate() 결과 Decision에 daily_vol이 포함되는지 확인."""
    from datetime import date
    from trader.backtest.sample_data import generate
    from trader.strategy.params import StrategyParams
    from trader.strategy.strategy import evaluate as eval_day

    data = generate(n_codes=1, n_days=5, seed=0)
    params = StrategyParams()
    for days in data.values():
        for day in days:
            d = eval_day(day, params)
            assert d.daily_vol > 0, "daily_vol이 0이면 분봉 처리에 문제"
