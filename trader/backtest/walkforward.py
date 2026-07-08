"""Walk-forward 검증.

단순 train/test 한 번 분리의 문제:
  파라미터를 train에 맞추면 test도 살짝 오염된다 (data snooping).

Walk-forward는 기간을 슬라이딩 윈도우로 굴린다:
  [T0--train--T1][T1--test--T2]
                  [T1--train--T2][T2--test--T3]
                                  [T2--train--T3][T3--test--T4]
  ...

각 폴드에서 train 최적 파라미터로 test를 돌리고, test 거래만 모아
최종 성과를 낸다. 이 과정에서 미래 데이터를 단 한 번도 못 본다.

사용:
  wf = WalkForward(n_splits=5, train_ratio=0.7)
  report = wf.run(data, grid=DEFAULT_GRID)
  print(wf.format_report(report))
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass, field
from datetime import date
from typing import NamedTuple

from trader.backtest import metrics
from trader.backtest.engine import BacktestResult, Trade, run_backtest
from trader.backtest.tune import DEFAULT_GRID, _combos, _evaluate, TuneRow
from trader.data.models import DayData
from trader.strategy.params import StrategyParams


# ── 폴드 1개 결과 ────────────────────────────────────────────────────────────

@dataclass
class FoldResult:
    fold: int
    train_start: date
    train_end: date
    test_start: date
    test_end: date
    best_params: dict          # train에서 고른 파라미터 오버라이드
    train_row: TuneRow | None  # train 성과
    test_result: BacktestResult
    test_metrics: metrics.Metrics
    test_trades: list[Trade] = field(default_factory=list)


# ── Walk-forward 전체 보고서 ──────────────────────────────────────────────────

@dataclass
class WFReport:
    folds: list[FoldResult]
    oos_trades: list[Trade]    # 전 폴드 test 거래 합산 (Out-Of-Sample)
    oos_metrics: metrics.Metrics
    n_folds_valid: int         # 거래 발생 폴드 수
    param_stability: dict[str, float]  # 파라미터별 선택 일관성(0~1)


# ── Walk-forward 엔진 ─────────────────────────────────────────────────────────

class WalkForward:
    """슬라이딩 윈도우 Walk-forward 검증기.

    Args:
        n_splits:    몇 개 폴드로 나눌지 (기본 5)
        train_ratio: 각 윈도우에서 train 비율 (기본 0.7 = 70%)
        min_trades:  train 최적 조합이 최소 이 거래수 이상이어야 채택
    """

    def __init__(
        self,
        n_splits: int = 5,
        train_ratio: float = 0.7,
        min_trades: int = 5,
    ) -> None:
        self.n_splits = n_splits
        self.train_ratio = train_ratio
        self.min_trades = min_trades

    # ── 날짜 슬라이스 ──────────────────────────────────────────────────────────

    def _all_dates(self, data: dict[str, list[DayData]]) -> list[date]:
        dates: set[date] = set()
        for days in data.values():
            for d in days:
                dates.add(d.trade_date)
        return sorted(dates)

    def _make_windows(
        self, dates: list[date]
    ) -> list[tuple[date, date, date, date]]:
        """(train_start, train_end, test_start, test_end) 목록."""
        n = len(dates)
        if n < 10:
            return []

        # 각 폴드의 test 구간을 균등하게 나눈다
        # 전체를 (n_splits + train 오버랩) 으로 분할
        test_size = n // (self.n_splits + 1)
        windows = []
        for k in range(self.n_splits):
            test_start_idx = test_size * (k + 1)
            test_end_idx = min(test_start_idx + test_size, n) - 1
            if test_end_idx >= n:
                break
            # train: test_start 이전의 train_ratio 비율
            avail = test_start_idx
            train_size = max(1, int(avail * self.train_ratio))
            train_start_idx = max(0, test_start_idx - train_size)
            windows.append((
                dates[train_start_idx],
                dates[test_start_idx - 1],
                dates[test_start_idx],
                dates[test_end_idx],
            ))
        return windows

    # ── 데이터 슬라이스 ────────────────────────────────────────────────────────

    def _slice(
        self, data: dict[str, list[DayData]], start: date, end: date
    ) -> dict[str, list[DayData]]:
        out: dict[str, list[DayData]] = {}
        for code, days in data.items():
            sl = [d for d in days if start <= d.trade_date <= end]
            if sl:
                out[code] = sl
        return out

    # ── 메인 실행 ─────────────────────────────────────────────────────────────

    def run(
        self,
        data: dict[str, list[DayData]],
        grid: dict[str, list] | None = None,
        base: StrategyParams | None = None,
    ) -> WFReport:
        grid = grid or DEFAULT_GRID
        base = base or StrategyParams()
        dates = self._all_dates(data)
        windows = self._make_windows(dates)

        if not windows:
            raise ValueError(
                f"데이터 날짜 수({len(dates)})가 너무 적어 walk-forward를 구성할 수 없습니다."
            )

        folds: list[FoldResult] = []
        oos_trades: list[Trade] = []
        param_votes: dict[str, list] = {k: [] for k in grid}

        for i, (tr_s, tr_e, te_s, te_e) in enumerate(windows, 1):
            train_data = self._slice(data, tr_s, tr_e)
            test_data = self._slice(data, te_s, te_e)

            # 1) Train: 그리드 스윕 → 최적 파라미터
            combos = _combos(grid)
            train_rows = [_evaluate(train_data, ov, base) for ov in combos]
            valid = [r for r in train_rows if r.n_trades >= self.min_trades]
            if not valid:
                # 거래가 너무 적으면 기본 파라미터 사용
                best_ov: dict = {}
                best_row: TuneRow | None = None
            else:
                best_row = max(valid, key=lambda r: r.score())
                best_ov = best_row.overrides
                for k, v in best_ov.items():
                    if k in param_votes:
                        param_votes[k].append(v)

            # 2) Test: 최적 파라미터로 OOS 백테스트
            test_params = dataclasses.replace(base, **best_ov)
            test_result = run_backtest(test_data, test_params)
            test_m = metrics.compute(test_result)

            folds.append(FoldResult(
                fold=i,
                train_start=tr_s, train_end=tr_e,
                test_start=te_s, test_end=te_e,
                best_params=best_ov,
                train_row=best_row,
                test_result=test_result,
                test_metrics=test_m,
                test_trades=list(test_result.trades),
            ))
            oos_trades.extend(test_result.trades)

        # 전 폴드 합산 OOS 성과
        combined = BacktestResult(trades=oos_trades)
        oos_m = metrics.compute(combined)

        # 파라미터 안정성: 각 파라미터에서 최빈값 선택 비율
        stability: dict[str, float] = {}
        for k, votes in param_votes.items():
            if not votes:
                stability[k] = 0.0
                continue
            mode_count = max(votes.count(v) for v in set(votes))
            stability[k] = mode_count / len(votes)

        return WFReport(
            folds=folds,
            oos_trades=oos_trades,
            oos_metrics=oos_m,
            n_folds_valid=sum(1 for f in folds if f.test_metrics.n_trades > 0),
            param_stability=stability,
        )

    # ── 보고서 포매팅 ─────────────────────────────────────────────────────────

    def format_report(self, report: WFReport) -> str:
        lines = ["=" * 70, "  Walk-Forward 검증 결과", "=" * 70]

        for f in report.folds:
            tr_m = f.train_row
            lines.append(
                f"\n[폴드 {f.fold}]  "
                f"train {f.train_start}~{f.train_end}  "
                f"test {f.test_start}~{f.test_end}"
            )
            if tr_m:
                lines.append(
                    f"  Train 최적: {', '.join(f'{k}={v}' for k,v in f.best_params.items())} "
                    f"→ 복리 {tr_m.compound:+.1%}, 거래 {tr_m.n_trades}건"
                )
            else:
                lines.append("  Train 최적: (거래 부족, 기본 파라미터 사용)")

            tm = f.test_metrics
            if tm.n_trades == 0:
                lines.append("  Test OOS:  거래 없음")
            else:
                lines.append(
                    f"  Test OOS:  복리 {tm.total_return_compound:+.1%}, "
                    f"승률 {tm.win_rate:.0%}, PF {tm.profit_factor:.2f}, "
                    f"거래 {tm.n_trades}건"
                )

        # 전체 OOS 합산
        import math as _math
        om = report.oos_metrics
        _inf = lambda v: "∞" if _math.isinf(v) else f"{v:.2f}"
        lines += [
            "\n" + "─" * 70,
            "  전체 OOS (Out-of-Sample) 합산",
            "─" * 70,
            f"  총 거래수       : {om.n_trades}",
            f"  승률            : {om.win_rate:.1%}",
            f"  평균 수익(건당)  : {om.avg_return:+.2%}",
            f"  누적 복리 수익   : {om.total_return_compound:+.2%}",
            f"  Profit Factor   : {_inf(om.profit_factor)}",
            f"  Sharpe (연율)   : {om.sharpe:+.2f}",
            f"  Sortino (연율)  : {_inf(om.sortino)}",
            f"  MDD             : {om.max_drawdown:.1%}",
            f"  Calmar          : {_inf(om.calmar)}",
            f"  회전율           : {om.turnover:.2f}건/일",
            f"  유효 폴드        : {report.n_folds_valid}/{len(report.folds)}",
        ]

        # 파라미터 안정성
        if report.param_stability:
            lines += ["\n  파라미터 안정성 (폴드 간 최빈값 일관성)"]
            for k, v in sorted(report.param_stability.items(), key=lambda x: -x[1]):
                bar = "█" * int(v * 10) + "░" * (10 - int(v * 10))
                lines.append(f"  {k:<30} {bar} {v:.0%}")

        # 해석 가이드
        lines += [
            "\n" + "─" * 70,
            "  해석 가이드",
            "─" * 70,
            "  ✅ OOS 복리 > 0, PF > 1.2, 유효폴드 ≥ 60% → 전략에 엣지 존재 가능",
            "  ⚠️  Train >> Test 성과 격차 크면 과최적화 의심",
            "  ⚠️  파라미터 안정성 < 50%면 파라미터에 의존 말 것",
            "  ❌ 거래 수 < 30이면 통계적으로 무의미 (분봉 데이터 더 누적할 것)",
            "=" * 70,
        ]
        return "\n".join(lines)
