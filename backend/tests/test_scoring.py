"""추천 점수 함수 테스트."""
import numpy as np

from app.services import recommend as rec

KW = [{"term": "catalysis", "term_ko": "촉매", "weight": "high"}, {"term": "membrane", "term_ko": "분리막", "weight": "low"}]


def unit(*x):
    v = np.array(x, dtype=np.float32)
    return v / np.linalg.norm(v)


def score(**kw):
    base = dict(title="t", abstract="", journal="J", vec=None, keywords=KW, liked_vecs=[], disliked_vecs=[],
                profile={}, n_feedback=0)
    return rec.score_paper(**{**base, **kw})


def test_keyword_match_title_beats_abstract_and_weight_matters():
    in_title, _ = rec.keyword_match("Catalysis study", "", KW)
    in_abs, _ = rec.keyword_match("Study", "about catalysis", KW)
    low_only, matched = rec.keyword_match("Membrane study", "", KW)
    assert in_title > in_abs > low_only > 0 and matched == ["membrane"]
    assert rec.keyword_match("Unrelated", "nothing", KW) == (0.0, [])
    assert rec.keyword_match("촉매 연구", "", KW)[0] == in_title  # 국문 키워드도 일치


def test_score_bounded_and_monotonic_in_keyword():
    hit, miss = score(title="Catalysis and membrane"), score(title="Unrelated")
    assert hit["score"] > miss["score"] and 0 <= hit["breakdown"]["keyword"] <= 1


def test_cold_start_prioritizes_keywords():
    liked = [unit(1, 0)]
    kw_paper = dict(title="Catalysis", vec=unit(0, 1))           # 키워드 일치, 임베딩 불일치
    emb_paper = dict(title="Unrelated", vec=unit(1, 0))          # 키워드 불일치, 임베딩 일치
    cold_kw, cold_emb = score(**kw_paper, liked_vecs=liked, n_feedback=3), score(**emb_paper, liked_vecs=liked, n_feedback=3)
    assert cold_kw["cold_start"] and cold_kw["score"] > 3 * cold_emb["score"]
    warm_kw, warm_emb = score(**kw_paper, liked_vecs=liked, n_feedback=20), score(**emb_paper, liked_vecs=liked, n_feedback=20)
    assert not warm_kw["cold_start"]
    # 피드백이 쌓이면 임베딩 신호의 비중이 커진다
    assert warm_emb["score"] / warm_kw["score"] > cold_emb["score"] / cold_kw["score"]


def test_embedding_similarity_to_liked():
    assert rec.embedding_similarity(unit(1, 0), [unit(1, 0), unit(1, 0.1)]) > 0.95
    assert rec.embedding_similarity(unit(0, 1), [unit(1, 0)]) == 0.0
    assert rec.embedding_similarity(None, [unit(1, 0)]) == 0.0


def test_dislike_penalty_lowers_score():
    base = score(title="Catalysis", vec=unit(1, 0), n_feedback=20)
    pen = score(title="Catalysis", vec=unit(1, 0), disliked_vecs=[unit(1, 0)], n_feedback=20)
    assert pen["score"] < base["score"] and pen["breakdown"]["dislike_penalty"] > 0.5


def test_profile_match_methodology_and_journal():
    profile = {"positive": {"methodology": {"시뮬레이션": 5, "실험": 1}, "journals": {"J Sim": 3}},
               "negative": {"methodology": {"리뷰": 4}}}
    sim = score(title="DFT simulation of surfaces", journal="J Sim", profile=profile, n_feedback=20)
    exp = score(title="We synthesized and measured samples", journal="Other", profile=profile, n_feedback=20)
    review = score(title="A review of the field", journal="Other", profile=profile, n_feedback=20)
    assert sim["breakdown"]["profile"] > exp["breakdown"]["profile"] > 0
    assert "시뮬레이션" in sim["profile_hits"] and review["breakdown"]["dislike_penalty"] > 0
    assert sim["score"] > exp["score"] > review["score"]


def test_explanation_matches_breakdown():
    r = score(title="Catalysis", n_feedback=0)
    text = rec.explain(r)
    assert "‘catalysis’" in text and "키워드 중심" in text
    assert "유사" not in text  # 임베딩 근거가 없으면 유사하다고 말하지 않는다
    assert "최신 문헌" in rec.explain(score(title="Unrelated", n_feedback=20))


def test_method_tags_and_features():
    assert "시뮬레이션" in rec.method_tags("Molecular dynamics simulation of polymers")
    assert "메타분석" in rec.method_tags("A meta-analysis of 30 trials")
    assert rec.journal_type("arXiv (preprint)") == "프리프린트"
    assert rec.journal_type("Journal of Catalysis") == "정규 학술지"


def test_like_ratio_at_n():
    m = rec.like_ratio_at_n(["like", None, "dislike", "like", "like"], 4)
    assert m == {"rated": 3, "liked": 2, "like_ratio": 2 / 3}
    assert rec.like_ratio_at_n([], 10)["like_ratio"] == 0.0


def test_build_side_counts():
    side = rec.build_side([{"methodology": ["실험"], "journal": "J", "journal_type": "정규 학술지", "style": ["응용 지향"]},
                           {"methodology": ["실험", "시뮬레이션"], "journal": "J", "journal_type": "정규 학술지", "style": []}])
    assert side["methodology"] == {"실험": 2, "시뮬레이션": 1} and side["journals"] == {"J": 2}
