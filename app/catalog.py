"""wombat 카탈로그 읽기(읽기 전용). 지원자 앱만 쓴다. 채용 담당자 서버는 이 모듈을 불러오지 않는다."""
from __future__ import annotations

import re
import json
import sqlite3
from pathlib import Path
import threading
from datetime import datetime, timezone

from . import config
from .axes import AXIS_PATTERNS

_GENERIC_DIRS = {"agent", "src", "app", "server", "web", "backend", "frontend", "client", "api", "packages"}
_lock = threading.Lock()
_cache: dict = {"mtime": None, "sessions": None, "axes": None}

_PASTED = re.compile(r"<pasted_content[^>]*>.*?</pasted_content[^>]*>", re.S)
_AUTO_PREFIX = ("<hc from=", "(감시 스크립트 자동 메시지)", "This session is being continued", "<task-notification",
                "[SYSTEM NOTIFICATION", "<system-reminder", "<command-name>", "<local-command")


# 사람이 직접 치지 않은 턴의 머리말: 도구가 끼워 넣은 알림, 다른 에이전트가 보낸 지시문, 자동 실행 문구.
_AUTO_MORE = ("You are ", "Name this chat", "Generate a short git branch name", "Look around: find what is waiting",
              "Continue where you left off", "Continue work from the prior", "──── From:", "사용자 답변(", "사용자가 ",
              "사용자의 ", "최신 사용자 요청", "긴급 모델 전환", "너는 ", "[SYSTEM NOTIFICATION", "Caveat: The messages below")
_TAG_START = re.compile(r"^<[A-Za-z][\w-]*[\s>]")
_NOTE_HEAD = re.compile(r"^\[(Orca\b|Your |SYSTEM|Request interrupted|Since your last message)")


_MARK = re.compile(r"^(>>>|<<<|─{8,}.*|\[(Orca\b|Your |Reply|Payload|To give|This worker|Agent mail|SYSTEM|Since your last message)[^\n]*)$", re.M)
_TOOL_LINE = re.compile(r"\s*(If your owner's message answers|Treat any idle-work|Quote each value|When done, end with|Check with `orca)")
_TOOL_WORDS = re.compile(r"ORCA_CLI_COMMAND|NO_REPLY|orca orchestration|`orca ")


def _strip_notes(t: str) -> str:
    """도구가 끼워 넣은 알림·자료 덩어리([Orca: …], <<< … >>>, 에이전트 우편) 뒤에 남는, 사람이 친 말만 돌려준다.
    남는 말이 없거나 그것도 도구의 안내문이면 빈 문자열."""
    last = None
    for m in _MARK.finditer(t):
        last = m
    rest = t[last.end():] if last else t
    rest = "\n".join(ln for ln in rest.splitlines() if not _TOOL_LINE.match(ln)).strip()
    return "" if _TOOL_WORDS.search(rest) else rest


def classify_user(text: str) -> tuple[str, str]:
    """wombat의 user 턴이 지원자가 직접 한 말인지, 다른 에이전트·도구가 보낸 자동 메시지인지 가른다.
    도구 알림 뒤에 사람이 쓴 말이 이어지면 그 말만 남긴다."""
    t = (text or "").lstrip()
    if t.startswith(_AUTO_PREFIX):
        return "auto", text
    if t.startswith("["):
        t = _strip_notes(t)
        if len(t) < 2:
            return "auto", text
    if "<pasted_content" in t:
        rest = _PASTED.sub(" ", t)
        rest = re.sub(r"<pasted_content[^>]*>.*", " ", rest, flags=re.S).strip()
        if len(rest) >= 4:
            return "user", rest + "\n(붙여 넣은 내용은 줄였습니다)"
        return "auto", text
    if t.startswith(_AUTO_PREFIX) or t.startswith(_AUTO_MORE) or _TAG_START.match(t):
        return "auto", text
    return "user", t


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{config.WOMBAT_CATALOG}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def project_of(cwd: str | None) -> str:
    if not cwd:
        return "(폴더 없음)"
    parts = [p for p in cwd.rstrip("/").split("/") if p]
    if not parts:
        return "/"
    name = parts[-1]
    if name in _GENERIC_DIRS and len(parts) >= 2:
        name = parts[-2]
    if len(parts) == 2 and parts[0] in ("Users", "home"):
        return "~ (홈 폴더)"
    return name


