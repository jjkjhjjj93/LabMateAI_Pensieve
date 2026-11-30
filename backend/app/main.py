import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import materials, optimize, research, safety_api, system, workspace
from .config import get_settings
from .core import jobs
from .db import init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
for _n in ("httpx", "httpx2"):
    logging.getLogger(_n).setLevel(logging.WARNING)  # 요청 URL(쿼리의 API 키 포함)을 로그에 남기지 않는다


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    init_db()
    if s.scheduler_enabled:
        from .services.papers import daily_batch

        jobs.start_scheduler(daily_batch, s.daily_collect_hour, s.timezone)
    yield
    jobs.stop_scheduler()


app = FastAPI(title="PENSIEVE API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[get_settings().frontend_url], allow_methods=["*"], allow_headers=["*"])
for r in (research.router, workspace.router, materials.router, optimize.router, safety_api.router, system.router):
    app.include_router(r, prefix="/api/v1")

# start.bat / start.sh / Docker 실행 시에는 빌드된 프런트엔드를 같은 서버에서 제공한다
_dist = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
# index.html 은 매번 새로 확인하게 한다 — 업데이트(다시 빌드) 뒤 예전 화면 파일을 찾느라 새로고침이 필요해지는 일을 막는다.
# 해시가 붙은 /assets 파일은 내용이 바뀌면 이름도 바뀌므로 오래 캐시해도 안전하다.
_NO_CACHE = {"Cache-Control": "no-cache, must-revalidate"}
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "없는 API 경로입니다.")
        f = (_dist / path).resolve()
        if path and f.is_file() and str(f).startswith(str(_dist)) and f.name != "index.html":
            return FileResponse(f)
        return FileResponse(_dist / "index.html", headers=_NO_CACHE)
