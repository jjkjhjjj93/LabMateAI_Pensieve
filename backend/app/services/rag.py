"""내 기록 기반 Q&A (RAG). 홈 화면과 노트 탭이 같은 함수를 쓴다.

흐름: 날짜 표현 → 날짜 필터 / 수치 질문 → 데이터 파일 직접 조회 / 하이브리드 검색 → 근거 인용 답변.
근거가 없으면 추측하지 않고 "기록에서 찾을 수 없습니다"라고 답한다."""
import json
import re

from sqlalchemy import select

from ..core import embedding as emb_mod, llm as llm_mod
from ..core.search import hybrid_search
from ..core.storage import get_storage
from ..models import Chunk, File, Note, Project
from . import tables
from .dateparse import parse_date_range

NOT_FOUND = "기록에서 찾을 수 없습니다."
SIM_THRESHOLD = {"hash": 0.45}
# 근거 판정 기준
# - LLM 이 없을 때(발췌만 보여줄 때): 엄격하게. 틀린 발췌를 보여주지 않기 위함.
# - LLM 이 있을 때: 느슨하게. 관련 있어 보이는 청크를 LLM 에 넘기고, 답할 수 있는지는 LLM 이 판단한다
#   (시스템 프롬프트가 근거 없으면 "기록에서 찾을 수 없습니다"라고 답하도록 강제한다).
COVERAGE_THRESHOLD = 0.5        # IDF 가중 커버리지 (엄격)
PLAIN_COVERAGE_THRESHOLD = 0.6  # 단순 커버리지 (엄격, IDF 가 불안정할 때의 보완)
LLM_COVERAGE_THRESHOLD = 0.3    # IDF 가중 커버리지 (LLM 판단 모드)

ANSWER_SYSTEM = f"""당신은 연구자의 연구 기록(노트, 첨부 파일)에 근거해 답하는 도우미입니다.
규칙:
1. 아래 [근거] 에 있는 내용만 사용해 답합니다. 근거에 없는 내용은 추측하거나 일반 지식으로 채우지 않습니다.
2. 근거로 답할 수 없으면 정확히 "{NOT_FOUND}" 라고만 답합니다.
3. 답의 각 문장 끝에 사용한 근거 번호를 [1], [2] 형식으로 답니다.
4. [계산 결과] 가 주어지면 수치는 그 값을 그대로 사용합니다(직접 다시 계산하지 않습니다).
5. 한국어로 간결하게 답합니다."""

SPEC_SYSTEM = """사용자 질문에 답하기 위한 표 질의 스펙을 JSON 으로만 출력하세요.
{"file_id": 표 id 또는 null, "target": "집계할 수치 열 이름", "agg": "mean|sum|min|max|count|list|auto",
 "filters": [{"column": "열 이름", "op": "==|!=|>|>=|<|<=|contains", "value": "값"}]}
- 열 이름과 값은 제공된 표에 실제로 있는 것만 씁니다. 답할 수 있는 표가 없으면 {"file_id": null} 을 출력합니다."""


def _label(c: Chunk) -> str:
    m = c.meta or {}
    if c.source_type == "note":
        return f"노트 「{m.get('title', '')}」 ({m.get('date', '')})"
    if c.source_type == "msds":
        return f"MSDS {m.get('substance', '')} — {m.get('section', '')}"
    if c.source_type == "law":
        return f"법령 {m.get('law', '')} {m.get('article', '')}"
    loc = f" p.{m['page']}" if m.get("page") else (f" {m['row']}행" if m.get("row") else "")
    return f"{m.get('filename', '파일')}{loc} (v{m.get('version', 1)})"


def _link(c: Chunk) -> str:
    m = c.meta or {}
    if c.source_type == "note":
        return f"/notes?project={c.project_id or ''}&note={c.source_id}"
    if c.source_type in ("msds", "law"):
        return f"/safety?{c.source_type}={c.source_id}"
    q = f"/notes?project={c.project_id or ''}&file={c.source_id}"
    if m.get("page"):
        q += f"&page={m['page']}"
    if m.get("row"):
        q += f"&row={m['row']}"
    return q


