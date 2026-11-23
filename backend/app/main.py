import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import materials, research, safety_api, system, workspace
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
for r in (research.router, workspace.router, materials.router, safety_api.router, system.router):
    app.include_router(r, prefix="/api/v1")

# 배포(Docker) 시에는 빌드된 프런트엔드를 같은 서버에서 제공한다
_dist = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = (_dist / path).resolve()
        if path and f.is_file() and str(f).startswith(str(_dist)):
            return FileResponse(f)
        return FileResponse(_dist / "index.html")
