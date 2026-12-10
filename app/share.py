"""공개 상태(어느 RAG를, 어떤 비밀번호로), 입장 토큰, 열람 기록, 임시 터널.

채용 담당자 서버는 이 파일의 읽기 함수만 쓴다. 터널을 띄우는 쪽은 지원자 앱이다.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import threading
import time
import urllib.request
from datetime import datetime

from . import config, tools

TUNNEL_PID = config.STATE_DIR / "tunnel.pid"
TUNNEL_LOG = config.STATE_DIR / "tunnel.log"
TUNNEL_META = config.STATE_DIR / "tunnel.json"  # 어떤 서비스로, 어느 단계인지
_URL_RE = re.compile(r"https://[a-z0-9.-]+\.(?:trycloudflare\.com|lhr\.life)")
_gen = 0  # 터널 시작 세대(stop_tunnel이 올리면 이전 재시도는 멈춘다)
_log_lock = threading.Lock()
_share_cache: dict = {"mtime": None, "data": {}}


def now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


# ---------- 공개 상태 ----------

def load() -> dict:
    try:
        m = config.SHARE_FILE.stat().st_mtime
    except OSError:
        return {}
    if _share_cache["mtime"] != m:
        try:
            _share_cache["data"] = json.loads(config.SHARE_FILE.read_text(encoding="utf-8"))
        except Exception:
            _share_cache["data"] = {}
        _share_cache["mtime"] = m
    return _share_cache["data"]


def _save(data: dict) -> None:
    tmp = config.SHARE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(config.SHARE_FILE)


def _hash(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000).hex()


def start(rag_id: str, rag_name: str, password: str, display_name: str, role_line: str) -> dict:
    salt = secrets.token_bytes(16)
    data = {
        "active": True, "rag_id": rag_id, "rag_name": rag_name,
        "display_name": (display_name or "지원자").strip()[:30], "role_line": (role_line or "").strip()[:60],
        "salt": salt.hex(), "pw_hash": _hash(password, salt), "token_key": secrets.token_hex(32),
        "created_at": now(),
    }
    _save(data)
    return data


def stop() -> None:
    data = dict(load())
    if data:
        data["active"] = False
        data.pop("pw_hash", None)
        data.pop("token_key", None)
        _save(data)
    stop_tunnel()


def verify_password(password: str) -> bool:
    d = load()
    if not d.get("active") or not d.get("pw_hash"):
        return False
    return hmac.compare_digest(_hash(password, bytes.fromhex(d["salt"])), d["pw_hash"])


def norm_affiliation(a: str) -> str:
    return re.sub(r"\s+", " ", (a or "")).strip()[:40]


def make_token(affiliation: str, hours: int = 12) -> str:
    d = load()
    body = json.dumps({"a": affiliation, "e": int(time.time()) + hours * 3600, "r": d.get("rag_id")},
                      ensure_ascii=False).encode()
    sig = hmac.new(bytes.fromhex(d["token_key"]), body, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(body).decode().rstrip("=") + "." + base64.urlsafe_b64encode(sig).decode().rstrip("=")


def check_token(token: str) -> str | None:
    """맞으면 소속을 돌려준다."""
    d = load()
    if not d.get("active") or not d.get("token_key") or not token or "." not in token:
        return None
    try:
        b, s = token.split(".", 1)
        body = base64.urlsafe_b64decode(b + "=" * (-len(b) % 4))
        sig = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
        good = hmac.new(bytes.fromhex(d["token_key"]), body, hashlib.sha256).digest()
        if not hmac.compare_digest(sig, good):
            return None
        p = json.loads(body)
        if p.get("e", 0) < time.time() or p.get("r") != d.get("rag_id"):
            return None
        return p.get("a") or None
    except Exception:
        return None


# ---------- 열람 기록(JSONL) ----------

def log_access(affiliation: str, kind: str, question: str = "", found: bool | None = None, ip: str = "") -> None:
    d = load()
    row = {"ts": now(), "rag_id": d.get("rag_id"), "affiliation": affiliation, "kind": kind,
           "question": (question or "")[:500], "found": found, "ip": ip}
    with _log_lock:
        with open(config.ACCESS_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        try:
            os.chmod(config.ACCESS_LOG, 0o600)
        except OSError:
            pass


def read_access() -> list[dict]:
    try:
        lines = config.ACCESS_LOG.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for ln in lines[-2000:]:
        try:
            out.append(json.loads(ln))
        except Exception:
            continue
    return out


COUNTED = ("질문", "면접 질문", "공고 맞춤")


def used_questions(affiliation: str) -> int:
    d = load()
    since, rag = d.get("created_at", ""), d.get("rag_id")
    key = affiliation.lower()
    return sum(1 for r in read_access()
               if r.get("kind") in COUNTED and r.get("rag_id") == rag and r.get("ts", "") >= since
               and (r.get("affiliation") or "").lower() == key)


def remaining(affiliation: str) -> int:
    return max(0, config.QUESTION_LIMIT - used_questions(affiliation))


def total_used() -> int:
    d = load()
    since, rag = d.get("created_at", ""), d.get("rag_id")
    return sum(1 for r in read_access()
               if r.get("kind") in COUNTED and r.get("rag_id") == rag and r.get("ts", "") >= since)


# ---------- 임시 터널(지원자 앱이 띄운다): cloudflared, 안 되면 localhost.run ----------

def _tunnel_pid() -> int | None:
    try:
        pid = int(TUNNEL_PID.read_text().strip())
        os.kill(pid, 0)
        return pid
    except Exception:
        return None


def _meta() -> dict:
    try:
        return json.loads(TUNNEL_META.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _set_meta(**kw) -> None:
    TUNNEL_META.write_text(json.dumps(kw, ensure_ascii=False), encoding="utf-8")


def _kill(pid: int | None) -> None:
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def _spawn(via: str) -> subprocess.Popen:
    """채용 담당자 포트만 연다. 서버를 다시 띄워도 주소가 유지되게 따로 떼어 띄운다."""
    target = f"{config.RECRUITER_HOST}:{config.RECRUITER_PORT}"
    if via == "cloudflared":
        cmd = [tools.cloudflared() or "cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://{target}"]
    else:                                                   # 처음 붙을 때도 묻지 않고(accept-new, BatchMode) 간다
        cmd = [tools.ssh() or "ssh", "-T", "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=30",
               "-o", "ExitOnForwardFailure=yes", "-o", "BatchMode=yes",
               "-R", f"80:{target}", "nokey@localhost.run"]
    with open(TUNNEL_LOG, "w", encoding="utf-8") as log:
        p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             start_new_session=True)
    TUNNEL_PID.write_text(str(p.pid))
    return p


def _log_text() -> str:
    try:
        return TUNNEL_LOG.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _answers(url: str, gen: int, wait: float = 25) -> bool:
    """받은 주소로 채용 담당자 웹이 실제로 열리는지 본다(주소만 나오고 막혀 있는 때가 있다)."""
    end = time.time() + wait
    while time.time() < end and gen == _gen:
        try:
            req = urllib.request.Request(url + "/", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(3)
    return False


def _try(via: str, gen: int, wait: float = 40) -> str:
    """터널 하나를 띄운다. up = 주소가 나왔고 열린다, dead = 주소는 나왔지만 열리지 않는다, fail = 주소를 받지 못했다.
    up이 아니면 프로세스를 정리한다."""
    p = _spawn(via)
    end = time.time() + wait
    while time.time() < end and gen == _gen:
        m = _URL_RE.search(_log_text())
        if m:
            if _answers(m.group(0), gen):
                return "up"
            _kill(p.pid)
            return "dead"
        if p.poll() is not None:
            break
        time.sleep(1)
    _kill(p.pid)
    return "fail"


def _run_tunnel(gen: int) -> None:
    """cloudflared를 최대 3번(대기 10초·20초) 시도하고, 모두 실패하거나 받은 주소가 열리지 않으면
    localhost.run으로 넘어간다."""
    waits, quota, blocked = (10, 20), False, False
    have = bool(tools.cloudflared())                        # 없으면 앱이 뒤에서 받는 중이다 → 이번에는 ssh로 연다
    for i in range(3 if have else 0):
        _set_meta(via="cloudflared", phase="trying", attempt=i + 1)
        got = _try("cloudflared", gen)
        if got == "up":
            _set_meta(via="cloudflared", phase="up")
            return
        if gen != _gen:
            return
        if got == "dead":                                   # 주소는 받았는데 열리지 않는다 → 다시 받아도 같다
            blocked = True
            break
        quota = quota or "429" in _log_text()
        if i < 2:
            at = datetime.fromtimestamp(time.time() + waits[i]).strftime("%H:%M:%S")
            why = "Cloudflare 임시 터널 발급 한도 때문에 거절됐습니다" if quota else "cloudflared가 주소를 받지 못했습니다"
            _set_meta(via="cloudflared", phase="retry", error=f"{why}. {at}에 다시 시도합니다({i + 1}/3).")
            time.sleep(waits[i])
            if gen != _gen:
                return
    if have:
        _set_meta(via="localhost.run", phase="retry",
                  error=("Cloudflare 터널 주소가 열리지 않아" if blocked else "Cloudflare 터널이 계속 실패해")
                  + " localhost.run으로 바꿔 시도합니다.")
    else:
        _set_meta(via="localhost.run", phase="trying", attempt=1)
    if _try("localhost.run", gen) == "up":
        _set_meta(via="localhost.run", phase="up")
        return
    if gen == _gen:
        why = ("" if not have else "Cloudflare 터널 주소가 열리지 않았고 " if blocked else
               "Cloudflare 임시 터널 발급 한도(429)가 풀리지 않았고 " if quota else "cloudflared가 연결되지 않았고 ")
        _set_meta(via="localhost.run", phase="error",
                  error=f"{why}localhost.run{'도' if have else '에'} 연결되지 않았습니다. "
                        "잠시 뒤 공개를 다시 시작하거나 네트워크를 바꿔 주세요.")


def start_tunnel() -> None:
    """요청을 막지 않도록 백그라운드 스레드에서 터널을 띄운다."""
    global _gen
    busy = _meta().get("phase") in ("trying", "retry") and time.time() - TUNNEL_META.stat().st_mtime < 120
    if _tunnel_pid() or busy:  # 앱이 재시작돼 멈춘 옛 시도는 120초 뒤 무시한다
        return
    tools.ensure_cloudflared(retry=True)                    # 없으면 뒤에서 받는다. 이번 공개는 기다리지 않는다
    if not tools.cloudflared() and not tools.ssh():
        raise FileNotFoundError("tunnel")
    _gen += 1
    TUNNEL_PID.unlink(missing_ok=True)  # 지난 시도의 찌꺼기를 치운다
    TUNNEL_LOG.write_text("", encoding="utf-8")
    _set_meta(via="cloudflared" if tools.cloudflared() else "localhost.run", phase="trying", attempt=1)
    threading.Thread(target=_run_tunnel, args=(_gen,), daemon=True).start()


def stop_tunnel() -> None:
    global _gen
    _gen += 1  # 돌고 있는 재시도 스레드를 멈춘다
    _kill(_tunnel_pid())
    for f in (TUNNEL_PID, TUNNEL_META):
        try:
            f.unlink()
        except OSError:
            pass


def tunnel_state() -> tuple[str, str | None, str | None]:
    """(off|starting|up|error, 공개 주소, 오류)"""
    pid, meta = _tunnel_pid(), _meta()
    text = _log_text()
    try:
        age = time.time() - TUNNEL_LOG.stat().st_mtime
    except OSError:
        age = 0
    m = _URL_RE.search(text)
    if pid and m and meta.get("phase") == "up":            # 주소가 실제로 열리는 것까지 확인한 뒤에만 보여 준다
        return "up", m.group(0), None
    if meta.get("phase") == "error":
        return "error", None, meta.get("error")
    if meta.get("phase") == "trying" and not pid:
        return "starting", None, None
    if meta.get("phase") == "retry":  # 다시 시도하는 동안에도 사유를 보여 준다
        return "starting", None, meta.get("error")
    if pid:
        if age > 60:
            return "error", None, "터널이 주소를 받지 못했습니다(네트워크를 확인해 주세요)"
        return "starting", None, None
    if TUNNEL_PID.exists():
        tail = " ".join(text.strip().splitlines()[-2:])[-300:]
        return "error", None, "터널이 종료되었습니다: " + tail
    return "off", None, None


def public_view() -> dict:
    d = load()
    state, url, err = tunnel_state()
    return {
        "active": bool(d.get("active")), "rag_id": d.get("rag_id") if d.get("active") else None,
        "rag_name": d.get("rag_name", ""), "display_name": d.get("display_name", "지원자"),
        "role_line": d.get("role_line", ""),
        "local_url": f"http://{config.RECRUITER_HOST}:{config.RECRUITER_PORT}",
        "public_url": url, "tunnel": state, "tunnel_error": err,
        "tunnel_via": _meta().get("via") if state != "off" else None,
        "ready": tools.share_ready(),
    }