def _citation(n: int, c: Chunk) -> dict:
    return {"n": n, "source_type": c.source_type, "source_id": c.source_id, "project_id": c.project_id,
            "label": _label(c), "snippet": c.text[:600], "meta": c.meta, "link": _link(c)}


def _date_mentions(date_range) -> list[str]:
    """날짜 범위가 본문에 적혔을 법한 표기. 한 달 이하의 범위만 다룬다(주·연 단위는 오탐이 많다)."""
    a, b = date_range
    if a == b:
        return [f"{a.month}월 {a.day}일", f"{a.month}/{a.day}", a.isoformat(), f"{a.year}.{a.month:02d}.{a.day:02d}"]
    if (a.year, a.month) == (b.year, b.month) and a.day == 1:
        return [f"{a.month}월", f"{a.year}-{a.month:02d}", f"{a.year}.{a.month:02d}"]
    return []


def retrieve(db, question: str, project_id: int | None = None, date_range=None, top_k: int = 6,
             llm_judges: bool = False) -> list[dict]:
    q = select(Chunk)
    if project_id:
        q = q.where(Chunk.project_id == project_id)
    if date_range:
        q = q.where(Chunk.doc_date >= date_range[0], Chunk.doc_date <= date_range[1])
    chunks = db.scalars(q).all()
    if not chunks:
        return []
    embedder = emb_mod.get_embedder(db)
    qv = embedder.embed([question])[0]
    vecs = [emb_mod.from_blob(c.embedding) if (c.embedding and c.embed_model == embedder.name) else None for c in chunks]
    thr = SIM_THRESHOLD.get(embedder.name.split("-")[0], 0.6)
    out = []
    for r in hybrid_search(question, [c.text for c in chunks], vecs, qv, top_k=top_k):
        r["chunk"] = chunks[r["index"]]
        strict = (r["coverage"] >= COVERAGE_THRESHOLD or r["coverage_plain"] >= PLAIN_COVERAGE_THRESHOLD
                  or r["sim"] >= thr)
        r["is_evidence"] = strict or (llm_judges and r["coverage"] >= LLM_COVERAGE_THRESHOLD and bool(r["matched"]))
        out.append(r)
    return out


def numeric_answer(db, question: str, project_id: int | None, date_range, llm) -> dict | None:
    """수치 질문: 관련 데이터 파일을 직접 읽어 계산한다."""
    q = select(File)
    if project_id:
        q = q.where(File.project_id == project_id)
    files = [f for f in db.scalars(q).all() if f.kind == "table" and f.versions]
    if date_range:
        in_range = [f for f in files if date_range[0] <= f.versions[-1].created_at.date() <= date_range[1]]
        files = in_range or files
    loaded = []
    for f in files[:30]:
        try:
            header, rows = tables.load_table(f.filename, get_storage().get(f.versions[-1].storage_key))
        except Exception:  # noqa: BLE001
            continue
        if header and rows:
            loaded.append((f, header, rows))
    if not loaded:
        return None
    best = None
    if llm is not None:
        # 질문 낱말이 파일 이름·열 이름·범주 값과 하나도 겹치지 않는 표는 LLM 에 보내지 않는다
        from ..core.search import content_terms

        terms = content_terms(question)

        def related(f, h, r):
            hay = (f.filename + " " + " ".join(map(str, h)) + " " +
                   " ".join(str(x[i]) for x in r[:200] for i in range(len(h)) if x[i] is not None)).lower()
            return any(t in hay for t in terms)

        sendable = [(f, h, r) for f, h, r in loaded
                    if (llm.is_local or not (f.sensitive or _project_sensitive(db, f.project_id))) and related(f, h, r)][:6]
        if sendable:
            desc = "\n\n".join(f"표 id={f.id} 파일={f.filename}\n열: {h}\n예시 행: {[list(map(str, x)) for x in r[:3]]}\n"
                               f"범주 값: { {h[i]: sorted({str(x[i]) for x in r if x[i] not in (None, '')})[:12] for i in range(len(h)) if i not in tables.numeric_columns(h, r)} }"
                               for f, h, r in sendable)
            try:
                spec = llm_mod.parse_json(llm.complete(SPEC_SYSTEM, f"질문: {question}\n\n{desc}", max_tokens=600))
                hit = next(((f, h, r) for f, h, r in sendable if f.id == spec.get("file_id")), None)
                if hit:
                    res = tables.run_spec(spec, hit[1], hit[2])
                    if res and res["n"]:
                        best = (hit[0], res)
            except (llm_mod.LLMError, ValueError, AttributeError, TypeError):
                best = None
    if best is None:  # 규칙 기반 경로
        scored = []
        for f, h, r in loaded:
            spec = tables.heuristic_spec(question, h, r)
            if not spec:
                continue
            res = tables.run_spec(spec, h, r)
            if res and res["n"]:
                name_hit = sum(1 for t in re.findall(r"[a-z0-9가-힣]+", f.filename.rsplit(".", 1)[0].lower())
                               if len(t) >= 2 and t in question.lower())
                scored.append((len(spec["filters"]) * 2 + name_hit, f, res))
        if scored:
            _, f, res = max(scored, key=lambda x: (x[0], x[1].id))
            best = (f, res)
    if best is None:
        return None
    f, res = best
    fv = f.versions[-1]
    rows_txt = ", ".join(map(str, res["row_numbers"][:8])) + (" …" if len(res["row_numbers"]) > 8 else "")
    return {"text": tables.format_result(f.filename, res), "result": res, "file_id": f.id,
            "citation": {"source_type": "table", "source_id": f.id, "project_id": f.project_id,
                         "label": f"{f.filename} (v{fv.version_no}) {rows_txt}행 — 직접 계산",
                         "snippet": tables.format_result(f.filename, res),
                         "meta": {"filename": f.filename, "version": fv.version_no, "rows": res["row_numbers"]},
                         "link": f"/notes?project={f.project_id or ''}&file={f.id}&row={res['row_numbers'][0] if res['row_numbers'] else ''}"}}


