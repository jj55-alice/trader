"""Walk-forward 검증 단위 테스트."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest.sample_data import generate
from trader.backtest.walkforward import WalkForward


def _data():
    return generate(n_codes=10, n_days=60, seed=0)


def test_walkforward_produces_folds():
    wf = WalkForward(n_splits=3, train_ratio=0.7, min_trades=1)
    report = wf.run(_data())
    assert len(report.folds) == 3


def test_oos_trades_are_union_of_fold_trades():
    wf = WalkForward(n_splits=3, train_ratio=0.7, min_trades=1)
    report = wf.run(_data())
    total_from_folds = sum(len(f.test_trades) for f in report.folds)
    assert len(report.oos_trades) == total_from_folds


def test_format_report_runs_without_error():
    wf = WalkForward(n_splits=3, train_ratio=0.7, min_trades=1)
    report = wf.run(_data())
    text = wf.format_report(report)
    assert "Walk-Forward" in text
    assert "OOS" in text


def test_param_stability_keys_match_grid():
    from trader.backtest.tune import DEFAULT_GRID
    wf = WalkForward(n_splits=3, train_ratio=0.7, min_trades=1)
    report = wf.run(_data())
    for k in report.param_stability:
        assert k in DEFAULT_GRID


def test_insufficient_data_raises():
    import pytest
    tiny = generate(n_codes=2, n_days=5, seed=0)
    wf = WalkForward(n_splits=5)
    with pytest.raises(ValueError, match="너무 적어"):
        wf.run(tiny)
