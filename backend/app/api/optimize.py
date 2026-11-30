"""실험 최적화(LHS + 베이지안 최적화) API."""
import csv
import io
import json
from urllib.parse import quote

import yaml
from fastapi import APIRouter, Depends, File as UploadParam, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from ..core import jobs
from ..core.storage import get_storage
from ..db import get_db
from ..models import File, Note, OptCampaign, OptImport, OptModel, OptRun, OptSuggestion
from ..services import optimize as svc
from ..services.bo import importer
from ..services.bo.space import validate

router = APIRouter(prefix="/optimize")


def _camp(db, cid: int) -> OptCampaign:
    c = db.get(OptCampaign, cid)
    if c is None:
        raise HTTPException(404, "캠페인을 찾을 수 없습니다.")
    return c


def _err(fn, *a, **k):
    try:
        return fn(*a, **k)
    except svc.OptError as e:
        raise HTTPException(400, str(e))


# ---------------- 설정 ----------------
class ConfigIn(BaseModel):
    config: dict | None = None
    text: str = ""  # YAML 또는 JSON 문자열


def _raw(body: ConfigIn) -> dict:
    if body.config is not None:
        return body.config
    try:
        data = yaml.safe_load(body.text or "") if body.text.strip() else {}
    except yaml.YAMLError as e:
        raise HTTPException(400, f"YAML/JSON 형식을 읽을 수 없습니다: {str(e).splitlines()[0]}")
    if not isinstance(data, dict):
        raise HTTPException(400, "설정은 키: 값 형태(YAML 또는 JSON 객체)여야 합니다.")
    return data


@router.post("/validate")
def validate_config(body: ConfigIn):
    return validate(_raw(body))


@router.get("/templates")
def templates():
    return TEMPLATES


# ---------------- 캠페인 ----------------
@router.get("/campaigns")
def list_campaigns(db=Depends(get_db)):
    cs = db.scalars(select(OptCampaign)).all()
    out = [svc.summary(db, c) for c in cs]
    out.sort(key=lambda s: s["updated_at"] or "", reverse=True)
    return out


@router.get("/latest")
def latest(db=Depends(get_db)):
    """홈 화면: 가장 최근에 다룬 실험 설계."""
    items = list_campaigns(db)
    if not items:
        return {"campaign": None, "total": 0}
    s = items[0]
    c = db.get(OptCampaign, s["id"])
    rows = svc.runs_of(db, c)
    next_up = [svc.run_dict(r) for r in rows if r.status in ("proposed", "approved", "running")][:4]
    return {"campaign": s, "total": len(items), "next": next_up, "params": c.config.get("parameters", []),
            "outcomes": c.config.get("outcomes", [])}


class CampaignIn(ConfigIn):
    import_id: int | None = None
    include_rows: dict = {}
    include_fixed_mismatch: bool = False
    project_id: int | None = None


@router.post("/campaigns")
def create_campaign(body: CampaignIn, db=Depends(get_db)):
    c = _err(svc.create_campaign, db, _raw(body), body.import_id, body.include_rows, body.include_fixed_mismatch, body.project_id)
    return svc.summary(db, c)


@router.get("/campaigns/{cid}")
def get_campaign(cid: int, db=Depends(get_db)):
    c = _camp(db, cid)
    v = validate(c.config)
    sug = db.scalar(select(OptSuggestion).where(OptSuggestion.campaign_id == c.id).order_by(OptSuggestion.id.desc()))
    model = db.scalar(select(OptModel).where(OptModel.campaign_id == c.id).order_by(OptModel.version.desc()))
    return {**svc.summary(db, c), "config": c.config, "config_history": [{k: h[k] for k in ("version", "at", "note")} for h in c.config_history or []],
            "validation": {"errors": v["errors"], "warnings": v["warnings"], "info": v["info"]}, "design": c.design or {},
            "latest_suggestion": ({"id": sug.id, "batch": sug.batch, "acquisition": sug.acquisition, "info": sug.info,
                                   "created_at": sug.created_at.isoformat()} if sug else None),
            "model": ({"version": model.version, "kind": model.kind, "info": model.info, "n": len(model.run_ids),
                       "created_at": model.created_at.isoformat()} if model else None),
            "runs": [svc.run_dict(r) for r in svc.runs_of(db, c)]}