def _project_sensitive(db, project_id) -> bool:
    p = db.get(Project, project_id) if project_id else None
    return bool(p and p.sensitive)


def answer(db, question: str, project_id: int | None = None, history: list[dict] | None = None, today=None) -> dict:
    date_range = parse_date_range(question, today)
    llm = llm_mod.get_llm(db)
    notices = []
    if llm is not None and not llm.is_local and _project_sensitive(db, project_id):
        # 민감 프로젝트 범위의 질문은 질문 문장 자체도 외부로 보내지 않는다
        llm = llm_mod.get_llm(db, local_only=True)
        notices.append("민감 프로젝트이므로 외부 LLM을 사용하지 않았습니다.")
    meta = {"date_filter": [str(d) for d in date_range] if date_range else None, "llm": llm.model if llm else None,
            "numeric": False, "notices": notices}
    numeric = numeric_answer(db, question, project_id, date_range, llm) if tables.is_numeric_question(question) else None
    results = retrieve(db, question, project_id, date_range, llm_judges=llm is not None)
    evidence = [r for r in results if r["is_evidence"]]
    if date_range and not evidence and not numeric and _date_mentions(date_range):
        # 날짜 필터는 노트 작성일·파일 업로드일 기준이다. 나중에 쓴 노트에 "3월 실험"을 기록한 경우를 위해,
        # 본문에 그 날짜가 적힌 기록만 전체 기간에서 다시 찾는다(다른 달의 기록으로 답하지 않도록).
        marks = _date_mentions(date_range)
        results = [r for r in retrieve(db, question, project_id, None, llm_judges=llm is not None, top_k=20)
                   if any(m in r["chunk"].text for m in marks)][:6]
        evidence = [r for r in results if r["is_evidence"]]
        if evidence:
            meta["notices"].append(f"{date_range[0]}~{date_range[1]}에 작성·업로드된 기록에서 찾지 못해 전체 기간에서 찾았습니다.")
            meta["date_filter"] = None
    if not evidence and not numeric:
        # 근거로 쓰지는 않지만, 왜 못 찾았는지 사용자가 판단할 수 있게 가장 가까운 기록을 알려준다
        meta["nearest"] = [{"label": _label(r["chunk"]), "link": _link(r["chunk"])}
                           for r in results if r["matched"]][:3]
        return {"answer": NOT_FOUND, "citations": [], "meta": meta}

    citations, n = [], 0
    if numeric:
        n += 1
        citations.append({"n": n, **numeric["citation"]})
        meta["numeric"] = True
    use_llm = llm
    sendable = evidence
    if llm is not None and not llm.is_local:
        sendable = [r for r in evidence if not r["chunk"].local_only]
        if len(sendable) < len(evidence):
            meta["notices"].append(f"민감 자료 {len(evidence) - len(sendable)}건은 외부 LLM으로 전송하지 않았습니다.")
            if not sendable and not numeric:
                use_llm = llm_mod.get_llm(db, local_only=True)
                sendable = evidence if use_llm else []
                if not use_llm:  # 로컬 LLM 이 없으면 발췌만 보여준다(외부 전송 없음)
                    sendable, use_llm = evidence, None
    for r in sendable:
        n += 1
        citations.append(_citation(n, r["chunk"]))

    if use_llm is None:
        if llm is None:
            meta["notices"].append("LLM이 설정되지 않아 관련 기록 발췌를 그대로 보여줍니다.")
        lines = []
        if numeric:
            lines.append(f"{numeric['text']} [1]")
        ev = [c for c in citations if not (numeric and c["n"] == 1)][: 1 if numeric else 3]
        if ev:
            lines.append("관련 기록:")
            lines += [f"- {_excerpt(c['snippet'], question)} [{c['n']}]" for c in ev]
        shown = {1} if numeric else set()
        shown |= {c["n"] for c in ev}
        return {"answer": "\n".join(lines), "citations": [c for c in citations if c["n"] in shown], "meta": meta}

    ctx = "\n\n".join(f"[{c['n']}] ({c['label']})\n{_full_text(c, sendable, numeric)}" for c in citations)
    hist = "".join(f"{'사용자' if m['role'] == 'user' else '도우미'}: {m['content'][:500]}\n" for m in (history or [])[-4:])
    prompt = (f"이전 대화:\n{hist}\n" if hist else "") + f"[근거]\n{ctx}\n\n"
    if numeric:
        prompt += f"[계산 결과] {numeric['text']} (근거 [1])\n\n"
    prompt += f"질문: {question}"
    try:
        text = use_llm.complete(ANSWER_SYSTEM, prompt, max_tokens=2000)
    except llm_mod.LLMError as e:
        meta["notices"].append(f"LLM 호출 실패: {e}")
        text = (f"{numeric['text']} [1]" if numeric else "관련 기록:\n" + "\n".join(
            f"- {c['snippet'][:200]} [{c['n']}]" for c in citations[:3]))
    if NOT_FOUND.rstrip(".") in text and len(text) < 60:
        return {"answer": NOT_FOUND, "citations": [], "meta": meta}
    used = {int(x) for x in re.findall(r"\[(\d+)\]", text)}
    return {"answer": text, "citations": [c for c in citations if c["n"] in used] or citations[:3], "meta": meta}


