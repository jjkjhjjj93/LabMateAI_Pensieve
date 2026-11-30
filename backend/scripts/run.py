"""PENSIEVE 서버 실행기 (start.bat / start.sh 가 호출).

- 서버가 실제로 응답하기 시작한 뒤에 브라우저를 연다(먼저 열면 '연결할 수 없음'이 떠서 새로고침해야 했다).
- 이미 PENSIEVE 가 실행 중이면 서버를 또 띄우지 않고 브라우저만 연다.
- --demo: 실제 연구 데이터와 섞이지 않도록 별도 폴더(backend/data_demo)에 데모 데이터를 넣고 실행한다.

    python scripts/run.py [--port 8000] [--open-browser] [--demo]
"""
import argparse
import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))


def pensieve_running(url: str) -> dict | None:
    """그 주소에서 PENSIEVE 가 응답하면 health 응답을, 아니면 None."""
    try:
        with urllib.request.urlopen(f"{url}/api/v1/health", timeout=1.5) as r:
            data = json.loads(r.read().decode("utf-8"))
            return data if data.get("status") == "ok" else None
    except Exception:  # noqa: BLE001
        return None


def port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def open_when_ready(url: str, timeout: float = 120.0) -> None:
    """서버가 응답할 때까지 기다렸다가 브라우저를 연다."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pensieve_running(url):
            print(f"\n  PENSIEVE 준비 완료 → {url}\n", flush=True)
            webbrowser.open(url)
            return
        time.sleep(0.3)
    print(f"\n  서버가 {int(timeout)}초 안에 응답하지 않았습니다. 브라우저에서 {url} 을 직접 열어 보세요.\n", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="PENSIEVE 서버 실행")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    ap.add_argument("--open-browser", action="store_true", help="서버가 준비되면 브라우저를 연다")
    ap.add_argument("--demo", action="store_true", help="데모 전용 데이터 폴더(backend/data_demo)로 실행")
    args = ap.parse_args()
    url = f"http://localhost:{args.port}"

    running = pensieve_running(url)
    if running:
        same = bool(running.get("demo")) == args.demo
        print(f"\n  PENSIEVE 가 이미 {url} 에서 실행 중입니다" + ("" if same else
              " (다른 모드입니다. 실행 중인 창을 닫고 다시 실행하면 전환됩니다)") + ". 브라우저만 엽니다.\n", flush=True)
        if args.open_browser:
            webbrowser.open(url)
        return 0
    if port_in_use(args.host, args.port):
        print(f"\n  [오류] {args.port}번 포트를 다른 프로그램이 쓰고 있습니다. "
              f"다른 포트로 실행하려면 PORT 환경 변수를 지정하세요 (예: set PORT=8010).\n", flush=True)
        return 1

    os.environ.setdefault("FRONTEND_URL", url)
    if args.demo:
        os.environ["DATA_DIR"] = str(BACKEND / "data_demo")
        os.environ["PENSIEVE_DEMO"] = "true"
        from app.db import SessionLocal, init_db
        from app.demo import seed

        init_db()
        with SessionLocal() as db:
            r = seed(db)
        msg = "넣었습니다." if not r.get("skipped") else "이미 들어 있습니다." + (" (실험 최적화 데모를 추가했습니다.)" if r.get("optimize") else "")
        print("\n  데모 데이터: " + msg
              + f" (저장 위치: {os.environ['DATA_DIR']})", flush=True)

    if args.open_browser:
        threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    import uvicorn

    uvicorn.run("app.main:app", host=args.host, port=args.port, app_dir=str(BACKEND))
    return 0


if __name__ == "__main__":
    sys.exit(main())
