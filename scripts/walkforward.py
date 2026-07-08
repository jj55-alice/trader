#!/usr/bin/env python3
"""Walk-Forward 검증 실행 스크립트.

합성 데이터 또는 적재된 실데이터로 walk-forward 검증을 수행한다.
단순 train/test 1회 분리보다 과최적화를 훨씬 잘 잡아낸다.

사용:
  python3 scripts/walkforward.py                      # 합성 데이터, 5폴드
  python3 scripts/walkforward.py --source recorded    # 적재 실데이터
  python3 scripts/walkforward.py --splits 3           # 3폴드
  python3 scripts/walkforward.py --min-trades 3       # 폴드당 최소 거래수 완화
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest.sample_data import generate
from trader.backtest.walkforward import WalkForward
from trader.data.recorder import load_all


def main() -> None:
    ap = argparse.ArgumentParser(description="Walk-forward 검증")
    ap.add_argument("--source", choices=["sample", "recorded"], default="sample")
    ap.add_argument("--splits", type=int, default=5, help="폴드 수 (기본 5)")
    ap.add_argument("--train-ratio", type=float, default=0.7,
                    help="각 폴드 내 train 비율 (기본 0.7)")
    ap.add_argument("--min-trades", type=int, default=5,
                    help="폴드당 최소 거래수 (기본 5)")
    args = ap.parse_args()

    # 데이터 로드
    if args.source == "recorded":
        data = load_all()
        if not data:
            print("적재된 실데이터가 없습니다. 먼저 record_today.py를 실행하세요.")
            sys.exit(1)
        total_days = sum(len(v) for v in data.values())
        print(f"실데이터 로드: {len(data)}종목, {total_days}일치")
    else:
        data = generate(n_codes=20, n_days=120, seed=42)
        total_days = sum(len(v) for v in data.values())
        print(f"합성 데이터 로드: {len(data)}종목, {total_days}일치")

    # Walk-forward 실행
    wf = WalkForward(
        n_splits=args.splits,
        train_ratio=args.train_ratio,
        min_trades=args.min_trades,
    )

    print(f"\nWalk-forward 시작: {args.splits}폴드, train {args.train_ratio:.0%}")
    print("(각 폴드: train → 최적 파라미터 찾기 → test OOS 평가)\n")

    try:
        report = wf.run(data)
    except ValueError as e:
        print(f"오류: {e}")
        sys.exit(1)

    print(wf.format_report(report))

    # 거래 수 경고
    if report.oos_metrics.n_trades < 30:
        print(
            f"\n⚠️  OOS 총 거래수 {report.oos_metrics.n_trades}건 — 30건 미만이라 "
            "통계적 신뢰도가 낮습니다.\n"
            "   분봉 데이터를 더 누적하거나 --source recorded로 실데이터를 쓰세요."
        )


if __name__ == "__main__":
    main()
