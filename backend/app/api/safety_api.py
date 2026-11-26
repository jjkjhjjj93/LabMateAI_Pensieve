"""안전물질(MSDS)·법령 조회, Figure·데이터 추출 API."""
from ..models import now
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, File as UploadParam, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..core import jobs, llm as llm_mod
from ..core.storage import get_storage
from ..db import get_db
from ..models import ExtractedParam, Extraction, File, LawBookmark, MsdsRecord, Paper
from ..services import extraction as ex_svc, indexer, notes as notes_svc, safety

router = APIRouter()


def _msds_out(r: MsdsRecord) -> dict:
    return {"id": r.id, "substance": r.substance, "cas_no": r.cas_no, "source": r.source, "source_url": r.source_url,
            "retrieved_at": r.retrieved_at, "sections": r.sections, "needs_review": r.needs_review,
            "file_id": r.file_id, "indexed": r.indexed, "notice": safety.MSDS_NOTICE}


def _upstream(fn, *a):
    try:
        return fn(*a)
    except safety.NotConfigured as e:
        raise HTTPException(400, str(e))
    except (httpx.HTTPError, ValueError, SyntaxError) as e:
        raise HTTPException(502, f"외부 서비스 조회에 실패했습니다 ({type(e).__name__}).")


@router.get("/msds/search")
def msds_search(q: str, db=Depends(get_db)):
    if safety.is_harmful_request(q):
        raise HTTPException(400, safety.REFUSAL)
    return {"results": _upstream(safety.kosha_search, db, q), "retrieved_at": now(),
            "portal_url": safety.KOSHA_PORTAL, "notice": safety.MSDS_NOTICE}


class MsdsSaveIn(BaseModel):
    chem_id: str
    name: str
    cas_no: str = ""


@router.post("/msds/kosha")
def msds_from_kosha(body: MsdsSaveIn, db=Depends(get_db)):
    """KOSHA 상세 정보를 조회해 구조화하여 저장한다."""
    sec = _upstream(safety.kosha_detail, db, body.chem_id)
    ghs = sec.pop("ghs", "")
    import re

    rec = MsdsRecord(substance=body.name, cas_no=body.cas_no, source="kosha", source_url=safety.KOSHA_PORTAL,
                     sections={**sec, "ghs": {"text": ghs, "h_codes": sorted(set(re.findall(r"\bH\d{3}\b", ghs))),
                                              "p_codes": sorted(set(re.findall(r"\bP\d{3}\b", ghs))), "signal_word": ""}})
    db.add(rec)
    db.commit()
    return _msds_out(rec)


@router.post("/msds/upload")
async def msds_upload(file: UploadFile = UploadParam(...), substance: str = Form(""), project_id: int | None = Form(None),
                      db=Depends(get_db)):
    data = await file.read()
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(422, "MSDS는 PDF 파일로 올려 주세요.")
    try:
        text = "\n".join(t for _, t in indexer.pdf_pages(data))
    except Exception:  # noqa: BLE001
        raise HTTPException(422, "PDF를 읽을 수 없습니다.")
    parsed = safety.parse_msds_text(text)
    saved = notes_svc.save_upload(db, filename=file.filename, data=data, project_id=project_id,
                                  source_note="사용자 업로드 MSDS")
    rec = MsdsRecord(substance=substance or file.filename.rsplit(".", 1)[0], cas_no=parsed["cas_no"], source="upload",
                     source_url=f"/api/v1/files/{saved['file'].id}/download?inline=true", sections=parsed["sections"],
                     needs_review=parsed["needs_review"], file_id=saved["file"].id)
    db.add(rec)
    db.commit()
    return {**_msds_out(rec), "missing": parsed["missing"]}


@router.get("/msds")
def msds_list(db=Depends(get_db)):
    return [_msds_out(r) for r in db.scalars(select(MsdsRecord).order_by(MsdsRecord.id.desc())).all()]


@router.get("/msds/{rid}")
def msds_get(rid: int, db=Depends(get_db)):
    r = db.get(MsdsRecord, rid)
    if r is None:
        raise HTTPException(404, "MSDS 기록을 찾을 수 없습니다.")
    return _msds_out(r)


@router.post("/msds/{rid}/index")
def msds_index(rid: int, db=Depends(get_db)):
    r = db.get(MsdsRecord, rid)
    if r is None:
        raise HTTPException(404, "MSDS 기록을 찾을 수 없습니다.")
    return {"chunks": indexer.index_msds(db, r)}


@router.delete("/msds/{rid}")
def msds_delete(rid: int, db=Depends(get_db)):
    from sqlalchemy import delete

    from ..models import Chunk

    r = db.get(MsdsRecord, rid)
    if r:
        db.execute(delete(Chunk).where(Chunk.source_type == "msds", Chunk.source_id == rid))
        db.delete(r)
        db.commit()
    return {"ok": True}


