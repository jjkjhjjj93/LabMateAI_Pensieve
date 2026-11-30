"""실험 최적화(LHS + BO): 설정 검증 → 초기 설계 → 결과 입력 → 제안 → 검토 → 분석, 이전 데이터 불러오기, 노트 연결."""
import io
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.services.bo import design, importer
from app.services.bo.acquire import suggest
from app.services.bo.space import ConfigError, Space, initial_count, parse_linear, validate

API = "/api/v1/optimize"

CFG = {
    "campaign": "테스트 캠페인",
    "parameters": [
        {"name": "T", "type": "continuous", "bounds": [200, 280], "unit": "°C", "step": 1},
        {"name": "P", "type": "continuous", "bounds": [1, 8], "unit": "MPa", "scale": "log"},
        {"name": "촉매", "type": "categorical", "values": ["CZA", "CZZ"]}],
    "fixed": [{"name": "GHSV", "value": 6000, "unit": "h-1"}],
    "outcomes": [
        {"name": "수율", "role": "objective", "direction": "maximize", "unit": "%", "bounds": [0, 100]},
        {"name": "CO", "role": "constraint", "threshold": "<= 30"},
        {"name": "탄소수지", "role": "observe", "bounds": [95, 105]}],
    "budget": {"total_runs": 30, "batch_size": 3, "replicates": 2, "reference_every": 6},
}


def truth(x):
    b = 6 if x["촉매"] == "CZZ" else 0
    y = 60 - 0.02 * (float(x["T"]) - 245) ** 2 - 30 * (math.log(float(x["P"])) - math.log(5)) ** 2 + b
    return {"수율": round(y, 3), "CO": round(10 + 0.5 * (float(x["T"]) - 200), 3), "탄소수지": 100}


@pytest.fixture()
def client(db):
    from app.main import app

    with TestClient(app) as c:
        yield c


# ---------------- 엔진 단위 ----------------
def test_validation_rules():
    v = validate(CFG)
    assert not v["errors"] and v["info"]["d"] == 3 and v["info"]["dim"] == 4
    assert v["info"]["n_init"] == 9  # max(2(3+1), 6) = 8 → 배치 3의 배수로 올림
    bad = {**CFG, "parameters": [{"name": "T", "type": "continuous", "bounds": [5, 1]},
                                 {"name": "P", "type": "continuous", "bounds": [0, 8], "scale": "log"},
                                 {"name": "c", "type": "categorical", "values": ["A"]}, {"name": "T", "type": "integer", "bounds": [0, 3]}],
           "outcomes": [{"name": "y", "role": "observe"}], "budget": {"total_runs": 5, "batch_size": 4}}
    e = " ".join(validate(bad)["errors"])
    for frag in ("중복", "하한", "log 스케일", "2개 이상", "objective"):
        assert frag in e, frag
    small = validate({**CFG, "budget": {"total_runs": 10, "batch_size": 3, "initial_runs": 9}})
    assert any("초기 실험 수" in x for x in small["errors"]) and any("예산이 변수 수" in x for x in small["warnings"])
    empty = validate({**CFG, "parameter_constraints": ["T >= 300"]})
    assert any("실행 가능 영역이 비어" in x for x in empty["errors"])
    multi = validate({**CFG, "outcomes": [{"name": "a", "role": "objective"}, {"name": "b", "role": "objective", "direction": "minimize"}]})
    assert any("reference_point" in w for w in multi["warnings"])


def test_linear_constraint_parser():
    c = parse_linear("x1 + 2*x2 <= 100 - x3", ["x1", "x2", "x3"])
    assert c == {"coef": {"x1": 1.0, "x2": 2.0, "x3": 1.0}, "op": "<=", "rhs": 100.0, "text": "x1 + 2*x2 <= 100 - x3"}
    assert parse_linear("구리 + 아연 == 100", ["구리", "아연"])["op"] == "=="
    with pytest.raises(ConfigError):
        parse_linear("x1 + y <= 3", ["x1"])


