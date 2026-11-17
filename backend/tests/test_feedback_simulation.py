"""피드백 시뮬레이션: 가상의 사용자가 피드백을 줄수록 상위 N 의 좋아요 비율이 올라가는지 확인한다.

가상 사용자 취향: '촉매' 주제이면서 '시뮬레이션' 방법론인 논문만 좋아한다.
관심 키워드는 'catalysis' 하나뿐이라, 콜드 스타트에서는 실험·리뷰 논문과 구분하지 못한다."""
import random
from datetime import date

from sqlalchemy import select

from app.core import embedding as emb_mod
from app.models import Feedback, InterestKeyword, InterestSet, Paper, PaperSet, RecMetric
from app.services import literature as lit, papers as papers_svc

TOPICS = {"catalysis": ["catalysis of CO2 hydrogenation", "catalysis for ammonia synthesis", "zeolite catalysis"],
          "battery": ["battery cathode degradation", "solid electrolyte battery"]}
METHODS = {
    "sim": "We use density functional theory simulation and molecular dynamics to compute {t}. The computational model predicts barriers.",
    "exp": "We synthesized samples and measured {t} in a reactor experiment. The catalyst was characterized by XRD.",
    "review": "This review gives an overview of recent progress on {t} and summarizes the literature.",
}
N = 10


def make_papers(db, set_id, rng):
    embedder = emb_mod.get_embedder(db)
    truth = {}
    for i in range(300):  # 선호 논문이 라운드 도중 고갈되지 않을 만큼 충분히
        topic = rng.choice(["catalysis"] * 4 + ["battery"])
        method = rng.choice(list(METHODS))
        subject = rng.choice(TOPICS[topic])
        p = papers_svc.upsert_paper(db, lit.PaperData(
            title=f"Study {i}: {subject}", source="sim", journal=f"Journal {method}", published_date=date(2026, 11, 1),
            abstract=METHODS[method].format(t=subject), url=f"https://example.org/{i}"), embedder)
        db.add(PaperSet(paper_id=p.id, set_id=set_id))
        truth[p.id] = topic == "catalysis" and method == "sim"
    db.commit()
    return truth


def precision_at_n(db, truth):
    """아직 평가하지 않은 논문 중 상위 N 의 실제 선호 비율(시뮬레이션에서만 알 수 있는 정답 기준)."""
    top = [it for it in papers_svc.ranked(db, None) if it["feedback"] is None][:N]
    return sum(truth[it["id"]] for it in top) / len(top)


def test_feedback_improves_top_n(db):
    rng = random.Random(7)
    s = InterestSet(name="sim", is_active=True, keywords=[InterestKeyword(term="catalysis", weight="high")])
    db.add(s)
    db.commit()
    truth = make_papers(db, s.id, rng)
    base_rate = sum(truth.values()) / len(truth)
    history = [precision_at_n(db, truth)]

    for _ in range(4):  # 4 라운드: 매번 상위 N 개를 보고 피드백
        for it in [x for x in papers_svc.ranked(db, None) if x["feedback"] is None][:N]:
            liked = truth[it["id"]]
            p = db.get(Paper, it["id"])
            tags = [] if liked else (["off_topic"] if "battery" in p.title else ["method_mismatch"])
            db.add(Feedback(paper_id=it["id"], verdict="like" if liked else "dislike", reason_tags=tags))
        db.commit()
        papers_svc.rebuild_profile(db, use_llm=False)
        papers_svc.record_metric(db)
        history.append(precision_at_n(db, truth))

    assert len(db.scalars(select(Feedback)).all()) == 40
    # 정교화 효과: 마지막 정밀도가 콜드 스타트보다 뚜렷이 높고, 무작위 기대치(base rate)의 2배 이상
    assert history[-1] >= history[0] + 0.3, history
    assert history[-1] >= 2 * base_rate, (history, base_rate)
    # 프로필이 취향을 반영한다
    prof = papers_svc.get_profile(db)
    assert max(prof.positive["methodology"], key=prof.positive["methodology"].get) == "시뮬레이션"
    assert "시뮬레이션" not in prof.negative.get("methodology", {}) or \
        prof.negative["methodology"].get("시뮬레이션", 0) < prof.negative["methodology"].get("실험", 1)
    # 지표가 기록된다
    m = db.scalar(select(RecMetric))
    assert m.top_n == N and m.rated > 0 and m.cold_start is False


def test_already_read_is_not_a_negative_signal(db):
    s = InterestSet(name="s", is_active=True, keywords=[InterestKeyword(term="catalysis")])
    db.add(s)
    db.commit()
    make_papers(db, s.id, random.Random(1))
    items = papers_svc.ranked(db, None)
    db.add(Feedback(paper_id=items[0]["id"], verdict="dislike", reason_tags=["already_read"]))
    db.commit()
    papers_svc.rebuild_profile(db, use_llm=False)
    assert not any(papers_svc.get_profile(db).negative.get(k) for k in ("methodology", "journals"))
    again = {it["id"]: it for it in papers_svc.ranked(db, None)}
    assert all(it["breakdown"]["dislike_penalty"] == 0 for it in again.values())