# ---------------- 법령 ----------------
@router.get("/laws/search")
def laws_search(q: str, target: str = "law", db=Depends(get_db)):
    return {"results": _upstream(safety.law_search, db, q, target), "retrieved_at": now()}


@router.get("/laws/detail")
def laws_detail(law_id: str, target: str = "law", db=Depends(get_db)):
    return {**_upstream(safety.law_detail, db, law_id, target), "retrieved_at": now()}


class LawSaveIn(BaseModel):
    law_id: str
    target: str = "law"
    title: str
    kind: str = ""
    effective_date: str = ""
    source_url: str = ""
    index: bool = False


@router.post("/laws/bookmarks")
def laws_bookmark(body: LawSaveIn, db=Depends(get_db)):
    detail = _upstream(safety.law_detail, db, body.law_id, body.target)
    row = LawBookmark(law_id=body.law_id, target=body.target, title=body.title, kind=body.kind,
                      effective_date=body.effective_date, source_url=body.source_url, content=detail)
    db.add(row)
    db.commit()
    if body.index:
        indexer.index_law(db, row)
    return {"id": row.id, "indexed": row.indexed}


@router.get("/laws/bookmarks")
def laws_bookmarks(db=Depends(get_db)):
    return [{"id": r.id, "law_id": r.law_id, "target": r.target, "title": r.title, "kind": r.kind,
             "effective_date": r.effective_date, "source_url": r.source_url, "retrieved_at": r.retrieved_at,
             "indexed": r.indexed, "content": r.content}
            for r in db.scalars(select(LawBookmark).order_by(LawBookmark.id.desc())).all()]


@router.delete("/laws/bookmarks/{bid}")
def laws_bookmark_delete(bid: int, db=Depends(get_db)):
    from sqlalchemy import delete

    from ..models import Chunk

    r = db.get(LawBookmark, bid)
    if r:
        db.execute(delete(Chunk).where(Chunk.source_type == "law", Chunk.source_id == bid))
        db.delete(r)
        db.commit()
    return {"ok": True}


class ExplainIn(BaseModel):
    title: str
    article_text: str = Field(min_length=1, max_length=20000)
    question: str = ""


@router.post("/laws/explain")
def laws_explain(body: ExplainIn, db=Depends(get_db)):
    return safety.explain_law(db, body.title, body.article_text, body.question)


# ---------------- Figure · 데이터 추출 ----------------
def _ex_out(ex: Extraction, full=True) -> dict:
    out = {"id": ex.id, "title": ex.title, "status": ex.status, "source_note": ex.source_note, "options": ex.options,
           "created_at": ex.created_at, "figure_count": len(ex.figures), "param_count": len(ex.params)}
    if full:
        out["figures"] = [{"id": f.id, "kind": f.kind, "figure_no": f.figure_no, "caption": f.caption, "page": f.page,
                           "thumbnail_url": f"/api/v1/extractions/{ex.id}/thumbnail/{f.page}" if f.thumbnail_key else None,
                           "source_ref": f.source_ref} for f in sorted(ex.figures, key=lambda f: (f.page, f.id))]
        out["params"] = [{"id": p.id, "name": p.name, "value": p.value, "unit": p.unit, "context": p.context,
                          "source_page": p.source_page, "source_ref": p.source_ref, "method": p.method,
                          "needs_review": p.needs_review, "verified_by_user": p.verified_by_user}
                         for p in sorted(ex.params, key=lambda p: (p.source_page, p.id))]
        out["graph_notice"] = ex_svc.GRAPH_LIMIT_NOTICE
    return out


def _start(db, *, title, data: bytes, source_note: str, read_graphs: bool, file_version_id=None, paper_id=None):
    ex = Extraction(title=title, source_note=source_note, options={"read_graphs": read_graphs},
                    file_version_id=file_version_id, paper_id=paper_id)
    db.add(ex)
    db.flush()
    ex.storage_key = f"extractions/{ex.id}/source.pdf"
    get_storage().put(ex.storage_key, data)
    db.commit()
    job = jobs.enqueue(db, "extraction", ex_svc.run, ex.id)
    return {"id": ex.id, "job_id": job.id}


@router.get("/extractions/capabilities")
def capabilities(db=Depends(get_db)):
    llm = llm_mod.get_vision_llm(db)
    return {"graph_reading_available": llm is not None, "graph_notice": ex_svc.GRAPH_LIMIT_NOTICE,
            "model": {"provider": llm.name, "model": llm.model, "is_local": llm.is_local} if llm else None}


