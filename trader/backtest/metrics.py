"""백테스트 성과 지표 계산 및 요약 출력."""

from __future__ import annotations

import math
from dataclasses import dataclass

from trader.backtest.engine import BacktestResult


@dataclass
class Metrics:
    n_trades: int
    win_rate: float
    avg_return: float
    total_return_compound: float  # 동일비중 순차 복리 가정
    best: float
    worst: float
    profit_factor: float
    sharpe_like: float  # 거래 단위 평균/표준편차 (연율화 아님)


def compute(result: BacktestResult) -> Metrics:
    rets = [t.net_return for t in result.trades]
    n = len(rets)
    if n == 0:
        return Metrics(0, 0, 0, 0, 0, 0, 0, 0)

    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r < 0]
    avg = sum(rets) / n
    std = math.sqrt(sum((r - avg) ** 2 for r in rets) / n) if n > 1 else 0.0

    compound = 1.0
    for r in rets:
        compound *= 1.0 + r

    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = (gross_win / gross_loss) if gross_loss > 0 else float("inf")

    return Metrics(
        n_trades=n,
        win_rate=len(wins) / n,
        avg_return=avg,
        total_return_compound=compound - 1.0,
        best=max(rets),
        worst=min(rets),
        profit_factor=pf,
        sharpe_like=(avg / std) if std > 0 else 0.0,
    )


def format_report(result: BacktestResult, m: Metrics) -> str:
    lines = [
        "=" * 56,
        "  백테스트 결과 요약",
        "=" * 56,
        f"  평가 (종목,일) 수 : {result.evaluated}",
        f"  진입 건수         : {m.n_trades}",
        f"  진입 제외         : {result.skipped}",
        "-" * 56,
        f"  승률              : {m.win_rate:.1%}",
        f"  평균 수익률(건당) : {m.avg_return:+.2%}",
        f"  누적 복리 수익률  : {m.total_return_compound:+.2%}",
        f"  최고 / 최저       : {m.best:+.2%} / {m.worst:+.2%}",
        f"  Profit Factor     : {m.profit_factor:.2f}",
        f"  Sharpe-like       : {m.sharpe_like:.2f}",
        "=" * 56,
    ]
    return "\n".join(lines)
