"""분봉 데이터 적재/로드.

KIS 분봉은 당일치만 제공되므로, 매일 장 마감 후 그날의 DayData를 저장해
백테스트용 히스토리를 누적한다. 표준 라이브러리(csv/json)만 사용.

저장 구조:
  data/minutes/<code>/<YYYYMMDD>.csv   # 분봉 OHLCV
  data/minutes/<code>/<YYYYMMDD>.json  # 메타 + 일봉 컨텍스트
"""

from __future__ import annotations

import csv
import json
from datetime import date, datetime
from pathlib import Path

from trader.data.models import DailyContext, DayData, MinuteBar, StockMeta

DEFAULT_DIR = Path("data/minutes")
_COLS = ["ts", "open", "high", "low", "close", "volume", "value"]


def save_day(day: DayData, base_dir: Path = DEFAULT_DIR) -> Path:
    """하루치 DayData를 CSV(분봉)+JSON(메타/일봉)으로 저장. CSV 경로 반환."""
    d = base_dir / day.meta.code
    d.mkdir(parents=True, exist_ok=True)
    stamp = day.trade_date.strftime("%Y%m%d")
    csv_path = d / f"{stamp}.csv"

    with csv_path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(_COLS)
        for b in day.bars:
            w.writerow(
                [b.ts.isoformat(), b.open, b.high, b.low, b.close, b.volume, b.value]
            )

    meta_path = d / f"{stamp}.json"
    meta_path.write_text(
        json.dumps(
            {
                "code": day.meta.code,
                "name": day.meta.name,
                "float_market_cap": day.meta.float_market_cap,
                "trade_date": day.trade_date.isoformat(),
                "daily": {
                    "prev_close": day.daily.prev_close,
                    "ma5": day.daily.ma5,
                    "ma20": day.daily.ma20,
                    "ma60": day.daily.ma60,
                    "smart_money_net": day.daily.smart_money_net,
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return csv_path


def _load_one(csv_path: Path) -> DayData:
    meta_path = csv_path.with_suffix(".json")
    m = json.loads(meta_path.read_text())
    meta = StockMeta(m["code"], m["name"], float(m["float_market_cap"]))
    trade_date = date.fromisoformat(m["trade_date"])
    dl = m["daily"]
    daily = DailyContext(
        trade_date, dl["prev_close"], dl["ma5"], dl["ma20"], dl["ma60"],
        smart_money_net=dl.get("smart_money_net", 0.0),
    )
    bars: list[MinuteBar] = []
    with csv_path.open(newline="") as f:
        for row in csv.DictReader(f):
            bars.append(
                MinuteBar(
                    ts=datetime.fromisoformat(row["ts"]),
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=int(row["volume"]),
                    value=float(row["value"]),
                )
            )
    return DayData(meta=meta, trade_date=trade_date, bars=bars, daily=daily)


def load_all(base_dir: Path = DEFAULT_DIR) -> dict[str, list[DayData]]:
    """적재된 모든 분봉을 {종목코드: [DayData...]}로 로드 (백테스트 입력)."""
    base_dir = Path(base_dir)
    data: dict[str, list[DayData]] = {}
    if not base_dir.exists():
        return data
    for code_dir in sorted(base_dir.iterdir()):
        if not code_dir.is_dir():
            continue
        days = [
            _load_one(p)
            for p in sorted(code_dir.glob("*.csv"))
            if p.with_suffix(".json").exists()
        ]
        if days:
            data[code_dir.name] = sorted(days, key=lambda x: x.trade_date)
    return data
