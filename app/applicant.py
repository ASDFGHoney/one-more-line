"""지원자 앱 서버. 127.0.0.1에만 바인드하고 터널에 노출하지 않는다.

사서(`autorag search`)와 근거 판정은 여기서만 쓴다.
"""
from __future__ import annotations

import secrets
import threading
from urllib.parse import quote

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel

from .extract import MAX_TEXT
from . import brand, build, catalog, config, invites, ragview, redact, resume, resume_find, setup, share, sources

app = FastAPI(title="One More Line · 지원자 앱", docs_url=None, redoc_url=None, openapi_url=None)
WEB = config.REPO / "web"
app.include_router(brand.router)
app.include_router(invites.router)                 # 초대 링크 만들기·목록·끊기(이 맥에서만)
_ALLOWED_HOSTS = {f"127.0.0.1:{config.APPLICANT_PORT}", f"localhost:{config.APPLICANT_PORT}"}
_red_cache: dict[str, int] = {}
_plain_redactor = redact.Redactor()


@app.middleware("http")
async def local_only(request: Request, call_next):
    # 이 맥의 브라우저에서 직접 연 요청만 받는다(DNS 리바인딩·터널 경유 차단).
    if request.headers.get("host", "") not in _ALLOWED_HOSTS or request.headers.get("cf-connecting-ip"):
        return JSONResponse({"detail": "지원자 앱은 이 맥에서만 열립니다."}, status_code=403)
    resp = await call_next(request)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/")
def page_main():
    if not setup.onboarded():                      # 처음 켜면 제공자 고르기 → 기록 찾기부터
        return RedirectResponse("/welcome")
    return FileResponse(WEB / "applicant_main.html")


@app.get("/welcome")
def page_welcome():
    return FileResponse(WEB / "applicant_welcome.html")


class ProviderIn(BaseModel):
    id: str
    base_url: str = ""
    api_key: str = ""
    model: str = ""


class ScanIn(BaseModel):
    source: str


@app.get("/api/setup")
def api_setup():
    return setup.state()


