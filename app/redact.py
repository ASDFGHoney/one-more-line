"""가림. 필터된 RAG를 만들 때 항상 거친다. 끌 수 없다.

가린 자리는 ⟦가림:종류⟧ 표식으로 남긴다(화면에서는 검은 막대).
종류: 키·토큰 / 연락처 / 파일 경로 / 타인 이름
"""
from __future__ import annotations

import os
import re
from collections import Counter
from pathlib import Path

K_KEY, K_CONTACT, K_PATH, K_NAME = "키·토큰", "연락처", "파일 경로", "타인 이름"
MARK_RE = re.compile(r"⟦가림:([^⟧]*)⟧")


def mark(kind: str) -> str:
    return f"⟦가림:{kind}⟧"


_TOKEN_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}"),
    re.compile(r"\bop://[^\s\"'`)]+"),
    re.compile(r"\b[A-Fa-f0-9]{32,}\b"),
    re.compile(r"\b[A-Za-z0-9_\-]{24,}\.[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]{20,}\b"),
    re.compile(r"\b[A-Z0-9]{2,5}(?:-[A-Z0-9]{4,6}){3,}\b"),  # 묶음으로 끊어 쓴 복구 코드·비밀 키 꼴
]
# KEY=값 꼴. 이름은 남기고 값만 가린다.
_ASSIGN = re.compile(
    r"(?i)\b([A-Z0-9_.\-]*(?:api[_-]?key|secret|token|password|passwd|pwd|credential)[A-Z0-9_]*)"
    r"(\s*[=:]\s*[\"']?)([^\s\"'`,;)}\]]{8,})"
)
_URL_CRED = re.compile(r"(https?://)[^/\s:@]+:[^/\s@]+@")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
_PHONES = [
    re.compile(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"),
    re.compile(r"\+82[-\s]?1[016789][-\s]?\d{3,4}[-\s]?\d{4}"),
    re.compile(r"(?<!\d)0\d{1,2}-\d{3,4}-\d{4}(?!\d)"),
    re.compile(r"(?<!\d)\d{6}-[1-4]\d{6}(?!\d)"),  # 주민등록번호 꼴
    re.compile(r"(?<!\d)\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}(?!\d)"),  # 카드 번호 꼴
    re.compile(r"(?<![\d-])\d{3,6}-\d{2,6}-\d{5,8}(?![\d-])"),  # 계좌 번호 꼴
]
_HOME = re.compile(r"(/Users/|/home/)([^/\s\"'`:,)\]]+)")
_HOME_DASH = re.compile(r"(-Users-)([A-Za-z0-9_.]+)")

# "○○님"에서 이름이 아닌 흔한 말
_ROLE_WORDS = set(
    "담당자 고객 사용자 선생 교수 대표 팀장 매니저 개발자 관리자 운영자 심사위원 위원 멘토 강사 작성자 지원자 채용 면접관 "
    "여러분 손님 회원 독자 선배 후배 형 누나 언니 오빠 부모 어머 아버 사장 이사 부장 과장 차장 대리 주임 사원 인턴 "
    "기획자 디자이너 엔지니어 리더 팀원 동료 친구 판매자 구매자 의뢰인 클라이언트 유저 하느 스승 기사 의사 변호사 "
    "튜터 조교 학생 참가자 발표자 진행자 사회자 관계자 당사자 본인 상대 그분 이분 저분 분 주인 주최자 운영진 "
    "커리 비서 봇 에이전트 워커 코디네이터".split()
)
_NAME_CAND = re.compile(r"(?<![가-힣])([가-힣]{2,4})(님|씨)(?![가-힣])")


def secret_values() -> list[str]:
    """환경 변수에 든 실제 비밀 값. 본문에 그대로 나오면 무조건 가린다."""
    vals = []
    for k, v in os.environ.items():
        if not v or len(v) < 8:
            continue
        ku = k.upper()
        if any(t in ku for t in ("API_KEY", "TOKEN", "SECRET", "PASSWORD", "BASE_URL")):
            vals.append(v)
            if "BASE_URL" in ku:
                m = re.match(r"https?://([^/]+)", v)
                if m:
                    vals.append(m.group(1))
    return sorted(set(vals), key=len, reverse=True)


def name_candidates(text: str, own_names: set[str]) -> set[str]:
    out = set()
    for m in _NAME_CAND.finditer(text):
        w = m.group(1)
        if w in _ROLE_WORDS or w in own_names or any(w.endswith(r) for r in _ROLE_WORDS if len(r) >= 2):
            continue
        out.add(w)
    return out


def own_names() -> set[str]:
    raws = [os.environ.get("APPLICANT_NAME", "").strip()]
    try:
        import json
        from . import config
        st = json.loads((config.STATE_DIR / "settings.json").read_text(encoding="utf-8"))
        raws += [str(x).strip() for x in st.get("applicant_names", [])]
    except Exception:
        pass
    names = set()
    for raw in raws:
        if not raw:
            continue
        names.add(raw)
        if re.fullmatch(r"[가-힣]{3,4}", raw):
            names.add(raw[1:])  # 성을 뗀 이름
    return names


class Redactor:
    def __init__(self, names: list[str] | None = None):
        self.secrets = secret_values()
        self.user = Path.home().name
        self.names = sorted({n for n in (names or []) if len(n) >= 2}, key=len, reverse=True)
        self._name_re = None
        if self.names:
            alt = "|".join(re.escape(n) for n in self.names)
            # 세 글자 이상은 어디서든, 두 글자는 호칭이 붙었을 때만 가린다.
            long_alt = "|".join(re.escape(n) for n in self.names if len(n) >= 3)
            parts = [rf"(?<![가-힣])(?:{alt})(?=님|씨)"]
            if long_alt:
                parts.append(rf"(?<![가-힣])(?:{long_alt})")
            self._name_re = re.compile("|".join(parts))

    def redact(self, text: str) -> tuple[str, Counter]:
        c: Counter = Counter()
        if not text:
            return "", c

        def sub(pattern, kind, s, repl=None):
            def _r(m):
                c[kind] += 1
                return repl(m) if repl else mark(kind)
            return pattern.sub(_r, s)

        for v in self.secrets:
            if v in text:
                c[K_KEY] += text.count(v)
                text = text.replace(v, mark(K_KEY))
        for p in _TOKEN_PATTERNS:
            text = sub(p, K_KEY, text)

        def _assign(m):
            val = m.group(3)
            if val.startswith(("os.", "process.", "$", "⟦", "env.", "config.", "self.", "settings.")):
                return m.group(0)
            if not (re.search(r"\d", val) or len(val) >= 20):
                return m.group(0)
            c[K_KEY] += 1
            return m.group(1) + m.group(2) + mark(K_KEY)
        text = _ASSIGN.sub(_assign, text)
        text = sub(_URL_CRED, K_KEY, text, lambda m: m.group(1) + mark(K_KEY) + "@")
        text = sub(_EMAIL, K_CONTACT, text)
        for p in _PHONES:
            text = sub(p, K_CONTACT, text)
        text = sub(_HOME, K_PATH, text, lambda m: m.group(1) + mark(K_PATH))
        text = sub(_HOME_DASH, K_PATH, text, lambda m: m.group(1) + mark(K_PATH))
        if self.user and len(self.user) >= 4 and self.user in text:
            c[K_PATH] += text.count(self.user)
            text = text.replace(self.user, mark(K_PATH))
        if self._name_re is not None:
            text = sub(self._name_re, K_NAME, text)
        return text, c


def strip_marks(text: str) -> str:
    """LLM에 줄 때는 표식을 짧은 말로 바꾼다."""
    return MARK_RE.sub("[가림]", text or "")
