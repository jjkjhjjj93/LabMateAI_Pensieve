"""추천 점수, 선호 프로필, 추천 이유 설명, 정교화 지표.

점수 함수는 DB 와 무관한 순수 함수로 두어 단위 테스트가 쉽다."""
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml

WEIGHTS_PATH = Path(__file__).resolve().parent.parent / "data" / "scoring_weights.yaml"

# 방법론 태그 규칙(LLM 이 없을 때의 대체 경로이자, 후보 논문의 빠른 태깅에 사용)
METHOD_RULES = {
    "시뮬레이션": r"simulat|molecular dynamics|monte carlo|\bdft\b|density functional|first[- ]principles|finite element|\bcfd\b|numerical model|computational|시뮬레이션|전산모사|수치 ?해석",
    "실험": r"experiment|synthesi[sz]ed|fabricat|measured|characteriz|in vitro|in vivo|prepared by|실험|합성하|제조하|측정",
    "메타분석": r"meta-analy|systematic review|메타분석|체계적 문헌고찰",
    "리뷰": r"\breview\b|perspective|survey of|overview|리뷰|총설",
    "정성연구": r"qualitative|interview|case study|thematic analysis|ethnograph|정성 ?연구|인터뷰|사례 ?연구",
    "기계학습": r"machine learning|deep learning|neural network|transformer|language model|기계학습|딥러닝|신경망",
    "이론·모델링": r"theor(y|etical)|analytical model|we derive|proof|이론|해석적 모델",
    "임상": r"clinical trial|patients|cohort|randomi[sz]ed|임상|환자",
}
JOURNAL_TYPES = {
    "프리프린트": r"arxiv|biorxiv|chemrxiv|medrxiv|preprint",
    "레터·속보": r"letters|communications|rapid",
    "리뷰 저널": r"reviews?\b|progress in|annual review",
    "학술대회": r"conference|proceedings|symposium|workshop",
}


@lru_cache
def load_weights() -> dict:
    return yaml.safe_load(WEIGHTS_PATH.read_text(encoding="utf-8"))


def method_tags(text: str) -> list[str]:
    low = text.lower()
    return [tag for tag, pat in METHOD_RULES.items() if re.search(pat, low)]


def journal_type(journal: str) -> str:
    low = (journal or "").lower()
    for t, pat in JOURNAL_TYPES.items():
        if re.search(pat, low):
            return t
    return "정규 학술지" if journal else "미상"


def style_features(abstract: str) -> list[str]:
    """초록 서술 특징(규칙 기반)."""
    feats = []
    if len(re.findall(r"\d+(?:\.\d+)?\s*(?:%|°c|k\b|mpa|nm|mg|mm\b|ev\b|v\b|ma)", abstract.lower())) >= 3:
        feats.append("정량 수치 중심")
    if re.search(r"we (propose|present|introduce|develop)|novel|new (method|approach|framework)|새로운", abstract.lower()):
        feats.append("새 방법 제안")
    if re.search(r"mechanis|insight|elucidat|understand|메커니즘|기작", abstract.lower()):
        feats.append("메커니즘 규명")
    if re.search(r"outperform|state-of-the-art|benchmark|compared (to|with)|성능 비교", abstract.lower()):
        feats.append("성능 비교·벤치마크")
    if re.search(r"application|device|practical|scal(e|able)|industrial|응용|실용", abstract.lower()):
        feats.append("응용 지향")
    return feats


def paper_features(title: str, abstract: str, journal: str) -> dict:
    text = f"{title} {abstract}"
    return {"methodology": method_tags(text), "journal": journal or "", "journal_type": journal_type(journal),
            "style": style_features(abstract or "")}


# ---------- 점수 구성 요소 (모두 0~1) ----------
def keyword_match(title: str, abstract: str, keywords: list[dict], kw_weights: dict | None = None) -> tuple[float, list[str]]:
    """keywords: [{term, term_ko, weight}]. 제목 일치는 1.0, 초록에만 일치하면 0.7 로 센다."""
    kw_weights = kw_weights or load_weights()["keyword_weight"]
    t, a = title.lower(), (abstract or "").lower()
    got, matched, total = 0.0, [], 0.0
    for k in keywords:
        w = kw_weights.get(k.get("weight", "normal"), 1.0)
        total += w
        terms = [x.lower() for x in (k.get("term"), k.get("term_ko")) if x]
        if any(x in t for x in terms):
            got += w
            matched.append(k["term"])
        elif any(x in a for x in terms):
            got += 0.7 * w
            matched.append(k["term"])
    if not total:
        return 0.0, []
    # 키워드가 많은 세트에서도 2~3개만 맞으면 높은 점수가 되도록 분모를 제한한다
    denom = min(total, 3 * kw_weights.get("high", 2.0))
    return min(1.0, got / denom), matched


