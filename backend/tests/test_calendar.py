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
