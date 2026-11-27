"""문헌 직접 검색: 사용자가 입력한 문장·키워드로 관련 문헌을 찾아 추천한다.

관심 영역 수집과 같은 문헌 소스 어댑터(OpenAlex 우선), 임베딩, 선호 프로필, 설정된 LLM 을 함께 쓴다.
  1) 검색 계획 — LLM 이 입력(한국어 가능)을 영어 학술 검색어와 핵심어로 바꾼다. LLM 이 없으면 키워드 사전 + 입력 그대로.
  2) 소스 검색 — 각 소스를 관련도순으로 조회하고 DOI·제목으로 병합한다.
  3) 1차 점수 — 소스 순위 · 핵심어 일치 · 임베딩 유사도(관련도) + 내 선호(좋아요 유사도·프로필).
  4) AI 재정렬 — 상위 후보를 LLM 이 검색 의도와 비교해 관련도(0~3)와 한 줄 근거를 붙인다.
  5) 상위 문헌은 초록 기반 요약을 만든다(기존 요약 규칙·캐시 재사용).
검색 결과 문헌은 papers 에 저장되지만 관심 세트에는 넣지 않으므로 ‘문헌 추천’ 목록은 바뀌지 않는다.
좋아요·관심없음 피드백은 추천과 같은 선호 프로필에 반영된다."""
import logging
import re
from datetime import date, timedelta

import numpy as np
from sqlalchemy import select

from ..core import appsettings, embedding as emb_mod, llm as llm_mod
from ..models import Feedback, Paper, PaperSearch, PaperSummary
from . import interests, literature as lit, papers as papers_svc, recommend as rec

log = logging.getLogger("pensieve.paper_search")

PER_QUERY = 25       # 소스·검색어 하나당 가져올 건수
MAX_CANDIDATES = 60  # 점수를 매길 최대 후보 수
RERANK_TOP = 20      # LLM 이 다시 판단할 상위 후보 수
SUMMARIZE_TOP = 5    # 자동 요약할 상위 문헌 수
KEEP = 40            # 저장할 결과 수
SOURCE_LABEL = {"openalex": "OpenAlex", "arxiv": "arXiv", "pubmed": "PubMed", "crossref": "Crossref",
                "semanticscholar": "Semantic Scholar"}

PLAN_SYSTEM = """당신은 학술 문헌 검색 도우미입니다. 사용자의 요청(한국어 또는 영어)을 읽고 학술 데이터베이스(OpenAlex, PubMed, arXiv, Crossref)에
넣을 검색 계획을 다음 JSON 으로만 출력합니다.
{"intent":"요청을 한국어 한 문장으로 요약",
 "queries":["영어 학술 검색어 1", "영어 학술 검색어 2(선택)", "영어 학술 검색어 3(선택)"],
 "keywords":[{"term":"영어 핵심어","term_ko":"한국어 표기(없으면 빈 문자열)"}],
 "year_from":null, "year_to":null}
규칙:
- queries 는 1~3개, 각각 2~8 단어의 영어 검색어. 가장 핵심적인 것을 먼저 씁니다. 불필요한 말(논문, 찾아줘, 최신 등)은 넣지 않습니다.
- keywords 는 관련 문헌의 제목·초록에 나올 핵심 용어 3~8개(동의어·약어 포함 가능).
- 요청에 연도·기간이 명시된 경우에만 year_from / year_to 를 정수로 채웁니다. 그 외에는 null.
- 요청에 없는 주제를 덧붙이지 않습니다."""

RERANK_SYSTEM = """당신은 학술 문헌 선별 도우미입니다. 사용자의 검색 요청과 후보 문헌 목록(제목·저널·연도·초록 일부)을 보고,
각 문헌이 요청과 얼마나 관련 있는지 판단해 다음 JSON 으로만 출력합니다.
{"items":[{"i":1,"score":3,"reason":"한국어 한 문장 근거"}, ...]}
- score: 3=요청에 정확히 부합, 2=관련 있음, 1=주변 주제, 0=관련 없음.
- reason 은 제공된 제목·초록에 근거해 왜 관련 있는지(또는 없는지) 40자 안팎으로 씁니다. 초록에 없는 내용을 지어내지 않습니다.
- 모든 후보에 대해 i 번호 그대로 한 항목씩 출력합니다."""

