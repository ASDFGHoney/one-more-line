#!/usr/bin/env bash
# One More Line 실행: 도구 확인 -> 가상환경 -> 서버 -> 브라우저
set -euo pipefail
cd "$(dirname "$0")"

OPEN=1
[[ "${1:-}" == "--no-open" ]] && OPEN=0

# .env의 포트 설정을 읽는다(키 값은 읽지 않는다)
if [[ -f .env ]]; then
  for k in APPLICANT_PORT RECRUITER_PORT AUTORAG_BIN SHARE_ROOT; do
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

# AutoRAG Agent CLI: 이 맥에 있으면 그것을 쓰고, 없으면 앱 폴더에 고정한 버전을 받는다
SHARE="${SHARE_ROOT:-$HOME/.autorag-share}"
SHARE="${SHARE/#\~/$HOME}"
AUTORAG_VERSION="2.17.2"
is_autorag() {
  [[ -n "$1" && -x "$1" && -n "$PY" ]] &&
    [[ "$("$PY" -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$1" 2>/dev/null || echo)" == *"@autorag/librarian"* ]]
}
AR="${AUTORAG_BIN:-}"
if [[ -z "$AR" ]]; then
  for c in /opt/homebrew/bin/autorag /usr/local/bin/autorag "$SHARE/npm/node_modules/.bin/autorag"; do
    if is_autorag "$c"; then AR="$c"; break; fi
  done
fi
if ! is_autorag "$AR" && [[ $fail == 0 ]] && command -v npm >/dev/null 2>&1; then
  echo "  [준비] AutoRAG Agent CLI를 앱 폴더에 받습니다(1분쯤 걸립니다)."
  mkdir -p "$SHARE/npm"
  if npm install --no-audit --no-fund --prefix "$SHARE/npm" "@autorag/librarian@${AUTORAG_VERSION}" >/dev/null 2>&1; then
    AR="$SHARE/npm/node_modules/.bin/autorag"
  fi
fi
if is_autorag "$AR"; then
  ok "autorag $("$AR" --version 2>/dev/null | head -1) ($AR)"
else
  miss "AutoRAG Agent CLI를 받지 못했습니다. 네트워크를 확인한 뒤 다시 실행하세요."; fail=1
fi

if command -v wombat >/dev/null 2>&1; then ok "wombat"
else miss "wombat이 없습니다(코딩 에이전트 세션 수집용). 설치 방법은 README를 보세요."; fail=1; fi

echo "선택 도구"
opt() { # 이름 안내
  if command -v "$1" >/dev/null 2>&1; then ok "$1"; else miss "$1 없음: $2 (나머지는 정상 동작)"; fi
}
opt gh          "GitHub 출처를 건너뜁니다. brew install gh"
# 메일 읽기 도구: 이 맥에 없고 Apple Mail 보관함이 있으면 앱 폴더에 고정한 버전을 받는다
MC="$SHARE/sources/mail/npm"
if command -v mailcrawl >/dev/null 2>&1 || [[ -x "$MC/node_modules/.bin/mailcrawl" ]]; then
  ok "mailcrawl"
elif [[ -d "$HOME/Library/Mail" ]] && command -v npm >/dev/null 2>&1; then
  echo "  [준비] 메일 읽기 도구를 앱 폴더에 받습니다(1분쯤 걸립니다)."
  mkdir -p "$MC"
  if npm install --no-audit --no-fund --prefix "$MC" "@nomadamas/mailcrawl@0.3.3" >/dev/null 2>&1; then ok "mailcrawl"
  else miss "메일 읽기 도구를 받지 못해 메일 출처를 건너뜁니다. (나머지는 정상 동작)"; fi
else
  miss "mailcrawl 없음: 메일 출처를 건너뜁니다. (나머지는 정상 동작)"
fi
echo "  [안내] 링크 공개에 쓰는 터널 도구는 앱이 스스로 마련합니다."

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
