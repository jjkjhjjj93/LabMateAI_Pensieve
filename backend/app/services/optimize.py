"""실험 최적화 캠페인: DB 와 BO 엔진(services/bo)을 잇는다.

흐름: (0) 이전 데이터 불러오기 → (1·2) 설정과 검증 → (3) 초기 설계 → (4) 결과 입력·품질 관리
      → (5·6) 모델 학습과 다음 실험 제안 → (7) 연구자 검토·종료 판단 → (8) 분석·확인 실험·내보내기"""
from __future__ import annotations

import math
from datetime import date, datetime

import numpy as np
from sqlalchemy import func, select

from ..models import Note, OptCampaign, OptImport, OptModel, OptRun, OptSuggestion
from .bo import acquire, analysis, design, importer
from .bo.space import Space, validate

TRANSITIONS = {
    "proposed": {"approved", "rejected"},
    "approved": {"running", "completed", "failed", "rejected"},
    "running": {"completed", "failed"},
    "completed": {"excluded"},
    "excluded": {"completed"},
    "failed": {"completed", "approved"},
    "rejected": {"proposed"},
}
STATUS_KO = {"proposed": "제안됨", "approved": "승인", "running": "실행 중", "completed": "완료", "failed": "실패",
             "rejected": "거절", "excluded": "제외"}


class OptError(ValueError):
    pass


def _jsonable(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, (np.floating, np.integer)):
        return v.item()
    return v


