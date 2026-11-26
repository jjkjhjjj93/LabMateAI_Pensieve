"""프로젝트, 노트, 파일(버전), 타임라인, RAG 대화, 할 일, 일정 API."""
from datetime import date, datetime, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, File as UploadParam, Form, HTTPException, Response, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..config import get_settings
from ..core import jobs
from ..core.storage import get_storage
from ..db import get_db
from ..models import ChatMessage, ChatSession, File, FileVersion, LocalEvent, Milestone, Note, Project, Todo
from ..services import calendar as cal_svc, gcal, indexer, notes as notes_svc, rag, tables

router = APIRouter()
MAX_UPLOAD = 100 * 1024 * 1024


# ---------------- 프로젝트 ----------------
class MilestoneIn(BaseModel):
    id: int | None = None
    title: str = Field(min_length=1, max_length=300)
    due_date: date | None = None
    done: bool = False


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    description: str = ""
    status: str = Field("active", pattern="^(active|on_hold|done)$")
    start_date: date | None = None
    end_date: date | None = None
    keywords: list[str] = []
    sensitive: bool = False
    milestones: list[MilestoneIn] = []


def _project_out(db, p: Project) -> dict:
    return {"id": p.id, "name": p.name, "description": p.description, "status": p.status,
            "start_date": p.start_date, "end_date": p.end_date, "keywords": p.keywords, "sensitive": p.sensitive,
            "milestones": [{"id": m.id, "title": m.title, "due_date": m.due_date, "done": m.done}
                           for m in sorted(p.milestones, key=lambda m: (m.due_date or date.max))],
            "note_count": len(db.scalars(select(Note.id).where(Note.project_id == p.id)).all()),
            "file_count": len(db.scalars(select(File.id).where(File.project_id == p.id)).all())}


def _project(db, pid: int) -> Project:
    p = db.get(Project, pid)
    if p is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    return p


@router.get("/projects")
def list_projects(db=Depends(get_db)):
    return [_project_out(db, p) for p in db.scalars(select(Project).order_by(Project.id.desc())).all()]


@router.post("/projects")
def create_project(body: ProjectIn, db=Depends(get_db)):
    data = body.model_dump(exclude={"milestones"})
    p = Project(**data, milestones=[Milestone(**m.model_dump(exclude={"id"})) for m in body.milestones])
    db.add(p)
    db.commit()
    return _project_out(db, p)


@router.put("/projects/{pid}")
def update_project(pid: int, body: ProjectIn, db=Depends(get_db)):
    p = _project(db, pid)
    was_sensitive = p.sensitive
    for k, v in body.model_dump(exclude={"milestones"}).items():
        setattr(p, k, v)
    p.milestones = [Milestone(**m.model_dump(exclude={"id"})) for m in body.milestones]
    db.commit()
    if was_sensitive != p.sensitive:  # 민감 설정이 바뀌면 임베딩 경로가 달라지므로 다시 인덱싱한다
        jobs.enqueue(db, "index", _reindex_project, p.id)
    return _project_out(db, p)


def _reindex_project(db, ctx, pid: int):
    for n in db.scalars(select(Note).where(Note.project_id == pid)).all():
        indexer.index_note(db, n)
    for f in db.scalars(select(File).where(File.project_id == pid)).all():
        indexer.index_file(db, f)
    return {}


@router.delete("/projects/{pid}")
def delete_project(pid: int, db=Depends(get_db)):
    p = _project(db, pid)
    from sqlalchemy import delete

    from ..models import Chunk

    storage = get_storage()
    for f in db.scalars(select(File).where(File.project_id == pid)).all():
        for v in f.versions:
            storage.delete(v.storage_key)
        db.delete(f)
    for n in db.scalars(select(Note).where(Note.project_id == pid)).all():
        db.delete(n)
    db.execute(delete(Chunk).where(Chunk.project_id == pid))
    db.delete(p)
    db.commit()
    return {"ok": True}


