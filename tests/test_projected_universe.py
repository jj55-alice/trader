"""라이브 경로 거래대금 추정 보정 테스트."""

from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.data.models import DailyContext, DayData, MinuteBar, StockMeta
from trader.strategy.params import StrategyParams
from trader.strategy.strategy import evaluate


def _rising_day(cum_value_per_bar: float, n_bars: int) -> DayData:
    """09:00부터 n_bars 분봉, 완만 상승(시가 위 유지)·각 봉 거래대금 동일."""
    start = datetime.combine(date(2025, 6, 2), time(9, 0))
    bars = []
    price = 10000.0
    for i in range(n_bars):
        o = price
        price = price * 1.001  # 완만 상승
        h, l, c = price * 1.002, o * 0.999, price
        bars.append(MinuteBar(start + timedelta(minutes=i), o, h, l, c, 100, cum_value_per_bar))
    meta = StockMeta("000000", "테스트", float_market_cap=1000)
    daily = DailyContext(trade_date=date(2025, 6, 2), prev_close=10000,
                         ma5=10000, ma20=9900, ma60=9800)
    return DayData(meta=meta, trade_date=date(2025, 6, 2), bars=bars, daily=daily)


def test_projection_lets_borderline_name_pass():
    # 360분 동안 봉당 1억 → 누적 360억. 하한 390억이면 raw로는 탈락,
    # 추정(360*390/360=390)으로는 통과.
    day = _rising_day(cum_value_per_bar=1.0, n_bars=360)
    p = StrategyParams(min_trading_value=390, min_float_cap=0, max_float_cap=1e12,
                       min_first30_volatility=0.0, decision_time=time(15, 0))
    d = evaluate(day, p)
    # 유니버스에서 '거래대금 부족'으로 컷되지 않아야 한다
    assert not any("거래대금 부족" in r for r in d.reasons)
