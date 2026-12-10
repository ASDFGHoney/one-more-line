"""필터 규칙 저장과 필터된 RAG 만들기(지원자 앱 전용).

규칙에 걸린 기록만 → 가림 → `.md` 증거 폴더 → 별도 AUTORAG_HOME에서 AutoRAG Lite 색인.
원본(~/.wombat, ~/.autorag)은 읽기만 한다.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import catalog, config, llm, ragview, redact, sources, trace

RAGS_FILE = config.STATE_DIR / "rags.json"
_lock = threading.RLock()
PROGRESS: dict[str, dict] = {}

EMPTY_RULE = {"sources": ["sessions"], "projects": [], "agents": [], "date_from": "", "date_to": "", "axes": [],
              "excluded": [], "pinned": [], "excluded_scenes": [], "excluded_items": [], "files_on": []}


ALL_ID, PUBLIC_ID = "rag-all", "rag-public"      # 첫 구동에서 자동으로 만드는 두 RAG
ALL_SOURCES = ["sessions", "github", "mail", "browser", "files"]
PUBLIC_SOURCES = ["sessions", "github", "mail", "browser"]   # 문서 파일은 공개용에 기본으로 넣지 않는다
SPARSE_MAX_BYTES = 2 * 1024 * 1024               # 이보다 큰 문서 묶음은 희소 모델 없이 BM25로만 색인한다


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def load_rags() -> dict[str, dict]:
    try:
        return json.loads(RAGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_rags(rags: dict) -> None:
    tmp = RAGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(rags, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(RAGS_FILE)


def norm_rule(rule: dict | None) -> dict:
    out = dict(EMPTY_RULE)
    for k, v in (rule or {}).items():
        out[k] = v
    for k in ("sources", "projects", "agents", "axes", "excluded", "pinned", "excluded_scenes", "excluded_items", "files_on"):
        if not isinstance(out.get(k), list):
            out[k] = []
    if not out["sources"]:
        out["sources"] = ["sessions"]
    return out


def upsert_rag(rag_id: str | None, name: str, rule: dict) -> dict:
    with _lock:
        rags = load_rags()
        if rag_id and rag_id in rags:
            rag = rags[rag_id]
        else:
            rag_id = "rag-" + uuid.uuid4().hex[:8]
            rag = {"id": rag_id, "status": "draft", "stats": None, "built_at": None}
        rag["name"] = (name or "").strip()[:40] or "이름 없는 RAG"
        rag["rule"] = norm_rule(rule)
        rags[rag_id] = rag
        save_rags(rags)
        return rag


def get_rag(rag_id: str) -> dict | None:
    return load_rags().get(rag_id)


def set_rag(rag_id: str, **fields) -> dict:
    with _lock:
        rags = load_rags()
        rags[rag_id].update(fields)
        save_rags(rags)
        return rags[rag_id]


_recovered = False


def _recover_interrupted() -> None:
    """서버가 RAG를 만드는 도중에 내려갔다가 다시 뜬 경우를 바로잡는다(프로세스마다 한 번).
    'building'으로 저장돼 있는데 실제로 돌고 있지 않은 RAG를 다시 만들고, 처음 실행 때 뒤따라 만들 예정이던
    기본 RAG가 한 번도 만들어지지 않았으면 이어서 만든다."""
    global _recovered
    with _lock:
        if _recovered:
            return
        _recovered = True
        rags = load_rags()
        stale = [i for i, r in rags.items()
                 if r.get("status") == "building" and PROGRESS.get(i, {}).get("status") != "building"]
        if not stale:
            return
        pending = [i for i in (ALL_ID, PUBLIC_ID) if i in rags and i not in stale
                   and rags[i].get("status") == "draft" and not rags[i].get("built_at")]
        todo = sorted(stale + pending, key=lambda i: (i != ALL_ID, i != PUBLIC_ID))    # 내 기록 전체 → 공개용 기본 → 나머지
        for i in todo:
            _progress(i, status="building", step="기다리는 중", progress=0.0, message="차례를 기다리는 중", error=None)

    def run():
        for i in todo:
            build(i)

    threading.Thread(target=run, daemon=True).start()


def ensure_defaults() -> None:
    """기본 RAG 두 개의 규칙을 마련한다(이미 있으면 그대로 둔다).
    - 내 기록 전체: 이 맥의 세션 전부 + 모든 출처. 지원자 앱 안에서만 쓰고 공개할 수 없다.
    - 공개용 기본: 모든 프로젝트. 프로젝트가 아닌 폴더(홈 폴더·봇 대화·개인 메모)는 꺼 둔다."""
    _recover_interrupted()
    with _lock:
        rags = load_rags()
        if ALL_ID in rags and PUBLIC_ID in rags:
            mine = rags[ALL_ID].setdefault("rule", {}).setdefault("sources", [])
            if "files" not in mine:                          # 문서 파일 출처가 생기기 전에 만든 규칙
                mine.append("files")
                save_rags(rags)
            return
        base = {"status": "draft", "stats": None, "built_at": None}
        if ALL_ID not in rags:
            rags = {ALL_ID: {"id": ALL_ID, **base, "name": "내 기록 전체", "private": True,
                             "rule": norm_rule({"all": True, "sources": ALL_SOURCES})}, **rags}
        if PUBLIC_ID not in rags:
            projects = [p["name"] for p in catalog.overview()["projects"] if not p["personal"]]
            rags[PUBLIC_ID] = {"id": PUBLIC_ID, **base, "name": "공개용 기본",
                               "rule": norm_rule({"sources": PUBLIC_SOURCES, "projects": projects})}
        save_rags(rags)


def start_defaults() -> None:
    """내 기록 전체 → 공개용 기본 순서로, 아직 만들지 않은 것만 뒤에서 만든다."""
    ensure_defaults()
    todo = [i for i in (ALL_ID, PUBLIC_ID) if (get_rag(i) or {}).get("status") != "built"
            and PROGRESS.get(i, {}).get("status") != "building"]
    if not todo:
        return
    for i in todo:
        _progress(i, status="building", step="기다리는 중", progress=0.0, message="차례를 기다리는 중", error=None)

    def run():
        for i in todo:
            build(i)

    threading.Thread(target=run, daemon=True).start()


# ---------- 다른 출처의 사실 카드 ----------

def facts_for(rule: dict, source: str) -> tuple[list[dict], int]:
    """(사실 목록[public 표시 포함], 공개 수)"""
    rule = norm_rule(rule)
    excluded = set(rule["excluded_items"])
    on = source in rule["sources"]
    files_on = None if (source != "files" or rule.get("all")) else set(rule["files_on"])   # 문서 파일은 켠 것만
    items = []
    for f in sources.load_facts(source):
        grade = f.get("grade", "C")
        items.append({
            "id": f["id"], "source": source, "date": f.get("date", ""), "title": f.get("title", ""),
            "fact": f.get("fact", ""), "grade": grade, "badge": config.GRADE_BADGES.get(grade, grade),
            "verify_url": f.get("verify_url"),
            "public": on and f["id"] not in excluded and (files_on is None or f["id"] in files_on),
            "group": f.get("group", "") if source == "files" else "",
        })
    items.sort(key=lambda x: x["date"], reverse=True)
    return items, sum(1 for i in items if i["public"])


# ---------- 가림 미리보기 ----------

def scene_starts(turns: list[dict]) -> list[int]:
    return [t["n"] for t in turns if t["role"] == "user"]


def preview(key: str, turn: int | None, rag: dict | None) -> dict | None:
    s = catalog.sessions().get(key)
    if not s:
        return None
    turns = catalog.get_turns(key)
    if not turns:
        return None
    starts = scene_starts(turns) or [turns[0]["n"]]
    if turn is None:
        turn = starts[0]
    cur = max([n for n in starts if n <= turn], default=starts[0])
    i = starts.index(cur)
    names = (ragview.meta(ragview.rag_home(rag["id"])).get("names") or []) if rag else []
    red = redact.Redactor(names)
    total: Counter = Counter()
    out = []
    block = [t for t in turns if t["n"] >= cur][:3]
    for j, t in enumerate(block):
        if j > 0 and t["role"] == "user":
            break
        text, c = red.redact(t["text"])
        total += c
        out.append(ragview.view_turn({"n": t["n"], "role": t["role"], "text": text}, j == 0, 6000))
    excluded = any(e.get("key") == key and e.get("turn") == cur
                   for e in (rag or {}).get("rule", {}).get("excluded_scenes", []))
    return {
        "key": key, "title": s["title"], "date": s["date"], "turn": cur, "turn_count": s["turns"],
        "prev_turn": starts[i - 1] if i > 0 else None,
        "next_turn": starts[i + 1] if i + 1 < len(starts) else None,
        "excluded": excluded, "turns": out,
        "redactions": [{"kind": k, "count": n} for k, n in total.items()],
    }


# ---------- 만들기 ----------

def _slug(text: str) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:60] or "item"
    return f"{base}-{hashlib.sha1(text.encode()).hexdigest()[:8]}"


def _run_autorag(home: Path, args: list[str], timeout: int = 1200, note: str = "") -> tuple[int, str]:
    t0 = time.time()
    p = subprocess.run([config.AUTORAG_BIN, *args], env=ragview.autorag_env(home), cwd=str(home),
                       capture_output=True, text=True, timeout=timeout)
    trace.autorag("색인", "autorag " + " ".join(args[:2]), note, time.time() - t0)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _patch_sparse_cpu(home: Path) -> bool:
    """이 맥에서는 KURE 희소 모델의 Neural Engine 실행이 자체 시험에 떨어진다. 새 색인마다 CPU로 돌린다."""
    changed = False
    for toml in (home / "docs").glob(".autorag/minsync/**/config.toml"):
        s = toml.read_text(encoding="utf-8")
        m = re.search(r"^\[sparse\]\n", s, re.M)
        if not m:
            continue
        section = s[m.end():].split("\n[", 1)[0]
        if re.search(r"^device\s*=", section, re.M):
            continue
        toml.write_text(s[:m.end()] + 'device = "cpu"\n' + s[m.end():], encoding="utf-8")
        changed = True
    return changed


def _minsync_ok(out: str) -> bool:
    try:
        data = json.loads(out[out.index("{"):out.rindex("}") + 1])
        return bool((data.get("minsync") or {}).get("ok"))
    except Exception:
        return '"ok": true' in out.split('"minsync"')[-1][:200]


def _detect_names(texts: list[str]) -> list[str]:
    """"○○님/씨" 후보를 모아 qwen3.8-flash에게 사람 이름만 고르게 한다(만들 때 한 번)."""
    own = redact.own_names()
    cands: Counter = Counter()
    for t in texts:
        for w in redact.name_candidates(t, own):
            cands[w] += 1
    if not cands:
        return []
    words = [w for w, _ in cands.most_common(150)]
    try:
        trace.label("타인 이름 고르기")
        res = llm.chat_json(
            config.MODEL_JUDGE,
            "너는 개인정보 가림 도구다. 주어진 한국어 낱말 목록에서 '실제 사람의 이름(성명 또는 이름)'으로 보이는 것만 고른다. "
            "직함·역할·일반 명사·서비스 이름·AI 비서 별명은 고르지 않는다. JSON {\"names\": [..]} 로만 답한다.",
            "낱말 목록(뒤에 '님'이나 '씨'가 붙어 쓰였다):\n" + ", ".join(words),
            max_tokens=600,
        )
        names = [n for n in (res or {}).get("names", []) if isinstance(n, str) and n in cands]
    except Exception:
        names = []
    return [n for n in names if n not in own]


def _write_session(home: Path, s: dict, turns: list[dict], red: redact.Redactor, skip: set[int],
                   total: Counter) -> int:
    title, c = red.redact(s["title"])
    total += c
    lines = [f"# 세션: {title}", f"- 출처: 코딩 에이전트 세션 ({s['agent_label']})",
             f"- 프로젝트: {s['project']}", f"- 날짜: {s['date']}", ""]
    kept = []
    dropping = False
    for t in turns:
        if t["role"] == "user":
            dropping = t["n"] in skip
        if dropping:
            continue
        cap = {"user": 6000, "assistant": 3500}.get(t["role"], 1500)
        text, c = red.redact(t["text"][:cap])
        total += c
        if not text.strip():
            continue
        who = {"user": "지원자", "assistant": "에이전트"}.get(t["role"], "에이전트 간 메시지")
        lines += [f"## 대화 {t['n']} | {who} | {t['date'] or s['date']}", "", text.strip(), ""]
        kept.append({"n": t["n"], "role": t["role"], "date": t["date"] or s["date"], "text": text.strip()})
    if not kept:
        return 0
    (home / "docs" / "sessions" / f"{s['sid']}.md").write_text("\n".join(lines), encoding="utf-8")
    (home / "scenes" / f"{s['sid']}.json").write_text(json.dumps({
        "sid": s["sid"], "title": title, "project": s["project"], "agent_label": s["agent_label"],
        "date": s["date"], "turns": kept}, ensure_ascii=False), encoding="utf-8")
    return len(kept)


def _progress(rag_id: str, **kw):
    PROGRESS.setdefault(rag_id, {}).update(kw)


def build(rag_id: str) -> None:
    """백그라운드 스레드에서 돈다."""
    try:
        _build(rag_id)
    except Exception as e:  # noqa: BLE001
        _progress(rag_id, status="error", error=str(e)[:500], message="만들기에 실패했습니다")
        set_rag(rag_id, status="error")


def _build(rag_id: str) -> None:
    rag = get_rag(rag_id)
    rule = norm_rule(rag["rule"])
    set_rag(rag_id, status="building")
    tr = trace.begin()                                       # 실제로 부른 것만 쌓인다(화면에 그대로 보인다)
    _progress(rag_id, status="building", step="세션 고르기", progress=0.02, message="규칙에 걸린 기록을 고르는 중", error=None,
              trace=tr, command="wombat 카탈로그(세션 미러)에서 세션 고르기")
    t0 = time.time()
    public, _ = catalog.select(rule)
    trace.add("wombat", f"세션 wombat 카탈로그(읽기 전용) · 세션 {len(public):,}개 · {time.time() - t0:.1f}초")
    skip_by_key: dict[str, set[int]] = {}
    for e in rule["excluded_scenes"]:
        skip_by_key.setdefault(e.get("key"), set()).add(e.get("turn"))

    home = ragview.rag_home(rag_id)
    if home.exists():
        shutil.rmtree(home)
    for d in ("docs/sessions", "scenes"):
        (home / d).mkdir(parents=True)
    home.chmod(0o700)

    # 1) 가림 준비: 타인 이름 후보
    _progress(rag_id, step="가림", progress=0.05, message="타인 이름 후보를 찾는 중",
              command=f"{trace.llm_name(config.MODEL_JUDGE)} · {config.MODEL_JUDGE} 타인 이름 고르기")
    all_turns: dict[str, list[dict]] = {}
    for s in public:
        all_turns[s["key"]] = catalog.get_turns(s["key"])
    names = _detect_names([t["text"] for ts in all_turns.values() for t in ts])
    red = redact.Redactor(names)
    total: Counter = Counter()

    # 2) 세션 → 가린 .md
    _progress(rag_id, command="가림(키·토큰, 연락처, 경로, 타인 이름) → .md 증거 폴더")
    n_turns, kept_sessions = 0, []
    for i, s in enumerate(public):
        k = _write_session(home, s, all_turns[s["key"]], red, skip_by_key.get(s["key"], set()), total)
        if k:
            n_turns += k
            kept_sessions.append(s)
        if i % 5 == 0:
            _progress(rag_id, progress=0.05 + 0.25 * (i + 1) / max(1, len(public)),
                      message=f"세션 {i + 1}/{len(public)}개를 가려서 내보내는 중")

    # 3) 다른 출처의 사실 카드(메일·브라우저는 사실 문장과 배지만 나간다)
    facts_out, by_source = {}, {"sessions": len(kept_sessions)}
    for src in ("github", "mail", "browser"):
        if src not in rule["sources"]:
            continue
        items, _ = facts_for(rule, src)
        raw = {f["id"]: f for f in sources.load_facts(src)}
        (home / "docs" / src).mkdir(parents=True, exist_ok=True)
        n = 0
        for it in items:
            if not it["public"]:
                continue
            f = raw[it["id"]]
            title, c1 = red.redact(f.get("title", ""))
            fact, c2 = red.redact(f.get("fact", ""))
            detail, c3 = red.redact(f.get("detail", "") if src == "github" else "")
            total += c1 + c2 + c3
            stem = _slug(f["id"])
            body = [f"# {title}", f"- 출처: {config.SOURCE_LABELS[src]}", f"- 날짜: {f.get('date', '')}",
                    f"- 신뢰도: {config.GRADE_BADGES.get(f.get('grade', 'C'))}", "", fact, ""]
            if f.get("topics"):
                body += ["주제: " + ", ".join(map(str, f["topics"][:8])), ""]
            if detail:
                body += [detail[:1500], ""]
            (home / "docs" / src / f"{stem}.md").write_text("\n".join(body), encoding="utf-8")
            facts_out[stem] = {"id": f["id"], "source": src, "date": f.get("date", ""), "title": title,
                               "fact": fact, "detail": detail[:1500], "grade": f.get("grade", "C"),
                               "verify_url": f.get("verify_url") if src == "github" else None,
                               "group": f.get("group", ""), "topics": f.get("topics", [])}
            n += 1
        by_source[src] = n
    # 3-2) 문서 파일: AutoRAG 파서가 읽은 글을 가려서 넣는다(공개용은 지원자가 켠 파일만)
    if "files" in rule["sources"]:
        from .sources import files as files_src
        _progress(rag_id, command="AutoRAG Agent · autorag lite refresh --method parsed (문서 폴더)")
        files_src.wait(lambda m: _progress(rag_id, step="문서 읽기", message=m))
        on_ids = {it["id"] for it in facts_for(rule, "files")[0] if it["public"]}
        (home / "docs" / "files").mkdir(parents=True, exist_ok=True)
        n = 0
        todo = [f for f in files_src.entries() if f["id"] in on_ids]
        for i, f in enumerate(todo):
            text, c1 = red.redact(files_src.read_text(f))
            name, c2 = red.redact(f["name"])
            total += c1 + c2
            if not text.strip():
                continue
            stem = _slug(f["id"])
            (home / "docs" / "files" / f"{stem}.md").write_text("\n".join(
                [f"# 문서 파일: {name}", f"- 출처: 문서 파일", f"- 형식: {f['kind']}", f"- 날짜: {f['date']}", "", text, ""]),
                encoding="utf-8")
            facts_out[stem] = {"id": f["id"], "source": "files", "date": f["date"], "title": name,
                               "fact": ragview.clip(" ".join(text.split()), 300), "detail": "", "grade": "C",
                               "verify_url": None, "group": f["kind"], "kind": f["kind"], "topics": []}
            n += 1
            if i % 10 == 0:
                _progress(rag_id, step="문서 파일", message=f"문서 파일 {i + 1}/{len(todo)}개를 가려서 넣는 중")
        by_source["files"] = n
        secs = (files_src.status().get("parse") or {}).get("seconds")
        trace.add("AutoRAG", "문서 파일 AutoRAG Agent · autorag lite refresh --method parsed · "
                             f"PDF·엑셀·글 파일 {n}개" + (f" · 읽는 데 {secs:.0f}초(앞서 한 번)" if secs else ""))
    (home / "facts.json").write_text(json.dumps(facts_out, ensure_ascii=False), encoding="utf-8")

    dates = [s["date"] for s in kept_sessions if s["date"]]
    stats = {
        "sessions": len(kept_sessions), "projects": len({s["project"] for s in kept_sessions}), "turns": n_turns,
        "date_from": min(dates) if dates else "", "date_to": max(dates) if dates else "",
        "redactions": {k: total.get(k, 0) for k in (redact.K_KEY, redact.K_CONTACT, redact.K_PATH, redact.K_NAME)},
        "by_source": by_source,
    }
    (home / "meta.json").write_text(json.dumps({
        "id": rag_id, "name": rag["name"], "stats": stats, "names": names, "built_at": _now(),
        "sessions": [{"sid": s["sid"], "title": red.redact(s["title"])[0], "project": s["project"],
                      "agent_label": s["agent_label"], "date": s["date"]} for s in kept_sessions],
    }, ensure_ascii=False), encoding="utf-8")

    # 4) 별도 AUTORAG_HOME에서 Lite 색인. 모델 설정은 넣지 않는다.
    _progress(rag_id, step="색인", progress=0.35, message="AutoRAG Lite 색인을 준비하는 중",
              command="AutoRAG Agent · autorag lite init --search-paths <가린 증거 폴더>")
    docs = home / "docs"
    code, out = _run_autorag(home, ["lite", "init", "--search-paths", str(docs), "--workspace", str(docs),
                                    "--memory-path", str(home / "memory.json"), "--force"], timeout=120)
    cfg_path = home / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    size = sum(f.stat().st_size for f in docs.rglob("*.md"))
    sparse = size <= SPARSE_MAX_BYTES
    # 희소 모델(KURE)은 CPU에서 MB당 4분쯤 걸린다. 작은 묶음은 희소 + BM25, 큰 묶음은 BM25만 쓴다.
    cfg["minSync"] = {"enabled": True, "autoInstall": True, "embedder": {"id": "none"}}
    if not sparse:
        cfg["minSync"]["sparse"] = {"id": "none"}
    cfg["queryDecomposition"] = False
    cfg["dupey"] = {"enabled": False}
    cfg["excludeExactDuplicates"] = False
    cfg.pop("jev", None)
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    cfg_path.chmod(0o600)

    _progress(rag_id, progress=0.4, message=f"문서 {size / 1048576:.1f}MB를 색인하는 중"
                                            + ("(희소 모델 + BM25)" if sparse else "(BM25)"),
              command="AutoRAG Agent · autorag lite refresh --json")
    note = f"문서 {size / 1048576:.1f}MB · " + ("희소 모델 + BM25" if sparse else "BM25")
    code, out = _run_autorag(home, ["lite", "refresh", "--json"], timeout=3000, note=note)
    if sparse and _patch_sparse_cpu(home):
        _progress(rag_id, progress=0.45, message="희소 모델을 CPU로 바꿔 다시 색인하는 중")
        code, out = _run_autorag(home, ["lite", "refresh", "--json"], timeout=3000, note=note + " · 희소 모델 CPU")
    if not _minsync_ok(out):
        tail = redact.Redactor().redact(out[-600:])[0]
        raise RuntimeError("AutoRAG 색인 실패: " + tail)

    # 5) 검색 확인
    _progress(rag_id, step="검색 확인", progress=0.85, message="Lite 검색이 되는지 확인하는 중",
              command="AutoRAG Agent · autorag lite retrieve (검색 확인)")
    probe = ragview.lite_retrieve(home, "테스트 실행 결과 확인", top_k=3)
    if not probe and stats["sessions"]:
        raise RuntimeError("색인은 끝났지만 Lite 검색 결과가 비었습니다")

    stats["index"] = "희소 모델 + BM25" if sparse else "BM25"
    stats["docs_mb"] = round(size / 1048576, 1)
    set_rag(rag_id, status="built", stats=stats, built_at=_now())
    _progress(rag_id, status="built", step="강점 장면 찾기", progress=0.9, message="축별 강점 장면과 추천 질문을 준비하는 중",
              command=f"{trace.llm_name(config.MODEL_JUDGE)} · {config.MODEL_JUDGE} 강점 분류 · {config.MODEL_WRITE} 추천 질문 · {config.MODEL_ANSWER} 검증")
    try:
        from . import strengths
        strengths.prepare(home)
    except Exception:
        pass
    _progress(rag_id, status="built", step="완료", progress=1.0, command="",
              message=f"세션 {stats['sessions']}개 · 다른 출처 {sum(v for k, v in by_source.items() if k != 'sessions')}건")


def start_build(rag_id: str) -> None:
    cur = PROGRESS.get(rag_id, {})
    if cur.get("status") == "building":
        return
    _progress(rag_id, status="building", step="세션 고르기", progress=0.0, message="시작", error=None)
    threading.Thread(target=build, args=(rag_id,), daemon=True).start()


def status(rag_id: str) -> dict:
    rag = get_rag(rag_id) or {}
    p = PROGRESS.get(rag_id)
    if not p:
        st = rag.get("status", "draft")
        if st == "building":  # 서버가 다시 떠서 진행 상태가 사라진 경우
            st = "built" if (ragview.rag_home(rag_id) / "meta.json").exists() and rag.get("stats") else "draft"
            set_rag(rag_id, status=st)
        p = {"status": st, "step": "완료" if st == "built" else "", "progress": 1.0 if st == "built" else 0.0,
             "message": "", "error": None}
    return {**p, "rag": get_rag(rag_id)}