def test_initial_design_methods_quality_and_blocks():
    v = validate(CFG)
    sp = Space(v["config"])
    plan = design.plan_initial(sp, v["config"], seed=3)
    pts = plan["points"]
    assert len(pts) == 9 + 2 and sum(p["source"] == "replicate" for p in pts) == 2
    assert "sliced LHS" in plan["method"] and plan["quality"]["min_distance"] > 0
    cats = [p["params"]["촉매"] for p in pts if p["source"] == "initial"]
    assert abs(cats.count("CZA") - cats.count("CZZ")) <= 1  # 범주 균형
    assert all(float(p["params"]["T"]).is_integer() for p in pts)  # step 반올림
    again = design.plan_initial(sp, v["config"], seed=3)
    assert [p["params"] for p in again["points"]] == [p["params"] for p in pts]  # 시드 재현
    # 바꾸기 어려운 변수: split-plot + 같은 수준끼리 블록
    hc = {**CFG, "parameters": CFG["parameters"][:2] + [{"name": "촉매", "type": "categorical", "values": ["A", "B", "C", "D"], "change_cost": "high"}]}
    v2 = validate(hc)
    p2 = design.plan_initial(Space(v2["config"]), v2["config"], seed=1)
    seq = [p["params"]["촉매"] for p in p2["points"]]
    assert "split-plot" in p2["method"] and len(set(seq)) <= 3
    assert sum(1 for a, b in zip(seq, seq[1:]) if a != b) == len(set(seq)) - 1  # 블록으로 묶임
    # 제약: 후보 생성 → 거름
    v3 = validate({**CFG, "parameter_constraints": ["T + 10*P <= 300"]})
    p3 = design.plan_initial(Space(v3["config"]), v3["config"], seed=2)
    assert "제약" in p3["method"] and all(Space(v3["config"]).feasible(p["params"]) for p in p3["points"])


def test_bo_finds_constrained_optimum_and_cost_aware():
    v = validate(CFG)
    cfg, sp = v["config"], Space(v["config"])
    rng = np.random.default_rng(0)
    runs = []
    for it in design.plan_initial(sp, cfg, seed=0)["points"]:
        runs.append({"id": len(runs) + 1, "status": "completed", "params_set": it["params"], "source": it["source"],
                     "outcomes": {k: v + (rng.normal(0, 0.3) if k == "수율" else 0) for k, v in truth(it["params"]).items()}})
    for rd in range(4):
        res = suggest(sp, cfg, runs, 3, seed=rd)
        assert len(res["candidates"]) == 3 and "제약 만족 확률" in res["acquisition"]
        for c in res["candidates"]:
            assert sp.feasible(c["params"]) and set(c["predictions"]) == {"수율", "CO"} and c["character"] in ("활용", "탐색")
            runs.append({"id": len(runs) + 1, "status": "completed", "params_set": c["params"], "source": "bo", "outcomes": truth(c["params"])})
    best = max(r["outcomes"]["수율"] for r in runs if r["outcomes"]["CO"] <= 30)
    assert best > truth({"T": 240, "P": 5, "촉매": "CZZ"})["수율"] - 2  # 제약 경계(T=240) 근처의 최적점
    # 진행 중 실험(pending)과 겹치지 않는다
    pend = [{**runs[-1], "id": 999, "status": "approved"}]
    res = suggest(sp, cfg, runs + pend, 2, seed=9)
    z = [sp.encode(c["params"]) for c in res["candidates"]]
    assert all(sp.distance(a, sp.encode(pend[0]["params_set"])) >= 0.01 for a in z)


