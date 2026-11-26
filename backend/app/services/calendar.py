"""통합 캘린더: Google 일정(읽기 전용) + Pensieve 안의 내 일정·할 일 마감·마일스톤·노트 작성일.

모든 항목은 같은 모양의 dict 로 돌려준다.
  {id, kind, title, start, end, all_day, location, link, calendar, project_id, project, done, priority, memo, editable}
- kind: google | event(내 일정) | todo | milestone | note
- start/end: 시간 일정은 앱 시간대가 붙은 ISO 시각, 종일 일정은 YYYY-MM-DD.
  종일 일정의 end 는 마지막 날의 다음 날(배타적, iCal·Google 과 같은 규칙). 하루짜리 할 일 등은 end=None.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from ..config import get_settings
from ..models import LocalEvent, Milestone, Note, Project, Todo
from . import gcal

KINDS = ("google", "event", "todo", "milestone", "note")


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def _item(**kw) -> dict:
    base = {"id": "", "kind": "", "title": "", "start": "", "end": None, "all_day": True, "location": "", "link": "",
            "calendar": "", "project_id": None, "project": "", "done": False, "priority": "", "memo": "", "editable": False}
    base.update(kw)
    return base


def event_out(ev: LocalEvent, projects: dict[int, str] | None = None) -> dict:
    z = tz()
    if ev.all_day:
        s = ev.start.date().isoformat()
        e = (ev.end.date() if ev.end else ev.start.date() + timedelta(days=1)).isoformat()
    else:
        s = ev.start.replace(tzinfo=z).isoformat()
        e = ev.end.replace(tzinfo=z).isoformat() if ev.end else None
    return _item(id=f"event:{ev.id}", kind="event", title=ev.title, start=s, end=e, all_day=ev.all_day,
                 location=ev.location or "", calendar="내 일정", project_id=ev.project_id,
                 project=(projects or {}).get(ev.project_id, "") if ev.project_id else "", memo=ev.memo or "",
                 editable=True, event_id=ev.id)


def local_events_between(db, start: datetime, end: datetime, projects: dict[int, str] | None = None) -> list[dict]:
    """[start, end) 와 겹치는 내 일정. start/end 는 앱 시간대 기준(시간대 정보는 떼고 비교)."""
    rs, re_ = start.replace(tzinfo=None), end.replace(tzinfo=None)
    rows = db.scalars(select(LocalEvent).where(LocalEvent.start < re_)).all()
    out = []
    for ev in rows:
        if ev.end is not None and ev.end > ev.start:
            hit = ev.end > rs
        else:  # 끝이 없거나 0분짜리 일정
            hit = ev.start >= rs or (ev.all_day and ev.start + timedelta(days=1) > rs)
        if hit:
            out.append(event_out(ev, projects))
    return out


def _sort_key(x: dict):
    return (x["start"][:10], not x["all_day"], x["start"], x["kind"] != "google", x["title"])


def range_items(db, start_d: date, end_d: date) -> dict:
    """start_d ~ end_d(배타적) 사이의 모든 레이어 항목과 Google 연결 상태."""
    z = tz()
    start = datetime.combine(start_d, time(0), tzinfo=z)
    end = datetime.combine(end_d, time(0), tzinfo=z)
    projects = {p.id: p.name for p in db.scalars(select(Project)).all()}
    g = gcal.events_between(db, start, end)
    items: list[dict] = []
    for e in g["events"]:
        items.append(_item(**{k: e.get(k) for k in ("id", "title", "start", "end", "all_day", "location", "link", "calendar")},
                           kind="google"))
        items[-1]["id"] = f"google:{e.get('id') or len(items)}"
        items[-1]["location"] = items[-1]["location"] or ""
        items[-1]["link"] = items[-1]["link"] or ""
        items[-1]["calendar"] = items[-1]["calendar"] or "Google"
    items += local_events_between(db, start, end, projects)
    for t in db.scalars(select(Todo).where(Todo.due_date >= start_d, Todo.due_date < end_d)).all():
        items.append(_item(id=f"todo:{t.id}", kind="todo", title=t.title, start=t.due_date.isoformat(), calendar="할 일 마감",
                           project_id=t.project_id, project=projects.get(t.project_id, "") if t.project_id else "",
                           done=t.done, priority=t.priority, todo_id=t.id))
    for m in db.scalars(select(Milestone).where(Milestone.due_date >= start_d, Milestone.due_date < end_d)).all():
        items.append(_item(id=f"milestone:{m.id}", kind="milestone", title=m.title, start=m.due_date.isoformat(),
                           calendar="마일스톤", project_id=m.project_id, project=projects.get(m.project_id, ""), done=m.done))
    for n in db.scalars(select(Note).where(Note.note_date >= start_d, Note.note_date < end_d)).all():
        items.append(_item(id=f"note:{n.id}", kind="note", title=n.title, start=n.note_date.isoformat(), calendar="연구 노트",
                           project_id=n.project_id, project=projects.get(n.project_id, "") if n.project_id else "",
                           note_id=n.id))
    items.sort(key=_sort_key)
    google = {k: g.get(k) for k in ("connected", "methods", "errors", "error", "reauth_required") if k in g}
    return {"start": start_d.isoformat(), "end": end_d.isoformat(), "timezone": str(z), "items": items, "google": google}


def with_local(db, g: dict, start: datetime, end: datetime) -> dict:
    """오늘/다가오는 일정 응답(Google)에 내 일정을 합친다. 기존 필드는 그대로 두고 kind 만 더한다."""
    for e in g["events"]:
        e.setdefault("kind", "google")
    projects = {p.id: p.name for p in db.scalars(select(Project)).all()}
    local = local_events_between(db, start, end, projects)
    g["events"] = sorted(g["events"] + local, key=lambda x: (x["start"][:10], not x["all_day"], x["start"]))
    g["local_count"] = len(local)
    return g
