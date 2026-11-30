"""모듈 7(종료 판단)·8(결과 해석): 최적 조건/Pareto, 수렴, 변수 중요도, 부분 의존도, 2D 등고선,
모델 진단, 운전 권장 범위, 확인 실험 판정."""
from __future__ import annotations

import math

import numpy as np

from .acquire import Acq, _num, effective_params, fit_models, predict_original
from .gp import log_ei
from .space import Space, outcome_inverse


def _satisfies(cfg: dict, outcomes: dict) -> bool:
    for o in cfg["outcomes"]:
        if o["role"] != "constraint":
            continue
        v = _num((outcomes or {}).get(o["name"]))
        if v is None:
            return False
        th = o["threshold"]
        if (th["op"] == ">=" and v < th["value"]) or (th["op"] == "<=" and v > th["value"]):
            return False
    return True


def _completed(space, runs):
    return [r for r in runs if r["status"] == "completed" and space.in_bounds(effective_params(r))]


def pareto_mask(Y: np.ndarray) -> np.ndarray:
    """최대화 기준 지배되지 않는 점."""
    n = len(Y)
    keep = np.ones(n, bool)
    for i in range(n):
        if not keep[i]:
            continue
        dom = (Y >= Y[i]).all(1) & (Y > Y[i]).any(1)
        if dom.any():
            keep[i] = False
    return keep


def hypervolume(Y: np.ndarray, ref: np.ndarray, rng=None) -> float:
    """최대화 기준 hypervolume. 2목표는 정확히, 3목표 이상은 몬테카를로."""
    Y = Y[(Y > ref).all(1)]
    if len(Y) == 0:
        return 0.0
    Y = Y[pareto_mask(Y)]
    if Y.shape[1] == 2:
        P = Y[np.argsort(-Y[:, 0])]
        hv, prev = 0.0, ref[1]
        for a, b in P:
            if b > prev:
                hv += (a - ref[0]) * (b - prev)
                prev = b
        return float(hv)
    rng = rng or np.random.default_rng(0)
    hi = Y.max(0)
    S = ref + rng.random((20000, Y.shape[1])) * (hi - ref)
    dom = np.zeros(len(S), bool)
    for y in Y:
        dom |= (S <= y).all(1)
    return float(dom.mean() * np.prod(hi - ref))


