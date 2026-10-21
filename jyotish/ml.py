"""
Small, dependency-light machine-learning toolkit (numpy only).

Why these particular tools, and not a big model
-----------------------------------------------
Astrology has almost no ground-truth labels.  A user typically provides
one chart (their own) and a handful of self-ratings.  A flexible model
trained on that would simply memorise it.  So every learner here is:

  * anchored on a classical prior (the rules of the texts),
  * shrunk hard toward that prior (ridge / Beta pseudo-counts),
  * guarded by leave-one-out cross-validation, so learned corrections are
    only switched on when they demonstrably beat the prior on held-out
    labels, and
  * explicit about its sample size, so the reader can see how little (or
    how much) it learned from.

Contents: sigmoid/standardise helpers, closed-form ridge, leave-one-out
CV, Beta-posterior reliability, kNN chart similarity, permutation test
for event-timing claims, and Brier/calibration utilities.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np


def sigmoid(x):
    x = np.clip(x, -50.0, 50.0)
    return 1.0 / (1.0 + np.exp(-x))


def ridge_fit(X: np.ndarray, y: np.ndarray, lam: float) -> np.ndarray:
    """argmin ||y - Xw||^2 + lam ||w||^2  (closed form, lam > 0)."""
    X = np.atleast_2d(np.asarray(X, float))
    y = np.asarray(y, float).reshape(-1)
    d = X.shape[1]
    if lam <= 0:
        raise ValueError("lam must be > 0")
    # dual form when n < d (cheaper and exact): w = X^T (X X^T + lam I)^-1 y
    n = X.shape[0]
    if n < d:
        return X.T @ np.linalg.solve(X @ X.T + lam * np.eye(n), y)
    return np.linalg.solve(X.T @ X + lam * np.eye(d), X.T @ y)


def loo_mse_ridge(X: np.ndarray, r: np.ndarray, lam: float) -> Tuple[float, float]:
    """
    Leave-one-out MSE of (a) predicting residual 0 (the prior) and
    (b) the shrunk ridge correction. Returns (mse_prior, mse_model).
    Needs n >= 3 to mean anything.
    """
    X = np.atleast_2d(np.asarray(X, float))
    r = np.asarray(r, float).reshape(-1)
    n = len(r)
    if n < 3:
        return float(np.mean(r ** 2)), float("inf")
    e0, e1 = 0.0, 0.0
    for i in range(n):
        m = np.ones(n, bool)
        m[i] = False
        # intercept + ridge on centred features
        mu = X[m].mean(axis=0)
        off = r[m].mean() * (m.sum() / (m.sum() + 2.0))
        w = ridge_fit(X[m] - mu, r[m] - off, lam)
        pred = off + (X[i] - mu) @ w
        e0 += r[i] ** 2
        e1 += (r[i] - pred) ** 2
    return e0 / n, e1 / n


def select_lambda(X: np.ndarray, r: np.ndarray, grid=(4.0, 16.0, 64.0, 256.0)) -> Tuple[float, float]:
    """
    Pick the ridge strength with the lowest leave-one-out error, using the
    closed-form LOO residual  e_i / (1 - H_ii)  (no refitting).  X and r
    should already be centred.  Returns (lambda, loo_mse).
    """
    X = np.atleast_2d(np.asarray(X, float))
    r = np.asarray(r, float).reshape(-1)
    n, d = X.shape
    best = (grid[-1], float("inf"))
    for lam in grid:
        if n < d:
            K = X @ X.T
            A = np.linalg.inv(K + lam * np.eye(n))
            H = K @ A
        else:
            H = X @ np.linalg.solve(X.T @ X + lam * np.eye(d), X.T)
        res = r - H @ r
        denom = np.clip(1.0 - np.diag(H), 1e-6, None)
        mse = float(np.mean((res / denom) ** 2))
        if mse < best[1]:
            best = (lam, mse)
    return best


class Standardizer:
    def __init__(self) -> None:
        self.mu: Optional[np.ndarray] = None
        self.sd: Optional[np.ndarray] = None

    def fit(self, X: np.ndarray) -> "Standardizer":
        X = np.atleast_2d(np.asarray(X, float))
        self.mu = X.mean(axis=0)
        sd = X.std(axis=0)
        self.sd = np.where(sd < 1e-9, 1.0, sd)
        return self

    def transform(self, X: np.ndarray) -> np.ndarray:
        return (np.atleast_2d(np.asarray(X, float)) - self.mu) / self.sd


# ----------------------------------------------------------------------
# Beta posterior (rule reliability)
# ----------------------------------------------------------------------

class Beta:
    """Beta(a, b) with a hits/misses update and a normal-approx 90% interval."""

    def __init__(self, a: float = 3.0, b: float = 3.0, hits: int = 0, misses: int = 0) -> None:
        self.a0, self.b0 = a, b
        self.hits, self.misses = hits, misses

    def update(self, outcome: bool) -> None:
        if outcome:
            self.hits += 1
        else:
            self.misses += 1

    @property
    def n(self) -> int:
        return self.hits + self.misses

    @property
    def mean(self) -> float:
        a, b = self.a0 + self.hits, self.b0 + self.misses
        return a / (a + b)

    def interval(self, z: float = 1.645) -> Tuple[float, float]:
        a, b = self.a0 + self.hits, self.b0 + self.misses
        m = a / (a + b)
        sd = math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1.0)))
        return max(0.0, m - z * sd), min(1.0, m + z * sd)

    def to_dict(self) -> Dict:
        return {"a0": self.a0, "b0": self.b0, "hits": self.hits, "misses": self.misses}

    @classmethod
    def from_dict(cls, d: Dict) -> "Beta":
        return cls(d.get("a0", 3.0), d.get("b0", 3.0), d.get("hits", 0), d.get("misses", 0))


# ----------------------------------------------------------------------
# kNN similarity
# ----------------------------------------------------------------------

def knn(query: np.ndarray, X: np.ndarray, k: int = 5) -> List[Tuple[int, float]]:
    """Indices and distances of the k nearest rows of X (Euclidean on standardised data)."""
    X = np.atleast_2d(np.asarray(X, float))
    if X.shape[0] == 0:
        return []
    sc = Standardizer().fit(X)
    Z = sc.transform(X)
    q = sc.transform(np.asarray(query, float))[0]
    d = np.sqrt(((Z - q) ** 2).sum(axis=1))
    idx = np.argsort(d, kind="stable")[:k]
    return [(int(i), float(d[i])) for i in idx]


# ----------------------------------------------------------------------
# Permutation test for event-timing claims
# ----------------------------------------------------------------------

def window_hit_rate(event_days: Sequence[float], windows: Sequence[Tuple[float, float]]) -> float:
    if not event_days:
        return 0.0
    hit = 0
    for e in event_days:
        if any(a <= e < b for a, b in windows):
            hit += 1
    return hit / len(event_days)


def permutation_pvalue(event_days: Sequence[float], windows: Sequence[Tuple[float, float]],
                       span: Tuple[float, float], n_perm: int = 2000,
                       seed: int = 0) -> Dict[str, float]:
    """
    Do the predicted windows capture the user's real life events more
    often than random dates would?  Events are replaced by uniform random
    dates over `span` n_perm times.  Returns observed rate, null mean and
    a one-sided p-value with the +1 correction.  Also reports the share
    of the span the windows cover (a window set covering 80% of the
    timeline will 'hit' by default - the null mean shows that).
    """
    rng = np.random.default_rng(seed)
    obs = window_hit_rate(event_days, windows)
    lo, hi = span
    n = len(event_days)
    ge = 0
    nulls = []
    for _ in range(n_perm):
        sim = rng.uniform(lo, hi, size=n)
        r = window_hit_rate(sim.tolist(), windows)
        nulls.append(r)
        if r >= obs - 1e-12:
            ge += 1
    cover = sum(max(0.0, min(b, hi) - max(a, lo)) for a, b in windows) / max(hi - lo, 1e-9)
    return {"observed": obs, "null_mean": float(np.mean(nulls)),
            "p_value": (ge + 1.0) / (n_perm + 1.0), "coverage": min(1.0, cover), "n_events": n}


def brier(p: Sequence[float], y: Sequence[float]) -> float:
    p = np.asarray(p, float)
    y = np.asarray(y, float)
    return float(np.mean((p - y) ** 2))
