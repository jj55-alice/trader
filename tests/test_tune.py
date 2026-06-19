"""튜닝 스윕 스모크 테스트 (합성 데이터, 오프라인)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest import tune
from trader.backtest.sample_data import generate


def test_sweep_returns_ranked_rows():
    data = generate(n_codes=6, n_days=80, seed=3)
    grid = {
        "min_first30_volatility": [0.01, 0.015],
        "hold_days": [1, 2],
    }
    rows = tune.sweep(data, grid=grid, min_trades=5)
    assert rows, "거래 5건 이상인 조합이 있어야 함"
    # 점수 내림차순 정렬 확인
    scores = [r.score() for r in rows]
    assert scores == sorted(scores, reverse=True)


def test_split_by_date_partitions():
    data = generate(n_codes=3, n_days=40, seed=1)
    all_dates = sorted({d.trade_date for days in data.values() for d in days})
    cutoff = all_dates[len(all_dates) // 2]
    train, test = tune.split_by_date(data, cutoff)
    for days in train.values():
        assert all(d.trade_date < cutoff for d in days)
    for days in test.values():
        assert all(d.trade_date >= cutoff for d in days)
