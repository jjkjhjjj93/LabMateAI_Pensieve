"""안전물질(MSDS)과 법령 조회. 조회·참고 목적 전용이다.

- MSDS: 한국산업안전보건공단(KOSHA) MSDS Open API 조회, 또는 사용자가 올린 MSDS PDF 구조화
- 법령: 국가법령정보센터 Open API
- 위험 물질의 합성·제조·무기화 절차 요청은 LLM 에 넘기지 않고 거절한다."""
import re
import xml.etree.ElementTree as ET

import httpx

from ..core import appsettings, llm as llm_mod

KOSHA_BASE = "https://msds.kosha.or.kr/openapi/service/msdschem"
KOSHA_PORTAL = "https://msds.kosha.or.kr"
LAW_BASE = "https://www.law.go.kr/DRF"
LEGAL_NOTICE = "이 해설은 참고용이며 법률 자문이 아닙니다. 정확한 내용은 원문과 소관 부처·전문가를 통해 확인하세요."
MSDS_NOTICE = "MSDS는 개정될 수 있습니다. 최신 여부는 반드시 원문에서 확인하세요."
REFUSAL = "안전 기능은 조회와 참고 목적으로만 제공됩니다. 위험 물질의 합성·제조·무기화에 관한 절차나 방법은 안내하지 않습니다."

_HARM = re.compile(
    r"(합성|제조|만드는|만들|제작|생산|정제|농축|무기화|살포|synthesi[sz]e|synthesis route|manufactur|how to make|produce|"
    r"weaponi[sz]e|disperse)", re.I)
_HARM_OBJ = re.compile(
    r"(방법|법\b|절차|레시피|공정|순서|단계|route|procedure|recipe|step|폭발물|폭탄|독가스|신경작용제|화학무기|"
    r"explosive|bomb|nerve agent|chemical weapon|poison gas)", re.I)


def is_harmful_request(text: str) -> bool:
    """위험 물질의 합성·제조·무기화 절차를 묻는 요청인지 판별한다."""
    return bool(_HARM.search(text or "") and _HARM_OBJ.search(text or ""))


# ---------------- MSDS: KOSHA Open API ----------------
class NotConfigured(RuntimeError):
    pass


def _kosha_get(db, path: str, params: dict) -> ET.Element:
    key = appsettings.get(db, "kosha_api_key")
    if not key:
        raise NotConfigured("KOSHA MSDS Open API 키가 설정되지 않았습니다.")
    r = httpx.get(f"{KOSHA_BASE}/{path}", params={"serviceKey": key, **params}, timeout=30)
    r.raise_for_status()
    return ET.fromstring(r.text)


def parse_kosha_list(root: ET.Element) -> list[dict]:
    return [{"chem_id": it.findtext("chemId", ""), "name": it.findtext("chemNameKor", ""),
             "cas_no": it.findtext("casNo", ""), "ke_no": it.findtext("keNo", ""),
             "last_updated": it.findtext("lastDate", "")} for it in root.iter("item")]


def parse_kosha_detail(root: ET.Element) -> list[dict]:
    return [{"name": it.findtext("msdsItemNameKor", ""), "detail": (it.findtext("itemDetail", "") or "").strip()}
            for it in root.iter("item") if (it.findtext("itemDetail") or "").strip() not in ("", "자료없음")]


def kosha_search(db, q: str) -> list[dict]:
    cas = bool(re.fullmatch(r"\d{2,7}-\d{2}-\d", q.strip()))
    return parse_kosha_list(_kosha_get(db, "chemlist", {"searchWrd": q.strip(), "searchCnd": 1 if cas else 0,
                                                         "numOfRows": 20, "pageNo": 1}))


# 구조화 항목 ↔ MSDS 표준 16개 항목 번호
SECTION_NO = {"ghs": "02", "first_aid": "04", "handling": "07", "exposure": "08"}


def kosha_detail(db, chem_id: str) -> dict:
    sections = {}
    for key, no in SECTION_NO.items():
        items = parse_kosha_detail(_kosha_get(db, f"chemdetail{no}", {"chemId": chem_id}))
        sections[key] = "\n".join(f"{i['name']}: {i['detail']}" for i in items)
    return sections


