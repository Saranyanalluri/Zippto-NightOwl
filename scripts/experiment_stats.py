"""Assigned-user inference and economic contrasts for P6."""

from math import expm1, log, sqrt
from statistics import fmean, variance

import numpy as np
from scipy import stats


def welch_components(effect, vt, vc, nt, nc, *, alpha=0.05):
    """Provide Welch inference from the two contributions to mean variance."""
    if min(nt, nc) < 2:
        raise ValueError("Welch inference requires at least two assigned users per arm")
    variance_of_difference = vt + vc
    if not variance_of_difference:
        # With two constant samples the t statistic has no sampling variance.
        return {"effect": float(effect), "standard_error": 0.0, "df": None, "t": None,
                "ci_lower": float(effect), "ci_upper": float(effect), "p_value": None}
    se = sqrt(variance_of_difference)
    df = variance_of_difference**2 / (vt**2 / (nt - 1) + vc**2 / (nc - 1))
    critical = stats.t.isf(alpha / 2, df)
    return {"effect": float(effect), "standard_error": se, "df": float(df), "t": float(effect / se),
            "ci_lower": float(effect - critical * se), "ci_upper": float(effect + critical * se),
            "p_value": float(2 * stats.t.sf(abs(effect / se), df))}


def difference(treatment, control):
    treatment, control = np.asarray(treatment), np.asarray(control)
    nt, nc = len(treatment), len(control)
    if min(nt, nc) < 2:
        raise ValueError("At least two users per arm are required")
    mt, mc = float(treatment.mean()), float(control.mean())
    vt, vc = float(treatment.var(ddof=1)), float(control.var(ddof=1))
    return {"treatment_n": nt, "control_n": nc, "treatment_mean": mt, "control_mean": mc,
            "treatment_variance": vt, "control_variance": vc,
            **welch_components(mt - mc, vt / nt, vc / nc, nt, nc)}


def relative_lift(result):
    mt, mc = result["treatment_mean"], result["control_mean"]
    if mc <= 0:
        return {"percent": None, "ci_lower_percent": None, "ci_upper_percent": None,
                "log_ratio_standard_error": None, "reason": "nonpositive control mean"}
    if mt <= 0:
        return {"percent": 100 * (mt / mc - 1), "ci_lower_percent": None, "ci_upper_percent": None,
                "log_ratio_standard_error": None, "reason": "nonpositive treatment mean prevents log-ratio inference"}
    nt, nc = result["treatment_n"], result["control_n"]
    log_ratio = log(mt / mc)
    inference = welch_components(log_ratio, result["treatment_variance"] / (nt * mt**2),
                                 result["control_variance"] / (nc * mc**2), nt, nc)
    return {"percent": 100 * (mt / mc - 1),
            "ci_lower_percent": 100 * expm1(inference["ci_lower"]),
            "ci_upper_percent": 100 * expm1(inference["ci_upper"]),
            "log_ratio_standard_error": inference["standard_error"], "reason": None}


def bootstrap_night_orders(treatment, control, *, replicates=20_000, seed=20260928, batch_size=512):
    """Resample users by arm via their exact integer count histogram."""
    if replicates < 1 or batch_size < 1:
        raise ValueError("Positive bootstrap size and batch size are required")
    arrays = [np.asarray(arm) for arm in (treatment, control)]
    if any(not len(arm) or arm.dtype.kind not in "iu" or np.any(arm < 0) for arm in arrays):
        raise ValueError("Expected nonempty vectors of nonnegative integer user counts")
    arm_streams = [np.random.default_rng(s) for s in np.random.SeedSequence(seed).spawn(2)]
    histograms = [np.unique(arm, return_counts=True) for arm in arrays]
    absolute, relative = [], []
    invalid = 0
    for offset in range(0, replicates, batch_size):
        length = min(batch_size, replicates - offset)
        t, c = [
            (rng.multinomial(len(arm), counts / len(arm), size=length) @ values) / len(arm)
            for rng, arm, (values, counts) in zip(arm_streams, arrays, histograms)
        ]
        absolute.extend(t - c)
        valid = c > 0
        invalid += int((~valid).sum())
        relative.extend(100 * (t[valid] / c[valid] - 1))
    abs_lower, abs_upper = (float(value) for value in np.percentile(absolute, (2.5, 97.5)))
    # A relative percentile interval conditional on positive denominators can
    # hide undefined replicates, so withhold it if any such draws occur.
    bounds = [None, None] if invalid else [float(value) for value in np.percentile(relative, (2.5, 97.5))]
    return {"replicates": replicates, "seed": seed, "batch_size": batch_size,
            "absolute_standard_error": float(np.std(absolute, ddof=1)) if replicates > 1 else None,
            "absolute_ci_95": [abs_lower, abs_upper], "relative_ci_95_percent": bounds,
            "undefined_relative_replicates": invalid}


def sample_ratio_mismatch(treatment_n, control_n, expected_treatment_share):
    if min(treatment_n, control_n) < 0 or treatment_n + control_n == 0 or not 0 < expected_treatment_share < 1:
        raise ValueError("Counts and expected treatment share are invalid")
    total = treatment_n + control_n
    expected = (total * expected_treatment_share, total * (1 - expected_treatment_share))
    x2 = sum((observed - want)**2 / want for observed, want in zip((treatment_n, control_n), expected))
    return {"expected_treatment_share": expected_treatment_share, "expected_counts": list(expected),
            "observed_treatment_share": treatment_n / total, "chi_square": x2, "df": 1,
            "p_value": float(stats.chi2.sf(x2, 1)),
            "exact_binomial_p_value": float(stats.binomtest(treatment_n, total, expected_treatment_share).pvalue)}


