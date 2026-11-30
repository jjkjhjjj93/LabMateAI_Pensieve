"""모듈 4(학습 데이터)·5(모델 학습)·6(획득함수와 후보 제안).

획득함수 자동 선택
- 목표 1개: LogEI(잡음 있는 데이터: 관측점의 사후 평균 최댓값을 기준으로 한 기대 개선량, log 로 안정화)
- 목표 2개 이상: ParEGO(무작위 가중치 증강 체비쇼프 스칼라화 + LogEI)  ※ qLogNEHVI 대신 — 아래 README 참고
- constraint 결과값: 제약 만족 확률을 곱함 / 실패 실험이 있으면 실행 가능 확률을 곱함
- 초반(초기 설계 미완료)이나 모델 검증 경고: UCB(β=2.5)로 탐색 비중을 높임
배치: 한 점을 고를 때마다 가상 결과(예측 평균, Kriging believer)를 데이터에 더해 겹치지 않게 q 개를 고른다.
진행 중(승인·실행 중·제안 대기) 실험은 pending point 로 미리 넣는다.
후보 최적화: 실행 가능한 무작위 후보 다수 → 상위 시작점에서 연속 변수만 L-BFGS-B → step 반올림 → 중복 제거.
바꾸기 어려운 변수: 기존 수준만 쓴 최적값(a_exist)과 새 수준 허용 최적값(a_new)을 비교해
a_new / a_exist 가 기준(new_level_ratio)을 넘고 횟수가 남았을 때만 새 수준을 제안한다."""
from __future__ import annotations

import math

import numpy as np
from scipy.optimize import minimize
from scipy.stats import norm

from .gp import GP, log_ei, prob_ge
from .space import Space, constraint_internal, initial_count, outcome_forward, outcome_inverse

PENDING = ("proposed", "approved", "running")
MIN_DIST = 0.01  # 정규화 공간에서 이보다 가까우면 같은 조건(중복)으로 본다


# ---------------- 학습 데이터 ----------------
def effective_params(run: dict) -> dict:
    """실측 조건이 있으면 그 값을 학습에 쓴다."""
    p = dict(run.get("params_set") or {})
    p.update({k: v for k, v in (run.get("params_actual") or {}).items() if v not in (None, "")})
    return p


