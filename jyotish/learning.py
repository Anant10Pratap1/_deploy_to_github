"""
Persistent learning state: labelled charts, trait model, rule reliability.

Where it lives
--------------
$SD_ML_DIR if set, else <folder of DATABASE_PATH>/ml (so in Docker it is
on the persistent /data volume and survives rebuilds), else ./ml_data.

Files
-----
labels.jsonl        one JSON object per labelled chart (chart snapshot +
                    ratings + source + time)           [append-only]
trait_model.json    the fitted TraitModel
reliability.json    Beta posteriors per classical rule
seed_profiles.local.json   optional owner profile(s), copied in once;
                    gitignored because it holds personal birth data.

Nothing here talks to the network.
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import features as F, ml, traits

_LOCK = threading.RLock()


def ml_dir() -> str:
    explicit = os.environ.get("SD_ML_DIR")
    if explicit:
        return explicit
    db = os.environ.get("DATABASE_PATH")
    if db:
        return os.path.join(os.path.dirname(db) or ".", "ml")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ml_data")


def _p(name: str) -> str:
    return os.path.join(ml_dir(), name)


def _chart_snapshot(chart: Dict) -> Dict:
    return {"asc": chart["asc"],
            "planets": {p: {"lon": b["lon"], "speed": b.get("speed"), "retro": b["retro"]}
                        for p, b in chart["planets"].items()}}


def add_label(chart: Dict, ratings: Dict[str, float], source: str = "user_feedback",
              chart_id: Optional[str] = None, weight: float = 1.0) -> Dict:
    """Append a labelled chart (ratings: trait -> 0..1). Unknown traits are rejected."""
    bad = [k for k in ratings if k not in traits.TRAITS]
    if bad:
        raise ValueError(f"unknown trait(s): {bad}")
    for k, v in ratings.items():
        if not 0.0 <= float(v) <= 1.0:
            raise ValueError(f"rating for {k} must be within 0..1")
    rec = {"t": time.time(), "source": source, "chart_id": chart_id, "weight": weight,
           "chart": _chart_snapshot(chart), "ratings": ratings}
    with _LOCK:
        os.makedirs(ml_dir(), exist_ok=True)
        try:
            with open(_p("labels.jsonl"), "r", encoding="utf-8") as fh:
                if sum(1 for _ in fh) >= MAX_LABEL_LINES:
                    raise ValueError("label store is full")
        except OSError:
            pass
        with open(_p("labels.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
    return rec


def load_labels() -> List[Dict]:
    """All stored labels; for records with a chart_id only the newest one counts."""
    raw = _read_labels()
    last: Dict[str, int] = {}
    for i, rec in enumerate(raw):
        cid = rec.get("chart_id")
        if cid:
            last[cid] = i
    return [rec for i, rec in enumerate(raw) if not rec.get("chart_id") or last[rec["chart_id"]] == i]


MAX_LABEL_LINES = 20000


def _read_labels() -> List[Dict]:
    out: List[Dict] = []
    try:
        with open(_p("labels.jsonl"), "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue
    except OSError:
        pass
    return out


def load_seeds() -> List[Dict]:
    """Owner seed profiles: [{'name','chart','ratings','source'}]"""
    paths = [_p("seed_profiles.local.json")]
    if not os.environ.get("SD_ML_DIR"):          # an explicit directory is authoritative
        paths.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                  "ml_data", "seed_profiles.local.json"))
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data.get("profiles", [])
        except (OSError, ValueError):
            continue
    return []


def training_samples() -> List[Tuple[Dict, Dict[str, float]]]:
    samples: List[Tuple[Dict, Dict[str, float]]] = []
    for s in load_seeds():
        samples.append((s["chart"], s["ratings"]))
    for rec in load_labels():
        samples.append((rec["chart"], rec["ratings"]))
    return samples


def retrain(save: bool = True) -> Dict:
    """Refit the trait model from seeds + stored labels. Returns the fit report."""
    with _LOCK:
        model = traits.TraitModel()
        report = model.fit(training_samples())
        if save:
            try:
                model.save(_p("trait_model.json"))
            except OSError:
                pass
        _cache["model"] = model
        return {"n_samples": len(training_samples()), "traits": report}


_cache: Dict[str, object] = {}
_last_retrain = [0.0]


def retrain_throttled(min_interval: float = 30.0) -> Dict:
    """retrain(), but at most once per `min_interval` seconds (public endpoints call this)."""
    with _LOCK:
        now = time.time()
        if now - _last_retrain[0] < min_interval:
            return {"n_samples": len(training_samples()), "traits": {}, "throttled": True}
        _last_retrain[0] = now
        return retrain()


def get_model() -> traits.TraitModel:
    with _LOCK:
        m = _cache.get("model")
        if m is None:
            m = traits.TraitModel.load(_p("trait_model.json"))
            if m.n_labels.sum() == 0 and training_samples():
                retrain(save=False)
                m = _cache["model"]
            _cache["model"] = m
        return m   # type: ignore[return-value]


# ----------------------------------------------------------------------
# Rule reliability
# ----------------------------------------------------------------------

def _load_rel() -> Dict[str, ml.Beta]:
    try:
        with open(_p("reliability.json"), "r", encoding="utf-8") as fh:
            return {k: ml.Beta.from_dict(v) for k, v in json.load(fh).items()}
    except (OSError, ValueError):
        return {}


def record_outcome(rule_id: str, hit: bool) -> Dict:
    """Record whether a classical rule's claim held for a real person."""
    with _LOCK:
        rel = _load_rel()
        b = rel.setdefault(rule_id, ml.Beta())
        b.update(bool(hit))
        os.makedirs(ml_dir(), exist_ok=True)
        with open(_p("reliability.json"), "w", encoding="utf-8") as fh:
            json.dump({k: v.to_dict() for k, v in rel.items()}, fh)
        lo, hi = b.interval()
        return {"rule": rule_id, "mean": b.mean, "lo90": lo, "hi90": hi, "n": b.n}


