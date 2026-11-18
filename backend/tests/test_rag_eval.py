"""RAG 평가셋(질문·정답·근거 문서 40쌍)과 RAG 동작 테스트."""
from sqlalchemy import select

from app.models import Chunk, Project
from app.services import rag
from tests.conftest import TODAY
from tests.rag_eval import run_eval


def test_evalset_size_and_shape():
    items = run_eval.load()
    assert len(items) >= 30
    assert {i["type"] for i in items} == {"retrieval", "natural", "date", "numeric", "not_found"}
    assert all(i.get("source") and ("text" in i or "value" in i) for i in items if i["type"] != "not_found")


def test_rag_evalset_accuracy(seeded):
    out = run_eval.run(seeded, TODAY)
    failed = [r for r in out["results"] if not r["ok"]]
    assert out["accuracy"] >= 0.9, failed
    assert out["by_type"]["not_found"][0] == out["by_type"]["not_found"][1], failed  # 근거 없는 질문에는 항상 "찾을 수 없음"
    assert out["by_type"]["numeric"][0] == out["by_type"]["numeric"][1], failed       # 수치 경로는 정확해야 한다


def test_chunk_metadata(seeded):
    pdf = seeded.scalars(select(Chunk).where(Chunk.source_type == "pdf")).all()
    assert pdf and all({"filename", "page", "version", "date"} <= set(c.meta) and c.project_id for c in pdf)
    rows = seeded.scalars(select(Chunk).where(Chunk.source_type == "table")).all()
    assert any(c.meta.get("summary") for c in rows) and any(c.meta.get("row") == 2 for c in rows)
    assert all(c.meta["version"] == 2 for c in rows if c.meta["filename"] == "screening_results.csv")  # 최신 버전만 색인


def test_numeric_question_uses_data_file_not_vector_search(seeded):
    res = rag.answer(seeded, "A 조건의 평균 수율은?", today=TODAY)
    assert res["meta"]["numeric"] and "6.1" in res["answer"]
    c = res["citations"][0]
    assert c["source_type"] == "table" and c["meta"]["rows"] == [2, 3] and "row=2" in c["link"]


def test_citation_links_point_to_source_location(seeded):
    res = rag.answer(seeded, "검량선의 결정계수 기준은?", today=TODAY)
    c = next(c for c in res["citations"] if c["source_type"] == "pdf")
    assert "page=2" in c["link"] and f"file={c['source_id']}" in c["link"]
    note = rag.answer(seeded, "촉매 비활성화의 원인은 무엇으로 추정했나?", today=TODAY)["citations"][0]
    assert note["source_type"] == "note" and f"note={note['source_id']}" in note["link"]


def test_llm_answer_cites_and_not_found_passthrough(seeded, fake_llm):
    llm = fake_llm("소성 온도는 350 °C입니다 [1].")
    res = rag.answer(seeded, "CZA-1 촉매의 소성 온도는?", today=TODAY)
    assert res["answer"].endswith("[1].") and [c["n"] for c in res["citations"]] == [1]
    system, prompt = llm.calls[-1]
    assert "추측" in system and "[근거]" in prompt and "350 °C" in prompt
    fake_llm(rag.NOT_FOUND)  # 검색은 됐지만 LLM 이 근거 부족으로 판단한 경우
    res = rag.answer(seeded, "CZA-1 촉매의 소성 온도는?", today=TODAY)
    assert res["answer"] == rag.NOT_FOUND and res["citations"] == []


def test_no_llm_call_when_no_evidence(seeded, fake_llm):
    llm = fake_llm("지어낸 답")
    res = rag.answer(seeded, "양자 컴퓨터 큐비트 개수는?", today=TODAY)
    assert res["answer"] == rag.NOT_FOUND and not llm.calls