def _num(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def training(space: Space, cfg: dict, runs: list[dict]) -> dict:
    """{outcome: (X, y_internal, run_ids)}, 실행 가능 여부 데이터, 범위 밖·제외 개수."""
    out, feas_X, feas_y, skipped = {}, [], [], {"out_of_bounds": 0, "excluded": 0}
    modeled = [o for o in cfg["outcomes"] if o["role"] in ("objective", "constraint")]
    rows = {o["name"]: ([], [], []) for o in modeled}
    for r in runs:
        if r["status"] == "excluded":
            skipped["excluded"] += 1
            continue
        x = effective_params(r)
        if r["status"] == "failed" and r.get("failure_kind") == "condition":
            if space.in_bounds(x):
                feas_X.append(space.encode(x))
                feas_y.append(0.0)
            continue
        if r["status"] != "completed":
            continue
        if not space.in_bounds(x):
            skipped["out_of_bounds"] += 1
            continue
        z = space.encode(x)
        feas_X.append(z)
        feas_y.append(1.0)
        for o in modeled:
            v = _num((r.get("outcomes") or {}).get(o["name"]))
            if v is None:
                continue
            X, y, ids = rows[o["name"]]
            X.append(z)
            y.append(float(outcome_forward(o, [v])[0]))
            ids.append(r["id"])
    for k, (X, y, ids) in rows.items():
        out[k] = (np.array(X).reshape(-1, space.D), np.array(y), ids)
    has_fail = any(v == 0.0 for v in feas_y)
    return {"by_outcome": out, "feas": (np.array(feas_X).reshape(-1, space.D), np.array(feas_y)) if has_fail else None,
            "skipped": skipped}


def replicate_noise(space: Space, cfg: dict, runs: list[dict]) -> dict:
    """같은 조건 반복 실험으로 추정한 노이즈 표준편차(결과값별, 내부 단위와 원래 단위)."""
    groups: dict = {}
    for r in runs:
        if r["status"] != "completed":
            continue
        x = effective_params(r)
        if not space.in_bounds(x):
            continue
        key = tuple(np.round(space.encode(x), 6))
        groups.setdefault(key, []).append(r)
    out = {}
    for o in cfg["outcomes"]:
        ss, dof, ss_raw = 0.0, 0, 0.0
        for g in groups.values():
            vals = [_num((r.get("outcomes") or {}).get(o["name"])) for r in g]
            vals = [v for v in vals if v is not None]
            if len(vals) >= 2:
                zi = outcome_forward(o, vals)
                ss += float(((zi - zi.mean()) ** 2).sum())
                ss_raw += float(((np.array(vals) - np.mean(vals)) ** 2).sum())
                dof += len(vals) - 1
        if dof:
            out[o["name"]] = {"internal": math.sqrt(ss / dof), "raw": math.sqrt(ss_raw / dof), "dof": dof}
    return out


def fit_models(space: Space, cfg: dict, runs: list[dict], seed: int = 0) -> dict:
    """결과값마다 GP 하나(+ 실패가 있으면 실행 가능 여부 모델). 데이터가 3개 미만인 결과값은 건너뛴다."""
    tr = training(space, cfg, runs)
    noise = replicate_noise(space, cfg, runs)
    models, info = {}, {}
    for o in cfg["outcomes"]:
        if o["role"] not in ("objective", "constraint"):
            continue
        X, y, ids = tr["by_outcome"][o["name"]]
        if len(y) < 3:
            info[o["name"]] = {"n": len(y), "status": "데이터 부족(3개 미만)"}
            continue
        g = GP(noise_prior=(noise.get(o["name"]) or {}).get("internal"), seed=seed).fit(X, y)
        models[o["name"]] = g
        cv = g.loo()
        ls = g.lengthscales
        imp = {}
        for p in space.params:
            a, b = space.slices[p["name"]]
            imp[p["name"]] = float(1.0 / ls[a:b].min())
        tot = sum(imp.values()) or 1.0
        info[o["name"]] = {
            "n": len(y), "status": "ok", "kernel": "Matérn 5/2 + ARD",
            "noise_sd_internal": round(g.noise_sd, 6), "signal_sd": round(math.sqrt(g.var) * g.ysd, 6),
            "lengthscales": {p["name"]: round(float(ls[space.slices[p["name"]][0]:space.slices[p["name"]][1]].min()), 4) for p in space.params},
            "importance": {k: round(v / tot, 4) for k, v in imp.items()},
            "low_impact": [p["name"] for p in space.params if ls[space.slices[p["name"]][0]:space.slices[p["name"]][1]].min() > 2.0],
            "cv": {k: cv[k] for k in ("r2", "rmse", "coverage", "n")}, "loo": cv, "run_ids": ids,
            "warning": ("교차검증 R²가 0보다 작습니다" if cv["r2"] < 0 else
                        "예측구간이 실측값을 자주 담지 못합니다" if cv["n"] >= 6 and cv["coverage"] < 0.7 else ""),
        }
    feas = None
    if tr["feas"] is not None and len(tr["feas"][1]) >= 3:
        Xf, yf = tr["feas"]
        feas = GP(seed=seed).fit(Xf, 2 * yf - 1)  # 실행 가능 여부: ±1 라벨 회귀 → 확률(GP 분류기의 간단한 근사)
    return {"models": models, "info": info, "feas": feas, "noise": noise, "skipped": tr["skipped"],
            "n_completed": sum(1 for r in runs if r["status"] == "completed")}


# ---------------- 획득함수 ----------------
class Acq:
    """현재 모델(+가상 결과)로 후보의 획득값(log 단위)과 부가 정보를 계산한다."""

    def __init__(self, space: Space, cfg: dict, fm: dict, explore: bool, rng: np.random.Generator):
        self.space, self.cfg, self.explore, self.rng = space, cfg, explore, rng
        self.objs = [o for o in cfg["outcomes"] if o["role"] == "objective" and o["name"] in fm["models"]]
        self.cons = [o for o in cfg["outcomes"] if o["role"] == "constraint" and o["name"] in fm["models"]]
        self.models = dict(fm["models"])
        self.feas = fm["feas"]
        self.multi = len(self.objs) >= 2
        self.scalar = None
        if not self.objs:
            raise ValueError("목표 결과값이 있는 완료 실험이 3개 이상 있어야 모델을 학습할 수 있습니다.")

    def new_slot(self):
        """다목적: 배치의 자리마다 새 무작위 가중치로 스칼라화한 GP 를 만든다."""
        if not self.multi:
            return
        w = self.rng.dirichlet(np.ones(len(self.objs)))
        Xs = [self.models[o["name"]].X for o in self.objs]
        # 모든 목표가 측정된 점만 사용
        keys = [{tuple(np.round(x, 8)): i for i, x in enumerate(X)} for X in Xs]
        common = [k for k in keys[0] if all(k in kk for kk in keys[1:])]
        if len(common) < 3:
            raise ValueError("모든 목표가 함께 측정된 완료 실험이 3개 이상 필요합니다.")
        Y = np.array([[self.models[o["name"]].ys[keys[j][k]] * self.models[o["name"]].ysd + self.models[o["name"]].ym
                       for j, o in enumerate(self.objs)] for k in common])
        self._lo, self._hi = Y.min(0), Y.max(0)
        Yn = (Y - self._lo) / np.where(self._hi - self._lo > 1e-12, self._hi - self._lo, 1.0)
        s = (Yn * w).min(1) + 0.05 * (Yn * w).sum(1)
        self.w = w
        self.scalar = GP(seed=int(self.rng.integers(1 << 30))).fit(np.array(common), s)

    def _main(self) -> GP:
        return self.scalar if self.multi else self.models[self.objs[0]["name"]]

    def incumbent(self) -> float:
        g = self._main()
        return float(g.predict(g.X)[0].max())

    def log_value(self, Z: np.ndarray) -> np.ndarray:
        g = self._main()
        mu, sd = g.predict(Z)
        if self.explore:  # UCB: 표준화 단위
            val = (mu - g.ym) / g.ysd + 2.5 * sd / g.ysd
        else:
            val = log_ei(mu, sd, self.incumbent())
        return val + np.log(np.maximum(self.p_ok(Z), 1e-12))

    def p_ok(self, Z: np.ndarray) -> np.ndarray:
        p = np.ones(len(Z))
        for o in self.cons:
            thr, op = constraint_internal(o)
            mu, sd = self.models[o["name"]].predict(Z)
            pc = prob_ge(mu, sd, thr)
            p *= pc if op == ">=" else 1 - pc
        if self.feas is not None:
            mu, sd = self.feas.predict(Z)
            p *= norm.cdf(mu / np.sqrt(sd ** 2 + 1.0))
        return p

    def character(self, z: np.ndarray) -> str:
        """활용: 예측 평균이 현재 최고값의 1 표준편차 안(좋을 것으로 예측) / 탐색: 그 밖(불확실성 때문에 고름)."""
        g = self._main()
        mu, sd = g.predict(z[None])
        return "활용" if mu[0] >= self.incumbent() - sd[0] else "탐색"

    def add_fantasy(self, z: np.ndarray):
        """가상 결과(예측 평균)를 데이터에 더한다 — 다음 자리 후보가 겹치지 않게."""
        for name, g in list(self.models.items()):
            m, _ = g.predict(z[None])
            self.models[name] = g.with_data(np.vstack([g.X, z]), np.r_[g.ys * g.ysd + g.ym, m])
        if self.scalar is not None:
            g = self.scalar
            m, _ = g.predict(z[None])
            self.scalar = g.with_data(np.vstack([g.X, z]), np.r_[g.ys * g.ysd + g.ym, m])
        if self.feas is not None:
            g = self.feas
            self.feas = g.with_data(np.vstack([g.X, z]), np.r_[g.ys * g.ysd + g.ym, 1.0])


# ---------------- 후보 최적화 ----------------
def _high_key(space: Space, x: dict) -> tuple:
    return tuple(str(x.get(p["name"])) for p in space.params if p.get("change_cost") == "high")


def _optimize(space: Space, acq: Acq, pool: np.ndarray, taken: np.ndarray, rng) -> tuple[np.ndarray, float] | None:
    if len(pool) == 0:
        return None
    vals = acq.log_value(pool)
    order = np.argsort(-vals)
    cont = [space.slices[p["name"]][0] for p in space.params if p["type"] in ("continuous", "integer")]
    cands = []
    for i in order[:6]:
        z0 = pool[i].copy()
        cands.append((z0, vals[i]))
        if not cont:
            continue

        def f(u, z0=z0):
            z = z0.copy()
            z[cont] = u
            return -float(acq.log_value(z[None])[0])
        try:
            r = minimize(f, z0[cont], method="L-BFGS-B", bounds=[(0, 1)] * len(cont), options={"maxiter": 60})
        except (ValueError, FloatingPointError):
            continue
        z = z0.copy()
        z[cont] = r.x
        z = space.snap(z)
        if space.feasible(space.decode(z)):
            cands.append((z, float(acq.log_value(z[None])[0])))
    for i in order[6:60]:
        cands.append((pool[i], vals[i]))
    cands.sort(key=lambda c: -c[1])
    for z, v in cands:  # step 반올림 후 기존·선택 점과 같은 조건이면 다음 순위로
        if len(taken) and np.sqrt(((taken - z) ** 2).sum(1)).min() / math.sqrt(max(1, space.d)) < MIN_DIST:
            continue
        return z, v
    return None


def suggest(space: Space, cfg: dict, runs: list[dict], q: int, seed: int = 0, force_explore: bool | None = None,
            fm: dict | None = None) -> dict:
    """q 개 후보와 모델 정보. runs: [{id, status, params_set, params_actual, outcomes, source, failure_kind}]"""
    rng = np.random.default_rng(seed)
    fm = fm or fit_models(space, cfg, runs, seed)
    n_init = initial_count(cfg, space.d)
    warn = [k for k, v in fm["info"].items() if v.get("warning")]
    reasons = []
    if fm["n_completed"] < n_init:
        reasons.append(f"초기 설계가 아직 끝나지 않았습니다(완료 {fm['n_completed']}/{n_init})")
    if warn:
        reasons.append("모델 검증 경고: " + ", ".join(warn))
    explore = bool(reasons) if force_explore is None else force_explore
    acq = Acq(space, cfg, fm, explore, rng)

    taken = [space.encode(effective_params(r)) for r in runs if r["status"] not in ("rejected",)]
    pending = [r for r in runs if r["status"] in PENDING]
    for r in pending:  # 진행 중 실험은 가상 결과로 미리 반영
        acq.add_fantasy(space.encode(effective_params(r)))
    pool = space.sample(3000, rng)
    pool = np.array([space.snap(z) for z in pool])
    keep = np.array([space.feasible(space.decode(z)) for z in pool])
    pool = np.unique(pool[keep], axis=0)

    # 바꾸기 어려운 변수
    high = [p for p in space.params if p.get("change_cost") == "high"]
    b = cfg["budget"]
    base_levels, used_new = set(), set()
    for r in runs:
        if r["status"] == "rejected":
            continue
        k = _high_key(space, effective_params(r))
        if r.get("source") in ("bo", "manual"):
            used_new.add(k)
        else:
            base_levels.add(k)
    used_new -= base_levels
    left = max(0, b.get("max_high_cost_changes", 0) - len(used_new))
    existing_levels = base_levels | used_new

    out, info_cost = [], []
    T = np.array(taken).reshape(-1, space.D)
    for slot in range(q):
        acq.new_slot()
        choice = None
        if high and existing_levels:
            in_exist = np.array([_high_key(space, space.decode(z)) in existing_levels for z in pool])
            a = _optimize(space, acq, pool[in_exist], T, rng)
            bnew = _optimize(space, acq, pool[~in_exist], T, rng) if left > 0 and (~in_exist).any() else None
            ratio = None
            if a and bnew:
                ratio = math.exp(min(50.0, bnew[1] - a[1])) if not explore else None
            if bnew and (a is None or (ratio is not None and ratio > b.get("new_level_ratio", 1.5))):
                choice = bnew
                left -= 1
                existing_levels.add(_high_key(space, space.decode(bnew[0])))
                info_cost.append({"slot": slot + 1, "decision": "새 수준", "ratio": round(ratio, 3) if ratio else None})
            else:
                choice = a
                info_cost.append({"slot": slot + 1, "decision": "기존 수준", "ratio": round(ratio, 3) if ratio else None})
        else:
            choice = _optimize(space, acq, pool, T, rng)
        if choice is None:
            break
        z, v = choice
        out.append(_describe(space, cfg, acq, fm, z, v, runs))
        T = np.vstack([T, z])
        acq.add_fantasy(z)
    return {"candidates": out, "explore": explore, "explore_reasons": reasons,
            "acquisition": ("UCB(β=2.5, 탐색 강화)" if explore else ("ParEGO + LogEI" if acq.multi else "LogEI(잡음 고려 기대 개선량)"))
            + (" × 제약 만족 확률" if acq.cons else "") + (" × 실행 가능 확률" if acq.feas is not None else ""),
            "cost_aware": info_cost, "high_cost_changes_left": left if high else None, "fm": fm}


def predict_original(o: dict, g: GP, z: np.ndarray, rng=None) -> dict:
    """예측을 원래 단위의 평균 ± 표준편차로(변환이 있으면 표본으로 역변환)."""
    mu, sd = g.predict(z[None])
    if o.get("transform", "none") == "none":
        m = float(outcome_inverse(o, mu)[0])
        return {"mean": m, "sd": float(sd[0])}
    rng = rng or np.random.default_rng(0)
    s = outcome_inverse(o, mu[0] + sd[0] * rng.standard_normal(400))
    return {"mean": float(s.mean()), "sd": float(s.std())}


def _describe(space, cfg, acq: Acq, fm, z, v, runs) -> dict:
    x = space.decode(z)
    preds = {}
    for o in cfg["outcomes"]:
        if o["name"] in fm["models"]:
            preds[o["name"]] = predict_original(o, acq.models[o["name"]], z)
    pcons = {}
    for o in acq.cons:
        thr, op = constraint_internal(o)
        mu, sd = acq.models[o["name"]].predict(z[None])
        pc = float(prob_ge(mu, sd, thr)[0])
        pcons[o["name"]] = round(pc if op == ">=" else 1 - pc, 4)
    pfeas = None
    if acq.feas is not None:
        mu, sd = acq.feas.predict(z[None])
        pfeas = round(float(norm.cdf(mu[0] / math.sqrt(sd[0] ** 2 + 1.0))), 4)
    near, dist = None, None
    for r in runs:
        if r["status"] in ("rejected",):
            continue
        d = space.distance(space.encode(effective_params(r)), z)
        if dist is None or d < dist:
            near, dist = r["id"], d
    return {"params": x, "predictions": preds, "p_constraints": pcons, "p_feasible": pfeas,
            "acq": round(float(v), 4), "character": acq.character(z),
            "nearest": {"run_id": near, "distance": round(dist, 4) if dist is not None else None}}