_STOP = {"논문", "문헌", "연구", "관련", "찾아", "찾아줘", "검색", "추천", "최신", "최근", "대한", "관한", "에서", "으로", "그리고",
         "the", "and", "for", "with", "of", "on", "in", "a", "an", "to", "paper", "papers", "about", "recent", "latest"}


def _tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]+|[가-힣]{2,}", text):
        w2 = re.sub(r"(을|를|이|가|은|는|의|에|와|과|로|으로|에서|에\s*대한|관련)$", "", w) if re.match(r"[가-힣]", w) else w
        if len(w2) >= 2 and w2.lower() not in _STOP:
            out.append(w2)
    return list(dict.fromkeys(out))


def plan(db, query: str) -> dict:
    """검색 계획. 실패해도 항상 쓸 수 있는 계획을 돌려준다."""
    llm = llm_mod.get_llm(db)
    if llm is not None:
        try:
            data = llm_mod.parse_json(llm_mod.cached_complete(db, llm, PLAN_SYSTEM, f"요청: {query}", max_tokens=1200))
            qs = [str(q).strip()[:200] for q in (data.get("queries") or []) if str(q).strip()][:3]
            kws = []
            for k in data.get("keywords") or []:
                if isinstance(k, dict) and str(k.get("term", "")).strip():
                    kws.append({"term": str(k["term"]).strip()[:80], "term_ko": str(k.get("term_ko") or "").strip()[:80]})
                elif isinstance(k, str) and k.strip():
                    kws.append({"term": k.strip()[:80], "term_ko": ""})
            if qs:
                yr = lambda v: int(v) if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()) else None  # noqa: E731
                return {"planner": "llm", "model": llm.model, "intent": str(data.get("intent") or "")[:300], "queries": qs,
                        "keywords": kws[:10], "year_from": yr(data.get("year_from")), "year_to": yr(data.get("year_to"))}
        except (llm_mod.LLMError, ValueError, AttributeError, TypeError) as e:
            log.warning("search plan via LLM failed: %s", type(e).__name__)
    # LLM 없음/실패: 키워드 사전에서 찾은 영어 용어 + 입력 그대로
    hits = [h for h in interests.suggest_from_dictionary(query) if h.get("relation") == "core"][:6]
    kws = [{"term": h["term"], "term_ko": h.get("term_ko", "")} for h in hits]
    seen = {k["term"].lower() for k in kws} | {k["term_ko"] for k in kws if k["term_ko"]}
    kws += [{"term": t, "term_ko": ""} for t in _tokens(query) if t.lower() not in seen][:8]
    queries = []
    if re.search(r"[가-힣]", query) and hits:  # 한국어 입력은 사전 번역어로 먼저 찾는다
        queries.append(" ".join(h["term"] for h in hits[:4]))
    eng = " ".join(t for t in _tokens(query) if re.match(r"[A-Za-z0-9]", t))
    if eng and eng not in queries:
        queries.append(eng)
    if not queries:
        queries.append(query.strip()[:200])
    return {"planner": "dictionary", "model": "", "intent": "", "queries": queries[:3], "keywords": kws[:10],
            "year_from": None, "year_to": None,
            "notice": "LLM이 설정되지 않아(또는 응답 오류) 키워드 사전과 입력 문장으로 검색했습니다. 한국어 입력은 영어 키워드로 바꿔 쓰면 더 정확합니다."}


def _key(p: lit.PaperData) -> str:
    return f"doi:{p.doi}" if p.doi else f"t:{lit.title_key(p.title)}"


def _adapters(db) -> dict:
    email = appsettings.get(db, "contact_email")
    names = [n.strip() for n in appsettings.get(db, "literature_sources").split(",") if n.strip() in lit.ADAPTERS]
    keys = {"pubmed": appsettings.get(db, "ncbi_api_key"), "semanticscholar": appsettings.get(db, "semantic_scholar_api_key")}
    return {n: lit.ADAPTERS[n](contact_email=email, api_key=keys.get(n, "")) for n in names}


