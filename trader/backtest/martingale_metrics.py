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
    capital_returns: list[float],
    ruin_level: float = 0.5,
    n_sims: int = 2000,
    seed: int = 0,
) -> float:
    """자본 대비 사다리 수익률(capital-relative) 복원추출 부트스트랩 → 파산 경로 비율.

    capital_returns[i] = invested_i / starting_capital * net_return_i 로,
    사다리별 실제 투입 규모(마틴게일 물타기로 커진 경우 포함)가 이미 가중돼
    있다. 따라서 여기서는 고정비율을 추가로 곱하지 않고 그대로 자본에
    반영한다: equity *= (1 + r). ruin_level 이하로 떨어지면 그 경로는
    파산으로 집계한다(경로당 1회만 카운트).

    한계: 이 부트스트랩은 사다리별 outcome을 IID로 복원추출하므로, 시장
    급락으로 여러 사다리가 동시에 손절되는 상관 리스크(correlated tail)는
    과소평가한다. 실현 경로의 실제 낙폭은 equity_mdd가 보여주며, 이 값은
    그와 별개로 재표본 기반의 꼬리 추정치일 뿐이다.
    """
    if not capital_returns:
        return 0.0
    rng = random.Random(seed)
    n = len(capital_returns)
    ruined = 0
    for _ in range(n_sims):
        eq = 1.0
        for _ in range(n):
            r = capital_returns[rng.randrange(n)]
            eq *= 1.0 + r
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


def summarize(res: MartingaleResult) -> MartingaleSummary:
    rets = [o.net_return for o in res.outcomes]
    n = len(rets)
    if n == 0:
        return MartingaleSummary(0, 0, 0, 0, 0, 0, 0, 0)
    wins = [r for r in rets if r > 0]
    start = res.starting_capital
    end = res.equity_curve[-1][1] if res.equity_curve else start
    # 자본 대비 사다리별 수익률: invested/starting_capital * net_return.
    # 물타기로 투입 규모가 커진 사다리(파산급 손실)가 씨앗만 체결되고 끝난
    # 사다리보다 파산확률에 더 크게 반영되도록 한다(마틴게일 비대칭 보존).
    roc = [o.invested / start * o.net_return for o in res.outcomes] if start > 0 else []
    return MartingaleSummary(
        n_ladders=n,
        win_rate=len(wins) / n,
        avg_return=sum(rets) / n,
        total_return=(end / start - 1.0) if start > 0 else 0.0,
        equity_mdd=equity_max_drawdown(res.equity_curve),
        bankruptcy_prob=bankruptcy_probability(roc),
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
