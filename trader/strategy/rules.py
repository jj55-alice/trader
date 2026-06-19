"""장중 시가 기준 상태 추적기 (Rule 1~5의 신호 계산).

시가(open) 대비 가격 흐름을 분봉으로 추적하여 다음 상태를 누적 계산한다:
  - has_risen            : 시가 대비 의미 있게 상승한 적이 있는가 (rise_threshold)
  - broke_below_open     : 시가를 하회한 적이 있는가
  - recovered_after_break: 시가를 깼다가 다시 위로 돌파했는가  → 세력 개입(Rule 4)
  - held_open_on_dip     : 눌림이 있었지만 시가를 지켜냈는가    → 2차 슈팅(Rule 3)
  - first30_volatility   : 장 시작 30분 (고가-저가)/시가         → 변동성(Rule 1)

이 추적기는 백테스트(분봉 리플레이)와 실시간(틱/분봉 수신) 양쪽에서
동일하게 재사용된다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from trader.data.models import MinuteBar
from trader.strategy.params import StrategyParams


@dataclass
class IntradayState:
    open_price: float
    params: StrategyParams

    # 누적 상태
    high_since_open: float = field(init=False)
    low_since_open: float = field(init=False)
    last_price: float = field(init=False)
    cum_value: float = 0.0  # 당일 누적 거래대금 (억원)

    has_risen: bool = False
    broke_below_open: bool = False
    recovered_after_break: bool = False

    # 장 시작 30분 변동성
    _session_open_ts: datetime | None = None
    _first30_high: float = field(init=False)
    _first30_low: float = field(init=False)
    first30_done: bool = False
    first30_volatility: float = 0.0

    def __post_init__(self) -> None:
        self.high_since_open = self.open_price
        self.low_since_open = self.open_price
        self.last_price = self.open_price
        self._first30_high = self.open_price
        self._first30_low = self.open_price

    # ------------------------------------------------------------------
    def update(self, bar: MinuteBar) -> None:
        """분봉 1개를 반영해 상태를 갱신한다 (시간순 호출 전제)."""
        if self._session_open_ts is None:
            self._session_open_ts = bar.ts

        self.high_since_open = max(self.high_since_open, bar.high)
        self.low_since_open = min(self.low_since_open, bar.low)
        self.last_price = bar.close
        self.cum_value += bar.value

        # Rule 1: 장 시작 30분 변동성 구간 추적
        cutoff = self._session_open_ts + timedelta(minutes=self.params.first30_minutes)
        if not self.first30_done:
            if bar.ts < cutoff:
                self._first30_high = max(self._first30_high, bar.high)
                self._first30_low = min(self._first30_low, bar.low)
            else:
                self._finalize_first30()

        # 시가 대비 상태 전이
        if bar.high >= self.open_price * (1 + self.params.rise_threshold):
            self.has_risen = True
        # "시가 이탈"은 의미 있는 이탈을 뜻한다. 1틱 꼬리 노이즈를 거르기 위해
        # hold_band 만큼의 허용 밴드를 둔다 (저점이 밴드 아래로 내려가야 이탈).
        if bar.low < self.open_price * (1 - self.params.hold_band):
            self.broke_below_open = True
        # 시가를 깼던 종목이 종가 기준 시가 위로 회복 → 세력 개입(Rule 4)
        if self.broke_below_open and bar.close >= self.open_price:
            self.recovered_after_break = True

    def finalize(self) -> None:
        """장중 데이터가 끝났는데 30분 구간이 미정이면 마무리."""
        if not self.first30_done:
            self._finalize_first30()

    def _finalize_first30(self) -> None:
        self.first30_volatility = (
            (self._first30_high - self._first30_low) / self.open_price
            if self.open_price
            else 0.0
        )
        self.first30_done = True

    # ------------------------------------------------------------------
    @property
    def held_open_on_dip(self) -> bool:
        """Rule 3: 상승 후 눌림이 있었지만 시가 밴드를 지켜냈는가.

        - 상승한 적이 있고(has_risen)
        - 시가 밴드 아래로 이탈한 적이 없다(broke_below_open == False)
          → broke_below_open 자체가 저점이 (1 - hold_band) 밴드를 지켰음을 보장.
        """
        return self.has_risen and not self.broke_below_open

    @property
    def below_open_now(self) -> bool:
        """Rule 2/5: 현재가가 시가를 하회 중인가 (진입 보류/금지의 핵심)."""
        return self.last_price < self.open_price
