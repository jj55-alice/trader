#!/usr/bin/env python3
"""KIS 연결 점검: 자격증명 로드 → 토큰 발급 → 시세 1건 조회.

  python scripts/verify_kis.py            # 삼성전자(005930) 현재가 조회
  python scripts/verify_kis.py 035720     # 특정 종목코드

실제 키가 .env 에 있어야 통과한다. (FAKE/플레이스홀더면 토큰 발급에서 실패)
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader import config
from trader.broker.kis import KISClient


def _mask(s: str) -> str:
    if not s:
        return "(없음)"
    return f"{s[:4]}…{s[-3:]} (len={len(s)})"


def main() -> None:
    code = sys.argv[1] if len(sys.argv) > 1 else "005930"
    cfg = config.load_kis_config()

    print("자격증명 로드:")
    print(f"  app_key     : {_mask(cfg.app_key)}")
    print(f"  app_secret  : {_mask(cfg.app_secret)}")
    print(f"  account_no  : {cfg.account_no or '(없음)'}")
    print(f"  도메인      : {'모의투자' if cfg.paper else '실거래'} ({cfg.base_url})")

    if not cfg.app_key or not cfg.app_secret:
        print("\n⚠️ app_key/secret 누락. .env 의 KIS_APP_KEY / KIS_APP_SECRET 확인.")
        return

    client = KISClient(cfg)
    try:
        token = client.issue_token()
        print(f"\n✅ 토큰 발급 성공: {_mask(token)}")
        price = client.current_price(code)
        print(f"✅ {code} 현재가: {price:,.0f}원")
        print("\n연결 정상. record_today.py / paper_trade.py 를 사용할 수 있습니다.")
    except Exception as e:  # noqa: BLE001
        print(f"\n❌ 연결 실패: {type(e).__name__}: {e}")
        print("   - 키가 실제 발급값인지, 모의/실거래 도메인(KIS_PAPER)이 맞는지 확인하세요.")
        print("   - KIS 포털에서 해당 앱키의 '실전/모의' 구분과 API 사용 신청 상태도 확인.")


if __name__ == "__main__":
    main()