def analyze(space: Space, cfg: dict, runs: list[dict], fm: dict | None = None, rounds: list[list[int]] | None = None) -> dict:
    """분석 대시보드 전체. rounds: 라운드(배치)별 run id 목록(완료 순서)."""
    fm = fm or fit_models(space, cfg, runs)
    objs = [o for o in cfg["outcomes"] if o["role"] == "objective"]
    done = _completed(space, runs)
    done.sort(key=lambda r: (r.get("completed_order") or r["id"]))
    out: dict = {"n_completed": len(done), "n_total": cfg["budget"]["total_runs"], "models": {}, "objectives": [o["name"] for o in objs]}
    for k, v in fm["info"].items():
        out["models"][k] = {kk: vv for kk, vv in v.items() if kk not in ("run_ids",)}
    out["noise"] = {k: v["raw"] for k, v in fm["noise"].items()}

    # ---- 최적 조건 / Pareto ----
    feas_runs = [r for r in done if _satisfies(cfg, r.get("outcomes")) and all(_num((r.get("outcomes") or {}).get(o["name"])) is not None for o in objs)]
    conv = []
    if len(objs) == 1:
        o = objs[0]
        sign = -1 if o["direction"] == "minimize" else 1
        best, best_run = None, None
        for r in done:
            v = _num((r.get("outcomes") or {}).get(o["name"]))
            if v is not None and _satisfies(cfg, r.get("outcomes")) and (best is None or sign * v > sign * best):
                best, best_run = v, r
            conv.append({"n": len(conv) + 1, "run_id": r["id"], "value": v, "best": best})
        out["best_measured"] = {"run_id": best_run["id"], "params": effective_params(best_run), "value": best,
                                "outcomes": best_run.get("outcomes")} if best_run else None
    else:
        sg = np.array([1.0 if o["direction"] == "maximize" else -1.0 for o in objs])
        Y = np.array([[float(r["outcomes"][o["name"]]) for o in objs] for r in feas_runs]) * sg \
            if feas_runs else np.zeros((0, len(objs)))  # 최대화 기준으로 부호를 맞춘 원래 값
        # 기준점: 설정값(받아들일 수 있는 최저 성능), 없으면 관측 최솟값 − 범위의 10 %
        ref = []
        for j, o in enumerate(objs):
            if "reference_point" in o:
                ref.append(o["reference_point"] * (1 if o["direction"] == "maximize" else -1))
            else:
                col = Y[:, j] if len(Y) else np.array([0.0])
                ref.append(float(col.min() - 0.1 * (col.max() - col.min() + 1e-9)))
        ref = np.array(ref)
        out["reference_point"] = {o["name"]: float(ref[j] * (1 if o["direction"] == "maximize" else -1)) for j, o in enumerate(objs)}
        mask = pareto_mask(Y) if len(Y) else np.zeros(0, bool)
        out["pareto"] = [{"run_id": r["id"], "params": effective_params(r), "outcomes": r.get("outcomes")}
                         for r, m in zip(feas_runs, mask) if m]
        idx = {r["id"]: i for i, r in enumerate(feas_runs)}
        for r in done:
            ids = [rr["id"] for rr in done[:len(conv) + 1] if rr["id"] in idx]
            hv = hypervolume(Y[[idx[i] for i in ids]], ref) if ids else 0.0
            conv.append({"n": len(conv) + 1, "run_id": r["id"], "value": None, "best": round(hv, 6)})
        out["metric"] = "hypervolume"
    out["convergence"] = conv

    # ---- 모델 기반 ----
    main = objs[0]["name"] if objs and objs[0]["name"] in fm["models"] else None
    if main:
        g = fm["models"][main]
        o = objs[0]
        rng = np.random.default_rng(0)
        pool = space.sample(2000, rng)
        pool = np.array([space.snap(z) for z in pool])
        pool = pool[[space.feasible(space.decode(z)) for z in pool]]
        cand = np.vstack([g.X, pool]) if len(pool) else g.X
        try:
            acq = Acq(space, cfg, fm, False, rng)
            p_ok = acq.p_ok
        except ValueError:
            p_ok = lambda Z: np.ones(len(Z))  # noqa: E731
        pok = p_ok(cand)
        mu, sd = g.predict(cand)
        score = np.where(pok >= 0.5, mu, -np.inf)
        zbest = cand[int(np.argmax(score))] if np.isfinite(score).any() else cand[int(np.argmax(mu))]
        pb = predict_original(o, g, zbest)
        out["best_predicted"] = {"params": space.decode(zbest), "outcome": main, **pb,
                                 "pi95": _pi(o, g, zbest)}
        out["partial_dependence"] = _pd(space, o, g, zbest, p_ok)
        out["contour"] = _contour(space, o, g, zbest, fm["info"][main]["importance"])
        out["importance"] = {k: v["importance"] for k, v in fm["info"].items() if v.get("status") == "ok"}
        out["stop"] = _stop(space, cfg, fm, done, g, o, zbest, rounds, conv, acq_pool=pool)
    else:
        out["stop"] = {"recommend_stop": False, "checks": [{"name": "모델", "met": False,
                                                            "detail": "목표 결과값이 있는 완료 실험이 3개 이상 필요합니다."}]}
    out["confirmation"] = _confirm(space, cfg, fm, runs)
    return out


def _pi(o, g, z):
    mu, sd = g.predict(z[None], include_noise=True)
    lo, hi = outcome_inverse(o, [mu[0] - 1.96 * sd[0], mu[0] + 1.96 * sd[0]])
    return [float(min(lo, hi)), float(max(lo, hi))]


