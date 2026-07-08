"""실데이터 일봉 근사 백테스트.

KIS가 과거 분봉을 제공하지 않으므로, 분봉 기반 전략을 *일봉 OHLC로 근사*해
실제 과거 데이터로 검증한다. 무엇이 진짜이고 무엇이 근사인지 명확히 한다:

  진짜(일봉으로 정확):
    - Rule 7 유니버스: 일별 거래대금(실제) + 시총(종가기준 근사)
    - Rule 8 역배열: 일봉 MA5/20/60 (정확)
    - 시가 대비 종가 위치(Rule 2/5): 종가 vs 시가 (정확)
    - 익일 시가 청산 손익 (정확)

  근사(분봉 없이는 불완전):
    - Rule 1 변동성: '장 시작 30분' 대신 '당일 고저 범위'로 대체
    - Rule 3/4 구분: 세력 재돌파(시가 깼다 회복) vs 눌림 지지 →
      일봉 저가<시가 & 종가>=시가 면 '재돌파'로 근사. 장중 순서는 알 수 없음.

따라서 결과는 전략의 *방향성* 점검일 뿐, 분봉 백테스트를 대체하지 않는다.
"""

from __future__ import annotations

from datetime import date

from trader.backtest.engine import BacktestResult, Trade, _round_trip_cost
from trader.data.models import DailyContext
from trader.strategy.params import StrategyParams


def evaluate_daily(
    o: float, h: float, l: float, c: float,
    ctx: DailyContext, trading_value: float, market_cap: float,
    params: StrategyParams,
) -> tuple[bool, float, str]:
    """일봉 1개로 진입 여부/점수/사유를 근사 산출."""
    if trading_value < params.min_trading_value:
        return False, 0.0, "거래대금 부족"
    if not (params.min_float_cap <= market_cap <= params.max_float_cap):
        return False, 0.0, "시총 범위 밖"
    day_range = (h - l) / o if o else 0.0
    if day_range < params.min_first30_volatility:
        return False, 0.0, "변동성 부족(일중범위 proxy)"
    if params.block_on_reverse_arrangement and ctx.is_reverse_arrangement:
        return False, 0.0, "역배열"
    if c < o:
        return False, 0.0, "시가 하회(Rule 2/5)"

    broke = l < o * (1 - params.hold_band)
    score = 0.0
    if broke:  # 시가 깼다가 종가는 시가 위 → 세력 재돌파 근사(Rule 4)
        score += params.score_recover_after_break
        why = "시가 재돌파(세력 근사)"
    else:  # 시가 안 깨고 위에서 마감 → 지지(Rule 3)
        score += params.score_held_open_on_dip
        why = "시가 지지"
    if ctx.is_aligned:
        score += params.score_aligned_ma

    # 멀티팩터: 장기 모멘텀 (종가 vs MA60)
    if params.use_factor_vs_ma60 and ctx.ma60 > 0:
        vs_ma60 = c / ctx.ma60 - 1.0
        if vs_ma60 >= params.factor_vs_ma60_min:
            score += params.score_vs_ma60

    # 멀티팩터: 단기 가속 (MA5 vs MA20)
    if params.use_factor_ma_accel and ctx.ma20 > 0:
        accel = ctx.ma5 / ctx.ma20 - 1.0
        if accel >= params.factor_ma_accel_min:
            score += params.score_ma_accel

    if params.min_score_to_enter > 0 and score <= params.min_score_to_enter:
        return False, score, "확신도 부족"
    return True, score, why


def run_daily_backtest(
    data: dict[str, dict], params: StrategyParams
) -> BacktestResult:
    """data[code] = {
        'name': str,
        'bars': [(date,o,h,l,c,vol,value억), ...] 오름차순,
        'contexts': {date: DailyContext},
        'mktcap_factor': float,  # 시총(억) = 종가 * factor
    }
    """
    result = BacktestResult()
    cost = _round_trip_cost(params)

    for code, d in data.items():
        bars = d["bars"]
        contexts = d["contexts"]
        factor = d["mktcap_factor"]
        for i, b in enumerate(bars):
            dt, o, h, l, c, _vol, value = b
            ctx = contexts.get(dt)
            if ctx is None:  # MA 워밍업 부족
                continue
            result.evaluated += 1
            mktcap = c * factor
            enter, score, _why = evaluate_daily(o, h, l, c, ctx, value, mktcap, params)
            if not enter:
                result.skipped += 1
                continue
            exit_idx = i + params.hold_days
            if exit_idx >= len(bars):
                continue
            entry_price = c  # 종가 매수
            exit_price = bars[exit_idx][1]  # 익일(+hold_days) 시가 매도
            if entry_price <= 0:
                continue
            gross = exit_price / entry_price - 1.0
            result.trades.append(Trade(
                code=code, name=d["name"], entry_date=dt,
                exit_date=bars[exit_idx][0], entry_price=entry_price,
                exit_price=exit_price, score=score,
                gross_return=gross, net_return=gross - cost,
            ))
    return result
