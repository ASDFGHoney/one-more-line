"""앱이 쓰는 바깥 도구 가운데, 앱이 스스로 마련하는 것.

공개 링크는 cloudflared 임시 터널로 연다. cloudflared가 이 맥에 없으면 Cloudflare의 공식 GitHub 릴리스에서
고정한 버전을 받아 앱 폴더(`<SHARE_ROOT>/bin`)에 둔다. 받은 묶음은 아래 sha256과 대조하고, 다르면 쓰지 않는다.
받지 못해도 공개는 된다: macOS에 들어 있는 ssh로 localhost.run을 쓴다.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import platform
import shutil
import subprocess
import tarfile
import threading
import urllib.request
from pathlib import Path

from . import config

BIN_DIR = config.SHARE_ROOT / "bin"
CF_VERSION = "2026.12.0"                       # 고정한다. 최신을 따라가지 않는다
CF_SHA256 = {                                   # 릴리스에 공개된 값과, 직접 받아 계산한 값이 같음을 확인했다
    "arm64": "898c3fbb9660b56c1badc03e9cb978e9c503c206dc9ce611126da681de726d60",
    "amd64": "09d1bf18ac1659e14d008e4111be2e312b0227173ace39f96219c8e1fa3bf5a7",
}
CF_URL = "https://github.com/cloudflare/cloudflared/releases/download/{version}/cloudflared-darwin-{arch}.tgz"
CF_MAX_BYTES = 80 * 1024 * 1024
SSH = "/usr/bin/ssh"

_lock = threading.Lock()
_cf: dict = {"state": "idle", "detail": ""}    # idle | downloading | ready | failed | unsupported


def cloudflared() -> str | None:
    """쓸 수 있는 cloudflared 경로. 이 맥에 이미 있으면 그것을, 없으면 앱이 받아 둔 것을 쓴다."""
    return shutil.which("cloudflared")          # config가 PATH에 앱 폴더와 흔한 설치 폴더를 더해 둔다


def ssh() -> str | None:
    return SSH if os.access(SSH, os.X_OK) else shutil.which("ssh")


def _arch() -> str | None:
    if platform.system() != "Darwin":
        return None
    return {"arm64": "arm64", "x86_64": "amd64"}.get(platform.machine())


def _fetch_cloudflared() -> None:
    arch = _arch()
    if arch is None:
        _cf.update(state="unsupported", detail="이 운영체제용 묶음은 받지 않습니다")
        return
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    part, new, final = BIN_DIR / "cloudflared.tgz.part", BIN_DIR / "cloudflared.new", BIN_DIR / "cloudflared"
    try:
        digest, size = hashlib.sha256(), 0
        req = urllib.request.Request(CF_URL.format(version=CF_VERSION, arch=arch), headers={"User-Agent": "curl/8"})
        with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as out:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                size += len(chunk)
                if size > CF_MAX_BYTES:
                    raise ValueError("묶음이 예상보다 큽니다")
                digest.update(chunk)
                out.write(chunk)
        if not hmac.compare_digest(digest.hexdigest(), CF_SHA256[arch]):
            raise ValueError("받은 파일이 공개된 sha256과 다릅니다")
        with tarfile.open(part, "r:gz") as tar:              # 이름이 정확히 cloudflared인 보통 파일 하나만 꺼낸다
            member = next((m for m in tar.getmembers() if m.name == "cloudflared" and m.isfile()), None)
            if member is None or member.size > 200 * 1024 * 1024:
                raise ValueError("묶음에서 실행 파일을 찾지 못했습니다")
            src = tar.extractfile(member)
            with open(new, "wb") as out:
                shutil.copyfileobj(src, out)
        os.chmod(new, 0o755)
        subprocess.run(["/usr/bin/xattr", "-d", "com.apple.quarantine", str(new)], capture_output=True)
        ran = subprocess.run([str(new), "--version"], capture_output=True, text=True, timeout=30)
        if ran.returncode != 0 or CF_VERSION not in ran.stdout:
            raise ValueError("받은 파일이 실행되지 않습니다")
        new.replace(final)
        _cf.update(state="ready", detail="")
    except Exception as e:  # noqa: BLE001
        why = str(e) if isinstance(e, ValueError) else "내려받지 못했습니다"
        _cf.update(state="failed", detail=why)
    finally:
        for f in (part, new):
            try:
                f.unlink()
            except OSError:
                pass


def ensure_cloudflared(retry: bool = False) -> None:
    """cloudflared가 없으면 뒤에서 받는다. 요청을 막지 않는다."""
    with _lock:
        if cloudflared():
            _cf.update(state="ready", detail="")
            return
        if _cf["state"] == "downloading" or (_cf["state"] in ("failed", "unsupported") and not retry):
            return
        _cf.update(state="downloading", detail="")
        threading.Thread(target=_fetch_cloudflared, daemon=True).start()


def share_ready() -> dict:
    """공개 준비 상태. 화면에는 사용자가 할 일이 아니라 앱이 지금 하는 일을 보여 준다."""
    if cloudflared():
        return {"ready": True, "via": "cloudflared", "working": False, "text": "공개 준비됨"}
    has_ssh = bool(ssh())
    if _cf["state"] == "downloading":
        return {"ready": has_ssh, "via": "localhost.run" if has_ssh else None, "working": True,
                "text": ("공개 준비됨 · " if has_ssh else "") + "터널 도구(cloudflared)를 받는 중입니다"}
    if has_ssh:
        return {"ready": True, "via": "localhost.run", "working": False,
                "text": "공개 준비됨 · 이 맥의 ssh로 엽니다"}
    return {"ready": False, "via": None, "working": False,
            "text": "공개 링크를 열 방법을 찾지 못했습니다. 이 맥에서 여는 주소는 쓸 수 있습니다"}
