"""모듈 0: 이전 캠페인 데이터 불러오기.

외부 파일(CSV, Excel: 한 행 = 한 실험)을 읽어 열 역할(변수 / 고정 조건 / 결과값 / 무시)과 단위를 추천하고,
단위 변환·범주 표기 통일을 거쳐 설정 초안을 만든다. 설정이 확정되면 실험마다 호환성을 검사한다."""
from __future__ import annotations

import math
import re

from ..tables import load_table, to_num
from .space import Space, design_params

OUTCOME_HINT = re.compile(r"수율|전환율|선택도|선택성|효율|활성|수득|순도|결과|성능|yield|conversion|selectiv|efficien|activity|purity|"
                          r"\bsty\b|productiv|\btof\b|response|output|score|강도|저항|전도도|용량|수명|loss|손실|balance|수지|"
                          r"비표면적|표면적|surface area|\bbet\b|결정\s*크기|crystallite", re.I)
UNIT_IN_HEADER = re.compile(r"^(.*?)[\s_]*[\(\[]\s*([^\)\]]+?)\s*[\)\]]\s*$")

# (단위 → 기준 단위, 배율, 오프셋): 기준값 = 값 × 배율 + 오프셋
UNITS = {
    "°C": ("°C", 1, 0), "℃": ("°C", 1, 0), "C": ("°C", 1, 0), "degC": ("°C", 1, 0), "K": ("°C", 1, -273.15),
    "°F": ("°C", 5 / 9, -32 * 5 / 9),
    "bar": ("bar", 1, 0), "MPa": ("bar", 10, 0), "kPa": ("bar", 0.01, 0), "Pa": ("bar", 1e-5, 0), "atm": ("bar", 1.01325, 0),
    "psi": ("bar", 0.0689476, 0),
    "h": ("h", 1, 0), "hr": ("h", 1, 0), "min": ("h", 1 / 60, 0), "s": ("h", 1 / 3600, 0),
    "%": ("%", 1, 0), "-": ("%", 100, 0), "fraction": ("%", 100, 0),
    "g": ("g", 1, 0), "mg": ("g", 1e-3, 0), "kg": ("g", 1e3, 0),
    "mL": ("mL", 1, 0), "L": ("mL", 1e3, 0),
}


def convert(value: float, src: str, dst: str) -> float:
    """같은 종류의 단위끼리 변환(예: K → °C, MPa → bar). 변환할 수 없으면 ValueError."""
    if not src or not dst or src == dst:
        return value
    a, b = UNITS.get(src), UNITS.get(dst)
    if not a or not b or a[0] != b[0]:
        raise ValueError(f"{src} → {dst} 변환을 지원하지 않습니다.")
    base = value * a[1] + a[2]
    return (base - b[2]) / b[1]


def unit_options(unit: str) -> list[str]:
    u = UNITS.get(unit)
    return [k for k, v in UNITS.items() if u and v[0] == u[0] and k not in ("C", "degC", "hr", "℃")] if u else []


def _clean_cat(v) -> str:
    return re.sub(r"\s+", " ", str(v)).strip()


