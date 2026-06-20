"""핵심 데이터 모델.

단위 규칙(중요):
- 가격(open/high/low/close): 원(KRW)
- 거래대금(value)·유통시총(float_market_cap): **억원** (1억원 = 1e8 KRW)
  전략 규칙이 "거래대금 500억", "유통시총 1000~3000억" 처럼 억 단위로
  표현되므로, 큰 숫자를 피하고 가독성을 위해 억원으로 통일한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time


@dataclass(frozen=True)
class StockMeta:
    """종목 기본 정보 (정적 메타데이터)."""

    code: str  # 종목코드 (예: "005930")
    name: str  # 종목명
    float_market_cap: float  # 유통시총 (억원)


@dataclass(frozen=True)
class MinuteBar:
    """분봉 1개."""

    ts: datetime  # 봉 시작 시각 (장중)
    open: float
    high: float
    low: float
    close: float
    volume: int  # 주
    value: float  # 해당 봉 거래대금 (억원)


@dataclass(frozen=True)
class DailyContext:
    """전일까지 기준의 일봉/이평선 컨텍스트 (역배열 판단용, Rule 8).

    당일 장중 의사결정 시점에서 참조하는 값이므로 *전일 종가 기준* 이평선을
    사용한다 (미래 데이터 누수 방지).
    """

    trade_date: date
    prev_close: float
    ma5: float
    ma20: float
    ma60: float
    # 외국인+기관 순매수 금액(억원, 최근 N영업일 합). +면 순매수(수급 우호). Rule 확장.
    smart_money_net: float = 0.0

    @property
    def is_reverse_arrangement(self) -> bool:
        """역배열: 단기<중기<장기 이평. (MA5 < MA20 < MA60)"""
        return self.ma5 < self.ma20 < self.ma60

    @property
    def is_aligned(self) -> bool:
        """정배열: MA5 > MA20 > MA60."""
        return self.ma5 > self.ma20 > self.ma60


@dataclass
class DayData:
    """한 종목의 하루치 데이터 묶음 (백테스트/실거래 공통 입력 단위)."""

    meta: StockMeta
    trade_date: date
    bars: list[MinuteBar]  # 09:00~ 시간순 정렬된 분봉
    daily: DailyContext

    def __post_init__(self) -> None:
        self.bars = sorted(self.bars, key=lambda b: b.ts)

    @property
    def open_price(self) -> float:
        """시가 = 첫 분봉의 시가."""
        if not self.bars:
            raise ValueError(f"{self.meta.code} {self.trade_date}: 분봉 없음")
        return self.bars[0].open