# ---------------- 노트 ----------------
class NoteIn(BaseModel):
    project_id: int | None = None
    title: str = Field(min_length=1, max_length=300)
    body_md: str = ""
    note_date: date = Field(default_factory=date.today)
    tags: list[str] = []
    structured: dict = {}


def _note_out(db, n: Note, full=True) -> dict:
    out = {"id": n.id, "project_id": n.project_id, "title": n.title, "note_date": n.note_date, "tags": n.tags,
           "updated_at": n.updated_at}
    if full:
        out.update(body_md=n.body_md, structured=n.structured or {},
                   files=[_file_out(f) for f in db.scalars(select(File).where(File.note_id == n.id)).all()])
    else:
        out["preview"] = (n.body_md or "")[:140]
    return out


@router.get("/notes")
def list_notes(project_id: int | None = None, db=Depends(get_db)):
    q = select(Note).order_by(Note.note_date.desc(), Note.id.desc())
    if project_id:
        q = q.where(Note.project_id == project_id)
    return [_note_out(db, n, full=False) for n in db.scalars(q).all()]


def _note(db, nid: int) -> Note:
    n = db.get(Note, nid)
    if n is None:
        raise HTTPException(404, "노트를 찾을 수 없습니다.")
    return n


@router.get("/notes/todo-candidates")
def todo_candidates(db=Depends(get_db)):
    return notes_svc.todo_candidates(db)


@router.get("/notes/{nid}")
def get_note(nid: int, db=Depends(get_db)):
    return _note_out(db, _note(db, nid))


@router.post("/notes")
def create_note(body: NoteIn, db=Depends(get_db)):
    n = Note(**body.model_dump())
    db.add(n)
    db.commit()
    indexer.index_note(db, n)
    return _note_out(db, n)


@router.put("/notes/{nid}")
def update_note(nid: int, body: NoteIn, db=Depends(get_db)):
    n = _note(db, nid)
    for k, v in body.model_dump().items():
        setattr(n, k, v)
    db.commit()
    indexer.index_note(db, n)
    return _note_out(db, n)


@router.delete("/notes/{nid}")
def delete_note(nid: int, db=Depends(get_db)):
    from sqlalchemy import delete

    from ..models import Chunk

    n = _note(db, nid)
    db.execute(delete(Chunk).where(Chunk.source_type == "note", Chunk.source_id == nid))
    db.delete(n)
    db.commit()
    return {"ok": True}


# ---------------- 파일 ----------------
def _file_out(f: File, chunks: int | None = None) -> dict:
    return {"id": f.id, "chunk_count": chunks, "project_id": f.project_id, "note_id": f.note_id, "filename": f.filename, "kind": f.kind,
            "sensitive": f.sensitive,
            "versions": [{"version_no": v.version_no, "sha256": v.sha256, "size": v.size, "uploaded_at": v.created_at,
                          "source_note": v.source_note} for v in f.versions]}


def _index_file_job(db, ctx, file_id: int):
    f = db.get(File, file_id)
    return {"chunks": indexer.index_file(db, f)} if f else {}


@router.post("/files")
async def upload_file(file: UploadFile = UploadParam(...), project_id: int | None = Form(None),
                      note_id: int | None = Form(None), sensitive: bool = Form(False), source_note: str = Form(""),
                      db=Depends(get_db)):
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "파일이 너무 큽니다(최대 100MB).")
    if not file.filename:
        raise HTTPException(422, "파일 이름이 없습니다.")
    res = notes_svc.save_upload(db, filename=file.filename.replace("\\", "/").split("/")[-1], data=data,
                                project_id=project_id, note_id=note_id, sensitive=sensitive, source_note=source_note)
    job_id = None
    if res["status"] != "duplicate":
        job_id = jobs.enqueue(db, "index", _index_file_job, res["file"].id).id
    return {"status": res["status"], "file": _file_out(res["file"]), "version": res["version"].version_no,
            "same_content_as": res.get("same_content_as"), "job_id": job_id}


