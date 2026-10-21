"""
Trait model: classical prior  +  shrunk learned correction.

For each trait (leadership, self-respect, competitiveness/envy ...):

    raw(x)   = sum_i  w_i * feature_i(x)            (w_i: classical rule weights)
    prior(x) = sigmoid( 1.25 * (raw(x) - mu_raw) / sd_raw )
               mu_raw, sd_raw measured on 400 random-but-plausible charts,
               so prior = "where this chart sits relative to charts in
               general" (0.5 = typical, 0.9 = top ~10%).
    score(x) = clip( prior(x) + offset + (x - mu_x) . delta , 0, 1)

`offset` and `delta` are learned from labelled examples (self-ratings,
agree/disagree feedback) by ridge regression on the prior's residual:
heavily shrunk, and the feature part `delta` is only switched on when
leave-one-out CV beats the prior alone (needs >= 6 labels).  With one
label (your own chart) the population model deliberately does NOT move:
one person's self-description cannot be generalised to everyone else's
chart.  Instead the owner's own ratings are used for the owner's own
chart through `learning.personalize` (a blend of rule-based score and
self-report, labelled as such).  Population-level learning switches on
as distinct charts accumulate (>= 8 for a shift, >= 12 for feature
corrections).

Every score ships with its reasons (the top feature contributions) and
the learner's sample size so outputs can be audited.
"""

from __future__ import annotations

import json
import os
import random
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import features as F, ml, synth

# ----------------------------------------------------------------------
# Classical rule weights.  (feature, weight, reason shown to the user)
# ----------------------------------------------------------------------

