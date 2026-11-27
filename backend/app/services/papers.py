"""문헌 수집(배치/수동), 요약, 순위 계산, 피드백 → 프로필."""
import logging
from datetime import date, timedelta

from sqlalchemy import select

from ..core import appsettings, embedding as emb_mod, llm as llm_mod
from ..models import (Feedback, InterestKeyword, InterestSet, Paper, PaperSet, PaperSummary, PreferenceProfile,
                      RecMetric)
from . import literature as lit, recommend as rec

log = logging.getLogger("pensieve.papers")
PROMPT_VERSION = "v1"

SUMMARY_SYSTEM = """당신은 학술 논문 초록 요약 도우미입니다. 아래 규칙을 반드시 지킵니다.
1. 오직 제공된 초록에 적힌 내용만 사용합니다. 초록에 없는 수치, 결과, 배경 지식, 추측을 절대 추가하지 않습니다.
2. 3~5문장으로, 배경 → 방법 → 결과 → 의의 순서로 씁니다. 초록에 해당 요소가 없으면 그 요소는 생략합니다(지어내지 않습니다).
3. 초록의 수치와 고유명사는 그대로 옮깁니다.
4. {lang} 로 작성하고, 요약문만 출력합니다(머리말·목록·인용 표시 없이)."""

PROFILE_SYSTEM = """논문의 제목·저널·초록을 읽고 다음 JSON 만 출력하세요.
{"methodology":["시뮬레이션|실험|메타분석|리뷰|정성연구|기계학습|이론·모델링|임상 중 해당하는 것"],
 "journal_type":"정규 학술지|프리프린트|레터·속보|리뷰 저널|학술대회|미상",
 "style":["초록 서술 특징을 짧은 명사구로 1~3개 (예: 정량 수치 중심, 새 방법 제안, 메커니즘 규명, 응용 지향)"]}
초록에 근거가 있는 것만 고릅니다."""


def active_set(db, set_id: int | None = None) -> InterestSet | None:
    if set_id:
        return db.get(InterestSet, set_id)
    return db.scalar(select(InterestSet).where(InterestSet.is_active.is_(True))) or db.scalar(select(InterestSet))


def kw_dicts(s: InterestSet | None) -> list[dict]:
    return [{"term": k.term, "term_ko": k.term_ko, "weight": k.weight} for k in (s.keywords if s else [])]


def upsert_paper(db, p: lit.PaperData, embedder, is_demo=False) -> Paper:
    key = lit.title_key(p.title)
    row = (db.scalar(select(Paper).where(Paper.doi == p.doi)) if p.doi else None) or \
        db.scalar(select(Paper).where(Paper.title_key == key))
    if row is None:
        row = Paper(title=p.title, title_key=key, doi=p.doi, authors=p.authors, journal=p.journal,
                    published_date=p.published_date, abstract=p.abstract, url=p.url, oa_pdf_url=p.oa_pdf_url,
                    sources=p.source.split(","), is_demo=is_demo)
        db.add(row)
    else:  # 빈 필드만 보강
        for f in ("abstract", "journal", "url", "oa_pdf_url", "published_date", "doi"):
            if not getattr(row, f) and getattr(p, f):
                setattr(row, f, getattr(p, f))
        row.sources = sorted(set(row.sources or []) | set(p.source.split(",")))
    if row.embedding is None or row.embed_model != embedder.name:
        row.embedding = emb_mod.to_blob(embedder.embed([f"{row.title}. {row.abstract}"])[0])
        row.embed_model = embedder.name
    db.flush()
    return row


