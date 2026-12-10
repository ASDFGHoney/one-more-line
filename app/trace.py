"""실제로 부른 것만 적는 호출 기록. 화면에 그대로 보여 준다.

AutoRAG Agent 명령과 Qwen 호출이 끝날 때마다 한 줄씩 쌓는다. 명령 이름, 모델 이름, 걸린 시간, 돌아온 조각 수·판정 점수만
적고 Base URL·키·경로·토큰·질문 내용은 넣지 않는다.
"""
from __future__ import annotations

import contextvars

_cur: contextvars.ContextVar[list | None] = contextvars.ContextVar("oml_trace", default=None)
_label: contextvars.ContextVar[str | None] = contextvars.ContextVar("oml_trace_label", default=None)


def begin(seed: list | None = None) -> list:
    """이 스레드(요청)의 기록을 새로 시작한다. seed는 앞 단계에서 이미 쌓은 줄."""
    steps = list(seed or [])
    _cur.set(steps)
    return steps


def current() -> list | None:
    return _cur.get()


def add(tool: str, text: str) -> None:
    steps = _cur.get()
    if steps is not None:
        steps.append({"tool": tool, "text": text})


def autorag(label: str, command: str, detail: str, seconds: float) -> None:
    add("AutoRAG", f"{label} AutoRAG Agent · {command}" + (f" · {detail}" if detail else "") + f" · {seconds:.1f}초")


def llm_name(model: str) -> str:
    """화면에 적는 제공자 이름: Qwen 모델이면 Qwen, 다른 모델(로컬 모델 등)이면 LLM."""
    return "Qwen" if str(model).lower().startswith("qwen") else "LLM"


def qwen(label: str, model: str, seconds: float | None, detail: str = "") -> None:
    add(llm_name(model), f"{label} {model}" + (f" {detail}" if detail else "")
        + (f" · {seconds:.1f}초" if seconds is not None else " · 저장된 결과"))


def label(text: str | None) -> None:
    """다음 Qwen 호출 한 번에 붙일 쓰임새 이름."""
    _label.set(text)


def take_label(default: str) -> str:
    v = _label.get()
    _label.set(None)
    return v or default


def note_last(detail: str) -> None:
    """방금 쌓은 줄에 결과(점수 등)를 덧붙인다."""
    steps = _cur.get()
    if steps and steps[-1]["tool"] == "Qwen" and " · " in steps[-1]["text"]:
        head, tail = steps[-1]["text"].rsplit(" · ", 1)
        steps[-1]["text"] = f"{head} {detail} · {tail}"
