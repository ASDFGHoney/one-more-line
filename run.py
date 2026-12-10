"""한 명령으로 두 서버를 띄운다.

    .venv/bin/python run.py

- 지원자 앱        http://127.0.0.1:8710  (이 맥에서만 열림)
- 채용 담당자 웹   http://127.0.0.1:8720  (지원자 앱의 "공개 링크 만들기"가 이 포트만 cloudflared 터널로 연다)
"""
from __future__ import annotations

import signal
import subprocess
import sys
import time

from app import config


def main() -> None:
    servers = [
        ("지원자 앱", "app.applicant:app", config.APPLICANT_HOST, config.APPLICANT_PORT),
        ("채용 담당자 웹", "app.recruiter:app", config.RECRUITER_HOST, config.RECRUITER_PORT),
    ]
    procs = []
    for label, target, host, port in servers:
        procs.append(subprocess.Popen(
            [sys.executable, "-m", "uvicorn", target, "--host", host, "--port", str(port), "--log-level", "warning"],
            cwd=str(config.REPO)))
        print(f"{label}: http://{host}:{port}", flush=True)

    def stop(*_):
        for p in procs:
            p.terminate()
        sys.exit(0)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    while True:
        for p in procs:
            if p.poll() is not None:
                print("서버 하나가 종료되어 모두 내립니다.", flush=True)
                stop()
        time.sleep(1)


if __name__ == "__main__":
    main()