# ---------------- API: 초기 조건이 없을 때(새로 시작) ----------------
def _complete_all(client, cid, status_set=("approved",)):
    camp = client.get(f"{API}/campaigns/{cid}").json()
    for r in camp["runs"]:
        if r["status"] in status_set:
            res = client.patch(f"{API}/runs/{r['id']}", json={"outcomes": truth(r["params_set"])})
            assert res.status_code == 200 and res.json()["status"] == "completed", res.text


def test_new_campaign_full_loop(client, db):
    assert client.post(f"{API}/validate", json={"text": "campaign: x\nparameters: [}"}).status_code == 400
    v = client.post(f"{API}/validate", json={"config": CFG}).json()
    assert v["errors"] == []
    c = client.post(f"{API}/campaigns", json={"config": CFG}).json()
    cid = c["id"]
    assert c["status"] == "initial" and client.get(f"{API}/latest").json()["campaign"]["id"] == cid
    prev = client.post(f"{API}/campaigns/{cid}/initial-design", json={"preview": True, "seed": 5}).json()
    assert len(prev["points"]) == 11 and client.get(f"{API}/campaigns/{cid}").json()["runs"] == []
    client.post(f"{API}/campaigns/{cid}/initial-design", json={"preview": False, "seed": 5})
    assert client.post(f"{API}/campaigns/{cid}/initial-design", json={"preview": False}).status_code == 400  # 중복 방지
    # 실험 시트 내려받기 → 결과를 채워 올리기
    sheet = client.get(f"{API}/campaigns/{cid}/export", params={"fmt": "csv", "sheet": True}).content.decode("utf-8-sig")
    lines = sheet.strip().splitlines()
    head = lines[0].split(",")
    assert head[:4] == ["run", "batch", "source", "status"] and "수율 (%)" in head and len(lines) == 12
    filled = [lines[0]]
    tcol, pcol, ccol = head.index("T (°C)"), head.index("P (MPa)"), head.index("촉매")
    for ln in lines[1:5]:
        cells = ln.split(",")
        y = truth({"T": cells[tcol], "P": cells[pcol], "촉매": cells[ccol]})
        cells[head.index("수율 (%)")] = str(y["수율"])
        cells[head.index("CO")] = str(y["CO"])
        filled.append(",".join(cells))
    up = client.post(f"{API}/campaigns/{cid}/results-upload", files={"file": ("sheet.csv", "\n".join(filled).encode(), "text/csv")}).json()
    assert up["updated"] == 4
    _complete_all(client, cid)
    camp = client.get(f"{API}/campaigns/{cid}").json()
    assert camp["completed"] == 11 and camp["status"] == "running" and camp["best"]["outcome"] == "수율"
    # 제안
    job = client.post(f"{API}/campaigns/{cid}/suggest", json={}).json()
    assert client.get(f"/api/v1/jobs/{job['job_id']}").json()["status"] == "done"
    camp = client.get(f"{API}/campaigns/{cid}").json()
    props = [r for r in camp["runs"] if r["status"] == "proposed" and r["source"] == "bo"]
    assert any(r["source"] == "reference" and r["status"] == "proposed" for r in camp["runs"])  # 기준점 재측정(6회마다)
    assert len(props) == 3 and all(r["source"] == "bo" and "predictions" in r["proposal_info"] for r in props)
    assert camp["model"]["version"] == 1 and "LogEI" in camp["latest_suggestion"]["acquisition"]
    # 검토: 승인 / 수정 후 승인 / 거절(주변 금지)
    a, b, rj = props
    assert client.patch(f"{API}/runs/{a['id']}", json={"status": "approved"}).json()["status"] == "approved"
    mod = client.patch(f"{API}/runs/{b['id']}", json={"params_set": {"T": 230}, "status": "approved"}).json()
    assert mod["source"] == "manual" and mod["original_params"]["T"] == b["params_set"]["T"] and mod["params_set"]["T"] == 230
    assert client.patch(f"{API}/runs/{rj['id']}", json={"status": "rejected"}).status_code == 400  # 사유 필수
    r = client.patch(f"{API}/runs/{rj['id']}", json={"status": "rejected", "reason": "장비 한계", "forbid_nearby": True}).json()
    camp = client.get(f"{API}/campaigns/{cid}").json()
    assert r["status"] == "rejected" and camp["config_version"] == 2 and camp["config"]["forbidden"]
    # 실패: 장비 오류면 같은 조건이 다시 제안 대기열에
    client.patch(f"{API}/runs/{a['id']}", json={"status": "running"})
    client.patch(f"{API}/runs/{a['id']}", json={"status": "failed", "failure_kind": "equipment", "reason": "MFC 고장"})
    camp = client.get(f"{API}/campaigns/{cid}").json()
    re_q = [x for x in camp["runs"] if x["status"] == "proposed" and x["params_set"] == a["params_set"]]
    assert len(re_q) == 1 and "재실험" in re_q[0]["notes"]
    # 완료 → 제외(사유) → 되돌리기
    done = next(x for x in camp["runs"] if x["status"] == "completed")
    assert client.patch(f"{API}/runs/{done['id']}", json={"status": "excluded"}).status_code == 400
    assert client.patch(f"{API}/runs/{done['id']}", json={"status": "excluded", "reason": "시료 오염"}).json()["status"] == "excluded"
    assert client.patch(f"{API}/runs/{done['id']}", json={"status": "completed"}).json()["status"] == "completed"
    assert client.patch(f"{API}/runs/{done['id']}", json={"status": "proposed"}).status_code == 400  # 허용되지 않는 전이
    # 품질 표시: observe 허용 범위 밖, 실측 조건 이탈
    flag = client.patch(f"{API}/runs/{b['id']}", json={"outcomes": {**truth(mod["params_set"]), "탄소수지": 90},
                                                       "params_actual": {"T": 260}}).json()
    assert any("허용 범위" in f for f in flag["quality_flags"]) and any("실측" in f for f in flag["quality_flags"])
    client.post(f"{API}/campaigns/{cid}/suggest", json={"count": 2})
    camp = client.get(f"{API}/campaigns/{cid}").json()
    assert max(x["batch"] for x in camp["runs"]) == 3
    # 분석
    an = client.get(f"{API}/campaigns/{cid}/analysis").json()
    assert an["best_measured"]["value"] > 0 and an["convergence"][-1]["best"] >= an["convergence"][0]["value"]
    assert set(an["importance"]["수율"]) == {"T", "P", "촉매"} and an["partial_dependence"][0]["window"]
    assert an["contour"]["x"]["name"] in ("T", "P") and {c["name"] for c in an["stop"]["checks"]} >= {"예산 소진", "최적점 확신"}
    assert "r2" in an["models"]["수율"]["cv"] and len(an["models"]["수율"]["loo"]["seq"]) == an["models"]["수율"]["cv"]["n"]
    # 확인 실험
    bp = an["best_predicted"]["params"]
    client.post(f"{API}/campaigns/{cid}/runs", json={"runs": [{"params_set": bp, "outcomes": truth(bp), "source": "confirm"} for _ in range(3)]})
    conf = client.get(f"{API}/campaigns/{cid}/analysis").json()["confirmation"]
    assert conf and conf[0]["n"] == 3 and "inside" in conf[0]["results"]["수율"]
    # 내보내기
    x = client.get(f"{API}/campaigns/{cid}/export", params={"fmt": "xlsx"})
    assert x.status_code == 200 and x.content[:2] == b"PK"
    y = client.get(f"{API}/campaigns/{cid}/export", params={"fmt": "config"}).content.decode()
    assert "campaign: 테스트 캠페인" in y and "design_seed: 5" in y


