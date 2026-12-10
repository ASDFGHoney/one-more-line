"""올린 파일에서 글만 뽑는다. 파일을 디스크에 쓰거나 실행하지 않고, 이름·경로를 믿지 않는다."""
from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree

MAX_UPLOAD = 2 * 1024 * 1024
MAX_TEXT = 12000


def extract_text(name: str, data: bytes) -> str:
    ext = (name or "").lower().rsplit(".", 1)[-1] if "." in (name or "") else ""
    if data[:4] == b"%PDF" and ext == "pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        parts = []
        for page in reader.pages[:15]:
            parts.append(page.extract_text() or "")
            if sum(map(len, parts)) > MAX_TEXT:
                break
        return "\n".join(parts)
    if data[:2] == b"PK" and ext == "docx":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > 8 * 1024 * 1024:
                raise ValueError("문서가 너무 큽니다.")
            xml = z.read(info)
        root = ElementTree.fromstring(xml)
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paras = ["".join(t.text or "" for t in p.iter(ns + "t")) for p in root.iter(ns + "p")]
        return "\n".join(p for p in paras if p.strip())
    if data[:2] == b"PK" and ext == "hwpx":
        parts = []
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = sorted(n for n in z.namelist() if n.startswith("Contents/section") and n.endswith(".xml"))[:20]
            for n in names:
                if z.getinfo(n).file_size > 8 * 1024 * 1024:
                    raise ValueError("문서가 너무 큽니다.")
                for el in ElementTree.fromstring(z.read(n)).iter():
                    if el.tag.rsplit("}", 1)[-1] == "p":
                        line = "".join(t.text or "" for t in el.iter() if t.tag.rsplit("}", 1)[-1] == "t")
                        if line.strip():
                            parts.append(line)
        return "\n".join(parts)
    if ext in ("txt", "md"):
        for enc in ("utf-8", "cp949"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")
    raise ValueError("PDF, DOCX, HWPX, MD, TXT 파일만 올릴 수 있습니다.")