def personal_dirs() -> list[tuple[str, bool]]:
    """프로젝트가 아닌 폴더 목록. 설정 파일(state/settings.json)의 personal_dirs에 적는다.
    "~/notes" 는 그 폴더에서 바로 연 세션만, "~/notes/**" 는 그 아래 전부를 뜻한다."""
    try:
        extra = json.loads((config.STATE_DIR / "settings.json").read_text(encoding="utf-8")).get("personal_dirs") or []
    except Exception:
        extra = []
    out = []
    for d in extra:
        if isinstance(d, str) and d.strip():
            deep = d.endswith("/**")
            out.append((str(Path(d[:-3] if deep else d).expanduser()).rstrip("/"), deep))
    return out


def is_personal(cwd: str | None, dirs: list[tuple[str, bool]] | None = None) -> bool:
    """프로젝트 폴더가 아닌 곳에서 연 세션인가(홈 폴더, 도구의 숨김 폴더, 설정에 적은 개인 폴더).
    이런 세션은 내 기록 전체에는 들어가지만 공개용 기본값에서는 꺼 둔다."""
    if not cwd:
        return True
    home, c = str(Path.home()), cwd.rstrip("/")
    if c == home or (c.startswith(home + "/.") and "/worktrees/" not in c):   # 도구의 숨김 폴더(작업 트리는 프로젝트)
        return True
    for d, deep in (personal_dirs() if dirs is None else dirs):
        if c == d or (deep and c.startswith(d + "/")):
            return True
    return False


