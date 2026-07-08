#!/usr/bin/env python3
"""Chief of Staff: 매일 아침 trader 상태 브리핑을 Telegram으로 전송."""
import os
import sys
import json
from datetime import datetime, date
from pathlib import Path

REPO = Path(__file__).parent.parent

sys.path.insert(0, str(REPO / "scripts"))
from notify import send


def tail(path: Path, n: int = 5) -> str:
    if not path.exists():
        return "(로그 없음)"
    lines = path.read_text(errors="ignore").strip().splitlines()
    return "\n".join(lines[-n:]) if lines else "(비어있음)"


def read_positions() -> str:
    p = REPO / "trader" / "positions.json"
    if not p.exists():
        p = REPO / "positions.json"
    if not p.exists():
        return "포지션 파일 없음"
    try:
        data = json.loads(p.read_text())
        if not data:
            return "보유 포지션 없음"
        lines = []
        for ticker, info in data.items():
            if isinstance(info, dict):
                lines.append(f"  {ticker}: {info}")
            else:
                lines.append(f"  {ticker}: {info}")
        return "\n".join(lines)
    except Exception as e:
        return f"파싱 오류: {e}"


def build_briefing() -> str:
    today = date.today().strftime("%m/%d (%a)")
    now = datetime.now().strftime("%H:%M")

    screen_log = tail(REPO / "logs" / "screen.log", 3)
    entry_log = tail(REPO / "logs" / "entry.log", 3)
    exit_log = tail(REPO / "logs" / "exit.log", 3)
    positions = read_positions()

    briefing = f"""[single-thread] Chief of Staff 브리핑
{today} {now}

📋 trader 상태: dry-run (실제 주문 없음)

📊 스크리닝 (08:40):
{screen_log}

🎯 진입 판단 (15:01):
{entry_log}

🔄 손절/익절 (장중):
{exit_log}

💼 현재 포지션:
{positions}

✅ 오늘 예정:
08:40 스크리닝 → 09:01~ 장중 점검 → 15:01 진입 판단 → 15:35 일봉 적재

⚠️ 승인 대기: 없음

— single-thread v0.1"""

    return briefing


def main():
    msg = build_briefing()
    ok = send(msg)
    if ok:
        print("브리핑 전송 완료")
    else:
        print("전송 실패 — 콘솔 출력:")
        print(msg)


if __name__ == "__main__":
    main()
