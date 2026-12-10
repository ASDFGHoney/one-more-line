"""One More Line 앱 셸: 지원자 앱을 자기 창(주소창·탭 없음)으로 연다.

서버가 없으면 run.py를 분리 실행(start_new_session)하고, 있으면 그대로 쓴다.
창을 닫아도 서버는 끄지 않는다(아이콘을 다시 누르면 바로 열리도록). 서버 로그: ~/.autorag-share/state/server.log
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parent.parent
PORT = int(os.environ.get("APPLICANT_PORT", "8710"))
URL = f"http://127.0.0.1:{PORT}/"
NAME = "One More Line"


def alive() -> bool:
    # /api/setup 응답이 1초를 넘길 때가 있어(첫 호출 ~1.3초) 포트가 열렸는지만 본다.
    import socket
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=1):
            return True
    except OSError:
        return False


def ensure_server() -> bool:
    if alive():
        return True
    log_dir = Path("~/.autorag-share/state").expanduser()
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / "server.log", "ab")
    subprocess.Popen([sys.executable, str(REPO / "run.py")], cwd=str(REPO), stdout=log, stderr=log,
                     stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(30):
        time.sleep(0.5)
        if alive():
            return True
    return False


def brand_process() -> None:
    """Dock/메뉴 막대에 파이썬 대신 앱 이름과 아이콘이 보이게 한다(실패해도 무시)."""
    try:
        from AppKit import NSApplication, NSBundle, NSImage
        info = NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = NAME
        info["CFBundleDisplayName"] = NAME
        app = NSApplication.sharedApplication()
        icns = REPO / "dist" / f"{NAME}.app" / "Contents" / "Resources" / "icon.icns"
        if icns.exists():
            img = NSImage.alloc().initWithContentsOfFile_(str(icns))
            if img:
                app.setApplicationIconImage_(img)
    except Exception:
        pass


class Api:
    def open_external(self, url: str) -> None:
        import webbrowser
        if urlparse(url).scheme in ("http", "https"):
            webbrowser.open(url)


# 127.0.0.1 밖으로 나가는 링크는 기본 브라우저로 보내고 창은 그대로 둔다.
HOOK = """
(function(){
  if (window.__omlHook) return; window.__omlHook = true;
  function ext(u){ try { return new URL(u, location.href).hostname !== '127.0.0.1'; } catch(e){ return false; } }
  document.addEventListener('click', function(e){
    var a = e.target.closest && e.target.closest('a[href]');
    if (a && /^https?:/i.test(a.href) && ext(a.href)) {
      e.preventDefault(); e.stopPropagation();
      window.pywebview.api.open_external(a.href);
    }
  }, true);
  var wo = window.open;
  window.open = function(u){ if (u && ext(u)) { window.pywebview.api.open_external(String(u)); return null; } return wo.apply(window, arguments); };
})();
"""


def main() -> None:
    if not ensure_server():
        print("서버가 시작되지 않았습니다. ~/.autorag-share/state/server.log 를 확인하세요.", file=sys.stderr)
        sys.exit(1)
    import webview
    webview.settings["ALLOW_DOWNLOADS"] = True
    brand_process()
    # 창 바탕은 오프닝과 같은 어두운 색으로 둔다(문서가 그려지기 전에 흰 면이 보이지 않게).
    win = webview.create_window(NAME, URL, width=1440, height=960, min_size=(1024, 700), js_api=Api(),
                                background_color="#04060D")
    win.events.loaded += lambda: win.evaluate_js(HOOK)
    webview.start()


if __name__ == "__main__":
    main()
