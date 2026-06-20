"""진입 의사결정 엔진. 8개 규칙을 종합하여 진입 여부/확신도를 산출한다.

Rule 6에 따라 실제 진입 판단은 *장 마감 직전*(decision_time) 1회 수행한다.
종목 선별(유니버스)은 사전에 끝나 있고, 여기서는 장중 흐름을 종합해
"지금 종가 베팅으로 들어갈 것인가"를 결정한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from trader.data.models import DayData
from trader.strategy.params import StrategyParams
from trader.strategy.rules import IntradayState
from trader.universe.filter import passes_universe


@dataclass
class Decision:
    enter: bool
    score: float
    price: float  # 진입 판단 시점 가격 (decision_time 종가)
    reasons: list[str] = field(default_factory=list)  # 차단/가산 사유 로그

    def __str__(self) -> str:
        head = f"{'ENTER' if self.enter else 'SKIP '} score={self.score:+.2f}"
        return f"{head} :: " + "; ".join(self.reasons)


def evaluate(day: DayData, params: StrategyParams) -> Decision:
    """하루치 데이터로 진입 결정을 산출한다."""
    state = IntradayState(open_price=day.open_price, params=params)

    # Rule 6: 진입 판단은 장 마감 직전(decision_time)에 1회. 그 시점까지의
    # 정보만 사용한다 (이후 봉은 미래 데이터 누수가 되므로 제외).
    decision_price = day.open_price
    for bar in day.bars:
        if bar.ts.time() > params.decision_time:
            break
        state.update(bar)
        decision_price = bar.close
    state.finalize()

    reasons: list[str] = []

    # ---- Rule 7: 유니버스 (거래대금/유통시총) ----
    ok_univ, why = passes_universe(day.meta, state.cum_value, params)
    if not ok_univ:
        reasons.append(why)
        return Decision(False, 0.0, decision_price, reasons)

    # ---- Rule 1: 장 시작 30분 변동성 ----
    if state.first30_volatility < params.min_first30_volatility:
        reasons.append(
            f"변동성 부족: 30분 {state.first30_volatility:.2%} "
            f"< {params.min_first30_volatility:.2%} (당일 탈락)"
        )
        return Decision(False, 0.0, decision_price, reasons)

    # ---- Rule 8: 역배열 차단 ----
    if params.block_on_reverse_arrangement and day.daily.is_reverse_arrangement:
        # 이평선 위로 돌리지(정배열 전환/이평 회복) 못했으면 바닥 예측 금지
        reasons.append("역배열 하락주: 이평선 정배열 전환 전까지 진입 금지")
        return Decision(False, 0.0, decision_price, reasons)

    # ---- Rule 2 / 5: 시가 하회 시 진입 금지/보류 ----
    if state.below_open_now:
        if state.has_risen:
            reasons.append("상승 후 하락하여 시가 이탈 → 진입 금지 (Rule 2)")
        else:
            reasons.append("반등했으나 시가 못 뚫음 → 진입 보류 (Rule 5)")
        return Decision(False, 0.0, decision_price, reasons)

    # ---- 여기까지 통과 = 시가 위에서 마감 직전 ----
    score = 0.0
    if state.recovered_after_break:
        score += params.score_recover_after_break
        reasons.append("시가 깼다가 재돌파 → 세력 개입 신호 (Rule 4) +"
                       f"{params.score_recover_after_break}")
    elif state.held_open_on_dip:
        score += params.score_held_open_on_dip
        reasons.append("눌림에도 시가 지지 → 2차 슈팅 기대 (Rule 3) +"
                       f"{params.score_held_open_on_dip}")
    else:
        reasons.append("시가 위 유지 (기본 통과)")

    if day.daily.is_aligned:
        score += params.score_aligned_ma
        reasons.append(f"정배열 가산 +{params.score_aligned_ma}")

    # 수급 신호: 외국인+기관 순매수 확인 (강한 순매도면 선택적 차단)
    if params.use_supply_demand:
        smn = day.daily.smart_money_net
        if params.block_on_net_sell and smn <= -params.net_sell_block:
            reasons.append(f"외인·기관 순매도 {smn:,.0f}억 → 진입 차단")
            return Decision(False, score, decision_price, reasons)
        if smn > 0 and smn >= params.supply_demand_min:
            score += params.score_supply_demand
            reasons.append(
                f"외인·기관 순매수 {smn:,.0f}억 (수급 확인) +{params.score_supply_demand}"
            )
        elif smn < 0:
            reasons.append(f"외인·기관 순매도 {smn:,.0f}억 (수급 미확인)")

    if score <= params.min_score_to_enter and params.min_score_to_enter > 0:
        reasons.append(
            f"확신도 부족: score {score:.2f} <= {params.min_score_to_enter}"
        )
        return Decision(False, score, decision_price, reasons)

    return Decision(True, score, decision_price, reasons)
