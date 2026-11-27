"""문헌 직접 검색: 검색 계획(LLM/사전) → 소스 검색(관련도순) → 점수 → AI 재정렬 → 요약."""
import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.services import literature as lit, paper_search

API = "/api/v1"
TODAY = date.today()


class Stub:
    def __init__(self, papers, fail=False):
        self.papers, self.fail, self.calls = papers, fail, []

    def search(self, query, from_date, to_date, limit=25, sort="date"):
        self.calls.append((query, from_date, to_date, sort))
        if self.fail:
            raise ConnectionError("down")
        return list(self.papers)


def P(title, doi, abstract="", journal="J Catal"):
    return lit.PaperData(title=title, source="openalex", doi=doi, abstract=abstract, journal=journal, published_date=TODAY)


PAPERS = [  # 소스가 준 순서: 관련 낮은 것이 맨 앞
    P("Deep learning for protein folding", "10.1/z", "Neural networks predict protein structures."),
    P("Cu/ZnO catalysts for CO2 hydrogenation to methanol", "10.1/a", "We report Cu/ZnO catalysts for CO2 hydrogenation to methanol."),
    P("In2O3 catalyst for methanol synthesis from CO2", "10.1/b", "Indium oxide catalysts convert CO2 to methanol selectively."),
    P("No abstract methanol paper", "10.1/c"),
]


def llm_reply(system, prompt):
    if system == paper_search.PLAN_SYSTEM:
        return json.dumps({"intent": "CO2로 메탄올을 만드는 촉매", "queries": ["CO2 hydrogenation methanol catalyst", "methanol synthesis CO2"],
                           "keywords": [{"term": "CO2 hydrogenation", "term_ko": "CO2 수소화"}, {"term": "methanol", "term_ko": "메탄올"}],
                           "year_from": None, "year_to": None}, ensure_ascii=False)
    if system == paper_search.RERANK_SYSTEM:
        order = {"Deep learning": 0, "Cu/ZnO": 2, "In2O3": 3, "No abstract": 1}
        items = []
        for line in prompt.splitlines():
            if line.startswith("["):
                i = int(line[1:line.index("]")])
                sc = next(v for k, v in order.items() if k in line)
                items.append({"i": i, "score": sc, "reason": "요청 주제와 일치" if sc >= 2 else "다른 주제"})
        return "```json\n" + json.dumps({"items": items}, ensure_ascii=False) + "\n```"
    return "요약문입니다."


@pytest.fixture()
def client(db):
    from app.main import app

    with TestClient(app) as c:
        yield c


def test_search_with_llm_plan_rerank_and_summary(client, db, fake_llm, monkeypatch):
    llm = fake_llm(llm_reply)
    oa, cr = Stub(PAPERS), Stub([P("Cu/ZnO catalysts for CO2 hydrogenation to methanol", "10.1/a", journal="Crossref J")])
    monkeypatch.setattr(paper_search, "_adapters", lambda db: {"openalex": oa, "crossref": cr})
    r = client.post(f"{API}/papers/search", json={"query": "CO2를 메탄올로 바꾸는 촉매 논문 찾아줘", "years": 3}).json()
    assert client.get(f"{API}/jobs/{r['job_id']}").json()["status"] == "done"
    s = client.get(f"{API}/papers/searches/{r['search_id']}").json()
    assert s["status"] == "done" and s["plan"]["planner"] == "llm" and s["plan"]["reranked"]
    # LLM 이 만든 영어 검색어로, 관련도순으로, 기간(최근 3년)을 지켜 검색
    assert [c[0] for c in oa.calls] == ["CO2 hydrogenation methanol catalyst", "methanol synthesis CO2"]
    assert all(c[3] == "relevance" for c in oa.calls) and (TODAY - oa.calls[0][1]).days in (1095, 1096)
    titles = [i["title"] for i in s["items"]]
    assert titles[0].startswith("In2O3") and titles[1].startswith("Cu/ZnO") and titles[-1].startswith("Deep learning")
    top = s["items"][0]
    assert top["reason"].startswith("AI 판단: 요청 주제와 일치") and "‘methanol’" in top["reason"]
    assert top["summary"] == "요약문입니다." and top["breakdown"]["ai"] == 1.0
    cu = s["items"][1]
    assert "Crossref, OpenAlex 검색 결과 상위" in cu["reason"]  # 두 소스에서 함께 찾음
    assert any("다른 주제" in c[1] or "후보 문헌" in c[1] for c in llm.calls)
    # 검색 결과는 관심 세트(문헌 추천 목록)에 들어가지 않는다
    client.post(f"{API}/interest-sets", json={"name": "A", "keywords": [{"term": "zeolite"}]})
    assert client.get(f"{API}/papers", params={"range": "all"}).json()["items"] == []
    # 피드백은 같은 선호 프로필로 들어간다
    assert client.post(f"{API}/papers/{top['id']}/feedback", json={"verdict": "like"}).json()["ok"]
    s2 = client.get(f"{API}/papers/searches/{r['search_id']}").json()
    assert s2["items"][0]["feedback"]["verdict"] == "like" and s2["feedback_count"] == 1
    hist = client.get(f"{API}/papers/searches").json()
    assert hist[0]["query"].startswith("CO2를") and hist[0]["count"] == 4
    assert client.delete(f"{API}/papers/searches/{r['search_id']}").json()["ok"]
    assert client.get(f"{API}/papers/searches/{r['search_id']}").status_code == 404


