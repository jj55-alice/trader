#!/usr/bin/env python3
"""장 마감 후(15:30 이후) 실행 — watchlist 종목의 당일 분봉을 저장한다.

KIS 분봉은 당일치만 제공되므로 매일 적재해야 백테스트 히스토리가 쌓인다.
cron 등으로 평일 15:35경 자동 실행을 권장.

  python scripts/record_today.py
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader import config
from trader.broker.kis import KISClient
from trader.data.kis_loader import build_today_daydata, fetch_universe_info
from trader.data.models import StockMeta
from trader.data.recorder import save_day


def main() -> None:
    trade_date = date.today()
    cfg = config.load_kis_config()
    client = KISClient(cfg)
    watchlist = config.load_watchlist()
    if not watchlist:
        print("watchlist 가 비어 있습니다.")
        return

    for w in watchlist:
        try:
            mktcap, trval = fetch_universe_info(client, w.code)
            meta = StockMeta(w.code, w.name, float_market_cap=mktcap * w.float_ratio)
            day = build_today_daydata(client, meta, trade_date)
            path = save_day(day)
            print(f"저장: {w.code} {w.name} 분봉 {len(day.bars)}개 → {path} "
                  f"(거래대금 {trval:.0f}억, 유통시총 {meta.float_market_cap:.0f}억)")
        except Exception as e:  # noqa: BLE001
            print(f"⚠️ {w.code} 저장 실패: {e}")


if __name__ == "__main__":
    main()