# ---------------- 직렬화 ----------------
def run_dict(r: OptRun) -> dict:
    return {"id": r.id, "seq": r.seq, "batch": r.batch, "source": r.source, "status": r.status,
            "params_set": r.params_set or {}, "params_actual": r.params_actual or {}, "original_params": r.original_params or {},
            "outcomes": r.outcomes or {}, "failure_kind": r.failure_kind, "quality_flags": r.quality_flags or [],
            "proposal_info": r.proposal_info or {}, "reason": r.reason, "operator": r.operator, "notes": r.notes,
            "note_id": r.note_id, "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None}


def runs_of(db, c: OptCampaign) -> list[OptRun]:
    return db.scalars(select(OptRun).where(OptRun.campaign_id == c.id).order_by(OptRun.seq, OptRun.id)).all()


def _engine_runs(rows: list[OptRun]) -> list[dict]:
    order = sorted([r for r in rows if r.status == "completed"], key=lambda r: (r.completed_at or r.created_at, r.seq))
    pos = {r.id: i + 1 for i, r in enumerate(order)}
    out = []
    for r in rows:
        d = run_dict(r)
        d["completed_order"] = pos.get(r.id)
        out.append(d)
    return out


def space_of(c: OptCampaign) -> Space:
    return Space(c.config)


def summary(db, c: OptCampaign) -> dict:
    rows = runs_of(db, c)
    cnt: dict = {}
    for r in rows:
        cnt[r.status] = cnt.get(r.status, 0) + 1
    objs = [o for o in c.config.get("outcomes", []) if o["role"] == "objective"]
    best = None
    if len(objs) == 1:
        o = objs[0]
        sign = -1 if o["direction"] == "minimize" else 1
        for r in rows:
            v = acquire._num((r.outcomes or {}).get(o["name"]))
            if r.status == "completed" and v is not None and analysis._satisfies(c.config, r.outcomes) and (best is None or sign * v > sign * best["value"]):
                best = {"value": v, "run_seq": r.seq, "params": r.params_actual or r.params_set, "outcome": o["name"], "unit": o.get("unit", "")}
    last = max([r.updated_at for r in rows] + [c.updated_at]) if rows else c.updated_at
    return {"id": c.id, "name": c.name, "description": c.description, "status": c.status, "is_demo": c.is_demo,
            "config_version": c.config_version, "counts": cnt, "completed": cnt.get("completed", 0),
            "total_runs": c.config.get("budget", {}).get("total_runs"), "pending_review": cnt.get("proposed", 0),
            "in_progress": cnt.get("approved", 0) + cnt.get("running", 0),
            "objectives": [{"name": o["name"], "direction": o["direction"], "unit": o.get("unit", "")} for o in objs],
            "parameters": [p["name"] for p in c.config.get("parameters", [])],
            "best": best, "rounds": max([r.batch for r in rows], default=0), "has_prior": any(r.source == "imported" for r in rows),
            "updated_at": last.isoformat() if last else None, "created_at": c.created_at.isoformat() if c.created_at else None}


# ---------------- 캠페인 ----------------
def create_campaign(db, raw: dict, import_id: int | None = None, include_rows: dict | None = None,
                    include_fixed_mismatch: bool = False, project_id: int | None = None, is_demo: bool = False) -> OptCampaign:
    v = validate(raw)
    if v["errors"]:
        raise OptError("설정 오류: " + " / ".join(v["errors"]))
    cfg = v["config"]
    c = OptCampaign(name=cfg["campaign"] or "이름 없는 캠페인", description=cfg.get("description", ""), config=cfg,
                    config_history=[{"version": 1, "config": cfg, "at": datetime.now().isoformat(timespec="seconds"), "note": "생성"}],
                    project_id=project_id, import_id=import_id, is_demo=is_demo, status="initial")
    db.add(c)
    db.flush()
    if import_id:
        imp = db.get(OptImport, import_id)
        if imp is None:
            raise OptError("불러오기 기록을 찾을 수 없습니다.")
        _merge_import(db, c, imp, include_rows or {}, include_fixed_mismatch)
    db.commit()
    return c


def _records_of(db, imp: OptImport) -> list[dict]:
    if imp.source_kind == "campaign":
        src = db.get(OptCampaign, imp.source_campaign_id)
        if src is None:
            raise OptError("원본 캠페인을 찾을 수 없습니다.")
        recs = []
        for r in runs_of(db, src):
            if r.status != "completed":
                continue
            fixed = {f["name"]: f["value"] for f in src.config.get("fixed", [])}
            recs.append({"row": r.seq, "params": acquire.effective_params(run_dict(r)), "fixed": fixed,
                         "outcomes": r.outcomes or {}, "issues": [], "source_run": r.id})
        return recs
    return importer.apply_mapping(imp.header, imp.rows, imp.mapping)


def check_import(db, imp: OptImport, raw: dict, include_fixed_mismatch: bool = False) -> dict:
    v = validate(raw)
    if v["errors"]:
        return {"errors": v["errors"], "rows": []}
    space = Space(v["config"])
    recs = _records_of(db, imp)
    comp = importer.compatibility(space, v["config"], recs, include_fixed_mismatch, allow_no_result=imp.source_kind == "notes")
    for r, cc in zip(recs, comp):
        cc["params"] = r["params"]
        cc["outcomes"] = r["outcomes"]
    imp.compat = [{k: _jsonable(vv) if not isinstance(vv, dict) else {kk: _jsonable(x) for kk, x in vv.items()} for k, vv in cc.items()} for cc in comp]
    db.commit()
    ok = [cc for cc in comp if cc["status"] in ("include", "flagged") and "진행할 실험" not in " ".join(cc["reasons"])]
    ex = [space.encode({p["name"]: cc["params"].get(p["name"]) for p in space.params}) for cc in ok]
    cover = design.coverage_report(space, np.array(ex)) if ex else None
    n_init = design.initial_count(v["config"], space.d)
    return {"errors": [], "rows": comp, "usable": len(ok), "n_init": n_init, "coverage": cover,
            "skip_initial": len(ok) >= n_init and bool(cover and cover["even"])}


def _merge_import(db, c: OptCampaign, imp: OptImport, include_rows: dict, include_fixed_mismatch: bool):
    space = space_of(c)
    recs = _records_of(db, imp)
    comp = importer.compatibility(space, c.config, recs, include_fixed_mismatch, allow_no_result=imp.source_kind == "notes")
    note_col = imp.header.index(importer.NOTE_COL) if imp.source_kind == "notes" and importer.NOTE_COL in imp.header else None
    seq = 0
    for rec, cc in zip(recs, comp):
        want = include_rows.get(str(rec["row"]))
        status = cc["status"]
        if want is False or (status == "exclude" and want is not True):
            continue  # 제외된 행은 캠페인에 넣지 않는다(불러오기 기록에는 남음)
        seq += 1
        r = OptRun(campaign_id=c.id, seq=seq, batch=0, source="imported", params_set=rec["params"],
                   outcomes={k: _jsonable(v) for k, v in rec["outcomes"].items()}, status="completed",
                   quality_flags=[x for x in cc["reasons"] if "범위 밖" in x or "허용 범위" in x],
                   notes=f"불러온 데이터 {'행 ' + str(rec['row']) if imp.source_kind == 'file' else '이전 캠페인 실험 #' + str(rec['row'])}",
                   completed_at=datetime.now())
        if note_col is not None:  # 연구 노트에서 온 실험은 노트와 연결
            nid = imp.rows[rec["row"] - 2][note_col]
            n = db.get(Note, int(nid)) if nid else None
            r.note_id = n.id if n else None
            r.notes = f"연구 노트 ‘{n.title}’({n.note_date})에서 가져옴" if n else "연구 노트에서 가져옴"
            if not _has_objective(c, r.outcomes):  # 결과가 없는 노트는 진행할 실험(승인)으로
                r.status, r.completed_at = "approved", None
        if status == "out_of_bounds":
            why = next((x for x in cc["reasons"] if x.startswith("변수 값 없음")), "현재 변수 범위 밖(학습에서 제외, 기록 보관)")
            r.status, r.reason = "excluded", why
        db.add(r)
    imp.campaign_id = c.id
    db.flush()
    refresh_flags(db, c)


def update_config(db, c: OptCampaign, raw: dict, note: str = "") -> dict:
    """설정은 직접 고치지 않고 새 버전으로 저장한다. 새 범위 밖의 점은 학습에서 자동으로 빠진다."""
    v = validate(raw)
    if v["errors"]:
        raise OptError("설정 오류: " + " / ".join(v["errors"]))
    c.config_version += 1
    c.config = v["config"]
    c.name = v["config"]["campaign"] or c.name
    c.description = v["config"].get("description", "")
    c.config_history = (c.config_history or []) + [{"version": c.config_version, "config": v["config"],
                                                    "at": datetime.now().isoformat(timespec="seconds"), "note": note}]
    db.commit()
    refresh_flags(db, c)
    return v


# ---------------- 초기 설계 ----------------
def initial_design(db, c: OptCampaign, seed: int | None = None, preview: bool = True, force: bool = False) -> dict:
    space = space_of(c)
    rows = runs_of(db, c)
    if not preview and any(r.source in ("initial", "replicate") and r.batch == 1 for r in rows) and not force:
        raise OptError("이미 초기 설계가 있습니다. 다시 만들려면 기존 초기 설계 실험을 지우거나 ‘다시 생성’을 선택하세요.")
    existing = [acquire.effective_params(run_dict(r)) for r in rows if r.status == "completed" and r.source != "initial"]
    plan = design.plan_initial(space, c.config, seed, existing)
    if preview:
        return plan
    if force:
        for r in rows:
            if r.batch == 1 and r.status in ("proposed", "approved"):
                db.delete(r)
        db.flush()
        rows = runs_of(db, c)
    seq = max([r.seq for r in rows], default=0)
    for it in plan["points"]:
        seq += 1
        db.add(OptRun(campaign_id=c.id, seq=seq, batch=1, source=it["source"], params_set=it["params"], status="approved",
                      proposal_info={"design": plan["method"]}))
    c.design = {k: plan.get(k) for k in ("n_init", "method", "quality", "seed", "replicate_point", "coverage", "existing", "needed",
                                         "skip_recommended")}
    c.status = "running" if plan["skip_recommended"] else "initial"
    db.commit()
    return plan


# ---------------- 실험 기록 ----------------
def _next_seq(db, c) -> int:
    return (db.scalar(select(func.max(OptRun.seq)).where(OptRun.campaign_id == c.id)) or 0) + 1


def _clean_outcomes(c: OptCampaign, outs: dict) -> dict:
    names = {o["name"] for o in c.config["outcomes"]}
    res = {}
    for k, v in (outs or {}).items():
        if k not in names:
            continue
        if v in (None, ""):
            continue
        f = acquire._num(v)
        if f is None:
            raise OptError(f"결과값 ‘{k}’이(가) 숫자가 아닙니다: {v}")
        res[k] = f
    return res


def _has_objective(c, outcomes) -> bool:
    return any(o["role"] == "objective" and o["name"] in (outcomes or {}) for o in c.config["outcomes"])


def add_runs(db, c: OptCampaign, items: list[dict]) -> list[OptRun]:
    """수동 추가·결과 일괄 등록. 결과값이 있으면 완료, 없으면 승인 상태로 넣는다."""
    space = space_of(c)
    out = []
    for it in items:
        params = {p["name"]: it.get("params_set", {}).get(p["name"]) for p in space.params}
        for p in space.params:
            v = params[p["name"]]
            if v in (None, "") and space.is_active(p, params):
                raise OptError(f"변수 ‘{p['name']}’ 값이 없습니다.")
            if v not in (None, "") and p["type"] != "categorical":
                f = acquire._num(v)
                if f is None:
                    raise OptError(f"변수 ‘{p['name']}’ 값이 숫자가 아닙니다: {v}")
                params[p["name"]] = int(f) if p["type"] == "integer" else f
        outs = _clean_outcomes(c, it.get("outcomes"))
        status = it.get("status") or ("completed" if _has_objective(c, outs) else "approved")
        src = it.get("source") or "manual"
        if src not in ("manual", "confirm", "imported", "reference", "replicate"):
            src = "manual"
        r = OptRun(campaign_id=c.id, seq=_next_seq(db, c), batch=it.get("batch") or _current_batch(db, c), source=src,
                   params_set=params, params_actual=it.get("params_actual") or {}, outcomes=outs, status=status,
                   notes=it.get("notes", ""), operator=it.get("operator", ""), note_id=it.get("note_id"),
                   completed_at=datetime.now() if status == "completed" else None)
        db.add(r)
        db.flush()
        out.append(r)
    db.commit()
    refresh_flags(db, c)
    return out


def _current_batch(db, c) -> int:
    return db.scalar(select(func.max(OptRun.batch)).where(OptRun.campaign_id == c.id)) or 1


def update_run(db, r: OptRun, body: dict) -> OptRun:
    c = db.get(OptCampaign, r.campaign_id)
    space = space_of(c)
    if "params_set" in body and body["params_set"] and r.status == "proposed":  # 수정 후 승인
        r.original_params = r.original_params or dict(r.params_set)
        r.params_set = {**r.params_set, **body["params_set"]}
        r.source = "manual"
    if "params_actual" in body:
        r.params_actual = {k: v for k, v in (body["params_actual"] or {}).items() if v not in (None, "")}
    if "outcomes" in body:
        r.outcomes = _clean_outcomes(c, body["outcomes"])
    for k in ("notes", "operator"):
        if k in body:
            setattr(r, k, body[k] or "")
    new = body.get("status")
    if new is None and "outcomes" in body and r.status in ("approved", "running", "failed") and _has_objective(c, r.outcomes):
        new = "completed"  # 결과값을 넣으면 자동 완료
    if new and new != r.status:
        if new not in TRANSITIONS.get(r.status, set()):
            raise OptError(f"‘{STATUS_KO.get(r.status, r.status)}’ 상태에서 ‘{STATUS_KO.get(new, new)}’(으)로 바꿀 수 없습니다.")
        if new in ("excluded", "rejected") and not (body.get("reason") or "").strip():
            raise OptError("제외·거절에는 사유가 필요합니다.")
        if new == "completed" and not _has_objective(c, r.outcomes):
            raise OptError("완료로 바꾸려면 목표 결과값을 하나 이상 입력해야 합니다.")
        if new == "failed":
            r.failure_kind = body.get("failure_kind") or "equipment"
            if r.failure_kind == "equipment":  # 장비·작업 오류: 같은 조건을 다시 제안 대기열에
                db.add(OptRun(campaign_id=c.id, seq=_next_seq(db, c), batch=r.batch, source=r.source, params_set=dict(r.params_set),
                              status="proposed", notes=f"실험 #{r.seq} 장비·작업 오류로 재실험", proposal_info=r.proposal_info))
        r.reason = body.get("reason", r.reason) or ""
        r.status = new
        if new == "completed":
            r.completed_at = r.completed_at or datetime.now()
        if new == "rejected" and body.get("forbid_nearby"):
            _forbid_near(db, c, space, r.params_set)
    elif "reason" in body:
        r.reason = body["reason"] or ""
    db.commit()
    refresh_flags(db, c)
    _advance_status(db, c)
    return r


def _forbid_near(db, c, space, x):
    """거절한 조건 주변을 금지 영역으로 추가(연속 변수는 범위의 ±5 %)."""
    box = {}
    for p in space.params:
        v = x.get(p["name"])
        if v is None:
            continue
        if p["type"] in ("continuous", "integer"):
            w = 0.05 * (p["bounds"][1] - p["bounds"][0])
            box[p["name"]] = [float(v) - w, float(v) + w]
        else:
            box[p["name"]] = v
    cfg = dict(c.config)
    cfg["forbidden"] = list(cfg.get("forbidden", [])) + [box]
    update_config(db, c, cfg, note="거절한 조건 주변을 금지 영역으로 추가")


def _advance_status(db, c):
    rows = runs_of(db, c)
    if c.status == "initial" and rows and not any(r.batch == 1 and r.status in ("approved", "running") for r in rows) \
            and any(r.status == "completed" for r in rows):
        c.status = "running"
        db.commit()


def refresh_flags(db, c: OptCampaign):
    """모듈 4.3 품질 필터: 범위 밖 결과, observe 허용 범위, 실측 조건 이탈(범위의 10 % 초과), 반복값 이상치(노이즈 3배)."""
    space = space_of(c)
    rows = runs_of(db, c)
    eng = _engine_runs(rows)
    noise = acquire.replicate_noise(space, c.config, eng)
    groups: dict = {}
    for r in rows:
        if r.status == "completed":
            groups.setdefault(tuple(np.round(space.encode(acquire.effective_params(run_dict(r))), 6)), []).append(r)
    for r in rows:
        flags = importer.quality_flags(c.config, r.outcomes)
        for p in space.params:
            a, s = (r.params_actual or {}).get(p["name"]), (r.params_set or {}).get(p["name"])
            if a in (None, "") or s in (None, "") or p["type"] not in ("continuous", "integer"):
                continue
            if abs(float(a) - float(s)) > 0.1 * (p["bounds"][1] - p["bounds"][0]):
                flags.append(f"실측 ‘{p['name']}’={a}이(가) 설정값 {s}에서 크게 벗어남")
        if r.status == "completed":
            g = groups.get(tuple(np.round(space.encode(acquire.effective_params(run_dict(r))), 6)), [])
            if len(g) >= 3:
                for o in c.config["outcomes"]:
                    nz = (noise.get(o["name"]) or {}).get("raw")
                    vals = [acquire._num((x.outcomes or {}).get(o["name"])) for x in g if x.id != r.id]
                    vals = [v for v in vals if v is not None]
                    me = acquire._num((r.outcomes or {}).get(o["name"]))
                    if nz and vals and me is not None and abs(me - float(np.median(vals))) > 3 * nz:
                        flags.append(f"‘{o['name']}’ 반복값과 차이가 노이즈의 3배 이상(이상치 후보)")
        r.quality_flags = flags
    db.commit()


# ---------------- 다음 실험 제안 ----------------
def run_suggest(db, ctx, campaign_id: int, count: int | None = None, explore: bool | None = None) -> dict:
    """백그라운드 작업: 모델 학습 → 후보 q 개 → 제안 상태의 실험으로 저장."""
    c = db.get(OptCampaign, campaign_id)
    space = space_of(c)
    rows = runs_of(db, c)
    eng = _engine_runs(rows)
    q = int(count or c.config["budget"]["batch_size"])
    ctx.update(progress=0.1, message="모델 학습 중(결과값마다 Gaussian Process)")
    fm = acquire.fit_models(space, c.config, eng, seed=c.config_version)
    if not any(o["role"] == "objective" and o["name"] in fm["models"] for o in c.config["outcomes"]):
        raise OptError("목표 결과값이 있는 완료 실험이 3개 이상 있어야 다음 실험을 제안할 수 있습니다. 초기 설계 실험 결과를 먼저 입력하세요.")
    ver = (db.scalar(select(func.max(OptModel.version)).where(OptModel.campaign_id == c.id)) or 0) + 1
    ctx.update(progress=0.45, message=f"후보 {q}개 계산 중")
    res = acquire.suggest(space, c.config, eng, q, seed=ver, force_explore=explore, fm=fm)
    # 계산이 끝난 뒤 한 번에 기록한다(SQLite 는 쓰기 트랜잭션 중 다른 세션의 진행률 갱신을 막는다)
    info = {k: {kk: vv for kk, vv in v.items() if kk != "loo"} for k, v in fm["info"].items()}
    model = OptModel(campaign_id=c.id, version=ver, info=info, config_version=c.config_version,
                     run_ids=sorted({i for v in fm["info"].values() for i in v.get("run_ids", [])}),
                     kind="GP Matérn 5/2 + ARD (MAP)" + (" + 실행 가능 여부 모델" if fm["feas"] is not None else ""))
    db.add(model)
    db.flush()
    batch = max([r.batch for r in rows] + [1]) + 1  # 0 = 불러온 데이터, 1 = 초기 설계(생략해도 번호 유지)
    seq = max([r.seq for r in rows], default=0)
    created = []
    for i, cand in enumerate(res["candidates"]):
        seq += 1
        info_c = {k: cand[k] for k in ("predictions", "p_constraints", "p_feasible", "acq", "character", "nearest")}
        near = cand["nearest"].get("run_id")
        if near:
            nr = next((r for r in rows if r.id == near), None)
            info_c["nearest"]["seq"] = nr.seq if nr else None
        info_c.update(model_version=ver, rank=i + 1, acquisition=res["acquisition"])
        r = OptRun(campaign_id=c.id, seq=seq, batch=batch, source="bo", params_set=cand["params"], status="proposed", proposal_info=info_c)
        db.add(r)
        created.append(r)
    # 기준점 재측정(drift 추적)
    ref_every = c.config["budget"].get("reference_every") or 0
    rp = (c.design or {}).get("replicate_point")
    if ref_every and rp:
        done = sorted([r for r in rows if r.status == "completed"], key=lambda r: r.completed_at or r.created_at)
        last_ref = max([i for i, r in enumerate(done) if r.source == "reference"], default=-1)
        if len(done) - 1 - last_ref >= ref_every:
            seq += 1
            db.add(OptRun(campaign_id=c.id, seq=seq, batch=batch, source="reference", params_set=dict(rp), status="proposed",
                          notes=f"기준점 재측정({ref_every}회마다, drift 추적)"))
    db.flush()
    sug = OptSuggestion(campaign_id=c.id, model_id=model.id, batch=batch, acquisition=res["acquisition"],
                        candidates=[{**cand, "run_id": r.id} for cand, r in zip(res["candidates"], created)],
                        info={"explore": res["explore"], "explore_reasons": res["explore_reasons"],
                              "cost_aware": res["cost_aware"], "high_cost_changes_left": res["high_cost_changes_left"],
                              "skipped": fm["skipped"]})
    db.add(sug)
    c.status = "running" if c.status in ("initial", "setup") else c.status
    db.commit()
    return {"suggestion_id": sug.id, "created": len(created), "batch": batch, "model_version": ver}


# ---------------- 분석 ----------------
def analyze(db, c: OptCampaign) -> dict:
    space = space_of(c)
    rows = runs_of(db, c)
    eng = _engine_runs(rows)
    rounds = {}
    for r in sorted([r for r in rows if r.status == "completed"], key=lambda r: (r.completed_at or r.created_at, r.seq)):
        rounds.setdefault(r.batch, []).append(r.id)
    fm = acquire.fit_models(space, c.config, eng, seed=c.config_version)
    out = analysis.analyze(space, c.config, eng, fm=fm, rounds=[rounds[k] for k in sorted(rounds)])
    seq_of = {r.id: r.seq for r in rows}
    for item in out.get("convergence", []):
        item["seq"] = seq_of.get(item["run_id"])
    if out.get("best_measured"):
        out["best_measured"]["seq"] = seq_of.get(out["best_measured"]["run_id"])
    for p in out.get("pareto", []) or []:
        p["seq"] = seq_of.get(p["run_id"])
    for k, m in out["models"].items():
        if "loo" in m:
            ids = fm["info"][k]["run_ids"]
            m["loo"]["seq"] = [seq_of.get(i) for i in ids]
    out["drift"] = _drift(c, rows, out.get("noise", {}))
    out["summary"] = summary(db, c)
    return out


def _drift(c, rows, noise) -> dict | None:
    refs = sorted([r for r in rows if r.source in ("reference", "replicate") and r.status == "completed"],
                  key=lambda r: r.completed_at or r.created_at)
    objs = [o for o in c.config["outcomes"] if o["role"] == "objective"]
    if len(refs) < 3 or not objs:
        return None
    o = objs[0]
    vals = [acquire._num((r.outcomes or {}).get(o["name"])) for r in refs]
    pts = [(i, v) for i, v in enumerate(vals) if v is not None]
    if len(pts) < 3:
        return None
    x, y = np.array([p[0] for p in pts], float), np.array([p[1] for p in pts])
    slope = float(np.polyfit(x, y, 1)[0])
    nz = noise.get(o["name"]) or float(np.std(y)) or 1.0
    change = abs(slope) * (len(x) - 1)
    warn = change > 2 * nz
    return {"outcome": o["name"], "values": [{"seq": refs[i].seq, "value": v} for i, v in pts], "slope_per_measure": slope,
            "total_change": change, "warn": warn,
            "message": ("기준점 결과가 시간에 따라 추세를 보입니다. (1) 기준점 대비 비율로 보정, (2) 실험 순서·사용 시간을 입력에 추가, "
                        "(3) 장비·시료 교체 후 새 블록으로 시작 중 하나를 검토하세요.") if warn else "뚜렷한 drift 는 없습니다."}


# ---------------- 연구 노트 → 실험 ----------------
def _norm(s: str) -> str:
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def note_preview(db, c: OptCampaign, note: Note) -> dict:
    """노트의 구조화된 실험 조건·결과를 캠페인 변수·결과값에 짝짓는다(이름 비교, 단위 변환)."""
    st = note.structured or {}
    params, outs, unmatched, fixed_check = {}, {}, [], []
    fixed = {_norm(f["name"]): f for f in c.config.get("fixed", [])}
    targets = [("param", p) for p in c.config["parameters"]] + [("outcome", o) for o in c.config["outcomes"]]
    for kind, items in (("conditions", st.get("conditions", [])), ("results", st.get("results", []))):
        for it in items:
            name = it.get("name", "")
            if kind == "conditions" and _norm(name) in fixed:  # 고정 조건은 같은지만 확인
                f = fixed[_norm(name)]
                fixed_check.append({"name": f["name"], "note": it.get("value"), "campaign": f["value"], "same": importer._same(f["value"], it.get("value"))})
                continue
            hit = next((t for t in targets if _norm(t[1]["name"]) == _norm(name)), None) or \
                next((t for t in targets if _norm(name) and (_norm(name) in _norm(t[1]["name"]) or _norm(t[1]["name"]) in _norm(name))), None)
            if not hit:
                unmatched.append({"from": kind, **it})
                continue
            role, t = hit
            val = it.get("value")
            if not (role == "param" and t.get("type") == "categorical"):
                f = acquire._num(val)
                if f is None:
                    unmatched.append({"from": kind, **it, "why": "숫자가 아님"})
                    continue
                if it.get("unit") and t.get("unit") and it["unit"] != t["unit"]:
                    try:
                        f = importer.convert(f, it["unit"], t["unit"])
                    except ValueError:
                        unmatched.append({"from": kind, **it, "why": f"단위 {it['unit']} → {t['unit']} 변환 불가"})
                        continue
                val = round(f, 10)
            (params if role == "param" else outs)[t["name"]] = val
    missing = [p["name"] for p in c.config["parameters"] if p["name"] not in params]
    return {"note": {"id": note.id, "title": note.title, "date": str(note.note_date)}, "params": params, "outcomes": outs,
            "unmatched": unmatched, "missing_params": missing, "fixed_check": fixed_check}
