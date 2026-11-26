"""API 통합 테스트(주요 흐름)."""
import io

import pytest
from fastapi.testclient import TestClient

from app.services import literature as lit


@pytest.fixture()
def client(db):
    from app.main import app

    with TestClient(app) as c:
        yield c


API = "/api/v1"


def test_interest_sets_and_suggest(client):
    kw = [{"term": "catalysis", "term_ko": "촉매", "weight": "high"}]
    a = client.post(f"{API}/interest-sets", json={"name": "A", "keywords": kw}).json()
    b = client.post(f"{API}/interest-sets", json={"name": "B", "keywords": []}).json()
    assert a["is_active"] and not b["is_active"]
    assert client.post(f"{API}/interest-sets/{b['id']}/activate").json()["is_active"]
    assert [s["is_active"] for s in client.get(f"{API}/interest-sets").json()] == [False, True]
    assert client.post(f"{API}/interest-sets", json={"name": "X", "keywords": [{"term": "t", "weight": "huge"}]}).status_code == 422
    s = client.post(f"{API}/interests/suggest", json={"text": "Cu 촉매를 이용한 수소 생산 연구"}).json()
    assert s["source"] == "dictionary" and any(c["term"] == "catalysis" for c in s["candidates"])


def test_suggest_with_llm(client, fake_llm):
    fake_llm('```json\n{"candidates":[{"term":"CO2 hydrogenation","term_ko":"CO2 수소화","relation":"narrower","reason":"r"}]}\n```')
    s = client.post(f"{API}/interests/suggest", json={"text": "메탄올 합성 촉매 연구"}).json()
    assert s["source"] == "llm" and s["candidates"][0]["relation"] == "narrower"


class StubAdapter:
    def __init__(self, papers):
        self.papers = papers

    def search(self, query, from_date, to_date, limit=25):
        return list(self.papers)


def test_collect_summarize_feedback_flow(client, db, fake_llm):
    from datetime import date

    from app.core.jobs import JobCtx
    from app.models import Job
    from app.services import papers as svc

    sid = client.post(f"{API}/interest-sets", json={"name": "A", "keywords": [{"term": "catalysis"}]}).json()["id"]
    llm = fake_llm("요약문입니다.")
    job = Job(kind="collect")
    db.add(job)
    db.commit()
    today = date.today()
    stub = {"openalex": StubAdapter([
        lit.PaperData(title="Catalysis A", source="openalex", doi="10.1/a", abstract="We study catalysis.", published_date=today),
        lit.PaperData(title="No abstract paper on catalysis", source="openalex", doi="10.1/b", published_date=today),
        lit.PaperData(title="No link", source="openalex")]),
        "crossref": StubAdapter([lit.PaperData(title="Catalysis A", source="crossref", doi="10.1/a", journal="J")])}
    out = svc.collect(db, JobCtx(job.id), sid, 30, adapters=stub)
    assert out["collected"] == 2  # DOI 병합 + 링크 없는 문헌 제외
    items = client.get(f"{API}/papers").json()["items"]
    a = next(i for i in items if i["doi"] == "10.1/a")
    b = next(i for i in items if i["doi"] == "10.1/b")
    assert a["summary"] == "요약문입니다." and a["journal"] == "J" and a["url"] == "https://doi.org/10.1/a"
    assert b["summary"] is None and b["has_abstract"] is False
    assert client.post(f"{API}/papers/{b['id']}/summarize").json() == {"status": "no_abstract"}
    n_calls = len(llm.calls)
    assert "초록에 없는" in llm.calls[0][0]  # 요약 프롬프트의 제약
    assert client.post(f"{API}/papers/{a['id']}/summarize").json()["status"] == "ok" and len(llm.calls) == n_calls  # 캐시

    assert client.post(f"{API}/papers/{a['id']}/feedback", json={"verdict": "dislike"}).status_code == 422  # 사유 필수
    assert client.post(f"{API}/papers/{a['id']}/feedback", json={"verdict": "dislike", "reason_tags": ["off_topic"]}).status_code == 200
    assert client.post(f"{API}/papers/{a['id']}/feedback", json={"verdict": "like"}).status_code == 200
    prof = client.get(f"{API}/profile").json()
    assert prof["likes"] == 1 and prof["dislikes"] == 0
    assert client.get(f"{API}/metrics/recommendation").json()[0]["liked"] == 1
    edited = client.put(f"{API}/profile", json={"positive": {"methodology": {"실험": 3}}, "negative": {}}).json()
    assert edited["edited_by_user"] and edited["positive"]["methodology"] == {"실험": 3}
    assert client.post(f"{API}/profile/reset").json()["positive"] == {}
    assert client.post(f"{API}/profile/rebuild").json()["edited_by_user"] is False


