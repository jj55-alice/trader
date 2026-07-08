"""트랙 프로파일 로더 테스트."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.config import load_track_params


def test_load_track_params_fallback_defaults(tmp_path):
    # settings.yaml 없음 → 스펙 제안값 폴백
    profiles = load_track_params(tmp_path / "none.yaml")
    assert set(profiles) == {"LARGE", "SMALL"}
    large, small = profiles["LARGE"], profiles["SMALL"]
    assert large.min_trading_value == 500 and large.min_float_cap == 3000 and large.max_float_cap == 15000
    assert small.min_trading_value == 150 and small.min_float_cap == 500 and small.max_float_cap == 3000
    assert small.require_recover_after_break is True
    assert large.require_recover_after_break is False


def test_load_track_params_yaml_override(tmp_path):
    y = tmp_path / "settings.yaml"
    y.write_text(
        "strategy:\n  hold_days: 1\n"
        "tracks:\n"
        "  large:\n    min_trading_value: 800\n    hold_days: 2\n"
        "  small:\n    min_trading_value: 120\n    require_recover_after_break: true\n"
    )
    profiles = load_track_params(y)
    assert profiles["LARGE"].min_trading_value == 800
    assert profiles["LARGE"].hold_days == 2
    assert profiles["SMALL"].min_trading_value == 120
    assert profiles["SMALL"].require_recover_after_break is True
