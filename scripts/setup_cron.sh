#!/usr/bin/env bash
# 일일 자동매매 워크플로우를 crontab 에 등록 (멱등 — 재실행해도 중복 안 됨).
#
#   bash scripts/setup_cron.sh           # 등록/갱신
#   bash scripts/setup_cron.sh --remove  # 제거
#
# 주의:
#   - cron 은 이 머신의 로컬 시간대로 동작한다. KST(한국시간) 환경이어야 한다.
#   - 기본은 dry-run(주문 미전송). 실제 모의주문을 내려면 아래 ENTRY/EXIT 줄에
#     ' --execute' 를 추가하도록 이 스크립트를 수정한 뒤 재실행하라.
#   - 이중 트랙 진입 도입 후, dry-run 으로 대형/중소형 양쪽 ENTER 를
#     signals.jsonl 로 확인한 뒤에만 --execute 로 전환하라.

set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
MARKER="# === trader-cron ==="
END_MARKER="# === end trader-cron ==="

# 파이썬: .venv 우선
if [ -x "$REPO/.venv/bin/python3" ]; then PY="$REPO/.venv/bin/python3"; else PY="$(command -v python3)"; fi

mkdir -p "$REPO/logs"

# 기존 블록 제거
current="$(crontab -l 2>/dev/null || true)"
cleaned="$(printf '%s\n' "$current" | awk -v m="$MARKER" -v e="$END_MARKER" '
  $0==m{skip=1} !skip{print} $0==e{skip=0}')"

case " $* " in *" --remove "*)
  printf '%s\n' "$cleaned" | crontab -
  echo "trader-cron 제거 완료."
  exit 0 ;;
esac

# --execute 면 실제 모의주문 전송, 없으면 dry-run(미리보기)
EXEC=""
MODE="dry-run(미리보기)"
case " $* " in *" --execute "*) EXEC=" --execute"; MODE="실제 모의주문"; ;; esac

block="${MARKER}
# 08:40 장 전 자동 스크리닝 -> watchlist 생성 + Telegram 알림
40 8 * * 1-5 cd ${REPO} && ${PY} scripts/screen.py 2>&1 | tee -a logs/screen.log | tail -20 | ${PY} scripts/notify.py 스크리닝완료 --stdin
# 09:01~14:58 3분마다 실시간 손절/익절 점검 (${MODE}). 15:00대는 진입과 겹치지 않게 제외
1-58/3 9-14 * * 1-5 cd ${REPO} && ${PY} scripts/paper_trade.py exit${EXEC} >> logs/exit.log 2>&1
# 15:01 장 마감 직전 진입 판단 (${MODE}) + Telegram 알림
1 15 * * 1-5 cd ${REPO} && ${PY} scripts/paper_trade.py entry${EXEC} 2>&1 | tee -a logs/entry.log | tail -20 | ${PY} scripts/notify.py 진입판단완료 --stdin
# 15:35 당일 분봉 적재 (백테스트 히스토리 누적) + Telegram 알림
35 15 * * 1-5 cd ${REPO} && ${PY} scripts/record_today.py 2>&1 | tee -a logs/record.log | tail -5 | ${PY} scripts/notify.py 일봉적재완료 --stdin
${END_MARKER}"

printf '%s\n%s\n' "$cleaned" "$block" | crontab -
echo "trader-cron 등록 완료 (python: $PY):"
echo "$block"
echo
echo "확인: crontab -l   |   제거: bash scripts/setup_cron.sh --remove"
echo "※ 현재 모드: $MODE  (전환: --execute 붙여 재실행 / 빼고 재실행하면 dry-run)"