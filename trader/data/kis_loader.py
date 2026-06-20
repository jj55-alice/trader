"""KIS 실데이터 → 내부 모델(DayData/DailyContext) 변환.

파싱 함수(parse_*, contexts_from_daily, minutes_to_bars)는 raw dict만 받는
순수 함수라 라이브 연결 없이 테스트할 수 있다. fetch_* 함수만 KISClient에 의존.

단위 변환:
  - 가격: 원 (그대로)
  - acml_tr_pbmn(누적 거래대금, 원) → 억원 (/1e8)
  - hts_avls(시가총액, 억원) → 그대로

유통시총 주의:
  KIS는 '유통시총(free-float)'을 직접 주지 않는다. hts_avls는 상장 시가총액이다.
  종목별 유통비율(float_ratio)을 알고 있으면 곱해서 보정하고, 모르면 상장
  시가총액을 보수적으로 그대로 쓴다. float_ratio는 watchlist에서 종목별로 지정.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from trader.broker.kis import KISClient
from trader.data.models import DailyContext, DayData, MinuteBar, StockMeta

EOK = 1e8  # 1억원


# ---------------------------------------------------------------- 일봉 ----
def parse_daily(rows: list[dict]) -> list[tuple]:
    """일봉 raw → (date, open, high, low, close, volume, value억) 오름차순 정렬."""
    out = []
    for r in rows:
        d = r.get("stck_bsop_date")
        if not d:
            continue
        out.append(
            (
                datetime.strptime(d, "%Y%m%d").date(),
                float(r["stck_oprc"]),
                float(r["stck_hgpr"]),
                float(r["stck_lwpr"]),
                float(r["stck_clpr"]),
                int(r.get("acml_vol", 0) or 0),
                float(r.get("acml_tr_pbmn", 0) or 0) / EOK,
            )
        )
    out.sort(key=lambda x: x[0])
    return out


def contexts_from_daily(daily: list[tuple]) -> dict[date, DailyContext]:
    """각 거래일에 대해 *직전일까지*의 이평선 기반 DailyContext 생성 (미래 누수 방지).

    MA5/20/60은 해당 거래일 전일까지의 종가로 계산한다. 60일 미만 구간은 제외.
    """
    closes = [row[4] for row in daily]
    dates = [row[0] for row in daily]
    ctx: dict[date, DailyContext] = {}
    for i in range(len(daily)):
        if i < 60:  # 직전 60종가 필요
            continue
        prev_close = closes[i - 1]
        ma5 = sum(closes[i - 5 : i]) / 5
        ma20 = sum(closes[i - 20 : i]) / 20
        ma60 = sum(closes[i - 60 : i]) / 60
        ctx[dates[i]] = DailyContext(dates[i], prev_close, ma5, ma20, ma60)
    return ctx


def latest_context(
    daily: list[tuple], trade_date: date, smart_money_net: float = 0.0
) -> DailyContext:
    """오늘(아직 종가 미확정) 진입 판단용 컨텍스트: 직전일까지의 이평선."""
    closes = [row[4] for row in daily]
    if len(closes) < 60:
        raise ValueError("이평선 계산에 일봉 60개 이상 필요")
    return DailyContext(
        trade_date,
        prev_close=closes[-1],
        ma5=sum(closes[-5:]) / 5,
        ma20=sum(closes[-20:]) / 20,
        ma60=sum(closes[-60:]) / 60,
        smart_money_net=smart_money_net,
    )


def fetch_smart_money_net(
    client: KISClient, code: str, lookback: int = 1
) -> float:
    """최근 lookback 영업일 외국인+기관 순매수 금액(억원) 합. +면 순매수.

    금액 필드(tr_pbmn) 단위 모호성을 피하려 순매수수량×종가로 환산한다.
    """
    rows = client.investor_trend(code)  # 최신일 우선
    total = 0.0
    for r in rows[: max(1, lookback)]:
        try:
            qty = float(r.get("frgn_ntby_qty", 0) or 0) + float(
                r.get("orgn_ntby_qty", 0) or 0
            )
            clpr = float(r.get("stck_clpr", 0) or 0)
            total += qty * clpr / EOK
        except (TypeError, ValueError):
            continue
    return total


# ---------------------------------------------------------------- 분봉 ----
def minutes_to_bars(rows: list[dict], trade_date: date) -> list[MinuteBar]:
    """분봉 raw → MinuteBar 오름차순. 시각 중복은 dedup. 봉 거래대금은 종가×거래량."""
    by_ts: dict[datetime, MinuteBar] = {}
    for r in rows:
        hhmmss = r.get("stck_cntg_hour")
        if not hhmmss:
            continue
        t = datetime.strptime(hhmmss, "%H%M%S").time()
        ts = datetime.combine(trade_date, t)
        close = float(r["stck_prpr"])
        vol = int(r.get("cntg_vol", 0) or 0)
        by_ts[ts] = MinuteBar(
            ts=ts,
            open=float(r["stck_oprc"]),
            high=float(r["stck_hgpr"]),
            low=float(r["stck_lwpr"]),
            close=close,
            volume=vol,
            value=close * vol / EOK,  # 해당 봉 거래대금(억원) 근사
        )
    return [by_ts[k] for k in sorted(by_ts)]


def _minus_one_minute(hhmmss: str) -> str:
    t = datetime.strptime(hhmmss, "%H%M%S")
    return (t - timedelta(minutes=1)).strftime("%H%M%S")


def assemble_today_minutes(
    client: KISClient, code: str, trade_date: date, market_open: str = "090000"
) -> list[MinuteBar]:
    """당일 분봉 전체를 페이징으로 조립 (KIS는 호출당 ~30건, 시간 역순)."""
    collected: list[dict] = []
    to_time = "153000"
    for _ in range(30):  # 30*30=900봉 안전 상한
        rows = client.minute_chart(code, to_time)
        if not rows:
            break
        collected.extend(rows)
        earliest = min(r["stck_cntg_hour"] for r in rows if r.get("stck_cntg_hour"))
        if earliest <= market_open:
            break
        to_time = _minus_one_minute(earliest)
    return minutes_to_bars(collected, trade_date)


# ------------------------------------------------------------ 고수준 API ----
def fetch_daily_series(
    client: KISClient, code: str, trade_date: date, min_bars: int = 65
) -> list[tuple]:
    """일봉을 조회해 파싱(오름차순, 날짜 dedup).

    이평선(MA60)에는 60개면 충분하므로 기본 min_bars=65. 한 번 호출(~80영업일)로
    대개 충분하다. 부족하면 과거로 페이징하되, 호출 실패(모의투자 서버가 오래된
    일봉에 500을 내는 경우 등)나 빈 응답이면 가진 만큼만 반환한다.
    """
    by_date: dict = {}
    end = trade_date
    for _ in range(5):  # 안전 상한
        start = end - timedelta(days=120)  # ~80영업일 (100건 cap 이내)
        try:
            batch = client.daily_chart(
                code, start.strftime("%Y%m%d"), end.strftime("%Y%m%d")
            )
        except Exception:  # noqa: BLE001 — 페이징 실패 시 가진 데이터로 진행
            break
        if not batch:
            break
        for row in parse_daily(batch):
            by_date[row[0]] = row
        if len(by_date) >= min_bars:
            break
        end = min(by_date) - timedelta(days=1)  # 더 과거로
    return [by_date[d] for d in sorted(by_date)]


def build_today_daydata(
    client: KISClient, meta: StockMeta, trade_date: date,
    smart_money_lookback: int = 1,
) -> DayData:
    """오늘 하루치 DayData 구성 (모의투자/실거래 진입 판단용)."""
    daily = fetch_daily_series(client, meta.code, trade_date)
    smn = 0.0
    try:  # 수급 조회 실패해도 진입 판단은 계속 (가산만 못 받음)
        smn = fetch_smart_money_net(client, meta.code, smart_money_lookback)
    except Exception:  # noqa: BLE001
        pass
    ctx = latest_context(daily, trade_date, smart_money_net=smn)
    bars = assemble_today_minutes(client, meta.code, trade_date)
    return DayData(meta=meta, trade_date=trade_date, bars=bars, daily=ctx)


def fetch_universe_info(client: KISClient, code: str) -> tuple[float, float]:
    """(시가총액 억원, 누적거래대금 억원) 반환. 유니버스 사전 스크리닝용."""
    out = client.price_detail(code)
    mktcap = float(out.get("hts_avls", 0) or 0)  # 억원
    trval = float(out.get("acml_tr_pbmn", 0) or 0) / EOK  # 억원
    return mktcap, trval
