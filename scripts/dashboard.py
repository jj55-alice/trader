#!/usr/bin/env python3
"""라이브 대시보드 실행.

  python scripts/dashboard.py            # http://127.0.0.1:8787
  python scripts/dashboard.py --port 9000

브라우저로 열면 포지션 손익·진입 신호·관심종목·체결 내역이 자동 갱신된다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.dashboard.server import serve


def main() -> None:
    ap = argparse.ArgumentParser(description="트레이더 대시보드")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8787)
    args = ap.parse_args()
    serve(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
