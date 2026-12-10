"""AutoRAG 사서(`autorag search`)에게 필터된 RAG 홈을 조사시키고 결과 글을 받는다."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import time

from . import config, llm, ragview, trace

MAX_CHARS = 2500


def _provider() -> tuple[str, str]:
    """(Base URL, 키). 앱에 저장한 제공자가 있으면 그것을, 없으면 환경 변수를 쓴다."""
    if llm._api_mode() == "file":                           # CLI 제공자를 골랐어도 사서는 API 제공자로 돈다
        d = json.loads(llm.PROVIDER_FILE.read_text(encoding="utf-8"))
        return d["base_url"], d["api_key"]
    return os.environ.get("OPENAI_BASE_URL", ""), os.environ.get("OPENAI_API_KEY", "")


def _config_path(home: Path, base: str) -> Path:
    """사서용 설정은 RAG 홈 밖(state/librarian)에 둔다. 키는 담지 않고 환경 변수 이름만 적는다."""
    d = config.STATE_DIR / "librarian"
    d.mkdir(exist_ok=True)
    path = d / f"{home.name}.json"
    cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
    model = {"provider": "qwen", "api": "openai-completions", "baseUrl": base, "apiKeyEnv": "OPENAI_API_KEY"}
    cfg["model"] = {**model, "id": config.MODEL_JUDGE}
    cfg["jev"] = {"backend": "sllm", "sllm": {"model": {**model, "id": config.MODEL_JUDGE}}}
    cfg["queryDecomposition"] = False
    cfg["webSearch"] = {"enabled": False}
    path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def _parse(out: str) -> str:
    """stdout은 진행 줄(NDJSON) 뒤에 결과 JSON({"answer", "results"})이 온다."""
    dec = json.JSONDecoder()
    i = out.find('{\n')
    while i != -1:
        try:
            obj, _ = dec.raw_decode(out, i)
            if isinstance(obj, dict) and isinstance(obj.get("answer"), str):
                return obj["answer"].strip()
        except ValueError:
            pass
        i = out.find('{\n', i + 1)
    return ""


def search(home: Path, question: str, timeout: int = 150) -> str:
    """사서의 조사 결과(평문)를 돌려준다. 실패·시간 초과면 "". 예외를 내지 않는다."""
    try:
        base, key = _provider()
        q = ragview.clean_query(question)
        if not (base and key and q):
            return ""
        env = ragview.autorag_env(home, _config_path(home, base))
        env["OPENAI_API_KEY"] = key
        t0 = time.time()
        p = subprocess.run([config.AUTORAG_BIN, "search", q, "--json", "--permission-mode", "readonly"],
                           env=env, cwd=str(home), capture_output=True, text=True, timeout=timeout)
        if p.returncode != 0:
            trace.autorag("사서", "autorag search", "실패", time.time() - t0)
            return ""
        text = _parse(p.stdout)[:MAX_CHARS]
        trace.autorag("사서", "autorag search", f"사서 모델 {config.MODEL_JUDGE} · 조사 결과 {len(text):,}자", time.time() - t0)
        return text
    except subprocess.TimeoutExpired:
        trace.autorag("사서", "autorag search", f"{timeout}초 안에 끝나지 않음", float(timeout))
        return ""
    except Exception:
        return ""
