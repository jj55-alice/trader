"""변동성 기반 포지션 사이징 (Volatility Targeting).

아이디어:
  균등배분(capital/max_positions)은 변동성을 무시한다. 변동성 20% 종목에
  1000만원 넣으면 변동성 5% 종목 대비 4배 위험을 진다.

  Vol-targeting은 "각 포지션이 포트폴리오에 기여하는 일일 금액 변동성이
  목표치(target_daily_vol_krw)와 같도록" 수량을 결정한다:

      수량 = target_vol_krw / (price × daily_vol_ratio)

  단, 너무 커지지 않도록 max_ratio(자본의 일정 비율) 상한을 두고,
  너무 작아지지 않도록 min_ratio 하한도 둔다.

변동성 추정:
  분봉 장중 데이터(MinuteBar 목록)에서 봉간 수익률 표준편차를 일 단위로
  스케일링한다 (√분봉수 보정). 데이터 부족 시 기본값으로 폴백한다.
"""

from __future__ import annotations

import math
from typing import Sequence

from trader.data.models import MinuteBar


def intraday_vol(bars: Sequence[MinuteBar], fallback: float = 0.02) -> float:
    """분봉 목록에서 일간 변동성(σ)을 추정한다.

    분봉 로그수익률 std × √(일 분봉 수) 로 일 단위 변동성을 근사한다.
    봉이 2개 미만이거나 std=0이면 fallback 반환.

    Args:
        bars:     MinuteBar 시퀀스 (최소 2개 이상)
        fallback: 추정 불가 시 기본값 (기본 2%)
    """
    closes = [b.close for b in bars if b.close > 0]
    n = len(closes)
    if n < 2:
        return fallback

    log_rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, n)]
    mean = sum(log_rets) / len(log_rets)
    variance = sum((r - mean) ** 2 for r in log_rets) / len(log_rets)
    bar_std = math.sqrt(variance)
    if bar_std == 0:
        return fallback

    # 하루 390분 = 390봉 기준으로 스케일링
    daily_vol = bar_std * math.sqrt(390)
    # 비현실적 범위 클리핑 (0.5% ~ 15%)
    return max(0.005, min(0.15, daily_vol))


def vol_target_qty(
    price: float,
    daily_vol: float,
    capital: float,
    target_vol_ratio: float = 0.01,
    max_ratio: float = 0.20,
    min_ratio: float = 0.05,
) -> int:
    """변동성 목표 수량을 계산한다.

    Args:
        price:            진입 가격 (원)
        daily_vol:        추정 일간 변동성 (예: 0.02 = 2%)
        capital:          운용 자금 (원)
        target_vol_ratio: 포지션 1개가 기여할 목표 일간 금액 변동성 / capital
                          (예: 0.01 = 자본의 1%가 흔들려도 괜찮음)
        max_ratio:        단일 포지션 최대 비율 (기본 20%)
        min_ratio:        단일 포지션 최소 비율 (기본 5%, 0주 방지)

    Returns:
        매수 주식 수 (0 이상 정수)
    """
    if price <= 0 or daily_vol <= 0 or capital <= 0:
        return 0

    # 목표 금액 변동성 (원)
    target_vol_krw = target_vol_ratio * capital

    # 목표 수량: 이 수량만큼 보유하면 하루 변동성 ≈ target_vol_krw
    raw_alloc = target_vol_krw / daily_vol          # 포지션 금액 (원)
    raw_alloc = max(min_ratio * capital, min(max_ratio * capital, raw_alloc))

    qty = int(math.floor(raw_alloc / price))
    return max(0, qty)
