"""성과 지표 단위 테스트."""

from __future__ import annotations

import math
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.backtest.engine import BacktestResult, Trade
from trader.backtest.metrics import compute, _mdd


def _trade(ret: float, entry: date | None = None, exit_: date | None = None) -> Trade:
    entry = entry or date(2025, 1, 2)
    exit_ = exit_ or entry + timedelta(days=1)
    return Trade("T", "테스트", entry, exit_, 10000, 10000 * (1 + ret),
                 0.0, ret, ret)


def _result(rets: list[float]) -> BacktestResult:
    base = date(2025, 1, 2)
    trades = [_trade(r, base + timedelta(days=i), base + timedelta(days=i+1))
              for i, r in enumerate(rets)]
    r = BacktestResult(trades=trades)
    r.evaluated = len(rets)
    return r


# ── MDD ──────────────────────────────────────────────────────────────────────

def test_mdd_flat_is_zero():
    assert _mdd([0.0, 0.0, 0.0]) == 0.0


def test_mdd_all_positive_is_zero():
    assert _mdd([0.1, 0.2, 0.05]) == 0.0


def test_mdd_single_drop():
    # 1.0 → 0.9: MDD = 10%
    assert abs(_mdd([0.0, -0.1]) - 0.1) < 1e-9


def test_mdd_recovers_then_drops_again():
    # 1.0 → 1.1 → 0.99 → 0.88: peak 1.1, trough 0.88 → MDD ≈ 20%
    assert _mdd([0.1, -0.1, -0.1]) > 0.15


def test_mdd_empty_returns_zero():
    assert _mdd([]) == 0.0


# ── compute ──────────────────────────────────────────────────────────────────

def test_compute_empty_result():
    r = BacktestResult()
    r.evaluated = 0
    m = compute(r)
    assert m.n_trades == 0
    assert m.sharpe == 0
    assert m.max_drawdown == 0


def test_compute_all_wins():
    m = compute(_result([0.05, 0.03, 0.04]))
    assert m.win_rate == 1.0
    assert m.profit_factor == float("inf")
    assert m.sortino == float("inf")  # 하락 없으면 sortino=inf
    assert m.max_drawdown == 0.0


def test_compute_all_losses():
    m = compute(_result([-0.03, -0.02, -0.04]))
    assert m.win_rate == 0.0
    assert m.profit_factor == 0.0
    assert m.max_drawdown > 0


def test_sharpe_positive_when_avg_positive():
    m = compute(_result([0.05, 0.03, -0.01, 0.04, 0.02]))
    assert m.sharpe > 0


def test_sharpe_negative_when_avg_negative():
    m = compute(_result([-0.03, -0.02, 0.01, -0.04, -0.01]))
    assert m.sharpe < 0


def test_sortino_higher_than_sharpe_when_wins_dominate():
    # 이익이 많고 손실이 작으면 sortino > sharpe (분모가 더 작음)
    m = compute(_result([0.05, 0.04, 0.03, -0.01, 0.06]))
    assert m.sortino > m.sharpe


def test_calmar_positive_when_profitable():
    m = compute(_result([0.05, 0.03, -0.01, 0.04, -0.02, 0.05]))
    assert m.calmar > 0


def test_turnover_equals_trades_per_day():
    # 10거래, 약 10 영업일 → 회전율 ≈ 1건/일
    rets = [0.01] * 10
    m = compute(_result(rets))
    assert 0.1 < m.turnover < 5.0  # 합리적 범위


def test_format_report_contains_new_fields():
    from trader.backtest.metrics import format_report
    result = _result([0.05, -0.02, 0.03, -0.01, 0.04])
    m = compute(result)
    report = format_report(result, m)
    assert "Sharpe" in report
    assert "Sortino" in report
    assert "MDD" in report
    assert "Calmar" in report
    assert "일 평균 거래" in report