def _pd(space: Space, o, g, zbest, p_ok, n: int = 25) -> list[dict]:
    """부분 의존도: 다른 변수는 최적점에 고정하고 한 변수만 바꾼다. 운전 권장 범위(최고 예측의 95 % 이상) 포함."""
    res = []
    best_mean = predict_original(o, g, zbest)["mean"]
    for p in space.params:
        a, b = space.slices[p["name"]]
        pts, labels = [], []
        if p["type"] == "categorical":
            for j, v in enumerate(p["values"]):
                z = zbest.copy()
                z[a:b] = 0
                z[a + j] = 1
                pts.append(z)
                labels.append(v)
        elif p["type"] == "discrete":
            for v in p["values"]:
                z = zbest.copy()
                z[a] = space._to_unit(p, float(v))
                pts.append(z)
                labels.append(v)
        else:
            for u in np.linspace(0, 1, n):
                z = zbest.copy()
                z[a] = u
                pts.append(z)
                labels.append(round(space.raw_from_unit(p, u), 6))
        Z = np.array(pts)
        mu, sd = g.predict(Z)
        means = [float(outcome_inverse(o, [m])[0]) for m in mu]
        lows = [float(outcome_inverse(o, [m - 1.96 * s])[0]) for m, s in zip(mu, sd)]
        highs = [float(outcome_inverse(o, [m + 1.96 * s])[0]) for m, s in zip(mu, sd)]
        lo_b, hi_b = [min(x, y) for x, y in zip(lows, highs)], [max(x, y) for x, y in zip(lows, highs)]
        # 운전 권장 범위: 예측 평균이 최적 예측의 95 % 수준 이상(최소화는 105 % 이하)이고 제약을 만족할 구간
        tol = 0.05 * abs(best_mean) if best_mean else 0.05
        pc = p_ok(Z)  # 제약 만족 확률이 0.5 이상인 곳만
        ok = [((m >= best_mean - tol) if o["direction"] == "maximize" else (m <= best_mean + tol)) and pc[i] >= 0.5
              for i, m in enumerate(means)]
        window = [labels[i] for i, k in enumerate(ok) if k]
        res.append({"name": p["name"], "type": p["type"], "unit": p.get("unit", ""), "x": labels, "mean": means,
                    "p_ok": [round(float(v), 3) for v in pc],
                    "lower": lo_b, "upper": hi_b, "best": space.decode(zbest).get(p["name"]),
                    "window": ([window[0], window[-1]] if window and p["type"] in ("continuous", "integer") else window)})
    return res


def _contour(space: Space, o, g, zbest, importance: dict, n: int = 21) -> dict | None:
    cont = [p for p in space.params if p["type"] in ("continuous", "integer", "discrete")]
    if len(cont) < 2:
        return None
    cont.sort(key=lambda p: -importance.get(p["name"], 0))
    px, py = cont[0], cont[1]
    ax, ay = space.slices[px["name"]][0], space.slices[py["name"]][0]
    us = np.linspace(0, 1, n)
    Z = np.repeat(zbest[None], n * n, 0)
    Z[:, ax] = np.tile(us, n)
    Z[:, ay] = np.repeat(us, n)
    mu, sd = g.predict(Z)
    mean = outcome_inverse(o, mu).reshape(n, n)
    unc = (outcome_inverse(o, mu + sd) - outcome_inverse(o, mu - sd)).reshape(n, n) / 2
    return {"x": {"name": px["name"], "unit": px.get("unit", ""), "values": [round(space.raw_from_unit(px, u), 6) for u in us]},
            "y": {"name": py["name"], "unit": py.get("unit", ""), "values": [round(space.raw_from_unit(py, u), 6) for u in us]},
            "mean": np.round(mean, 6).tolist(), "sd": np.round(np.abs(unc), 6).tolist(),
            "best": {px["name"]: space.decode(zbest)[px["name"]], py["name"]: space.decode(zbest)[py["name"]]}}


