"""Walk-forward 검증 단위 테스트.

주의: wf.run()에 grid를 주지 않으면 DEFAULT_GRID(162 조합)를 폴드마다 전량
스윕한다. 대형 합성데이터와 곱해지면 단위테스트로는 너무 느리다(수 분+). 여기서는
walk-forward '기계장치'(폴드 구성/OOS 합산/안정성 키/에러)를 검증하는 게 목적이므로,
작은 grid와 작은 데이터로 빠르게 돌린다. grid 키는 DEFAULT_GRID의 부분집합이어야 한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest.sample_data import generate
from trader.backtest.walkforward import WalkForward

# 작은 grid: 키는 DEFAULT_GRID의 부분집합, 값은 2개씩(총 4조합)
_SMALL_GRID = {"hold_days": [1, 2], "min_score_to_enter": [0.0, 1.0]}


def _data():
    return generate(n_codes=6, n_days=45, seed=0)


def test_walkforward_produces_folds():
    wf = WalkForward(n_splits=3, train_ratio=0.7, min_trades=1)
    report = wf.run(_data(), grid=_SMALL_GRID)
    assert len(report.folds) == 3


def test_oos_trades_are_union_of_fold_trades():
    wf = WalkForward(n_splits=3, train_ratio=0.7, min_trades=1)
    report = wf.run(_data(), grid=_SMALL_GRID)
    total_from_folds = sum(len(f.test_trades) for f in report.folds)
    assert len(report.oos_trades) == total_from_folds


def test_format_report_runs_without_error():
    wf = WalkForward(n_splits=3, train_ratio=0.7, min_trades=1)
    report = wf.run(_data(), grid=_SMALL_GRID)
    text = wf.format_report(report)
    assert "Walk-Forward" in text
    assert "OOS" in text


def test_param_stability_keys_match_grid():
    from trader.backtest.tune import DEFAULT_GRID
    wf = WalkForward(n_splits=3, train_ratio=0.7, min_trades=1)
    report = wf.run(_data(), grid=_SMALL_GRID)
    # 안정성 키는 사용한 grid(=DEFAULT_GRID의 부분집합) 키여야 한다
    for k in report.param_stability:
        assert k in DEFAULT_GRID


def test_insufficient_data_raises():
    import pytest
    tiny = generate(n_codes=2, n_days=5, seed=0)
    wf = WalkForward(n_splits=5)
    with pytest.raises(ValueError, match="너무 적어"):
        wf.run(tiny, grid=_SMALL_GRID)
