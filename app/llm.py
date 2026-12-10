"""LLM 호출(OpenAI 호환: 기본은 Qwen, 로컬 모델 서버도 된다). 도구는 쓰지 않는다. 호출 수를 세어 둔다."""
from __future__ import annotations

import json
import os
import re
import threading
import time

from openai import APIStatusError, OpenAI

from . import config, trace  # noqa: F401  (.env를 읽는다)

_ROLE = {"answer": "답변", "judge": "판정", "write": "문장"}


def _role_label(model: str) -> str:
    return next((label for role, label in _ROLE.items() if config.model(role) == model), "호출")


_client: OpenAI | None = None
_stamp: tuple | None = None                # 제공자 설정 파일이 바뀌면(다른 프로세스가 골랐을 때도) 다시 읽는다
_plain: set[str] = set()                   # Qwen 전용 인자를 받지 않는 제공자(Base URL)
_no_json: set[str] = set()                 # response_format을 받지 않는 제공자
_lock = threading.Lock()
STATS: dict[str, dict[str, int]] = {}
# 앱 안에서 직접 넣은 제공자(Base URL + 키). 저장소 밖, 권한 600. 값은 어디에도 다시 내보내지 않는다.
PROVIDER_FILE = config.STATE_DIR / "provider.json"


def _initial_mode() -> str:
    if not PROVIDER_FILE.exists():
        return "env"
    try:
        chosen = json.loads((config.STATE_DIR / "settings.json").read_text(encoding="utf-8")).get("provider")
    except Exception:
        chosen = None
    return "file" if chosen in ("custom-saved", "local") or not os.environ.get("OPENAI_API_KEY") else "env"


def _files_stamp() -> tuple:
    out = []
    for f in (PROVIDER_FILE, config.STATE_DIR / "settings.json"):
        try:
            out.append(f.stat().st_mtime)
        except OSError:
            out.append(None)
    return tuple(out)


_mode = _initial_mode()


def use_env() -> None:
    global _client, _mode
    _client, _mode = None, "env"


def use_file() -> None:
    global _client, _mode
    _client, _mode = None, "file"


def save_provider(base_url: str, api_key: str) -> None:
    tmp = PROVIDER_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"base_url": base_url, "api_key": api_key}), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(PROVIDER_FILE)


def forget_provider() -> None:
    try:
        PROVIDER_FILE.unlink()
    except OSError:
        pass
    use_env()


def client() -> OpenAI:
    global _client, _mode, _stamp
    stamp = _files_stamp()
    if _stamp is not None and stamp != _stamp:               # 설정이 바뀌었다 → 고른 제공자를 다시 읽는다
        _client, _mode = None, _initial_mode()
    _stamp = stamp
    if _client is None:
        if _mode == "file":
            d = json.loads(PROVIDER_FILE.read_text(encoding="utf-8"))
            _client = OpenAI(api_key=d.get("api_key") or "local", base_url=d["base_url"], timeout=60, max_retries=1)
        else:
            _client = OpenAI(timeout=60, max_retries=1)  # OPENAI_API_KEY / OPENAI_BASE_URL
    return _client


def _create(model: str, messages: list, max_tokens: int, temperature: float, json_mode: bool):
    """Qwen에는 지금까지와 똑같이 보낸다. 다른 제공자가 Qwen 전용 인자나 response_format을 400류로 거절하면
    그 인자 없이 한 번 다시 보내고, 그 제공자에는 다음부터 붙이지 않는다."""
    c = client()
    base = str(c.base_url)
    qwen = model.lower().startswith("qwen")

    def send(thinking: bool, as_json: bool):
        kw: dict = {}
        if as_json:
            kw["response_format"] = {"type": "json_object"}
        if thinking:
            kw["extra_body"] = {"enable_thinking": False}
        return c.chat.completions.create(model=model, messages=messages, max_tokens=max_tokens,
                                         temperature=temperature, **kw)

    thinking = qwen or base not in _plain
    as_json = json_mode and (qwen or base not in _no_json)
    try:
        return send(thinking, as_json)
    except APIStatusError as e:
        if qwen or e.status_code not in (400, 404, 415, 422, 501) or not (thinking or as_json):
            raise
    if thinking:
        try:
            r = send(False, as_json)
            _plain.add(base)
            return r
        except APIStatusError as e:
            if e.status_code not in (400, 404, 415, 422, 501) or not as_json:
                raise
    r = send(False, False)
    _plain.add(base)
    _no_json.add(base)
    return r


def chat(model: str, system: str, user: str, max_tokens: int = 800, temperature: float = 0.2,
         json_mode: bool = False) -> str:
    """한 번 묻고 글을 받는다. 추론은 끈다(느리고 비싸다)."""
    t0 = time.time()
    r = _create(model, [{"role": "system", "content": system}, {"role": "user", "content": user}],
                max_tokens, temperature, json_mode)
    with _lock:
        s = STATS.setdefault(model, {"calls": 0, "in": 0, "out": 0, "ms": 0})
        s["calls"] += 1
        if r.usage:
            s["in"] += r.usage.prompt_tokens or 0
            s["out"] += r.usage.completion_tokens or 0
        s["ms"] += int((time.time() - t0) * 1000)
    trace.qwen(trace.take_label(_role_label(model)), model, time.time() - t0)
    return r.choices[0].message.content or ""


_HAN = re.compile(r"[\u4e00-\u9fff]")


def parse_json(text: str):
    """모델이 낸 글에서 JSON을 꺼낸다. 못 꺼내면 None."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"[\[{].*[\]}]", text, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            return None
    return None


def chat_json(model: str, system: str, user: str, max_tokens: int = 800, temperature: float = 0.2) -> dict | None:
    """JSON 객체로 답을 받는다. 실패하면 None. 모델이 배열만 내면 흔히 쓰는 키로 감싼다."""
    try:
        out = chat(model, system, user, max_tokens=max_tokens, temperature=temperature, json_mode=True)
    except Exception:
        out = chat(model, system, user, max_tokens=max_tokens, temperature=temperature)
    if _HAN.search(out) and not _HAN.search(user):
        # 한국어 답에 한자·중국어가 섞여 나오는 일이 있다. 입력에 없던 한자면 한 번만 다시 받는다.
        try:
            again = chat(model, system + "\n답은 한국어(한글)로만 쓴다. 한자나 중국어를 섞지 않는다.", user,
                         max_tokens=max_tokens, temperature=temperature, json_mode=True)
            if parse_json(again) is not None:
                out = again
        except Exception:
            pass
    res = parse_json(out)
    if isinstance(res, list):
        return {k: res for k in ("items", "lines", "questions", "names", "picks")}
    return res if isinstance(res, dict) else None