def _rerank(db, query: str, intent: str, papers: list[Paper]) -> dict[int, tuple[float, str]]:
    llm = llm_mod.get_llm(db)
    if llm is None or not papers:
        return {}
    lines = []
    for i, p in enumerate(papers, 1):
        yr = p.published_date.year if p.published_date else "연도 미상"
        ab = re.sub(r"\s+", " ", p.abstract or "")[:500] or "(초록 없음)"
        lines.append(f"[{i}] {p.title} ({p.journal or '저널 미상'}, {yr})\n초록: {ab}")
    prompt = f"검색 요청: {query}\n" + (f"요청 요약: {intent}\n" if intent else "") + "\n후보 문헌:\n" + "\n\n".join(lines)
    try:
        data = llm_mod.parse_json(llm_mod.cached_complete(db, llm, RERANK_SYSTEM, prompt, max_tokens=3000))
    except (llm_mod.LLMError, ValueError, AttributeError) as e:
        log.warning("search rerank failed: %s", type(e).__name__)
        return {}
    items = data.get("items", data) if isinstance(data, dict) else data
    out = {}
    for it in items if isinstance(items, list) else []:
        try:
            i, sc = int(it["i"]), float(it["score"])
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= i <= len(papers):
            out[papers[i - 1].id] = (max(0.0, min(3.0, sc)) / 3.0, str(it.get("reason") or "")[:200])
    return out


def run(db, ctx, search_id: int, adapters: dict | None = None) -> dict:
    """작업 큐에서 실행되는 검색 본체."""
    s = db.get(PaperSearch, search_id)
    s.status = "running"
    db.commit()
    try:
        out = _run(db, ctx, s, adapters)
    except Exception as e:
        db.rollback()
        s = db.get(PaperSearch, search_id)
        s.status, s.message = "error", (str(e) if isinstance(e, RuntimeError) else f"검색 중 오류가 발생했습니다 ({type(e).__name__}).")
        db.commit()
        raise
    return out


