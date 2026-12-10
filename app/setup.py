"""첫 구동: LLM 제공자 고르기 → 이 맥의 기록 찾기(지원자 앱 전용).

키를 직접 입력받으면 저장소 밖의 권한 600 파일에만 적는다. 화면·로그·응답으로 다시 내보내지 않는다.
~/.autorag/config.json은 건드리지 않는다.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.request

from . import catalog, config, llm, sources, tools

SETTINGS = config.STATE_DIR / "settings.json"
PROVIDER_NAMES = {"anthropic": "Claude (Anthropic)", "openai": "OpenAI", "openai-codex": "ChatGPT (Codex 로그인)",
                  "google": "Gemini", "qwen": "Qwen", "openrouter": "OpenRouter", "github-copilot": "GitHub Copilot"}


def load() -> dict:
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save(**fields) -> dict:
    data = load()
    data.update(fields)
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(SETTINGS)
    return data


def onboarded() -> bool:
    return bool(load().get("onboarded"))


def _autorag_providers() -> list[str]:
    """AutoRAG(pi 런타임)에 인증이 갖춰진 제공자 이름. 키 값은 나오지 않는다."""
    try:
        p = subprocess.run([config.AUTORAG_BIN, "models", "list", "--available", "--format", "json"],
                           capture_output=True, text=True, timeout=20,
                           env={k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "USER")})
        models = json.loads(p.stdout).get("models") or []
    except Exception:
        return []
    seen = []
    for m in models:
        if m.get("available") and m.get("provider") not in seen:
            seen.append(m["provider"])
    return seen


def state() -> dict:
    st = load()
    env_ok = bool(os.environ.get("OPENAI_API_KEY") and os.environ.get("OPENAI_BASE_URL"))
    providers = []
    if env_ok:
        providers.append({"id": "qwen-env", "label": "Qwen", "detail": "이 맥의 .env에서 키를 찾았습니다",
                          "kind": "detected", "available": True, "recommended": True, "note": ""})
    if llm.PROVIDER_FILE.exists():
        providers.append({"id": "custom-saved", "label": "저장해 둔 API 키", "detail": "앞서 직접 넣은 Base URL과 키",
                          "kind": "detected", "available": True, "recommended": not env_ok, "note": ""})
    for name in _autorag_providers()[:4]:
        # 사서·판정은 구독 로그인으로 돌릴 수 있지만, 이 앱의 도구 없는 직접 호출이 같은 로그인을 쓸 수 있는지는
        # 확인하지 못했다. 동작하는 척하지 않고 꺼 둔다.
        providers.append({"id": f"sub-{name}", "label": PROVIDER_NAMES.get(name, name),
                          "detail": "AutoRAG에 로그인된 제공자(구독 로그인)", "kind": "subscription",
                          "available": False, "recommended": False, "note": "곧 지원"})
    cli_ok, cli_note = _cli_ready()                          # 이 맥에 로그인된 Claude Code를 그대로 쓴다
    providers.append({"id": "cli-claude", "label": "Claude Code 구독 그대로 쓰기",
                      "detail": "이 맥의 Claude Code 로그인을 그대로 씁니다. 키를 넣지 않습니다. 호출이 느립니다(한 번에 몇 초).",
                      "kind": "cli", "available": cli_ok, "recommended": False, "note": cli_note})
    servers = local_servers()                                # 이 맥의 로컬 모델 서버를 앱이 스스로 찾는다
    if servers:
        for n, s in enumerate(servers):
            providers.append({"id": "local", "key": f"local-{n}", "label": "이 맥의 로컬 모델",
                              "detail": f"{s['name']} · 모델 {len(s['models'])}개 · 키가 필요 없습니다", "kind": "local",
                              "available": True, "recommended": False, "note": "",
                              "base_url": s["base_url"], "models": s["models"]})
    else:
        providers.append({"id": "local", "key": "local-0", "label": "이 맥의 로컬 모델",
                          "detail": "Ollama · LM Studio · llama.cpp", "kind": "local", "available": False,
                          "recommended": False, "note": "이 맥에서 로컬 모델 서버를 찾지 못했습니다"})
    providers.append({"id": "custom", "label": "API 키 직접 넣기", "detail": "Qwen·OpenAI 호환 Base URL과 키",
                      "kind": "custom", "available": True, "recommended": not providers, "note": ""})
    tools.ensure_cloudflared()                               # 링크 공개 준비: 없으면 뒤에서 받아 둔다
    return {"onboarded": bool(st.get("onboarded")), "providers": providers, "selected": st.get("provider"),
            "models": {"answer": config.MODEL_ANSWER, "judge": config.MODEL_JUDGE, "write": config.MODEL_WRITE},
            "share": tools.share_ready()}


_cli: dict = {"at": 0.0, "ok": False, "note": ""}


def _cli_ready() -> tuple[bool, str]:
    """Claude Code CLI가 설치돼 있고 로그인돼 있는지 짧은 호출 한 번으로 본다(결과는 30분 동안 다시 쓴다)."""
    if time.time() - _cli["at"] < 1800:
        return _cli["ok"], _cli["note"]
    if not llm.cli_path():
        _cli.update(at=time.time(), ok=False, note="이 맥에서 Claude Code를 찾지 못했습니다")
    else:
        try:
            out, _ = llm.cli_chat("한 단어로만 답한다.", "ok 라고만 답하세요.", timeout=20)
            ok = bool(out.strip())
        except Exception:
            ok = False
        _cli.update(at=time.time(), ok=ok, note="" if ok else "Claude Code 로그인을 확인하지 못했습니다")
    return _cli["ok"], _cli["note"]


LOCAL_SERVERS = (("Ollama", "http://127.0.0.1:11434/v1"), ("LM Studio", "http://127.0.0.1:1234/v1"),
                 ("llama.cpp", "http://127.0.0.1:8080/v1"))
_LOCAL_PREFIX = ("http://127.0.0.1", "http://localhost", "http://[::1]")


def _is_local(base_url: str) -> bool:
    return any(base_url == p or base_url.startswith((p + ":", p + "/")) for p in _LOCAL_PREFIX)


def list_models(base_url: str, api_key: str = "", timeout: float = 5.0) -> list[str]:
    """OpenAI 호환 서버의 /models 에서 모델 이름을 읽는다. 읽지 못하면 빈 목록."""
    base_url = base_url.strip().rstrip("/")
    if not base_url.startswith("https://") and not _is_local(base_url):
        return []
    try:
        req = urllib.request.Request(base_url + "/models", headers={"Authorization": f"Bearer {api_key.strip() or 'local'}"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read(2_000_000).decode("utf-8", "replace"))
        rows = data.get("data") if isinstance(data, dict) else data
        return [str(m.get("id")) for m in rows or [] if isinstance(m, dict) and m.get("id")][:200]
    except Exception:
        return []


def local_servers() -> list[dict]:
    """이 맥에서 응답하는 로컬 모델 서버(Ollama, LM Studio, llama.cpp)와 그 모델 목록."""
    found = []
    for name, base in LOCAL_SERVERS:
        models = list_models(base, timeout=0.5)
        if models:
            found.append({"name": name, "base_url": base, "models": models})
    return found


def choose(pid: str, base_url: str = "", api_key: str = "", model: str = "") -> str:
    """제공자를 정하고 실제 호출 한 번으로 연결을 확인한다. 성공 문구를 돌려준다."""
    before = {r: config.model(r) for r in config.MODEL_DEFAULTS} if config.MODELS_FILE.exists() else None
    model = model.strip()
    if pid == "qwen-env":
        config.set_models(None)
        llm.use_env()
    elif pid == "custom-saved":
        if not llm.PROVIDER_FILE.exists():
            raise ValueError("저장해 둔 키가 없습니다.")
        llm.use_file()
    elif pid == "cli-claude":
        if not llm.cli_path():
            raise ValueError("이 맥에서 Claude Code를 찾지 못했습니다.")
        llm.use_cli()
    elif pid in ("custom", "local"):
        base_url, api_key = base_url.strip().rstrip("/"), api_key.strip()
        local = _is_local(base_url)
        if pid == "local" and not local:
            raise ValueError("로컬 모델 서버 주소가 아닙니다.")
        if not base_url.startswith("https://") and not local:
            raise ValueError("Base URL은 https:// 로 시작해야 합니다(이 맥의 로컬 서버는 http://127.0.0.1 또는 http://localhost).")
        if len(api_key) < 8 and not local:
            raise ValueError("API 키를 넣어 주세요.")
        if pid == "local" and not model:
            raise ValueError("쓸 모델을 골라 주세요.")
        llm.save_provider(base_url, api_key)
        config.set_models({r: model for r in config.MODEL_DEFAULTS} if model else None)   # 세 역할에 같은 모델
        llm.use_file()
    else:
        raise ValueError("이 제공자는 아직 지원하지 않습니다.")
    t0 = time.time()
    try:
        out = llm.chat(config.MODEL_JUDGE, "한 단어로만 답한다.", "연결 확인입니다. '확인'이라고만 답하세요.", max_tokens=8)
    except Exception as e:  # noqa: BLE001
        if pid in ("custom", "local"):
            llm.forget_provider()
            config.set_models(before)
        if pid == "cli-claude":
            llm.reload()
        raise ValueError(f"연결하지 못했습니다({type(e).__name__}). Base URL과 키, 모델 이름과 사용 권한을 확인해 주세요.")
    if not out.strip():
        raise ValueError("모델이 빈 답을 돌려주었습니다. 모델 이름과 권한을 확인해 주세요.")
    save(provider=pid if pid not in ("custom", "local") else "custom-saved")
    return f"연결됨 · {llm.provider_name()} 응답 {time.time() - t0:.1f}초"


def _wombat_sync() -> str:
    """세션 카탈로그가 아직 없을 때만 앱이 `wombat sync`를 한 번 돌린다. 이미 있는 카탈로그는 건드리지 않는다."""
    exe = shutil.which("wombat")
    if not exe:
        return "missing"
    if config.WOMBAT_CATALOG.exists():
        return "exists"
    try:
        p = subprocess.run([exe, "--data-dir", str(config.WOMBAT_CATALOG.parent), "sync"],
                           capture_output=True, text=True, timeout=900)
        return "ok" if p.returncode == 0 else "failed"
    except (subprocess.TimeoutExpired, OSError):
        return "failed"


_SYNC_NOTE = {
    "missing": "세션을 모으는 도구(wombat)를 찾지 못해 이 출처는 건너뜁니다.",
    "failed": "세션을 모으다 멈췄습니다. 앱을 다시 열면 처음부터 다시 모읍니다.",
}


def scan(source: str) -> dict:
    """출처 하나를 찾는다. 이미 모아 둔 것이 있으면 다시 만들지 않고 읽는다. 숫자는 실제 값이다."""
    if source == "sessions":
        catalog._cache["mtime"] = None                      # 카탈로그를 실제로 다시 읽는다
        all_s, synced = catalog.sessions(), ""
        if not all_s:                                       # 처음이면 앱이 세션을 모은다
            synced = _wombat_sync()
            catalog._cache["mtime"] = None
            all_s = catalog.sessions()
        ov = catalog.overview()["total"]
        turns = sum(s["turns"] for s in all_s.values())
        return {"id": "sessions", "label": config.SOURCE_LABELS["sessions"], "role": "몰랐던 기록",
                "found": bool(all_s), "big": f"세션 {ov['sessions']:,}개",
                "sub": f"대화 {turns:,}턴 · {ov['date_from']} ~ {ov['date_to'][5:]} · 에이전트 {ov['agents']}종",
                "badge": config.GRADE_BADGES["C"], "needs_connect": not all_s,
                "detail": "" if all_s else _SYNC_NOTE.get(synced, "이 맥에서 코딩 에이전트 세션을 찾지 못했습니다.")}
    if source not in sources.OTHER:
        raise ValueError("알 수 없는 출처입니다.")
    if source == "files":
        from .sources import files
        st = sources.status("files")
        if st["connected"] and not files.collecting():
            big, sub = f"파일 {st['count']:,}개", st["detail"]
        else:                                               # 수는 바로 세고, 읽기는 뒤에서 AutoRAG가 한다
            q = files.quick()
            files.start_collect()
            big, sub = f"파일 {q['count']:,}개", files.kinds_line(q) + " · AutoRAG가 읽는 중"
        return {"id": "files", "label": config.SOURCE_LABELS["files"], "role": "몰랐던 기록", "found": True,
                "big": big, "sub": sub, "badge": config.GRADE_BADGES["C"], "needs_connect": False, "detail": ""}
    st = sources.status(source)
    if not st["connected"] or (st["count"] == 0 and source != "browser"):
        st = sources.collect(source)                         # 처음이면 실제로 모은다
    role = "몰랐던 기록" if source == "browser" else "과정을 확인해 주는 근거"
    big, sub = f"{st['count']}건", st["detail"]
    if source == "browser":
        try:
            from .sources import browser
            sc = browser.scale()
            if sc.get("pages"):
                big = f"방문 {sc['pages']:,}쪽"
                sub = (f"도메인 {sc.get('domains', 0)}곳 · {sc.get('date_from', '')} ~ {str(sc.get('date_to', ''))[5:]}"
                       + (f" · 영상 {sc['videos']}편" if sc.get("videos") else "") + f" · 사실 카드 {st['count']}건")
        except Exception:
            pass
    badge = st["badge"] if source != "mail" else "A·B · 서명 확인 여부에 따라"
    return {"id": source, "label": st["label"], "role": role, "found": st["connected"], "big": big, "sub": sub,
            "badge": badge, "needs_connect": not st["connected"], "detail": "" if st["connected"] else st["detail"]}
