"""캘린더 iCal 주소 연결(OAuth 클라이언트 불필요)."""
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import gcal, ical

TZ = ZoneInfo("Asia/Seoul")
ICS = (Path(__file__).parent / "fixtures" / "google_calendar.ics").read_bytes()
URL = "https://calendar.google.com/calendar/ical/me%40gmail.com/private-abcdef123456/basic.ics"
API = "/api/v1"


def day(s: str):
    d = datetime.fromisoformat(s).replace(tzinfo=TZ)
    return d, d + timedelta(days=1)


def titles(evs):
    return [e["title"] for e in evs]


def test_parse_recurrence_exceptions_allday_utc_and_cancelled():
    name, evs = ical.parse(ICS, *day("2026-11-30"), TZ)
    assert name == "연구실 일정"
    by = {e["title"]: e for e in evs}
    assert set(by) == {"랩미팅", "학회 초록 마감", "지도교수 면담"}  # 취소된 세미나는 제외
    assert by["랩미팅"]["start"] == "2026-11-30T10:00:00+09:00" and by["랩미팅"]["location"] == "공학관 301호"
    assert by["지도교수 면담"]["start"] == "2026-11-30T14:00:00+09:00"  # UTC 05:00 → KST 14:00
    assert by["학회 초록 마감"]["all_day"] and by["학회 초록 마감"]["start"] == "2026-11-30"
    assert titles(ical.parse(ICS, *day("2026-11-23"), TZ)[1]) == []  # EXDATE 로 빠진 회차
    moved = ical.parse(ICS, *day("2026-12-07"), TZ)[1]
    assert [(e["title"], e["start"]) for e in moved] == [("랩미팅 (시간 변경)", "2026-12-07T14:00:00+09:00")]


def test_parse_urls_and_validation():
    assert ical.parse_urls(f" webcal://example.com/a.ics \n{URL}, {URL}\n\n") == ["https://example.com/a.ics", URL]
    for bad in ["http://example.com/a.ics", "https://localhost/a.ics", "https://192.168.0.5/a.ics", "ftp://x/a.ics"]:
        with pytest.raises(ical.IcalError):
            ical.validate(bad)
    assert "private" not in ical.label(URL, 0) and ical.label(URL, 0) == "주소 1 (calendar.google.com)"


class FakeStream:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_bytes(self):
        for i in range(0, len(self.body), 65536):
            yield self.body[i:i + 65536]


@pytest.fixture()
def serve(monkeypatch):
    """httpx.stream 을 가짜 서버로 바꾼다. routes: url → (status, body) 또는 예외."""
    routes, calls = {}, []

    def stream(method, url, **kw):
        calls.append(url)
        r = routes[url]
        if isinstance(r, Exception):
            raise r
        return FakeStream(*r)

    monkeypatch.setattr(httpx, "stream", stream)
    ical._cache.clear()
    yield routes, calls
    ical._cache.clear()


def test_fetch_errors_are_explained_without_leaking_url(serve):
    routes, _ = serve
    cases = {
        "https://a.example/404.ics": ((404, b""), "재설정"),
        "https://a.example/403.ics": ((403, b""), "관리자"),
        "https://a.example/html.ics": ((200, b"<!doctype html><html>calendar</html>"), "비공개 주소"),
        "https://a.example/big.ics": ((200, b"BEGIN:VCALENDAR\n" + b"x" * (ical.MAX_BYTES + 10)), "5MB"),
        "https://a.example/down.ics": (httpx.ConnectError("boom https://a.example/down.ics"), "연결할 수 없습니다"),
    }
    for url, (resp, msg) in cases.items():
        routes[url] = resp
        with pytest.raises(ical.IcalError) as e:
            ical.fetch(url)
        assert msg in str(e.value) and url not in str(e.value)


def test_fetch_is_cached(serve):
    routes, calls = serve
    routes[URL] = (200, ICS)
    ical.fetch(URL)
    ical.fetch(URL)
    assert len(calls) == 1
    ical.fetch(URL, force=True)
    assert len(calls) == 2


