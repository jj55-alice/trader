"""트랙 분류 + 풀데이 거래대금 추정.

측정 불일치 해소: 진입 시점의 '15:00까지 누적 거래대금'을 정규장 종일치로
환산해, 스크리닝이 쓰는 '어제 하루치'와 같은 잣대로 비교한다.
트랙 배정: 대형(보수·지지) 우선, 아니면 중소형(공격·돌파), 둘 다 아니면 None.
"""

from __future__ import annotations

from datetime import time

from trader.data.models import DayData
from trader.strategy.params import StrategyParams

SESSION_MINUTES = 390  # 09:00~15:30 정규장


def projected_trading_value(
    cum_value: float, elapsed_minutes: float, session_minutes: int = SESSION_MINUTES
) -> float:
    """경과 시간까지의 누적 거래대금을 종일치로 선형 환산."""
    if elapsed_minutes <= 0:
        return cum_value
    return cum_value * session_minutes / elapsed_minutes


def projected_value_from_day(day: DayData, decision_time: time) -> float:
    """DayData의 decision_time까지 분봉으로 종일 추정 거래대금을 계산한다.

    evaluate()가 유니버스 검사에 쓰는 값과 동일한 규칙(첫~마지막 판단 분봉의
    경과 분수로 선형 환산)이며, 트랙 재분류(라이브 진입 시점)에서 재사용한다.
    """
    cum = 0.0
    first_ts = None
    last_ts = None
    for bar in day.bars:
        if bar.ts.time() > decision_time:
            break
        if first_ts is None:
            first_ts = bar.ts
        last_ts = bar.ts
        cum += bar.value
    elapsed = (last_ts - first_ts).total_seconds() / 60.0 if first_ts and last_ts else 0.0
    return projected_trading_value(cum, elapsed)


def _fits(profile: StrategyParams, float_cap: float, value: float) -> bool:
    return (
        value >= profile.min_trading_value
        and profile.min_float_cap <= float_cap <= profile.max_float_cap
    )


def classify_track(
    float_cap: float, projected_value: float,
    large: StrategyParams, small: StrategyParams,
) -> str | None:
    """유통시총·추정거래대금으로 트랙 배정. 대형 우선."""
    if _fits(large, float_cap, projected_value):
        return "LARGE"
    if _fits(small, float_cap, projected_value):
        return "SMALL"
    return None
