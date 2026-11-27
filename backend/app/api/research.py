"""관심 연구 영역, 문헌, 피드백, 선호 프로필 API."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..core import jobs
from ..db import get_db
from ..models import Feedback, InterestKeyword, InterestSet, Paper, PaperSearch, RecMetric
from ..services import interests, paper_search, papers as papers_svc, recommend as rec

router = APIRouter()
REASON_TAGS = {"off_topic": "주제 벗어남", "method_mismatch": "방법론 불일치", "journal_style": "저널 스타일 불일치",
               "already_read": "이미 읽음", "other": "기타"}


class KeywordIn(BaseModel):
    term: str = Field(min_length=1, max_length=200)
    term_ko: str = ""
    category_path: str = ""
    weight: str = Field("normal", pattern="^(high|normal|low)$")
    source: str = Field("dictionary", pattern="^(dictionary|llm|manual)$")


class SetIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    free_text: str = ""
    keywords: list[KeywordIn] = []


def _set_out(s: InterestSet) -> dict:
    return {"id": s.id, "name": s.name, "is_active": s.is_active, "free_text": s.free_text,
            "keywords": [{"term": k.term, "term_ko": k.term_ko, "category_path": k.category_path, "weight": k.weight,
                          "source": k.source} for k in s.keywords]}


@router.get("/dictionary")
def dictionary():
    return interests.load_dictionary()


@router.get("/interest-sets")
def list_sets(db=Depends(get_db)):
    return [_set_out(s) for s in db.scalars(select(InterestSet).order_by(InterestSet.id)).all()]


@router.post("/interest-sets")
def create_set(body: SetIn, db=Depends(get_db)):
    first = db.scalar(select(InterestSet)) is None
    s = InterestSet(name=body.name, free_text=body.free_text, is_active=first,
                    keywords=[InterestKeyword(**k.model_dump()) for k in body.keywords])
    db.add(s)
    db.commit()
    return _set_out(s)


def _get_set(db, set_id: int) -> InterestSet:
    s = db.get(InterestSet, set_id)
    if s is None:
        raise HTTPException(404, "관심 영역 세트를 찾을 수 없습니다.")
    return s


@router.put("/interest-sets/{set_id}")
def update_set(set_id: int, body: SetIn, db=Depends(get_db)):
    s = _get_set(db, set_id)
    s.name, s.free_text = body.name, body.free_text
    s.keywords = [InterestKeyword(**k.model_dump()) for k in body.keywords]
    db.commit()
    return _set_out(s)


@router.delete("/interest-sets/{set_id}")
def delete_set(set_id: int, db=Depends(get_db)):
    s = _get_set(db, set_id)
    was_active = s.is_active
    db.delete(s)
    db.commit()
    if was_active:
        other = db.scalar(select(InterestSet))
        if other:
            other.is_active = True
            db.commit()
    return {"ok": True}


@router.post("/interest-sets/{set_id}/activate")
def activate_set(set_id: int, db=Depends(get_db)):
    target = _get_set(db, set_id)
    for s in db.scalars(select(InterestSet)).all():
        s.is_active = s.id == target.id
    db.commit()
    return _set_out(target)


class SuggestIn(BaseModel):
    text: str = Field(min_length=5, max_length=8000)


@router.post("/interests/suggest")
def suggest(body: SuggestIn, db=Depends(get_db)):
    return interests.suggest(db, body.text)


# ---------------- 문헌 ----------------
@router.get("/papers")
def list_papers(range: str = "30d", date_from: date | None = None, date_to: date | None = None,
                set_id: int | None = None, limit: int = 50, db=Depends(get_db)):
    if range == "custom":
        f, t = date_from, date_to
    elif range == "all":
        f, t = None, None
    else:
        f, t = date.today() - timedelta(days=7 if range == "7d" else 30), None
    items = papers_svc.ranked(db, set_id, f, t)
    s = papers_svc.active_set(db, set_id)
    n_fb = len(db.scalars(select(Feedback.id)).all())
    return {"items": items[:limit], "total": len(items), "set": {"id": s.id, "name": s.name} if s else None,
            "feedback_count": n_fb, "cold_start": n_fb < rec.load_weights()["cold_start_threshold"],
            "reason_tags": REASON_TAGS}


class RefreshIn(BaseModel):
    set_id: int | None = None
    days: int = Field(30, ge=1, le=365)


@router.post("/papers/refresh")
def refresh(body: RefreshIn, db=Depends(get_db)):
    job = jobs.enqueue(db, "collect", papers_svc.collect, body.set_id, body.days)
    return {"job_id": job.id}


# ---------------- 문헌 직접 검색 ----------------
class SearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    years: int = Field(5, ge=0, le=100)  # 최근 N년, 0 = 전체


@router.post("/papers/search")
def start_search(body: SearchIn, db=Depends(get_db)):
    s = PaperSearch(query=body.query.strip(), options={"years": body.years})
    db.add(s)
    db.commit()
    job = jobs.enqueue(db, "paper_search", paper_search.run, s.id)
    s.job_id = job.id
    db.commit()
    return {"search_id": s.id, "job_id": job.id}


@router.get("/papers/searches")
def list_searches(limit: int = 10, db=Depends(get_db)):
    rows = db.scalars(select(PaperSearch).order_by(PaperSearch.id.desc()).limit(min(max(limit, 1), 50))).all()
    return [paper_search.summary_out(r) for r in rows]


@router.get("/papers/searches/{sid}")
def get_search(sid: int, db=Depends(get_db)):
    s = db.get(PaperSearch, sid)
    if s is None:
        raise HTTPException(404, "검색 기록을 찾을 수 없습니다.")
    n_fb = len(db.scalars(select(Feedback.id)).all())
    return {**paper_search.summary_out(s), "plan": s.plan or {}, "items": paper_search.items(db, s),
            "reason_tags": REASON_TAGS, "feedback_count": n_fb}


@router.delete("/papers/searches/{sid}")
def delete_search(sid: int, db=Depends(get_db)):
    s = db.get(PaperSearch, sid)
    if s:
        db.delete(s)
        db.commit()
    return {"ok": True}


@router.post("/papers/{paper_id}/summarize")
def summarize(paper_id: int, db=Depends(get_db)):
    p = db.get(Paper, paper_id)
    if p is None:
        raise HTTPException(404, "문헌을 찾을 수 없습니다.")
    return papers_svc.summarize(db, p)


class FeedbackIn(BaseModel):
    verdict: str = Field(pattern="^(like|dislike)$")
    reason_tags: list[str] = []
    note: str = ""


def _after_feedback(db):
    papers_svc.rebuild_profile(db, use_llm=False)  # 즉시 반영(규칙 기반)
    papers_svc.record_metric(db)
    jobs.enqueue(db, "profile", lambda d, ctx: papers_svc.rebuild_profile(d, ctx, use_llm=True))  # LLM 정교화는 비동기


@router.post("/papers/{paper_id}/feedback")
def set_feedback(paper_id: int, body: FeedbackIn, db=Depends(get_db)):
    if db.get(Paper, paper_id) is None:
        raise HTTPException(404, "문헌을 찾을 수 없습니다.")
    tags = [t for t in body.reason_tags if t in REASON_TAGS]
    if body.verdict == "dislike" and not tags:
        raise HTTPException(422, "관심없음에는 사유 태그를 하나 이상 선택해야 합니다.")
    rank = next((i + 1 for i, it in enumerate(papers_svc.ranked(db, None)) if it["id"] == paper_id), None)
    fb = db.scalar(select(Feedback).where(Feedback.paper_id == paper_id))
    if fb is None:
        fb = Feedback(paper_id=paper_id, verdict=body.verdict, rank_at_feedback=rank)
        db.add(fb)
    fb.verdict, fb.reason_tags, fb.note = body.verdict, tags if body.verdict == "dislike" else [], body.note
    db.commit()
    _after_feedback(db)
    return {"ok": True}


@router.delete("/papers/{paper_id}/feedback")
def clear_feedback(paper_id: int, db=Depends(get_db)):
    fb = db.scalar(select(Feedback).where(Feedback.paper_id == paper_id))
    if fb:
        db.delete(fb)
        db.commit()
        _after_feedback(db)
    return {"ok": True}


# ---------------- 선호 프로필 ----------------
def _profile_out(db):
    p = papers_svc.get_profile(db)
    fbs = db.scalars(select(Feedback)).all()
    return {"positive": p.positive or {}, "negative": p.negative or {}, "edited_by_user": p.edited_by_user,
            "version": p.version, "likes": sum(f.verdict == "like" for f in fbs),
            "dislikes": sum(f.verdict == "dislike" for f in fbs),
            "cold_start_threshold": rec.load_weights()["cold_start_threshold"], "weights": rec.load_weights()}


@router.get("/profile")
def get_profile(db=Depends(get_db)):
    return _profile_out(db)


class ProfileIn(BaseModel):
    positive: dict[str, dict[str, float]]
    negative: dict[str, dict[str, float]]


@router.put("/profile")
def put_profile(body: ProfileIn, db=Depends(get_db)):
    p = papers_svc.get_profile(db)
    p.positive, p.negative, p.edited_by_user = body.positive, body.negative, True
    p.version += 1
    db.commit()
    return _profile_out(db)


@router.post("/profile/reset")
def reset_profile(db=Depends(get_db)):
    """프로필만 비운다(피드백 기록은 유지). 다시 만들려면 /profile/rebuild."""
    p = papers_svc.get_profile(db)
    p.positive, p.negative, p.edited_by_user = {}, {}, True
    p.version += 1
    db.commit()
    return _profile_out(db)


@router.post("/profile/rebuild")
def rebuild_profile(db=Depends(get_db)):
    papers_svc.rebuild_profile(db, use_llm=False, force=True)
    jobs.enqueue(db, "profile", lambda d, ctx: papers_svc.rebuild_profile(d, ctx, use_llm=True, force=True))
    return _profile_out(db)


@router.get("/metrics/recommendation")
def metrics(db=Depends(get_db)):
    rows = db.scalars(select(RecMetric).order_by(RecMetric.batch_date)).all()
    return [{"date": str(r.batch_date), "top_n": r.top_n, "rated": r.rated, "liked": r.liked,
             "like_ratio": r.like_ratio, "cold_start": r.cold_start} for r in rows]