# ---------------- API: 초기 조건이 있을 때(이전 데이터 불러오기) ----------------
def _prior_csv(n=14, kelvin=True):
    rng = np.random.default_rng(1)
    rows = ["No,반응 온도 (K),압력 (MPa),촉매,GHSV (h-1),메탄올 수율 (%),CO 선택도"]
    for i in range(n):
        T = 200 + 80 * (i + rng.random()) / n
        P = float(np.exp(np.log(1) + (np.log(8) - np.log(1)) * rng.random()))
        cat = [" cza", "CZZ ", "czz", "CZA"][i % 4]
        y = truth({"T": T, "P": P, "촉매": cat.strip().upper()})
        rows.append(f"{i + 1},{T + 273.15 if kelvin else T:.2f},{P:.3f},{cat},6000,{y['수율']},{y['CO']}")
    rows.append("99,999,2,CZA,6000,,20")  # 범위 밖 + 목표 없음
    rows.append("100,500,2,CZA,7000,40,20")  # 고정 조건 다름
    return "\n".join(rows).encode()


def test_import_mapping_unit_conversion_and_compatibility(client):
    imp = client.post(f"{API}/imports", files={"file": ("prior.csv", _prior_csv(), "text/csv")}).json()
    m = {c["name"]: c for c in imp["mapping"]}
    assert m["No"]["role"] == "ignore" and m["GHSV"]["role"] == "param" or m["GHSV"]["role"] in ("fixed", "param")
    assert m["반응 온도"]["unit"] == "K" and m["반응 온도"]["role"] == "param" and "°C" in m["반응 온도"]["unit_options"]
    assert m["메탄올 수율"]["role"] == "outcome" and m["CO 선택도"]["role"] == "outcome" and m["촉매"]["type"] == "categorical"
    mapping = [{**c, "convert_to": "°C"} if c["name"] == "반응 온도" else c for c in imp["mapping"]]
    mapping = [{**c, "role": "fixed"} if c["name"] == "GHSV" else c for c in mapping]
    mapping = [{**c, "values": ["CZA", "CZZ"]} if c["name"] == "촉매" else c for c in mapping]
    imp2 = client.put(f"{API}/imports/{imp['id']}", json={"mapping": mapping}).json()
    d = imp2["draft_config"]
    t = next(p for p in d["parameters"] if p["name"] == "반응 온도")
    assert t["unit"] == "°C" and 200 <= t["bounds"][0] < 210 and t["bounds"][1] > 700  # 이상한 행(999 K→726 °C) 포함 범위
    assert next(p for p in d["parameters"] if p["name"] == "촉매")["values"] == ["CZA", "CZZ"]  # 표기 통일
    assert any(r["row"] == 16 for r in imp2["row_issues"])  # 빈 칸 표시
    cfg = {**d, "campaign": "이어서 최적화",
           "parameters": [{**t, "bounds": [200, 280], "step": 1}, next(p for p in d["parameters"] if p["name"] == "압력"),
                          next(p for p in d["parameters"] if p["name"] == "촉매")],
           "fixed": [{"name": "GHSV", "value": 6000, "unit": "h-1"}],
           "outcomes": [{"name": "메탄올 수율", "role": "objective", "direction": "maximize", "unit": "%"},
                        {"name": "CO 선택도", "role": "constraint", "threshold": "<= 30"}],
           "budget": {"total_runs": 30, "batch_size": 4, "replicates": 2}}
    chk = client.post(f"{API}/imports/{imp['id']}/check", json={"config": cfg}).json()
    st = {r["row"]: r for r in chk["rows"]}
    assert st[16]["status"] == "exclude" and any("목표 결과값 없음" in x for x in st[16]["reasons"])
    assert st[17]["status"] == "exclude" and any("고정 조건" in x for x in st[17]["reasons"])
    assert chk["usable"] == 14 and chk["n_init"] == 8 and chk["coverage"] is not None
    c = client.post(f"{API}/campaigns", json={"config": cfg, "import_id": imp["id"]}).json()
    assert c["has_prior"] and c["counts"]["completed"] == 14
    plan = client.post(f"{API}/campaigns/{c['id']}/initial-design", json={"preview": True}).json()
    assert plan["existing"] == 14 and plan["needed"] == 0 and plan["skip_recommended"] in (True, False)
    # 초기 설계 없이 바로 제안
    job = client.post(f"{API}/campaigns/{c['id']}/suggest", json={}).json()
    assert client.get(f"/api/v1/jobs/{job['job_id']}").json()["status"] == "done"
    camp = client.get(f"{API}/campaigns/{c['id']}").json()
    assert sum(r["status"] == "proposed" for r in camp["runs"]) == 4 and not any(r["batch"] == 1 for r in camp["runs"])
    # 이 앱의 이전 캠페인에서 이어가기: 설정·실험 기록을 그대로
    imp3 = client.post(f"{API}/imports", data={"campaign_id": str(c["id"])}).json()
    assert imp3["source_kind"] == "campaign" and imp3["n_rows"] == 14 and imp3["draft_config"]["campaign"].endswith("(이어서)")
    c2 = client.post(f"{API}/campaigns", json={"config": imp3["draft_config"], "import_id": imp3["id"]}).json()
    assert c2["counts"]["completed"] == 14