def collect(db, ctx, set_id: int | None = None, days: int = 30, adapters: dict | None = None) -> dict:
    """관심 세트의 키워드로 각 소스를 조회하여 저장한다(작업 큐에서 실행)."""
    s = active_set(db, set_id)
    if s is None or not s.keywords:
        return {"collected": 0, "message": "관심 연구 영역에 키워드가 없습니다."}
    order = {"high": 0, "normal": 1, "low": 2}
    kws = sorted(s.keywords, key=lambda k: order.get(k.weight, 1))[:8]
    to_d, from_d = date.today(), date.today() - timedelta(days=days)
    email = appsettings.get(db, "contact_email")
    if adapters is None:
        names = [n.strip() for n in appsettings.get(db, "literature_sources").split(",") if n.strip() in lit.ADAPTERS]
        keys = {"pubmed": appsettings.get(db, "ncbi_api_key"), "semanticscholar": appsettings.get(db, "semantic_scholar_api_key")}
        adapters = {n: lit.ADAPTERS[n](contact_email=email, api_key=keys.get(n, "")) for n in names}
    found, errors, steps, done = [], {}, len(adapters) * len(kws), 0
    for name, ad in adapters.items():  # 우선순위 순서대로 — merge 가 앞선 소스를 우선한다
        for k in kws:
            done += 1
            if name in errors:
                continue
            ctx.update(progress=0.8 * done / steps, message=f"{name}: ‘{k.term}’ 검색 중")
            try:
                found += ad.search(k.term, from_d, to_d, limit=20)
            except Exception as e:  # noqa: BLE001 — 한 소스의 실패가 전체 수집을 막지 않게 한다
                errors[name] = f"{type(e).__name__}"
                log.warning("source %s failed: %s", name, type(e).__name__)
    merged = [p for p in lit.merge(found) if p.url or p.doi]  # 원문 링크는 필수
    embedder = emb_mod.get_embedder(db)
    ctx.update(progress=0.85, message=f"{len(merged)}건 저장 중")
    for p in merged:
        row = upsert_paper(db, p, embedder)
        if db.get(PaperSet, (row.id, s.id)) is None:
            db.add(PaperSet(paper_id=row.id, set_id=s.id))
    db.commit()
    ctx.update(progress=0.9, message="상위 문헌 요약 중")
    summarized = 0
    for item in ranked(db, s.id, from_d, to_d)[: rec.load_weights()["summarize_top"]]:
        if summarize(db, db.get(Paper, item["id"])).get("status") == "ok":
            summarized += 1
    return {"collected": len(merged), "summarized": summarized, "source_errors": errors}


def summarize(db, paper: Paper, lang: str = "ko") -> dict:
    """초록 기반 요약. 초록이 없으면 LLM 을 호출하지 않는다. 결과는 (문헌, 모델, 프롬프트 버전)별로 캐시된다."""
    if not (paper.abstract or "").strip():
        return {"status": "no_abstract"}
    cached = db.scalar(select(PaperSummary).where(PaperSummary.paper_id == paper.id, PaperSummary.lang == lang)
                       .order_by(PaperSummary.id.desc()))
    if cached and (cached.prompt_version == PROMPT_VERSION or cached.model == "demo"):
        return {"status": "ok", "summary": cached.summary, "model": cached.model}
    llm = llm_mod.get_llm(db)
    if llm is None:
        return {"status": "no_llm"}
    try:
        text = llm.complete(SUMMARY_SYSTEM.format(lang="한국어" if lang == "ko" else "English"),
                            f"제목: {paper.title}\n\n초록:\n{paper.abstract}", max_tokens=1500)
    except llm_mod.LLMError as e:
        return {"status": "error", "message": str(e)}
    db.add(PaperSummary(paper_id=paper.id, model=llm.model, prompt_version=PROMPT_VERSION, lang=lang, summary=text))
    db.commit()
    return {"status": "ok", "summary": text, "model": llm.model}


def get_profile(db) -> PreferenceProfile:
    p = db.scalar(select(PreferenceProfile))
    if p is None:
        p = PreferenceProfile(positive={}, negative={})
        db.add(p)
        db.commit()
    return p


def _features(db, paper: Paper, use_llm: bool) -> dict:
    feats = rec.paper_features(paper.title, paper.abstract, paper.journal)
    llm = llm_mod.get_llm(db) if (use_llm and paper.abstract) else None
    if llm:
        try:
            data = llm_mod.parse_json(llm_mod.cached_complete(
                db, llm, PROFILE_SYSTEM, f"제목: {paper.title}\n저널: {paper.journal}\n초록: {paper.abstract}", 600))
            feats["methodology"] = [m for m in data.get("methodology", []) if m in rec.METHOD_RULES] or feats["methodology"]
            feats["journal_type"] = data.get("journal_type") or feats["journal_type"]
            feats["style"] = [str(x)[:40] for x in data.get("style", [])][:3] or feats["style"]
        except (llm_mod.LLMError, ValueError, AttributeError):
            pass
    return feats


def rebuild_profile(db, ctx=None, use_llm: bool = True, force: bool = False) -> dict:
    """피드백에서 구조화된 선호 프로필을 만든다. 사용자가 직접 수정한 프로필은 force 없이는 덮어쓰지 않는다."""
    prof = get_profile(db)
    if prof.edited_by_user and not force:
        return {"skipped": "edited_by_user"}
    pos, neg = [], []
    for fb, paper in db.execute(select(Feedback, Paper).join(Paper, Paper.id == Feedback.paper_id)).all():
        f = _features(db, paper, use_llm)
        if fb.verdict == "like":
            pos.append(f)
        elif "already_read" not in (fb.reason_tags or []):  # "이미 읽음"은 취향의 부정 신호가 아니다
            tags = set(fb.reason_tags or [])
            if tags == {"method_mismatch"}:
                f = {"methodology": f["methodology"]}
            elif tags == {"journal_style"}:
                f = {"journal": f["journal"], "journal_type": f["journal_type"], "style": f["style"]}
            neg.append(f)
    prof.positive, prof.negative = rec.build_side(pos), rec.build_side(neg)
    prof.edited_by_user = False
    prof.version += 1
    db.commit()
    return {"likes": len(pos), "dislikes": len(neg)}


