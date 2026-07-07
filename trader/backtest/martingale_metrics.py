"""마틴게일 백테스트 지표. 핵심은 에쿼티 기준 MDD와 파산확률.

일반 전략 지표(승률/PF/Sharpe)로는 마틴게일의 꼬리 리스크가 드러나지 않는다.
따라서 자본이 반토막(기본 ruin_level=0.5) 나는 경로 비율을 몬테카를로로 추정한다.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date

from trader.backtest.martingale_backtest import MartingaleResult


def equity_max_drawdown(curve: list[tuple[date, float]]) -> float:
    """에쿼티 곡선의 최대낙폭(양수, 0~1)."""
    peak = float("-inf")
    mdd = 0.0
    for _dt, v in curve:
        if v > peak:
            peak = v
        if peak > 0:
            dd = (peak - v) / peak
            if dd > mdd:
                mdd = dd
    return mdd


def bankruptcy_probability(
    returns: list[float],
    ladder_budget_ratio: float,
    ruin_level: float = 0.5,
    n_sims: int = 2000,
    seed: int = 0,
) -> float:
    """사다리 순수익률 복원추출 → 고정비율 베팅 반복 시뮬. 파산 경로 비율.

    각 스텝에서 자본의 ladder_budget_ratio 만큼을 한 사다리에 걸고, 표본에서
    뽑은 수익률 r을 적용한다: equity *= (1 + ratio*r). ruin_level 이하로 떨어지면
    그 경로는 파산으로 집계한다.
    """
    if not returns:
        return 0.0
    rng = random.Random(seed)
    n = len(returns)
    ruined = 0
    for _ in range(n_sims):
        eq = 1.0
        for _ in range(n):
            r = returns[rng.randrange(n)]
            eq *= 1.0 + ladder_budget_ratio * r
            if eq <= ruin_level:
                ruined += 1
                break
    return ruined / n_sims


@dataclass
class MartingaleSummary:
    n_ladders: int
    win_rate: float
    avg_return: float
    total_return: float   # 에쿼티 곡선 시작→끝 총수익률
    equity_mdd: float
    bankruptcy_prob: float
    worst_return: float
    avg_rounds: float


def summarize(res: MartingaleResult, mparams_budget_ratio: float) -> MartingaleSummary:
    rets = [o.net_return for o in res.outcomes]
    n = len(rets)
    if n == 0:
        return MartingaleSummary(0, 0, 0, 0, 0, 0, 0, 0)
    wins = [r for r in rets if r > 0]
    start = res.starting_capital
    end = res.equity_curve[-1][1] if res.equity_curve else start
    return MartingaleSummary(
        n_ladders=n,
        win_rate=len(wins) / n,
        avg_return=sum(rets) / n,
        total_return=(end / start - 1.0) if start > 0 else 0.0,
        equity_mdd=equity_max_drawdown(res.equity_curve),
        bankruptcy_prob=bankruptcy_probability(rets, mparams_budget_ratio),
        worst_return=min(rets),
        avg_rounds=sum(o.rounds_used for o in res.outcomes) / n,
    )


def format_martingale_report(s: MartingaleSummary) -> str:
    lines = [
        "=" * 60,
        "  마틴게일 물타기 백테스트 결과",
        "=" * 60,
        f"  사다리 수         : {s.n_ladders}",
        f"  승률              : {s.win_rate:.1%}",
        f"  건당 평균 수익률  : {s.avg_return:+.2%}",
        f"  평균 물타기 회차  : {s.avg_rounds:.2f}",
        "-" * 60,
        f"  총수익률(에쿼티)  : {s.total_return:+.2%}",
        f"  최대낙폭 (MDD)    : {s.equity_mdd:.1%}",
        f"  최악 건당 손실    : {s.worst_return:+.2%}",
        f"  ★ 파산확률(-50%)  : {s.bankruptcy_prob:.1%}",
        "=" * 60,
    ]
    return "\n".join(lines)