TRAITS: Dict[str, Dict] = {
    "leadership": {
        "label": "Leadership & authority",
        "rules": [
            ("str_Sun", 1.4, "a strong Sun (natural significator of authority)"),
            ("Sun_kendra", 0.5, "Sun in an angular house"),
            ("Sun_dignified", 0.6, "Sun in own/exalted/moolatrikona sign"),
            ("sun_in_leo_aries", 0.5, "Sun in Leo or Aries"),
            ("str_Mars", 0.6, "a strong Mars (initiative, command)"),
            ("lagna_lord_str", 0.6, "a strong lagna lord"),
            ("house_1", 0.5, "a strong 1st house (self)"),
            ("house_10", 0.4, "a strong 10th house (public role)"),
            ("link_Sun_Mars", 0.5, "Sun-Mars connection"),
            ("Sun_dusthana", -0.5, "Sun placed in a 6/8/12 house"),
            ("Sun_debil", -0.8, "debilitated Sun"),
            ("elem_fire", 0.5, "fire-sign emphasis"),
            ("sun_sign_lord_str", 0.6, "the Sun's dispositor (ruler of its sign) is strong"),
        ]},
    "dominance": {
        "label": "Assertiveness & dominance",
        "rules": [
            ("str_Mars", 1.2, "a strong Mars (drive, assertion)"),
            ("Mars_kendra", 0.4, "Mars in an angular house"),
            ("mars_in_own_exalt", 0.6, "Mars in Aries, Scorpio or Capricorn"),
            ("fire_malefics", 0.6, "Sun/Mars in fire signs"),
            ("link_Sun_Mars", 0.6, "Sun-Mars connection"),
            ("lagna_fire", 0.4, "fire-sign lagna"),
            ("elem_fire", 0.5, "fire-sign emphasis"),
            ("benefic_balance", -0.6, "malefics stronger than benefics"),
            ("str_Saturn", 0.2, "firm Saturn (authority through control)"),
        ]},
    "self_respect": {
        "label": "Self-respect (swabhimana)",
        "rules": [
            ("str_Sun", 1.2, "a strong Sun (sense of self, honour)"),
            ("Sun_dignified", 0.6, "dignified Sun"),
            ("sun_in_leo_aries", 0.5, "Sun in Leo or Aries"),
            ("house_1", 0.4, "a strong 1st house"),
            ("lagna_fixed", 0.3, "fixed-sign lagna (firmness)"),
            ("mod_fixed", 0.4, "fixed-sign emphasis"),
            ("Sun_dusthana", -0.4, "Sun in a 6/8/12 house"),
            ("link_Sun_Rahu", -0.3, "Sun-Rahu connection (eclipse-type dilution)"),
            ("link_Sun_Saturn", -0.2, "Sun-Saturn connection"),
            ("sun_sign_lord_str", 0.6, "the Sun's dispositor (ruler of its sign) is strong"),
            ("lagna_lord_str", 0.4, "a strong lagna lord"),
        ]},
    "envy_competitiveness": {
        "label": "Competitiveness & envy",
        "rules": [
            ("str_Mars", 0.6, "a strong Mars (rivalry)"),
            ("link_Moon_Mars", 0.8, "Moon-Mars connection (restless, comparing mind)"),
            ("link_Moon_Rahu", 0.6, "Moon-Rahu connection"),
            ("link_Moon_Saturn", 0.4, "Moon-Saturn connection"),
            ("link_Mars_Saturn", 0.4, "Mars-Saturn connection"),
            ("Mars_dusthana", 0.4, "Mars in 6/8/12 (rival-oriented houses)"),
            ("house_6", 0.3, "an active 6th house (competition)"),
            ("Moon_dusthana", 0.4, "Moon in 6/8/12"),
            ("elem_water", 0.3, "water-sign emphasis (intense feeling)"),
            ("benefic_balance", -0.4, "weak benefic support"),
        ]},
    "ambition": {
        "label": "Ambition & drive for status",
        "rules": [
            ("str_Sun", 0.6, "strong Sun"), ("str_Mars", 0.6, "strong Mars"),
            ("house_10", 0.8, "strong 10th house"), ("house_11", 0.5, "strong 11th house"),
            ("str_Rahu", 0.6, "strong Rahu (appetite for more)"),
            ("Saturn_upachaya", 0.3, "Saturn in a growth house"),
            ("Mars_upachaya", 0.3, "Mars in a growth house"),
        ]},
    "emotional_sensitivity": {
        "label": "Emotional sensitivity",
        "rules": [
            ("str_Moon", 0.8, "a prominent Moon"), ("elem_water", 0.8, "water-sign emphasis"),
            ("Moon_dusthana", 0.3, "Moon in 6/8/12"), ("link_Moon_Rahu", 0.3, "Moon-Rahu"),
            ("link_Moon_Saturn", 0.3, "Moon-Saturn"),
        ]},
    "analytical": {
        "label": "Analytical intellect",
        "rules": [
            ("str_Mercury", 1.2, "strong Mercury"), ("Mercury_kendra", 0.3, "Mercury angular"),
            ("house_5", 0.5, "strong 5th house (intellect)"),
            ("link_Mercury_Jupiter", 0.4, "Mercury-Jupiter"), ("elem_air", 0.4, "air emphasis"),
            ("elem_earth", 0.3, "earth emphasis"),
        ]},
    "communication": {
        "label": "Communication & persuasion",
        "rules": [
            ("str_Mercury", 1.0, "strong Mercury"), ("house_3", 0.6, "strong 3rd house"),
            ("elem_air", 0.5, "air emphasis"), ("house_2", 0.3, "strong 2nd house (speech)"),
        ]},
    "discipline": {
        "label": "Discipline & persistence",
        "rules": [
            ("str_Saturn", 1.0, "strong Saturn"), ("mod_fixed", 0.6, "fixed-sign emphasis"),
            ("elem_earth", 0.5, "earth emphasis"), ("Saturn_kendra", 0.4, "Saturn angular"),
            ("Saturn_dignified", 0.5, "dignified Saturn"), ("house_10", 0.3, "strong 10th"),
        ]},
    "creativity_romance": {
        "label": "Creativity & romantic expression",
        "rules": [
            ("str_Venus", 1.0, "strong Venus"), ("house_5", 0.6, "strong 5th house"),
            ("Venus_kendra", 0.3, "Venus angular"), ("elem_water", 0.3, "water emphasis"),
            ("elem_air", 0.3, "air emphasis"), ("link_Mars_Venus", 0.4, "Venus-Mars"),
            ("link_Moon_Venus", 0.3, "Moon-Venus"),
        ]},
    "spirituality": {
        "label": "Spiritual / philosophical inclination",
        "rules": [
            ("str_Ketu", 0.5, "prominent Ketu"), ("str_Jupiter", 0.8, "strong Jupiter"),
            ("house_9", 0.7, "strong 9th house"), ("house_12", 0.6, "strong 12th house"),
            ("house_8", 0.3, "strong 8th house (occult depth)"),
        ]},
    "risk_taking": {
        "label": "Risk-taking & boldness",
        "rules": [
            ("str_Mars", 0.7, "strong Mars"), ("str_Rahu", 0.6, "strong Rahu"),
            ("mod_movable", 0.4, "movable-sign emphasis"), ("elem_fire", 0.5, "fire emphasis"),
            ("link_Mars_Rahu", 0.6, "Mars-Rahu"),
        ]},
    "nurturance": {
        "label": "Nurturing & caring",
        "rules": [
            ("str_Moon", 0.7, "strong Moon"), ("str_Jupiter", 0.6, "strong Jupiter"),
            ("benefic_balance", 0.6, "benefic-dominant chart"), ("house_4", 0.5, "strong 4th"),
            ("elem_water", 0.3, "water emphasis"),
        ]},
    "independence": {
        "label": "Independence & self-reliance",
        "rules": [
            ("house_1", 0.6, "strong 1st house"), ("str_Sun", 0.6, "strong Sun"),
            ("str_Mars", 0.4, "strong Mars"), ("house_7", -0.3, "dominant 7th (reliance on partner)"),
            ("mod_movable", 0.3, "movable emphasis"), ("lagna_lord_str", 0.5, "strong lagna lord"),
        ]},
}