def test_one_bad_url_does_not_hide_others(serve):
    routes, _ = serve
    routes[URL] = (200, ICS)
    routes["https://b.example/gone.ics"] = (404, b"")
    r = ical.events([URL, "https://b.example/gone.ics"], *day("2026-11-30"), TZ)
    assert len(r["events"]) == 3 and r["errors"][0]["label"] == "주소 2 (b.example)"


@pytest.fixture()
def client(db):
    from app.main import app

    with TestClient(app) as c:
        yield c


def test_calendar_api_with_ical_url(client, db, serve):
    routes, _ = serve
    routes[URL] = (200, ICS)
    assert client.get(f"{API}/calendar/today").json()["connected"] is False
    assert client.put(f"{API}/settings", json={"values": {"calendar_ical_urls": URL}}).status_code == 200  # 외부 LLM 확인 불필요
    st = client.get(f"{API}/settings").json()
    assert st["secrets"]["calendar_ical_urls"]["set"] and "private-abcdef" not in str(st)  # 암호화 저장, 화면에 비밀 경로 없음
    from app.models import AppSetting
    assert "private-abcdef" not in db.get(AppSetting, "calendar_ical_urls").value
    r = gcal.events(db, days=1, now=datetime(2026, 11, 30, 9, 0, tzinfo=TZ))
    assert r["connected"] and r["methods"]["ical"] == 1 and titles(r["events"]) == ["학회 초록 마감", "랩미팅", "지도교수 면담"]
    up = client.get(f"{API}/calendar/upcoming", params={"days": 14}).json()  # 실제 오늘 기준: 매주 월요일 랩미팅
    assert up["connected"] and any(e["title"].startswith("랩미팅") for e in up["events"])
    chk = client.get(f"{API}/calendar/ical/check").json()
    assert chk[0]["ok"] and chk[0]["name"] == "연구실 일정" and chk[0]["upcoming"] >= 1
    routes[URL] = (404, b"")
    bad = client.get(f"{API}/calendar/ical/check").json()[0]
    assert bad["ok"] is False and "재설정" in bad["message"]


def test_partial_failure_is_not_an_error_but_total_failure_is(db, serve):
    from app.core import appsettings

    routes, _ = serve
    routes[URL] = (200, ICS)
    routes["https://b.example/gone.ics"] = (404, b"")
    appsettings.set(db, "calendar_ical_urls", f"{URL}\nhttps://b.example/gone.ics")
    thursday = datetime(2026, 11, 26, 9, 0, tzinfo=TZ)  # 일정이 없는 날
    r = gcal.events(db, now=thursday)
    assert r["events"] == [] and len(r["errors"]) == 1 and "error" not in r  # 정상 주소는 "오늘 일정 없음"
    routes[URL] = (404, b"")
    ical._cache.clear()
    assert "재설정" in gcal.events(db, now=thursday)["error"]