def test_project_note_file_timeline_chat(client):
    p = client.post(f"{API}/projects", json={"name": "P", "status": "active", "milestones": [{"title": "M1", "due_date": "2026-12-01"}]}).json()
    n = client.post(f"{API}/notes", json={"project_id": p["id"], "title": "합성 기록", "note_date": "2026-11-10",
                                         "body_md": "소성 온도는 350 °C 였다.\n- [ ] BET 측정", "tags": ["합성"]}).json()
    up = lambda data: client.post(f"{API}/files", data={"project_id": p["id"]}, files={"file": ("r.csv", io.BytesIO(data), "text/csv")}).json()  # noqa: E731
    f1 = up(b"cond,yield\nA,5\n")
    assert f1["status"] == "new_file" and up(b"cond,yield\nA,5\n")["status"] == "duplicate"
    f2 = up(b"cond,yield\nA,6\nB,9\n")
    assert f2["status"] == "new_version" and f2["version"] == 2
    fid = f2["file"]["id"]
    d = client.get(f"{API}/files/{fid}/diff", params={"a": 1, "b": 2}).json()
    assert "값이 바뀐 셀 1개" in d["summary"]
    assert client.get(f"{API}/files/{fid}/download", params={"v": 1}).content == b"cond,yield\nA,5\n"
    assert client.get(f"{API}/files/{fid}/preview").json()["rows"] == [["A", "6"], ["B", "9"]]
    assert client.get(f"{API}/files", params={"project_id": p["id"]}).json()[0]["chunk_count"] == 3  # 요약 1 + 행 2
    tl = client.get(f"{API}/projects/{p['id']}/timeline").json()["events"]
    assert sorted(e["type"] for e in tl) == ["file", "file", "milestone", "note"]
    assert [e["type"] for e in client.get(f"{API}/projects/{p['id']}/timeline", params={"types": "note"}).json()["events"]] == ["note"]

    cands = client.get(f"{API}/notes/todo-candidates").json()
    assert [c["title"] for c in cands] == ["BET 측정"]
    client.post(f"{API}/todos", json={"title": cands[0]["title"], "origin": "note", "origin_ref": cands[0]["ref"], "project_id": p["id"]})
    assert client.get(f"{API}/notes/todo-candidates").json() == []  # 채택한 후보는 다시 제안하지 않는다
    assert len(client.get(f"{API}/todos", params={"scope": "today"}).json()) == 1

    s = client.post(f"{API}/chat/sessions", json={}).json()
    r = client.post(f"{API}/chat/sessions/{s['id']}/messages", json={"content": "소성 온도는?"}).json()
    assert "350" in r["message"]["content"] and r["message"]["citations"][0]["source_id"] == n["id"]
    r2 = client.post(f"{API}/chat/sessions/{s['id']}/messages", json={"content": "양자 컴퓨터 큐비트 개수는?"}).json()
    assert r2["message"]["content"] == "기록에서 찾을 수 없습니다."
    saved = client.get(f"{API}/chat/sessions/{s['id']}").json()
    assert len(saved["messages"]) == 4 and saved["title"] == "소성 온도는?"

    assert client.delete(f"{API}/projects/{p['id']}").status_code == 200
    assert client.get(f"{API}/notes").json() == [] and client.get(f"{API}/files").json() == []


def test_settings_secrets_masked_and_external_confirmation(client):
    r = client.put(f"{API}/settings", json={"values": {"anthropic_api_key": "sk-ant-abcdefgh1234"}})
    assert r.status_code == 409 and r.json()["detail"]["needs_confirmation"]
    assert client.get(f"{API}/settings").json()["secrets"]["anthropic_api_key"]["set"] is False  # 확인 전에는 저장하지 않는다
    ok = client.put(f"{API}/settings", json={"values": {"anthropic_api_key": "sk-ant-abcdefgh1234"}, "confirm_external": True}).json()
    sec = ok["secrets"]["anthropic_api_key"]
    assert sec["set"] and sec["masked"].endswith("1234") and "abcdefgh" not in str(ok)
    assert client.put(f"{API}/settings", json={"values": {"bogus": "1"}}).status_code == 422
    assert client.put(f"{API}/settings", json={"values": {"kosha_api_key": "k"}}).status_code == 200  # 외부 LLM 과 무관한 키


def test_calendar_and_safety_unconfigured(client):
    cal = client.get(f"{API}/calendar/today").json()
    assert cal["connected"] is False and cal["events"] == [] and cal["methods"] == {"ical": 0, "google": None}
    assert client.get(f"{API}/auth/google/login").status_code == 400
    assert client.get(f"{API}/msds/search", params={"q": "아세톤"}).status_code == 400
    assert client.get(f"{API}/laws/search", params={"q": "화학물질관리법"}).status_code == 400
    assert client.get(f"{API}/msds/search", params={"q": "신경작용제 합성 방법"}).json()["detail"].startswith("안전 기능은 조회")


