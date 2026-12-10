"""web/brand/ 의 화면 자산(테마·오프닝·아이콘)을 두 서버가 같은 방식으로 내보낸다."""
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from . import config

BRAND = config.REPO / "web" / "brand"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}\.(css|js|svg|png|woff2)$")
_TYPES = {"css": "text/css", "js": "text/javascript", "svg": "image/svg+xml", "png": "image/png", "woff2": "font/woff2"}
router = APIRouter()


@router.get("/brand/{name}")
def brand_file(name: str):
    # 이름 모양이 맞는 파일만, 폴더 바로 아래에서만 내보낸다(경로를 그대로 믿지 않는다).
    if not _NAME.match(name):
        raise HTTPException(404)
    path = BRAND / name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type=_TYPES[name.rsplit(".", 1)[1]], headers={"Cache-Control": "no-cache"})
