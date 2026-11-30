"""모듈 5: 대리모델 — Gaussian Process (numpy/scipy 구현).

- 커널: Matérn 5/2 + 변수별 길이척도(ARD). 입력은 [0, 1] 정규화, 출력은 평균 0·분산 1로 표준화.
- 하이퍼파라미터: 사전분포를 건 MAP 추정(L-BFGS-B, 여러 시작점).
  길이척도 사전분포는 BoTorch 기본값처럼 차원에 비례해 커지는 LogNormal(√2 + ½·log D, √3).
  반복점으로 추정한 노이즈가 있으면 노이즈 사전분포의 중심으로 쓴다.
- 검증: leave-one-out(닫힌 식) R², RMSE, 95 % 예측구간 포함률.
BoTorch/PyTorch 대신 직접 구현한 이유: 설치 용량(수 GB)을 늘리지 않고 start.bat 한 번으로 설치되게 하기 위함."""
from __future__ import annotations

import math

import numpy as np
from scipy.linalg import cho_factor, cho_solve, solve_triangular
from scipy.optimize import minimize
from scipy.stats import norm

JITTER = 1e-8


def matern52(A: np.ndarray, B: np.ndarray, ls: np.ndarray, var: float) -> np.ndarray:
    d = (A[:, None, :] - B[None, :, :]) / ls
    r = np.sqrt(np.maximum((d * d).sum(-1), 0.0))
    s5 = math.sqrt(5.0) * r
    return var * (1.0 + s5 + 5.0 / 3.0 * r * r) * np.exp(-s5)


