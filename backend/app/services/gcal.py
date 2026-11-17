"""Google Calendar 연동 (OAuth 2.0, 읽기 전용 범위).
토큰은 암호화하여 저장하며 로그에 남기지 않는다. 일정 생성은 2차 단계로 미뤄 두었다."""
import json
import secrets
import time
from datetime import datetime, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select

from ..config import get_settings
from ..core import appsettings, crypto
from ..models import AppSetting, OAuthAccount

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE_CAL = "https://www.googleapis.com/auth/calendar.readonly"
SCOPE_TASKS = "https://www.googleapis.com/auth/tasks.readonly"


class NotConfigured(RuntimeError):
    pass


def _creds(db):
    cid, sec = appsettings.get(db, "google_client_id"), appsettings.get(db, "google_client_secret")
    if not cid or not sec:
        raise NotConfigured("Google OAuth 클라이언트가 설정되지 않았습니다.")
    return cid, sec


def scopes(db) -> list[str]:
    s = ["openid", "email", SCOPE_CAL]  # 최소 범위(읽기 전용)로 시작
    if appsettings.get_bool(db, "google_tasks_sync"):
        s.append(SCOPE_TASKS)
    return s


def login_url(db) -> str:
    cid, _ = _creds(db)
    state = secrets.token_urlsafe(24)
    db.merge(AppSetting(key="_google_oauth_state", value=state, encrypted=False))
    db.commit()
    return AUTH_URL + "?" + urlencode({
        "client_id": cid, "redirect_uri": get_settings().google_redirect_uri, "response_type": "code",
        "scope": " ".join(scopes(db)), "access_type": "offline", "prompt": "consent", "state": state})


def handle_callback(db, code: str, state: str) -> OAuthAccount:
    saved = db.get(AppSetting, "_google_oauth_state")
    if not saved or not state or not secrets.compare_digest(saved.value, state):
        raise ValueError("OAuth state 가 일치하지 않습니다.")
    db.delete(saved)
    cid, sec = _creds(db)
    r = httpx.post(TOKEN_URL, data={"code": code, "client_id": cid, "client_secret": sec,
                                    "redirect_uri": get_settings().google_redirect_uri,
                                    "grant_type": "authorization_code"}, timeout=30)
    if r.status_code >= 400:
        raise ValueError(f"토큰 교환 실패 (HTTP {r.status_code})")
    tok = r.json()
    tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 60
    email = ""
    try:
        info = httpx.get("https://openidconnect.googleapis.com/v1/userinfo",
                         headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=15)
        email = info.json().get("email", "") if info.status_code == 200 else ""
    except httpx.HTTPError:
        pass
    acc = db.scalar(select(OAuthAccount).where(OAuthAccount.provider == "google"))
    if acc is None:
        acc = OAuthAccount(provider="google", token_encrypted="")
        db.add(acc)
    acc.email, acc.scopes = email, tok.get("scope", "")
    acc.token_encrypted = crypto.encrypt(json.dumps(tok))
    db.commit()
    return acc


def account(db) -> OAuthAccount | None:
    return db.scalar(select(OAuthAccount).where(OAuthAccount.provider == "google"))


def disconnect(db):
    acc = account(db)
    if acc:
        try:
            tok = json.loads(crypto.decrypt(acc.token_encrypted))
            httpx.post("https://oauth2.googleapis.com/revoke", params={"token": tok.get("refresh_token") or tok["access_token"]}, timeout=10)
        except Exception:  # noqa: BLE001 — 폐기 실패와 무관하게 로컬 토큰은 삭제한다
            pass
        db.delete(acc)
        db.commit()


class ReauthRequired(RuntimeError):
    pass


def _access_token(db, acc: OAuthAccount) -> str:
    tok = json.loads(crypto.decrypt(acc.token_encrypted))
    if tok.get("expires_at", 0) > time.time():
        return tok["access_token"]
    if not tok.get("refresh_token"):
        raise ReauthRequired()
    cid, sec = _creds(db)
    r = httpx.post(TOKEN_URL, data={"client_id": cid, "client_secret": sec, "grant_type": "refresh_token",
                                    "refresh_token": tok["refresh_token"]}, timeout=30)
    if r.status_code >= 400:  # 테스트 상태 앱은 refresh token 이 7일 뒤 만료된다
        raise ReauthRequired()
    new = r.json()
    tok.update(access_token=new["access_token"], expires_at=time.time() + new.get("expires_in", 3600) - 60)
    acc.token_encrypted = crypto.encrypt(json.dumps(tok))
    db.commit()
    return tok["access_token"]


def parse_events(items: list[dict], tz: ZoneInfo) -> list[dict]:
    out = []
    for e in items:
        if e.get("status") == "cancelled":
            continue
        s, en = e.get("start", {}), e.get("end", {})
        all_day = "date" in s
        start = s.get("date") if all_day else datetime.fromisoformat(s["dateTime"]).astimezone(tz).isoformat()
        end = en.get("date") if all_day else (datetime.fromisoformat(en["dateTime"]).astimezone(tz).isoformat() if en.get("dateTime") else None)
        out.append({"id": e.get("id"), "title": e.get("summary") or "(제목 없음)", "start": start, "end": end,
                    "all_day": all_day, "location": e.get("location", ""), "link": e.get("htmlLink", "")})
    return sorted(out, key=lambda x: (not x["all_day"], x["start"]))


def events(db, days: int = 1) -> dict:
    """오늘 0시부터 days 일 동안의 일정(시간순)."""
    acc = account(db)
    if acc is None:
        try:
            _creds(db)
            return {"connected": False, "configured": True, "events": []}
        except NotConfigured:
            return {"connected": False, "configured": False, "events": []}
    tz = ZoneInfo(get_settings().timezone)
    start = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        token = _access_token(db, acc)
        r = httpx.get("https://www.googleapis.com/calendar/v3/calendars/primary/events",
                      headers={"Authorization": f"Bearer {token}"},
                      params={"timeMin": start.isoformat(), "timeMax": (start + timedelta(days=days)).isoformat(),
                              "singleEvents": "true", "orderBy": "startTime", "maxResults": 50}, timeout=30)
    except ReauthRequired:
        return {"connected": True, "configured": True, "email": acc.email, "reauth_required": True, "events": []}
    except httpx.HTTPError:
        return {"connected": True, "configured": True, "email": acc.email, "error": "Google Calendar에 연결할 수 없습니다.", "events": []}
    if r.status_code == 401:
        return {"connected": True, "configured": True, "email": acc.email, "reauth_required": True, "events": []}
    if r.status_code >= 400:
        return {"connected": True, "configured": True, "email": acc.email, "error": f"Google Calendar 오류 (HTTP {r.status_code})", "events": []}
    return {"connected": True, "configured": True, "email": acc.email, "events": parse_events(r.json().get("items", []), tz)}


def fetch_tasks(db) -> list[dict]:
    """Google Tasks(옵션). 읽기 전용으로 가져온다."""
    acc = account(db)
    if acc is None or SCOPE_TASKS not in (acc.scopes or ""):
        return []
    token = _access_token(db, acc)
    r = httpx.get("https://tasks.googleapis.com/tasks/v1/lists/@default/tasks",
                  headers={"Authorization": f"Bearer {token}"}, params={"showCompleted": "false", "maxResults": 100}, timeout=30)
    if r.status_code >= 400:
        return []
    return [{"id": t["id"], "title": t.get("title", ""), "due": (t.get("due") or "")[:10] or None}
            for t in r.json().get("items", []) if t.get("title")]
