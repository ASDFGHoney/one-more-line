"""이 맥에 있는 기존 이력서를 찾는다(지원자 앱 전용).

문서·데스크톱·다운로드 폴더의 PDF·DOCX·HWP·HWPX·MD 가운데 파일 이름이나 내용이 이력서인 것을 후보로 보여 준다.
자동으로 고르지 않는다(다른 사람의 문서일 수 있다). 원본 파일은 읽기만 하고, 내용은 로그에 남기지 않는다.
읽은 결과는 저장소 밖 `~/.autorag-share/state/`(권한 600)에만 둔다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import config
from .extract import MAX_TEXT, extract_text

FOUND_FILE = config.STATE_DIR / "resume_found.json"
FOLDERS = (("문서", "Documents"), ("데스크톱", "Desktop"), ("다운로드", "Downloads"))
EXTS = {"pdf", "docx", "hwp", "hwpx", "md"}
MAX_FILE = 8 * 1024 * 1024
NAME_RE = re.compile(r"이력서|경력\s*기술서|resume|résumé|curriculum[ _-]?vitae|(?<![A-Za-z])cv(?![A-Za-z])", re.I)
CONTENT_WORDS = ("이력서", "경력기술서", "resume", "curriculum vitae")
SECTION_WORDS = ("학력", "경력", "프로젝트", "기술", "수상", "자격", "education", "experience", "projects", "skills")
SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", "Library", "site-packages", "dist", "build"}
PERMISSION_NOTE = "이 폴더를 읽을 권한이 없습니다. 시스템 설정 > 개인정보 보호 및 보안 > 파일 및 폴더에서 허용할 수 있습니다."


def _kordoc() -> list[str] | None:
    """AutoRAG Agent CLI 묶음에 들어 있는 문서 파서(kordoc). 없으면 None."""
    node = shutil.which("node")
    try:                                                     # 설치된 CLI의 실제 위치에서 묶음 폴더를 찾는다
        pkg = next(d for d in Path(os.path.realpath(config.AUTORAG_BIN)).parents if d.name == "librarian")
    except StopIteration:
        return None
    cli = pkg / "node_modules" / "kordoc" / "dist" / "cli.js"
    if node and cli.is_file():
        return [node, str(cli)]
    return None


def read_file(path: Path) -> str:
    """로컬 파일에서 글을 뽑는다. kordoc(HWP·HWPX·PDF·DOCX → 마크다운)이 먼저, 안 되면 내장 추출."""
    ext = path.suffix.lower().lstrip(".")
    if path.stat().st_size > MAX_FILE:
        raise ValueError("파일이 너무 큽니다(8MB 이하만 읽습니다).")
    if ext in ("md", "txt"):
        return path.read_text(encoding="utf-8", errors="replace")[:MAX_TEXT * 2]
    cmd = _kordoc()
    if cmd and ext in ("hwp", "hwpx", "pdf", "docx"):
        try:
            p = subprocess.run(cmd + [str(path), "-p", "1-6"], capture_output=True, text=True, timeout=45,
                               env={"PATH": os.environ.get("PATH", ""), "HOME": str(Path.home())})
            if p.returncode == 0 and len(p.stdout.strip()) > 40:
                return p.stdout[:MAX_TEXT * 2]
        except Exception:
            pass
    if ext in ("pdf", "docx"):
        return extract_text(path.name, path.read_bytes())
    raise ValueError("이 파일은 읽지 못했습니다. PDF나 DOCX로 저장해 올리거나 내용을 붙여 넣어 주세요.")


def _clean_lines(text: str, limit: int = 3) -> list[str]:
    out = []
    for raw in text.splitlines():
        ln = re.sub(r"^[#>\-\*\s|]+|[|\s]+$", "", raw).strip()
        if len(ln) >= 2 and not re.fullmatch(r"[-=_|:\s]+", ln):
            out.append(ln[:90])
        if len(out) >= limit:
            break
    return out


def _looks_like_resume(text: str) -> bool:
    head = text[:800].lower()
    if any(w in head for w in CONTENT_WORDS):
        return True
    low = text[:6000].lower()
    return sum(1 for w in SECTION_WORDS if w in low) >= 3 and bool(re.search(r"@|\d{3}[- ]\d{3,4}[- ]\d{4}", text[:3000]))


def _walk(root: Path, depth: int = 4):
    """이름으로 찾기. 숨김·개발 폴더는 건너뛴다."""
    stack = [(root, 0)]
    while stack:
        d, lv = stack.pop()
        try:
            entries = list(os.scandir(d))
        except PermissionError:
            if lv == 0:
                raise
            continue
        except OSError:
            continue
        for e in entries:
            if e.name.startswith("."):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if lv < depth and e.name not in SKIP_DIRS:
                        stack.append((Path(e.path), lv + 1))
                elif e.is_file(follow_symlinks=False):
                    yield Path(e.path)
            except OSError:
                continue


def _spotlight(root: Path) -> list[Path]:
    """내용으로 찾기: Spotlight 색인에 묻는다(파일을 열지 않고 빠르다)."""
    q = " || ".join(f'kMDItemTextContent == "*{w}*"cd' for w in CONTENT_WORDS)
    try:
        p = subprocess.run(["mdfind", "-onlyin", str(root), q], capture_output=True, text=True, timeout=12)
    except Exception:
        return []
    out = []
    for ln in p.stdout.splitlines():
        path = Path(ln)
        if path.suffix.lower().lstrip(".") in EXTS and not any(part in SKIP_DIRS or part.startswith(".") for part in path.parts[3:]):
            out.append(path)
    return out[:200]


def find(refresh: bool = False) -> dict:
    if not refresh:
        try:
            saved = json.loads(FOUND_FILE.read_text(encoding="utf-8"))
            if time.time() - saved.get("at", 0) < 3600:
                return _public(saved)
        except Exception:
            pass
    folders, pool, scanned = [], {}, 0
    for label, name in FOLDERS:
        root = Path.home() / name
        try:
            files = [f for f in _walk(root) if f.suffix.lower().lstrip(".") in EXTS]
        except PermissionError:
            folders.append({"label": label, "ok": False, "note": PERMISSION_NOTE})
            continue
        except Exception:
            folders.append({"label": label, "ok": False, "note": "이 폴더를 읽지 못했습니다."})
            continue
        scanned += len(files)
        folders.append({"label": label, "ok": True, "note": ""})
        for f in files:
            if NAME_RE.search(f.stem):
                pool[str(f)] = (f, label, "name")
        for f in _spotlight(root):
            pool.setdefault(str(f), (f, label, "content"))
    rows, seen = [], set()
    for f, label, why in pool.values():
        try:
            st = f.stat()
        except OSError:
            continue
        if (st.st_dev, st.st_ino) in seen:                    # 같은 파일이 이름 표기만 달리 두 번 잡힌 경우
            continue
        seen.add((st.st_dev, st.st_ino))
        rows.append((st.st_mtime, f, label, why, st.st_size))
    rows.sort(key=lambda r: r[0], reverse=True)
    cands, paths = [], {}
    for mtime, f, label, why, size in rows[:40]:            # 최근 것부터, 여는 파일 수를 제한한다
        text, note, readable = "", "", True
        try:
            text = read_file(f)
        except ValueError as e:
            readable, note = False, str(e)
        except PermissionError:
            readable, note = False, "이 파일을 읽을 권한이 없습니다."
        except Exception:
            readable, note = False, "이 파일은 읽지 못했습니다. 내용을 붙여 넣어 주세요."
        if readable and why == "content" and not _looks_like_resume(text):
            continue                                          # 내용에 낱말만 스친 다른 문서
        if readable and len(text.strip()) < 40:
            readable, note = False, "글을 읽지 못했습니다(스캔한 그림일 수 있습니다)."
        cid = "f-" + hashlib.sha1(str(f).encode()).hexdigest()[:12]
        paths[cid] = str(f)
        cands.append({"id": cid, "name": f.name, "folder": label, "ext": f.suffix.lower().lstrip("."),
                      "modified": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d"),
                      "head": _clean_lines(text) if readable else [], "readable": readable, "note": note,
                      "is_default": False})
        if len(cands) >= 12:
            break
    first = next((c for c in cands if c["readable"]), None)
    if first:
        first["is_default"] = True
    saved = {"at": time.time(), "candidates": cands, "folders": folders, "scanned": scanned, "paths": paths}
    FOUND_FILE.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    os.chmod(FOUND_FILE, 0o600)
    return _public(saved)


def _public(saved: dict) -> dict:
    return {"candidates": saved.get("candidates", []), "folders": saved.get("folders", []),
            "scanned": saved.get("scanned", 0)}


def load(candidate_id: str) -> tuple[dict, str]:
    """고른 후보의 글을 읽는다. 경로는 화면에서 받지 않고, 찾을 때 적어 둔 것만 쓴다."""
    try:
        saved = json.loads(FOUND_FILE.read_text(encoding="utf-8"))
    except Exception:
        raise ValueError("이력서 후보 목록이 없습니다. 다시 찾아 주세요.")
    path = (saved.get("paths") or {}).get(candidate_id)
    cand = next((c for c in saved.get("candidates", []) if c["id"] == candidate_id), None)
    if not path or not cand:
        raise ValueError("그 파일을 찾지 못했습니다. 다시 찾아 주세요.")
    return cand, read_file(Path(path))
