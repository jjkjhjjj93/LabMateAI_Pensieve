#!/usr/bin/env bash
# PENSIEVE 설치 + 실행 (macOS / Linux)
#   ./start.sh          설치(처음 한 번) 후 실행. 업데이트(git pull) 뒤에도 이 명령만 실행하면 됩니다.
#   ./start.sh --demo   데모 데이터를 넣고 실행 (이미 데이터가 있으면 넣지 않음)
# 필요 프로그램: Python 3.10–3.14, Node.js 20 이상
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8000}"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
die() { printf '\n[오류] %s\n' "$*" >&2; exit 1; }

PY=""
for c in "${PYTHON:-}" python3.13 python3.12 python3.11 python3.14 python3.10 python3 python; do
  [ -n "$c" ] && command -v "$c" >/dev/null 2>&1 || continue
  if "$c" -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)' 2>/dev/null; then PY="$c"; break; fi
done
[ -n "$PY" ] || die "Python 3.10–3.14 를 찾지 못했습니다. https://www.python.org 에서 설치한 뒤 다시 실행하세요."
command -v npm >/dev/null 2>&1 || die "Node.js(npm)를 찾지 못했습니다. https://nodejs.org 에서 LTS 버전을 설치한 뒤 다시 실행하세요."

if [ ! -x backend/.venv/bin/python ]; then
  say "[1/4] Python 가상환경을 만듭니다 ($($PY --version))"
  "$PY" -m venv backend/.venv
  backend/.venv/bin/python -m pip install --disable-pip-version-check -q --upgrade pip
else
  say "[1/4] Python 가상환경 확인 ($(backend/.venv/bin/python --version))"
fi

say "[2/4] Python 라이브러리 설치·확인 (웹 서버, 열역학 thermo·chemicals·CoolProp, PDF·엑셀 처리 등 — 처음에는 몇 분 걸립니다)"
backend/.venv/bin/python -m pip install --disable-pip-version-check -q -r backend/requirements.txt

say "[3/4] 화면(프런트엔드) 라이브러리 설치·빌드"
( cd frontend && npm install --no-audit --no-fund --loglevel=error && npm run build --silent )

if [ "${1:-}" = "--demo" ]; then
  say "데모 데이터를 넣습니다"
  backend/.venv/bin/python backend/scripts/seed_demo.py
fi

say "[4/4] 서버를 시작합니다 → 브라우저에서 http://localhost:${PORT} 를 여세요 (종료: Ctrl+C)"
cd backend
FRONTEND_URL="http://localhost:${PORT}" exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "${PORT}"
