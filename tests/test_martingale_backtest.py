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


def test_equity_marking_carries_forward_last_close_on_gap_day():
    # 코드 A: day0에 씨앗 진입, day1엔 바가 없음(결측), day2에 재등장.
    # 코드 B: 모든 날짜에 바가 있지만 거래대금 미달로 절대 진입하지 않음
    #         (all_dates에 day1을 포함시키기 위한 용도).
    d0 = date(2025, 3, 3)
    days = [d0 + timedelta(days=i) for i in range(3)]
    a_bars = [
        (days[0], 9800, 10100, 9700, 10000, 1000, 800),  # 씨앗: 종가 10000
        # days[1]엔 A 바 없음 (결측)
        (days[2], 10000, 10100, 9900, 10050, 1000, 800),
    ]
    b_bars = [
        (days[0], 100, 101, 99, 100, 10, 1),   # 거래대금 미달 → 진입 안 함
        (days[1], 100, 101, 99, 100, 10, 1),
        (days[2], 100, 101, 99, 100, 10, 1),
    ]
    a_contexts = {b[0]: _ctx(b[0], b[4]) for b in a_bars}
    b_contexts = {b[0]: _ctx(b[0], b[4]) for b in b_bars}
    data = {
        "A": {"name": "코드A", "bars": a_bars, "contexts": a_contexts,
              "mktcap_factor": 1e5},
        "B": {"name": "코드B", "bars": b_bars, "contexts": b_contexts,
              "mktcap_factor": 1e5},
    }
    sp = StrategyParams(min_trading_value=100, min_float_cap=100,
                        max_float_cap=1e12, min_first30_volatility=0.01)
    mp = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03,
                          take_profit=0.03, max_concurrent=2)
    res = run_martingale_backtest(data, sp, mp, capital=1e8)

    curve = dict(res.equity_curve)
    assert len(curve) == 3
    eq0 = curve[days[0]]
    eq1 = curve[days[1]]
    eq2 = curve[days[2]]

    # A의 씨앗은 day0 종가로 매수되었으므로 day0 자기자본은 시작자본과 거의 같다
    # (현금 감소분 = 매수한 주식의 평가액). day1엔 A 바가 결측이므로, 버그가 있다면
    # 그 보유분이 0으로 평가되어 예산(budget≈3천만원)만큼 급락했다가 day2에 복귀한다.
    # 수정 후에는 마지막 관측 종가로 이월 평가되어 day0/day1/day2가 서로 근접해야 한다.
    budget = mp.ladder_budget_ratio * res.starting_capital
    assert abs(eq0 - res.starting_capital) < budget * 0.1
    # day1엔 A에 어떤 피드도 발생하지 않으므로(바 결측) 보유분·현금 모두 불변
    # → day1 자기자본은 day0과 (부동소수 오차 이내로) 완전히 같아야 한다.
    # 버그가 있으면 A의 보유분이 0으로 평가되어 day0보다 뚜렷이 낮아진다.
    assert eq1 == eq0, (
        f"day1 equity({eq1})가 day0({eq0})과 달라졌다 — 결측일 보유분이 0으로 평가됐을 가능성"
    )
    # day2도 A가 계속 열려 있으므로 순수 현금 수준으로 떨어지지 않아야 한다
    assert eq2 > res.starting_capital * 0.9


def test_runner_no_leverage_under_high_budget():
    # ladder_budget_ratio=0.6, max_concurrent=3 이면 산술적으로는 최대 3개의
    # 사다리(합계 예산비율 180%)가 동시에 열릴 수 있을 것 같지만, 예산 전액을
    # 현금에서 예약하는 모델에서는 cash가 budget보다 작아지면 새 사다리를
    # 열 수 없다. capital=1e8, budget=6e7이면 자본은 딱 1개만 감당 가능
    # (floor(1/0.6)=1) → 같은 날 두 종목이 동시에 신호를 내도 1개만 개설된다.
    d0 = date(2025, 4, 7)
    days = [d0 + timedelta(days=i) for i in range(3)]
    bars = [
        (days[0], 9800, 10100, 9700, 10000, 1000, 800),
        (days[1], 10000, 10100, 9900, 10050, 1000, 800),
        (days[2], 10050, 10150, 9950, 10100, 1000, 800),
    ]
    a_contexts = {b[0]: _ctx(b[0], b[4]) for b in bars}
    b_contexts = {b[0]: _ctx(b[0], b[4]) for b in bars}
    data = {
        "A": {"name": "코드A", "bars": bars, "contexts": a_contexts, "mktcap_factor": 1e5},
        "B": {"name": "코드B", "bars": bars, "contexts": b_contexts, "mktcap_factor": 1e5},
    }
    sp = StrategyParams(min_trading_value=100, min_float_cap=100,
                        max_float_cap=1e12, min_first30_volatility=0.01)
    mp = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03,
                          take_profit=0.03, ladder_budget_ratio=0.6,
                          max_concurrent=3)
    res = run_martingale_backtest(data, sp, mp, capital=1e8)
    # 같은 날 두 종목 모두 신호를 냈지만 자본 상 1개만 개설 가능해야 한다
    assert res.seeds_opened == 1
    # 레버리지가 없으므로 에쿼티가 음수/붕괴되는 값이 없어야 한다
    assert all(v > 0 for _dt, v in res.equity_curve)


def test_runner_open_ladder_counted_at_end():
    # 씨앗 진입 후 계속 물타기 트리거·익절 어느 쪽도 건드리지 않고 데이터가
    # 끝나면(미결 포지션) OPEN_END outcome으로 집계되어야 한다(승률/파산확률
    # censoring 방지).
    d0 = date(2025, 5, 12)
    days = [d0 + timedelta(days=i) for i in range(3)]
    bars = [
        (days[0], 9800, 10100, 9700, 10000, 1000, 800),  # 씨앗: 종가 10000
        (days[1], 9900, 9950,  9800, 9850,  1000, 800),  # 트리거(9700)도, 익절(10300)도 안 닿음
        (days[2], 9850, 9900,  9800, 9820,  1000, 800),  # 계속 미결, 소폭 손실
    ]
    data = _make_data(bars)
    sp = StrategyParams(min_trading_value=100, min_float_cap=100,
                        max_float_cap=1e12, min_first30_volatility=0.01)
    mp = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03,
                          take_profit=0.03, max_concurrent=1)
    res = run_martingale_backtest(data, sp, mp, capital=1e8)
    open_end = [o for o in res.outcomes if o.exit_reason == "OPEN_END"]
    assert open_end
    assert open_end[0].net_return < 0
    assert open_end[0] in res.outcomes