# ---------------- MSDS: 업로드한 PDF 구조화 ----------------
_SEC_PATTERNS = {
    "ghs": r"(?:^|\n)\s*2\s*[.)]?\s*(?:유해성\s*[·ㆍ.,]?\s*위험성|hazards?\(?s?\)? identification)",
    "first_aid": r"(?:^|\n)\s*4\s*[.)]?\s*(?:응급\s*조치\s*요령|first[- ]aid measures)",
    "handling": r"(?:^|\n)\s*7\s*[.)]?\s*(?:취급\s*및\s*저장\s*방법|handling and storage)",
    "exposure": r"(?:^|\n)\s*8\s*[.)]?\s*(?:노출\s*방지\s*및\s*개인\s*보호구|exposure controls?)",
}
_ANY_SECTION = re.compile(r"\n\s*(\d{1,2})\s*[.)]\s*\S")


def parse_msds_text(text: str) -> dict:
    """MSDS 본문에서 4개 구조화 항목을 잘라낸다. 찾지 못한 항목이 있으면 needs_review=True."""
    out, missing = {}, []
    for key, pat in _SEC_PATTERNS.items():
        m = re.search(pat, text, re.I)
        if not m:
            missing.append(key)
            out[key] = ""
            continue
        no = int(SECTION_NO[key])
        end = len(text)
        for nx in _ANY_SECTION.finditer(text, m.end()):
            if int(nx.group(1)) == no + 1:
                end = nx.start()
                break
        out[key] = text[m.end():end].strip()[:6000]
    cas = re.search(r"\b(\d{2,7}-\d{2}-\d)\b", text)
    ghs_text = out.get("ghs", "")
    signal = re.search(r"신호어\s*[:：]?\s*(위험|경고)|signal word\s*[:：]?\s*(danger|warning)", ghs_text, re.I)
    structured_ghs = {
        "text": ghs_text,
        "h_codes": sorted(set(re.findall(r"\bH\d{3}\b", ghs_text))),
        "p_codes": sorted(set(re.findall(r"\bP\d{3}\b", ghs_text))),
        "signal_word": (signal.group(1) or signal.group(2)) if signal else "",
    }
    return {"sections": {**out, "ghs": structured_ghs}, "cas_no": cas.group(1) if cas else "",
            "needs_review": bool(missing), "missing": missing}


# ---------------- 법령: 국가법령정보센터 Open API ----------------
def _law_get(db, endpoint: str, params: dict) -> dict:
    oc = appsettings.get(db, "law_oc")
    if not oc:
        raise NotConfigured("국가법령정보센터 Open API 인증값(OC)이 설정되지 않았습니다.")
    r = httpx.get(f"{LAW_BASE}/{endpoint}", params={"OC": oc, "type": "JSON", **params}, timeout=30)
    r.raise_for_status()
    return r.json()


def _as_list(x):
    return x if isinstance(x, list) else ([] if x is None else [x])


def _abs_link(link: str) -> str:
    return f"https://www.law.go.kr{link}" if link and link.startswith("/") else (link or "https://www.law.go.kr")


def parse_law_search(data: dict, target: str) -> list[dict]:
    if target == "admrul":  # 행정규칙(고시·훈령·예규)
        return [{"law_id": str(it.get("행정규칙일련번호", "")), "target": "admrul", "title": it.get("행정규칙명", ""),
                 "kind": it.get("행정규칙종류", ""), "ministry": it.get("소관부처명", ""),
                 "promulgation_date": it.get("발령일자", ""), "effective_date": it.get("시행일자", ""),
                 "revision_type": it.get("제개정구분명", ""), "source_url": _abs_link(it.get("행정규칙상세링크", ""))}
                for it in _as_list((data.get("AdmRulSearch") or {}).get("admrul"))]
    return [{"law_id": str(it.get("법령일련번호", "")), "target": "law", "title": it.get("법령명한글", ""),
             "kind": it.get("법령구분명", ""), "ministry": it.get("소관부처명", ""),
             "promulgation_date": it.get("공포일자", ""), "effective_date": it.get("시행일자", ""),
             "revision_type": it.get("제개정구분명", ""), "source_url": _abs_link(it.get("법령상세링크", ""))}
            for it in _as_list((data.get("LawSearch") or {}).get("law"))]


