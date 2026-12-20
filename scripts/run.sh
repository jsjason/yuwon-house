#!/bin/bash
# 08:30 / 14:00 / 19:00 에 실행 (서버: cron, Mac: launchd). 수동 실행도 그대로: scripts/run.sh
set -uo pipefail
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
unset VIRTUAL_ENV
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 1

echo "=== $(date '+%Y-%m-%d %H:%M:%S') 시작 ==="

# Claude 요약용 키: Mac 은 키체인, 서버는 ~/.config/yuwon-house/anthropic_key (없으면 요약 없이 보고서만)
KEY_FILE="$HOME/.config/yuwon-house/anthropic_key"
if command -v security >/dev/null && key=$(security find-generic-password -s yuwon-house -a anthropic -w 2>/dev/null); then
  export ANTHROPIC_API_KEY="$key"
elif [ -r "$KEY_FILE" ]; then
  export ANTHROPIC_API_KEY="$(tr -d '[:space:]' < "$KEY_FILE")"
else
  echo "API 키 없음 — 요약 생략"
fi

# 서버: sudo 없이 사용자 폴더에 풀어 둔 Chromium 시스템 라이브러리
[ -d "$HOME/libs/root/usr/lib/x86_64-linux-gnu" ] && export LD_LIBRARY_PATH="$HOME/libs/root/usr/lib/x86_64-linux-gnu"

git pull -q --rebase origin main || echo "git pull 실패 — 계속 진행"

# Mac: 실행하는 동안만 잠자기 방지 (서버엔 caffeinate 없음)
KEEP=""; command -v caffeinate >/dev/null && KEEP="caffeinate -i"
$KEEP uv run -q python -m collector.collect
status=$?

git add data reports
if ! git diff --cached --quiet; then
  git commit -q -m "report: $(date '+%Y-%m-%d %H:%M')"
  git push -q origin main || echo "git push 실패"
fi

echo "=== $(date '+%H:%M:%S') 종료 (status=$status) ==="
exit $status