@router.get("/files")
def list_files(project_id: int | None = None, db=Depends(get_db)):
    from sqlalchemy import func

    from ..models import Chunk

    q = select(File).order_by(File.id.desc())
    if project_id:
        q = q.where(File.project_id == project_id)
    files = db.scalars(q).all()
    counts = dict(db.execute(select(Chunk.source_id, func.count()).where(
        Chunk.source_type.in_(("pdf", "table", "code", "text", "slides")),
        Chunk.source_id.in_([f.id for f in files])).group_by(Chunk.source_id)).all()) if files else {}
    return [_file_out(f, counts.get(f.id, 0)) for f in files]


def _file(db, fid: int) -> File:
    f = db.get(File, fid)
    if f is None:
        raise HTTPException(404, "파일을 찾을 수 없습니다.")
    return f


def _version(f: File, v: int | None) -> FileVersion:
    fv = f.versions[-1] if v is None else next((x for x in f.versions if x.version_no == v), None)
    if fv is None:
        raise HTTPException(404, "해당 버전을 찾을 수 없습니다.")
    return fv


@router.get("/files/{fid}")
def get_file(fid: int, db=Depends(get_db)):
    return _file_out(_file(db, fid))


@router.get("/files/{fid}/download")
def download(fid: int, v: int | None = None, inline: bool = False, db=Depends(get_db)):
    f = _file(db, fid)
    data = get_storage().get(_version(f, v).storage_key)
    import mimetypes

    mt = mimetypes.guess_type(f.filename)[0] or "application/octet-stream"
    if not (inline and (mt.startswith("image/") and mt != "image/svg+xml" or mt == "application/pdf")):
        inline = False  # 스크립트가 실행될 수 있는 형식은 항상 첨부로 내려준다
    disp = "inline" if inline else "attachment"
    return Response(data, media_type=mt if inline else "application/octet-stream",
                    headers={"Content-Disposition": f"{disp}; filename*=UTF-8''{quote(f.filename)}",
                             "X-Content-Type-Options": "nosniff"})


@router.get("/files/{fid}/preview")
def preview(fid: int, v: int | None = None, db=Depends(get_db)):
    """인용 위치로 이동할 때 쓰는 미리보기: 표는 행, PDF 는 페이지별 텍스트, 코드·텍스트는 본문."""
    f = _file(db, fid)
    fv = _version(f, v)
    data = get_storage().get(fv.storage_key)
    out = {"file": _file_out(f), "version": fv.version_no, "kind": f.kind}
    try:
        if f.kind == "table":
            header, rows = tables.load_table(f.filename, data)
            out.update(header=header, rows=[[("" if c is None else str(c)) for c in r] for r in rows[:500]], total_rows=len(rows))
        elif f.kind == "pdf":
            out["pages"] = [{"page": p, "text": t[:5000]} for p, t in indexer.pdf_pages(data)[:200]]
        elif f.kind in ("code", "text"):
            out["text"] = data.decode("utf-8", errors="replace")[:200000]
        elif f.kind == "slides":
            out["pages"] = [{"page": p, "text": t} for p, t in indexer.pptx_slides(data)]
    except Exception as e:  # noqa: BLE001
        out["error"] = f"미리보기를 만들 수 없습니다 ({type(e).__name__})."
    return out


@router.get("/files/{fid}/diff")
def diff(fid: int, a: int, b: int, db=Depends(get_db)):
    f = _file(db, fid)
    st = get_storage()
    return {"a": a, "b": b, **notes_svc.diff_versions(f.filename, st.get(_version(f, a).storage_key),
                                                      st.get(_version(f, b).storage_key))}


@router.delete("/files/{fid}")
def delete_file(fid: int, db=Depends(get_db)):
    from sqlalchemy import delete

    from ..models import Chunk

    f = _file(db, fid)
    for v in f.versions:
        get_storage().delete(v.storage_key)
    db.execute(delete(Chunk).where(Chunk.source_type.in_(("pdf", "table", "code", "text", "slides")), Chunk.source_id == fid))
    db.delete(f)
    db.commit()
    return {"ok": True}


