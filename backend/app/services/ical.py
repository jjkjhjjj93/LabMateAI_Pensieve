"""iCal(ICS) 주소로 일정 읽기 — OAuth 클라이언트나 API 키 없이 연결한다.

- Google 캘린더: 설정 → (내 캘린더) → 캘린더 통합 → "iCal 형식의 비공개 주소"
- Outlook: 설정 → 캘린더 → 공유 캘린더 → 캘린더 게시 → ICS 링크
- 그 밖에 iCal 구독 주소를 제공하는 캘린더

비공개 주소는 아는 사람 누구나 일정을 볼 수 있는 '비밀번호' 같은 값이므로 암호화해 저장하고,
화면·로그·오류 메시지에는 전체 주소를 남기지 않는다. 읽기 전용이다."""
import ipaddress
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

MAX_BYTES = 5 * 1024 * 1024
CACHE_TTL = 300  # 초 — 같은 주소를 짧은 시간에 반복해서 내려받지 않는다
_cache: dict[str, tuple[float, bytes]] = {}
_lock = threading.Lock()


class IcalError(RuntimeError):
    pass


def parse_urls(text: str) -> list[str]:
    """줄바꿈·쉼표로 구분된 주소 목록. webcal:// 은 https:// 로 바꾼다."""
    out = []
    for raw in (text or "").replace(",", "\n").splitlines():
        u = raw.strip()
        if not u:
            continue
        if u.lower().startswith("webcal://"):
            u = "https://" + u[9:]
        if u not in out:
            out.append(u)
    return out


def validate(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise IcalError("https:// 로 시작하는 iCal 주소를 넣어 주세요.")
    host = parts.hostname.lower()
    if host in ("localhost",) or host.endswith(".local"):
        raise IcalError("내부 주소는 쓸 수 없습니다.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local:
            raise IcalError("내부 주소는 쓸 수 없습니다.")
    except ValueError:
        pass
    if len(url) > 2000:
        raise IcalError("주소가 너무 깁니다.")


def label(url: str, index: int) -> str:
    """화면 표시용 — 비밀 경로는 숨긴다."""
    return f"주소 {index + 1} ({urlsplit(url).hostname or '?'})"


def fetch(url: str, force: bool = False) -> bytes:
    validate(url)
    now = time.time()
    with _lock:
        hit = _cache.get(url)
        if hit and not force and now - hit[0] < CACHE_TTL:
            return hit[1]
    try:
        with httpx.stream("GET", url, timeout=20, follow_redirects=True,
                          headers={"User-Agent": "PENSIEVE-calendar/1.0", "Accept": "text/calendar, */*"}) as r:
            if r.status_code == 404:
                raise IcalError("주소를 찾을 수 없습니다(HTTP 404). 비공개 주소가 재설정되었거나 일부만 복사되었을 수 있습니다.")
            if r.status_code in (401, 403):
                raise IcalError(f"접근이 거부되었습니다(HTTP {r.status_code}). 회사·학교 계정은 관리자가 비공개 주소를 막아 두었을 수 있습니다.")
            if r.status_code >= 400:
                raise IcalError(f"캘린더 서버 오류(HTTP {r.status_code}). 잠시 후 다시 시도하세요.")
            buf = bytearray()
            for chunk in r.iter_bytes():
                buf += chunk
                if len(buf) > MAX_BYTES:
                    raise IcalError("캘린더 파일이 너무 큽니다(5MB 초과).")
    except httpx.HTTPError as e:
        raise IcalError(f"캘린더 서버에 연결할 수 없습니다({type(e).__name__}). 인터넷 연결과 주소를 확인하세요.") from None
    data = bytes(buf)
    if b"BEGIN:VCALENDAR" not in data[:4096].upper():
        raise IcalError("iCal 형식이 아닙니다. Google 캘린더의 ‘공개 주소’가 아니라 ‘iCal 형식의 비공개 주소’를 복사했는지 확인하세요.")
    with _lock:
        _cache[url] = (now, data)
    return data


def _as_tz(v, tz: ZoneInfo):
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=tz)).astimezone(tz)
    return v


def parse(data: bytes, start: datetime, end: datetime, tz: ZoneInfo) -> tuple[str, list[dict]]:
    """[start, end) 구간의 일정(반복 일정 펼침, 취소 일정 제외). 반환: (캘린더 이름, 일정 목록)."""
    import icalendar
    import recurring_ical_events
    import x_wr_timezone

    try:
        cal = x_wr_timezone.to_standard(icalendar.Calendar.from_ical(data))
        occurrences = recurring_ical_events.of(cal).between(start, end)
    except Exception as e:  # noqa: BLE001 — 손상된 파일
        raise IcalError(f"iCal 파일을 해석하지 못했습니다({type(e).__name__}).") from None
    name = str(cal.get("X-WR-CALNAME") or "").strip()
    out = []
    for ev in occurrences:
        if str(ev.get("STATUS") or "").upper() == "CANCELLED":
            continue
        s = ev.get("DTSTART")
        if s is None:
            continue
        sv = _as_tz(s.dt, tz)
        e = ev.get("DTEND")
        ev_end = _as_tz(e.dt, tz) if e is not None else None
        if ev_end is None and ev.get("DURATION") is not None:
            ev_end = sv + ev.get("DURATION").dt
        all_day = not isinstance(sv, datetime)
        start_s = sv.isoformat() if isinstance(sv, (date, datetime)) else str(sv)
        out.append({"id": f"{ev.get('UID', '')}:{start_s}", "title": str(ev.get("SUMMARY") or "(제목 없음)"),
                    "start": start_s, "end": ev_end.isoformat() if ev_end is not None else None, "all_day": all_day,
                    "location": str(ev.get("LOCATION") or ""), "link": str(ev.get("URL") or ""), "calendar": name})
    return name, out


def events(urls: list[str], start: datetime, end: datetime, tz: ZoneInfo) -> dict:
    """여러 iCal 주소의 일정을 합친다. 한 주소의 실패가 다른 주소를 막지 않는다."""
    evs, errors, calendars = [], [], []
    for i, url in enumerate(urls):
        try:
            name, items = parse(fetch(url), start, end, tz)
            calendars.append({"index": i, "label": label(url, i), "name": name, "count": len(items)})
            evs += items
        except IcalError as e:
            errors.append({"index": i, "label": label(url, i), "message": str(e)})
    return {"events": evs, "errors": errors, "calendars": calendars}


def check(urls: list[str], tz: ZoneInfo) -> list[dict]:
    """설정 화면의 '연결 확인': 각 주소를 새로 내려받아 앞으로 30일 일정 수를 센다."""
    start = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    for i, url in enumerate(urls):
        try:
            name, items = parse(fetch(url, force=True), start, start + timedelta(days=30), tz)
            out.append({"index": i, "label": label(url, i), "ok": True, "name": name, "upcoming": len(items)})
        except IcalError as e:
            out.append({"index": i, "label": label(url, i), "ok": False, "message": str(e)})
    return out
