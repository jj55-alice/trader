"""한국투자증권(KIS) Open API 클라이언트 (스캐폴드).

백테스트 단계에서는 사용하지 않는다. 모의투자/실거래로 넘어갈 때 이 클라이언트로
실시간 시세 조회·주문을 수행한다. 전략 로직(strategy.evaluate)은 그대로 재사용하고,
여기서 분봉을 받아 IntradayState에 흘려 넣으면 된다.

문서: https://apiportal.koreainvestment.com
주의:
  - 실거래 주문(`place_order`)은 기본적으로 잠겨 있다. 모의투자에서 충분히
    검증한 뒤 `allow_live=True`로 명시적으로 열어야 한다.
  - appkey/secret 등 비밀값은 환경변수 또는 config/settings.yaml(.gitignore)에서
    읽는다. 절대 소스에 하드코딩하지 않는다.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

REAL_BASE = "https://openapi.koreainvestment.com:9443"
PAPER_BASE = "https://openapivts.koreainvestment.com:29443"


@dataclass
class KISConfig:
    app_key: str
    app_secret: str
    account_no: str  # 계좌번호 (앞 8자리)
    account_prod: str = "01"  # 상품코드 (보통 "01")
    paper: bool = True  # True면 모의투자 도메인 사용

    @property
    def base_url(self) -> str:
        return PAPER_BASE if self.paper else REAL_BASE


class KISClient:
    def __init__(self, cfg: KISConfig, allow_live: bool = False) -> None:
        self.cfg = cfg
        self.allow_live = allow_live
        self._token: str | None = None
        try:
            import requests  # 지연 임포트: 백테스트만 쓸 땐 불필요
        except ImportError as e:  # pragma: no cover
            raise ImportError(
                "KIS 실거래/모의투자에는 requests가 필요합니다: pip install requests"
            ) from e
        self._requests = requests

    # ------------------------------------------------------------------
    def _token_cache_path(self) -> "Path":
        from pathlib import Path

        tag = "paper" if self.cfg.paper else "real"
        return Path("data") / f".kis_token_{tag}.json"

    def issue_token(self) -> str:
        """접근토큰 발급. 디스크 캐시를 재사용한다.

        KIS는 토큰 발급을 분당 1회로 제한하고 토큰은 ~24h 유효하므로, 여러 단명
        프로세스(cron 등)가 캐시된 토큰을 공유해 재발급을 피한다. 발급이 한도(403)에
        걸려도 캐시에 (만료 전) 토큰이 있으면 그대로 쓴다.
        """
        import json
        import os
        import time

        cache = self._token_cache_path()
        if cache.exists():
            try:
                d = json.loads(cache.read_text())
                if (
                    d.get("app_key") == self.cfg.app_key
                    and time.time() < float(d.get("expires_at", 0)) - 600
                ):
                    self._token = d["access_token"]
                    return self._token
            except Exception:  # noqa: BLE001
                pass

        url = f"{self.cfg.base_url}/oauth2/tokenP"
        body = {
            "grant_type": "client_credentials",
            "appkey": self.cfg.app_key,
            "appsecret": self.cfg.app_secret,
        }
        try:
            r = self._requests.post(url, json=body, timeout=10)
            r.raise_for_status()
        except Exception:  # noqa: BLE001 — 발급 한도(403) 등: 만료 전 캐시라도 사용
            if cache.exists():
                d = json.loads(cache.read_text())
                if d.get("app_key") == self.cfg.app_key and time.time() < float(
                    d.get("expires_at", 0)
                ):
                    self._token = d["access_token"]
                    return self._token
            raise

        j = r.json()
        self._token = j["access_token"]
        expires_at = time.time() + int(j.get("expires_in", 86400))
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(
            json.dumps(
                {
                    "app_key": self.cfg.app_key,
                    "access_token": self._token,
                    "expires_at": expires_at,
                }
            )
        )
        try:
            os.chmod(cache, 0o600)  # 토큰 파일 권한 제한
        except OSError:
            pass
        return self._token

    def _headers(self, tr_id: str) -> dict[str, str]:
        if self._token is None:
            self.issue_token()
        return {
            "content-type": "application/json; charset=utf-8",
            "authorization": f"Bearer {self._token}",
            "appkey": self.cfg.app_key,
            "appsecret": self.cfg.app_secret,
            "tr_id": tr_id,
        }

    # ------------------------------------------------------------------
    def _get(
        self, path: str, tr_id: str, params: dict, retries: int = 3,
        extra_headers: dict | None = None,
    ) -> dict:
        """조회용 GET (멱등). 일시적 5xx/타임아웃은 짧은 백오프로 재시도.

        모의투자(VTS) 도메인이 간헐적으로 500을 내는 경우가 있어 안정화를 위함.
        """
        url = f"{self.cfg.base_url}{path}"
        last: Exception | None = None
        for i in range(retries):
            try:
                headers = self._headers(tr_id)
                if extra_headers:
                    headers.update(extra_headers)
                r = self._requests.get(url, headers=headers, params=params, timeout=10)
                r.raise_for_status()
                return r.json()
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(0.4 * (i + 1))
        raise last  # type: ignore[misc]

    def current_price(self, code: str) -> float:
        """현재가 조회 (FHKST01010100)."""
        return float(self.price_detail(code)["stck_prpr"])

    def price_detail(self, code: str) -> dict:
        """현재가 상세 (FHKST01010100 output). 시가총액(hts_avls, 억원),
        누적거래대금(acml_tr_pbmn, 원), 현재가(stck_prpr) 등 포함."""
        data = self._get(
            "/uapi/domestic-stock/v1/quotations/inquire-price",
            "FHKST01010100",
            {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code},
        )
        return data["output"]

    def daily_chart(
        self, code: str, start_date: str, end_date: str, adjusted: bool = True
    ) -> list[dict]:
        """기간별 일봉 (FHKST03010100). YYYYMMDD. 호출당 최대 100건, output2 반환."""
        data = self._get(
            "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice",
            "FHKST03010100",
            {
                "FID_COND_MRKT_DIV_CODE": "J",
                "FID_INPUT_ISCD": code,
                "FID_INPUT_DATE_1": start_date,
                "FID_INPUT_DATE_2": end_date,
                "FID_PERIOD_DIV_CODE": "D",
                "FID_ORG_ADJ_PRC": "0" if adjusted else "1",  # 0=수정주가, 1=원주가
            },
        )
        return data.get("output2", []) or []

    def minute_chart(self, code: str, to_time: str = "153000") -> list[dict]:
        """당일 분봉 (FHKST03010200). to_time(HHMMSS) 기준 과거로 최대 30건.

        주의: 당일 데이터만 제공. 전체 장(09:00~)을 얻으려면 to_time을 줄여가며
        반복 호출해야 한다 (kis_loader.assemble_today_minutes 참고).
        """
        data = self._get(
            "/uapi/domestic-stock/v1/quotations/inquire-time-itemchartprice",
            "FHKST03010200",
            {
                "FID_ETC_CLS_CODE": "",
                "FID_COND_MRKT_DIV_CODE": "J",
                "FID_INPUT_ISCD": code,
                "FID_INPUT_HOUR_1": to_time,
                "FID_PW_DATA_INCU_YN": "Y",
            },
        )
        return data.get("output2", []) or []

    def investor_trend(self, code: str) -> list[dict]:
        """종목별 투자자매매동향 (FHKST01010900). 최근 ~30영업일, 최신일 우선.

        output 행: frgn_ntby_qty(외국인 순매수수량), orgn_ntby_qty(기관 순매수수량),
        prsn_ntby_qty(개인), stck_clpr(종가), stck_bsop_date 등.
        """
        data = self._get(
            "/uapi/domestic-stock/v1/quotations/inquire-investor",
            "FHKST01010900",
            {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code},
        )
        return data.get("output", []) or []

    def volume_rank(self, blng_cls_code: str = "3") -> list[dict]:
        """거래 순위 (FHPST01710000). 약 30건 반환.

        blng_cls_code: 0=평균거래량 1=거래증가율 2=평균거래회전율
                       3=거래금액순 4=평균거래금액회전율
        주의: 일부 순위 API는 모의투자 도메인에서 미지원일 수 있다.
        """
        params = {
            "FID_COND_MRKT_DIV_CODE": "J",
            "FID_COND_SCR_DIV_CODE": "20171",
            "FID_INPUT_ISCD": "0000",  # 0000=전체
            "FID_DIV_CLS_CODE": "0",  # 0=전체
            "FID_BLNG_CLS_CODE": blng_cls_code,
            "FID_TRGT_CLS_CODE": "111111111",
            "FID_TRGT_EXLS_CLS_CODE": "000000",
            "FID_INPUT_PRICE_1": "",
            "FID_INPUT_PRICE_2": "",
            "FID_VOL_CNT": "",
            "FID_INPUT_DATE_1": "",
        }
        data = self._get(
            "/uapi/domestic-stock/v1/quotations/volume-rank", "FHPST01710000", params
        )
        return data.get("output", []) or []

    # ------------------------------------------------------------------
    def place_order(
        self, code: str, qty: int, price: int = 0, side: str = "buy"
    ) -> dict:
        """현금 주문 (시장가는 price=0 + 주문구분 코드로 처리).

        실거래 주문은 allow_live 가드로 보호된다. price>0이면 지정가.
        """
        if not self.cfg.paper and not self.allow_live:
            raise PermissionError(
                "실거래 주문이 잠겨 있습니다. 모의투자 검증 후 allow_live=True로 여세요."
            )
        # tr_id: 실거래 매수 TTTC0802U / 매도 TTTC0801U,
        #        모의투자 매수 VTTC0802U / 매도 VTTC0801U
        if side == "buy":
            tr_id = "VTTC0802U" if self.cfg.paper else "TTTC0802U"
        elif side == "sell":
            tr_id = "VTTC0801U" if self.cfg.paper else "TTTC0801U"
        else:
            raise ValueError("side must be 'buy' or 'sell'")

        if not self.cfg.account_no:
            raise ValueError("계좌번호(KIS_ACCOUNT_NO)가 설정되지 않았습니다.")

        url = f"{self.cfg.base_url}/uapi/domestic-stock/v1/trading/order-cash"
        body = {
            "CANO": self.cfg.account_no,
            "ACNT_PRDT_CD": self.cfg.account_prod,
            "PDNO": code,
            "ORD_DVSN": "01" if price == 0 else "00",  # 01=시장가, 00=지정가
            "ORD_QTY": str(qty),
            "ORD_UNPR": str(price),
        }
        headers = self._headers(tr_id)
        headers["hashkey"] = self._hashkey(body)  # KIS 주문은 hashkey 필요
        r = self._requests.post(url, headers=headers, json=body, timeout=10)
        r.raise_for_status()
        return r.json()

    def _hashkey(self, body: dict) -> str:
        """주문 body의 hashkey 생성 (KIS 주문 무결성 헤더)."""
        url = f"{self.cfg.base_url}/uapi/hashkey"
        headers = {
            "content-type": "application/json; charset=utf-8",
            "appkey": self.cfg.app_key,
            "appsecret": self.cfg.app_secret,
        }
        r = self._requests.post(url, headers=headers, json=body, timeout=10)
        r.raise_for_status()
        return r.json()["HASH"]

    # ------------------------------------------------------------------
    def daily_ccld(self, start_date: str, end_date: str) -> list[dict]:
        """주식일별주문체결조회 (당일 주문/체결 내역). output1 리스트 반환.

        tr_id: 실전 TTTC0081R / 모의 VTTC0081R (3개월 이내).
        """
        tr_id = "VTTC0081R" if self.cfg.paper else "TTTC0081R"
        data = self._get(
            "/uapi/domestic-stock/v1/trading/inquire-daily-ccld",
            tr_id,
            {
                "CANO": self.cfg.account_no,
                "ACNT_PRDT_CD": self.cfg.account_prod,
                "INQR_STRT_DT": start_date,
                "INQR_END_DT": end_date,
                "SLL_BUY_DVSN_CD": "00",  # 전체
                "INQR_DVSN": "00",  # 역순
                "PDNO": "",
                "CCLD_DVSN": "00",  # 전체
                "ORD_GNO_BRNO": "",
                "ODNO": "",
                "INQR_DVSN_3": "00",
                "INQR_DVSN_1": "",
                "CTX_AREA_FK100": "",
                "CTX_AREA_NK100": "",
            },
            extra_headers={"custtype": "P"},
        )
        return data.get("output1", []) or []

    def order_fill(
        self, odno: str, code: str | None = None, retries: int = 4
    ) -> tuple[int, float]:
        """주문번호(odno)의 (체결수량, 체결평균가) 조회. 미체결이면 (0, 0.0).

        체결 반영에 약간 지연이 있을 수 있어 짧게 재시도한다.
        체결평균가는 avg_prvs 우선, 없으면 총체결금액/총체결수량으로 보정.
        """
        from datetime import date as _date

        if not odno:
            return 0, 0.0
        today = _date.today().strftime("%Y%m%d")
        target = odno.lstrip("0")
        for i in range(retries):
            try:
                rows = self.daily_ccld(today, today)
            except Exception:  # noqa: BLE001
                rows = []
            for r in rows:
                if str(r.get("odno", "")).lstrip("0") != target:
                    continue
                if code and str(r.get("pdno", "")).lstrip("0") != code.lstrip("0"):
                    continue
                qty = int(float(r.get("tot_ccld_qty", 0) or 0))
                if qty <= 0:
                    break  # 아직 미체결 → 재시도
                avg = float(r.get("avg_prvs", 0) or 0)
                if avg <= 0:
                    amt = float(r.get("tot_ccld_amt", 0) or 0)
                    avg = amt / qty if qty else 0.0
                return qty, avg
            time.sleep(0.6 * (i + 1))
        return 0, 0.0
