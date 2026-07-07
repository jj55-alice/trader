"""트랙 분류기 + 풀데이 거래대금 추정 테스트."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.strategy.params import StrategyParams
from trader.universe.track import (
    SESSION_MINUTES, classify_track, projected_trading_value,
)

LARGE = StrategyParams(min_trading_value=500, min_float_cap=3000, max_float_cap=15000)
SMALL = StrategyParams(min_trading_value=150, min_float_cap=500, max_float_cap=3000)


def test_projected_scales_to_full_session():
    # 360분 경과에 360억 → 종일 390억
    assert abs(projected_trading_value(360, 360) - 390) < 1e-6


def test_projected_guards_zero_elapsed():
    assert projected_trading_value(100, 0) == 100


def test_projected_full_session_is_identity():
    assert abs(projected_trading_value(500, SESSION_MINUTES) - 500) < 1e-6


def test_classify_large_when_liquid_and_bigcap():
    assert classify_track(float_cap=8000, projected_value=600, large=LARGE, small=SMALL) == "LARGE"


def test_classify_small_when_midcap():
    assert classify_track(float_cap=1500, projected_value=200, large=LARGE, small=SMALL) == "SMALL"


def test_classify_none_when_too_illiquid():
    # 중소형 거래대금 하한(150) 미달
    assert classify_track(float_cap=1500, projected_value=100, large=LARGE, small=SMALL) is None


def test_classify_none_when_between_windows():
    # 유통시총 3000~15000 사이지만 거래대금이 대형 하한 미달 & 시총이 중소형 상한 초과
    assert classify_track(float_cap=4000, projected_value=200, large=LARGE, small=SMALL) is None