@router.put("/campaigns/{cid}/config")
def put_config(cid: int, body: ConfigIn, db=Depends(get_db)):
    c = _camp(db, cid)
    v = _err(svc.update_config, db, c, _raw(body), "설정 수정")
    return {"config_version": c.config_version, "warnings": v["warnings"]}


@router.delete("/campaigns/{cid}")
def delete_campaign(cid: int, db=Depends(get_db)):
    c = db.get(OptCampaign, cid)
    if c:
        db.delete(c)
        db.commit()
    return {"ok": True}


class DesignIn(BaseModel):
    seed: int | None = None
    preview: bool = True
    force: bool = False


@router.post("/campaigns/{cid}/initial-design")
def initial_design(cid: int, body: DesignIn, db=Depends(get_db)):
    c = _camp(db, cid)
    plan = _err(svc.initial_design, db, c, body.seed, body.preview, body.force)
    return {k: v for k, v in plan.items()}


class RunsIn(BaseModel):
    runs: list[dict]


@router.post("/campaigns/{cid}/runs")
def add_runs(cid: int, body: RunsIn, db=Depends(get_db)):
    c = _camp(db, cid)
    rs = _err(svc.add_runs, db, c, body.runs)
    return [svc.run_dict(r) for r in rs]


@router.patch("/runs/{rid}")
def patch_run(rid: int, body: dict, db=Depends(get_db)):
    r = db.get(OptRun, rid)
    if r is None:
        raise HTTPException(404, "실험 기록을 찾을 수 없습니다.")
    return svc.run_dict(_err(svc.update_run, db, r, body))


@router.delete("/runs/{rid}")
def delete_run(rid: int, db=Depends(get_db)):
    r = db.get(OptRun, rid)
    if r and r.status in ("proposed", "approved", "rejected"):
        db.delete(r)
        db.commit()
        return {"ok": True}
    raise HTTPException(400, "결과가 있는 실험은 삭제하지 않고 ‘제외’로 처리합니다(기록 보존).")


@router.post("/campaigns/{cid}/results-upload")
async def upload_results(cid: int, file: UploadFile = UploadParam(...), db=Depends(get_db)):
    """내려받은 실험 시트(run 번호 열 포함)에 결과를 적어 올리면 해당 실험에 결과를 채운다."""
    c = _camp(db, cid)
    try:
        header, rows = importer.read_file(file.filename or "", await file.read())
    except ValueError as e:
        raise HTTPException(400, str(e))
    hl = [h.strip() for h in header]
    if "run" not in [h.lower() for h in hl]:
        raise HTTPException(400, "‘run’ 열(실험 번호)이 있어야 합니다. 실험 시트를 내려받아 결과 열만 채워 올려 주세요.")
    ri = [h.lower() for h in hl].index("run")
    by_seq = {r.seq: r for r in svc.runs_of(db, c)}
    names = {o["name"]: o for o in c.config["outcomes"]}
    pnames = [p["name"] for p in c.config["parameters"]]
    done, skipped = 0, []
    for j, row in enumerate(rows):
        seq = importer.to_num(row[ri]) if ri < len(row) else None
        r = by_seq.get(int(seq)) if seq is not None else None
        if r is None:
            skipped.append(j + 2)
            continue
        outs = {}
        actual = {}
        for i, h in enumerate(hl):
            base = h.split(" (")[0].strip()
            if base in names and i < len(row) and row[i] not in (None, ""):
                outs[base] = row[i]
            if base.startswith("실측:") and base[3:].strip() in pnames and i < len(row) and row[i] not in (None, ""):
                actual[base[3:].strip()] = row[i]
        if not outs:
            continue
        body = {"outcomes": {**(r.outcomes or {}), **outs}}
        if actual:
            body["params_actual"] = actual
        try:
            svc.update_run(db, r, body)
            done += 1
        except svc.OptError as e:
            skipped.append(f"{j + 2}: {e}")
    return {"updated": done, "skipped": skipped}


class SuggestIn(BaseModel):
    count: int | None = None
    explore: bool | None = None


@router.post("/campaigns/{cid}/suggest")
def suggest(cid: int, body: SuggestIn, db=Depends(get_db)):
    c = _camp(db, cid)
    if body.count is not None and not 1 <= body.count <= 20:
        raise HTTPException(400, "한 번에 1–20개까지 제안할 수 있습니다.")
    job = jobs.enqueue(db, "opt_suggest", svc.run_suggest, c.id, body.count, body.explore)
    return {"job_id": job.id}


