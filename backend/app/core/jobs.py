"""간단한 작업 큐: 스레드 풀 + jobs 테이블(진행 상태 표시) + APScheduler(일 1회 배치).
다중 사용자 배포에서는 enqueue() 구현만 RQ 등으로 교체하면 된다."""
import logging
from concurrent.futures import ThreadPoolExecutor

from ..db import SessionLocal
from ..models import Job

log = logging.getLogger("pensieve.jobs")
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pensieve-job")
SYNC = False  # 테스트에서 True 로 두면 즉시 실행


class JobCtx:
    def __init__(self, job_id: int):
        self.job_id = job_id

    def update(self, progress: float | None = None, message: str | None = None):
        with SessionLocal() as db:
            job = db.get(Job, self.job_id)
            if progress is not None:
                job.progress = max(0.0, min(1.0, progress))
            if message is not None:
                job.message = message
            db.commit()


def _run(job_id: int, fn, args, kwargs):
    ctx = JobCtx(job_id)
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        job.status = "running"
        db.commit()
    try:
        with SessionLocal() as db:
            result = fn(db, ctx, *args, **kwargs)
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            job.status, job.progress, job.result = "done", 1.0, result or {}
            db.commit()
    except Exception as e:  # noqa: BLE001
        log.exception("job %s failed", job_id)
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            job.status, job.message = "error", f"{type(e).__name__}: {e}"[:500]
            db.commit()


def enqueue(db, kind: str, fn, *args, **kwargs) -> Job:
    """fn(db, ctx, *args) 를 백그라운드에서 실행하고 Job 을 돌려준다."""
    job = Job(kind=kind)
    db.add(job)
    db.commit()
    if SYNC:
        _run(job.id, fn, args, kwargs)
        db.refresh(job)
    else:
        _pool.submit(_run, job.id, fn, args, kwargs)
    return job


_scheduler = None


def start_scheduler(daily_fn, hour: int, tz: str):
    global _scheduler
    from apscheduler.schedulers.background import BackgroundScheduler

    _scheduler = BackgroundScheduler(timezone=tz)
    _scheduler.add_job(daily_fn, "cron", hour=hour, minute=0, id="daily_collect", replace_existing=True)
    _scheduler.start()


def stop_scheduler():
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None
