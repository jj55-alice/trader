"""자본 기반 마틴게일 물타기 포트폴리오 백테스트.

기존 evaluate_daily(일봉 근사)로 씨앗을 진입하고, LadderState로 물타기를 굴린다.
현금 계정을 실제로 차감/회수하여 에쿼티 곡선을 만든다 — 파산확률·MDD 평가가 목적.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from trader.backtest.daily_backtest import evaluate_daily
from trader.data.models import DailyContext
from trader.strategy.martingale import LadderState, MartingaleParams, open_ladder
from trader.strategy.params import StrategyParams


@dataclass
class LadderOutcome:
    code: str
    name: str
    entry_date: date
    exit_date: date
    rounds_used: int
    invested: float
    avg_cost: float
    exit_price: float
    exit_reason: str
    net_return: float   # 투입금 대비 순수익률 (비용 후)
    days_held: int


@dataclass
class MartingaleResult:
    equity_curve: list[tuple[date, float]] = field(default_factory=list)
    outcomes: list[LadderOutcome] = field(default_factory=list)
    starting_capital: float = 0.0
    evaluated: int = 0
    seeds_opened: int = 0


def _cost(p: MartingaleParams) -> float:
    return p.fee_rate * 2 + p.tax_rate + p.slippage * 2


def run_martingale_backtest(
    data: dict[str, dict],
    sparams: StrategyParams,
    mparams: MartingaleParams,
    capital: float = 1e8,
) -> MartingaleResult:
    res = MartingaleResult(starting_capital=capital)
    cost = _cost(mparams)
    budget = mparams.ladder_budget_ratio * capital
    cash = capital

    # (code, date) → bar 인덱스, 전체 날짜 집합
    bar_by: dict[tuple[str, date], tuple] = {}
    all_dates: set[date] = set()
    entry_meta: dict[str, tuple[str, dict]] = {}
    for code, d in data.items():
        entry_meta[code] = (d["name"], d)
        for b in d["bars"]:
            bar_by[(code, b[0])] = b
            all_dates.add(b[0])

    open_ladders: dict[str, tuple[LadderState, str, date]] = {}  # code → (state, name, entry_date)
    last_close: dict[str, float] = {}  # code → 마지막으로 관측된 종가 (결측일 이월용)

    for dt in sorted(all_dates):
        # (A) 기존 사다리 진행
        for code in list(open_ladders.keys()):
            st, name, edate = open_ladders[code]
            bar = bar_by.get((code, dt))
            if bar is None:
                continue
            _dt, o, h, l, c, _v, _val = bar
            last_close[code] = c
            st.feed(open_price=o, low=l, high=h, close=c)
            # 예산 전액을 이미 개설 시점에 예약해 두었으므로 추가매수는
            # 예약분에서 소진될 뿐, 현금을 추가로 차감하지 않는다(레버리지 방지).
            if st.closed:
                # 미투입 예약분 환급 + 투입분의 실현손익 반영
                cash += (st.budget - st.invested) + st.invested * (
                    st.exit_price / st.avg_cost - cost
                )
                res.outcomes.append(LadderOutcome(
                    code=code, name=name, entry_date=edate, exit_date=dt,
                    rounds_used=len(st.fills), invested=st.invested,
                    avg_cost=st.avg_cost, exit_price=st.exit_price,
                    exit_reason=st.exit_reason,
                    net_return=st.exit_price / st.avg_cost - 1.0 - cost,
                    days_held=st.days_held,
                ))
                del open_ladders[code]

        # (B) 새 씨앗 개설
        for code, (name, d) in entry_meta.items():
            if code in open_ladders:
                continue
            if len(open_ladders) >= mparams.max_concurrent:
                break
            bar = bar_by.get((code, dt))
            if bar is None:
                continue
            ctx: DailyContext | None = d["contexts"].get(dt)
            if ctx is None:
                continue
            _dt, o, h, l, c, _v, value = bar
            res.evaluated += 1
            mktcap = c * d["mktcap_factor"]
            enter, _score, _why = evaluate_daily(o, h, l, c, ctx, value, mktcap, sparams)
            if not enter or c <= 0:
                continue
            if cash < budget:
                continue
            st = open_ladder(entry_price=c, budget=budget, params=mparams)
            cash -= budget  # 사다리 예산 전액을 예약(레버리지 방지)
            open_ladders[code] = (st, name, dt)
            last_close[code] = c
            res.seeds_opened += 1

        # (C) 에쿼티 마킹 (현금 + 열린 포지션 평가액)
        # 당일 바가 없는 종목은 마지막 관측 종가로 이월 평가 (사다리 개설 시점에
        # last_close가 채워지므로 열린 사다리는 항상 값이 존재)
        holdings = 0.0
        for code, (st, _n, _e) in open_ladders.items():
            bar = bar_by.get((code, dt))
            close = bar[4] if bar is not None else last_close[code]
            # 예약분 중 미투입 잔여(budget-invested)는 여전히 이 사다리 소속의
            # 현금성 자산이고, 투입분은 shares*close로 시가평가한다.
            holdings += (st.budget - st.invested) + st.shares * close
        res.equity_curve.append((dt, cash + holdings))

    # 데이터 종료 시점까지 열려 있던 사다리는 청산되지 않은 미결 포지션이다.
    # outcome 통계(승률·최악수익률·파산확률)에서 이를 제외하면 낙관 편향이
    # 생기므로, 마지막 관측 종가로 마킹한 OPEN_END outcome을 추가한다.
    # (현금/에쿼티는 이미 위 (C) 단계에서 반영되었으므로 여기서는 건드리지 않는다.)
    if all_dates:
        last_dt = max(all_dates)
        for code, (st, name, edate) in open_ladders.items():
            close = last_close[code]
            res.outcomes.append(LadderOutcome(
                code=code, name=name, entry_date=edate, exit_date=last_dt,
                rounds_used=len(st.fills), invested=st.invested,
                avg_cost=st.avg_cost, exit_price=close,
                exit_reason="OPEN_END",
                net_return=close / st.avg_cost - 1.0 - cost,
                days_held=st.days_held,
            ))

    return res