@router.post("/extractions")
async def create_extraction(file: UploadFile | None = UploadParam(None), file_id: int | None = Form(None),
                            paper_id: int | None = Form(None), read_graphs: bool = Form(False), db=Depends(get_db)):
    """입력: 업로드한 PDF, 이미 첨부된 파일, 또는 오픈 액세스 원문(문헌의 OA PDF 링크)."""
    if file is not None:
        data = await file.read()
        if data[:5] != b"%PDF-":
            raise HTTPException(422, "PDF 파일만 지원합니다.")
        return _start(db, title=file.filename or "업로드 PDF", data=data, read_graphs=read_graphs,
                      source_note=f"사용자 업로드: {file.filename}")
    if file_id:
        f = db.get(File, file_id)
        if f is None or f.kind != "pdf" or not f.versions:
            raise HTTPException(404, "PDF 첨부 파일을 찾을 수 없습니다.")
        fv = f.versions[-1]
        return _start(db, title=f.filename, data=get_storage().get(fv.storage_key), read_graphs=read_graphs,
                      source_note=f"첨부 파일: {f.filename} v{fv.version_no}", file_version_id=fv.id)
    if paper_id:
        p = db.get(Paper, paper_id)
        if p is None or not p.oa_pdf_url:
            raise HTTPException(400, "이 문헌은 오픈 액세스 PDF 링크가 없습니다. 합법적으로 보유한 PDF를 직접 올려 주세요.")
        try:
            r = httpx.get(p.oa_pdf_url, timeout=60, follow_redirects=True)
            r.raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(502, "오픈 액세스 PDF를 내려받지 못했습니다.")
        if r.content[:5] != b"%PDF-":
            raise HTTPException(502, "내려받은 파일이 PDF가 아닙니다.")
        return _start(db, title=p.title, data=r.content, read_graphs=read_graphs, paper_id=p.id,
                      source_note=f"오픈 액세스 원문: {p.oa_pdf_url}" + (f" (DOI {p.doi})" if p.doi else ""))
    raise HTTPException(422, "PDF 파일, file_id, paper_id 중 하나가 필요합니다.")


@router.get("/extractions")
def list_extractions(db=Depends(get_db)):
    return [_ex_out(e, False) for e in db.scalars(select(Extraction).order_by(Extraction.id.desc())).all()]


def _ex(db, eid: int) -> Extraction:
    ex = db.get(Extraction, eid)
    if ex is None:
        raise HTTPException(404, "추출 결과를 찾을 수 없습니다.")
    return ex


@router.get("/extractions/{eid}")
def get_extraction(eid: int, db=Depends(get_db)):
    return _ex_out(_ex(db, eid))


@router.get("/extractions/{eid}/thumbnail/{page}")
def thumbnail(eid: int, page: int, db=Depends(get_db)):
    _ex(db, eid)
    try:
        return Response(get_storage().get(f"extractions/{eid}/page{page}.png"), media_type="image/png")
    except FileNotFoundError:
        raise HTTPException(404, "썸네일이 없습니다.")


class ParamIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    value: str = Field(max_length=200)
    unit: str = Field("", max_length=50)
    verified_by_user: bool = True


@router.put("/extractions/{eid}/params/{pid}")
def update_param(eid: int, pid: int, body: ParamIn, db=Depends(get_db)):
    p = db.get(ExtractedParam, pid)
    if p is None or p.extraction_id != eid:
        raise HTTPException(404, "항목을 찾을 수 없습니다.")
    p.name, p.value, p.unit, p.verified_by_user = body.name, body.value, body.unit, body.verified_by_user
    if body.verified_by_user:
        p.needs_review = False
    db.commit()
    return {"ok": True}


@router.delete("/extractions/{eid}/params/{pid}")
def delete_param(eid: int, pid: int, db=Depends(get_db)):
    p = db.get(ExtractedParam, pid)
    if p and p.extraction_id == eid:
        db.delete(p)
        db.commit()
    return {"ok": True}


@router.get("/extractions/{eid}/export")
def export(eid: int, format: str = "csv", db=Depends(get_db)):
    ex = _ex(db, eid)
    name = quote(f"{ex.title.rsplit('.', 1)[0]}_추출")
    if format == "xlsx":
        return Response(ex_svc.export_xlsx(ex),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}.xlsx"})
    return Response(ex_svc.export_csv(ex), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}.csv"})


@router.delete("/extractions/{eid}")
def delete_extraction(eid: int, db=Depends(get_db)):
    ex = _ex(db, eid)
    get_storage().delete(ex.storage_key)
    db.delete(ex)
    db.commit()
    return {"ok": True}