def _excerpt(text: str, question: str, width: int = 220) -> str:
    """질문 낱말이 가장 많이 겹치는 본문 줄부터 이어지는 몇 줄을 짧게 발췌한다.
    청크 첫 줄의 출처 머리글("[노트] 제목 (날짜)")은 인용 표시에 이미 있으므로 건너뛴다."""
    from ..core.search import content_terms

    terms = content_terms(question)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) > 1 and lines[0].startswith("["):
        lines = lines[1:]
    if not lines:
        return ""
    best = max(range(len(lines)), key=lambda i: (sum(t in lines[i].lower() for t in terms), -i))
    out = ""
    for ln in lines[best:]:
        out = f"{out} / {ln}" if out else ln
        if len(out) >= width:
            break
    return out[:width] + ("…" if len(out) > width else "")


def _full_text(c: dict, sendable: list[dict], numeric) -> str:
    if numeric and c["n"] == 1:
        return numeric["text"]
    idx = c["n"] - (2 if numeric else 1)
    return sendable[idx]["chunk"].text


def source_detail(db, source_type: str, source_id: int) -> dict | None:
    """인용 클릭 시 원문 위치를 보여주기 위한 정보."""
    if source_type == "note":
        n = db.get(Note, source_id)
        return n and {"type": "note", "id": n.id, "project_id": n.project_id, "title": n.title}
    f = db.get(File, source_id)
    return f and {"type": "file", "id": f.id, "project_id": f.project_id, "filename": f.filename}


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