def _stop(space, cfg, fm, done, g, o, zbest, rounds, conv, acq_pool) -> dict:
    b = cfg["budget"]
    noise = fm["noise"].get(o["name"], {}).get("internal") or g.noise_sd
    checks = []
    checks.append({"name": "예산 소진", "met": len(done) >= b["total_runs"], "detail": f"완료 {len(done)} / 전체 {b['total_runs']}회"})
    k = b.get("stall_rounds", 3)
    stall = False
    if rounds and len(rounds) > k:
        pos = {c["run_id"]: i for i, c in enumerate(conv)}
        vals = []
        for ids in rounds:  # 라운드가 끝난 시점의 최고값(다목적은 hypervolume)
            idx = [pos[i] for i in ids if i in pos]
            if idx and conv[max(idx)]["best"] is not None:
                vals.append(conv[max(idx)]["best"])
        if len(vals) > k:
            imp = [abs(vals[i] - vals[i - 1]) for i in range(len(vals) - k, len(vals))]
            raw_noise = fm["noise"].get(o["name"], {}).get("raw") or abs(float(outcome_inverse(o, [g.ym + noise])[0] - outcome_inverse(o, [g.ym])[0]))
            stall = all(x < raw_noise for x in imp)
            checks.append({"name": "개선 정체", "met": stall, "detail": f"최근 {k}라운드 개선량 " + ", ".join(f"{x:.3g}" for x in imp) + f" (기준: 노이즈 표준편차 {raw_noise:.3g})"})
    if not any(c["name"] == "개선 정체" for c in checks):
        checks.append({"name": "개선 정체", "met": False, "detail": f"라운드가 {k + 1}개 이상 쌓이면 판단합니다."})
    if len(acq_pool):
        mu, sd = g.predict(acq_pool)
        best = float(g.predict(g.X)[0].max())
        ei = float(np.exp(log_ei(mu, sd, best)).max())
        checks.append({"name": "기대 개선 소진", "met": ei < 0.1 * noise,
                       "detail": f"최대 기대 개선량 {ei:.3g} (기준: 노이즈의 10 % = {0.1 * noise:.3g}, 내부 단위)"})
    _, sdb = g.predict(zbest[None])
    checks.append({"name": "최적점 확신", "met": float(sdb[0]) <= noise,
                   "detail": f"최적점 예측 표준편차 {float(sdb[0]):.3g} / 노이즈 {noise:.3g} (내부 단위)"})
    return {"recommend_stop": any(c["met"] for c in checks), "checks": checks}


def _confirm(space, cfg, fm, runs) -> list[dict]:
    """확인 실험: source = confirm 인 실험을 조건별로 묶어 평균이 95 % 예측구간 안인지 본다."""
    groups: dict = {}
    for r in runs:
        if r.get("source") == "confirm" and r["status"] == "completed":
            groups.setdefault(tuple(sorted((k, str(v)) for k, v in effective_params(r).items())), []).append(r)
    out = []
    for key, rs in groups.items():
        x = effective_params(rs[0])
        item = {"params": x, "n": len(rs), "results": {}}
        for o in cfg["outcomes"]:
            if o["role"] != "objective" or o["name"] not in fm["models"]:
                continue
            vals = [_num((r.get("outcomes") or {}).get(o["name"])) for r in rs]
            vals = [v for v in vals if v is not None]
            if not vals:
                continue
            g = fm["models"][o["name"]]
            z = space.encode(x)
            # 확인 실험 자신을 뺀 모델로 판정해야 공정하다
            keep = [i for i, rid in enumerate(fm["info"][o["name"]]["run_ids"]) if rid not in {r["id"] for r in rs}]
            gg = g.with_data(g.X[keep], (g.ys * g.ysd + g.ym)[keep]) if len(keep) >= 3 else g
            pi = _pi(o, gg, z)
            m = float(np.mean(vals))
            item["results"][o["name"]] = {"mean": m, "pi95": pi, "inside": pi[0] <= m <= pi[1],
                                          "advice": "모델 예측과 일치합니다." if pi[0] <= m <= pi[1]
                                          else "예측구간을 벗어났습니다. 데이터를 추가하고 1–2라운드 더 진행하는 것을 권장합니다."}
        out.append(item)
    return out