def paper_base(p: Paper, fb: Feedback | None, sm: PaperSummary | None) -> dict:
    """문헌 카드에 필요한 공통 필드(점수 제외)."""
    return {
        "id": p.id, "title": p.title, "authors": p.authors, "journal": p.journal,
        "published_date": p.published_date.isoformat() if p.published_date else None,
        "doi": p.doi, "url": p.url or (f"https://doi.org/{p.doi}" if p.doi else ""), "oa_pdf_url": p.oa_pdf_url,
        "sources": p.sources, "is_demo": p.is_demo, "has_abstract": bool((p.abstract or "").strip()),
        "summary": sm.summary if sm else None, "summary_model": sm.model if sm else None,
        "feedback": ({"verdict": fb.verdict, "reason_tags": fb.reason_tags} if fb else None)}


def ranked(db, set_id: int | None, from_d: date | None = None, to_d: date | None = None) -> list[dict]:
    """세트에 속한 문헌을 점수순으로 돌려준다."""
    s = active_set(db, set_id)
    if s is None:
        return []
    q = select(Paper).join(PaperSet, PaperSet.paper_id == Paper.id).where(PaperSet.set_id == s.id)
    if from_d:
        q = q.where(Paper.published_date >= from_d)
    if to_d:
        q = q.where(Paper.published_date <= to_d)
    papers = db.scalars(q).all()
    fbs = {f.paper_id: f for f in db.scalars(select(Feedback)).all()}
    vec = lambda p: emb_mod.from_blob(p.embedding) if p.embedding else None  # noqa: E731
    fb_papers = {p.id: p for p in db.scalars(select(Paper).where(Paper.id.in_(fbs.keys()))).all()} if fbs else {}
    liked = [vec(fb_papers[i]) for i, f in fbs.items() if f.verdict == "like" and fb_papers[i].embedding]
    disliked = [vec(fb_papers[i]) for i, f in fbs.items()
                if f.verdict == "dislike" and "already_read" not in (f.reason_tags or []) and fb_papers[i].embedding]
    prof = get_profile(db)
    profile = {"positive": prof.positive, "negative": prof.negative}
    kws = kw_dicts(s)
    sums = {}
    for sm in db.scalars(select(PaperSummary).where(PaperSummary.paper_id.in_([p.id for p in papers]))).all():
        sums[sm.paper_id] = sm
    out = []
    for p in papers:
        r = rec.score_paper(title=p.title, abstract=p.abstract, journal=p.journal, vec=vec(p), keywords=kws,
                            liked_vecs=liked, disliked_vecs=disliked, profile=profile, n_feedback=len(fbs))
        fb = fbs.get(p.id)
        sm = sums.get(p.id)
        out.append({**paper_base(p, fb, sm),
                    "score": r["score"], "breakdown": r["breakdown"], "cold_start": r["cold_start"], "reason": rec.explain(r)})
    out.sort(key=lambda x: (-x["score"], x["published_date"] or ""), reverse=False)
    return out


def record_metric(db, set_id: int | None = None):
    """현재 순위의 상위 N 에서 좋아요 비율을 오늘 날짜로 기록(갱신)한다."""
    W = rec.load_weights()
    items = ranked(db, set_id)
    m = rec.like_ratio_at_n([(i["feedback"] or {}).get("verdict") for i in items], W["top_n"])
    row = db.scalar(select(RecMetric).where(RecMetric.batch_date == date.today()))
    if row is None:
        row = RecMetric(batch_date=date.today(), top_n=W["top_n"])
        db.add(row)
    n_fb = len(db.scalars(select(Feedback.id)).all())
    row.rated, row.liked, row.like_ratio = m["rated"], m["liked"], m["like_ratio"]
    row.cold_start = n_fb < W["cold_start_threshold"]
    db.commit()


def daily_batch():
    """APScheduler 가 하루 한 번 호출: 모든 관심 세트의 문헌을 수집한다."""
    from ..core import jobs
    from ..db import SessionLocal

    with SessionLocal() as db:
        for s in db.scalars(select(InterestSet)).all():
            jobs.enqueue(db, "collect", collect, s.id, 7)
