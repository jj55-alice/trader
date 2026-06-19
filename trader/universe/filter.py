"""Rule 7: 모니터링 유니버스 필터.

  - 거래대금 500억원 이상
  - 유통시총 1,000억 ~ 3,000억원

당일 누적 거래대금은 장중에 쌓이므로, 진입 판단 시점(장 마감 직전)의
누적 거래대금으로 검사한다.
"""

from __future__ import annotations

from trader.data.models import StockMeta
from trader.strategy.params import StrategyParams


def passes_universe(
    meta: StockMeta, cum_trading_value: float, params: StrategyParams
) -> tuple[bool, str]:
    """(통과여부, 사유) 반환. 사유는 차단 시에만 의미 있음."""
    if cum_trading_value < params.min_trading_value:
        return False, (
            f"거래대금 부족: {cum_trading_value:.0f}억 "
            f"< {params.min_trading_value:.0f}억"
        )
    if not (params.min_float_cap <= meta.float_market_cap <= params.max_float_cap):
        return False, (
            f"유통시총 범위 밖: {meta.float_market_cap:.0f}억 "
            f"(허용 {params.min_float_cap:.0f}~{params.max_float_cap:.0f}억)"
        )
    return True, "유니버스 통과"
