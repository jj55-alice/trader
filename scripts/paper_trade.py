#!/usr/bin/env python3
"""모의투자 실행 진입점.

  python scripts/paper_trade.py entry      # 후보 평가 후 (모의)매수 — 15:00 직전 실행
  python scripts/paper_trade.py exit       # 보유기간 충족분 (모의)청산 — 장중 실행
  python scripts/paper_trade.py status     # 열린 포지션 확인

기본은 dry-run(주문 미전송). 실제 모의 주문을 내려면 --execute 를 붙인다.
config/settings.yaml 에 KIS 키와 watchlist 가 있어야 한다.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader import config
from trader.broker.kis import KISClient
from trader.live.paper_trader import PaperTrader, PositionStore


def main() -> None:
    ap = argparse.ArgumentParser(description="모의투자 트레이더")
    ap.add_argument("action", choices=["entry", "exit", "status"])
    ap.add_argument("--execute", action="store_true", help="실제 모의주문 전송")
    ap.add_argument("--date", help="거래일 YYYY-MM-DD (기본: 오늘)")
    args = ap.parse_args()

    trade_date = date.fromisoformat(args.date) if args.date else date.today()

    if args.action == "status":
        store = PositionStore()
        if not store.positions:
            print("열린 포지션 없음.")
        for code, p in store.positions.items():
            print(f"  {code}: {p['qty']}주 @ {p['entry_price']:.0f} ({p['entry_date']})")
        return

    cfg = config.load_kis_config()
    params = config.load_strategy_params()
    tcfg = config.load_trading_config()
    client = KISClient(cfg, allow_live=False)  # 모의투자: allow_live 불필요

    track_params = config.load_track_params()
    trader = PaperTrader(
        client=client,
        params=params,
        capital=tcfg["capital"],
        max_positions=tcfg["max_positions"],
        dry_run=not args.execute,
        track_params=track_params,
        track_slots={"LARGE": 3, "SMALL": 2},
    )

    mode = "실행" if args.execute else "DRY-RUN"
    domain = "모의투자" if cfg.paper else "실거래"
    print(f"[{domain} / {mode}] {trade_date} {args.action}\n")

    if args.action == "entry":
        watchlist = config.load_watchlist()
        if not watchlist:
            print("watchlist 가 비어 있습니다. scripts/screen.py 로 생성하거나 "
                  "settings.yaml 에 추가하세요.")
            return
        trader.run_entry(watchlist, trade_date)
    else:  # exit: 실시간 손절/익절 먼저, 그다음 보유기간 만료 청산
        print("[리스크 청산 점검]")
        trader.run_risk_exit()
        print("[보유기간 청산 점검]")
        trader.run_exit(trade_date)


if __name__ == "__main__":
    main()
