"""모듈 3: 초기 실험 설계.

방법 자동 선택
- 연속(정수·이산 포함)만, 제약 없음: 최적화 LHS(scipy qmc, centered discrepancy 최소화) 여러 번 → 가장 좋은 설계
- categorical 포함: sliced LHS — 첫 범주 변수의 수준마다 같은 수의 점을 배정하고 각 조각 안에서 LHS
- change_cost = high 변수: split-plot — 그 변수는 2–3개 수준만 쓰고, 수준마다 나머지를 LHS
- 변수 간 제약·금지 조합 또는 기존 데이터: 후보를 대량 생성 → 제약으로 거름 → 기존 점에서 먼 곳부터 maximin 선택
반복점(노이즈 추정)과 실행 순서 무작위화(바꾸기 어려운 변수는 블록), 설계 품질 보고를 포함한다."""
from __future__ import annotations

import math

import numpy as np
from scipy.stats import qmc

from .space import Space, initial_count


def _lhs(n: int, k: int, rng: np.random.Generator) -> np.ndarray:
    if k == 0:
        return np.zeros((n, 0))
    return qmc.LatinHypercube(d=k, optimization="random-cd", seed=rng).random(n)


def _quality(space: Space, Z: np.ndarray) -> dict:
    """최소 점간 거리(정규화), 연속 변수 간 최대 상관계수."""
    if len(Z) < 2:
        return {"min_distance": None, "max_correlation": None}
    dm = np.sqrt(((Z[:, None, :] - Z[None, :, :]) ** 2).sum(-1)) / math.sqrt(max(1, space.d))
    np.fill_diagonal(dm, np.inf)
    cont = [space.slices[p["name"]][0] for p in space.params if p["type"] != "categorical"]
    mc = 0.0
    if len(cont) >= 2:
        C = np.corrcoef(Z[:, cont].T)
        C = np.nan_to_num(C)
        np.fill_diagonal(C, 0)
        mc = float(np.abs(C).max())
    return {"min_distance": round(float(dm.min()), 4), "max_correlation": round(mc, 3)}


def _score(q: dict) -> float:
    return (q["min_distance"] or 0) - 0.5 * (q["max_correlation"] or 0)


def _greedy_maximin(pool: np.ndarray, n: int, existing: np.ndarray | None, rng) -> np.ndarray:
    """기존 점(있으면)에서 가장 먼 후보부터 하나씩 고른다."""
    chosen = []
    ref = existing if existing is not None and len(existing) else None
    if ref is None:
        chosen.append(int(rng.integers(len(pool))))
        dmin = np.sqrt(((pool - pool[chosen[0]]) ** 2).sum(1))
    else:
        dmin = np.sqrt(((pool[:, None, :] - ref[None, :, :]) ** 2).sum(-1)).min(1)
    while len(chosen) < min(n, len(pool)):
        dm = dmin.copy()
        dm[chosen] = -1
        i = int(np.argmax(dm))
        chosen.append(i)
        dmin = np.minimum(dmin, np.sqrt(((pool - pool[i]) ** 2).sum(1)))
    return pool[chosen]


def _levels(space: Space, p: dict, k: int) -> list:
    """split-plot 용 수준 2–3개."""
    if p["type"] in ("discrete", "categorical"):
        vals = p["values"]
        if len(vals) <= k:
            return list(vals)
        idx = np.linspace(0, len(vals) - 1, k).round().astype(int)
        return [vals[i] for i in idx]
    return [space._from_unit(p, u) for u in np.linspace(1 / (2 * k), 1 - 1 / (2 * k), k)]


