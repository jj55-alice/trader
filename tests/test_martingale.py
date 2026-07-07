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


def _run_path(st: LadderState, path: list[tuple[float, float, float, float]]) -> LadderState:
    """(open, low, high, close) 일봉 시퀀스를 순차 feed (테스트 헬퍼)."""
    for o, low, high, close in path:
        if st.closed:
            break
        st.feed(o, low, high, close)
    return st


def test_feed_adds_rounds_on_drop():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03, take_profit=0.03)
    st = open_ladder(10000, 310_000, p)
    # 저가가 -3%(9700), -6%(9400) 순차로 깨짐 → 1,2회차 추가
    st.feed(open_price=9800, low=9350, high=9800, close=9400)
    assert st.next_round == 3          # 0,1,2회차 체결됨
    # 평단가는 P0보다 낮아짐
    assert st.avg_cost < 10000
    assert not st.closed


def test_feed_take_profit_closes_at_target():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03, take_profit=0.03)
    st = open_ladder(10000, 310_000, p)
    st.feed(open_price=9800, low=9350, high=9800, close=9400)   # 1,2회차 추가, 평단 하락
    target = st.target_price()
    st.feed(open_price=9500, low=9500, high=target + 50, close=target + 20)  # 고가가 익절 도달
    assert st.closed and st.exit_reason == "TAKE_PROFIT"
    assert abs(st.exit_price - target) < 1e-6


def test_feed_hard_stop_after_max_rounds():
    p = MartingaleParams(ratio=2.0, max_rounds=2, step=0.03, take_profit=0.03)
    st = open_ladder(10000, 100_000, p)
    # N=2 → 1,2회차까지 채운 뒤, 다음 트리거(3회차=P0*0.91=9100) 깨면 손절
    # 시가(9600)가 stop(9100)보다 높으므로 min(open, stop)=stop → 트리거가 체결
    st.feed(open_price=9600, low=9050, high=9900, close=9100)
    assert st.closed and st.exit_reason == "STOP"
    assert abs(st.exit_price - 9100) < 1e-6   # trigger_price(3)


def test_feed_hard_stop_gap_down_fills_at_open():
    # 최대회차(N=2) 소진 후, 다음 트리거(3회차=9100)보다 낮게 갭하락 출발
    # (시가 8700) → stop이 아니라 (더 불리한) 시가에 체결돼야 한다.
    p = MartingaleParams(ratio=2.0, max_rounds=2, step=0.03, take_profit=0.03)
    st = open_ladder(10000, 100_000, p)
    st.feed(open_price=8700, low=8600, high=8800, close=8650)
    assert st.closed and st.exit_reason == "STOP"
    assert abs(st.exit_price - 8700) < 1e-6   # min(open=8700, stop=9100)


def test_feed_budget_cap_skips_round():
    # round_budget()이 self.budget 기준 등비수열이라 open_ladder()에 작은
    # budget을 그대로 넘기면 항상 자기일관적으로 딱 맞아떨어져 스킵이 나오지
    # 않는다(31칸 분할이 그 budget 자체에 대해 정확히 100% 소진되도록 설계됨).
    # 실제 스킵은 사다리 진행 중 가용 자본이 줄어드는 상황(동시 사다리 등으로
    # 예산이 사후에 축소되는 경우)에서 발생하므로 그 상황을 재현한다.
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03, take_profit=0.03)
    st2 = open_ladder(10000, 310_000, p)   # 씨앗은 원래 예산 기준으로 체결
    st2.budget = 50_000                    # 이후 예산이 축소된 상황을 가정
    # 저가가 아주 깊게(-20%, 8000) 한 번에 관통
    st2.feed(open_price=8200, low=8000, high=8200, close=8100)
    # 투입 누계가 (축소된) 예산을 넘지 않아야 함
    assert st2.invested <= st2.budget + 1e-6
    # 축소된 예산 때문에 일부 회차는 스킵되어 5회차 전부 못 채움
    assert st2.next_round < 5


def test_feed_time_stop_closes_at_close():
    p = MartingaleParams(ratio=2.0, max_rounds=4, step=0.03,
                         take_profit=0.03, max_hold_days=2)
    st = open_ladder(10000, 310_000, p)
    st.feed(open_price=9950, low=9900, high=10050, close=9950)   # 1일차: 트리거·익절 없음
    st.feed(open_price=9980, low=9900, high=10050, close=9980)   # 2일차: 시간손절
    assert st.closed and st.exit_reason == "TIME"
    assert abs(st.exit_price - 9980) < 1e-6
