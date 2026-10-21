"""
Backtest: did the timing windows coincide with the person's REAL events?

Give it a chart and dated life events (marriage, a job change, ...). For
each theme it rebuilds the monthly scores for the whole period from age
`start_age` to the last event, takes the same top-quintile windows the
forecast uses, and asks whether the events fall inside them more often
than random dates would (permutation test, ml.permutation_pvalue).

This is the honest way to find out whether the timing layer is any good
for a given person. With only a few events, no p-value can be impressive;
the function says so rather than dressing it up.

Usage:
    from jyotish import backtest
    backtest.run(chart, [("marriage", date(2021, 11, 20)), ("career", date(2019, 7, 1))])
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Dict, List, Sequence, Tuple

from . import ml, timing


def _day(d) -> float:
    if isinstance(d, datetime):
        d = d.date()
    return float(d.toordinal())


def run(chart: Dict, events: Sequence[Tuple[str, date]], start_age: float = 16.0,
        n_perm: int = 3000, top_quantile: float = 0.8) -> Dict:
    birth = chart["birth"]
    start = datetime(birth.year + int(start_age), birth.month, 1)
    out: Dict[str, Dict] = {}
    by_area: Dict[str, List[date]] = {}
    for area, d in events:
        if area not in timing.AREAS:
            raise ValueError(f"unknown area {area!r}; choose from {sorted(timing.AREAS)}")
        by_area.setdefault(area, []).append(d)
    for area, dates in by_area.items():
        last = max(dates)
        months = (last.year - start.year) * 12 + (last.month - start.month) + 2
        if months < 12:
            out[area] = {"status": "skipped", "reason": "events too close to the start age"}
            continue
        rows = timing.scan(chart, area, start, months)
        wins = timing.windows(rows, top_quantile=top_quantile, max_windows=10 ** 6)
        spans = [(_day(w["start"]), _day(w["end"]) + 1.0) for w in wins]
        res = ml.permutation_pvalue([_day(d) for d in dates], spans,
                                    (_day(start), _day(last) + 30.0), n_perm=n_perm)
        res["n_windows"] = len(wins)
        n = res["n_events"]
        if n < 5:
            res["verdict"] = (f"Only {n} event(s): far too few for any statistical conclusion. "
                              "Treat the hit rate as an anecdote.")
        elif res["p_value"] < 0.05:
            res["verdict"] = "Events fell in the predicted windows more often than chance (p < 0.05)."
        else:
            res["verdict"] = "No evidence that the windows beat chance for these events."
        out[area] = res
    return out
