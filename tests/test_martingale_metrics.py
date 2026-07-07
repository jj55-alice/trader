"""마틴게일 지표 테스트."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest.martingale_metrics import (
    bankruptcy_probability, equity_max_drawdown,
)


def test_equity_mdd_basic():
    d0 = date(2025, 1, 6)
    curve = [(d0 + timedelta(days=i), v)
             for i, v in enumerate([100, 120, 90, 130])]
    # 최고 120 → 저점 90 : (120-90)/120 = 0.25
    assert abs(equity_max_drawdown(curve) - 0.25) < 1e-9


def test_equity_mdd_monotonic_up_is_zero():
    d0 = date(2025, 1, 6)
    curve = [(d0 + timedelta(days=i), v) for i, v in enumerate([100, 110, 120])]
    assert equity_max_drawdown(curve) == 0.0


def test_bankruptcy_prob_zero_when_all_wins():
    # 항상 +3% 익절이면 파산 없음
    assert bankruptcy_probability([0.03] * 20, ladder_budget_ratio=0.3,
                                  n_sims=500, seed=1) == 0.0


def test_bankruptcy_prob_positive_with_ruinous_loss():
    # 전액 손실(-1.0)이 섞이고 베팅비율이 높으면 파산 경로 발생
    p = bankruptcy_probability([0.03, 0.03, -1.0], ladder_budget_ratio=0.9,
                               ruin_level=0.5, n_sims=2000, seed=1)
    assert p > 0.0
