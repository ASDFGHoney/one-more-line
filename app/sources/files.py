"""문서 파일 출처(등급 C, 자기 기록): 이 맥의 문서·데스크톱·다운로드 폴더에 쌓인 PDF·PPT·엑셀·워드·한글·글 파일.

- 파일을 읽는 일은 AutoRAG가 한다. 전용 AUTORAG_HOME에 세 폴더를 `--search-paths`로 주고
  `autorag lite refresh --method parsed`로 AutoRAG의 문서 파서(kordoc 등)가 만든 사본(parsed mirror)을 쓴다.
  글 파일(.md·.txt)은 AutoRAG도 그대로 색인하므로 그대로 읽는다.
- 원본 파일은 고치지 않는다. 읽은 사본과 목록은 저장소 밖(SOURCES_DIR/files)에만 둔다.
- 비밀번호·복구 코드·신분증처럼 보이는 파일은 이름과 내용으로 걸러 색인에서 뺀다(뺀 수는 화면에 적는다).
- 공개 RAG에는 기본으로 들어가지 않는다. 지원자가 켠 파일만, 가림을 거쳐 들어간다.

python -m app.sources.files collect|status
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from app import config

SOURCE_ID = "files"
BASE = config.SOURCES_DIR / "files"
AR_HOME = BASE / "autorag-home"
WORKSPACE = BASE / "ws"
INDEX = BASE / "index.json"
META = BASE / "meta.json"

HOME = Path.home()
ROOTS = [("문서", HOME / "Documents"), ("데스크톱", HOME / "Desktop"), ("다운로드", HOME / "Downloads")]
KINDS = {".pdf": "PDF", ".pptx": "PPT", ".xlsx": "엑셀", ".xlsm": "엑셀", ".xls": "엑셀", ".docx": "워드",
         ".hwp": "한글", ".hwpx": "한글", ".md": "글", ".txt": "글"}
KIND_ORDER = ["PDF", "PPT", "엑셀", "한글", "워드", "글"]
PLAIN = {".md", ".txt"}
MAX_BYTES = 30 * 1024 * 1024          # 파일 하나 크기 상한
MAX_CHARS = 200_000                   # 파일 하나에서 색인하는 글자 수 상한
MAX_DEPTH = 6
REFRESH_TIMEOUT = 1500

# 앱 번들·라이브러리·빌드 산출물·버전 관리 폴더는 문서가 아니다
SKIP_DIRS = {"node_modules", "Library", "__pycache__", "venv", "dist", "build", "Pods", "DerivedData",
             "site-packages", "vendor", "target"}
SKIP_SUFFIX = (".app", ".bundle", ".framework", ".xcodeproj", ".xcworkspace", ".photoslibrary", ".lproj")
# 비밀·신분 서류로 보이는 파일(이름)
SENSITIVE_NAME = re.compile(
    r"recovery|emergency[ _-]?kit|secret[ _-]?key|passw(or)?d|credential|private[ _-]?key|seed[ _-]?phrase|mnemonic|"
    r"\botp\b|backup[ _-]?code|비밀번호|복구|인증서|주민등록|등본|초본|신분증|여권|통장|가족관계|인감", re.I)
# 비밀 서류로 보이는 내용(앞부분만 본다)
SENSITIVE_TEXT = re.compile(
    r"recovery code|emergency kit|secret key|-----BEGIN [A-Z ]*PRIVATE KEY|seed phrase|recovery phrase|backup codes?|"
    r"복구 ?코드|비밀 ?키|일회용 ?코드", re.I)


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def _skip_dir(name: str) -> bool:
    return name.startswith(".") or name in SKIP_DIRS or name.endswith(SKIP_SUFFIX)


def scan() -> tuple[list[dict], list[str], list[dict]]:
    """(파일 목록, AutoRAG에 넘길 제외 폴더, 폴더별 상태). 파일 내용은 읽지 않는다."""
    files, excludes, folders = [], [], []
    seen = set()
    for label, root in ROOTS:
        try:
            os.listdir(root)
        except PermissionError:
            folders.append({"label": label, "ok": False, "note": "이 폴더를 읽을 권한이 없습니다"})
            continue
        except OSError:
            folders.append({"label": label, "ok": False, "note": "폴더가 없습니다"})
            continue
        n = 0
        for dp, dn, fn in os.walk(root):
            depth = len(Path(dp).relative_to(root).parts)
            keep = []
            for d in dn:
                if _skip_dir(d) or depth >= MAX_DEPTH or (Path(dp) / d / ".git").exists():
                    excludes.append(os.path.join(dp, d))      # 코드 저장소도 문서 폴더가 아니다
                else:
                    keep.append(d)
            dn[:] = keep
            for f in fn:
                ext = os.path.splitext(f)[1].lower()
                if ext not in KINDS or f.startswith((".", "~$")):
                    continue
                p = os.path.join(dp, f)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if (st.st_dev, st.st_ino) in seen:
                    continue
                seen.add((st.st_dev, st.st_ino))
                rel = os.path.relpath(p, root)
                folder = label + ("/" + os.path.dirname(rel) if os.path.dirname(rel) else "")
                files.append({
                    "id": "file-" + hashlib.sha1(p.encode()).hexdigest()[:14],
                    "name": unicodedata.normalize("NFC", f), "ext": ext, "kind": KINDS[ext],
                    "folder": unicodedata.normalize("NFC", folder), "size": st.st_size,
                    "date": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d"),
                    "_path": p, "_virtual": "/" + root.name + "/" + rel.replace(os.sep, "/"),
                })
                n += 1
        folders.append({"label": label, "ok": True, "note": f"파일 {n}개"})
    return files, excludes, folders


def _autorag(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    env = {**os.environ, "AUTORAG_HOME": str(AR_HOME)}
    env.pop("AUTORAG_CONFIG", None)
    return subprocess.run([config.AUTORAG_BIN, *args], capture_output=True, text=True, timeout=timeout,
                          env=env, cwd=str(BASE))


def _parse_with_autorag(excludes: list[str]) -> dict:
    """세 폴더를 AutoRAG의 parsed 색인으로 읽힌다."""
    AR_HOME.mkdir(parents=True, exist_ok=True)
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    roots = [str(r) for _, r in ROOTS if r.exists()]
    args = ["lite", "init", "--search-paths", ",".join(roots), "--workspace", str(WORKSPACE),
            "--memory-path", str(AR_HOME / "memory.json"), "--force", "--json"]
    for e in excludes:
        args += ["--exclude", e]
    t0 = time.time()
    try:
        r = _autorag(args, 60)
        if r.returncode != 0:
            return {"ok": False, "error": "autorag lite init 실패", "seconds": 0}
        r = _autorag(["lite", "refresh", "--method", "parsed", "--json"], REFRESH_TIMEOUT)
        return {"ok": r.returncode == 0, "seconds": round(time.time() - t0, 1),
                "error": "" if r.returncode == 0 else "autorag lite refresh 실패"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "seconds": round(time.time() - t0, 1), "error": f"색인이 {REFRESH_TIMEOUT}초 안에 끝나지 않았습니다"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "seconds": round(time.time() - t0, 1), "error": type(e).__name__}


def _mirror(virtual: str) -> Path | None:
    """AutoRAG가 만든 사본: parsed/files/<sha256(가상 경로)>.md"""
    d = WORKSPACE / ".autorag" / "parsed" / "files"
    for form in (None, "NFC", "NFD"):
        v = virtual if form is None else unicodedata.normalize(form, virtual)
        p = d / (hashlib.sha256(v.encode()).hexdigest() + ".md")
        if p.exists():
            return p
    return None


def _text_path(f: dict) -> Path | None:
    return Path(f["_path"]) if f["ext"] in PLAIN else _mirror(f["_virtual"])


def read_text(f: dict) -> str:
    """색인에 넣을 글. 지원자 앱의 빌드 단계만 부른다(가림은 부른 쪽이 한다)."""
    p = _text_path(f)
    if not p:
        return ""
    try:
        with open(p, "r", encoding="utf-8", errors="ignore") as fh:
            return fh.read(MAX_CHARS)
    except OSError:
        return ""


def build_index(parse: dict | None = None) -> dict:
    """목록을 다시 만든다(이미 있는 AutoRAG 사본을 읽는다)."""
    files, _, folders = scan()
    from app import resume_find                           # 이력서는 화면 2가 따로 다룬다. 색인에 넣지 않는다
    out, skipped = [], {"too_big": 0, "sensitive": 0, "unread": 0, "empty": 0, "resume": 0, "duplicate": 0}
    seen_text = set()
    for f in sorted(files, key=lambda x: (len(x["name"]), x["name"])):
        if f["size"] > MAX_BYTES:
            skipped["too_big"] += 1
            continue
        if SENSITIVE_NAME.search(f["name"]):
            skipped["sensitive"] += 1
            continue
        text = read_text(f)
        if not text.strip():
            skipped["unread" if f["ext"] not in PLAIN else "empty"] += 1
            continue
        if SENSITIVE_TEXT.search(text[:6000]):
            skipped["sensitive"] += 1
            continue
        if resume_find.NAME_RE.search(f["name"]) or resume_find._looks_like_resume(text):
            skipped["resume"] += 1
            continue
        digest = hashlib.sha1(" ".join(text.split()).encode()).hexdigest()
        if digest in seen_text:                              # 같은 내용의 사본
            skipped["duplicate"] += 1
            continue
        seen_text.add(digest)
        out.append({**f, "chars": len(text), "capped": len(text) >= MAX_CHARS})
    by_kind = {k: sum(1 for f in out if f["kind"] == k) for k in KIND_ORDER}
    meta = {"count": len(out), "by_kind": by_kind, "skipped": skipped, "folders": folders,
            "chars": sum(f["chars"] for f in out), "found": len(files),
            "limits": {"max_mb": MAX_BYTES // (1024 * 1024), "max_chars": MAX_CHARS, "max_depth": MAX_DEPTH},
            "parse": parse or (_read(META, {}).get("parse") or {}), "at": int(time.time())}
    _write(INDEX, out)
    _write(META, meta)
    return meta


def collect() -> dict:
    _, excludes, _ = scan()
    parse = _parse_with_autorag(excludes)
    return build_index(parse)


_job: dict = {"thread": None, "started": 0.0}
_job_lock = threading.Lock()


def start_collect() -> None:
    """뒤에서 한 번만 돌린다(첫 구동: 파일 수는 바로 보여 주고, 읽기는 뒤에서 한다)."""
    with _job_lock:
        t = _job["thread"]
        if t and t.is_alive():
            return
        _job["started"] = time.time()
        _job["thread"] = threading.Thread(target=collect, daemon=True)
        _job["thread"].start()


def collecting() -> bool:
    t = _job["thread"]
    return bool(t and t.is_alive())


def progress() -> dict:
    """AutoRAG가 적는 진행 파일에서 숫자만 읽는다."""
    p = _read(WORKSPACE / ".autorag" / "refresh-progress.json", {})
    d = WORKSPACE / ".autorag" / "parsed" / "files"
    try:
        done = sum(1 for _ in d.iterdir())
    except OSError:
        done = 0
    return {"state": p.get("state"), "parsed": done, "seconds": round(time.time() - _job["started"]) if _job["started"] else 0}


def wait(report=None, timeout: int = REFRESH_TIMEOUT) -> None:
    """읽는 중이면 끝날 때까지 기다린다(RAG 만들기가 부른다)."""
    t0 = time.time()
    while collecting() and time.time() - t0 < timeout:
        if report:
            report(f"문서 파일을 AutoRAG로 읽는 중 · {progress()['parsed']}개 읽음")
        time.sleep(3)


def quick() -> dict:
    """내용을 읽기 전에 파일 수만 센다."""
    files, _, folders = scan()
    files = [f for f in files if f["size"] <= MAX_BYTES and not SENSITIVE_NAME.search(f["name"])]
    by = {k: sum(1 for f in files if f["kind"] == k) for k in KIND_ORDER}
    return {"count": len(files), "by_kind": by, "folders": folders}


def entries() -> list[dict]:
    return _read(INDEX, [])


def kinds_line(meta: dict | None = None) -> str:
    by = (meta or _read(META, {})).get("by_kind") or {}
    return " · ".join(f"{k} {by.get(k, 0)}" for k in KIND_ORDER if k in ("PDF", "PPT", "엑셀", "한글") or by.get(k))


def status() -> dict:
    meta = _read(META, None)
    if not meta:
        return {"connected": False, "count": 0, "detail": "아직 문서 폴더를 읽지 않았습니다"}
    detail = kinds_line(meta)
    sk = meta.get("skipped") or {}
    if sk.get("sensitive"):
        detail += f" · 비밀·신분 서류로 보여 뺀 파일 {sk['sensitive']}개"
    if sk.get("resume"):
        detail += f" · 이력서라 뺀 파일 {sk['resume']}개"
    if sk.get("duplicate"):
        detail += f" · 같은 내용이라 뺀 사본 {sk['duplicate']}개"
    if sk.get("unread"):
        detail += f" · 글을 읽지 못한 파일 {sk['unread']}개(스캔 이미지 등)"
    if sk.get("too_big"):
        detail += f" · {meta['limits']['max_mb']}MB 넘어 뺀 파일 {sk['too_big']}개"
    return {"connected": True, "count": meta.get("count", 0), "detail": detail, "by_kind": meta.get("by_kind"),
            "skipped": sk, "limits": meta.get("limits"), "parse": meta.get("parse")}


def load_facts() -> list[dict]:
    """화면 1 목록용: 파일 이름과 형식만 준다(내용은 주지 않는다)."""
    out = []
    for f in entries():
        out.append({"id": f["id"], "title": f["name"], "date": f["date"], "grade": "C", "group": f["folder"],
                    "fact": f"{f['kind']} 파일 · {f['folder']} · {f['chars']:,}자", "kind": f["kind"], "ext": f["ext"]})
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


def autorag_datasource():
    return None


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "collect":
        m = collect()
    elif cmd == "index":
        m = build_index()
    else:
        m = status()
    print(json.dumps({k: v for k, v in m.items() if k != "folders"}, ensure_ascii=False))
