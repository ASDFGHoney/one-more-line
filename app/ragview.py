"""필터된 RAG 하나(=AUTORAG_HOME 하나)를 읽는다. 두 서버가 함께 쓴다.

여기서 하는 검색은 `autorag lite retrieve`뿐이다(모델·도구 없음).
자식 프로세스에는 API 키를 넘기지 않고, 그 RAG의 홈만 가리킨다.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from functools import lru_cache
from pathlib import Path

from . import config, trace

_SAFE_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,120}$")
_TURN_IN_SECTION = re.compile(r"대화 (\d+)")
_FILE_HEAD = re.compile(r"^(# 문서 파일:.*|- (출처|형식|날짜):.*)$\n?", re.M)
SRC_NAMES = {"sessions": "세션", "github": "GitHub", "mail": "메일", "browser": "브라우저 기록", "files": "문서 파일"}


def rag_home(rag_id: str) -> Path:
    if not _SAFE_ID.match(rag_id or ""):
        raise ValueError("잘못된 RAG id")
    return config.RAGS_DIR / rag_id


def autorag_env(home: Path, config_path: Path | None = None) -> dict:
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR", "USER") if k in os.environ}
    env["PATH"] = env.get("PATH", "") + f":/opt/homebrew/bin:{Path.home()}/.local/bin:{Path.home()}/.cargo/bin"
    env["AUTORAG_HOME"] = str(home)
    env["AUTORAG_CONFIG"] = str(config_path or (home / "config.json"))
    return env


def _read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


@lru_cache(maxsize=64)
def _json_cached(path: str, mtime: float):
    return _read_json(Path(path))


def read_cached(path: Path, default=None):
    try:
        return _json_cached(str(path), path.stat().st_mtime) or default
    except OSError:
        return default


def meta(home: Path) -> dict:
    return read_cached(home / "meta.json", {}) or {}


def facts(home: Path) -> dict:
    return read_cached(home / "facts.json", {}) or {}


def scene_file(home: Path, sid: str) -> dict | None:
    if not _SAFE_ID.match(sid or ""):
        return None
    return read_cached(home / "scenes" / f"{sid}.json")


def clip(text: str, n: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[:n].rstrip() + "…"


ROLE_KO = {"user": "지원자", "assistant": "에이전트", "auto": "에이전트 간 메시지"}


_AUTO_TAGS = re.compile(r"</?pasted_content[^>]*>|</hc>|<hc from=\"([^\"]*)\"[^>]*>")


def clean_auto(text: str) -> str:
    """에이전트 간 메시지의 꼬리표(<hc from=…>, <pasted_content>)를 읽기 좋게 걷어낸다."""
    return re.sub(r"\s+\n", "\n", _AUTO_TAGS.sub(lambda m: f"[{m.group(1)}가 보냄] " if m.group(1) else " ", text or "")).strip()


def turn_text(t: dict) -> str:
    return clean_auto(t["text"]) if t["role"] == "auto" else t["text"]


def view_turn(t: dict, focus: bool, limit: int = 2500) -> dict:
    """화면용 턴. 자동 메시지는 에이전트 쪽으로 보이되 무엇인지 앞에 적는다."""
    text = clip(turn_text(t), limit)
    if t["role"] == "auto":
        return {"n": t["n"], "role": "assistant", "text": "(다른 에이전트가 보낸 메시지) " + text, "focus": focus}
    return {"n": t["n"], "role": t["role"], "text": text, "focus": focus}


def _scene_turns(sf: dict, turn: int) -> tuple[dict | None, list[dict], bool]:
    """turn이 속한 장면: 가까운 앞쪽의 지원자 발화 + 이어지는 답. (닻, 턴들, 닻이 지원자 발화인가)"""
    turns = sf.get("turns") or []
    if not turns:
        return None, [], False
    idx = next((i for i, t in enumerate(turns) if t["n"] >= turn), len(turns) - 1)
    u = idx
    while u > 0 and idx - u < 6 and turns[u]["role"] != "user":
        u -= 1
    if turns[u]["role"] != "user":
        u = idx                                   # 가까이에 지원자 발화가 없다 → 맞은 턴이 닻
    anchor = turns[u]
    out = [dict(anchor, focus=True)]
    for t in turns[u + 1: u + 3]:
        if t["role"] == "user":
            break
        out.append(dict(t, focus=False))
    hit = turns[idx]
    if hit["n"] not in [t["n"] for t in out]:
        out.append(dict(hit, focus=False))
    return anchor, out, anchor["role"] == "user"


def make_scene(home: Path, sid: str, turn: int, with_turns: bool = False) -> dict | None:
    sf = scene_file(home, sid)
    if not sf:
        return None
    anchor, turns, human = _scene_turns(sf, turn)
    if not anchor:
        return None
    scene = {
        "sid": sid, "source": "sessions", "kind": "scene", "grade": "C", "badge": config.GRADE_BADGES["C"],
        "verify_url": None, "title": sf.get("title", ""), "project": sf.get("project", ""),
        "agent_label": sf.get("agent_label", ""), "date": anchor.get("date") or sf.get("date", ""),
        "turn": anchor["n"], "speaker": ROLE_KO.get(anchor["role"], "에이전트"),
        "quote": ("" if human else f"({ROLE_KO.get(anchor['role'], '에이전트')}) ") + clip(turn_text(anchor), 220),
        "key": f"{sid}#{anchor['n']}", "_human": human,
    }
    if with_turns:
        scene["turns"] = [view_turn(t, t["focus"]) for t in turns]
    scene["_llm"] = "\n".join(f"{ROLE_KO.get(t['role'], '에이전트')}: " + clip(turn_text(t), 700) for t in turns[:3])
    return scene


def make_fact_scene(home: Path, stem: str, with_turns: bool = False) -> dict | None:
    f = facts(home).get(stem)
    if not f:
        return None
    grade = f.get("grade", "C")
    scene = {
        "sid": stem, "source": f["source"], "kind": "fact", "grade": grade,
        "badge": config.GRADE_BADGES.get(grade, grade), "verify_url": f.get("verify_url"),
        "title": f.get("title", ""), "project": f.get("group", ""),
        "agent_label": (f"문서 파일({f.get('kind', '')}) · {f.get('title', '')}" if f["source"] == "files"
                        else config.SOURCE_LABELS.get(f["source"], f["source"])), "date": f.get("date", ""),
        "turn": None, "quote": f.get("fact", ""), "key": f.get("id", stem),
    }
    if with_turns:
        scene["turns"] = []
    extra = f.get("detail") or ""
    scene["_llm"] = f"[{scene['agent_label']} 기록 · 신뢰도 {grade}] {f.get('fact', '')}" + (
        f"\n{clip(extra, 500)}" if extra else "")
    return scene


def context(home: Path, sid: str, turn: int, before: int = 2, after: int = 3) -> dict | None:
    sf = scene_file(home, sid)
    if not sf:
        return None
    turns = sf.get("turns") or []
    idx = next((i for i, t in enumerate(turns) if t["n"] >= turn), None)
    if idx is None:
        return None
    lo, hi = max(0, idx - before), min(len(turns), idx + after + 1)
    return {
        "title": sf.get("title", ""), "date": sf.get("date", ""),
        "turns": [view_turn(t, i == idx, 4000) for i, t in enumerate(turns[lo:hi], start=lo)],
    }


def clean_query(q: str) -> str:
    q = re.sub(r"\s+", " ", (q or "")).strip().lstrip("-").strip()
    return q[:300]


def lite_retrieve(home: Path, query: str, top_k: int = 6, with_turns: bool = False,
                  avoid: set[str] | None = None) -> list[dict]:
    """AutoRAG Lite 검색 → 장면/사실 목록(중복 제거)."""
    query = clean_query(query)
    if not query or not (home / "config.json").exists():
        return []
    t0 = time.time()
    try:
        p = subprocess.run(
            [config.AUTORAG_BIN, "lite", "retrieve", query, "--top-k", str(top_k * 2 + 4), "--json"],
            env=autorag_env(home), cwd=str(home), capture_output=True, text=True, timeout=40,
        )
        data = json.loads(p.stdout)
    except Exception:
        return []
    trace.autorag("검색", "autorag lite retrieve", f"조각 {len(data.get('results') or [])}개", time.time() - t0)
    docs = (home / "docs").resolve()
    out, seen = [], set(avoid or ())
    for rank, r in enumerate(data.get("results") or []):
        try:
            rel = Path(r.get("source", "")).resolve().relative_to(docs)
        except Exception:
            continue
        if len(rel.parts) != 2:
            continue
        kind, stem = rel.parts[0], Path(rel.parts[1]).stem
        md = r.get("metadata") or {}
        if kind == "sessions":
            m = _TURN_IN_SECTION.search(md.get("section") or "") or _TURN_IN_SECTION.search(r.get("content") or "")
            turn = int(m.group(1)) if m else 1
            scene = make_scene(home, stem, turn, with_turns)
        else:
            scene = make_fact_scene(home, stem, with_turns)
            if scene and kind == "files":                    # 문서 파일은 검색에 걸린 조각을 근거로 보여 준다
                part = _FILE_HEAD.sub("", r.get("content") or "").strip()
                if part:
                    scene["quote"] = clip(part, 700)
                    scene["_llm"] = (f"[문서 파일 · {scene['title']} · {scene['date']} · 신뢰도 C(자기 기록)] "
                                     + clip(part, 1500))
        if not scene or scene["key"] in seen:
            continue
        seen.add(scene["key"])
        scene["score"] = r.get("score")
        scene["_rank"] = rank + (0 if scene.get("_human") or scene["kind"] == "fact" else 3)
        out.append(scene)
    out.sort(key=lambda x: x["_rank"])
    return out[:top_k]


def public_scene(scene: dict) -> dict:
    """화면으로 내보낼 때 내부용 필드를 뗀다."""
    return {k: v for k, v in scene.items() if not k.startswith("_") and k != "score"}


def cross_note(scenes: list[dict]) -> str | None:
    kinds = []
    for s in scenes:
        if s["source"] not in kinds:
            kinds.append(s["source"])
    if len(kinds) < 2:
        return None
    return f"서로 다른 출처 {len(kinds)}종({', '.join(SRC_NAMES.get(k, k) for k in kinds)})이 같은 내용을 가리킵니다"
