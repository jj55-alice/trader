"""전략 파라미터. 모든 임계값을 한 곳에서 관리한다."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time


@dataclass(frozen=True)
class StrategyParams:
    # --- Rule 7: 유니버스 필터 ---
    min_trading_value: float = 500.0  # 거래대금 하한 (억원)
    min_float_cap: float = 1000.0  # 유통시총 하한 (억원)
    max_float_cap: float = 3000.0  # 유통시총 상한 (억원)

    # --- Rule 1: 장 시작 30분 변동성 ---
    first30_minutes: int = 30  # 변동성 측정 구간 (분)
    min_first30_volatility: float = 0.015  # (고가-저가)/시가, 1.5% 미만이면 탈락

    # --- 시가 대비 상태 판정 ---
    rise_threshold: float = 0.005  # 시가 대비 +0.5% 이상이면 "상승"으로 인정
    # 시가 지지 밴드: 눌림 저점이 시가의 (1 - band) 이상이면 "시가를 지켜냈다"
    hold_band: float = 0.003

    # --- Rule 6: 진입 결정 시각 (장 마감 직전) ---
    decision_time: time = time(15, 0)  # 이 시각 이후 첫 봉 기준으로 진입 판단

    # --- Rule 8: 역배열 차단 ---
    block_on_reverse_arrangement: bool = True

    # --- 수급 신호 (외국인+기관 순매수, Rule 확장) ---
    use_supply_demand: bool = True
    supply_demand_lookback: int = 1  # 최근 N영업일 순매수 합
    supply_demand_min: float = 0.0  # 이 금액(억) 이상 순매수면 가산
    block_on_net_sell: bool = False  # 강한 순매도면 진입 차단
    net_sell_block: float = 50.0  # 순매도 -이 금액(억) 이하면 차단

    # --- 점수 가중치 (진입 확신도) ---
    score_recover_after_break: float = 1.0  # Rule 4: 세력 개입(시가 재돌파)
    score_held_open_on_dip: float = 0.5  # Rule 3: 눌림에도 시가 지지
    score_aligned_ma: float = 0.3  # 정배열 가산
    score_supply_demand: float = 0.5  # 외국인+기관 순매수 확인 가산

    # --- 매매/청산 ---
    min_score_to_enter: float = 0.0  # 이 점수 초과해야 진입 (0이면 통과 전부 진입)
    hold_days: int = 1  # 보유 기간(영업일). 종가 매수 후 N일 뒤 시가 청산
    # 실시간 리스크 청산 (0이면 비활성). 모의투자 장중 주기 실행에 사용.
    stop_loss_pct: float = 0.03  # 손절: 진입가 대비 -3%
    take_profit_pct: float = 0.05  # 익절: 진입가 대비 +5%
    trailing_pct: float = 0.0  # 트레일링 스탑: 고점 대비 하락폭 (0=비활성)
    fee_rate: float = 0.00015  # 매매 수수료(편도)
    tax_rate: float = 0.0018  # 매도세 (거래세+농특세 근사)
    slippage: float = 0.001  # 슬리피지(편도)
