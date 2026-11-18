"""하이브리드 검색(벡터 + BM25)과 RRF 결합.

개인 규모(수만 청크)를 가정하여 후보 청크를 메모리에서 채점한다. 이 방식은 SQLite/PostgreSQL 에서
동일하게 동작한다. 한국어는 형태소 분석 없이 어절 + 문자 2-gram 으로 토큰화한다
(조사가 붙은 "수율은" 도 "수율" 로 검색되도록)."""
import math
import re
from collections import Counter

import numpy as np

_tok = re.compile(r"[a-z0-9][a-z0-9_.\-]*[a-z0-9]|[a-z0-9]|[가-힣]+")
STOP = set("the a an of in on for and or to is are was were what which how with by at from 이 그 저 것 수 등 및 에서 으로 대한 무엇 어떤 얼마 "
           "알려줘 알려 주세요 인가요 인가 뭐야 뭐 있어 있나요 했어 했나요 관련 대해 내용 정리 요약".split())


def words(text: str) -> list[str]:
    """검색어 수준 토큰(불용어 제거 전)."""
    return _tok.findall(text.lower())


def tokenize(text: str) -> list[str]:
    out = []
    for w in words(text):
        if "가" <= w[0] <= "힣":
            if len(w) <= 2:
                out.append(w)
            else:
                out.extend(w[i:i + 2] for i in range(len(w) - 1))
        else:
            out.append(w)
    return out


# 한국어 어절의 앞 2글자 기준 불용어: 의문사, 서술어, 대화체 표현, 날짜 표현.
# 질문의 "무엇을 묻는가"와 무관한 낱말이 근거 판정(커버리지)을 깎아 먹지 않게 한다.
STOP2 = set("무엇 어떻 어떤 어느 얼마 언제 어디 누가 누구 무슨 어째 뭐라 뭐였 뭐지 뭐야 뭐가 뭘로 몇이 몇으 몇개 "
            "있나 있는 있어 있었 있을 없어 없나 했나 했는 했지 하나 하는 한다 하면 하고 하려 하셨 하게 해야 해서 해줘 "
            "되는 되어 되게 되나 됐어 됐나 됐지 인지 인가 이었 이야 였어 것은 것이 것을 거야 건가 건지 "
            "이번 지난 저번 최근 오늘 어제 올해 작년 알려 정리 요약 대해 관련 그리 그때 혹시 다시 제일 가장 정도 "
            "얘기 이야 기억 생각 말씀 내용 정보 기록 노트 적어 적은 써있 나왔 찾아 보여 확인".split())
# 서술어(동사·형용사 활용형)로 보이는 어절: 과거·존칭·의도·추측 어미가 붙은 형태
def _has_past_batchim(w: str) -> bool:
    """받침이 ㅆ 인 음절(었·았·였·했·됐·땠·있…)이 있으면 과거형·존재 서술어로 본다."""
    return any("가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 == 20 for ch in w)


_PREDICATE = re.compile(r"(었|았|였|했|됐|셨|겠)|(려고|려면|는지|던|더라|나요|까요|세요|해요|돼요|라고|다고|냐고)$|^(내야|해야|봐야|돼야|넣으|넣었|넣을)")
_DATE_WORDS = re.compile(r"\d{4}\s*년|\d{1,2}\s*월|\d{1,2}\s*일|\d{4}[-./]\d{1,2}[-./]\d{1,2}|이번\s?[달주]|지난\s?[달주]")


def content_terms(text: str) -> list[str]:
    """질문의 내용어(커버리지 계산용). 한국어 어절은 조사 영향을 줄이기 위해 앞 2글자를 쓴다."""
    out = []
    for w in words(_DATE_WORDS.sub(" ", text)):
        if w in STOP:
            continue
        if "가" <= w[0] <= "힣":
            if len(w) >= 2 and w[:2] not in STOP2 and not _PREDICATE.search(w) and not _has_past_batchim(w):
                out.append(w[:2])
        elif len(w) >= 2 or w.isdigit():
            out.append(w)
    return list(dict.fromkeys(out))


class BM25:
    def __init__(self, docs_tokens: list[list[str]], k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs_tokens]
        self.len = [len(d) for d in docs_tokens]
        self.avg = (sum(self.len) / len(self.len)) if self.len else 0.0
        df = Counter()
        for tf in self.tf:
            df.update(tf.keys())
        n = len(docs_tokens)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query_tokens: list[str]) -> list[float]:
        out = []
        for tf, ln in zip(self.tf, self.len):
            s = 0.0
            for t in query_tokens:
                f = tf.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * ln / (self.avg or 1)))
            out.append(s)
        return out


def rrf(rankings: list[list[int]], k: int = 60) -> dict[int, float]:
    """Reciprocal Rank Fusion. rankings: 문서 인덱스의 순위 목록들."""
    score: dict[int, float] = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking):
            score[idx] = score.get(idx, 0.0) + 1.0 / (k + rank + 1)
    return score


def hybrid_search(query: str, texts: list[str], vectors: list[np.ndarray | None], query_vec: np.ndarray | None,
                  top_k: int = 8, pool: int = 40) -> list[dict]:
    """texts[i] / vectors[i] 후보에서 상위 top_k 를 돌려준다.
    반환: [{index, score, bm25, sim, coverage(IDF 가중), coverage_plain, matched}]

    1) BM25 순위와 벡터 순위를 RRF 로 합쳐 후보 pool 개를 고른 뒤
    2) 질문 내용어 커버리지로 다시 정렬한다. 벡터 순위가 부정확할 때(예: 내장 해시 임베딩)
       키워드가 정확히 맞는 청크가 RRF 에서 밀려 사라지는 일을 막기 위함이다."""
    if not texts:
        return []
    doc_tokens = [tokenize(t) for t in texts]
    bm = BM25(doc_tokens).scores(tokenize(query))
    sims = [float(v @ query_vec) if (v is not None and query_vec is not None and v.shape == query_vec.shape) else 0.0
            for v in vectors]
    n = len(texts)
    bm_rank = [i for i in sorted(range(n), key=lambda i: -bm[i]) if bm[i] > 0][:50]
    vec_rank = [i for i in sorted(range(n), key=lambda i: -sims[i]) if sims[i] > 0][:50]
    fused = rrf([bm_rank, vec_rank])
    # 커버리지: 질문 내용어 중 청크에 등장하는 비율(IDF 가중). 기록 어디에도 없는 낱말은 가장 큰 가중치를 받아,
    # 흔한 낱말("결과", "측정")만 겹치는 청크가 근거로 채택되지 않게 한다.
    terms = content_terms(query)
    lows = [t.lower() for t in texts]
    idf = {t: math.log(1 + (n + 0.5) / (sum(1 for low in lows if t in low) + 0.5)) for t in terms}
    total = sum(idf.values())
    cand = sorted(fused.items(), key=lambda kv: -kv[1])[:pool]
    # BM25 상위는 융합 순위와 무관하게 항상 후보에 넣는다
    seen = {i for i, _ in cand}
    cand += [(i, fused.get(i, 0.0)) for i in bm_rank[:10] if i not in seen]
    results = []
    for i, s in cand:
        hit = [t for t in terms if t in lows[i]]
        cov = (sum(idf[t] for t in hit) / total) if total else 0.0
        plain = (len(hit) / len(terms)) if terms else 0.0
        results.append({"index": i, "score": s, "bm25": bm[i], "sim": sims[i], "coverage": cov, "coverage_plain": plain,
                        "matched": hit})
    results.sort(key=lambda r: (-round(r["coverage"], 2), -r["score"]))
    return results[:top_k]