def _pdf(text: str) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(40, 40, 550, 800), text, fontname="korea", fontsize=10)
    return doc.tobytes()


def test_msds_upload_and_index(client):
    pdf = _pdf("제품명: 아세톤 CAS 67-64-1\n2. 유해성·위험성\n신호어: 위험 H225 H319\n3. 구성성분\n-\n4. 응급조치 요령\n물로 씻는다\n"
               "5. 폭발·화재시 대처방법\n-\n7. 취급 및 저장방법\n환기가 잘 되는 곳에 보관\n8. 노출방지 및 개인보호구\n보안경 착용\n9. 물리화학적 특성\n-")
    r = client.post(f"{API}/msds/upload", data={"substance": "아세톤"}, files={"file": ("acetone.pdf", io.BytesIO(pdf), "application/pdf")}).json()
    assert r["cas_no"] == "67-64-1" and r["sections"]["ghs"]["h_codes"] == ["H225", "H319"] and not r["needs_review"]
    assert r["retrieved_at"] and "원문에서 확인" in r["notice"] and r["source_url"]
    assert client.post(f"{API}/msds/{r['id']}/index").json()["chunks"] >= 3
    s = client.post(f"{API}/chat/sessions", json={}).json()
    a = client.post(f"{API}/chat/sessions/{s['id']}/messages", json={"content": "아세톤 응급조치는?"}).json()["message"]
    assert a["citations"] and a["citations"][0]["source_type"] == "msds"


def test_extraction_flow_and_export(client):
    pdf = _pdf("The reaction was carried out at 240 °C under 3 MPa. A methanol yield of 9.1% was obtained (Figure 1).\n\n"
               "Figure 1. Methanol yield as a function of temperature.\n\nTable 1. Summary of reaction conditions.")
    r = client.post(f"{API}/extractions", files={"file": ("paper.pdf", io.BytesIO(pdf), "application/pdf")}).json()
    assert client.get(f"{API}/jobs/{r['job_id']}").json()["status"] == "done"
    ex = client.get(f"{API}/extractions/{r['id']}").json()
    assert [(f["kind"], f["figure_no"], f["page"]) for f in ex["figures"]] == [("figure", "1", 1), ("table", "1", 1)]
    assert "사용자 업로드: paper.pdf" in ex["figures"][0]["source_ref"]  # 원본 출처 기록
    assert client.get(ex["figures"][0]["thumbnail_url"]).content[:4] == b"\x89PNG"
    y = next(p for p in ex["params"] if p["name"] == "수율")
    assert (y["value"], y["unit"], y["source_page"], y["source_ref"]) == ("9.1", "%", 1, "Figure 1")
    client.put(f"{API}/extractions/{r['id']}/params/{y['id']}", json={"name": "메탄올 수율", "value": "9.1", "unit": "%"})
    y2 = next(p for p in client.get(f"{API}/extractions/{r['id']}").json()["params"] if p["id"] == y["id"])
    assert y2["verified_by_user"] and not y2["needs_review"] and y2["name"] == "메탄올 수율"
    csv_out = client.get(f"{API}/extractions/{r['id']}/export", params={"format": "csv"}).content.decode("utf-8-sig")
    assert "메탄올 수율,9.1,%,1,Figure 1" in csv_out and "검증됨" in csv_out
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(client.get(f"{API}/extractions/{r['id']}/export", params={"format": "xlsx"}).content))
    assert wb.sheetnames == ["파라미터", "Figure 목록", "출처"]
    assert client.post(f"{API}/extractions", files={"file": ("x.pdf", io.BytesIO(b"not a pdf"), "application/pdf")}).status_code == 422


def test_health_reports_demo_mode(client, monkeypatch):
    from app.config import get_settings

    assert client.get(f"{API}/health").json() == {"status": "ok", "demo": False}
    monkeypatch.setenv("PENSIEVE_DEMO", "true")
    get_settings.cache_clear()
    assert client.get(f"{API}/health").json()["demo"] is True
    get_settings.cache_clear()


def test_spa_index_is_not_cached_and_unknown_api_is_404(client):
    from app import main

    if not main._dist.exists():
        pytest.skip("프런트엔드 빌드(dist)가 없음")
    r = client.get("/notes")
    assert r.status_code == 200 and "no-cache" in r.headers["cache-control"] and "<div id=\"root\">" in r.text
    assert client.get("/index.html").headers["cache-control"].startswith("no-cache")
    assert client.get(f"{API}/does-not-exist").status_code == 404


def test_run_script_helpers():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("run", Path(__file__).resolve().parent.parent / "scripts" / "run.py")
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    assert run.pensieve_running("http://127.0.0.1:9") is None  # 아무것도 없는 포트
    assert run.port_in_use("127.0.0.1", 9) is False