def standardized_difference(t, c):
    result = difference(t, c)
    sd = sqrt((result["treatment_variance"] + result["control_variance"]) / 2)
    return {"treatment_mean": result["treatment_mean"], "control_mean": result["control_mean"],
            "treatment_sd": sqrt(result["treatment_variance"]), "control_sd": sqrt(result["control_variance"]),
            "smd": result["effect"] / sd if sd else (0.0 if not result["effect"] else None)}


def holm(p_values):
    """Sequential Holm family-wise adjustment in the original metric order."""
    adjusted = [None] * len(p_values)
    available = sorted((float(p), index) for index, p in enumerate(p_values) if p is not None)
    prior = 0.0
    for rank, (p, index) in enumerate(available):
        if not 0 <= p <= 1:
            raise ValueError("p-values must be between zero and one")
        prior = max(prior, min(1.0, (len(p_values) - rank) * p))
        adjusted[index] = prior
    return adjusted


def ratio_of_effects(numerator_t, numerator_c, denominator_t, denominator_c, denominator_result):
    """Ratio of two ITT differences with user-level covariance retained."""
    numerator_t, numerator_c = np.asarray(numerator_t), np.asarray(numerator_c)
    denominator_t, denominator_c = np.asarray(denominator_t), np.asarray(denominator_c)
    if len(numerator_t) != len(denominator_t) or len(numerator_c) != len(denominator_c):
        raise ValueError("Ratio components must be paired within each arm")
    denom = denominator_result["effect"]
    if denominator_result["ci_lower"] <= 0 <= denominator_result["ci_upper"] or denom <= 0:
        return {"estimate": None, "ci_lower": None, "ci_upper": None,
                "reason": "incremental night orders not separated from zero on the positive side"}
    estimate = float((numerator_t.mean() - numerator_c.mean()) / denom)
    nt, nc = len(numerator_t), len(numerator_c)
    variance_terms = ((numerator_t - estimate * denominator_t).var(ddof=1) / nt / denom**2,
                      (numerator_c - estimate * denominator_c).var(ddof=1) / nc / denom**2)
    interval = welch_components(estimate, *variance_terms, nt, nc)
    return {"estimate": estimate, "standard_error": interval["standard_error"],
            "ci_lower": interval["ci_lower"], "ci_upper": interval["ci_upper"], "reason": None}


def ratio_of_totals(gmv_t, gmv_c, orders_t, orders_c):
    """Contrast gross GMV per order with user-cluster delta residuals."""
    mt, mc = orders_t.mean(), orders_c.mean()
    if min(mt, mc) <= 0:
        return None
    rt, rc = gmv_t.mean() / mt, gmv_c.mean() / mc
    st = (gmv_t - rt * orders_t).var(ddof=1) / len(orders_t) / mt**2
    sc = (gmv_c - rc * orders_c).var(ddof=1) / len(orders_c) / mc**2
    return {"treatment_mean": float(rt), "control_mean": float(rc),
            **welch_components(rt - rc, st, sc, len(orders_t), len(orders_c))}


def cuped(treatment, control, pre_treatment, pre_control):
    """Supplementary precision check using a pooled within-arm pre-slope."""
    centered_t = pre_treatment - pre_treatment.mean()
    centered_c = pre_control - pre_control.mean()
    sxx = centered_t @ centered_t + centered_c @ centered_c
    if not sxx:
        return None
    theta = float((centered_t @ (treatment - treatment.mean()) +
                   centered_c @ (control - control.mean())) / sxx)
    center = (pre_treatment.sum() + pre_control.sum()) / (len(pre_treatment) + len(pre_control))
    adjusted = difference(treatment - theta * (pre_treatment - center),
                          control - theta * (pre_control - center))
    return {"pre_period_slope": theta, **adjusted}


def independent_welch(treatment, control):
    """Cross-check from stdlib moments and the SciPy independent-sample API."""
    t, c = [int(value) for value in treatment], [int(value) for value in control]
    check = stats.ttest_ind(t, c, equal_var=False, alternative="two-sided")
    interval = check.confidence_interval()
    nt, nc = len(t), len(c)
    mt, mc = fmean(t), fmean(c)
    st, sc = variance(t) / nt, variance(c) / nc
    if min(mt, mc) <= 0:
        relative = [None, None]
    else:
        a, b = st / mt**2, sc / mc**2
        df = (a + b)**2 / (a*a / (nt-1) + b*b / (nc-1)) if a + b else np.inf
        half = stats.t.ppf(0.975, df) * sqrt(a + b)
        relative = [100 * ((mt / mc) * np.exp(-half) - 1), 100 * ((mt / mc) * np.exp(half) - 1)]
    return {"effect": mt - mc, "standard_error": sqrt(st + sc), "df": float(check.df),
            "ci_95": [float(interval.low), float(interval.high)], "p_value": float(check.pvalue),
            "relative_ci_95_percent": [None if x is None else float(x) for x in relative]}


def check_secondary_welch(treatment, control, result):
    """Confirm monetary and binary Welch tests against the separate test API."""
    if result["standard_error"] == 0:
        return bool(np.all(treatment == treatment[0]) and np.all(control == control[0]) and result["p_value"] is None)
    check = stats.ttest_ind(np.asarray(treatment, dtype=float), np.asarray(control, dtype=float), equal_var=False)
    interval = check.confidence_interval()
    return bool(np.allclose(
        [result["t"], result["df"], result["p_value"], result["ci_lower"], result["ci_upper"]],
        [check.statistic, check.df, check.pvalue, interval.low, interval.high], rtol=1e-8, atol=1e-12,
    ))