TRAIT_NAMES = list(TRAITS)
FEATURE_ORDER = F.names()
_IDX = {n: i for i, n in enumerate(FEATURE_ORDER)}

for _t in TRAITS.values():                       # fail at import, not at runtime
    for _f, _w, _why in _t["rules"]:
        assert _f in _IDX, f"unknown feature {_f}"

_W = np.zeros((len(TRAIT_NAMES), len(FEATURE_ORDER)))
for _ti, _tn in enumerate(TRAIT_NAMES):
    for _f, _w, _why in TRAITS[_tn]["rules"]:
        _W[_ti, _IDX[_f]] = _w

_POP: Dict[str, np.ndarray] = {}


def population(n: int = 400, seed: int = 20261020) -> Dict[str, np.ndarray]:
    """Feature matrix of n random plausible charts + per-trait raw mean/sd (cached)."""
    if _POP:
        return _POP
    rng = random.Random(seed)
    X = np.array([F.to_vector(F.extract(synth.random_chart(rng)), FEATURE_ORDER) for _ in range(n)])
    raw = X @ _W.T
    _POP.update({"X": X, "mu_x": X.mean(axis=0), "mu_raw": raw.mean(axis=0),
                 "sd_raw": np.where(raw.std(axis=0) < 1e-9, 1.0, raw.std(axis=0))})
    return _POP


def prior_scores(x: np.ndarray) -> np.ndarray:
    pop = population()
    raw = _W @ x
    return ml.sigmoid(1.25 * (raw - pop["mu_raw"]) / pop["sd_raw"])


def explain(trait: str, feats: Dict[str, float], top: int = 4) -> List[Dict]:
    """Largest positive/negative rule contributions for this chart (feature*weight)."""
    out = []
    for f, w, why in TRAITS[trait]["rules"]:
        v = feats[f]
        c = w * v
        if abs(c) > 1e-6:
            out.append({"feature": f, "weight": w, "value": round(v, 3),
                        "contribution": c, "reason": why})
    out.sort(key=lambda d: -abs(d["contribution"]))
    return out[:top]


def band(score: float) -> str:
    if score >= 0.8:
        return "very strong"
    if score >= 0.62:
        return "strong"
    if score >= 0.4:
        return "moderate"
    if score >= 0.22:
        return "mild"
    return "low"


# ----------------------------------------------------------------------
# Learner
# ----------------------------------------------------------------------