class GP:
    """단일 결과값 GP. fit(X, y) 후 predict(X) → (평균, 표준편차) (y 와 같은 단위)."""

    def __init__(self, noise_prior: float | None = None, restarts: int = 3, seed: int = 0):
        self.noise_prior = noise_prior  # 표준화 전 단위의 노이즈 표준편차 추정값
        self.restarts, self.seed = restarts, seed
        self.theta = None

    # ---- 사전분포 포함 음의 로그 사후확률 ----
    def _unpack(self, th):
        D = self.X.shape[1]
        return np.exp(th[:D]), math.exp(th[D]), math.exp(th[D + 1])

    def _nlp(self, th):
        ls, var, noise = self._unpack(th)
        n, D = self.X.shape
        K = matern52(self.X, self.X, ls, var) + (noise + JITTER) * np.eye(n)
        try:
            L = np.linalg.cholesky(K)
        except np.linalg.LinAlgError:
            return 1e10
        a = cho_solve((L, True), self.ys)
        nll = 0.5 * self.ys @ a + np.log(np.diag(L)).sum() + 0.5 * n * math.log(2 * math.pi)
        mu_l, sd_l = math.sqrt(2) + 0.5 * math.log(D), math.sqrt(3)
        lp = (((th[:D] - mu_l) / sd_l) ** 2).sum() / 2                     # 길이척도
        lp += (th[D] / 1.0) ** 2 / 2                                        # 신호 분산 ~ LogNormal(0, 1)
        lp += ((th[D + 1] - self._noise_mu) / self._noise_sd) ** 2 / 2      # 노이즈 분산
        return nll + lp

    def fit(self, X: np.ndarray, y: np.ndarray, theta: np.ndarray | None = None) -> "GP":
        X, y = np.asarray(X, float), np.asarray(y, float)
        self.X = X
        self.ym = float(y.mean())
        self.ysd = float(y.std()) if len(y) > 1 and y.std() > 1e-12 else 1.0
        self.ys = (y - self.ym) / self.ysd
        n, D = X.shape
        if self.noise_prior and self.noise_prior > 0:
            self._noise_mu, self._noise_sd = 2 * math.log(max(self.noise_prior / self.ysd, 1e-3)), 0.5
        else:
            self._noise_mu, self._noise_sd = math.log(1e-2), 2.0
        if theta is not None:
            self.theta = np.asarray(theta, float)
        else:
            rng = np.random.default_rng(self.seed)
            starts = [np.r_[np.full(D, math.sqrt(2) + 0.5 * math.log(D)) - 1.0, 0.0, self._noise_mu]]
            starts += [np.r_[rng.normal(math.log(0.5), 0.7, D), rng.normal(0, 0.5), rng.normal(self._noise_mu, 1)]
                       for _ in range(self.restarts - 1)]
            bounds = [(math.log(1e-2), math.log(1e2))] * D + [(math.log(1e-2), math.log(1e2)), (math.log(1e-6), math.log(2.0))]
            best = None
            for s in starts:
                s = np.clip(s, [b[0] for b in bounds], [b[1] for b in bounds])
                try:
                    r = minimize(self._nlp, s, method="L-BFGS-B", bounds=bounds, options={"maxiter": 200})
                except (ValueError, np.linalg.LinAlgError):
                    continue
                if best is None or r.fun < best.fun:
                    best = r
            self.theta = best.x if best is not None else starts[0]
        self._factor()
        return self

    def _factor(self):
        ls, var, noise = self._unpack(self.theta)
        self.ls, self.var, self.noise = ls, var, noise
        n = len(self.X)
        K = matern52(self.X, self.X, ls, var) + (noise + JITTER) * np.eye(n)
        try:
            self.L = np.linalg.cholesky(K)
        except np.linalg.LinAlgError:
            self.L = np.linalg.cholesky(K + 1e-6 * np.eye(n))
        self.alpha = cho_solve((self.L, True), self.ys)

    def with_data(self, X: np.ndarray, y: np.ndarray) -> "GP":
        """하이퍼파라미터는 그대로 두고 데이터만 바꾼 새 GP(배치 제안의 가상 결과용)."""
        g = GP(self.noise_prior)
        g._noise_mu, g._noise_sd = self._noise_mu, self._noise_sd
        g.X, g.ym, g.ysd = np.asarray(X, float), self.ym, self.ysd
        g.ys = (np.asarray(y, float) - self.ym) / self.ysd
        g.theta = self.theta
        g._factor()
        return g

    def predict(self, Xs: np.ndarray, include_noise: bool = False) -> tuple[np.ndarray, np.ndarray]:
        Xs = np.atleast_2d(np.asarray(Xs, float))
        Ks = matern52(Xs, self.X, self.ls, self.var)
        mu = Ks @ self.alpha
        v = solve_triangular(self.L, Ks.T, lower=True)
        var = np.maximum(self.var - (v * v).sum(0), 1e-12) + (self.noise if include_noise else 0.0)
        return mu * self.ysd + self.ym, np.sqrt(var) * self.ysd

    @property
    def noise_sd(self) -> float:
        return math.sqrt(self.noise) * self.ysd

    @property
    def lengthscales(self) -> np.ndarray:
        return self.ls

    def loo(self) -> dict:
        """leave-one-out 예측(닫힌 식)과 지표. 값은 y 와 같은 단위."""
        n = len(self.X)
        Kinv = cho_solve((self.L, True), np.eye(n))
        dg = np.diag(Kinv)
        mu = self.ys - self.alpha / dg
        sd = np.sqrt(1.0 / dg)
        y = self.ys * self.ysd + self.ym
        pm, ps = mu * self.ysd + self.ym, sd * self.ysd
        ss_res = float(((y - pm) ** 2).sum())
        ss_tot = float(((y - y.mean()) ** 2).sum())
        r2 = 1 - ss_res / ss_tot if ss_tot > 1e-12 else 0.0
        cover = float(np.mean(np.abs(y - pm) <= 1.96 * ps))
        return {"y": y.tolist(), "pred": pm.tolist(), "sd": ps.tolist(), "r2": round(r2, 4),
                "rmse": round(math.sqrt(ss_res / n), 6), "coverage": round(cover, 3), "n": n}


# ---------------- 획득함수 보조 ----------------
def log_ei(mu: np.ndarray, sd: np.ndarray, best: float) -> np.ndarray:
    """수치적으로 안정적인 log Expected Improvement (LogEI)."""
    sd = np.maximum(sd, 1e-12)
    z = (mu - best) / sd
    out = np.empty_like(z)
    hi = z > -6
    out[hi] = np.log(np.maximum(sd[hi] * (z[hi] * norm.cdf(z[hi]) + norm.pdf(z[hi])), 1e-300))
    zl = z[~hi]  # 꼬리: log(φ(z)) − log(z²) 근사
    out[~hi] = np.log(sd[~hi]) - 0.5 * zl * zl - 0.5 * math.log(2 * math.pi) - 2 * np.log(-zl)
    return out


def prob_ge(mu, sd, thr):
    return norm.sf((thr - mu) / np.maximum(sd, 1e-12))