@app.post("/api/setup/provider")
def api_setup_provider(body: ProviderIn):
    try:
        return {"ok": True, "detail": setup.choose(body.id, body.base_url, body.api_key, body.model)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/setup/models")
def api_setup_models(body: ProviderIn):
    """넣은 Base URL의 서버가 가진 모델 이름 목록(고르는 데만 쓴다)."""
    return {"models": setup.list_models(body.base_url, body.api_key)}


@app.post("/api/setup/scan")
def api_setup_scan(body: ScanIn):
    try:
        return setup.scan(body.source)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/setup/done")
def api_setup_done():
    setup.save(onboarded=True)
    build.start_defaults()          # 내 기록 전체 → 공개용 기본 RAG를 뒤에서 만들기 시작한다
    return {"ok": True}


@app.post("/api/setup/reset")
def api_setup_reset():
    """첫 구동 화면을 다시 보고 싶을 때 처음 상태로 되돌린다. 만든 색인과 필터된 RAG는 지우지 않는다."""
    setup.save(onboarded=False)
    return {"ok": True}


@app.get("/resume")
def page_resume():
    return FileResponse(WEB / "applicant_resume.html")


@app.get("/share")
def page_share():
    return FileResponse(WEB / "applicant_share.html")


# ---------- 개요 ----------

def _rag_view(rag: dict) -> dict:
    sh = share.load()
    return {**rag, "shared": bool(sh.get("active") and sh.get("rag_id") == rag["id"])}


def _sources_view() -> list[dict]:
    ov = catalog.overview()["total"]
    out = [{"id": "sessions", "label": config.SOURCE_LABELS["sessions"], "connected": True,
            "count": ov["sessions"], "grade": "C", "badge": config.GRADE_BADGES["C"],
            "detail": f"에이전트 {ov['agents']}종 · {ov['date_from']} ~ {ov['date_to'][5:]}"}]
    out += [sources.status(s) for s in sources.OTHER]
    return out


def _scale() -> list[dict]:
    """이 맥에서 찾은 기록의 실제 규모(화면 1 맨 위)."""
    all_s = catalog.sessions()
    ov = catalog.overview()["total"]
    turns = sum(s["turns"] for s in all_s.values())
    rows = [{"id": "sessions", "label": "코딩 에이전트 세션", "role": "몰랐던 기록",
             "big": f"세션 {ov['sessions']:,}개", "sub": f"대화 {turns:,}턴 · {ov['date_from']} ~ {ov['date_to'][5:]}",
             "badge": config.GRADE_BADGES["C"]}]
    try:
        from .sources import browser
        sc = browser.scale() if hasattr(browser, "scale") else {}
    except Exception:
        sc = {}
    st = sources.status("browser")
    if sc.get("pages"):
        big = f"방문 {sc['pages']:,}쪽"
        sub = f"도메인 {sc.get('domains', 0)}곳 · {sc.get('date_from', '')} ~ {str(sc.get('date_to', ''))[5:]}"
        if sc.get("videos"):
            sub += f" · 영상 {sc['videos']}편"
    else:
        big, sub = f"사실 {st['count']}건", st["detail"]
    rows.append({"id": "browser", "label": "브라우저 기록", "role": "몰랐던 기록", "big": big, "sub": sub,
                 "badge": config.GRADE_BADGES["C"]})
    st = sources.status("files")
    if st["connected"]:
        from .sources import files as files_src
        left_out = sum((files_src.status().get("skipped") or {}).values())
        rows.append({"id": "files", "label": "문서 파일", "role": "몰랐던 기록", "big": f"파일 {st['count']:,}개",
                     "sub": files_src.kinds_line() + " · AutoRAG가 읽음" + (f" · 뺀 파일 {left_out}개" if left_out else ""),
                     "badge": config.GRADE_BADGES["C"]})
    for sid, role in (("github", "과정을 확인해 주는 근거"), ("mail", "과정을 확인해 주는 근거")):
        st = sources.status(sid)
        rows.append({"id": sid, "label": st["label"], "role": role,
                     "big": f"{st['count']}건" if st["connected"] else "연결 안 됨", "sub": st["detail"],
                     "badge": st["badge"] if sid == "github" else "A·B · 서명 확인 여부에 따라"})
    return rows


@app.get("/api/overview")
def api_overview():
    ov = catalog.overview()
    build.ensure_defaults()
    rags = [_rag_view(r) for r in build.load_rags().values()]
    built = [r for r in rags if r.get("status") == "built"]
    # 이력서 다듬기는 내 기록 전체를 근거로 쓴다. 아직 만드는 중이면 이미 있는 RAG부터 쓴다.
    resume_rag = next((r["id"] for r in built if r["id"] == build.ALL_ID), built[0]["id"] if built else None)
    return {"app_name": config.APP_NAME, **ov, "axes": config.AXES,
            "rags": rags, "resume_rag": resume_rag,
            "building": [{"id": r["id"], "name": r["name"], **{k: build.status(r["id"]).get(k) for k in ("step", "progress", "message", "command", "trace")}}
                         for r in rags if build.PROGRESS.get(r["id"], {}).get("status") == "building"
                         or (build.PROGRESS.get(r["id"], {}).get("status") == "built"
                             and build.PROGRESS.get(r["id"], {}).get("step") not in ("완료", "", None))],
            "sources": _sources_view(), "scale": _scale(), "share": share.public_view()}


# ---------- 필터 규칙(RAG) ----------

class RagIn(BaseModel):
    id: str | None = None
    name: str = ""
    rule: dict = {}


@app.post("/api/rags")
def api_rags(body: RagIn):
    return _rag_view(build.upsert_rag(body.id, body.name, body.rule))


class QueryIn(BaseModel):
    rule: dict = {}
    q: str = ""


def _redaction_count(key: str) -> int:
    if key not in _red_cache:
        n = 0
        for t in catalog.get_turns(key):
            n += sum(_plain_redactor.redact(t["text"][:6000])[1].values())
        _red_cache[key] = n
    return _red_cache[key]


@app.post("/api/sessions/query")
def api_query(body: QueryIn):
    rule = build.norm_rule(body.rule)
    public, shown = catalog.select(rule)
    if body.q.strip():
        keys = catalog.search_keys(body.q)
        shown = [r for r in shown if r["key"] in keys]
    dates = [r["date"] for r in public if r["date"]]
    rows = []
    for i, r in enumerate(shown[:300]):
        rows.append({k: r[k] for k in ("key", "title", "project", "agent", "agent_label", "date", "turns", "axes",
                                       "public", "reason")}
                    | {"redactions": _redaction_count(r["key"]) if i < 120 else None})
    return {"count_public": len(public), "count_matched": len(shown),
            "projects": len({r["project"] for r in public}),
            "date_from": min(dates) if dates else "", "date_to": max(dates) if dates else "",
            "truncated": len(shown) > 300, "sessions": rows}


@app.get("/api/sessions/{key}/preview")
def api_preview(key: str, turn: int | None = None, rag: str | None = None):
    r = build.get_rag(rag) if rag else None
    p = build.preview(key, turn, r)
    if not p:
        raise HTTPException(404, "세션을 찾지 못했습니다.")
    return p


class SceneIn(BaseModel):
    key: str
    turn: int
    action: str


@app.post("/api/rags/{rag_id}/scene")
def api_scene(rag_id: str, body: SceneIn):
    rag = build.get_rag(rag_id)
    if not rag:
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    rule = build.norm_rule(rag["rule"])
    item = {"key": body.key, "turn": body.turn}
    scenes = [e for e in rule["excluded_scenes"] if e != item]
    if body.action == "exclude":
        scenes.append(item)
    rule["excluded_scenes"] = scenes
    if body.action == "pin":
        pins = rule.setdefault("pinned_scenes", [])
        if item not in pins:
            pins.append(item)
    return _rag_view(build.upsert_rag(rag_id, rag["name"], rule))


@app.post("/api/rags/{rag_id}/build")
def api_build(rag_id: str):
    if not build.get_rag(rag_id):
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    build.start_build(rag_id)
    return {"ok": True}


@app.get("/api/rags/{rag_id}/status")
def api_status(rag_id: str):
    if not build.get_rag(rag_id):
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    st = build.status(rag_id)
    st["rag"] = _rag_view(st["rag"])
    return st


# ---------- 다른 출처 ----------

class ItemsIn(BaseModel):
    source: str
    rule: dict = {}


@app.post("/api/sources/items")
def api_source_items(body: ItemsIn):
    if body.source not in sources.OTHER:
        raise HTTPException(400, "알 수 없는 출처입니다.")
    items, n = build.facts_for(body.rule, body.source)
    return {"source": sources.status(body.source), "count_public": n, "items": items}


@app.post("/api/sources/{source}/collect")
def api_source_collect(source: str):
    if source not in sources.OTHER:
        raise HTTPException(400, "알 수 없는 출처입니다.")
    return sources.collect(source)


# ---------- 공개 링크 ----------

class ShareIn(BaseModel):
    rag_id: str
    password: str = ""               # 비워 두면 초대 링크만으로 입장한다("비밀번호도 요구하기" 끔)
    display_name: str = "지원자"
    role_line: str = "개발 인턴 지원"
    tunnel: bool = True


@app.get("/api/share")
def api_share_get():
    return share.public_view()


@app.post("/api/share")
def api_share_post(body: ShareIn):
    rag = build.get_rag(body.rag_id)
    if not rag or rag.get("status") != "built":
        raise HTTPException(400, "먼저 필터된 RAG를 만들어 주세요.")
    if rag.get("private"):
        raise HTTPException(400, "'내 기록 전체'는 지원자 앱 안에서만 씁니다. 공개할 RAG를 골라 주세요.")
    if body.password and len(body.password) < 8:
        raise HTTPException(400, "비밀번호는 8자 이상으로 정해 주세요.")
    share.start(body.rag_id, rag["name"], body.password or secrets.token_urlsafe(24), body.display_name, body.role_line)
    invites.set_require_password(bool(body.password))
    if body.tunnel:
        try:
            share.start_tunnel()
        except FileNotFoundError:
            pass
    return share.public_view()


@app.delete("/api/share")
def api_share_delete():
    share.stop()
    return share.public_view()


@app.get("/api/access")
def api_access(limit: int = 20):
    rows = share.read_access()[-max(1, min(limit, 200)):]
    rows.reverse()
    return {"items": [{k: (invites.FIT_NOTE if k == "question" and r.get("kind") == "공고 맞춤" else r.get(k))
                       for k in ("ts", "affiliation", "kind", "question", "found")} for r in rows]}


# ---------- 이력서 ----------

def _resume_view(rag_id: str) -> dict:
    return {"items": resume.load_resume(rag_id), "proposals": resume.public_proposals(rag_id),
            "suggest": resume.suggest_state(rag_id), "source": resume.source_of(rag_id)}


@app.get("/api/resume")
def api_resume(rag: str):
    r = build.get_rag(rag)
    if not r:
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    return {**_resume_view(rag), "rag": _rag_view(r)}


class ChatIn(BaseModel):
    rag_id: str
    message: str = ""
    quick: str | None = None
    deep: bool = False
    avoid: list[str] = []


@app.post("/api/resume/chat")
def api_chat(body: ChatIn):
    if not build.get_rag(body.rag_id):
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    try:
        return resume.chat(body.rag_id, body.message, body.quick, body.deep, body.avoid)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"에이전트 호출에 실패했습니다({type(e).__name__}). 잠시 뒤 다시 시도해 주세요.")