@router.get("/campaigns/{cid}/analysis")
def get_analysis(cid: int, db=Depends(get_db)):
    c = _camp(db, cid)
    return svc.analyze(db, c)


@router.get("/campaigns/{cid}/export")
def export(cid: int, fmt: str = "csv", sheet: bool = False, db=Depends(get_db)):
    """전체 실험 기록(CSV/Excel), 실험 시트(진행할 실험만, 결과 칸 비움), 설정(재현용 YAML)."""
    c = _camp(db, cid)
    name = "".join(ch if ch.isalnum() else "_" for ch in c.name)[:60] or "campaign"
    if fmt == "config":
        data = yaml.safe_dump({"config": c.config, "config_version": c.config_version, "design_seed": (c.design or {}).get("seed"),
                               "models": [{"version": m.version, "kind": m.kind, "n": len(m.run_ids)} for m in
                                          db.scalars(select(OptModel).where(OptModel.campaign_id == c.id))]},
                              allow_unicode=True, sort_keys=False)
        return _file(data.encode("utf-8"), f"{name}_config.yaml", "application/x-yaml")
    params = [p for p in c.config["parameters"]]
    outs = c.config["outcomes"]
    rows = [r for r in svc.runs_of(db, c) if (not sheet or r.status in ("approved", "running", "proposed"))]
    head = ["run", "batch", "source", "status"] + [f"{p['name']} ({p['unit']})" if p.get("unit") else p["name"] for p in params]
    if not sheet:
        head += [f"실측:{p['name']}" for p in params]
    head += [f"{o['name']} ({o['unit']})" if o.get("unit") else o["name"] for o in outs]
    if not sheet:
        head += ["품질 표시", "사유", "메모"]
    table = []
    for r in rows:
        line = [r.seq, r.batch, r.source, svc.STATUS_KO.get(r.status, r.status)] + [(r.params_set or {}).get(p["name"]) for p in params]
        if not sheet:
            line += [(r.params_actual or {}).get(p["name"]) for p in params]
        line += [("" if sheet else (r.outcomes or {}).get(o["name"])) for o in outs]
        if not sheet:
            line += ["; ".join(r.quality_flags or []), r.reason, r.notes]
        table.append(line)
    suffix = "sheet" if sheet else "runs"
    if fmt == "xlsx":
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "실험 시트" if sheet else "실험 기록"
        ws.append(head)
        for line in table:
            ws.append(["" if v is None else v for v in line])
        buf = io.BytesIO()
        wb.save(buf)
        return _file(buf.getvalue(), f"{name}_{suffix}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    for line in table:
        w.writerow(["" if v is None else v for v in line])
    return _file(("﻿" + buf.getvalue()).encode("utf-8"), f"{name}_{suffix}.csv", "text/csv")


def _file(data: bytes, filename: str, mt: str) -> Response:
    return Response(data, media_type=mt, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


# ---------------- 이전 데이터 불러오기 ----------------
def _import_out(imp: OptImport, extra: dict | None = None) -> dict:
    tabular = imp.source_kind in ("file", "notes")
    recs = importer.apply_mapping(imp.header, imp.rows, imp.mapping) if tabular else []
    name = imp.filename.rsplit(".", 1)[0] if imp.source_kind == "file" else imp.filename
    draft = importer.draft_config(imp.mapping, recs, name=name) if tabular else None
    out_extra = extra or {}
    return {"id": imp.id, "source_kind": imp.source_kind, "filename": imp.filename, "n_rows": len(imp.rows),
            "header": imp.header, "preview": imp.rows[:8], "mapping": imp.mapping, "draft_config": draft,
            "row_issues": [{"row": r["row"], "issues": r["issues"]} for r in recs if r["issues"]][:100], **out_extra}


def _make_import(db, filename: str, data: bytes, file_id: int | None = None) -> dict:
    try:
        header, rows = importer.read_file(filename, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    rows = [[svc._jsonable(v) for v in r] for r in rows][:5000]
    imp = OptImport(source_kind="file", filename=filename, file_id=file_id, header=header, rows=rows,
                    mapping=importer.suggest_mapping(header, rows))
    db.add(imp)
    db.commit()
    return _import_out(imp)


@router.get("/note-candidates")
def note_candidates(db=Depends(get_db)):
    """‘실험 기록 필드’(조건·결과)가 있는 연구 노트 — 실험 최적화로 보낼 수 있는 노트."""
    from ..models import Project

    projects = {p.id: p.name for p in db.scalars(select(Project)).all()}
    out = []
    for n in db.scalars(select(Note).order_by(Note.note_date.desc(), Note.id.desc())).all():
        st = n.structured or {}
        conds = [c for c in st.get("conditions", []) if str(c.get("name", "")).strip()]
        res = [c for c in st.get("results", []) if str(c.get("name", "")).strip()]
        if conds or res:
            out.append({"id": n.id, "title": n.title, "date": str(n.note_date), "project_id": n.project_id,
                        "project": projects.get(n.project_id, ""), "conditions": [c["name"] for c in conds], "results": [c["name"] for c in res]})
    return out


@router.post("/imports")
async def create_import(file: UploadFile | None = UploadParam(None), file_id: int | None = Form(None),
                        campaign_id: int | None = Form(None), note_ids: str | None = Form(None), db=Depends(get_db)):
    """원본: 업로드한 CSV/Excel, 연구 노트에 첨부된 파일(file_id), 이 앱의 이전 캠페인(campaign_id),
    또는 연구 노트들의 ‘실험 기록 필드’(note_ids, 쉼표로 구분 — 빈 설정에서 시작해 변수·결과값을 나눠 준다)."""
    if note_ids:
        ids = [int(x) for x in note_ids.split(",") if x.strip().isdigit()]
        notes = [n for n in (db.get(Note, i) for i in ids) if n is not None]
        notes = [n for n in notes if (n.structured or {}).get("conditions") or (n.structured or {}).get("results")]
        if not notes:
            raise HTTPException(400, "선택한 노트에 ‘실험 기록 필드’(실험 조건·결과 수치)가 없습니다. 노트 편집 화면에서 먼저 입력하세요.")
        header, rows, meta = importer.notes_table(notes)
        if len(header) <= 1:
            raise HTTPException(400, "노트의 실험 기록 필드에 이름이 있는 항목이 없습니다.")
        title = notes[0].title if len(notes) == 1 else f"{notes[0].title} 외 {len(notes) - 1}개 노트"
        imp = OptImport(source_kind="notes", filename=title, header=header, rows=[[svc._jsonable(v) for v in r] for r in rows],
                        mapping=importer.suggest_mapping_notes(header, rows, meta["sections"]))
        db.add(imp)
        db.commit()
        return _import_out(imp, {"notes": [{"id": n.id, "title": n.title, "date": str(n.note_date)} for n in notes],
                                 "problems": meta["problems"]})
    if campaign_id:
        src = _camp(db, campaign_id)
        imp = OptImport(source_kind="campaign", source_campaign_id=src.id, filename=src.name)
        db.add(imp)
        db.commit()
        cfg = {**src.config, "campaign": f"{src.name} (이어서)"}
        return {"id": imp.id, "source_kind": "campaign", "filename": src.name,
                "n_rows": sum(1 for r in svc.runs_of(db, src) if r.status == "completed"), "draft_config": cfg,
                "mapping": [], "header": [], "preview": [], "row_issues": []}
    if file_id:
        f = db.get(File, file_id)
        if f is None or not f.versions:
            raise HTTPException(404, "파일을 찾을 수 없습니다.")
        return _make_import(db, f.filename, get_storage().get(f.versions[-1].storage_key), f.id)
    if file is None:
        raise HTTPException(400, "파일, 노트 첨부 파일 또는 이전 캠페인 중 하나를 선택하세요.")
    return _make_import(db, file.filename or "data.csv", await file.read())


class MappingIn(BaseModel):
    mapping: list[dict]


@router.put("/imports/{iid}")
def put_mapping(iid: int, body: MappingIn, db=Depends(get_db)):
    imp = db.get(OptImport, iid)
    if imp is None:
        raise HTTPException(404, "불러오기 기록을 찾을 수 없습니다.")
    allowed = {"role", "type", "name", "unit", "convert_to", "synonyms", "values"}
    by = {c["index"]: c for c in imp.mapping}
    new = []
    for m in body.mapping:
        c = dict(by.get(m.get("index"), {}))
        if not c:
            continue
        c.update({k: v for k, v in m.items() if k in allowed})
        if c["role"] not in ("param", "fixed", "outcome", "ignore"):
            raise HTTPException(400, "열 역할은 변수, 고정 조건, 결과값, 무시 중 하나입니다.")
        if c.get("convert_to") and c.get("unit"):
            try:
                importer.convert(1.0, c["unit"], c["convert_to"])
            except ValueError as e:
                raise HTTPException(400, f"‘{c['name']}’: {e}")
        new.append(c)
    imp.mapping = new
    db.commit()
    return _import_out(imp)


class CheckIn(ConfigIn):
    include_fixed_mismatch: bool = False


@router.post("/imports/{iid}/check")
def check_import(iid: int, body: CheckIn, db=Depends(get_db)):
    imp = db.get(OptImport, iid)
    if imp is None:
        raise HTTPException(404, "불러오기 기록을 찾을 수 없습니다.")
    return _err(svc.check_import, db, imp, _raw(body), body.include_fixed_mismatch)


# ---------------- 연구 노트 연결 ----------------
@router.get("/campaigns/{cid}/note-preview")
def note_preview(cid: int, note_id: int, db=Depends(get_db)):
    c = _camp(db, cid)
    n = db.get(Note, note_id)
    if n is None:
        raise HTTPException(404, "노트를 찾을 수 없습니다.")
    return svc.note_preview(db, c, n)


class FromNoteIn(BaseModel):
    note_id: int
    params: dict
    outcomes: dict = {}


@router.post("/campaigns/{cid}/from-note")
def from_note(cid: int, body: FromNoteIn, db=Depends(get_db)):
    c = _camp(db, cid)
    n = db.get(Note, body.note_id)
    if n is None:
        raise HTTPException(404, "노트를 찾을 수 없습니다.")
    rs = _err(svc.add_runs, db, c, [{"params_set": body.params, "outcomes": body.outcomes, "note_id": n.id,
                                     "notes": f"연구 노트 ‘{n.title}’({n.note_date})에서 가져옴"}])
    return svc.run_dict(rs[0])


TEMPLATES = [
    {"id": "catalyst", "name": "촉매 반응 조건(단일 목표 + 제약)", "config": {
        "campaign": "메탄올 합성 반응 조건 최적화",
        "parameters": [
            {"name": "반응 온도", "type": "continuous", "bounds": [200, 280], "unit": "°C", "step": 5},
            {"name": "압력", "type": "continuous", "bounds": [1, 8], "unit": "MPa", "scale": "log"},
            {"name": "H2/CO2 비", "type": "discrete", "values": [2, 3, 4, 5]},
            {"name": "촉매", "type": "categorical", "values": ["CZA", "CZZ"], "change_cost": "high"}],
        "fixed": [{"name": "GHSV", "value": 6000, "unit": "h-1"}],
        "outcomes": [
            {"name": "메탄올 수율", "role": "objective", "direction": "maximize", "unit": "%", "bounds": [0, 100]},
            {"name": "CO 선택도", "role": "constraint", "threshold": "<= 40", "unit": "%"},
            {"name": "탄소 수지", "role": "observe", "unit": "%", "bounds": [95, 105]}],
        "budget": {"total_runs": 36, "initial_runs": "auto", "batch_size": 4, "max_high_cost_changes": 2, "replicates": 2, "reference_every": 8}}},
    {"id": "multi", "name": "공정 조건(다목적: 수율↑·비용↓)", "config": {
        "campaign": "다목적 공정 최적화",
        "parameters": [
            {"name": "x1", "type": "continuous", "bounds": [0, 100], "unit": "%"},
            {"name": "x2", "type": "continuous", "bounds": [0.1, 10], "scale": "log"},
            {"name": "x3", "type": "integer", "bounds": [1, 10]}],
        "outcomes": [
            {"name": "수율", "role": "objective", "direction": "maximize", "unit": "%", "reference_point": 20},
            {"name": "비용", "role": "objective", "direction": "minimize", "reference_point": 100}],
        "parameter_constraints": ["x1 + 5*x3 <= 120"],
        "budget": {"total_runs": 40, "initial_runs": "auto", "batch_size": 4, "replicates": 2}}},
    {"id": "blank", "name": "빈 설정", "config": {
        "campaign": "", "parameters": [{"name": "x1", "type": "continuous", "bounds": [0, 1]}],
        "outcomes": [{"name": "y1", "role": "objective", "direction": "maximize"}],
        "budget": {"total_runs": 30, "initial_runs": "auto", "batch_size": 4, "replicates": 2}}},
]
