"""KIS 데이터 파싱·이평선·레코더 테스트 (라이브 연결 없이 순수 함수 검증)."""

from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.data import recorder
from trader.data.kis_loader import (
    contexts_from_daily,
    latest_context,
    minutes_to_bars,
    parse_daily,
)
from trader.data.models import DailyContext, DayData, MinuteBar, StockMeta


def test_parse_daily_sorts_ascending_and_converts_value():
    rows = [
        {"stck_bsop_date": "20250110", "stck_oprc": "1000", "stck_hgpr": "1100",
         "stck_lwpr": "990", "stck_clpr": "1050", "acml_vol": "10000",
         "acml_tr_pbmn": str(int(50e8))},  # 50억원
        {"stck_bsop_date": "20250108", "stck_oprc": "900", "stck_hgpr": "950",
         "stck_lwpr": "880", "stck_clpr": "920", "acml_vol": "8000",
         "acml_tr_pbmn": str(int(30e8))},
    ]
    parsed = parse_daily(rows)
    assert parsed[0][0] == date(2025, 1, 8)  # 오름차순
    assert parsed[1][0] == date(2025, 1, 10)
    assert abs(parsed[0][6] - 30.0) < 1e-6  # 30억원
    assert abs(parsed[1][6] - 50.0) < 1e-6


def _daily_series(n: int, base: float = 1000.0):
    # 단조 증가 종가 → 정배열 기대. 날짜는 영업일 근사로 증가.
    from datetime import timedelta

    out = []
    d = date(2025, 1, 1)
    for i in range(n):
        out.append((d, base + i, base + i, base + i, base + i, 1000, 10.0))
        d += timedelta(days=1)
    return out


def test_contexts_no_lookahead_and_alignment():
    series = _daily_series(70)
    ctx = contexts_from_daily(series)
    # 60일 미만은 컨텍스트 없음
    assert sum(1 for _ in ctx) == 70 - 60
    sample = next(iter(ctx.values()))
    # 단조 증가 → 단기 이평 > 장기 이평 (정배열)
    assert sample.is_aligned
    assert not sample.is_reverse_arrangement


def test_latest_context_uses_recent_closes():
    series = _daily_series(65)
    ctx = latest_context(series, date(2025, 2, 1))
    assert ctx.prev_close == series[-1][4]
    assert ctx.ma5 > ctx.ma60  # 상승 추세


def test_minutes_to_bars_dedup_and_value():
    rows = [
        {"stck_cntg_hour": "090100", "stck_oprc": "1000", "stck_hgpr": "1010",
         "stck_lwpr": "995", "stck_prpr": "1005", "cntg_vol": "1000"},
        {"stck_cntg_hour": "090000", "stck_oprc": "1000", "stck_hgpr": "1002",
         "stck_lwpr": "999", "stck_prpr": "1001", "cntg_vol": "2000"},
        # 중복 시각 (최신값으로 덮어쓰기)
        {"stck_cntg_hour": "090000", "stck_oprc": "1000", "stck_hgpr": "1003",
         "stck_lwpr": "998", "stck_prpr": "1002", "cntg_vol": "2500"},
    ]
    bars = minutes_to_bars(rows, date(2025, 1, 6))
    assert len(bars) == 2  # dedup
    assert bars[0].ts < bars[1].ts  # 오름차순
    # value = close*vol/1e8
    assert abs(bars[0].value - 1002 * 2500 / 1e8) < 1e-9


def test_recorder_roundtrip(tmp_path):
    meta = StockMeta("005930", "삼성전자", 2000.0)
    daily = DailyContext(date(2025, 1, 6), 70000, 71000, 70000, 69000)
    bars = [
        MinuteBar(datetime(2025, 1, 6, 9, 0), 70000, 70100, 69900, 70050, 100, 7.0),
        MinuteBar(datetime(2025, 1, 6, 9, 1), 70050, 70200, 70000, 70150, 120, 8.4),
    ]
    day = DayData(meta, date(2025, 1, 6), bars, daily)
    recorder.save_day(day, base_dir=tmp_path)
    loaded = recorder.load_all(base_dir=tmp_path)
    assert "005930" in loaded
    rd = loaded["005930"][0]
    assert len(rd.bars) == 2
    assert rd.daily.ma20 == 70000
    assert rd.bars[1].close == 70150