def embedding_similarity(vec: np.ndarray | None, liked: list[np.ndarray]) -> float:
    if vec is None or not liked:
        return 0.0
    c = np.mean([v for v in liked if v.shape == vec.shape] or [np.zeros_like(vec)], axis=0)
    n = np.linalg.norm(c)
    return float(max(0.0, vec @ c / n)) if n else 0.0


def profile_match(features: dict, side: dict) -> tuple[float, list[str]]:
    """프로필 한쪽(positive 또는 negative)과 논문 특징의 일치도."""
    if not side:
        return 0.0, []
    hits, parts = [], []
    for key, mine in (("methodology", features["methodology"]), ("style", features["style"])):
        pref = side.get(key) or {}
        if pref:
            mx = max(pref.values()) or 1
            best = max((pref.get(m, 0) / mx for m in mine), default=0.0)
            parts.append(best)
            hits += [m for m in mine if pref.get(m)]
    jt = side.get("journal_types") or {}
    if jt:
        parts.append(jt.get(features["journal_type"], 0) / (max(jt.values()) or 1))
        if jt.get(features["journal_type"]):
            hits.append(features["journal_type"])
    js = side.get("journals") or {}
    if js and features["journal"] in js:
        parts.append(1.0)
        hits.append(features["journal"])
    return (sum(parts) / len(parts) if parts else 0.0), list(dict.fromkeys(hits))


def score_paper(*, title, abstract, journal, vec, keywords, liked_vecs, disliked_vecs, profile, n_feedback,
                weights: dict | None = None) -> dict:
    """후보 논문 점수와 구성 요소. profile = {"positive": {...}, "negative": {...}}"""
    W = weights or load_weights()
    cold = n_feedback < W["cold_start_threshold"]
    w = W["cold_start"] if cold else W["warm"]
    feats = paper_features(title, abstract, journal)
    kw, matched = keyword_match(title, abstract, keywords, W["keyword_weight"])
    emb = embedding_similarity(vec, liked_vecs)
    prof, prof_hits = profile_match(feats, (profile or {}).get("positive") or {})
    neg_prof, neg_hits = profile_match(feats, (profile or {}).get("negative") or {})
    pen = max(embedding_similarity(vec, disliked_vecs), 0.0) * 0.6 + neg_prof * 0.4
    total = w["keyword"] * kw + w["embedding"] * emb + w["profile"] * prof - w["dislike_penalty"] * pen
    return {"score": round(total, 4), "cold_start": cold,
            "breakdown": {"keyword": round(kw, 3), "embedding": round(emb, 3), "profile": round(prof, 3),
                          "dislike_penalty": round(pen, 3)},
            "matched_keywords": matched, "profile_hits": prof_hits, "negative_hits": neg_hits, "features": feats}


def explain(result: dict) -> str:
    """"이 논문이 추천된 이유" — 점수 구성 요소에서 템플릿으로 만든다(설명과 실제 근거가 항상 일치)."""
    b, parts = result["breakdown"], []
    if result["matched_keywords"]:
        parts.append("관심 키워드 " + ", ".join(f"‘{k}’" for k in result["matched_keywords"][:4]) + "와(과) 일치합니다")
    if b["embedding"] >= 0.35:
        parts.append("좋아요한 논문들과 내용이 유사합니다")
    if result["profile_hits"] and b["profile"] > 0:
        parts.append("선호 프로필(" + ", ".join(result["profile_hits"][:3]) + ")과 맞습니다")
    if b["dislike_penalty"] >= 0.35:
        parts.append("다만 관심없음으로 표시한 논문과 비슷한 면이 있어 순위를 낮췄습니다")
    if not parts:
        return "관심 영역 검색 결과에 포함된 최신 문헌입니다."
    text = ". ".join(parts) + "."
    if result["cold_start"]:
        text += " (피드백이 아직 적어 키워드 중심으로 추천합니다.)"
    return text


# ---------- 선호 프로필 ----------
def build_side(feature_list: list[dict]) -> dict:
    side = {"methodology": Counter(), "style": Counter(), "journal_types": Counter(), "journals": Counter()}
    for f in feature_list:
        side["methodology"].update(f.get("methodology") or [])
        side["style"].update(f.get("style") or [])
        if f.get("journal_type"):
            side["journal_types"][f["journal_type"]] += 1
        if f.get("journal"):
            side["journals"][f["journal"]] += 1
    return {k: dict(v.most_common(15)) for k, v in side.items()}


def like_ratio_at_n(ranked_verdicts: list[str | None], n: int) -> dict:
    """상위 n 개 중 평가된 것의 좋아요 비율. ranked_verdicts: 순위순 'like'/'dislike'/None."""
    top = [v for v in ranked_verdicts[:n] if v]
    liked = sum(1 for v in top if v == "like")
    return {"rated": len(top), "liked": liked, "like_ratio": (liked / len(top)) if top else 0.0}
