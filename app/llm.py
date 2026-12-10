"""LLM 호출. 기본은 Qwen(OpenAI 호환)이고 로컬 모델 서버도 된다. 지원자 앱에서는 이 맥에 로그인된
Claude Code CLI를 도구를 모두 끈 채로 부를 수도 있다(채용 담당자 서버는 CLI를 쓰지 않는다). 호출 수를 세어 둔다."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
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


CLI_LABEL = "Claude Code CLI"
CLI_MODEL = "sonnet"                       # CLI에 넘기는 모델 별칭(환경 변수 CLI_MODEL로 바꿀 수 있다)
_api_only = False                          # 채용 담당자 서버는 True: 인터넷에서 온 글이 에이전트 CLI에 닿지 않게 한다


class ProviderUnavailable(RuntimeError):
    """쓸 수 있는 제공자가 없다."""


def forbid_cli() -> None:
    """이 프로세스에서는 CLI 제공자를 쓰지 않는다(API 키나 로컬 모델만)."""
    global _api_only
    _api_only = True


def _chosen() -> str:
    try:
        return str(json.loads((config.STATE_DIR / "settings.json").read_text(encoding="utf-8")).get("provider") or "")
    except Exception:
        return ""


def _initial_mode() -> str:
    chosen = _chosen()
    if chosen.startswith("cli-"):
        return "cli"
    if not PROVIDER_FILE.exists():
        return "env"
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


def use_cli() -> None:
    global _client, _mode
    _client, _mode = None, "cli"


def reload() -> None:
    """저장된 선택대로 되돌린다."""
    global _client, _mode
    _client, _mode = None, _initial_mode()


def _refresh() -> None:
    global _client, _mode, _stamp
    stamp = _files_stamp()
    if _stamp is not None and stamp != _stamp:               # 설정이 바뀌었다 → 고른 제공자를 다시 읽는다
        _client, _mode = None, _initial_mode()
    _stamp = stamp


def _api_mode() -> str | None:
    """CLI를 골랐을 때 API로 불러야 하는 호출이 쓸 제공자: 저장해 둔 API·로컬 제공자, 없으면 .env의 키."""
    if _mode != "cli":
        return _mode
    has_env = bool(os.environ.get("OPENAI_API_KEY") and os.environ.get("OPENAI_BASE_URL"))
    if PROVIDER_FILE.exists() and (config.MODELS_FILE.exists() or not has_env):
        return "file"
    return "env" if has_env else None


def api_available() -> bool:
    _refresh()
    return _api_mode() is not None


def provider_name() -> str:
    """지금 고른 제공자를 화면에 적을 이름."""
    _refresh()
    return CLI_LABEL if _mode == "cli" and not _api_only else config.model("judge")


def cli_path() -> str | None:
    return shutil.which("claude")


def cli_chat(system: str, user: str, timeout: int = 120) -> tuple[str, str]:
    """이 맥에 로그인된 Claude Code CLI를 한 번 부른다. 내장 도구·MCP·사용자 설정·세션 저장을 모두 끄고,
    빈 임시 폴더에서, PATH·HOME 같은 최소 환경만 주어 띄운다(.env의 키는 넘기지 않는다).
    사용자 글은 표준 입력으로 준다. (답, 실제로 쓴 모델 이름)을 돌려준다."""
    exe = cli_path()
    if not exe:
        raise ProviderUnavailable("Claude Code CLI를 찾지 못했습니다.")
    model = os.environ.get("CLI_MODEL", "").strip() or CLI_MODEL
    cmd = [exe, "-p", "--output-format", "json", "--system-prompt", system, "--tools", "", "--strict-mcp-config",
           "--setting-sources", "", "--no-session-persistence", "--disable-slash-commands", "--model", model]
    env = {k: os.environ[k] for k in ("PATH", "HOME", "USER", "LANG", "TMPDIR") if k in os.environ}
    with tempfile.TemporaryDirectory(prefix="oml-cli-") as cwd:
        p = subprocess.run(cmd, input=user, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env)
    try:
        d = json.loads(p.stdout)
    except Exception:
        d = {}
    if p.returncode != 0 or d.get("is_error") or not isinstance(d.get("result"), str):
        raise RuntimeError("Claude Code CLI가 답하지 못했습니다.")
    return d["result"], next(iter(d.get("modelUsage") or {}), model)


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
    global _client
    _refresh()
    if _client is None:
        mode = _api_mode()
        if mode is None:
            raise ProviderUnavailable("API 키나 로컬 모델 제공자가 없습니다.")
        if mode == "file":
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
         json_mode: bool = False, api_only: bool = False) -> str:
    """한 번 묻고 글을 받는다. 추론은 끈다(느리고 비싸다).
    api_only: 바깥에서 들어온 글을 다루는 호출은 True로 불러 CLI 제공자를 쓰지 않게 한다."""
    t0 = time.time()
    _refresh()
    if _mode == "cli" and not (api_only or _api_only):
        text, used = cli_chat(system, user)
        with _lock:
            s = STATS.setdefault(used, {"calls": 0, "in": 0, "out": 0, "ms": 0})
            s["calls"] += 1
            s["ms"] += int((time.time() - t0) * 1000)
        trace.add(CLI_LABEL, f"{trace.take_label(_role_label(model))} claude ({used}) · {time.time() - t0:.1f}초")
        return text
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