# ---------------- 타임라인 ----------------
@router.get("/projects/{pid}/timeline")
def timeline(pid: int, types: str = "note,milestone,file", db=Depends(get_db)):
    p = _project(db, pid)
    want, ev = set(types.split(",")), []
    if "note" in want:
        for n in db.scalars(select(Note).where(Note.project_id == pid)).all():
            ev.append({"type": "note", "date": str(n.note_date), "title": n.title, "ref": {"note_id": n.id},
                       "detail": (n.body_md or "")[:300], "tags": n.tags})
    if "milestone" in want:
        for m in p.milestones:
            if m.due_date:
                ev.append({"type": "milestone", "date": str(m.due_date), "title": m.title, "ref": {"milestone_id": m.id},
                           "detail": "완료" if m.done else "예정", "done": m.done})
    if "file" in want:
        for f in db.scalars(select(File).where(File.project_id == pid)).all():
            for v in f.versions:
                ev.append({"type": "file", "date": str(v.created_at.date()), "title": f"{f.filename} v{v.version_no}",
                           "ref": {"file_id": f.id, "version": v.version_no},
                           "detail": f"{v.size:,} 바이트" + (f" · 출처: {v.source_note}" if v.source_note else ""),
                           "has_previous": v.version_no > 1})
    ev.sort(key=lambda e: e["date"], reverse=True)
    return {"project": {"id": p.id, "name": p.name, "start_date": p.start_date, "end_date": p.end_date}, "events": ev}


# ---------------- RAG 대화 ----------------
class SessionIn(BaseModel):
    project_id: int | None = None
    title: str = "새 대화"


def _session_out(s: ChatSession, full=False) -> dict:
    out = {"id": s.id, "title": s.title, "project_id": s.project_id, "updated_at": s.updated_at}
    if full:
        out["messages"] = [{"id": m.id, "role": m.role, "content": m.content, "citations": m.citations, "meta": m.meta}
                           for m in s.messages]
    return out


@router.get("/chat/sessions")
def list_sessions(db=Depends(get_db)):
    return [_session_out(s) for s in db.scalars(select(ChatSession).order_by(ChatSession.updated_at.desc()).limit(50)).all()]


@router.post("/chat/sessions")
def create_session(body: SessionIn, db=Depends(get_db)):
    s = ChatSession(project_id=body.project_id, title=body.title)
    db.add(s)
    db.commit()
    return _session_out(s, True)


def _session(db, sid: int) -> ChatSession:
    s = db.get(ChatSession, sid)
    if s is None:
        raise HTTPException(404, "대화를 찾을 수 없습니다.")
    return s


@router.get("/chat/sessions/{sid}")
def get_session(sid: int, db=Depends(get_db)):
    return _session_out(_session(db, sid), True)


@router.delete("/chat/sessions/{sid}")
def delete_session(sid: int, db=Depends(get_db)):
    db.delete(_session(db, sid))
    db.commit()
    return {"ok": True}


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    project_id: int | None = None  # 범위 전환: 지정하면 세션의 범위를 바꾼다
    set_scope: bool = False


@router.post("/chat/sessions/{sid}/messages")
def post_message(sid: int, body: MessageIn, db=Depends(get_db)):
    s = _session(db, sid)
    if body.set_scope:
        s.project_id = body.project_id
    history = [{"role": m.role, "content": m.content} for m in s.messages]
    if not s.messages:
        s.title = body.content[:40]
    res = rag.answer(db, body.content, s.project_id, history)
    db.add(ChatMessage(session_id=s.id, role="user", content=body.content))
    msg = ChatMessage(session_id=s.id, role="assistant", content=res["answer"], citations=res["citations"], meta=res["meta"])
    db.add(msg)
    from ..models import now

    s.updated_at = now()
    db.commit()
    return {"session": _session_out(s), "message": {"id": msg.id, "role": "assistant", "content": msg.content,
                                                    "citations": msg.citations, "meta": msg.meta}}