def _structured(space: Space, n: int, rng) -> tuple[np.ndarray, str]:
    """제약 없는 경우: LHS / sliced LHS / split-plot."""
    high = [p for p in space.params if p.get("change_cost") == "high"]
    cats = [p for p in space.params if p["type"] == "categorical" and p not in high]
    cont = [p for p in space.params if p["type"] != "categorical" and p not in high]
    method = "maximin LHS (centered discrepancy 최적화)"
    groups: list[dict] = [{}]
    if high:
        k = 2 if n < 12 else 3
        lv = {p["name"]: _levels(space, p, k) for p in high}
        method = "split-plot (바꾸기 어려운 변수는 " + ", ".join(f"{p['name']} 수준 {len(lv[p['name']])}개" for p in high) + ") + LHS"
        for p in high:
            groups = [{**g, p["name"]: v} for g in groups for v in lv[p["name"]]]
    if cats:
        method += " · sliced LHS(범주 균형 배정)" if not high else " · 범주 균형 배정"
        first = cats[0]
        groups = [{**g, first["name"]: v} for g in groups for v in first["values"]]
    sizes = [n // len(groups) + (1 if i < n % len(groups) else 0) for i in range(len(groups))]
    rows = []
    for g, m in zip(groups, sizes):
        if m == 0:
            continue
        U = _lhs(m, len(cont), rng)
        for r in range(m):
            x = dict(g)
            for j, p in enumerate(cont):
                x[p["name"]] = space._from_unit(p, U[r, j])
            for p in cats[1:]:  # 나머지 범주는 순환 배정(균형)
                x[p["name"]] = p["values"][(r + int(rng.integers(len(p["values"])))) % len(p["values"])]
            rows.append(space.encode(x))
    return np.array(rows), method


def generate(space: Space, n: int, seed: int | None = None, existing: np.ndarray | None = None,
             tries: int = 6) -> dict:
    """n 개 설계점(내부 벡터)과 방법·품질. existing 이 있으면 그 점들에서 먼 곳을 보충한다."""
    seed = int(seed if seed is not None else np.random.SeedSequence().entropy % 2**31)
    rng = np.random.default_rng(seed)
    constrained = bool(space.constraints or space.forbidden or any(p.get("active_if") for p in space.params))
    has_existing = existing is not None and len(existing) > 0
    best = None
    if constrained or has_existing:
        method = ("후보 대량 생성 → 제약으로 거름 → " if constrained else "") + \
                 ("기존 점에서 먼 곳 우선 maximin 선택" if has_existing else "maximin 선택")
        for t in range(max(2, tries // 2)):
            pool = space.sample(max(4000, 200 * n), rng)
            if any(p["type"] != "categorical" for p in space.params):
                base = _lhs(len(pool), space.D, rng)  # 연속 부분은 LHS 로 고르게
                cat_mask = np.zeros(space.D, bool)
                for p in space.params:
                    if p["type"] == "categorical":
                        a, b = space.slices[p["name"]]
                        cat_mask[a:b] = True
                pool[:, ~cat_mask] = base[:, ~cat_mask]
            pool = np.array([space.snap(z) for z in pool])
            ok = np.array([space.feasible(space.decode(z)) for z in pool])
            pool = np.unique(pool[ok], axis=0)
            if len(pool) == 0:
                continue
            Z = _greedy_maximin(pool, n, existing if has_existing else None, rng)
            q = _quality(space, Z)
            if best is None or _score(q) > _score(best[1]):
                best = (Z, q)
    else:
        for t in range(tries):
            Z, method = _structured(space, n, rng)
            Z = np.array([space.snap(z) for z in Z])
            q = _quality(space, Z)
            if best is None or _score(q) > _score(best[1]):
                best = (Z, q)
    if best is None:
        return {"points": [], "method": method, "quality": {}, "seed": seed}
    return {"points": [space.decode(z) for z in best[0]], "method": method, "quality": best[1], "seed": seed}


def replicate_point(space: Space, points: list[dict]) -> dict | None:
    """반복점: 공간 중심에 가장 가까운 설계점."""
    if not points:
        return None
    c = np.full(space.D, 0.5)
    Z = np.array([space.encode(x) for x in points])
    return dict(points[int(np.argmin(((Z - c) ** 2).sum(1)))])


def run_order(space: Space, items: list[dict], rng: np.random.Generator) -> list[dict]:
    """무작위 실행 순서. 바꾸기 어려운 변수는 같은 수준끼리 블록으로 묶고 블록 안에서만 섞는다."""
    high = [p["name"] for p in space.params if p.get("change_cost") == "high"]
    if not high:
        idx = rng.permutation(len(items))
        return [items[i] for i in idx]
    blocks: dict = {}
    for it in items:
        blocks.setdefault(tuple(str(it["params"].get(h)) for h in high), []).append(it)
    keys = list(blocks)
    out = []
    for k in [keys[i] for i in rng.permutation(len(keys))]:
        b = blocks[k]
        out += [b[i] for i in rng.permutation(len(b))]
    return out


def plan_initial(space: Space, cfg: dict, seed: int | None = None, existing: list[dict] | None = None) -> dict:
    """초기 설계 전체: 실험 수 결정 → 설계점 → 반복점 → 실행 순서. 기존 데이터가 충분하면 생략을 권한다."""
    n_init = initial_count(cfg, space.d)
    ex = [x for x in (existing or []) if space.in_bounds(x)]
    Ze = np.array([space.encode(x) for x in ex]) if ex else None
    need = max(0, n_init - len(ex))
    coverage = coverage_report(space, Ze) if Ze is not None else None
    if ex and need == 0:
        return {"n_init": n_init, "existing": len(ex), "needed": 0, "skip_recommended": True, "points": [],
                "method": "기존 데이터로 대체(초기 설계 생략 권장)", "quality": _quality(space, Ze), "coverage": coverage,
                "seed": seed}
    g = generate(space, need, seed, Ze)
    items = [{"params": x, "source": "initial"} for x in g["points"]]
    rep = cfg["budget"].get("replicates", 0)
    rp = replicate_point(space, g["points"])
    if rep and rp is not None:
        items += [{"params": dict(rp), "source": "replicate"} for _ in range(rep)]
    items = run_order(space, items, np.random.default_rng(g["seed"]))
    return {"n_init": n_init, "existing": len(ex), "needed": need, "skip_recommended": False, "points": items,
            "method": g["method"], "quality": g["quality"], "coverage": coverage, "seed": g["seed"],
            "replicate_point": rp}


def coverage_report(space: Space, Z: np.ndarray) -> dict:
    """기존 점이 공간을 고르게 덮었는지: 가장 큰 빈 공간(무작위 점에서 가장 가까운 기존 점까지 최대 거리)."""
    rng = np.random.default_rng(0)
    probe = space.sample(3000, rng)
    d = np.sqrt(((probe[:, None, :] - Z[None, :, :]) ** 2).sum(-1)).min(1) / math.sqrt(max(1, space.d))
    gap = float(d.max())
    return {"largest_gap": round(gap, 3), "mean_gap": round(float(d.mean()), 3),
            "even": gap < 0.35, "message": "공간을 비교적 고르게 덮고 있습니다." if gap < 0.35
            else "비어 있는 영역이 있습니다. 부족한 수만큼 기존 점에서 먼 곳을 보충하는 것을 권장합니다."}