def suggest_mapping(header: list[str], rows: list[list]) -> list[dict]:
    """열마다 역할·종류·단위를 추천한다."""
    cols = []
    for i, h in enumerate(header):
        raw = str(h or f"col{i + 1}").strip()
        m = UNIT_IN_HEADER.match(raw)
        name, unit = (m.group(1).strip(), m.group(2).strip()) if m else (raw, "")
        vals = [r[i] for r in rows if i < len(r) and r[i] not in (None, "")]
        nums = [to_num(v) for v in vals]
        numeric = bool(vals) and sum(x is not None for x in nums) >= 0.8 * len(vals)
        uniq = sorted({_clean_cat(v).lower() for v in vals})
        nu = len(uniq)
        if not vals:
            role, typ = "ignore", "continuous"
        elif nu == 1:
            role, typ = "fixed", "continuous" if numeric else "categorical"
        elif re.search(r"^(no|번호|id|run|순번|실험\s*번호|sample|날짜|date|메모|비고|note)", name, re.I):
            role, typ = "ignore", "continuous"
        elif numeric and OUTCOME_HINT.search(name):
            role, typ = "outcome", "continuous"
        elif numeric:
            role = "param"
            typ = "discrete" if nu <= 4 and len(vals) >= 2 * nu else "continuous"
            if typ == "continuous" and all(float(x).is_integer() for x in nums if x is not None) and nu <= 12:
                typ = "integer" if nu > 4 else "discrete"
        else:
            role, typ = ("param", "categorical") if nu <= max(8, len(vals) // 2) else ("ignore", "categorical")
        issues = [j + 2 for j, r in enumerate(rows) if role in ("param", "outcome") and numeric
                  and (i >= len(r) or r[i] in (None, "") or to_num(r[i]) is None)]
        cols.append({"index": i, "column": raw, "name": name, "unit": unit, "role": role, "type": typ, "numeric": numeric,
                     "n_unique": nu, "sample": [str(v) for v in vals[:5]], "issue_rows": issues[:50],
                     "convert_to": "", "unit_options": unit_options(unit), "synonyms": {}})
    return cols


def apply_mapping(header: list[str], rows: list[list], mapping: list[dict]) -> list[dict]:
    """행 → {row, params, fixed, outcomes, issues}. 단위 변환과 범주 표기 통일을 적용한다."""
    recs = []
    for j, r in enumerate(rows):
        rec = {"row": j + 2, "params": {}, "fixed": {}, "outcomes": {}, "issues": []}
        for c in mapping:
            if c["role"] == "ignore":
                continue
            i = c["index"]
            v = r[i] if i < len(r) else None
            if v in (None, ""):
                if c["role"] in ("param", "outcome"):
                    rec["issues"].append(f"‘{c['name']}’ 빈 칸")
                continue
            if c["type"] == "categorical" and c["role"] != "outcome":
                s = _clean_cat(v)
                syn = {k.lower(): val for k, val in (c.get("synonyms") or {}).items()}
                s = syn.get(s.lower(), s)
                canon = {x.lower(): x for x in (c.get("values") or [])}
                val = canon.get(s.lower(), s)
            else:
                x = to_num(v)
                if x is None:
                    rec["issues"].append(f"‘{c['name']}’ 숫자가 아님: {v}")
                    continue
                if c.get("convert_to") and c.get("unit"):
                    try:
                        x = round(convert(x, c["unit"], c["convert_to"]), 10)
                    except ValueError as e:
                        rec["issues"].append(str(e))
                val = x
            bucket = {"param": "params", "fixed": "fixed", "outcome": "outcomes"}[c["role"]]
            rec[bucket][c["name"]] = val
        recs.append(rec)
    return recs


def draft_config(mapping: list[dict], recs: list[dict], name: str = "") -> dict:
    """매핑 결과로 모듈 1 설정 초안을 채운다(범위 = 최솟값–최댓값, 고유값이 적으면 이산·범주)."""
    params, fixed, outs, review = [], [], [], []
    for c in mapping:
        unit = c.get("convert_to") or c.get("unit") or ""
        vals = [r[{"param": "params", "fixed": "fixed", "outcome": "outcomes"}[c["role"]]].get(c["name"])
                for r in recs if c["role"] != "ignore"]
        vals = [v for v in vals if v is not None]
        if c["role"] == "param":
            if c["type"] == "categorical":
                params.append({"name": c["name"], "type": "categorical", "values": sorted({str(v) for v in vals}), "unit": unit})
            elif c["type"] == "discrete":
                params.append({"name": c["name"], "type": "discrete", "values": sorted({float(v) for v in vals}), "unit": unit})
            else:
                lo, hi = (min(vals), max(vals)) if vals else (0, 1)
                if lo == hi:  # 값이 하나뿐이면 그 값을 가운데로 둔 임시 범위(사용자가 확인)
                    lo, hi = _around(lo)
                    review.append(f"변수 ‘{c['name']}’: 데이터에 값이 하나({vals[0] if vals else '없음'})뿐이라 임시 범위 {lo:g}–{hi:g}{(' ' + unit) if unit else ''}을(를) 넣었습니다. 탐색할 범위로 고쳐 주세요.")
                elif len(set(vals)) < 3:
                    review.append(f"변수 ‘{c['name']}’: 범위 {lo:g}–{hi:g}은(는) 데이터 값으로 정했습니다. 더 넓게 탐색하려면 넓혀 주세요.")
                params.append({"name": c["name"], "type": c["type"] if c["type"] in ("continuous", "integer") else "continuous",
                               "bounds": [lo, hi], "unit": unit})
        elif c["role"] == "fixed":
            fixed.append({"name": c["name"], "value": vals[0] if vals else "", "unit": unit})
        elif c["role"] == "outcome":
            outs.append({"name": c["name"], "role": "objective" if not outs else "observe", "direction": "maximize", "unit": unit})
    if not outs:
        review.append("결과값이 없습니다. ‘3. 결과값’에 최적화할 결과(예: 수율)의 이름과 방향을 입력하세요.")
    else:
        review.append(f"결과값 ‘{outs[0]['name']}’을(를) 최대화 목표로 두었습니다. 방향(최대화·최소화)과 다른 결과값의 역할(목표·제약·관찰)을 확인하세요.")
    review.append("예산(전체 실험 횟수·배치 크기)은 기본값입니다. 실제 계획에 맞게 고치세요.")
    return {"campaign": name, "parameters": params, "fixed": fixed, "outcomes": outs, "parameter_constraints": [],
            "budget": {"total_runs": max(24, len(recs) + 16), "initial_runs": "auto", "batch_size": 4, "replicates": 2},
            "review": review}


def _nice(v: float) -> float:
    if v == 0:
        return 0.0
    mag = 10 ** math.floor(math.log10(abs(v)))
    return round(v / mag * 2) / 2 * mag


def _around(v: float) -> tuple[float, float]:
    """값 하나를 가운데로 둔 임시 범위: 양수는 0.5배–1.5배, 0 이면 0–1, 음수는 1.5배–0.5배."""
    if v > 0:
        return _nice(v * 0.5), _nice(v * 1.5)
    if v < 0:
        return _nice(v * 1.5), _nice(v * 0.5)
    return 0.0, 1.0


NOTE_COL = "__note_id"


def notes_table(notes: list) -> tuple[list[str], list[list], dict]:
    """연구 노트들의 ‘실험 기록 필드’(조건·결과)를 표(한 노트 = 한 실험)로 만든다.
    같은 이름의 필드는 한 열로 모으고, 단위가 다르면 가장 많이 쓴 단위로 변환한다. 숨은 열에 노트 id 를 둔다."""
    cols: dict = {}  # 이름 → {section, units: [단위…]}
    for n in notes:
        st = n.structured or {}
        for section in ("conditions", "results"):
            for it in st.get(section, []):
                name = str(it.get("name") or "").strip()
                if not name:
                    continue
                c = cols.setdefault(name, {"section": section, "units": []})
                c["units"].append(str(it.get("unit") or "").strip())
    for c in cols.values():
        us = [u for u in c["units"] if u]
        c["unit"] = max(set(us), key=us.count) if us else ""
    names = list(cols)
    header = [f"{n} ({cols[n]['unit']})" if cols[n]["unit"] else n for n in names] + [NOTE_COL]
    rows, problems = [], []
    for n in notes:
        st = n.structured or {}
        vals = {}
        for section in ("conditions", "results"):
            for it in st.get(section, []):
                name = str(it.get("name") or "").strip()
                if not name:
                    continue
                v, u = it.get("value"), str(it.get("unit") or "").strip()
                x = to_num(v)
                if x is not None and u and cols[name]["unit"] and u != cols[name]["unit"]:
                    try:
                        x = round(convert(x, u, cols[name]["unit"]), 10)
                    except ValueError:
                        problems.append(f"노트 ‘{n.title}’의 ‘{name}’ 단위 {u}를 {cols[name]['unit']}(으)로 바꿀 수 없어 비워 두었습니다.")
                        x, v = None, None
                vals[name] = x if x is not None else (v if v not in (None, "") else None)
        rows.append([vals.get(nm) for nm in names] + [n.id])
    return header, rows, {"sections": {nm: cols[nm]["section"] for nm in names}, "problems": problems}


def suggest_mapping_notes(header: list[str], rows: list[list], sections: dict) -> list[dict]:
    """노트 필드: ‘실험 조건’은 변수(값이 모두 같은 글자 값이면 고정 조건), ‘결과 수치’는 결과값으로 나눈다."""
    out = suggest_mapping(header, rows)
    for c in out:
        if c["column"] == NOTE_COL:
            c.update(role="ignore", hidden=True, section="")
            continue
        sec = sections.get(c["name"], "conditions")
        c["section"] = sec
        if sec == "results":
            c["role"], c["type"] = ("outcome", "continuous") if c["numeric"] else ("ignore", "categorical")
        elif c["numeric"]:  # 노트 몇 개만으로는 수준을 알 수 없으므로 연속 변수로 두고 사용자가 바꾼다
            c["role"], c["type"] = "param", "continuous"
        else:
            c["role"], c["type"] = ("param", "categorical") if c["n_unique"] >= 2 else ("fixed", "categorical")
        c["issue_rows"] = []
    return out


def compatibility(space: Space, cfg: dict, recs: list[dict], include_fixed_mismatch: bool = False,
                  allow_no_result: bool = False) -> list[dict]:
    """설정 확정 후 실험마다 호환성 검사: 포함 / 제외와 사유."""
    out = []
    fixed = {f["name"]: f for f in cfg.get("fixed", [])}
    objs = [o["name"] for o in cfg["outcomes"] if o["role"] == "objective"]
    seen: dict = {}
    for rec in recs:
        reasons, status = [], "include"
        for k, v in rec.get("fixed", {}).items():
            if k in fixed and not _same(fixed[k]["value"], v):
                reasons.append(f"고정 조건 ‘{k}’ 다름({v} ≠ {fixed[k]['value']})")
                if not include_fixed_mismatch:
                    status = "exclude"
        x = {p["name"]: rec["params"].get(p["name"]) for p in design_params(cfg)}
        missing = [p["name"] for p in design_params(cfg) if x.get(p["name"]) in (None, "") and space.is_active(p, x)]
        if missing:
            reasons.append(f"변수 값 없음({', '.join(missing)}) → 학습에서 제외, 기록은 보관")
            status = "out_of_bounds" if status == "include" else status
        elif not space.in_bounds(x):
            reasons.append("변수가 현재 범위 밖(학습에서 제외, 기록은 보관)")
            status = "out_of_bounds" if status == "include" else status
        if not any(rec["outcomes"].get(n) is not None for n in objs):
            if allow_no_result:  # 연구 노트: 결과가 아직 없는 실험은 ‘진행할 실험’으로 넣는다
                if status == "include":
                    reasons.append("목표 결과값 없음 → 진행할 실험(승인)으로 추가")
            else:
                reasons.append("목표 결과값 없음")
                status = "exclude"
        flags = quality_flags(cfg, rec["outcomes"])
        if flags:
            reasons += flags
            if status == "include":
                status = "flagged"
        key = tuple(sorted((k, str(v)) for k, v in x.items()))
        if key in seen:
            reasons.append(f"중복 조건(행 {seen[key]}과 같음) → 반복 실험으로 처리")
        else:
            seen[key] = rec["row"]
        out.append({"row": rec["row"], "status": status, "reasons": reasons, "issues": rec.get("issues", [])})
    return out


def _same(a, b) -> bool:
    """고정 조건 값 비교: 둘 다 숫자면 수치로, 아니면 대소문자·공백을 무시한 글자로."""
    na, nb = to_num(a), to_num(b)
    if na is not None and nb is not None:
        return abs(na - nb) <= 1e-9 * max(1.0, abs(na))
    return _clean_cat(a).lower() == _clean_cat(b).lower()


def quality_flags(cfg: dict, outcomes: dict) -> list[str]:
    """모듈 4.3: 결과값이 bounds(물리적 범위·observe 허용 범위)를 벗어나면 표시."""
    flags = []
    for o in cfg["outcomes"]:
        v = to_num((outcomes or {}).get(o["name"]))
        if v is None or not o.get("bounds"):
            continue
        lo, hi = o["bounds"]
        if not (lo <= v <= hi):
            flags.append(f"‘{o['name']}’={v:g}이(가) 허용 범위 [{lo:g}, {hi:g}] 밖" + (" (observe)" if o["role"] == "observe" else ""))
    return flags


def read_file(filename: str, data: bytes) -> tuple[list[str], list[list]]:
    if not filename.lower().endswith((".csv", ".tsv", ".txt", ".xlsx", ".xlsm")):
        raise ValueError("CSV 또는 Excel(.xlsx) 파일만 불러올 수 있습니다.")
    header, rows = load_table(filename, data)
    if not header or not rows:
        raise ValueError("표에서 데이터를 찾지 못했습니다. 첫 행이 열 이름, 그 아래가 실험 한 건씩인지 확인하세요.")
    return header, rows
