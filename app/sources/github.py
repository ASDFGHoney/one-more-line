"""GitHub 공개 활동을 사실 카드(신뢰 등급 A)로 만든다.

- `gh` CLI(로그인된 계정)로 본인이 쓴 공개 PR·이슈와 본인 공개 저장소(포크 제외)를 가져온다.
- 비공개 저장소는 검색 조건(is:public)과 항목별 visibility 검사로 두 번 거른다.
- 사실 카드에는 본인이 쓴 제목·본문만 넣는다(댓글·리뷰어 없음). 메일 주소, 토큰처럼 보이는 문자열,
  홈 경로, 다른 사람 @멘션은 가린다.
- AutoRAG Agent의 `github` 데이터소스도 전용 AUTORAG_HOME에 연결해 본인 공개 저장소의
  이슈·PR을 색인한다(실패해도 사실 수집은 그대로 끝난다).

토큰은 `gh auth token`으로 받아 하위 프로세스 환경 변수로만 넘기고, 출력·기록·저장하지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from app import config

SOURCE_ID = "github"

DIR = config.SOURCES_DIR / "github"
FACTS_FILE = DIR / "facts.jsonl"
META_FILE = DIR / "meta.json"
AUTORAG_HOME = DIR / "autorag-home"
AUTORAG_CONFIG = AUTORAG_HOME / "config.json"
AUTORAG_DOCS = AUTORAG_HOME / "docs"

MAX_FACTS = 60
BODY_LIMIT = 1500
AUTORAG_TIMEOUT = 120
GH_TIMEOUT = 60

# ---------------------------------------------------------------- 가림

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_TOKENS = [
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),  # JWT
    re.compile(r"(?i)\b(?:api[_-]?key|secret|token|password|passwd)\b\s*[:=]\s*['\"]?[^\s'\"]{6,}"),
]
# 길고 무작위한 문자열(키·해시). 파일 경로·케밥 이름은 건드리지 않는다.
_LONG = re.compile(r"(?<![\w/.-])[A-Za-z0-9_-]{32,}={0,2}(?![\w/.-])")


def _looks_secret(s: str) -> bool:
    core = s.rstrip("=")
    return (any(c.isdigit() for c in core) and any(c.isalpha() for c in core)
            and core.count("-") <= 2 and core.count("_") <= 3)
_HOME = re.compile(r"(/Users/|/home/)[^/\s]+")
_WIN_HOME = re.compile(r"([A-Za-z]:\\Users\\)[^\\\s]+")
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _redact(text: str, me: str = "") -> str:
    if not text:
        return ""
    t = _HTML_COMMENT.sub("", text)
    t = _EMAIL.sub("[메일 가림]", t)
    for rx in _TOKENS:
        t = rx.sub("[가림]", t)
    t = _LONG.sub(lambda m: "[가림]" if _looks_secret(m.group(0)) else m.group(0), t)
    t = _HOME.sub(lambda m: m.group(1) + "가림", t)
    t = _WIN_HOME.sub(lambda m: m.group(1) + "가림", t)

    # 다른 사람 @멘션 가리기(본인 계정과 @scope/package 형태는 남긴다)
    def _mention(m: re.Match) -> str:
        return m.group(0) if me and m.group(1).lower() == me.lower() else "@가림"

    t = re.sub(r"(?<![\w/.@])@([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))(?![\w/@-])", _mention, t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


# ---------------------------------------------------------------- gh 호출

def _gh(args: list[str], timeout: int = GH_TIMEOUT) -> str:
    r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"gh {args[0]} 실패: {r.stderr.strip()[:200]}")
    return r.stdout


def _gh_token() -> str | None:
    try:
        r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=15)
    except Exception:
        return None
    tok = r.stdout.strip()
    return tok if r.returncode == 0 and tok else None


def _graphql(query: str, **variables) -> dict:
    args = ["api", "graphql", "-f", f"query={query}"]
    for k, v in variables.items():
        args += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    return json.loads(_gh(args))


_PR_Q = """
query($q:String!){ search(query:$q, type:ISSUE, first:100){ nodes{ ... on PullRequest{
  number title body state merged mergedAt createdAt closedAt url isDraft
  labels(first:10){ nodes{ name } }
  repository{ nameWithOwner isPrivate visibility isFork owner{ login } primaryLanguage{ name } }
}}}}"""

_ISSUE_Q = """
query($q:String!){ search(query:$q, type:ISSUE, first:100){ nodes{ ... on Issue{
  number title body state stateReason createdAt closedAt url
  labels(first:10){ nodes{ name } }
  repository{ nameWithOwner isPrivate visibility isFork owner{ login } primaryLanguage{ name } }
}}}}"""


def _is_public(repo: dict) -> bool:
    return bool(repo) and repo.get("isPrivate") is False and str(repo.get("visibility", "")).upper() == "PUBLIC"


def _day(iso: str | None) -> str:
    return (iso or "")[:10]


# ---------------------------------------------------------------- 사실 카드

def _labels(node: dict) -> list[str]:
    return [l["name"] for l in (node.get("labels") or {}).get("nodes", []) if l and l.get("name")]


def _detail(kind: str, node: dict, me: str, extra: list[str]) -> str:
    title = _redact(node.get("title", ""), me)
    body = _redact(node.get("body") or "", me)
    if len(body) > BODY_LIMIT:
        body = body[:BODY_LIMIT].rstrip() + "…"
    parts = [f"{kind} 제목: {title}"]
    parts += [e for e in extra if e]
    if body:
        parts.append(f"본문:\n{body}")
    return "\n".join(parts)


def _pr_fact(n: dict, me: str) -> dict:
    repo = n["repository"]
    name = repo["nameWithOwner"]
    title = _redact(n.get("title", ""), me)
    created = _day(n.get("createdAt"))
    if n.get("merged"):
        date = _day(n.get("mergedAt"))
        state_txt = f"{date}에 병합되었다."
        state_kw = "병합됨"
    elif n.get("state") == "CLOSED":
        date = _day(n.get("closedAt"))
        state_txt = f"병합되지 않고 {date}에 닫혔다."
        state_kw = "병합 안 됨(닫힘)"
    else:
        date = created
        state_txt = "아직 열려 있다(초안)." if n.get("isDraft") else "아직 열려 있다(검토 대기)."
        state_kw = "열림"
    lang = (repo.get("primaryLanguage") or {}).get("name")
    labels = _labels(n)
    fact = f"공개 저장소 {name}에 {created}에 PR을 냈다(#{n['number']}, \"{title}\"). {state_txt}"
    return {
        "id": f"github:{name}#{n['number']}",
        "source": SOURCE_ID,
        "date": date,
        "title": f"{name} PR #{n['number']} · {title}",
        "fact": fact,
        "detail": _detail("PR", n, me, [
            f"저장소: {name}", f"상태: {state_kw}",
            f"라벨: {', '.join(labels)}" if labels else "",
            f"언어: {lang}" if lang else "",
        ]),
        "grade": "A",
        "verify_url": n["url"],
        "topics": ([lang] if lang else []) + labels[:4],
        "group": name,
        "kind": "pr",
    }


_REASON = {
    "COMPLETED": "해결되어 닫혔다",
    "NOT_PLANNED": "반영하지 않기로 하고 닫혔다",
    "DUPLICATE": "중복으로 닫혔다",
}


def _issue_fact(n: dict, me: str) -> dict:
    repo = n["repository"]
    name = repo["nameWithOwner"]
    title = _redact(n.get("title", ""), me)
    created = _day(n.get("createdAt"))
    if n.get("state") == "CLOSED":
        date = _day(n.get("closedAt"))
        state_txt = f"{date}에 {_REASON.get(n.get('stateReason') or '', '닫혔다')}."
        state_kw = f"닫힘({n.get('stateReason') or '-'})"
    else:
        date = created
        state_txt = "아직 열려 있다."
        state_kw = "열림"
    lang = (repo.get("primaryLanguage") or {}).get("name")
    labels = _labels(n)
    fact = f"공개 저장소 {name}에 {created}에 이슈를 올렸다(#{n['number']}, \"{title}\"). {state_txt}"
    return {
        "id": f"github:{name}#{n['number']}",
        "source": SOURCE_ID,
        "date": date,
        "title": f"{name} 이슈 #{n['number']} · {title}",
        "fact": fact,
        "detail": _detail("이슈", n, me, [
            f"저장소: {name}", f"상태: {state_kw}",
            f"라벨: {', '.join(labels)}" if labels else "",
            f"언어: {lang}" if lang else "",
        ]),
        "grade": "A",
        "verify_url": n["url"],
        "topics": ([lang] if lang else []) + labels[:4],
        "group": name,
        "kind": "issue",
    }


def _repo_fact(r: dict, me: str) -> dict:
    name = r["nameWithOwner"]
    lang = (r.get("primaryLanguage") or {}).get("name")
    desc = _redact(r.get("description") or "", me)
    created, pushed = _day(r.get("createdAt")), _day(r.get("pushedAt"))
    topics = [t["name"] for t in (r.get("repositoryTopics") or []) if isinstance(t, dict) and t.get("name")]
    fact = f"공개 저장소 {name}를 {created}에 직접 만들었다"
    fact += f"(주 언어 {lang})." if lang else "."
    if desc:
        fact += f" 설명: \"{desc}\"."
    fact += f" 마지막 푸시는 {pushed}이다."
    detail = "\n".join(x for x in [
        f"본인 저장소: {name}", f"설명: {desc}" if desc else "",
        f"주 언어: {lang}" if lang else "", f"토픽: {', '.join(topics)}" if topics else "",
        f"만든 날: {created}", f"마지막 푸시: {pushed}",
        f"이슈·PR 수: {r.get('_issue_count')}" if r.get("_issue_count") is not None else "",
    ] if x)
    return {
        "id": f"github:{name}",
        "source": SOURCE_ID,
        "date": pushed or created,
        "title": f"{name} · 본인 공개 저장소" + (f" · {desc[:60]}" if desc else ""),
        "fact": fact,
        "detail": detail,
        "grade": "A",
        "verify_url": r["url"],
        "topics": ([lang] if lang else []) + topics[:4],
        "group": name,
        "kind": "repo",
    }


def _fetch_facts() -> tuple[list[dict], dict]:
    me = json.loads(_gh(["api", "user"]))["login"]
    facts: dict[str, dict] = {}

    prs = _graphql(_PR_Q, q=f"author:{me} is:pr is:public sort:updated-desc")["data"]["search"]["nodes"]
    issues = _graphql(_ISSUE_Q, q=f"author:{me} is:issue is:public sort:updated-desc")["data"]["search"]["nodes"]

    n_pr = n_issue = 0
    for n in prs:
        repo = (n or {}).get("repository") or {}
        if not n or not _is_public(repo):
            continue
        # 본인 포크에 낸 연습용 PR은 뺀다(원 저장소 PR이 따로 있다)
        if repo.get("isFork") and (repo.get("owner") or {}).get("login", "").lower() == me.lower():
            continue
        f = _pr_fact(n, me)
        facts[f["id"]] = f
        n_pr += 1
    for n in issues:
        repo = (n or {}).get("repository") or {}
        if not n or not _is_public(repo):
            continue
        f = _issue_fact(n, me)
        facts[f["id"]] = f
        n_issue += 1

    repos = json.loads(_gh([
        "repo", "list", me, "--visibility", "public", "--source", "--limit", "50", "--json",
        "nameWithOwner,description,primaryLanguage,createdAt,pushedAt,isFork,isPrivate,visibility,url,repositoryTopics,hasIssuesEnabled",
    ]))
    own_with_issues: list[str] = []
    n_repo = 0
    for r in repos:
        if r.get("isFork") or not _is_public(r):
            continue
        try:
            cnt = len(json.loads(_gh(["api", f"repos/{r['nameWithOwner']}/issues?state=all&per_page=100"])))
        except Exception:
            cnt = None
        r["_issue_count"] = cnt
        if cnt:
            own_with_issues.append(r["nameWithOwner"])
        f = _repo_fact(r, me)
        facts[f["id"]] = f
        n_repo += 1

    ordered = sorted(facts.values(), key=lambda f: f.get("date") or "", reverse=True)[:MAX_FACTS]
    kept = {"pr": 0, "issue": 0, "repo": 0}
    for f in ordered:
        kept[f["kind"]] += 1
    meta = {
        "login": me,
        "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "counts": kept,
        "autorag_repos": own_with_issues,
    }
    return ordered, meta


# ---------------------------------------------------------------- AutoRAG github 데이터소스

def autorag_datasource() -> tuple[str, dict] | None:
    meta = _read_meta()
    repos = meta.get("autorag_repos") or []
    if not repos:
        return None
    return ("github", {
        "description": "지원자 본인 공개 GitHub 저장소의 이슈와 PR(" + ", ".join(repos) + ").",
        "connector": {"repos": repos, "tokenEnv": "GITHUB_TOKEN", "maxDocuments": 200},
    })


def _autorag_env(token: str | None) -> dict:
    env = dict(os.environ)
    env["AUTORAG_HOME"] = str(AUTORAG_HOME)
    env["AUTORAG_CONFIG"] = str(AUTORAG_CONFIG)
    if token:
        env["GITHUB_TOKEN"] = token
    else:
        env.pop("GITHUB_TOKEN", None)
    return env


def _autorag(args: list[str], token: str | None = None, timeout: int = AUTORAG_TIMEOUT) -> subprocess.CompletedProcess:
    return subprocess.run([config.AUTORAG_BIN, *args], capture_output=True, text=True,
                          timeout=timeout, env=_autorag_env(token), cwd=str(AUTORAG_HOME))


def _patch_minsync_cpu() -> bool:
    """이 맥에서 MinSync sparse 모델이 Neural Engine 자가 점검에 실패하면 CPU로 돌린다."""
    changed = False
    for cfg in AUTORAG_DOCS.glob(".autorag/minsync/**/config.toml"):
        try:
            text = cfg.read_text()
        except OSError:
            continue
        if "[sparse]" in text and not re.search(r"\[sparse\][^\[]*device\s*=", text):
            cfg.write_text(text.replace("[sparse]", '[sparse]\ndevice = "cpu"', 1))
            changed = True
    return changed


def _autorag_chunk_count() -> int:
    """AutoRAG github 청크 저장소에 색인된 이슈·PR 문서 수(docId 기준)."""
    docs: set[str] = set()
    for p in AUTORAG_DOCS.glob(".autorag/datasources/github/*/chunks.json"):
        try:
            data = json.loads(p.read_text())
        except Exception:
            continue
        chunks = data.get("chunks", []) if isinstance(data, dict) else data
        for c in chunks if isinstance(chunks, list) else []:
            if isinstance(c, dict):
                docs.add(f"{p.parent.name}:{c.get('docId') or c.get('chunkId')}")
    return len(docs)


def _sync_autorag() -> dict:
    """전용 AUTORAG_HOME에 github 데이터소스를 넣고 새로 색인한다. 실패는 결과에 적고 넘어간다."""
    entry = autorag_datasource()
    if not entry:
        return {"ok": False, "indexed": 0, "error": "색인할 본인 공개 저장소(이슈·PR 있음)가 없다"}
    try:
        AUTORAG_DOCS.mkdir(parents=True, exist_ok=True)
        if not AUTORAG_CONFIG.exists():
            r = _autorag(["lite", "init", "--search-paths", str(AUTORAG_DOCS), "--workspace", str(AUTORAG_DOCS),
                          "--memory-path", str(AUTORAG_HOME / "memory.json")])
            if r.returncode != 0:
                return {"ok": False, "indexed": 0, "error": "autorag lite init 실패: " + r.stderr.strip()[:200]}
        cfg = json.loads(AUTORAG_CONFIG.read_text())
        name, ds = entry
        cfg.setdefault("datasources", {})[name] = ds
        cfg["queryDecomposition"] = False
        cfg["minSync"] = {"enabled": True, "autoInstall": True, "embedder": {"id": "none"}}
        AUTORAG_CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2))
        os.chmod(AUTORAG_CONFIG, 0o600)

        token = _gh_token()
        # 전체 refresh(문서 폴더는 비어 있어 빠르다)를 해야 retrieve가 index-not-ready를 내지 않는다
        r = _autorag(["lite", "refresh", "--json"], token=token)
        if _patch_minsync_cpu():
            r = _autorag(["lite", "refresh", "--json"], token=token)
        n = _autorag_chunk_count()
        out = {"ok": n > 0, "indexed": n, "refreshed_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        if n == 0:
            out["error"] = f"refresh 종료 코드 {r.returncode}: " + (r.stderr or r.stdout).strip()[-300:]
        else:
            hits = autorag_retrieve(entry[1]["connector"]["repos"][0].split("/")[-1], top_k=3)
            out["retrieve_ok"] = any(str(h.get("source", "")).startswith("/github/") for h in hits)
        return out
    except subprocess.TimeoutExpired:
        return {"ok": False, "indexed": _autorag_chunk_count(), "error": f"autorag refresh {AUTORAG_TIMEOUT}초 초과"}
    except Exception as e:  # noqa: BLE001 - 사실 수집을 막지 않는다
        return {"ok": False, "indexed": _autorag_chunk_count(), "error": f"{type(e).__name__}: {e}"[:300]}


def autorag_retrieve(query: str, top_k: int = 3) -> list[dict]:
    """전용 AUTORAG_HOME에서 github 데이터소스를 검색한다(확인·데모용)."""
    try:
        r = _autorag(["lite", "retrieve", query, "--top-k", str(top_k), "--json"], timeout=60)
        data = json.loads(r.stdout)
    except Exception:
        return []
    items = data.get("results") or data.get("documents") or data.get("items") or [] if isinstance(data, dict) else data
    return items if isinstance(items, list) else []


# ---------------------------------------------------------------- 모듈 계약

def _read_meta() -> dict:
    try:
        return json.loads(META_FILE.read_text())
    except Exception:
        return {}


def load_facts() -> list[dict]:
    if not FACTS_FILE.exists():
        return []
    out = []
    for line in FACTS_FILE.read_text().splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def status() -> dict:
    facts = load_facts()
    meta = _read_meta()
    counts = {"pr": 0, "issue": 0, "repo": 0}
    for f in facts:
        k = f.get("kind")
        if k in counts:
            counts[k] += 1
    if not facts:
        detail = meta.get("error") or "아직 수집하지 않았다"
    else:
        detail = f"공개 PR {counts['pr']}개 · 이슈 {counts['issue']}개 · 저장소 {counts['repo']}곳"
        ar = meta.get("autorag") or {}
        if ar.get("ok"):
            detail += f" · AutoRAG github 색인 {ar.get('indexed', 0)}건"
        elif ar:
            detail += " · AutoRAG github 색인 실패"
    return {"connected": bool(facts), "count": len(facts), "detail": detail}


def collect() -> dict:
    DIR.mkdir(parents=True, exist_ok=True)
    try:
        facts, meta = _fetch_facts()
    except Exception as e:  # noqa: BLE001
        meta = _read_meta()
        meta["error"] = f"GitHub 수집 실패: {type(e).__name__}: {e}"[:300]
        META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2))
        return status()
    tmp = FACTS_FILE.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(f, ensure_ascii=False) + "\n" for f in facts))
    tmp.replace(FACTS_FILE)
    META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    meta["autorag"] = _sync_autorag()
    META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    return status()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "collect":
        res = collect()
    elif cmd == "status":
        res = status()
    elif cmd == "retrieve":
        res = autorag_retrieve(" ".join(sys.argv[2:]) or "planosh")
    else:
        print("사용법: python -m app.sources.github collect|status|retrieve <질의>", file=sys.stderr)
        sys.exit(2)
    print(json.dumps(res, ensure_ascii=False, indent=2))