def test_supplement_design_when_prior_is_small(client):
    imp = client.post(f"{API}/imports", files={"file": ("p.csv", _prior_csv(n=3, kelvin=False), "text/csv")}).json()
    mapping = [{**c, "role": "fixed"} if c["name"] == "GHSV" else c for c in imp["mapping"]]
    imp = client.put(f"{API}/imports/{imp['id']}", json={"mapping": mapping}).json()
    cfg = {"campaign": "보충", "parameters": [{"name": "반응 온도", "type": "continuous", "bounds": [200, 280]},
                                             {"name": "압력", "type": "continuous", "bounds": [1, 8]}],
           "fixed": [{"name": "GHSV", "value": 6000}],
           "outcomes": [{"name": "메탄올 수율", "role": "objective"}], "budget": {"total_runs": 24, "batch_size": 2, "replicates": 0}}
    c = client.post(f"{API}/campaigns", json={"config": cfg, "import_id": imp["id"]}).json()
    plan = client.post(f"{API}/campaigns/{c['id']}/initial-design", json={"preview": True, "seed": 1}).json()
    assert plan["existing"] == 3 and plan["needed"] == plan["n_init"] - 3 and "기존 점에서 먼 곳" in plan["method"]


def test_note_to_campaign(client, db):
    from datetime import date

    from app.models import Note

    n = Note(title="스크리닝 B 조건", note_date=date(2026, 11, 20),
             structured={"conditions": [{"name": "t", "value": "513.15", "unit": "K"}, {"name": "압력", "value": "3", "unit": "MPa"},
                                        {"name": "촉매", "value": "CZZ"}, {"name": "교반", "value": "300", "unit": "rpm"}],
                         "results": [{"name": "수율", "value": "58.2", "unit": "%"}]})
    db.add(n)
    db.commit()
    cfg = {**CFG, "parameters": [{**CFG["parameters"][0], "name": "t"}] + CFG["parameters"][1:]}
    c = client.post(f"{API}/campaigns", json={"config": cfg}).json()
    pv = client.get(f"{API}/campaigns/{c['id']}/note-preview", params={"note_id": n.id}).json()
    assert pv["params"] == {"t": 240.0, "P": 3.0, "촉매": "CZZ"} or pv["params"].get("t") == 240.0
    assert pv["outcomes"] == {"수율": 58.2} and any(u["name"] == "교반" for u in pv["unmatched"])
    pv["params"]["P"] = 3.0
    r = client.post(f"{API}/campaigns/{c['id']}/from-note", json={"note_id": n.id, "params": pv["params"], "outcomes": pv["outcomes"]}).json()
    assert r["status"] == "completed" and r["note_id"] == n.id and "스크리닝 B 조건" in r["notes"]


