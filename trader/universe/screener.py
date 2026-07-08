"""자동 종목 스크리너 (Rule 7 유니버스를 매일 자동 구성).

KIS 거래 순위 API로 후보 풀을 만들고 거래대금·시총 조건으로 거른다:
  - 거래대금순(blng=3): 절대 거래대금 상위 (대형주 위주)
  - 거래금액회전율순(blng=4): 시총 대비 거래가 터진 중소형주
두 랭킹을 합쳐, "거래대금 500억↑ + (유통)시총 1000~3000억" 을 만족하는 종목만 남긴다.

한계:
  - KIS 순위 API는 호출당 ~30건뿐 → 전체 시장이 아닌 '상위 랭킹'만 스캔한다.
    전략 타깃(중소형 + 고회전)은 회전율 랭킹에서 주로 잡힌다.
  - 유통시총 직접 미제공 → 상장시총(가격×상장주식수)에 float_ratio를 곱해 근사.
  - ETF/ETN은 이름 키워드로 제외.
"""

from __future__ import annotations

from dataclasses import dataclass

from trader.broker.kis import KISClient
from trader.live.paper_trader import WatchItem
from trader.strategy.params import StrategyParams

EOK = 1e8

# ETF/ETN/리츠 등 제외할 이름 키워드
_EXCLUDE_MARKERS = (
    "KODEX", "TIGER", "KBSTAR", "ARIRANG", "HANARO", "KOSEF", "SOL ", "ACE ",
    "PLUS ", "RISE ", "TIMEFOLIO", "히어로즈", "마이티", "레버리지", "인버스",
    "선물", "ETN", "리츠", "REIT", "스팩",
)


@dataclass
class ScreenResult:
    code: str
    name: str
    trading_value: float  # 거래대금 (억원)
    market_cap: float  # 상장시총 (억원)
    float_cap: float  # 유통시총 근사 (억원)
    price: float
    track: str = ""  # 배정 트랙 ("LARGE"/"SMALL")


def _is_excluded(name: str) -> bool:
    up = name.upper()
    return any(m.upper() in up for m in _EXCLUDE_MARKERS)


def screen(
    client: KISClient,
    large: StrategyParams,
    small: StrategyParams,
    float_ratio: float = 1.0,
    rankings: tuple[str, ...] = ("3", "4"),
) -> list[ScreenResult]:
    """랭킹 풀을 모아 트랙별 유니버스로 분류. 거래대금 내림차순."""
    from trader.universe.track import classify_track

    pool: dict[str, dict] = {}
    for blng in rankings:
        try:
            for r in client.volume_rank(blng):
                code = r.get("mksc_shrn_iscd")
                if code:
                    pool[code] = r
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠️ 랭킹({blng}) 조회 실패: {e}")

    results: list[ScreenResult] = []
    for code, r in pool.items():
        name = r.get("hts_kor_isnm", code)
        if _is_excluded(name):
            continue
        price = float(r.get("stck_prpr", 0) or 0)
        shares = float(r.get("lstn_stcn", 0) or 0)  # 상장주식수
        trval = float(r.get("acml_tr_pbmn", 0) or 0) / EOK
        mktcap = price * shares / EOK
        float_cap = mktcap * float_ratio
        track = classify_track(float_cap, trval, large, small)
        if track is None:
            continue
        results.append(ScreenResult(code, name, trval, mktcap, float_cap, price, track))

    results.sort(key=lambda x: x.trading_value, reverse=True)
    return results


def to_watchlist(results: list[ScreenResult], float_ratio: float = 1.0) -> list[WatchItem]:
    return [WatchItem(r.code, r.name, float_ratio=float_ratio, track=r.track) for r in results]
