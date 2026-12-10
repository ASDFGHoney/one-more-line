"""세션 말고 다른 출처(GitHub·메일·브라우저·문서 파일). 출처마다 '사실 카드'를 만든다.

모듈 계약: SOURCE_ID, status(), collect(), load_facts(), autorag_datasource()
"""
from __future__ import annotations

import importlib

from .. import config

OTHER = ("github", "mail", "browser", "files")
GRADE = {"sessions": "C", "github": "A", "mail": "A", "browser": "C", "files": "C"}


def _mod(source: str):
    if source not in OTHER:
        return None
    try:
        return importlib.import_module(f"app.sources.{source}")
    except Exception:
        return None


def load_facts(source: str) -> list[dict]:
    m = _mod(source)
    if not m:
        return []
    try:
        return [f for f in m.load_facts() if f.get("id") and f.get("fact")]
    except Exception:
        return []


def status(source: str) -> dict:
    m = _mod(source)
    base = {"id": source, "label": config.SOURCE_LABELS[source], "grade": GRADE[source],
            "badge": config.GRADE_BADGES[GRADE[source]]}
    if not m:
        return {**base, "connected": False, "count": 0, "detail": "연결 모듈이 아직 없습니다"}
    try:
        st = m.status()
        return {**base, "connected": bool(st.get("connected")), "count": int(st.get("count") or 0),
                "detail": str(st.get("detail") or "")}
    except Exception as e:  # noqa: BLE001
        return {**base, "connected": False, "count": 0, "detail": f"상태를 읽지 못했습니다: {type(e).__name__}"}


def collect(source: str) -> dict:
    m = _mod(source)
    if m:
        try:
            m.collect()
        except Exception:
            pass
    return status(source)
