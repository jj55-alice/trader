#!/usr/bin/env python3
"""파라미터 튜닝 실행 진입점.

데이터 소스:
  --source sample   합성 데이터 (기본, 오프라인 동작)
  --source recorded 적재된 실데이터 (data/minutes)

train/test 분할로 과최적화를 점검한다. 상위 조합을 train에서 고른 뒤
같은 조합의 test 성과를 함께 출력.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest import metrics, tune
from trader.backtest.engine import run_backtest
from trader.backtest.sample_data import generate
from trader.strategy.params import StrategyParams


def _all_dates(data) -> list[date]:
    return sorted({d.trade_date for days in data.values() for d in days})


def main() -> None:
    ap = argparse.ArgumentParser(description="전략 파라미터 그리드 튜닝")
    ap.add_argument("--source", choices=["sample", "recorded"], default="sample")
    ap.add_argument("--min-trades", type=int, default=10)
    ap.add_argument("--top", type=int, default=10)
    args = ap.parse_args()

    if args.source == "recorded":
        from trader.data.recorder import load_all

        data = load_all()
        if not data:
            print("적재된 데이터가 없습니다. 먼저 scripts/record_today.py 로 수집하세요.")
            return
    else:
        data = generate(n_codes=8, n_days=120)

    dates = _all_dates(data)
    if len(dates) < 10:
        print("데이터가 너무 적어 train/test 분할이 무의미합니다.")
        cutoff = dates[-1]
    else:
        cutoff = dates[int(len(dates) * 0.7)]  # 앞 70% train

    train, test = tune.split_by_date(data, cutoff)
    print(f"train: {cutoff} 이전 / test: {cutoff} 이후\n")

    rows = tune.sweep(train, min_trades=args.min_trades)
    if not rows:
        print(f"min_trades={args.min_trades} 이상인 조합이 없습니다.")
        return

    print("=== TRAIN 상위 조합 ===")
    print(tune.format_rows(rows, top=args.top))

    print("\n=== 상위 조합의 TEST 성과 (과최적화 점검) ===")
    base = StrategyParams()
    for r in rows[: args.top]:
        params = dataclasses.replace(base, **r.overrides)
        m = metrics.compute(run_backtest(test, params))
        ov = ", ".join(f"{k}={v}" for k, v in r.overrides.items())
        print(
            f"  test 복리 {m.total_return_compound:>+7.1%} "
            f"승률 {m.win_rate:>5.1%} 거래 {m.n_trades:>3}  | {ov}"
        )


if __name__ == "__main__":
    main()
