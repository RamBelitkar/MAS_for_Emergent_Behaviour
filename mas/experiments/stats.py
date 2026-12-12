"""Statistics for condition comparisons (README_EXPERIMENT_PROTOCOL §6).

The unit of analysis is the run. Two-sample tests (Welch t, Mann-Whitney U), an effect size
(Hedges' g), a percentile bootstrap 95% CI of the difference in means with a seeded generator,
and Holm's step-down correction within a hypothesis family.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import stats as sps

from mas.rng import make_rng

Values = Sequence[float | None] | np.ndarray[Any, Any]


@dataclass(frozen=True)
class Comparison:
    metric: str
    a: str
    b: str
    n_a: int
    n_b: int
    mean_a: float
    mean_b: float
    diff: float  # mean_b - mean_a
    ci_low: float
    ci_high: float
    hedges_g: float | None
    welch_t: float | None
    welch_p: float | None
    mw_u: float | None
    mw_p: float | None
    p_holm: float | None = None


def _clean(xs: Values) -> np.ndarray:
    arr = np.asarray([x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))], float)
    return arr


def welch(a: Values, b: Values) -> tuple[float | None, float | None]:
    x, y = _clean(a), _clean(b)
    if len(x) < 2 or len(y) < 2:
        return None, None
    if np.var(x, ddof=1) == 0 and np.var(y, ddof=1) == 0:
        return (None, 1.0) if x.mean() == y.mean() else (math.copysign(math.inf, y.mean() - x.mean()), 0.0)
    r = sps.ttest_ind(y, x, equal_var=False)
    return float(r.statistic), float(r.pvalue)


def mann_whitney(a: Values, b: Values) -> tuple[float | None, float | None]:
    x, y = _clean(a), _clean(b)
    if len(x) < 1 or len(y) < 1:
        return None, None
    if np.all(np.concatenate([x, y]) == x[0]):
        return float(len(x) * len(y) / 2), 1.0
    r = sps.mannwhitneyu(y, x, alternative="two-sided", method="exact" if len(x) + len(y) <= 20 else "auto")
    return float(r.statistic), float(r.pvalue)


def hedges_g(a: Values, b: Values) -> float | None:
    x, y = _clean(a), _clean(b)
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        return None
    sp = math.sqrt(((n1 - 1) * np.var(x, ddof=1) + (n2 - 1) * np.var(y, ddof=1)) / (n1 + n2 - 2))
    if sp == 0:
        return None
    d = (y.mean() - x.mean()) / sp
    return float(d * (1 - 3 / (4 * (n1 + n2) - 9)))


def bootstrap_ci(
    a: Values, b: Values, *, n: int = 10_000, level: float = 0.95, seed: int = 0
) -> tuple[float, float]:
    """Percentile bootstrap CI of mean(b) - mean(a), resampling runs within each condition."""
    x, y = _clean(a), _clean(b)
    if len(x) == 0 or len(y) == 0:
        return math.nan, math.nan
    rng = make_rng(seed, "bootstrap")
    bx = x[rng.integers(0, len(x), size=(n, len(x)))].mean(axis=1)
    by = y[rng.integers(0, len(y), size=(n, len(y)))].mean(axis=1)
    d = by - bx
    lo, hi = np.quantile(d, [(1 - level) / 2, 1 - (1 - level) / 2])
    return float(lo), float(hi)


def holm(pvalues: Values) -> list[float | None]:
    """Holm-Bonferroni adjusted p-values (``None`` entries are left out of the family)."""
    idx = [i for i, p in enumerate(pvalues) if p is not None]
    m = len(idx)
    order = sorted(idx, key=lambda i: pvalues[i])  # type: ignore[arg-type,return-value]
    out: list[float | None] = [None] * len(pvalues)
    running = 0.0
    for rank, i in enumerate(order):
        p = float(pvalues[i])  # type: ignore[arg-type]
        running = max(running, min(1.0, (m - rank) * p))
        out[i] = running
    return out


def compare(metric: str, a_name: str, a: Values, b_name: str, b: Values, *, seed: int = 0) -> Comparison:
    x, y = _clean(a), _clean(b)
    lo, hi = bootstrap_ci(x, y, seed=seed)
    t, tp = welch(x, y)
    u, up = mann_whitney(x, y)
    return Comparison(
        metric=metric,
        a=a_name,
        b=b_name,
        n_a=len(x),
        n_b=len(y),
        mean_a=float(x.mean()) if len(x) else math.nan,
        mean_b=float(y.mean()) if len(y) else math.nan,
        diff=float(y.mean() - x.mean()) if len(x) and len(y) else math.nan,
        ci_low=lo,
        ci_high=hi,
        hedges_g=hedges_g(x, y),
        welch_t=t,
        welch_p=tp,
        mw_u=u,
        mw_p=up,
    )


def with_holm(comps: list[Comparison]) -> list[Comparison]:
    """Holm over the Welch p-values of one family."""
    adj = holm([c.welch_p for c in comps])
    return [Comparison(**{**c.__dict__, "p_holm": p}) for c, p in zip(comps, adj, strict=True)]