@router.post("/index/rebuild")
def rebuild_index(db=Depends(get_db)):
    return {"job_id": jobs.enqueue(db, "index", indexer.rebuild_all).id}


# ---------------- 할 일 ----------------
class TodoIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    priority: str = Field("normal", pattern="^(high|normal|low)$")
    due_date: date | None = None
    project_id: int | None = None
    done: bool = False
    origin: str = Field("manual", pattern="^(manual|note|google_tasks)$")
    origin_ref: str = ""


def _todo_out(t: Todo) -> dict:
    return {"id": t.id, "title": t.title, "priority": t.priority, "due_date": t.due_date, "project_id": t.project_id,
            "done": t.done, "origin": t.origin, "origin_ref": t.origin_ref}


@router.get("/todos")
def list_todos(scope: str = "all", db=Depends(get_db)):
    todos = db.scalars(select(Todo)).all()
    if scope == "today":  # 오늘 할 일: 미완료 중 마감이 오늘 이전이거나 마감이 없는 것
        todos = [t for t in todos if not t.done and (t.due_date is None or t.due_date <= date.today())]
    order = {"high": 0, "normal": 1, "low": 2}
    todos.sort(key=lambda t: (t.done, order.get(t.priority, 1), t.due_date or date.max, t.id))
    return [_todo_out(t) for t in todos]


@router.post("/todos")
def create_todo(body: TodoIn, db=Depends(get_db)):
    t = Todo(**body.model_dump())
    db.add(t)
    db.commit()
    return _todo_out(t)


@router.put("/todos/{tid}")
def update_todo(tid: int, body: TodoIn, db=Depends(get_db)):
    t = db.get(Todo, tid)
    if t is None:
        raise HTTPException(404, "할 일을 찾을 수 없습니다.")
    for k, v in body.model_dump(exclude={"origin", "origin_ref"}).items():
        setattr(t, k, v)
    db.commit()
    return _todo_out(t)


@router.delete("/todos/{tid}")
def delete_todo(tid: int, db=Depends(get_db)):
    t = db.get(Todo, tid)
    if t:
        db.delete(t)
        db.commit()
    return {"ok": True}


@router.post("/todos/sync-google")
def sync_google_tasks(db=Depends(get_db)):
    """Google Tasks(옵션)를 읽어 로컬 할 일로 가져온다. Google 쪽은 수정하지 않는다."""
    try:
        items = gcal.fetch_tasks(db)
    except gcal.ReauthRequired:
        raise HTTPException(401, "Google 계정을 다시 연결해 주세요.")
    have = {t.origin_ref for t in db.scalars(select(Todo).where(Todo.origin == "google_tasks")).all()}
    added = 0
    for it in items:
        if it["id"] not in have:
            db.add(Todo(title=it["title"], due_date=date.fromisoformat(it["due"]) if it["due"] else None,
                        origin="google_tasks", origin_ref=it["id"]))
            added += 1
    db.commit()
    return {"imported": added}


# ---------------- 일정 (Google Calendar) ----------------
def _today_start() -> datetime:
    return datetime.now(cal_svc.tz()).replace(hour=0, minute=0, second=0, microsecond=0)


@router.get("/calendar/today")
def calendar_today(db=Depends(get_db)):
    """오늘의 Google 일정 + 내 일정."""
    s = _today_start()
    return cal_svc.with_local(db, gcal.events(db, days=1, now=s), s, s + timedelta(days=1))


@router.get("/calendar/upcoming")
def calendar_upcoming(days: int = 7, db=Depends(get_db)):
    days = min(max(days, 1), 31)
    s = _today_start()
    return cal_svc.with_local(db, gcal.events(db, days=days, now=s), s, s + timedelta(days=days))


@router.get("/calendar/range")
def calendar_range(start: date, end: date, db=Depends(get_db)):
    """통합 캘린더: [start, end) 구간의 Google 일정·내 일정·할 일 마감·마일스톤·노트 작성일."""
    if end <= start:
        raise HTTPException(400, "끝 날짜는 시작 날짜보다 뒤여야 합니다.")
    if (end - start).days > 62:
        raise HTTPException(400, "한 번에 최대 62일까지 볼 수 있습니다.")
    return cal_svc.range_items(db, start, end)


class LocalEventIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    start: datetime  # 시간대 없이 앱 시간대의 벽시계 시각(예: 2026-11-26T14:00). 종일이면 날짜만 의미가 있다.
    end: datetime | None = None  # 종일 일정: 마지막 날(포함). 시간 일정: 끝 시각
    all_day: bool = False
    location: str = Field("", max_length=300)
    memo: str = Field("", max_length=5000)
    project_id: int | None = None


def _apply_event(db, ev: LocalEvent, body: LocalEventIn) -> None:
    z = cal_svc.tz()
    s = body.start.astimezone(z).replace(tzinfo=None) if body.start.tzinfo else body.start
    e = body.end.astimezone(z).replace(tzinfo=None) if body.end and body.end.tzinfo else body.end
    if body.all_day:  # 저장은 배타적 끝(마지막 날 다음 날 0시)
        s = datetime.combine(s.date(), datetime.min.time())
        last = e.date() if e else s.date()
        if last < s.date():
            raise HTTPException(400, "끝 날짜가 시작 날짜보다 앞설 수 없습니다.")
        e = datetime.combine(last + timedelta(days=1), datetime.min.time())
    elif e is not None and e < s:
        raise HTTPException(400, "끝 시각이 시작 시각보다 앞설 수 없습니다.")
    if body.project_id is not None and db.get(Project, body.project_id) is None:
        raise HTTPException(400, "프로젝트를 찾을 수 없습니다.")
    ev.title, ev.start, ev.end, ev.all_day = body.title.strip(), s, e, body.all_day
    ev.location, ev.memo, ev.project_id = body.location.strip(), body.memo, body.project_id


def _project_names(db) -> dict[int, str]:
    return {p.id: p.name for p in db.scalars(select(Project)).all()}


@router.post("/calendar/events")
def create_event(body: LocalEventIn, db=Depends(get_db)):
    ev = LocalEvent(title="", start=datetime.now())
    _apply_event(db, ev, body)
    db.add(ev)
    db.commit()
    return cal_svc.event_out(ev, _project_names(db))


@router.put("/calendar/events/{eid}")
def update_event(eid: int, body: LocalEventIn, db=Depends(get_db)):
    ev = db.get(LocalEvent, eid)
    if ev is None:
        raise HTTPException(404, "일정을 찾을 수 없습니다.")
    _apply_event(db, ev, body)
    db.commit()
    return cal_svc.event_out(ev, _project_names(db))


@router.delete("/calendar/events/{eid}")
def delete_event(eid: int, db=Depends(get_db)):
    ev = db.get(LocalEvent, eid)
    if ev:
        db.delete(ev)
        db.commit()
    return {"ok": True}


@router.get("/calendar/ical/check")
def calendar_ical_check(db=Depends(get_db)):
    from zoneinfo import ZoneInfo

    from ..services import ical

    return ical.check(gcal.ical_urls(db), ZoneInfo(get_settings().timezone))


@router.get("/auth/google/login")
def google_login(db=Depends(get_db)):
    try:
        return {"url": gcal.login_url(db)}
    except gcal.NotConfigured as e:
        raise HTTPException(400, str(e))


@router.get("/auth/google/callback")
def google_callback(code: str = "", state: str = "", error: str = "", db=Depends(get_db)):
    front = get_settings().frontend_url.rstrip("/")
    if error or not code:
        return RedirectResponse(f"{front}/settings?google=denied")
    try:
        gcal.handle_callback(db, code, state)
    except ValueError:
        return RedirectResponse(f"{front}/settings?google=error")
    return RedirectResponse(f"{front}/settings?google=connected")


@router.delete("/auth/google")
def google_disconnect(db=Depends(get_db)):
    gcal.disconnect(db)
    return {"ok": True}
