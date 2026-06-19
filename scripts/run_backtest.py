#!/usr/bin/env python3
"""백테스트 실행 진입점.

사용:
    python scripts/run_backtest.py                # 합성 데이터로 실행
    python scripts/run_backtest.py --trades 20    # 체결 내역 일부 출력
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 프로젝트 루트를 import 경로에 추가
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest import metrics
from trader.backtest.engine import run_backtest
from trader.backtest.sample_data import generate
from trader.strategy.params import StrategyParams


def main() -> None:
    ap = argparse.ArgumentParser(description="종가 베팅 전략 백테스트")
    ap.add_argument("--codes", type=int, default=6, help="종목 수")
    ap.add_argument("--days", type=int, default=40, help="영업일 수")
    ap.add_argument("--seed", type=int, default=7, help="난수 시드")
    ap.add_argument("--trades", type=int, default=10, help="출력할 체결 내역 수")
    args = ap.parse_args()

    params = StrategyParams()
    data = generate(n_codes=args.codes, n_days=args.days, seed=args.seed)
    result = run_backtest(data, params)
    m = metrics.compute(result)

    print(metrics.format_report(result, m))

    if args.trades and result.trades:
        print(f"\n체결 내역 (상위 {args.trades}건):")
        print("-" * 56)
        for t in result.trades[: args.trades]:
            print(
                f"  {t.entry_date} {t.name}({t.code}) "
                f"score={t.score:+.2f} "
                f"{t.entry_price:.0f}→{t.exit_price:.0f} "
                f"net={t.net_return:+.2%}"
            )


if __name__ == "__main__":
    main()
