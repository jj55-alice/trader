#!/usr/bin/env python3
"""Telegram 알림 전송. cron 각 줄에서 호출."""
import sys
import os
import urllib.request
import ssl
import json
from datetime import datetime


def _load_hermes_env(key: str) -> str:
    path = os.path.expanduser("~/.hermes/.env")
    if not os.path.exists(path):
        return ""
    for line in open(path):
        line = line.strip()
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1]
    return ""


def _get_token() -> str:
    return os.getenv("TELEGRAM_BOT_TOKEN") or _load_hermes_env("TELEGRAM_BOT_TOKEN")


def _get_chat_id() -> str:
    val = os.getenv("TELEGRAM_CHAT_ID") or _load_hermes_env("TELEGRAM_ALLOWED_USERS")
    return val.split(",")[0].strip()


def send(message: str) -> bool:
    token = _get_token()
    chat_id = _get_chat_id()
    if not token or not chat_id:
        print(f"[notify] 환경변수 없음 — 콘솔 출력: {message}", file=sys.stderr)
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = json.dumps({"chat_id": chat_id, "text": message}).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    ctx = ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
            return resp.status == 200
    except Exception as e:
        print(f"[notify] 전송 실패: {e}", file=sys.stderr)
        return False


def main():
    if len(sys.argv) < 2:
        print("Usage: notify.py <message> [--stdin]")
        sys.exit(1)

    label = sys.argv[1]
    now = datetime.now().strftime("%m/%d %H:%M")

    if "--stdin" in sys.argv:
        stdin_content = sys.stdin.read().strip()
        last_lines = "\n".join(stdin_content.splitlines()[-10:]) if stdin_content else ""
        msg = f"[trader] {label}\n<code>{last_lines}</code>" if last_lines else f"[trader] {now}\n{label}"
    else:
        msg = f"[trader] {now}\n{label}"

    ok = send(msg)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