def test_fixed_condition_text_mismatch_is_excluded():
    v = validate({**CFG, "fixed": [{"name": "분위기", "value": "공기"}]})
    sp = Space(v["config"])
    recs = [{"row": 2, "params": {"T": 240, "P": 3, "촉매": "CZA"}, "fixed": {"분위기": "N2"}, "outcomes": {"수율": 50}},
            {"row": 3, "params": {"T": 250, "P": 3, "촉매": "CZA"}, "fixed": {"분위기": " 공기 "}, "outcomes": {"수율": 52}},
            {"row": 4, "params": {"T": 260, "P": 3, "촉매": "CZA"}, "fixed": {"GHSV": "6000.0"}, "outcomes": {"수율": 52}}]
    st = [r["status"] for r in importer.compatibility(sp, v["config"], recs)]
    assert st == ["exclude", "include", "include"]


def test_demo_campaigns(db):
    from datetime import date

    from app.demo import seed
    from app.models import OptCampaign
    from app.services import optimize as svc

    out = seed(db, today=date(2026, 11, 30))
    assert out["optimize"]["campaigns"] == 2
    a, b = db.query(OptCampaign).order_by(OptCampaign.id).all()
    sa, sb = svc.summary(db, a), svc.summary(db, b)
    assert not sa["has_prior"] and sa["counts"]["completed"] == 10 and sa["in_progress"] == 4  # 초기 조건 없음: 초기 설계 진행 중
    assert sb["has_prior"] and sb["counts"]["proposed"] == 4 and sb["rounds"] == 4               # 초기 조건 있음: BO 진행 중
    rows = svc.runs_of(db, b)
    assert sum(r.source == "imported" for r in rows) == 15 and not any(r.batch == 1 for r in rows)  # 초기 설계 생략
    assert any(r.status == "excluded" and "범위 밖" in r.reason for r in rows)
    assert not any(r.params_set.get("소성 온도") == 380.0 and r.outcomes.get("BET 비표면적") == 63.0 for r in rows)  # N2 행 제외
    an = svc.analyze(db, b)
    assert an["best_measured"]["value"] > 80 and an["importance"]["BET 비표면적"]
    flags = [f for r in svc.runs_of(db, a) for f in r.quality_flags]
    assert any("탄소 수지" in f for f in flags)
    assert seed(db, today=date(2026, 11, 30)) == {"skipped": True}  # 다시 실행해도 중복으로 넣지 않음