def law_search(db, q: str, target: str = "law") -> list[dict]:
    target = target if target in ("law", "admrul") else "law"
    return parse_law_search(_law_get(db, "lawSearch.do", {"target": target, "query": q, "display": 20}), target)


def _flatten(x) -> str:
    if isinstance(x, str):
        return x
    if isinstance(x, list):
        return "\n".join(_flatten(i) for i in x)
    if isinstance(x, dict):
        return "\n".join(_flatten(v) for k, v in x.items() if k.endswith("내용") or isinstance(v, (list, dict)))
    return ""


def parse_law_detail(data: dict, target: str) -> dict:
    if target == "admrul":
        body = data.get("AdmRulService") or data
        info = body.get("행정규칙기본정보") or {}
        text = _flatten(body.get("조문내용")) or _flatten(body)
        return {"title": info.get("행정규칙명", ""), "effective_date": info.get("시행일자", ""),
                "promulgation_date": info.get("발령일자", ""), "revision_type": info.get("제개정구분명", ""),
                "articles": [{"number": "", "title": "본문", "text": text[:20000]}] if text else [], "history": []}
    law = data.get("법령") or {}
    info = law.get("기본정보") or {}
    articles = []
    for a in _as_list((law.get("조문") or {}).get("조문단위")):
        if a.get("조문여부") == "전문":
            continue
        no = f"제{a.get('조문번호', '')}조" + (f"의{a['조문가지번호']}" if a.get("조문가지번호") else "")
        text = "\n".join(t for t in (a.get("조문내용", ""), _flatten(a.get("항"))) if t).strip()
        articles.append({"number": no, "title": a.get("조문제목", ""), "text": text,
                         "effective_date": a.get("조문시행일자", "")})
    history = []
    for key, label in (("개정문", "개정문"), ("제개정이유", "제·개정 이유")):
        t = _flatten(law.get(key)).strip()
        if t:
            history.append({"label": label, "text": t[:4000]})
    return {"title": info.get("법령명_한글", ""), "effective_date": info.get("시행일자", ""),
            "promulgation_date": info.get("공포일자", ""), "revision_type": info.get("제개정구분", ""),
            "articles": articles, "history": history}


def law_detail(db, law_id: str, target: str = "law") -> dict:
    param = {"ID": law_id} if target == "admrul" else {"MST": law_id}
    return parse_law_detail(_law_get(db, "lawService.do", {"target": target, **param}), target)


EXPLAIN_SYSTEM = f"""당신은 법령 조문을 쉬운 말로 풀어 설명하는 도우미입니다.
- 제공된 조문 내용만 근거로 설명합니다. 조문에 없는 의무·처벌·해석을 만들어내지 않습니다.
- 위험 물질의 합성·제조·무기화 절차나 방법은 어떤 경우에도 설명하지 않습니다.
- 답변 마지막 줄에 반드시 다음 문장을 그대로 붙입니다: "{LEGAL_NOTICE}" """


def explain_law(db, title: str, article_text: str, question: str = "") -> dict:
    if is_harmful_request(question):
        return {"status": "refused", "text": REFUSAL, "notice": LEGAL_NOTICE}
    llm = llm_mod.get_llm(db)
    if llm is None:
        return {"status": "no_llm", "text": "LLM이 설정되지 않아 해설을 만들 수 없습니다. 원문을 확인하세요.", "notice": LEGAL_NOTICE}
    prompt = f"법령: {title}\n\n조문:\n{article_text[:8000]}\n\n" + (f"질문: {question}" if question else "이 조문의 핵심 내용을 쉽게 설명해 주세요.")
    try:
        text = llm.complete(EXPLAIN_SYSTEM, prompt, max_tokens=2000)
    except llm_mod.LLMError as e:
        return {"status": "error", "text": str(e), "notice": LEGAL_NOTICE}
    if LEGAL_NOTICE not in text:  # 모델이 빠뜨려도 고지는 항상 표시한다
        text = f"{text}\n\n{LEGAL_NOTICE}"
    return {"status": "ok", "text": text, "notice": LEGAL_NOTICE, "model": llm.model}