def reliability(rule_id: str) -> Dict:
    b = _load_rel().get(rule_id, ml.Beta())
    lo, hi = b.interval()
    return {"rule": rule_id, "mean": b.mean, "lo90": lo, "hi90": hi, "n": b.n}


# ----------------------------------------------------------------------
# kNN over everything we have seen
# ----------------------------------------------------------------------

def similar_charts(chart: Dict, k: int = 3) -> List[Dict]:
    """Nearest labelled charts by standardised feature distance (with their self-ratings)."""
    recs = [{"chart": s["chart"], "ratings": s["ratings"], "name": s.get("name", "seed")}
            for s in load_seeds()] + \
           [{"chart": r["chart"], "ratings": r["ratings"], "name": r.get("chart_id") or "feedback"}
            for r in load_labels()]
    if len(recs) < 2:
        return []
    X = np.array([F.to_vector(F.extract(r["chart"]), traits.FEATURE_ORDER) for r in recs])
    q = np.array([F.to_vector(F.extract(chart), traits.FEATURE_ORDER)])
    return [{"name": recs[i]["name"], "distance": d, "ratings": recs[i]["ratings"]}
            for i, d in ml.knn(q, X, k)]


# ----------------------------------------------------------------------
# Personalisation: a user's own ratings of their own chart
# ----------------------------------------------------------------------

def chart_signature(chart: Dict) -> str:
    """Stable id of a chart: lagna + Sun + Moon longitudes at 0.01 degree."""
    return "{:.2f}|{:.2f}|{:.2f}".format(chart["asc"], chart["planets"]["Sun"]["lon"],
                                         chart["planets"]["Moon"]["lon"])


def own_ratings(chart: Dict, tol: float = 0.05) -> Dict[str, float]:
    """Average of all ratings stored for (essentially) this very chart."""
    sig = chart_signature(chart)
    a0, s0, m0 = (float(x) for x in sig.split("|"))
    acc: Dict[str, List[float]] = {}
    pools = [(s["chart"], s["ratings"]) for s in load_seeds()] + \
            [(r["chart"], r["ratings"]) for r in load_labels()]
    for ch, rt in pools:
        try:
            if abs(ch["asc"] - a0) < tol and abs(ch["planets"]["Sun"]["lon"] - s0) < tol \
               and abs(ch["planets"]["Moon"]["lon"] - m0) < tol:
                for k, v in rt.items():
                    acc.setdefault(k, []).append(float(v))
        except (KeyError, TypeError):
            continue
    return {k: sum(v) / len(v) for k, v in acc.items()}


SELF_REPORT_WEIGHT = 0.6


def personalize(chart: Dict) -> Dict[str, Dict]:
    """
    Trait scores for this chart: population model, blended with the
    person's own ratings of themselves where they exist. Each trait says
    where its number came from.
    """
    pred = get_model().predict(chart)
    own = own_ratings(chart)
    for k, v in pred.items():
        v["model_score"] = v["score"]
        if k in own:
            v["self_report"] = own[k]
            v["score"] = (1 - SELF_REPORT_WEIGHT) * v["model_score"] + SELF_REPORT_WEIGHT * own[k]
            v["band"] = traits.band(v["score"])
            v["source"] = "classical rules blended with your own rating"
        else:
            v["source"] = "classical rules" + (" + learned calibration" if v["learned_shift"] else "")
    return pred
