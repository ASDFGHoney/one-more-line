#!/usr/bin/env bash
# One More Line 실행: 도구 확인 -> 가상환경 -> 서버 -> 브라우저
set -euo pipefail
cd "$(dirname "$0")"

OPEN=1
[[ "${1:-}" == "--no-open" ]] && OPEN=0

# .env의 포트 설정을 읽는다(키 값은 읽지 않는다)
if [[ -f .env ]]; then
  for k in APPLICANT_PORT RECRUITER_PORT AUTORAG_BIN; do
    if [[ -z "${!k:-}" ]]; then
      v="$(grep -E "^${k}=" .env | tail -1 | cut -d= -f2- | tr -d '"' || true)"
      [[ -n "$v" ]] && export "$k=$v"
    fi
  done
fi
PORT="${APPLICANT_PORT:-8710}"
URL="http://127.0.0.1:${PORT}"

port_up() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

# 이미 떠 있으면 두 번째 서버를 띄우지 않는다
if port_up "$PORT"; then
  echo "이미 실행 중입니다: ${URL}"
  [[ $OPEN == 1 ]] && open "$URL" 2>/dev/null || true
  exit 0
fi

fail=0
ok()   { echo "  [확인] $1"; }
miss() { echo "  [없음] $1"; }

# 파이썬 3.11 이상 찾기
PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    PY="$c"; break
  fi
done
echo "필수 도구"
if [[ -n "$PY" ]]; then ok "python $("$PY" -c 'import platform; print(platform.python_version())')"
else miss "python 3.11 이상이 필요합니다. 설치: brew install python@3.12"; fail=1; fi

if command -v node >/dev/null 2>&1 && [[ "$(node -p 'process.versions.node.split(".")[0]')" -ge 24 ]]; then
  ok "node $(node -v)"
else miss "Node.js 24 이상이 필요합니다. 설치: brew install node"; fail=1; fi

AR="${AUTORAG_BIN:-/opt/homebrew/bin/autorag}"
if [[ -x "$AR" ]] && [[ "$("$PY" -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$AR" 2>/dev/null || echo)" == *"@autorag/librarian"* ]]; then
  ok "autorag $("$AR" --version 2>/dev/null | head -1) ($AR)"
else
  miss "AutoRAG Agent CLI가 없습니다. 설치: npm install -g @autorag/librarian (다른 경로면 AUTORAG_BIN 지정)"; fail=1
fi

if command -v wombat >/dev/null 2>&1; then ok "wombat"
else miss "wombat이 없습니다(코딩 에이전트 세션 수집용). 설치 방법은 README를 보세요."; fail=1; fi

echo "선택 도구"
opt() { # 이름 안내
  if command -v "$1" >/dev/null 2>&1; then ok "$1"; else miss "$1 없음: $2 (나머지는 정상 동작)"; fi
}
opt cloudflared "공개 링크를 만들 수 없습니다. brew install cloudflared"
opt gh          "GitHub 출처를 쓸 수 없습니다. brew install gh"
opt mailcrawl   "메일 출처를 쓸 수 없습니다. npm install -g @nomadamas/mailcrawl"
opt nogon       "브라우저 기록 출처를 쓸 수 없습니다."

if [[ $fail == 1 ]]; then echo "필수 도구를 설치한 뒤 다시 실행하세요."; exit 1; fi

# 가상환경과 의존성(requirements.txt가 바뀐 때만 설치)
if [[ ! -x .venv/bin/python ]]; then
  echo "가상환경을 만듭니다."
  "$PY" -m venv .venv
fi
if [[ ! -f .venv/.deps-stamp || requirements.txt -nt .venv/.deps-stamp ]]; then
  echo "패키지를 설치합니다."
  .venv/bin/python -m pip install -q -r requirements.txt
  touch .venv/.deps-stamp
fi

if [[ ! -f .env ]]; then
  echo "[안내] .env가 없습니다. 첫 화면에서 API 키를 입력하거나, cp .env.example .env 후 채우세요."
fi

# 포트가 응답하면 브라우저를 연다
if [[ $OPEN == 1 ]]; then
  (
    for _ in $(seq 1 120); do
      if port_up "$PORT"; then open "$URL" 2>/dev/null || true; exit 0; fi
      sleep 0.5
    done
  ) &
fi

echo "시작합니다: ${URL}  (끝내려면 Ctrl+C)"
exec .venv/bin/python run.py
