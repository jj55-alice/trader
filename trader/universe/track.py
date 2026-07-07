"""트랙 분류 + 풀데이 거래대금 추정.

측정 불일치 해소: 진입 시점의 '15:00까지 누적 거래대금'을 정규장 종일치로
환산해, 스크리닝이 쓰는 '어제 하루치'와 같은 잣대로 비교한다.
트랙 배정: 대형(보수·지지) 우선, 아니면 중소형(공격·돌파), 둘 다 아니면 None.
"""

from __future__ import annotations

from trader.strategy.params import StrategyParams

SESSION_MINUTES = 390  # 09:00~15:30 정규장


def projected_trading_value(
    cum_value: float, elapsed_minutes: float, session_minutes: int = SESSION_MINUTES
) -> float:
    """경과 시간까지의 누적 거래대금을 종일치로 선형 환산."""
    if elapsed_minutes <= 0:
        return cum_value
    return cum_value * session_minutes / elapsed_minutes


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
