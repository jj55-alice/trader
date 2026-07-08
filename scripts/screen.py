#!/usr/bin/env python3
"""자동 종목 스크리닝 (장 전 실행 권장). Rule 7 유니버스를 구성해 watchlist 저장.

  python scripts/screen.py                 # 스크리닝 후 data/watchlist.json 저장
  python scripts/screen.py --no-save       # 출력만 (저장 안 함)
  python scripts/screen.py --float-ratio 0.6

전략 타깃(거래대금 500억↑, 유통시총 1000~3000억)을 KIS 거래/회전율 랭킹에서 추린다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dataclasses

from trader import config
from trader.broker.kis import KISClient
from trader.config import load_track_params
from trader.universe.screener import screen, to_watchlist


def main() -> None:
    ap = argparse.ArgumentParser(description="자동 종목 스크리너")
    ap.add_argument("--float-ratio", type=float, default=1.0,
                    help="유통비율 일괄 적용 (모르면 1.0 = 상장시총 그대로)")
    ap.add_argument("--no-save", action="store_true")
    args = ap.parse_args()

    cfg = config.load_kis_config()
    params = config.load_strategy_params()

    # 시세/랭킹 조회는 실거래 도메인으로 — 모의투자 도메인은 가격이 달라 시총 필터가 어긋남
    real_cfg = dataclasses.replace(cfg, paper=False)
    quote_client = KISClient(real_cfg)
    quote_client.issue_token()

    print(f"[시세조회: 실거래 도메인 / 주문: {'모의투자' if cfg.paper else '실거래'}] 스크리닝 중...")
    print(f"조건: 거래대금 ≥ {params.min_trading_value:.0f}억, "
          f"유통시총 {params.min_float_cap:.0f}~{params.max_float_cap:.0f}억, "
          f"float_ratio={args.float_ratio}\n")

    profiles = load_track_params()
    results = screen(quote_client, profiles["LARGE"], profiles["SMALL"], float_ratio=args.float_ratio)
    if not results:
        print("조건을 만족하는 종목이 없습니다.")
        print("(모의투자 도메인은 가격이 실거래와 다를 수 있어 시총 필터가 어긋날 수 있음)")
        return

    print(f"{'종목':<16} {'트랙':<6} {'거래대금':>10} {'유통시총':>10} {'현재가':>10}")
    print("-" * 58)
    for r in results:
        print(f"{r.name[:14]:<16} {r.track:<6} {r.trading_value:>9.0f}억 "
              f"{r.float_cap:>9.0f}억 {r.price:>9,.0f}")

    if not args.no_save:
        wl = to_watchlist(results, float_ratio=args.float_ratio)
        config.save_watchlist(wl)
        print(f"\n✅ {len(wl)}개 종목 → data/watchlist.json 저장 "
              "(paper_trade.py / 대시보드가 사용)")


if __name__ == "__main__":
    main()