def _run(db, ctx, s: PaperSearch, adapters: dict | None) -> dict:
    ctx.update(progress=0.05, message="검색 계획을 세우는 중")
    pl = plan(db, s.query)
    years = int((s.options or {}).get("years") or 0)
    today = date.today()
    from_d = today - timedelta(days=round(365.25 * years)) if years else date(1900, 1, 1)
    to_d = today
    if pl.get("year_from") and 1900 <= pl["year_from"] <= today.year:
        from_d = max(from_d, date(pl["year_from"], 1, 1))
    if pl.get("year_to") and 1900 <= pl["year_to"] <= today.year:
        to_d = min(to_d, date(pl["year_to"], 12, 31))
    if from_d > to_d:
        from_d = date(to_d.year, 1, 1)
    pl["date_from"], pl["date_to"] = from_d.isoformat(), to_d.isoformat()
    s.plan = pl
    db.commit()

    adapters = adapters if adapters is not None else _adapters(db)
    if not adapters:
        raise RuntimeError("사용할 문헌 소스가 없습니다. 설정에서 문헌 소스를 하나 이상 켜 주세요.")
    found, errors, engine, hits_by = [], {}, {}, {}
    steps, done = len(adapters) * len(pl["queries"]), 0
    for name, ad in adapters.items():
        for q in pl["queries"]:
            done += 1
            if name in errors:
                continue
            ctx.update(progress=0.1 + 0.45 * done / steps, message=f"{name}: ‘{q}’ 검색 중")
            try:
                res = ad.search(q, from_d, to_d, limit=PER_QUERY, sort="relevance")
            except Exception as e:  # noqa: BLE001 — 한 소스의 실패가 전체 검색을 막지 않게 한다
                errors[name] = type(e).__name__
                log.warning("search source %s failed: %s", name, type(e).__name__)
                continue
            for i, p in enumerate(res):  # 소스가 매긴 관련도 순위 → 0~1
                k = _key(p)
                engine[k] = max(engine.get(k, 0.0), 1.0 / (1.0 + 0.12 * i))
                hits_by.setdefault(k, set()).add(name)
                if p.doi:  # 같은 문헌이 다른 소스에선 DOI 없이 올 수 있다
                    tk = f"t:{lit.title_key(p.title)}"
                    engine[tk] = max(engine.get(tk, 0.0), engine[k])
                    hits_by.setdefault(tk, set()).add(name)
            found += res
    if not found and errors and len(errors) == len(adapters):
        raise RuntimeError("문헌 소스에 연결하지 못했습니다(" + ", ".join(errors) + "). 네트워크 상태를 확인한 뒤 다시 시도해 주세요.")
    merged = [p for p in lit.merge(found) if p.url or p.doi]

    def eng(p: lit.PaperData) -> tuple[float, set]:
        ks = [k for k in (p.doi and f"doi:{p.doi}", f"t:{lit.title_key(p.title)}") if k]
        srcs = set().union(*(hits_by.get(k, set()) for k in ks))
        base = max((engine.get(k, 0.0) for k in ks), default=0.0)
        return min(1.0, base + 0.08 * max(0, len(srcs) - 1)), srcs  # 여러 소스에서 함께 찾으면 가산

    merged.sort(key=lambda p: -eng(p)[0])
    merged = merged[:MAX_CANDIDATES]
    ctx.update(progress=0.6, message=f"후보 {len(merged)}건 저장·분석 중")
    embedder = emb_mod.get_embedder(db)
    rows = [(papers_svc.upsert_paper(db, p, embedder), *eng(p)) for p in merged]
    db.commit()

    # ---- 1차 점수: 관련도 + 내 선호 ----
    qvec = embedder.embed([" ".join([s.query, *pl["queries"]])])[0]
    kw = [{"term": k["term"], "term_ko": k.get("term_ko", ""), "weight": "normal"} for k in pl["keywords"]] or \
        [{"term": t, "term_ko": "", "weight": "normal"} for t in _tokens(s.query)]
    flat = {"high": 1.0, "normal": 1.0, "low": 1.0}
    fbs = {f.paper_id: f for f in db.scalars(select(Feedback)).all()}
    fb_papers = {p.id: p for p in db.scalars(select(Paper).where(Paper.id.in_(fbs.keys()))).all()} if fbs else {}
    vec = lambda p: emb_mod.from_blob(p.embedding) if p.embedding else None  # noqa: E731
    liked = [vec(fb_papers[i]) for i, f in fbs.items() if f.verdict == "like" and fb_papers[i].embedding]
    disliked = [vec(fb_papers[i]) for i, f in fbs.items()
                if f.verdict == "dislike" and "already_read" not in (f.reason_tags or []) and fb_papers[i].embedding]
    prof = papers_svc.get_profile(db)
    profile = {"positive": prof.positive, "negative": prof.negative}
    scored = []
    for row, engine_s, srcs in rows:
        v = vec(row)
        lex, matched = rec.keyword_match(row.title, row.abstract, kw, flat)
        sim = float(max(0.0, v @ qvec)) if v is not None and v.shape == qvec.shape else 0.0
        sim_s = min(1.0, sim / 0.6)
        relevance = 0.45 * engine_s + 0.35 * lex + 0.20 * sim_s
        r = rec.score_paper(title=row.title, abstract=row.abstract, journal=row.journal, vec=v, keywords=[],
                            liked_vecs=liked, disliked_vecs=disliked, profile=profile, n_feedback=len(fbs))
        # 키워드 항이 빠진 선호 점수: 좋아요 유사도·프로필 일치 − 관심없음 패널티
        b = r["breakdown"]
        personal = max(0.0, min(1.0, 0.5 * b["embedding"] + 0.5 * b["profile"] - 0.5 * b["dislike_penalty"]))
        scored.append({"paper_id": row.id, "engine": round(engine_s, 3), "lex": round(lex, 3), "sim": round(sim_s, 3),
                       "relevance": round(relevance, 3), "personal": round(personal, 3),
                       "prior": 0.8 * relevance + 0.2 * personal, "matched": matched[:5], "sources_hit": sorted(srcs),
                       "liked_similar": b["embedding"] >= 0.35, "profile_hits": r["profile_hits"][:3],
                       "disliked_similar": b["dislike_penalty"] >= 0.35})
    scored.sort(key=lambda x: -x["prior"])

    # ---- AI 재정렬 ----
    ctx.update(progress=0.75, message="AI 모델이 관련도를 판단하는 중")
    top = [db.get(Paper, x["paper_id"]) for x in scored[:RERANK_TOP]]
    ai = _rerank(db, s.query, pl.get("intent", ""), top)
    for x in scored:
        if x["paper_id"] in ai:
            x["ai"], x["ai_reason"] = round(ai[x["paper_id"]][0], 3), ai[x["paper_id"]][1]
            x["score"] = round(0.55 * x["ai"] + 0.45 * x["prior"], 4)
        else:
            x["ai"], x["ai_reason"] = None, ""
            x["score"] = round(x["prior"] * (0.75 if ai else 1.0), 4)  # AI 가 본 후보보다 앞서지 않게
        x.pop("prior")
    scored.sort(key=lambda x: -x["score"])
    pl["reranked"] = bool(ai)
    pl["rerank_model"] = llm_mod.get_llm(db).model if ai else ""

    # ---- 상위 문헌 요약 ----
    ctx.update(progress=0.88, message="상위 문헌 요약 중")
    summarized = 0
    if llm_mod.get_llm(db) is not None:
        for x in [x for x in scored if x["ai"] is None or x["ai"] > 0][:SUMMARIZE_TOP]:
            if papers_svc.summarize(db, db.get(Paper, x["paper_id"])).get("status") == "ok":
                summarized += 1
    s.plan = {**pl, "source_errors": errors, "candidates": len(rows), "summarized": summarized}
    s.results = scored[:KEEP]
    s.status, s.message = "done", ""
    db.commit()
    return {"search_id": s.id, "count": len(s.results), "source_errors": errors}