def local_date(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d")
    except Exception:
        return iso[:10]


def _load():
    try:
        mtime = config.WOMBAT_CATALOG.stat().st_mtime
    except OSError:                                          # 아직 모은 세션이 없다 → 빈 목록으로 연다
        with _lock:
            _cache.update(mtime=None, sessions={}, axes={})
        return
    with _lock:
        if _cache["mtime"] == mtime and _cache["sessions"] is not None:
            return
        con = _conn()
        try:
            rows = con.execute(
                "select catalog_key, agent, session_id, cwd, title, started_at, ended_at, turn_count from sessions"
            ).fetchall()
            sessions = {}
            pdirs = personal_dirs()
            for r in rows:
                sessions[r["catalog_key"]] = {
                    "key": r["catalog_key"],
                    "agent": r["agent"],
                    "agent_label": config.AGENT_LABELS.get(r["agent"], r["agent"]),
                    "session_id": r["session_id"],
                    "sid": f'{r["agent"]}__{r["session_id"]}',
                    "cwd": r["cwd"] or "",
                    "project": project_of(r["cwd"]),
                    "personal": is_personal(r["cwd"], pdirs),
                    "title": (r["title"] or "").strip() or "(제목 없음)",
                    "date": local_date(r["started_at"]),
                    "turns": r["turn_count"],
                }
            # 강점 축 추정: 지원자 발화의 낱말로만 센다(모델 호출 없음).
            counts: dict[str, dict[str, int]] = {}
            for r in con.execute("select catalog_key, text from turns where role='user'"):
                role, text = classify_user(r["text"])
                if role != "user":
                    continue
                text = text[:3000]
                d = counts.setdefault(r["catalog_key"], {})
                for axis, pat in AXIS_PATTERNS.items():
                    if pat.search(text):
                        d[axis] = d.get(axis, 0) + 1
            axes = {}
            for key, d in counts.items():
                top = sorted(((n, a) for a, n in d.items() if n >= 1), reverse=True)[:2]
                axes[key] = [a for _, a in top]
        finally:
            con.close()
        _cache.update(mtime=mtime, sessions=sessions, axes=axes)


def sessions() -> dict[str, dict]:
    _load()
    return _cache["sessions"]


def axes_of(key: str) -> list[str]:
    _load()
    return _cache["axes"].get(key, [])


def get_turns(key: str) -> list[dict]:
    con = _conn()
    try:
        rows = con.execute(
            "select turn_index, role, timestamp, text from turns where catalog_key=? order by turn_index", (key,)
        ).fetchall()
    finally:
        con.close()
    out = []
    for r in rows:
        role, text = ("assistant", r["text"] or "")
        if r["role"] == "user":
            role, text = classify_user(r["text"] or "")
        out.append({"n": r["turn_index"], "role": role, "date": local_date(r["timestamp"]), "text": text})
    return out


def search_keys(q: str) -> set[str]:
    """제목이나 대화 내용에 검색어가 있는 세션 키."""
    q = q.strip()
    if not q:
        return set()
    like = f"%{q}%"
    con = _conn()
    try:
        keys = {r[0] for r in con.execute("select distinct catalog_key from turns where text like ? limit 3000", (like,))}
        keys |= {r[0] for r in con.execute("select catalog_key from sessions where title like ?", (like,))}
    finally:
        con.close()
    return keys


def select(rule: dict) -> tuple[list[dict], list[dict]]:
    """규칙에 걸린 세션. (공개되는 것, 표에 보일 전체[공개 + 직접 제외])"""
    all_s = sessions()
    sources = rule.get("sources") or ["sessions"]
    if "sessions" not in sources:
        return [], []
    projects = set(rule.get("projects") or [])
    agents = set(rule.get("agents") or [])
    axes = set(rule.get("axes") or [])
    d_from, d_to = rule.get("date_from") or "", rule.get("date_to") or ""
    excluded = set(rule.get("excluded") or [])
    pinned = set(rule.get("pinned") or [])
    shown = []
    for s in all_s.values():
        if s["key"] in pinned:
            reason = "pinned"
        else:
            if not rule.get("all") and (not projects or s["project"] not in projects):
                continue
            if agents and s["agent"] not in agents:
                continue
            if d_from and s["date"] and s["date"] < d_from:
                continue
            if d_to and s["date"] and s["date"] > d_to:
                continue
            if axes and not (axes & set(axes_of(s["key"]))):
                continue
            reason = "rule"
        row = dict(s)
        row["axes"] = axes_of(s["key"])
        if s["key"] in excluded:
            row["public"], row["reason"] = False, "excluded"
        else:
            row["public"], row["reason"] = True, reason
        shown.append(row)
    shown.sort(key=lambda r: (r["date"], r["key"]), reverse=True)
    return [r for r in shown if r["public"]], shown


def overview() -> dict:
    all_s = sessions()
    proj: dict[str, int] = {}
    agents: dict[str, int] = {}
    dates = [s["date"] for s in all_s.values() if s["date"]]
    personal: set[str] = set()
    for s in all_s.values():
        if s["personal"]:
            personal.add(s["project"])
        proj[s["project"]] = proj.get(s["project"], 0) + 1
        agents[s["agent"]] = agents.get(s["agent"], 0) + 1
    return {
        "total": {"sessions": len(all_s), "date_from": min(dates) if dates else "",
                  "date_to": max(dates) if dates else "", "agents": len(agents)},
        # personal = 프로젝트 폴더가 아닌 곳(홈 폴더·봇 대화·개인 메모). 공개용 기본값에서 꺼 둔다.
        "projects": [{"name": n, "count": c, "personal": n in personal}
                     for n, c in sorted(proj.items(), key=lambda x: -x[1])],
        "agents": [{"id": a, "label": config.AGENT_LABELS.get(a, a), "count": c}
                   for a, c in sorted(agents.items(), key=lambda x: -x[1])],
    }