def test_sensitive_chunks_never_sent_to_external_llm(seeded, fake_llm):
    pid = seeded.scalar(select(Project.id).where(Project.sensitive.is_(True)))
    assert all(c.local_only for c in seeded.scalars(select(Chunk).where(Chunk.project_id == pid)).all())
    llm = fake_llm("외부 모델 답변 [1]", is_local=False)
    res = rag.answer(seeded, "위탁 시료 X-17의 열분해 개시 온도는?", today=TODAY)
    assert not any("312" in prompt or "열분해 개시 온도는 312" in prompt for _, prompt in llm.calls)  # 민감 노트 내용은 나가지 않는다
    assert any("전송하지 않았습니다" in n for n in res["meta"]["notices"])
    assert "312" in res["answer"]  # 로컬에서 발췌만 보여준다
    scoped = fake_llm("외부 모델 답변 [1]", is_local=False)  # 민감 프로젝트 범위: 질문 문장도 외부로 보내지 않는다
    res = rag.answer(seeded, "위탁 시료 X-17의 열분해 개시 온도는?", pid, today=TODAY)
    assert not scoped.calls and "312" in res["answer"]
    local = fake_llm("312 °C입니다 [1].", is_local=True)  # 로컬 LLM 이면 사용한다
    rag.answer(seeded, "위탁 시료 X-17의 열분해 개시 온도는?", today=TODAY)
    assert any("312" in prompt for _, prompt in local.calls)


def test_project_scope(seeded):
    p2 = seeded.scalar(select(Project.id).where(Project.name == "고분자 전해질 막 내구성"))
    res = rag.answer(seeded, "막의 최종 두께는?", p2, today=TODAY)
    assert res["citations"] and all(c["project_id"] == p2 for c in res["citations"])


def test_natural_questions_reach_the_llm(seeded, fake_llm):
    """LLM 이 있으면 구어체 질문도 관련 노트를 LLM 에 넘기고, 답할 수 있는지는 LLM 이 판단한다."""
    llm = fake_llm("CeO2는 라디칼 포착제로 첨가해 막 열화를 줄이려는 것입니다 [1].")
    res = rag.answer(seeded, "CeO2는 왜 넣으려고 했던 거야?", today=TODAY)
    assert llm.calls and "라디칼 포착제" in llm.calls[-1][1]
    assert res["answer"] != rag.NOT_FOUND and "가속 열화 시험" in res["citations"][0]["label"]
    llm.calls.clear()
    res = rag.answer(seeded, "교수님이 랩미팅에서 뭐라고 하셨지?", today=TODAY)
    assert llm.calls and "교수님 피드백" in llm.calls[-1][1]


def test_unrelated_question_still_skips_llm(seeded, fake_llm):
    llm = fake_llm("지어낸 답")
    for q in ["양자 컴퓨터 큐비트 개수는?", "라만 분광 결과는 어땠어?", "지난주 주가 변동은 어땠나?"]:
        assert rag.answer(seeded, q, today=TODAY)["answer"] == rag.NOT_FOUND, q
    assert not llm.calls


def test_not_found_lists_nearest_records_without_citing(seeded):
    res = rag.answer(seeded, "교수님이 회식 날짜 정하셨어?", today=TODAY)
    assert res["answer"] == rag.NOT_FOUND and res["citations"] == []
    assert any("랩미팅" in x["label"] for x in res["meta"]["nearest"])


def test_date_fallback_uses_only_records_mentioning_that_date(seeded):
    # 2월에 작성된 기록이 없고 본문에 "2월"도 없으면 다른 달의 기록으로 답하지 않는다
    assert rag.answer(seeded, "2월에 한 실험은 무엇이었나?", today=TODAY)["answer"] == rag.NOT_FOUND


def test_date_fallback_finds_note_written_later(db):
    from app.models import Note
    from app.services import indexer

    n = Note(title="정리 노트", note_date=TODAY, body_md="3월 실험에서 소성 온도는 400 °C 였다.")
    db.add(n)
    db.commit()
    indexer.index_note(db, n)
    res = rag.answer(db, "3월 실험 소성 온도는?", today=TODAY)
    assert "400" in res["answer"] and any("전체 기간" in x for x in res["meta"]["notices"])