# ---- 통합 캘린더: Google + 내 일정 + 할 일 마감 + 마일스톤 + 노트 ----
def test_integrated_range_merges_all_layers(client, db, serve):
    from app.models import Milestone, Note, Project, Todo

    routes, _ = serve
    routes[URL] = (200, ICS)
    client.put(f"{API}/settings", json={"values": {"calendar_ical_urls": URL}})
    p = Project(name="촉매 프로젝트")
    db.add(p)
    db.commit()
    db.add_all([Todo(title="초록 제출", due_date=datetime(2026, 11, 30).date(), project_id=p.id),
                Todo(title="범위 밖", due_date=datetime(2027, 1, 5).date()),
                Milestone(project_id=p.id, title="1차 실험 완료", due_date=datetime(2026, 11, 28).date()),
                Note(title="XRD 측정", note_date=datetime(2026, 11, 27).date(), project_id=p.id)])
    db.commit()
    ev = client.post(f"{API}/calendar/events", json={"title": "학회 발표 연습", "start": "2026-11-30T16:00", "end": "2026-11-30T17:30",
                                                     "location": "세미나실", "project_id": p.id}).json()
    assert ev["kind"] == "event" and ev["start"] == "2026-11-30T16:00:00+09:00" and ev["editable"] and ev["project"] == "촉매 프로젝트"
    trip = client.post(f"{API}/calendar/events", json={"title": "학회 출장", "start": "2026-11-29", "end": "2026-12-01", "all_day": True}).json()
    assert trip["start"] == "2026-11-29" and trip["end"] == "2026-12-02"  # 마지막 날 포함 → 배타적 끝

    r = client.get(f"{API}/calendar/range", params={"start": "2026-11-23", "end": "2026-12-07"}).json()
    kinds = {}
    for it in r["items"]:
        kinds.setdefault(it["kind"], []).append(it["title"])
    assert {"랩미팅", "학회 초록 마감", "지도교수 면담"} <= set(kinds["google"])
    assert kinds["event"] == ["학회 출장", "학회 발표 연습"] and kinds["todo"] == ["초록 제출"]
    assert kinds["milestone"] == ["1차 실험 완료"] and kinds["note"] == ["XRD 측정"]
    assert all(not it["editable"] for it in r["items"] if it["kind"] == "google") and r["google"]["connected"]
    todo = next(it for it in r["items"] if it["kind"] == "todo")
    assert todo["project"] == "촉매 프로젝트" and todo["all_day"] and todo["start"] == "2026-11-30"
    day30 = [it["title"] for it in r["items"] if it["start"][:10] == "2026-11-30"]
    assert day30.index("학회 초록 마감") < day30.index("랩미팅") < day30.index("학회 발표 연습")  # 종일 먼저, 그다음 시각순

    # 여러 날 일정은 시작 전 구간에서도 겹치면 보인다
    r2 = client.get(f"{API}/calendar/range", params={"start": "2026-12-01", "end": "2026-12-02"}).json()
    assert [it["title"] for it in r2["items"] if it["kind"] == "event"] == ["학회 출장"]
    r3 = client.get(f"{API}/calendar/range", params={"start": "2026-12-02", "end": "2026-12-03"}).json()
    assert [it for it in r3["items"] if it["kind"] == "event"] == []  # 배타적 끝 다음 날에는 안 보임

    # 수정·삭제
    up = client.put(f"{API}/calendar/events/{ev['event_id']}", json={"title": "발표 리허설", "start": "2026-12-01T09:00",
                                                                     "project_id": p.id}).json()
    assert up["title"] == "발표 리허설" and up["end"] is None
    assert client.put(f"{API}/calendar/events/{ev['event_id']}", json={"title": "x", "start": "2026-12-01T09:00",
                                                                       "end": "2026-12-01T08:00"}).status_code == 400
    assert client.put(f"{API}/calendar/events/999", json={"title": "x", "start": "2026-12-01T09:00"}).status_code == 404
    assert client.delete(f"{API}/calendar/events/{trip['event_id']}").json()["ok"]
    r4 = client.get(f"{API}/calendar/range", params={"start": "2026-11-23", "end": "2026-12-07"}).json()
    assert [it["title"] for it in r4["items"] if it["kind"] == "event"] == ["발표 리허설"]


def test_range_validation_and_no_google(client):
    assert client.get(f"{API}/calendar/range", params={"start": "2026-12-01", "end": "2026-12-01"}).status_code == 400
    assert client.get(f"{API}/calendar/range", params={"start": "2026-01-01", "end": "2026-05-01"}).status_code == 400
    assert client.post(f"{API}/calendar/events", json={"title": "x", "start": "2026-12-01T09:00", "project_id": 42}).status_code == 400
    r = client.get(f"{API}/calendar/range", params={"start": "2026-11-01", "end": "2026-12-13"}).json()
    assert r["items"] == [] and r["google"]["connected"] is False  # Google 미연결이어도 Pensieve 항목은 볼 수 있음


def test_today_includes_local_events(client):
    from app.services.calendar import tz

    now = datetime.now(tz())
    client.post(f"{API}/calendar/events", json={"title": "오늘 회의", "start": now.replace(hour=23, minute=0).strftime("%Y-%m-%dT%H:%M")})
    t = client.get(f"{API}/calendar/today").json()
    assert t["local_count"] == 1 and [e["kind"] for e in t["events"]] == ["event"] and t["events"][0]["title"] == "오늘 회의"
    up = client.get(f"{API}/calendar/upcoming", params={"days": 7}).json()
    assert any(e["title"] == "오늘 회의" for e in up["events"])