def explain(x: dict) -> str:
    """결과마다 '이 문헌을 찾은 이유' — 실제 점수 근거로만 만든다."""
    parts = []
    if x.get("ai_reason"):
        parts.append(f"AI 판단: {x['ai_reason']}")
    if x.get("matched"):
        parts.append("검색 핵심어 " + ", ".join(f"‘{m}’" for m in x["matched"][:4]) + " 포함")
    if x.get("sources_hit"):
        parts.append(", ".join(SOURCE_LABEL.get(n, n) for n in x["sources_hit"]) + " 검색 결과 상위")
    if x.get("liked_similar"):
        parts.append("좋아요한 논문과 내용이 유사")
    if x.get("profile_hits"):
        parts.append("선호 프로필(" + ", ".join(x["profile_hits"]) + ")과 맞음")
    if x.get("disliked_similar"):
        parts.append("관심없음으로 표시한 논문과 비슷한 면이 있어 순위를 낮춤")
    return " · ".join(parts) + "." if parts else "검색 결과에 포함된 문헌입니다."


def items(db, s: PaperSearch) -> list[dict]:
    ids = [x["paper_id"] for x in s.results or []]
    if not ids:
        return []
    papers = {p.id: p for p in db.scalars(select(Paper).where(Paper.id.in_(ids))).all()}
    fbs = {f.paper_id: f for f in db.scalars(select(Feedback).where(Feedback.paper_id.in_(ids))).all()}
    sums = {}
    for sm in db.scalars(select(PaperSummary).where(PaperSummary.paper_id.in_(ids)).order_by(PaperSummary.id)).all():
        sums[sm.paper_id] = sm
    out = []
    for x in s.results:
        p = papers.get(x["paper_id"])
        if p is None:  # 문헌이 지워진 경우
            continue
        out.append({**papers_svc.paper_base(p, fbs.get(p.id), sums.get(p.id)), "score": x["score"],
                    "breakdown": {"relevance": x["relevance"], "personal": x["personal"], "ai": x["ai"]},
                    "cold_start": False, "reason": explain(x), "ai_reason": x.get("ai_reason", "")})
    return out


def summary_out(s: PaperSearch) -> dict:
    return {"id": s.id, "query": s.query, "status": s.status, "message": s.message, "job_id": s.job_id,
            "options": s.options or {}, "count": len(s.results or []),
            "created_at": s.created_at.isoformat(timespec="seconds") if s.created_at else None}
