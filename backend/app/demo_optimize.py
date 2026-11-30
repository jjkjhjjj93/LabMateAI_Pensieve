"""데모: 실험 최적화 캠페인 두 개(가상의 실험계와 가상의 결과값).

A. 초기 조건이 없을 때 — ‘새로 시작’: 설정 → LHS 초기 설계 → 일부 결과 입력(나머지는 진행 중)
B. 초기 조건이 있을 때 — ‘이전 데이터 불러오기’: 연구 노트에 첨부된 이전 실험 CSV(K 단위)를 열 매핑·단위 변환(K → °C)해
   불러온 뒤, 호환성 검사(범위 밖·고정 조건 다름은 제외) → 초기 설계 생략 → BO 2라운드 완료 + 1라운드 검토 대기
결과값은 매끄러운 가상 함수 + 작은 노이즈로 만든다(재현 가능하도록 시드 고정)."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import numpy as np

from .models import Note, OptCampaign, OptImport, OptRun
from .services import optimize as svc
from .services.bo import importer


class _Ctx:
    def update(self, **_):
        pass


# ---------------- A: 메탄올 합성 반응 조건(새로 시작) ----------------
CFG_A = {
    "campaign": "[데모] 메탄올 합성 반응 조건 최적화 (새로 시작)",
    "description": "이전 데이터 없이 LHS 초기 설계부터 시작한 예시입니다. 일부 초기 실험은 아직 진행 중입니다.",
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
    "budget": {"total_runs": 36, "initial_runs": "auto", "batch_size": 4, "max_high_cost_changes": 2, "replicates": 2, "reference_every": 8},
}


def truth_a(x: dict, rng) -> dict:
    T, P, r = float(x["반응 온도"]), float(x["압력"]), float(x["H2/CO2 비"])
    y = 6 + 20 * math.exp(-((T - 246) / 24) ** 2) + 5.5 * math.log(P) - 1.1 * (r - 3.6) ** 2 + (2.5 if x["촉매"] == "CZZ" else 0)
    co = 14 + 0.42 * (T - 200) - 1.8 * math.log(P)
    return {"메탄올 수율": round(max(0.5, y + rng.normal(0, 0.4)), 2), "CO 선택도": round(co + rng.normal(0, 0.8), 1),
            "탄소 수지": round(100 + rng.normal(0, 1.2), 1)}


# ---------------- B: Cu/ZnO 소성 조건(이전 데이터 이어서) ----------------
def truth_b(x: dict, rng) -> dict:
    Tc, t, cu, rate = float(x["소성 온도"]), float(x["소성 시간"]), float(x["Cu 함량"]), float(x["승온 속도"])
    bet = 52 + 30 * math.exp(-((Tc - 365) / 55) ** 2) - 0.9 * (t - 3.5) ** 2 + 0.35 * (cu - 30) - 0.006 * (cu - 30) ** 2 * 1.5 - 3.2 * math.log(rate)
    size = 5.2 + 0.018 * (Tc - 300) + 0.45 * t + 0.04 * (cu - 30) + 0.25 * math.log(rate)
    return {"BET 비표면적": round(bet + rng.normal(0, 0.8), 1), "Cu 결정 크기": round(size + rng.normal(0, 0.25), 2)}


def _prior_csv(rng) -> bytes:
    """이전 캠페인(다른 연구자가 정리한 표): 온도는 K 단위, 촉매 표기가 들쭉날쭉한 열도 섞여 있다."""
    rows = ["실험번호,소성 온도 (K),소성 시간 (h),Cu 함량 (wt%),승온 속도 (°C/min),분위기,BET 비표면적 (m2/g),Cu 결정 크기 (nm),비고"]
    pts = [(320, 2, 30, 2), (340, 4, 40, 5), (360, 3, 50, 1), (380, 6, 40, 2), (400, 2, 60, 8), (420, 5, 30, 3), (440, 3, 50, 5),
           (460, 7, 60, 1.5), (350, 6, 60, 10), (390, 3, 30, 1), (430, 2, 40, 2), (370, 5, 50, 4), (480, 4, 40, 6), (330, 3, 60, 3)]
    for i, (Tc, t, cu, rate) in enumerate(pts):
        y = truth_b({"소성 온도": Tc, "소성 시간": t, "Cu 함량": cu, "승온 속도": rate}, rng)
        rows.append(f"P-{i + 1:02d},{Tc + 273.15:.2f},{t},{cu},{rate},공기,{y['BET 비표면적']},{y['Cu 결정 크기']},")
    rows.append("P-15,833.15,4,40,3,공기,41.2,14.8,장비 상한 초과 조건(현재 범위 밖)")  # 560 °C → 범위 밖
    rows.append("P-16,653.15,4,40,3,N2,63.0,9.1,질소 분위기(고정 조건 다름)")
    rows.append("P-17,623.15,3,50,2,공기,,8.4,BET 측정 누락")
    return ("\n".join(rows) + "\n").encode("utf-8")


def seed(db, today: date, project_id: int, upload, notes_project_id: int | None = None) -> dict:
    rng = np.random.default_rng(20261130)
    now = datetime(today.year, today.month, today.day, 9, 0)

    # ---- A: 새로 시작 ----
    a = svc.create_campaign(db, CFG_A, is_demo=True, project_id=project_id)
    svc.initial_design(db, a, seed=7, preview=False)
    runs = svc.runs_of(db, a)
    for i, r in enumerate(runs):
        if i < len(runs) - 4:  # 마지막 4건은 아직 진행 중
            out = truth_a(r.params_set, rng)
            if i == 3:
                out["탄소 수지"] = 92.6  # 품질 표시 예시(observe 허용 범위 밖)
            r.outcomes, r.status = out, "completed"
            r.completed_at = now - timedelta(days=6, hours=-i * 3)
        elif i == len(runs) - 4:
            r.status = "running"
    a.status = "initial"
    db.commit()
    svc.refresh_flags(db, a)

    # ---- B: 이전 데이터 이어서 ----
    csv_bytes = _prior_csv(rng)
    note = Note(project_id=notes_project_id or project_id, title="소성 조건 선행 실험 정리 (이전 연구자 데이터)", note_date=today - timedelta(days=40),
                tags=["소성", "BET", "실험 최적화"],
                body_md="## 내용\n선배 연구자가 정리한 Cu/ZnO 소성 조건 실험 17건. 온도는 K 단위로 기록되어 있다.\n\n"
                        "- P-15: 장비 상한을 넘는 560 °C 조건\n- P-16: 질소 분위기(나머지는 공기)\n- P-17: BET 측정 누락\n\n"
                        "이 표를 ‘실험 최적화 → 이전 데이터 불러오기’로 가져와 BET 비표면적을 최대화하는 소성 조건을 찾는다.",
                structured={"conditions": [{"name": "분위기", "value": "공기", "unit": ""}], "results": []})
    db.add(note)
    db.commit()
    f = upload(db, today - timedelta(days=40), filename="소성조건_선행실험.csv", data=csv_bytes, project_id=note.project_id, note_id=note.id)
    header, rows = importer.read_file(f.filename, csv_bytes)
    mapping = importer.suggest_mapping(header, rows)
    for c in mapping:
        if c["name"] == "소성 온도":
            c["convert_to"] = "°C"
        if c["name"] == "분위기":
            c["role"] = "fixed"
        if c["name"] in ("실험번호", "비고"):
            c["role"] = "ignore"
        if c["name"] == "Cu 함량":
            c["type"] = "discrete"
        if c["name"] in ("BET 비표면적", "Cu 결정 크기"):
            c["role"] = "outcome"
    imp = OptImport(source_kind="file", filename=f.filename, file_id=f.id, header=header, rows=[[svc._jsonable(v) for v in r] for r in rows], mapping=mapping)
    db.add(imp)
    db.commit()
    cfg_b = {
        "campaign": "[데모] Cu/ZnO 촉매 소성 조건 최적화 (이전 데이터 이어서)",
        "description": "연구 노트에 첨부된 선행 실험 표(소성조건_선행실험.csv)를 불러와 이어서 최적화한 예시입니다.",
        "parameters": [
            {"name": "소성 온도", "type": "continuous", "bounds": [300, 500], "unit": "°C", "step": 5},
            {"name": "소성 시간", "type": "continuous", "bounds": [2, 8], "unit": "h", "step": 0.5},
            {"name": "Cu 함량", "type": "discrete", "values": [30, 40, 50, 60], "unit": "wt%"},
            {"name": "승온 속도", "type": "continuous", "bounds": [1, 10], "unit": "°C/min", "scale": "log"}],
        "fixed": [{"name": "분위기", "value": "공기", "unit": ""}],
        "outcomes": [
            {"name": "BET 비표면적", "role": "objective", "direction": "maximize", "unit": "m2/g", "transform": "log"},
            {"name": "Cu 결정 크기", "role": "constraint", "threshold": "<= 10", "unit": "nm"}],
        "budget": {"total_runs": 40, "initial_runs": "auto", "batch_size": 4, "replicates": 2},
    }
    b = svc.create_campaign(db, cfg_b, import_id=imp.id, is_demo=True, project_id=project_id)
    for r in svc.runs_of(db, b):
        r.completed_at = now - timedelta(days=30)
    b.status = "running"
    db.commit()
    for k in range(3):
        svc.run_suggest(db, _Ctx(), b.id)
        if k == 2:
            break  # 마지막 라운드는 검토 대기로 남긴다
        for r in svc.runs_of(db, b):
            if r.status == "proposed":
                r.outcomes, r.status = truth_b(r.params_set, rng), "completed"
                r.completed_at = now - timedelta(days=20 - 7 * k)
        db.commit()
    # 노트에서 보낼 수 있는 예시: 구조화된 조건·결과가 캠페인 B 변수와 이름이 같다
    n2 = Note(project_id=note.project_id, title="소성 조건 추가 실험 (420 °C, 3 h)", note_date=today - timedelta(days=2), tags=["소성", "BET"],
              body_md="공기 분위기에서 추가로 한 조건을 시험했다. 이 노트의 ‘실험 기록 필드’를 **실험 최적화로 보내기** 버튼으로 캠페인에 넣어 볼 수 있다.",
              structured={"conditions": [{"name": "소성 온도", "value": "693.15", "unit": "K"}, {"name": "소성 시간", "value": "3", "unit": "h"},
                                         {"name": "Cu 함량", "value": "40", "unit": "wt%"}, {"name": "승온 속도", "value": "2", "unit": "°C/min"},
                                         {"name": "분위기", "value": "공기", "unit": ""}],
                          "results": [{"name": "BET 비표면적", "value": "71.3", "unit": "m2/g"}, {"name": "Cu 결정 크기", "value": "8.6", "unit": "nm"}]})
    db.add(n2)
    db.commit()
    from .services import indexer

    for n in (note, n2):
        indexer.index_note(db, n)
    return {"campaigns": 2, "notes": [note.id, n2.id], "file_id": f.id}
