"""백테스트 엔진.

전략(strategy.evaluate)으로 진입을 결정하고, 종가 베팅 가정으로 체결/청산을
시뮬레이션한다.

가정:
  - 진입: decision_time 가격(decision_price)에 매수 (Rule 6, 장 마감 직전)
  - 청산: hold_days 영업일 뒤 *시가*에 매도
  - 비용: 수수료(편도) + 매도세 + 슬리피지(편도) 반영
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from trader.data.models import DayData
from trader.strategy.params import StrategyParams
from trader.strategy.strategy import Decision, evaluate


@dataclass
class Trade:
    code: str
    name: str
    entry_date: date
    exit_date: date
    entry_price: float
    exit_price: float
    score: float
    gross_return: float  # 비용 전 수익률
    net_return: float  # 비용 후 수익률
    reasons: list[str] = field(default_factory=list)


@dataclass
class BacktestResult:
    trades: list[Trade] = field(default_factory=list)
    skipped: int = 0  # 진입 안 한 (종목,일) 수
    evaluated: int = 0


def _round_trip_cost(params: StrategyParams) -> float:
    """왕복 거래비용 (수익률에서 차감할 근사치)."""
    return params.fee_rate * 2 + params.tax_rate + params.slippage * 2


def run_backtest(
    data_by_code: dict[str, list[DayData]], params: StrategyParams
) -> BacktestResult:
    """종목별 일자 정렬된 DayData 시퀀스로 백테스트 수행."""
    result = BacktestResult()
    cost = _round_trip_cost(params)

    for code, days in data_by_code.items():
        days = sorted(days, key=lambda d: d.trade_date)
        for i, day in enumerate(days):
            result.evaluated += 1
            decision: Decision = evaluate(day, params)
            if not decision.enter:
                result.skipped += 1
                continue

            exit_idx = i + params.hold_days
            if exit_idx >= len(days):
                # 청산일 데이터 없음 → 체결 불가 (현실에선 보유 지속)
                continue
            exit_day = days[exit_idx]
            entry_price = decision.price
            exit_price = exit_day.open_price
            if entry_price <= 0:
                continue

            gross = exit_price / entry_price - 1.0
            net = gross - cost
            result.trades.append(
                Trade(
                    code=code,
                    name=day.meta.name,
                    entry_date=day.trade_date,
                    exit_date=exit_day.trade_date,
                    entry_price=entry_price,
                    exit_price=exit_price,
                    score=decision.score,
                    gross_return=gross,
                    net_return=net,
                    reasons=decision.reasons,
                )
            )

    return result
