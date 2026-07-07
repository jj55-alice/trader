"""마틴게일 물타기 사다리.

기존 종가베팅 신호(evaluate_daily)로 씨앗을 넣고, 그 위에 물타기 사다리를 얹는다.
씨앗 = 0회차, 추가매수 = 1..N회차(N = max_rounds). 물타기 트리거는 씨앗가 P0 기준
고정 % 그리드, 익절은 평균단가 기준, 최대 회차 소진 후 다음 트리거를 깨면 하드손절.

경고: 마틴게일은 승률은 높으나 꼬리 리스크가 파산급이다. 하드손절과 예산 상한이
진입 규칙보다 중요하다. 핵심 지표는 수익률이 아니라 MDD·파산확률이다.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MartingaleParams:
    ratio: float = 2.0              # 등비 배율 (회차마다 매수금 ×ratio)
    max_rounds: int = 4             # N: 씨앗 이후 추가 회차 최대 수
    step: float = 0.03              # 그리드 간격 (P0 대비 회차당 하락폭)
    take_profit: float = 0.03       # 평균단가 대비 익절 폭
    ladder_budget_ratio: float = 0.30  # 사다리 1개 예산 = 이 비율 × 자본
    max_concurrent: int = 3         # 동시 보유 사다리 수 상한
    use_avg_cost_trigger: bool = False  # True면 평단가 이동 그리드로 전환
    max_hold_days: int = 0          # 시간 손절(영업일). 0=비활성
    fee_rate: float = 0.00015       # 매매 수수료(편도)
    tax_rate: float = 0.0018        # 매도세 근사
    slippage: float = 0.001         # 슬리피지(편도)


def seed_fraction(params: MartingaleParams) -> float:
    """사다리 예산 중 씨앗(0회차)이 차지하는 비율. 1 / Σ_{k=0..N} ratio^k."""
    denom = sum(params.ratio ** k for k in range(params.max_rounds + 1))
    return 1.0 / denom
