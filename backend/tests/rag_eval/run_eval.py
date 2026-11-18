"""RAG 평가 실행기. 평가셋의 각 문항에 대해 근거 문서·정답 포함 여부를 채점한다.

    python -m tests.rag_eval.run_eval          (backend 디렉터리에서, 데모 DB 를 임시로 만들어 실행)

문항 유형: retrieval(정돈된 질문), natural(구어체 질문), date(날짜 표현), numeric(표 계산), not_found(근거 없음).

LLM 없이도 채점할 수 있도록, 정답은 '인용된 근거 청크에 정답 문자열이 들어 있는가'(검색 품질)와
'수치 경로의 계산값이 맞는가', '근거 없는 질문에 찾을 수 없다고 답하는가'로 판정한다."""
import json
from pathlib import Path

from sqlalchemy import select

from app.models import Chunk, Project
from app.services import rag

EVALSET = Path(__file__).parent / "evalset.jsonl"


def load():
    return [json.loads(line) for line in EVALSET.read_text(encoding="utf-8").splitlines() if line.strip()]


def grade(db, item: dict, today) -> dict:
    pid = db.scalar(select(Project.id).where(Project.name == item["project"])) if item.get("project") else None
    res = rag.answer(db, item["question"], pid, today=today)
    ok, why = True, []
    if item["type"] == "not_found":
        ok = res["answer"] == rag.NOT_FOUND and not res["citations"]
        why.append("" if ok else f"근거 없는 질문에 답함: {res['answer'][:60]}")
    else:
        cited = [c for c in res["citations"] if item["source"] in c["label"]]
        if not cited:
            ok = False
            why.append(f"근거 문서 누락 (인용: {[c['label'] for c in res['citations']]})")
        if item["type"] == "numeric":
            val = (res["meta"].get("numeric") and next((c for c in res["citations"] if c["n"] == 1), None))
            got = None
            if val:
                import re

                m = re.search(r"은\(는\) (-?[\d.]+)입니다", val["snippet"])
                got = float(m.group(1)) if m else None
            if got is None or abs(got - item["value"]) > 1e-3 * max(1, abs(item["value"])):
                ok = False
                why.append(f"계산값 {got} ≠ 정답 {item['value']}")
        else:
            texts = []
            for c in cited:  # 인용 스니펫은 잘려 있으므로 청크 전문에서 확인한다
                texts += [ch.text for ch in db.scalars(select(Chunk).where(
                    Chunk.source_type == c["source_type"], Chunk.source_id == c["source_id"])).all()]
            if not any(item["text"] in t for t in texts):
                ok = False
                why.append(f"정답 문자열 ‘{item['text']}’ 이(가) 근거에 없음")
        if item.get("date_filter") and res["meta"]["date_filter"] != item["date_filter"]:
            ok = False
            why.append(f"날짜 필터 {res['meta']['date_filter']} ≠ {item['date_filter']}")
    return {"id": item["id"], "type": item["type"], "ok": ok, "why": "; ".join(w for w in why if w)}


def run(db, today) -> dict:
    results = [grade(db, it, today) for it in load()]
    by_type = {}
    for r in results:
        t = by_type.setdefault(r["type"], [0, 0])
        t[0] += r["ok"]
        t[1] += 1
    return {"results": results, "by_type": by_type, "accuracy": sum(r["ok"] for r in results) / len(results)}


if __name__ == "__main__":
    import os
    import tempfile
    from datetime import date

    os.environ.update(DATA_DIR=tempfile.mkdtemp(), LLM_PROVIDER="none", SCHEDULER_ENABLED="false")
    from app.db import SessionLocal, init_db
    from app.demo import seed

    init_db()
    today = date(2026, 11, 17)
    with SessionLocal() as s:
        seed(s, today)
        out = run(s, today)
    for r in out["results"]:
        print(("PASS" if r["ok"] else "FAIL"), r["id"], r["type"], r["why"])
    print({k: f"{a}/{b}" for k, (a, b) in out["by_type"].items()}, f"accuracy={out['accuracy']:.2%}")
