"""관심 연구 영역: 키워드 사전 로드, 자유 입력 → 키워드 후보 추천."""
import json
from functools import lru_cache
from pathlib import Path

from ..core import llm as llm_mod
from ..core.search import words

DICT_PATH = Path(__file__).resolve().parent.parent / "data" / "keyword_dictionary.json"

SUGGEST_SYSTEM = """당신은 연구 분야 키워드 추천 도우미입니다. 사용자의 연구 설명(문장 또는 초록)을 읽고
문헌 검색에 쓸 키워드 후보를 추천합니다. 반드시 아래 JSON 형식만 출력하세요.
{"candidates":[{"term":"영문 키워드","term_ko":"국문 키워드","relation":"core|synonym|broader|narrower|related","reason":"한 줄 이유"}]}
규칙:
- core: 입력에 직접 나타난 핵심 개념 / synonym: 영문·국문 동의어 / broader: 상위 개념 /
  narrower: 하위 개념 / related: 관련 분야 용어
- 각 relation 을 고르게 포함하여 12~20개를 제시합니다.
- term 은 학술 검색에 쓰이는 영문 용어, term_ko 는 대응하는 국문 용어입니다."""


@lru_cache
def load_dictionary() -> dict:
    return json.loads(DICT_PATH.read_text(encoding="utf-8"))


def flat_keywords() -> list[dict]:
    out = []
    for c in load_dictionary()["categories"]:
        for s in c["subcategories"]:
            for k in s["keywords"]:
                out.append({**k, "category_path": f"{c['name']} > {s['name']}"})
    return out


def suggest_from_dictionary(text: str) -> list[dict]:
    """LLM 이 없을 때의 대체 경로: 사전 키워드 중 입력에 등장하는 것과 같은 중분류의 이웃을 제안한다."""
    low = text.lower()
    toks = set(words(text))
    hits, groups = [], set()
    for k in flat_keywords():
        t, ko = k["term"].lower(), k["term_ko"]
        if t in low or (ko and ko in text) or (len(t.split()) == 1 and t in toks):
            hits.append({**k, "relation": "core", "reason": "입력 문장에 등장"})
            groups.add(k["category_path"])
    seen = {h["term"] for h in hits}
    related = [{**k, "relation": "related", "reason": f"같은 분류({k['category_path']})"}
               for k in flat_keywords() if k["category_path"] in groups and k["term"] not in seen]
    return hits + related[:10]


def suggest(db, text: str) -> dict:
    llm = llm_mod.get_llm(db)
    if llm is None:
        return {"source": "dictionary", "candidates": suggest_from_dictionary(text),
                "notice": "LLM이 설정되지 않아 키워드 사전 기반으로 추천했습니다."}
    try:
        raw = llm_mod.cached_complete(db, llm, SUGGEST_SYSTEM, f"연구 설명:\n{text}", max_tokens=2500)
        data = llm_mod.parse_json(raw)
        cands = []
        for c in data.get("candidates", []):
            if isinstance(c, dict) and c.get("term"):
                rel = c.get("relation") if c.get("relation") in ("core", "synonym", "broader", "narrower", "related") else "related"
                cands.append({"term": str(c["term"])[:200], "term_ko": str(c.get("term_ko", ""))[:200],
                              "relation": rel, "reason": str(c.get("reason", ""))[:300]})
        return {"source": "llm", "model": llm.model, "candidates": cands}
    except (llm_mod.LLMError, ValueError) as e:
        return {"source": "dictionary", "candidates": suggest_from_dictionary(text),
                "notice": f"LLM 호출에 실패하여 사전 기반으로 추천했습니다. ({e})"}
