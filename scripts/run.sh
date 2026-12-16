#!/bin/bash
# launchd 가 08:30 / 14:00 / 19:00 에 실행. 수동 실행도 그대로: scripts/run.sh
set -uo pipefail
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
unset VIRTUAL_ENV
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 1

echo "=== $(date '+%Y-%m-%d %H:%M:%S') 시작 ==="

# Claude 요약용 키 (없으면 요약 없이 보고서만 생성)
if key=$(security find-generic-password -s yuwon-house -a anthropic -w 2>/dev/null); then
  export ANTHROPIC_API_KEY="$key"
else
  echo "키체인에 API 키 없음 — 요약 생략"
fi

git pull -q --rebase origin main || echo "git pull 실패 — 계속 진행"

# 예약 깨우기 직후 다시 잠들어 수집이 끊기지 않게, 실행하는 동안만 잠자기 방지
caffeinate -i uv run -q python -m collector.collect
status=$?

git add data reports
if ! git diff --cached --quiet; then
  git commit -q -m "report: $(date '+%Y-%m-%d %H:%M')"
  git push -q origin main || echo "git push 실패"
fi

echo "=== $(date '+%H:%M:%S') 종료 (status=$status) ==="
exit $status
