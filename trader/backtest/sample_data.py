"""합성 분봉 데이터 생성기.

실제 KIS 데이터를 붙이기 전, 전략 엔진이 규칙대로 동작하는지 눈으로 확인하기
위한 시나리오 기반 데이터. 5가지 장중 패턴을 만들어 각 규칙이 의도대로
발화하는지 검증한다.

  scenario        기대 동작
  --------------  ------------------------------------------
  break_recover   시가 깼다 재돌파 → 진입(세력개입, Rule 4)
  hold_above      눌림에도 시가 지지 → 진입(2차슈팅, Rule 3)
  break_stay      상승 후 시가 이탈 유지 → 제외(Rule 2)
  flat            30분 변동성 없음 → 제외(Rule 1)
  reverse_arr     역배열 → 제외(Rule 8)

가격 경로는 시드 고정 RNG로 만들어 재현 가능하다. (Math.random 사용 안 함)
"""

from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta

from trader.data.models import DailyContext, DayData, MinuteBar, StockMeta

SESSION_MINUTES = 390  # 09:00 ~ 15:30
SCENARIOS = ["break_recover", "hold_above", "break_stay", "flat", "reverse_arr"]


def _lerp_path(waypoints: list[tuple[float, float]], n: int) -> list[float]:
    """(위치비율 0~1, 시가대비 배수) 웨이포인트를 선형보간해 n개 배수 생성."""
    path = []
    for i in range(n):
        x = i / (n - 1)
        # x를 둘러싼 두 웨이포인트 탐색
        for j in range(1, len(waypoints)):
            x0, y0 = waypoints[j - 1]
            x1, y1 = waypoints[j]
            if x <= x1:
                t = 0.0 if x1 == x0 else (x - x0) / (x1 - x0)
                path.append(y0 + (y1 - y0) * t)
                break
        else:
            path.append(waypoints[-1][1])
    return path


def _scenario_multipliers(scenario: str) -> list[float]:
    n = SESSION_MINUTES
    # x<=0.077 이 장 시작 30분 구간. 종가베팅 후보답게 초반에 변동성을 싣는다.
    if scenario == "break_recover":
        wp = [(0, 1.0), (0.05, 1.02), (0.1, 0.99), (0.3, 0.97), (0.6, 1.005), (1.0, 1.02)]
    elif scenario == "hold_above":
        wp = [(0, 1.0), (0.05, 1.025), (0.1, 1.006), (0.4, 1.004), (0.7, 1.015), (1.0, 1.03)]
    elif scenario == "break_stay":
        wp = [(0, 1.0), (0.05, 1.03), (0.2, 1.02), (0.5, 1.0), (0.7, 0.985), (1.0, 0.97)]
    elif scenario == "flat":
        wp = [(0, 1.0), (0.5, 1.001), (1.0, 1.002)]
    elif scenario == "reverse_arr":
        wp = [(0, 1.0), (0.05, 1.02), (0.1, 0.99), (0.3, 0.97), (0.6, 1.005), (1.0, 1.018)]
    else:
        raise ValueError(scenario)
    return _lerp_path(wp, n)


def _build_day(
    rng: random.Random,
    meta: StockMeta,
    trade_date: date,
    open_price: float,
    scenario: str,
    daily: DailyContext,
) -> DayData:
    mult = _scenario_multipliers(scenario)
    noise = 0.0006 if scenario != "flat" else 0.0002
    start = datetime.combine(trade_date, time(9, 0))
    # 거래대금: 하루 약 800억(억원) 분배. flat은 일부러 낮게 → 유니버스는 통과하되
    # 변동성에서 걸리도록 구성.
    total_value = 800.0 if scenario != "flat" else 520.0
    per_bar = total_value / SESSION_MINUTES

    bars: list[MinuteBar] = []
    prev_close = open_price
    for i, m in enumerate(mult):
        ts = start + timedelta(minutes=i)
        target = open_price * m
        o = prev_close
        c = target * (1 + rng.uniform(-noise, noise))
        hi = max(o, c) * (1 + abs(rng.uniform(0, noise)))
        lo = min(o, c) * (1 - abs(rng.uniform(0, noise)))
        if i == 0:
            o = open_price  # 시가 고정
        vol = int(per_bar * 1e8 / max(c, 1))
        val = per_bar * rng.uniform(0.6, 1.4)
        bars.append(MinuteBar(ts, round(o), round(hi), round(lo), round(c), vol, val))
        prev_close = c
    return DayData(meta=meta, trade_date=trade_date, bars=bars, daily=daily)


def _daily_context(
    trade_date: date, prev_close: float, scenario: str
) -> DailyContext:
    """역배열 시나리오만 MA5<MA20<MA60, 나머지는 정배열/중립."""
    if scenario == "reverse_arr":
        return DailyContext(trade_date, prev_close, prev_close * 0.97,
                            prev_close * 1.0, prev_close * 1.04)
    return DailyContext(trade_date, prev_close, prev_close * 1.02,
                        prev_close * 1.0, prev_close * 0.97)


def generate(
    n_codes: int = 6, n_days: int = 40, seed: int = 7
) -> dict[str, list[DayData]]:
    """백테스트용 합성 데이터 생성. {종목코드: [DayData, ...]} 반환."""
    rng = random.Random(seed)
    start_date = date(2025, 1, 6)  # 월요일
    data: dict[str, list[DayData]] = {}

    for c in range(n_codes):
        code = f"{900000 + c:06d}"
        # 일부 종목은 유통시총을 범위 밖으로 (필터 검증)
        cap = rng.choice([1500.0, 2200.0, 2800.0, 1200.0, 5000.0, 800.0])
        meta = StockMeta(code=code, name=f"테스트{c+1}", float_market_cap=cap)
        days: list[DayData] = []
        price = rng.uniform(8000, 30000)
        d = start_date
        for _ in range(n_days):
            while d.weekday() >= 5:  # 주말 건너뛰기
                d += timedelta(days=1)
            scenario = rng.choice(SCENARIOS)
            open_price = round(price)
            daily = _daily_context(d, prev_close=round(price * 0.998), scenario=scenario)
            day = _build_day(rng, meta, d, open_price, scenario, daily)
            days.append(day)
            # 다음 날 시가는 당일 종가에서 갭 ± (승패 데이터 다양성)
            gap = rng.uniform(-0.03, 0.04)
            price = day.bars[-1].close * (1 + gap)
            d += timedelta(days=1)
        data[code] = days
    return data
