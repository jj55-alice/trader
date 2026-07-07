"""마틴게일 포트폴리오 백테스트 러너 테스트."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest.martingale_backtest import (
    LadderOutcome, MartingaleResult, run_martingale_backtest,
)
from trader.data.models import DailyContext
from trader.strategy.martingale import MartingaleParams
from trader.strategy.params import StrategyParams


def _ctx(d: date, prev_close: float) -> DailyContext:
    # 정배열·비역배열이 되도록 MA 배치 (씨앗 진입 조건 통과용)
    return DailyContext(trade_date=d, prev_close=prev_close,
                        ma5=prev_close, ma20=prev_close * 0.98,
                        ma60=prev_close * 0.95)


def _make_data(bars: list[tuple], name: str = "테스트") -> dict:
    contexts = {b[0]: _ctx(b[0], b[4]) for b in bars}
    return {"TST": {"name": name, "bars": bars, "contexts": contexts,
                    "mktcap_factor": 1e5}}   # 시총 = 종가 × 1e5 (억 범위)


def test_runner_take_profit_grows_capital():
    d0 = date(2025, 1, 6)
    days = [d0 + timedelta(days=i) for i in range(6)]
    # day0: 씨앗 진입 신호(거래대금 충분, 시가<종가, 변동성 충분)
    # (date, o, h, l, c, vol, value억)
    bars = [
        (days[0], 9800, 10100, 9700, 10000, 1000, 800),  # 씨앗: 종가 10000
        (days[1], 9800, 9900,  9350, 9400,  1000, 800),  # -6% 관통 → 1,2회차
        (days[2], 9600, 10500, 9500, 10400, 1000, 800),  # 반등 → 익절
        (days[3], 10400, 10500, 10300, 10450, 1000, 800),
        (days[4], 10450, 10600, 10400, 10500, 1000, 800),
        (days[5], 10500, 10600, 10450, 10550, 1000, 800),
    ]
    data = _make_data(bars)
    sp = StrategyParams(min_trading_value=100, min_float_cap=100,
                        max_float_cap=1e12, min_first30_volatility=0.01)
    mp = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03,
                          take_profit=0.03, max_concurrent=1)
    res = run_martingale_backtest(data, sp, mp, capital=1e8)
    assert isinstance(res, MartingaleResult)
    assert res.seeds_opened >= 1
    won = [o for o in res.outcomes if o.exit_reason == "TAKE_PROFIT"]
    assert won and won[0].net_return > 0
    # 익절이면 최종 에쿼티는 시작 자본 이상
    assert res.equity_curve[-1][1] >= res.starting_capital


def test_runner_hard_stop_loses_capital():
    d0 = date(2025, 2, 3)
    days = [d0 + timedelta(days=i) for i in range(5)]
    bars = [
        (days[0], 9800, 10100, 9700, 10000, 1000, 800),  # 씨앗
        (days[1], 9500, 9600, 9000, 9100, 1000, 800),    # 계속 하락
        (days[2], 8800, 8900, 8000, 8100, 1000, 800),    # 최대회차 소진 후 손절
        (days[3], 8100, 8200, 8000, 8150, 1000, 800),
        (days[4], 8150, 8250, 8100, 8200, 1000, 800),
    ]
    data = _make_data(bars)
    sp = StrategyParams(min_trading_value=100, min_float_cap=100,
                        max_float_cap=1e12, min_first30_volatility=0.01)
    mp = MartingaleParams(ratio=2.0, max_rounds=2, step=0.03,
                          take_profit=0.03, max_concurrent=1)
    res = run_martingale_backtest(data, sp, mp, capital=1e8)
    stopped = [o for o in res.outcomes if o.exit_reason == "STOP"]
    assert stopped and stopped[0].net_return < 0
    assert res.equity_curve[-1][1] < res.starting_capital
