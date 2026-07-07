"""마틴게일 물타기 사다리 테스트."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.strategy.martingale import MartingaleParams, seed_fraction


def test_seed_fraction_equal_when_ratio_one():
    # ratio=1 (등량)이면 씨앗 비중 = 1/(N+1)
    p = MartingaleParams(ratio=1.0, max_rounds=4)
    assert abs(seed_fraction(p) - 1.0 / 5) < 1e-9


def test_seed_fraction_geometric():
    # ratio=2, N=4 → Σ 2^k (k=0..4) = 31 → 씨앗 = 1/31
    p = MartingaleParams(ratio=2.0, max_rounds=4)
    assert abs(seed_fraction(p) - 1.0 / 31) < 1e-9


def test_seed_fraction_defaults_frozen():
    p = MartingaleParams()
    assert p.ratio == 2.0 and p.max_rounds == 4 and p.step == 0.03