def test_search_without_llm_uses_dictionary(db):
    from app.core.jobs import JobCtx
    from app.models import Job, PaperSearch

    stub = Stub(PAPERS)
    s = PaperSearch(query="촉매 반응 연구 논문", options={"years": 0})
    job = Job(kind="paper_search")
    db.add_all([s, job])
    db.commit()
    out = paper_search.run(db, JobCtx(job.id), s.id, adapters={"openalex": stub})
    db.refresh(s)
    assert out["count"] == 4 and s.status == "done" and s.plan["planner"] == "dictionary" and "notice" in s.plan
    assert "catalysis" in stub.calls[0][0].lower() and stub.calls[0][1] == date(1900, 1, 1)  # 전체 기간
    assert not s.plan["reranked"] and all(x["ai"] is None for x in s.results)
    assert all(x["relevance"] > 0 for x in s.results[:3])


def test_all_sources_fail_marks_error(db):
    from app.core.jobs import JobCtx
    from app.models import Job, PaperSearch

    s = PaperSearch(query="methanol catalyst")
    job = Job(kind="paper_search")
    db.add_all([s, job])
    db.commit()
    with pytest.raises(RuntimeError):
        paper_search.run(db, JobCtx(job.id), s.id, adapters={"openalex": Stub([], fail=True)})
    db.refresh(s)
    assert s.status == "error" and "연결하지 못했습니다" in s.message


def test_plan_tokens_and_validation(client, db):
    assert paper_search._tokens("페로브스카이트 태양전지의 안정성 관련 최신 논문") == ["페로브스카이트", "태양전지", "안정성"]
    assert client.post(f"{API}/papers/search", json={"query": "a"}).status_code == 422


def test_adapters_relevance_params():
    import httpx

    seen = []

    def handler(req):
        seen.append(req.url)
        if "arxiv" in req.url.host:
            return httpx.Response(200, text='<feed xmlns="http://www.w3.org/2005/Atom"></feed>')
        if "eutils" in req.url.host:
            return httpx.Response(200, json={"esearchresult": {"idlist": []}})
        return httpx.Response(200, json={"results": [], "message": {"items": []}})

    c = httpx.Client(transport=httpx.MockTransport(handler))
    d0, d1 = date(2020, 1, 1), date(2026, 1, 1)
    for name in ("openalex", "arxiv", "pubmed", "crossref"):
        lit.ADAPTERS[name](client=c).search("CO2 methanol catalyst", d0, d1, sort="relevance")
    oa, ax, pm, cr = (dict(u.params) for u in seen)
    assert "sort" not in oa and "sort" not in cr  # 기본 관련도순
    assert ax["sortBy"] == "relevance" and ax["search_query"].startswith("(all:CO2 AND all:methanol AND all:catalyst)")
    assert pm["sort"] == "relevance"
    lit.ADAPTERS["openalex"](client=c).search("x", d0, d1)
    assert dict(seen[-1].params)["sort"] == "publication_date:desc"  # 관심 영역 수집은 그대로 최신순
