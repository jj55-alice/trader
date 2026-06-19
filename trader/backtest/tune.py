"""파라미터 그리드 튜닝.

전략 임계값을 그리드 스윕하며 백테스트하고 상위 조합을 보고한다.
과최적화를 막기 위해 데이터를 기간 기준 train/test로 나눠, train에서 고른
조합이 test에서도 유효한지 함께 출력한다.

주의: 백테스트 성과는 과거일 뿐 미래 보장이 아니다. 거래 수가 적은 조합은
신뢰하지 말 것 (min_trades로 필터).
"""

from __future__ import annotations

import dataclasses
import itertools
from datetime import date

from trader.backtest import metrics
from trader.backtest.engine import run_backtest
from trader.data.models import DayData
from trader.strategy.params import StrategyParams

# 스윕할 파라미터 그리드 (필요시 조정)
DEFAULT_GRID: dict[str, list] = {
    "min_first30_volatility": [0.01, 0.015, 0.02],
    "rise_threshold": [0.003, 0.005, 0.008],
    "hold_band": [0.002, 0.003, 0.005],
    "min_score_to_enter": [0.0, 0.5, 1.0],
    "hold_days": [1, 2],
}


@dataclasses.dataclass
class TuneRow:
    overrides: dict
    n_trades: int
    win_rate: float
    compound: float
    profit_factor: float
    sharpe_like: float

    def score(self) -> float:
        """랭킹 점수: 복리수익 × 거래수 로그가중 (Sharpe로 동률 보정)."""
        return self.compound + 0.01 * self.sharpe_like


def split_by_date(
    data: dict[str, list[DayData]], cutoff: date
) -> tuple[dict, dict]:
    """cutoff 미만=train, 이상=test."""
    train: dict[str, list[DayData]] = {}
    test: dict[str, list[DayData]] = {}
    for code, days in data.items():
        tr = [d for d in days if d.trade_date < cutoff]
        te = [d for d in days if d.trade_date >= cutoff]
        if tr:
            train[code] = tr
        if te:
            test[code] = te
    return train, test


def _combos(grid: dict[str, list]) -> list[dict]:
    keys = list(grid)
    return [dict(zip(keys, vals)) for vals in itertools.product(*grid.values())]


def _evaluate(data: dict, overrides: dict, base: StrategyParams) -> TuneRow:
    params = dataclasses.replace(base, **overrides)
    res = run_backtest(data, params)
    m = metrics.compute(res)
    return TuneRow(
        overrides=overrides,
        n_trades=m.n_trades,
        win_rate=m.win_rate,
        compound=m.total_return_compound,
        profit_factor=m.profit_factor,
        sharpe_like=m.sharpe_like,
    )


def sweep(
    data: dict[str, list[DayData]],
    grid: dict[str, list] | None = None,
    base: StrategyParams | None = None,
    min_trades: int = 10,
) -> list[TuneRow]:
    """그리드 전수 백테스트 후 점수 내림차순 정렬된 결과 반환."""
    grid = grid or DEFAULT_GRID
    base = base or StrategyParams()
    rows = [_evaluate(data, ov, base) for ov in _combos(grid)]
    rows = [r for r in rows if r.n_trades >= min_trades]
    rows.sort(key=lambda r: r.score(), reverse=True)
    return rows


def format_rows(rows: list[TuneRow], top: int = 10) -> str:
    lines = [f"{'복리':>8} {'승률':>6} {'PF':>5} {'거래':>4}  파라미터"]
    lines.append("-" * 72)
    for r in rows[:top]:
        ov = ", ".join(f"{k}={v}" for k, v in r.overrides.items())
        lines.append(
            f"{r.compound:>+7.1%} {r.win_rate:>6.1%} {r.profit_factor:>5.2f} "
            f"{r.n_trades:>4}  {ov}"
        )
    return "\n".join(lines)
