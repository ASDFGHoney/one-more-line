"""경로와 환경 설정. 비밀은 .env에서 환경 변수로만 읽는다."""
from __future__ import annotations

import json
import os
from pathlib import Path

from dotenv import load_dotenv

REPO = Path(__file__).resolve().parent.parent
load_dotenv(REPO / ".env")

APP_NAME = "One More Line"

# 필터된 RAG, 열람 기록, 저장된 필터, 출처별 수집물은 전부 저장소 밖에 둔다.
SHARE_ROOT = Path(os.environ.get("SHARE_ROOT", "~/.autorag-share")).expanduser()
RAGS_DIR = SHARE_ROOT / "rags"            # RAG마다 AUTORAG_HOME 하나
SOURCES_DIR = SHARE_ROOT / "sources"      # 출처별 수집물(사실 카드, 원본 사본)
STATE_DIR = SHARE_ROOT / "state"          # 필터 규칙, 공개 상태, 이력서, 캐시
ACCESS_LOG = STATE_DIR / "access.jsonl"   # 열람 기록
SHARE_FILE = STATE_DIR / "share.json"     # 지금 공개 중인 RAG와 비밀번호 해시

for _d in (RAGS_DIR, SOURCES_DIR, STATE_DIR):
    _d.mkdir(parents=True, exist_ok=True)
try:
    os.chmod(SHARE_ROOT, 0o700)
except OSError:
    pass

APPLICANT_HOST = "127.0.0.1"              # 지원자 앱은 이 맥에서만 열린다
APPLICANT_PORT = int(os.environ.get("APPLICANT_PORT", "8710"))
RECRUITER_HOST = "127.0.0.1"              # 밖으로는 cloudflared 터널만 이 포트를 연다
RECRUITER_PORT = int(os.environ.get("RECRUITER_PORT", "8720"))

# 아이콘으로 연 앱은 PATH가 /usr/bin:/bin뿐이다. 앱이 받아 둔 도구 폴더와 흔한 설치 폴더를 뒤에 더한다.
_extra = [str(SHARE_ROOT / "bin"), "/opt/homebrew/bin", "/usr/local/bin",
          str(Path.home() / ".local" / "bin"), str(Path.home() / ".cargo" / "bin")]
_path = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
os.environ["PATH"] = os.pathsep.join(_path + [p for p in _extra if p not in _path])

WOMBAT_CATALOG = Path(os.environ.get("WOMBAT_DATA_DIR", "~/.wombat")).expanduser() / "catalog.sqlite3"


def _autorag_bin() -> str:
    """AutoRAG Agent CLI(@autorag/librarian). 같은 이름의 다른 프로그램과 겹칠 수 있어 흔한 설치 자리를 먼저 본다."""
    if os.environ.get("AUTORAG_BIN"):
        return os.environ["AUTORAG_BIN"]
    own = SHARE_ROOT / "npm" / "node_modules" / ".bin" / "autorag"      # start.sh가 앱 폴더에 받아 둔 것
    for c in ("/opt/homebrew/bin/autorag", "/usr/local/bin/autorag", str(own)):
        if os.access(c, os.X_OK):
            return c
    return "/opt/homebrew/bin/autorag"


AUTORAG_BIN = _autorag_bin()

# 역할별 모델. 기본은 Qwen이고, 앱에서 다른 제공자(로컬 모델 등)를 고르면 그때 정한 이름을 쓴다.
# config.MODEL_ANSWER / MODEL_JUDGE / MODEL_WRITE 는 읽을 때마다 아래 model()을 거친다(import 때 굳지 않는다).
MODEL_DEFAULTS = {
    "answer": "qwen3.7-plus",    # 채용 담당자 답변, 공고 요구 항목 뽑기
    "judge": "qwen3.8-flash",    # 근거 판정, 장면 분류, 가림 보조, 메일·브라우저 사실 추출
    "write": "qwen4-max",        # 이력서 문장, 추천 질문, 면접 질문
}
MODELS_FILE = STATE_DIR / "models.json"   # 앱에서 고른 모델 이름(없으면 환경 변수, 그다음 기본값)
_MODEL_ATTR = {"MODEL_ANSWER": "answer", "MODEL_JUDGE": "judge", "MODEL_WRITE": "write"}
_models: dict = {"mtime": None, "data": {}}


def _saved_models() -> dict:
    try:
        mtime = MODELS_FILE.stat().st_mtime
    except OSError:
        return {}
    if _models["mtime"] != mtime:
        try:
            data = json.loads(MODELS_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        _models.update(mtime=mtime, data=data if isinstance(data, dict) else {})
    return _models["data"]


def model(role: str) -> str:
    """역할(answer·judge·write)에 쓸 모델 이름: 앱에서 고른 값 → 환경 변수 MODEL_<역할> → 기본값."""
    return (str(_saved_models().get(role) or "").strip() or os.environ.get("MODEL_" + role.upper(), "").strip()
            or MODEL_DEFAULTS[role])


def set_models(models: dict | None) -> None:
    """앱에서 고른 모델 이름을 저장한다. None이면 지워서 환경 변수·기본값으로 돌아간다."""
    if not models:
        try:
            MODELS_FILE.unlink()
        except OSError:
            pass
        return
    tmp = MODELS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({r: str(models.get(r) or "") for r in MODEL_DEFAULTS}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(MODELS_FILE)


def __getattr__(name: str):
    if name in _MODEL_ATTR:
        return model(_MODEL_ATTR[name])
    raise AttributeError(name)

JUDGE_THRESHOLD = 0.7
QUESTION_LIMIT = int(os.environ.get("QUESTION_LIMIT", "20"))   # 소속별 질문 수

AXES = ["지시하기", "검증하기", "바로잡기", "이해하고 배우기"]
AGENT_LABELS = {"claude-code": "Claude Code", "codex": "Codex", "hermes": "Hermes", "pi": "pi"}

GRADE_BADGES = {
    "A": "A · 제3자 기록, 검증 가능",
    "B": "B · 제3자 기록, 검증 어려움",
    "C": "C · 자기 기록",
}
SOURCE_LABELS = {
    "sessions": "코딩 에이전트 세션",
    "github": "GitHub",
    "mail": "메일",
    "browser": "브라우저 기록",
    "files": "문서 파일",
}