class AddIn(BaseModel):
    rag_id: str
    candidate_id: str


@app.post("/api/resume/add")
def api_add(body: AddIn):
    try:
        return {"items": resume.add(body.rag_id, body.candidate_id)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/resume/item")
def api_remove(rag: str, item: str):
    return {"items": resume.remove(rag, item)}


@app.get("/api/resume/export")
def api_export(rag: str, mode: str = "final"):
    if not build.get_rag(rag):
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    mode = "changes" if mode == "changes" else "final"
    name = "이력서-변화-표시.txt" if mode == "changes" else "이력서.txt"
    return PlainTextResponse(resume.export_text(rag, mode), media_type="text/plain; charset=utf-8",
                             headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.on_event("startup")
def _warm():
    threading.Thread(target=catalog.sessions, daemon=True).start()


# ---------- 이력서: 기존 줄에 디테일 붙이기 / 놓친 줄 찾기 ----------

@app.post("/api/resume/import")
async def api_resume_import(request: Request):
    """기존 이력서를 받는다. JSON {rag_id, text} 또는 multipart(rag_id + file[PDF·DOCX·TXT])."""
    from .extract import MAX_TEXT, MAX_UPLOAD, extract_text
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/"):
        form = await request.form()
        rag_id, text, up = str(form.get("rag_id") or ""), str(form.get("text") or ""), form.get("file")
        source = None
        if up is not None and getattr(up, "filename", ""):
            data = await up.read(MAX_UPLOAD + 1)
            if len(data) > MAX_UPLOAD:
                raise HTTPException(413, "파일은 2MB 이하만 올릴 수 있습니다.")
            try:
                text = (text + "\n" + extract_text(up.filename, data)).strip()
            except ValueError as e:
                raise HTTPException(400, str(e))
            except Exception:
                raise HTTPException(400, "파일에서 글을 읽지 못했습니다. 내용을 붙여 넣어 주세요.")
            source = {"name": Path(up.filename).name[:80], "modified": ""}
    else:
        body = await request.json()
        rag_id, text, source = str(body.get("rag_id") or ""), str(body.get("text") or ""), None
    if not build.get_rag(rag_id):
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    try:
        resume.import_text(rag_id, text[:MAX_TEXT], source)
        return _resume_view(rag_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- 이력서: 이 맥에서 찾기 → 문서 위에 제안 띄우기 ----------

@app.get("/api/resume/found")
def api_resume_found(refresh: int = 0):
    return resume_find.find(refresh=bool(refresh))


class PickIn(BaseModel):
    rag_id: str
    candidate_id: str


@app.post("/api/resume/pick")
def api_resume_pick(body: PickIn):
    if not build.get_rag(body.rag_id):
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    try:
        cand, text = resume_find.load(body.candidate_id)
        resume.import_text(body.rag_id, text[:MAX_TEXT], {"name": cand["name"], "modified": cand["modified"]})
    except ValueError as e:
        raise HTTPException(400, str(e))
    except PermissionError:
        raise HTTPException(400, "이 파일을 읽을 권한이 없습니다.")
    return _resume_view(body.rag_id)


class SuggestIn(BaseModel):
    rag_id: str
    item_id: str | None = None


@app.post("/api/resume/suggest")
def api_resume_suggest(body: SuggestIn):
    if not build.get_rag(body.rag_id):
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    return {"suggest": resume.start_suggest(body.rag_id, body.item_id)}


class ProposalIn(BaseModel):
    rag_id: str
    proposal_id: str
    action: str
    sentence: str | None = None


@app.post("/api/resume/proposal")
def api_resume_proposal(body: ProposalIn):
    if not build.get_rag(body.rag_id):
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    try:
        items = resume.act(body.rag_id, body.proposal_id, body.action, body.sentence)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"근거 판정 호출에 실패했습니다({type(e).__name__}). 잠시 뒤 다시 시도해 주세요.")
    return {"items": items, "proposals": resume.public_proposals(body.rag_id)}


class DetailIn(BaseModel):
    rag_id: str
    item_id: str
    avoid: list[str] = []


@app.post("/api/resume/detail")
def api_resume_detail(body: DetailIn):
    if not build.get_rag(body.rag_id):
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    try:
        return resume.detail(body.rag_id, body.item_id, body.avoid)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"에이전트 호출에 실패했습니다({type(e).__name__}). 잠시 뒤 다시 시도해 주세요.")


class MissedIn(BaseModel):
    rag_id: str
    avoid: list[str] = []


@app.post("/api/resume/missed")
def api_resume_missed(body: MissedIn):
    if not build.get_rag(body.rag_id):
        raise HTTPException(404, "RAG를 찾지 못했습니다.")
    try:
        return resume.missed(body.rag_id, body.avoid)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"에이전트 호출에 실패했습니다({type(e).__name__}). 잠시 뒤 다시 시도해 주세요.")