def test_demo_upgrade_adds_only_optimize(db):
    from datetime import date

    from app.demo import seed
    from app.models import Note, OptCampaign

    seed(db, today=date(2026, 11, 30))
    for c in db.query(OptCampaign).all():  # 이전 버전 데모 폴더 흉내: 캠페인이 없는 상태
        db.delete(c)
    db.commit()
    n_notes = db.query(Note).count()
    out = seed(db, today=date(2026, 11, 30))
    assert out["skipped"] and out["optimize"]["campaigns"] == 2 and db.query(OptCampaign).count() == 2
    assert db.query(Note).count() == n_notes + 2


def test_unit_convert_and_templates(client):
    assert importer.convert(300, "K", "°C") == pytest.approx(26.85) and importer.convert(3, "MPa", "bar") == 30
    with pytest.raises(ValueError):
        importer.convert(1, "K", "bar")
    for t in client.get(f"{API}/templates").json():
        assert validate(t["config"])["errors"] == [] or t["id"] == "blank"
    assert initial_count(validate(CFG)["config"], 3) == 9


def test_notes_to_new_campaign_from_blank(client, db):
    """템플릿 없이 연구 노트에서 시작: 조건 → 변수(글자 값 하나뿐이면 고정 조건), 결과 → 결과값, 단위 통일, 노트 연결."""
    from datetime import date

    from app.models import Note

    def note(title, conds, res):
        n = Note(title=title, note_date=date(2026, 11, 20),
                 structured={"conditions": [{"name": k, "value": v, "unit": u} for k, v, u in conds],
                             "results": [{"name": k, "value": v, "unit": u} for k, v, u in res]})
        db.add(n)
        db.commit()
        return n
    a = note("A", [("반응 온도", "513.15", "K"), ("압력", "3", "MPa"), ("촉매", "CZZ", ""), ("분위기", "공기", "")], [("수율", "55", "%")])
    b = note("B", [("반응 온도", "250", "°C"), ("압력", "4", "MPa"), ("촉매", "CZA", ""), ("분위기", "공기", "")], [("수율", "60", "%"), ("CO 선택도", "20", "%")])
    c = note("C", [("반응 온도", "260", "°C"), ("압력", "2", "MPa"), ("촉매", "CZA", ""), ("분위기", "공기", "")], [])
    plain = note("빈 노트", [], [])
    assert {x["id"] for x in client.get(f"{API}/note-candidates").json()} == {a.id, b.id, c.id}
    assert client.post(f"{API}/imports", data={"note_ids": str(plain.id)}).status_code == 400
    imp = client.post(f"{API}/imports", data={"note_ids": f"{a.id},{b.id},{c.id}"}).json()
    assert imp["source_kind"] == "notes" and [n["id"] for n in imp["notes"]] == [a.id, b.id, c.id]
    m = {x["name"]: x for x in imp["mapping"] if not x.get("hidden")}
    assert m["반응 온도"]["role"] == "param" and m["반응 온도"]["unit"] == "°C" and m["반응 온도"]["section"] == "conditions"
    assert m["촉매"]["role"] == "param" and m["촉매"]["type"] == "categorical" and m["분위기"]["role"] == "fixed"
    assert m["수율"]["role"] == "outcome" and m["CO 선택도"]["role"] == "outcome" and m["수율"]["section"] == "results"
    d = imp["draft_config"]
    t = next(p for p in d["parameters"] if p["name"] == "반응 온도")
    assert t["bounds"] == [240.0, 260.0] and d["outcomes"][0] == {"name": "수율", "role": "objective", "direction": "maximize", "unit": "%"}
    assert any("최대화 목표" in r for r in d["review"]) and d["fixed"][0]["value"] == "공기"
    cfg = {**d, "campaign": "노트에서 시작", "parameters": [{**t, "bounds": [200, 280]}, {"name": "압력", "type": "continuous", "bounds": [1, 8], "unit": "MPa"},
                                                          next(p for p in d["parameters"] if p["name"] == "촉매")]}
    chk = client.post(f"{API}/imports/{imp['id']}/check", json={"config": cfg}).json()
    assert [r["status"] for r in chk["rows"]] == ["include", "include", "include"] and chk["usable"] == 2
    camp = client.post(f"{API}/campaigns", json={"config": cfg, "import_id": imp["id"]}).json()
    runs = client.get(f"{API}/campaigns/{camp['id']}").json()["runs"]
    by = {r["note_id"]: r for r in runs}
    assert by[a.id]["status"] == "completed" and by[a.id]["params_set"]["반응 온도"] == 240.0 and "연구 노트 ‘A’" in by[a.id]["notes"]
    assert by[c.id]["status"] == "approved" and by[b.id]["outcomes"] == {"수율": 60.0, "CO 선택도": 20.0}
    # 노트 하나뿐: 값 하나를 가운데로 둔 임시 범위 + 확인 안내
    one = client.post(f"{API}/imports", data={"note_ids": str(c.id)}).json()
    p = next(x for x in one["draft_config"]["parameters"] if x["name"] == "압력")
    assert p["bounds"] == [1.0, 3.0] and any("값이 하나" in r for r in one["draft_config"]["review"])
    assert one["draft_config"]["outcomes"] == [] and any("결과값이 없습니다" in r for r in one["draft_config"]["review"])
