"""모듈 1·2: 설정 검증과 정규화된 탐색 공간.

모든 계산은 내부 공간 [0, 1]^D 에서 하고, 사용자에게는 항상 원래 단위로 보여준다.
- continuous(linear): (x − lo)/(hi − lo), continuous(log): log x 로 같은 방식
- integer: 연속으로 다루고 제안 시 반올림, step 이 있으면 그 단위로 반올림
- discrete(순서 있는 수치 수준): 값의 위치를 정규화, 후보는 허용 값만
- categorical: one-hot(각 수준이 한 차원)
변수 간 제약(선형 부등식·합 제약)과 금지 조합·조건부 변수는 Feasible 객체 하나로 묶어
초기 설계와 후보 제안이 함께 쓴다."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np

PARAM_TYPES = ("continuous", "integer", "discrete", "categorical")
OUTCOME_ROLES = ("objective", "constraint", "observe")
TRANSFORMS = ("none", "log", "logit")
DEFAULT_BUDGET = {"total_runs": 30, "initial_runs": "auto", "batch_size": 4, "max_high_cost_changes": 4,
                  "replicates": 2, "reference_every": 0, "new_level_ratio": 1.5, "stall_rounds": 3}


class ConfigError(ValueError):
    pass


# ---------------- 선형 식 파서 ----------------
_TOK = re.compile(r"\s*(<=|>=|==|=|<|>|\*|\+|-|\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|[A-Za-z_가-힣][\w가-힣.]*)")


def parse_linear(expr: str, names: list[str]) -> dict:
    """"x1 + 2*x2 <= 100" → {"coef": {x1: 1, x2: 2}, "op": "<=", "rhs": 100}. 양변 모두 선형식이면 된다."""
    s = expr.strip()
    toks, pos = [], 0
    while pos < len(s):
        m = _TOK.match(s, pos)
        if not m or m.end() == pos:
            raise ConfigError(f"제약식을 읽을 수 없습니다: ‘{expr}’ (위치 {pos + 1})")
        toks.append(m.group(1))
        pos = m.end()
    ops = [i for i, t in enumerate(toks) if t in ("<=", ">=", "==", "=", "<", ">")]
    if len(ops) != 1:
        raise ConfigError(f"제약식에는 비교 연산자(<=, >=, ==)가 하나 있어야 합니다: ‘{expr}’")
    op = {"<": "<=", ">": ">=", "=": "=="}.get(toks[ops[0]], toks[ops[0]])
    known = set(names)

    def side(ts: list[str]) -> tuple[dict, float]:
        coef: dict[str, float] = {}
        const, sign, i = 0.0, 1.0, 0
        if not ts:
            raise ConfigError(f"제약식의 한쪽이 비어 있습니다: ‘{expr}’")
        while i < len(ts):
            t = ts[i]
            if t in "+-":
                sign = sign * (-1 if t == "-" else 1)
                i += 1
                continue
            num, name = 1.0, None
            if re.fullmatch(r"[\d.eE+-]+", t):
                num = float(t)
                if i + 2 < len(ts) and ts[i + 1] == "*":
                    name = ts[i + 2]
                    i += 3
                else:
                    i += 1
            else:
                name = t
                if i + 1 < len(ts) and ts[i + 1] == "*" and i + 2 < len(ts):
                    num = float(ts[i + 2])
                    i += 3
                else:
                    i += 1
            if name is None:
                const += sign * num
            else:
                if name not in known:
                    raise ConfigError(f"제약식의 ‘{name}’은(는) 탐색 변수가 아닙니다 (연속·정수·이산 변수만 사용 가능)")
                coef[name] = coef.get(name, 0.0) + sign * num
            sign = 1.0
        return coef, const

    lc, lk = side(toks[:ops[0]])
    rc, rk = side(toks[ops[0] + 1:])
    coef = dict(lc)
    for k, v in rc.items():
        coef[k] = coef.get(k, 0.0) - v
    return {"coef": {k: v for k, v in coef.items() if v}, "op": op, "rhs": rk - lk, "text": expr}


# ---------------- 설정 정리·검증 ----------------
def _num(v, what):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ConfigError(f"{what} 값이 숫자가 아닙니다: {v!r}")
    if not math.isfinite(f):
        raise ConfigError(f"{what} 값이 올바르지 않습니다: {v!r}")
    return f


def _threshold(t) -> dict | None:
    if t in (None, ""):
        return None
    if isinstance(t, dict):
        return {"op": t.get("op", ">="), "value": float(t["value"])}
    m = re.fullmatch(r"\s*(>=|<=|≥|≤|>|<)\s*(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*", str(t))
    if not m:
        raise ConfigError(f"threshold 는 ‘>= 0.5’ 처럼 연산자와 값으로 적어 주세요: {t!r}")
    op = {"≥": ">=", "≤": "<=", ">": ">=", "<": "<="}.get(m.group(1), m.group(1))
    return {"op": op, "value": float(m.group(2))}


def normalize_config(raw: dict) -> dict:
    """사용자가 쓴 설정(폼·YAML·JSON)을 정해진 모양으로 바꾼다. 형식 오류는 ConfigError."""
    if not isinstance(raw, dict):
        raise ConfigError("설정은 객체(키: 값) 형태여야 합니다.")
    params = []
    for i, p in enumerate(raw.get("parameters") or []):
        if not isinstance(p, dict) or not str(p.get("name", "")).strip():
            raise ConfigError(f"{i + 1}번째 변수에 이름이 없습니다.")
        t = p.get("type", "continuous")
        if t not in PARAM_TYPES:
            raise ConfigError(f"변수 ‘{p['name']}’의 type 은 {', '.join(PARAM_TYPES)} 중 하나여야 합니다.")
        q = {"name": str(p["name"]).strip(), "type": t, "unit": str(p.get("unit") or ""),
             "scale": p.get("scale") or "linear", "change_cost": p.get("change_cost") or "low", "role": p.get("role") or "design"}
        if q["scale"] not in ("linear", "log"):
            raise ConfigError(f"변수 ‘{q['name']}’의 scale 은 linear 또는 log 입니다.")
        if t in ("continuous", "integer"):
            b = p.get("bounds")
            if not isinstance(b, (list, tuple)) or len(b) != 2:
                raise ConfigError(f"변수 ‘{q['name']}’에 bounds [하한, 상한] 이 필요합니다.")
            q["bounds"] = [_num(b[0], f"‘{q['name']}’ 하한"), _num(b[1], f"‘{q['name']}’ 상한")]
        else:
            vals = list(p.get("values") or [])
            if t == "discrete":
                vals = [_num(v, f"‘{q['name']}’ 수준") for v in vals]
                vals = sorted(set(vals))
            else:
                vals = list(dict.fromkeys(str(v).strip() for v in vals if str(v).strip()))
            q["values"] = vals
        if p.get("step") not in (None, "", 0):
            q["step"] = _num(p["step"], f"‘{q['name']}’ step")
        if q["role"] == "fixed" and p.get("value") is not None:
            q["value"] = p["value"]
        if p.get("active_if"):  # 조건부 변수: {"변수": 값}
            q["active_if"] = dict(p["active_if"])
        params.append(q)
    fixed = [{"name": str(f.get("name", "")).strip(), "value": f.get("value"), "unit": str(f.get("unit") or "")}
             for f in (raw.get("fixed") or []) if str(f.get("name", "")).strip()]
    outs = []
    for i, o in enumerate(raw.get("outcomes") or []):
        if not isinstance(o, dict) or not str(o.get("name", "")).strip():
            raise ConfigError(f"{i + 1}번째 결과값에 이름이 없습니다.")
        role = o.get("role", "objective")
        if role not in OUTCOME_ROLES:
            raise ConfigError(f"결과값 ‘{o['name']}’의 role 은 objective, constraint, observe 중 하나입니다.")
        q = {"name": str(o["name"]).strip(), "role": role, "unit": str(o.get("unit") or ""),
             "direction": o.get("direction") or "maximize", "transform": o.get("transform") or "none"}
        if q["direction"] not in ("maximize", "minimize"):
            raise ConfigError(f"결과값 ‘{q['name']}’의 direction 은 maximize 또는 minimize 입니다.")
        if q["transform"] not in TRANSFORMS:
            raise ConfigError(f"결과값 ‘{q['name']}’의 transform 은 none, log, logit 중 하나입니다.")
        q["threshold"] = _threshold(o.get("threshold"))
        if o.get("reference_point") not in (None, ""):
            q["reference_point"] = _num(o["reference_point"], f"‘{q['name']}’ reference_point")
        b = o.get("bounds")
        if isinstance(b, (list, tuple)) and len(b) == 2 and b[0] not in (None, "") and b[1] not in (None, ""):
            q["bounds"] = [_num(b[0], "결과값 하한"), _num(b[1], "결과값 상한")]
        outs.append(q)
    cons = [str(c).strip() for c in (raw.get("parameter_constraints") or []) if str(c).strip()]
    forb = []
    for f in raw.get("forbidden") or []:  # [{"변수": 값 또는 [하한, 상한]}]
        if isinstance(f, dict) and f:
            forb.append(f.get("when", f) if "when" in f else f)
    budget = {**DEFAULT_BUDGET, **{k: v for k, v in (raw.get("budget") or {}).items() if v not in (None, "")}}
    for k in ("total_runs", "batch_size", "max_high_cost_changes", "replicates", "reference_every", "stall_rounds"):
        budget[k] = int(_num(budget[k], k))
    budget["new_level_ratio"] = _num(budget["new_level_ratio"], "new_level_ratio")
    if budget["initial_runs"] != "auto":
        budget["initial_runs"] = int(_num(budget["initial_runs"], "initial_runs"))
    return {"campaign": str(raw.get("campaign") or "").strip(), "description": str(raw.get("description") or ""),
            "parameters": params, "fixed": fixed, "outcomes": outs, "parameter_constraints": cons, "forbidden": forb,
            "budget": budget, "prior": raw.get("prior") or {}}


def design_params(cfg: dict) -> list[dict]:
    return [p for p in cfg["parameters"] if p.get("role", "design") != "fixed"]


def validate(raw: dict) -> dict:
    """{config, errors, warnings, info}. errors 가 있으면 진행할 수 없다."""
    errors, warnings = [], []
    try:
        cfg = normalize_config(raw)
    except ConfigError as e:
        return {"config": None, "errors": [str(e)], "warnings": [], "info": {}}
    names = [p["name"] for p in cfg["parameters"]] + [o["name"] for o in cfg["outcomes"]] + [f["name"] for f in cfg["fixed"]]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        errors.append("이름이 중복되었습니다: " + ", ".join(dup))
    dps = design_params(cfg)
    if not dps:
        errors.append("탐색할 변수가 하나도 없습니다.")
    for p in cfg["parameters"]:
        if p["type"] in ("continuous", "integer"):
            lo, hi = p["bounds"]
            if lo >= hi:
                errors.append(f"‘{p['name']}’의 하한({lo:g})이 상한({hi:g})보다 작아야 합니다.")
            if p["scale"] == "log" and lo <= 0:
                errors.append(f"‘{p['name']}’은(는) log 스케일이므로 하한이 0보다 커야 합니다.")
        else:
            if len(p["values"]) < 2:
                errors.append(f"‘{p['name']}’의 값 목록은 2개 이상이어야 합니다.")
            if p["scale"] == "log" and p["type"] == "discrete" and p["values"] and min(p["values"]) <= 0:
                errors.append(f"‘{p['name']}’은(는) log 스케일이므로 모든 수준이 0보다 커야 합니다.")
        if p.get("active_if"):
            for k in p["active_if"]:
                if k not in [q["name"] for q in cfg["parameters"]]:
                    errors.append(f"‘{p['name']}’의 조건부 기준 변수 ‘{k}’가 없습니다.")
    objs = [o for o in cfg["outcomes"] if o["role"] == "objective"]
    if not objs:
        errors.append("objective(목표) 결과값이 하나 이상 있어야 합니다.")
    for o in cfg["outcomes"]:
        if o["role"] == "constraint" and not o["threshold"]:
            errors.append(f"제약 결과값 ‘{o['name']}’에 threshold(예: >= 0.5)가 필요합니다.")
        if o["transform"] == "log" and o.get("bounds") and o["bounds"][0] < 0:
            errors.append(f"‘{o['name']}’은(는) log 변환이므로 값이 양수여야 합니다.")
        if o["transform"] == "logit" and not o.get("bounds"):
            warnings.append(f"‘{o['name']}’의 logit 변환에 bounds가 없어 0–1 비율로 가정합니다(백분율이면 bounds [0, 100]을 넣으세요).")
    b = cfg["budget"]
    d = len(dps)
    if b["batch_size"] < 1:
        errors.append("batch_size 는 1 이상이어야 합니다.")
    info = {}
    if not errors:
        space = Space(cfg)
        info["d"] = space.d
        info["dim"] = space.D
        info["n_init"] = initial_count(cfg, space.d)
        try:
            space.feasible_any()
        except ConfigError as e:
            errors.append(str(e))
        n_init = info["n_init"]
        if b["total_runs"] < n_init + b["batch_size"]:
            errors.append(f"전체 실험 수({b['total_runs']})가 초기 실험 수({n_init}) + 배치 크기({b['batch_size']})보다 작습니다.")
    if d > 20:
        warnings.append(f"탐색 변수가 {d}개입니다. 20개를 넘으면 먼저 스크리닝으로 줄이는 것을 권장합니다.")
    if len(objs) > 4:
        warnings.append(f"목표가 {len(objs)}개입니다. 일부를 constraint 로 바꾸는 것을 권장합니다.")
    if len(objs) >= 2 and any("reference_point" not in o for o in objs):
        warnings.append("다목적 최적화인데 reference_point 가 없는 목표가 있어 초기 데이터로 자동 추정합니다.")
    if d and b["total_runs"] < 5 * d:
        warnings.append(f"예산이 변수 수에 비해 적습니다(전체 {b['total_runs']}회 < 5 × 변수 {d}개).")
    return {"config": cfg, "errors": errors, "warnings": warnings, "info": info}


def initial_count(cfg: dict, d: int, existing: int = 0) -> int:
    """n_init = min(max(2(d+1), 6), 0.4N) 를 batch_size 배수로 올림(반복점은 따로 더한다)."""
    b = cfg["budget"]
    if b["initial_runs"] != "auto":
        n = int(b["initial_runs"])
    else:
        n = int(min(max(2 * (d + 1), 6), math.floor(0.4 * b["total_runs"])))
    bs = max(1, b["batch_size"])
    return max(bs, int(math.ceil(n / bs) * bs))


# ---------------- 결과값 변환 ----------------
def _logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def outcome_forward(o: dict, y):
    """원래 값 → 내부 값(변환 후, minimize 는 부호 반전). 모두 최대화 문제로 만든다."""
    y = np.asarray(y, dtype=float)
    t = o.get("transform", "none")
    if t == "log":
        z = np.log(np.maximum(y, 1e-12))
    elif t == "logit":
        lo, hi = o.get("bounds") or (0.0, 1.0)
        z = _logit((y - lo) / (hi - lo))
    else:
        z = y
    return -z if o.get("direction") == "minimize" and o["role"] == "objective" else z


def outcome_inverse(o: dict, z):
    z = np.asarray(z, dtype=float)
    if o.get("direction") == "minimize" and o["role"] == "objective":
        z = -z
    t = o.get("transform", "none")
    if t == "log":
        return np.exp(z)
    if t == "logit":
        lo, hi = o.get("bounds") or (0.0, 1.0)
        return lo + (hi - lo) / (1 + np.exp(-z))
    return z


def constraint_internal(o: dict) -> tuple[float, str]:
    """제약의 threshold 를 내부 공간(변환 후, 부호 반전 없음)으로 바꾼다."""
    th = o["threshold"]
    z = float(outcome_forward({**o, "role": "constraint"}, [th["value"]])[0])
    return z, th["op"]


# ---------------- 탐색 공간 ----------------
@dataclass
class Space:
    cfg: dict
    params: list = field(init=False)
    slices: dict = field(init=False)  # name -> (start, end)
    D: int = field(init=False)        # 내부 차원(one-hot 포함)
    d: int = field(init=False)        # 변수 수(one-hot 제외)

    def __post_init__(self):
        self.params = design_params(self.cfg)
        self.slices, i = {}, 0
        for p in self.params:
            w = len(p["values"]) if p["type"] == "categorical" else 1
            self.slices[p["name"]] = (i, i + w)
            i += w
        self.D, self.d = i, len(self.params)
        names = [p["name"] for p in self.params if p["type"] != "categorical"]
        self.constraints = [parse_linear(c, names) for c in self.cfg.get("parameter_constraints", [])]
        self.forbidden = self.cfg.get("forbidden", [])

    # --- 값 하나 ---
    def _to_unit(self, p, v) -> float:
        if p["type"] in ("continuous", "integer"):
            lo, hi = p["bounds"]
            if p["scale"] == "log":
                return (math.log(v) - math.log(lo)) / (math.log(hi) - math.log(lo))
            return (v - lo) / (hi - lo)
        vals = p["values"]
        lo, hi = vals[0], vals[-1]
        if p["scale"] == "log":
            return (math.log(v) - math.log(lo)) / (math.log(hi) - math.log(lo))
        return (v - lo) / (hi - lo)

    def raw_from_unit(self, p, u: float) -> float:
        """반올림 없이 원래 단위로(그래프 축용)."""
        u = min(1.0, max(0.0, float(u)))
        lo, hi = (p["bounds"] if p["type"] in ("continuous", "integer") else (p["values"][0], p["values"][-1]))
        if p["scale"] == "log":
            return math.exp(math.log(lo) + u * (math.log(hi) - math.log(lo)))
        return lo + u * (hi - lo)

    def _from_unit(self, p, u: float):
        u = min(1.0, max(0.0, float(u)))
        if p["type"] in ("continuous", "integer"):
            lo, hi = p["bounds"]
            v = math.exp(math.log(lo) + u * (math.log(hi) - math.log(lo))) if p["scale"] == "log" else lo + u * (hi - lo)
            if p.get("step"):
                v = lo + round((v - lo) / p["step"]) * p["step"]
            else:  # step 이 없으면 범위의 약 1/1000 해상도로 표시
                v = round(v, max(0, 3 - math.floor(math.log10(hi - lo))))
            if p["type"] == "integer":
                v = round(v)
            v = min(hi, max(lo, v))
            return int(v) if p["type"] == "integer" else round(v, 10)
        # discrete: 가장 가까운 허용 수준
        units = [self._to_unit(p, x) for x in p["values"]]
        return p["values"][int(np.argmin([abs(u - x) for x in units]))]

    def is_active(self, p, x: dict) -> bool:
        cond = p.get("active_if")
        if not cond:
            return True
        return all(str(x.get(k)) == str(v) or x.get(k) == v for k, v in cond.items())

    # --- 조건 하나(dict) ↔ 내부 벡터 ---
    def encode(self, x: dict) -> np.ndarray:
        z = np.zeros(self.D)
        for p in self.params:
            a, b = self.slices[p["name"]]
            v = x.get(p["name"])
            if p["type"] == "categorical":
                if v is not None and str(v) in [str(c) for c in p["values"]]:
                    z[a + [str(c) for c in p["values"]].index(str(v))] = 1.0
                continue
            if v is None or v == "" or not self.is_active(p, x):
                z[a] = 0.5  # 의미 없는(비활성) 변수는 가운데 값으로 둔다
            else:
                z[a] = self._to_unit(p, float(v))
        return z

    def decode(self, z: np.ndarray) -> dict:
        x: dict = {}
        for p in self.params:  # 범주를 먼저 정해야 조건부 변수를 판단할 수 있다
            if p["type"] == "categorical":
                a, b = self.slices[p["name"]]
                x[p["name"]] = p["values"][int(np.argmax(z[a:b]))]
        for p in self.params:
            if p["type"] != "categorical":
                x[p["name"]] = self._from_unit(p, z[self.slices[p["name"]][0]])
        for p in self.params:
            if not self.is_active(p, x):
                x[p["name"]] = None
        return self.repair(x)

    def snap(self, z: np.ndarray) -> np.ndarray:
        """내부 벡터를 실제로 실행할 수 있는 값(반올림·허용 수준)으로 맞춘 뒤 다시 내부 벡터로."""
        return self.encode(self.decode(z))

    # --- 제약 ---
    def repair(self, x: dict) -> dict:
        """합(==) 제약은 관련 연속 변수를 비례로 조정해 맞춘다."""
        for c in self.constraints:
            if c["op"] != "==":
                continue
            names = [n for n in c["coef"] if x.get(n) is not None]
            tot = sum(c["coef"][n] * float(x[n]) for n in names)
            if tot and names:
                f = c["rhs"] / tot
                for n in names:
                    p = next(q for q in self.params if q["name"] == n)
                    v = float(x[n]) * f
                    if p["type"] == "integer":
                        v = round(v)
                    x[n] = round(v, 10)
        return x

    def violations(self, x: dict) -> list[str]:
        out = []
        for c in self.constraints:
            if any(x.get(n) is None for n in c["coef"]):
                continue
            lhs = sum(k * float(x[n]) for n, k in c["coef"].items())
            tol = 1e-6 * max(1.0, abs(c["rhs"]))
            ok = lhs <= c["rhs"] + tol if c["op"] == "<=" else lhs >= c["rhs"] - tol if c["op"] == ">=" else abs(lhs - c["rhs"]) <= max(tol, 1e-3 * max(1.0, abs(c["rhs"])))
            if not ok:
                out.append(c["text"])
        for p in self.params:
            if p["type"] in ("continuous", "integer") and x.get(p["name"]) is not None:
                lo, hi = p["bounds"]
                if not (lo - 1e-9 <= float(x[p["name"]]) <= hi + 1e-9):
                    out.append(f"{p['name']} 범위")
        for f in self.forbidden:
            if all(_match(x.get(k), v) for k, v in f.items()):
                out.append("금지 조합: " + ", ".join(f"{k}={v}" for k, v in f.items()))
        return out

    def feasible(self, x: dict) -> bool:
        return not self.violations(x)

    def sample(self, n: int, rng: np.random.Generator) -> np.ndarray:
        """무작위 내부 벡터(범주는 one-hot)."""
        Z = rng.random((n, self.D))
        for p in self.params:
            if p["type"] == "categorical":
                a, b = self.slices[p["name"]]
                k = rng.integers(0, b - a, n)
                Z[:, a:b] = 0
                Z[np.arange(n), a + k] = 1
        return Z

    def feasible_any(self, tries: int = 4000) -> None:
        if not self.constraints and not self.forbidden:
            return
        rng = np.random.default_rng(0)
        for z in self.sample(tries, rng):
            if self.feasible(self.decode(z)):
                return
        raise ConfigError("변수 간 제약과 금지 조합을 모두 만족하는 조건이 없습니다(실행 가능 영역이 비어 있음).")

    def in_bounds(self, x: dict) -> bool:
        for p in self.params:
            v = x.get(p["name"])
            if v is None or v == "":
                if self.is_active(p, x):
                    return False
                continue
            if p["type"] in ("continuous", "integer"):
                lo, hi = p["bounds"]
                try:
                    if not (lo - 1e-9 <= float(v) <= hi + 1e-9):
                        return False
                except (TypeError, ValueError):
                    return False
            elif p["type"] == "discrete":
                try:
                    if not any(abs(float(v) - a) <= 1e-9 * max(1, abs(a)) for a in p["values"]):
                        return False
                except (TypeError, ValueError):
                    return False
            elif str(v) not in [str(c) for c in p["values"]]:
                return False
        return True

    def distance(self, a: np.ndarray, b: np.ndarray) -> float:
        return float(np.linalg.norm(a - b) / math.sqrt(max(1, self.d)))


def _match(v, spec) -> bool:
    if v is None:
        return False
    if isinstance(spec, (list, tuple)) and len(spec) == 2 and all(isinstance(s, (int, float)) for s in spec):
        try:
            return spec[0] <= float(v) <= spec[1]
        except (TypeError, ValueError):
            return False
    return str(v) == str(spec)