class TraitModel:
    LAMBDA_OFFSET = 3.0     # pseudo-observations shrinking the offset toward 0
    LAMBDA_DELTA = 8.0      # ridge strength on the feature correction
    MIN_FOR_OFFSET = 8      # distinct labelled charts before ANY population-level shift is applied
    MIN_FOR_DELTA = 12      # labels needed before feature corrections are considered
    REQUIRED_GAIN = 0.85    # LOO error must fall to <= 85% of the prior-only error
    MAX_ABS_OFFSET = 0.30   # a learned correction can never exceed this

    def __init__(self) -> None:
        d = len(FEATURE_ORDER)
        t = len(TRAIT_NAMES)
        self.offset = np.zeros(t)
        self.delta = np.zeros((t, d))
        self.use_delta = np.zeros(t, bool)
        self.n_labels = np.zeros(t, int)
        self.loo = {}

    # -- prediction ----------------------------------------------------
    def predict_vector(self, x: np.ndarray) -> np.ndarray:
        pop = population()
        pr = prior_scores(x)
        corr = self.offset + np.where(self.use_delta, self.delta @ (x - pop["mu_x"]), 0.0)
        return np.clip(pr + corr, 0.0, 1.0)

    def predict(self, chart: Dict) -> Dict[str, Dict]:
        feats = F.extract(chart)
        x = np.array(F.to_vector(feats, FEATURE_ORDER))
        pr = prior_scores(x)
        sc = self.predict_vector(x)
        out = {}
        for i, tn in enumerate(TRAIT_NAMES):
            out[tn] = {
                "label": TRAITS[tn]["label"],
                "score": float(sc[i]),
                "prior": float(pr[i]),
                "learned_shift": float(sc[i] - pr[i]),
                "band": band(float(sc[i])),
                "n_labels": int(self.n_labels[i]),
                "reasons": explain(tn, feats),
            }
        return out

    # -- training ------------------------------------------------------
    def fit(self, samples: List[Tuple[Dict, Dict[str, float]]]) -> Dict:
        """
        samples: [(chart, {trait: rating 0..1}), ...]. Ratings may be
        partial per sample. Refits from scratch and returns a report.
        """
        pop = population()
        report = {}
        self.offset[:] = 0.0
        self.delta[:] = 0.0
        self.use_delta[:] = False
        self.n_labels[:] = 0
        for ti, tn in enumerate(TRAIT_NAMES):
            rows, ys = [], []
            for chart, ratings in samples:
                if tn in ratings and ratings[tn] is not None:
                    rows.append(F.to_vector(F.extract(chart), FEATURE_ORDER))
                    ys.append(float(ratings[tn]))
            n = len(ys)
            self.n_labels[ti] = n
            if n == 0:
                continue
            X = np.array(rows)
            y = np.array(ys)
            r = y - np.array([prior_scores(x)[ti] for x in X])
            off = float(r.sum() / (n + self.LAMBDA_OFFSET))
            off = float(np.clip(off, -self.MAX_ABS_OFFSET, self.MAX_ABS_OFFSET))
            # One person's self-ratings say little about everyone else's chart (and
            # people rate themselves generously), so no population shift is applied
            # until enough distinct charts are labelled. The residual is still reported.
            if n < self.MIN_FOR_OFFSET:
                rep = {"n": n, "offset": 0.0, "candidate_offset": off,
                       "mean_residual": float(r.mean()), "delta_enabled": False,
                       "status": f"collecting data ({n}/{self.MIN_FOR_OFFSET} charts needed)"}
                report[tn] = rep
                continue
            self.offset[ti] = off
            rep = {"n": n, "offset": off, "mean_residual": float(r.mean()), "delta_enabled": False}
            if n >= self.MIN_FOR_DELTA:
                Xc = X - pop["mu_x"]
                lam, _ = ml.select_lambda(Xc, r - r.mean())
                e0, e1 = ml.loo_mse_ridge(Xc, r, lam)
                rep.update({"loo_mse_prior": float(e0), "loo_mse_model": float(e1), "lambda": lam})
                if e1 < self.REQUIRED_GAIN * e0:
                    w = ml.ridge_fit(Xc, r - off, lam)
                    self.delta[ti] = w
                    self.use_delta[ti] = True
                    rep["delta_enabled"] = True
            report[tn] = rep
        self.loo = report
        return report

    # -- persistence ---------------------------------------------------
    def to_dict(self) -> Dict:
        return {"version": 1, "features": FEATURE_ORDER, "traits": TRAIT_NAMES,
                "offset": self.offset.tolist(), "delta": self.delta.tolist(),
                "use_delta": self.use_delta.tolist(), "n_labels": self.n_labels.tolist(),
                "report": self.loo}

    @classmethod
    def from_dict(cls, d: Dict) -> "TraitModel":
        m = cls()
        if d.get("features") != FEATURE_ORDER or d.get("traits") != TRAIT_NAMES:
            return m                       # schema changed: start clean rather than misapply
        m.offset = np.array(d["offset"], float)
        m.delta = np.array(d["delta"], float)
        m.use_delta = np.array(d["use_delta"], bool)
        m.n_labels = np.array(d["n_labels"], int)
        m.loo = d.get("report", {})
        return m

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh)
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str) -> "TraitModel":
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return cls.from_dict(json.load(fh))
        except (OSError, ValueError, KeyError):
            return cls()
