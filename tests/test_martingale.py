"""마틴게일 물타기 사다리 테스트."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.strategy.martingale import Fill, LadderState, MartingaleParams, open_ladder, seed_fraction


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


def test_open_ladder_places_seed():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03)
    st = open_ladder(entry_price=10000, budget=310_000, params=p)
    # 씨앗 비중 1/31 → 씨앗 금액 = 310000/31 = 10000원, 1주
    assert st.next_round == 1  # 0회차 채워짐, 다음은 1회차
    assert abs(st.invested - 10000) < 1e-6
    assert abs(st.avg_cost - 10000) < 1e-6
    assert abs(st.shares - 1.0) < 1e-9


def test_round_budget_geometric():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03)
    st = open_ladder(entry_price=10000, budget=310_000, params=p)
    assert abs(st.round_budget(0) - 10000) < 1e-6   # 씨앗
    assert abs(st.round_budget(1) - 20000) < 1e-6   # ×2
    assert abs(st.round_budget(4) - 160000) < 1e-6  # ×2^4


def test_trigger_and_target_prices():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03, take_profit=0.03)
    st = open_ladder(entry_price=10000, budget=310_000, params=p)
    assert abs(st.trigger_price(1) - 9700) < 1e-6   # P0*(1-0.03)
    assert abs(st.trigger_price(2) - 9400) < 1e-6   # P0*(1-0.06)
    assert abs(st.target_price() - 10300) < 1e-6    # 평단가*(1.03)
    assert abs(st.next_trigger() - 9700) < 1e-6     # 다음 회차(1) 트리거
