# Sanatan Drishti — precision, ML and per-person RAG

This document describes the "deep layer" added on top of the existing engine
(`astro.py`, `astro_service.py`, `report_service.py`, `agent_graph.py`). The deep
layer is purely additive: if anything in it fails, charts, reports and chat
behave as they did before and the failure is logged.

## 1. Astronomical precision (`jyotish/precision.py`)

| Item | Method |
|---|---|
| Obliquity | IAU 2006 mean obliquity + nutation in obliquity → true obliquity |
| Nutation | 63-term IAU 1980 series (Meeus Table 22.A), Δψ and Δε |
| Sidereal time | IAU 2006 GMST (Earth Rotation Angle + polynomial); apparent = GMST + Δψ·cos ε |
| Ayanamsa | Lahiri as defined in the Swiss Ephemeris: 23.245524743° at JD 2435553.5, carried forward by IAU 2006 precession; *true* ayanamsa = mean + Δψ |
| Rahu (mean node) | Δψ added so it cancels against the true ayanamsa exactly as the planets do |
| Ascendant / MC | from apparent sidereal time and true obliquity |
| ΔT | Espenak–Meeus polynomials (including the 1000–1800 branches) |
| Boundaries | `cell_index()` works in cell units so 40.0° is always the start of Rohini (never the previous nakshatra); all signs, nakshatras, padas, vargas use it |

What changed in the engine's output: the old linear ayanamsa was about 1–1.8″ off and
the Ascendant did not include nutation (up to ≈17″). Both are now corrected. Planet
longitudes themselves still come from astropy.

## 2. Jyotish layers (`jyotish/`)

* `core.py` – dignity, friendships, aspects, karakas; `from_engine_chart` adapts engine output.
* `vargas.py` – D1–D60 (Parashari rules). `dasha.py` – 3-level Vimshottari.
* `strength.py` – an *indicative* 0–1 planet strength (dignity, uchcha, dig, kendra,
  naisargika, cheshta, drik, combustion). It is **not** a full Shadbala.
* `features.py` – 110 numeric chart features.
* `traits.py` – 14 traits (leadership, dominance, self-respect, envy/competitiveness, …)
  with classical rule weights turned into 0–1 scores.
* `timing.py` – dasha relevance blended with Jupiter/Saturn double-transit scoring, per life
  area (career, marriage, wealth, education, children, relocation) → month windows.
* `insights.py` – dominant planets, relationship profile, career fields, birth-time sensitivity,
  astronomy audit; renders report sections.
* `ephem_approx.py` – Keplerian transit positions for forecasting (≤0.2° vs the engine).

## 3. The machine learning (`ml.py`, `traits.py`, `learning.py`)

Astrology has almost no ground truth, so the learner is deliberately conservative:

1. A **classical prior** produces each trait score.
2. A **closed-form ridge correction** is fitted to the prior's residuals from labelled charts,
   with the ridge strength chosen by leave-one-out CV.
3. The correction is switched on **only if** its LOO error beats the prior by ≥15 %.
4. A population offset is applied only after **≥ 8 distinct labelled charts**; feature-level
   deltas only after **≥ 12**. The offset is capped at ±0.30.
5. One person's self-ratings never move the population model. For *their own* chart,
   `learning.personalize` blends their ratings (weight 0.6) and labels the result
   "partly self-reported".

Other tools: Beta(3,3) rule reliability (`record_outcome`), kNN similar-chart lookup,
a permutation-test **backtest** (`jyotish/backtest.py`) that asks "do the predicted windows
capture your real life events more often than random dates?".

### Teaching it
The demo page shows a "Teach the model" panel after a chart is computed
(`POST /api/trait-feedback`). Labels are stored in `<ML dir>/labels.jsonl`, de-duplicated
per chart, and the model retrains (throttled). ML dir = `$SD_ML_DIR`, else
`<dirname of DATABASE_PATH>/ml` (the Docker volume `/data/ml`), else `./ml_data`.
The owner's own seed profile lives in `ml_data/seed_profiles.local.json` and is **git-ignored**
(it contains birth data).

## 4. Per-person RAG (`rag/chart_index.py`, `deep.py`)

* Each computed chart gets `chart_id` = first 16 hex of sha256 of (name, date, time, place).
* The deep-analysis sections (and the finished written report) are registered under that id.
* `/chat` accepts `chart_id`. The agent puts that person's report extracts **first**, then
  the general Jyotish corpus. A topic router pins whole sections (a job question always gets
  the career section and the career windows) and TF-IDF fills the rest.
* A strict RULES block makes the model copy dates exactly, lead with the answer, and say once
  that timing is a traditional indication.
* A new agent tool `report_lookup(chart_id, question)` lets the agent query it explicitly.
* Cache: memory LRU + JSON files (7-day TTL, 300 files). `SD_CHART_CACHE=0` = memory only.

## 5. Tests

```
python tests/run_all_tests.py
```

stdlib `unittest`, needs only numpy. At the time of writing: 157 test methods,
≈235,000 checked inputs (random-chart symmetry/property tests, boundary sweeps, golden values
from 21 real engine charts, Meeus worked examples, ML guard-rail tests, stubbed integration
tests). "Checked cases" counts individual inputs asserted inside the methods.

`tests/test_astropy_oracle.py` cross-checks the precision core against astropy/erfa and
`pyswisseph`. It **auto-skips** when those are not installed; it was written but has not been
run yet. It will run inside the Docker image (astropy is a dependency), or install `pyswisseph`.

## 6. Honest limits

* ML cannot validate astrology from one chart. With few labels, output is the classical
  prior plus (for the owner) their own self-ratings.
* Timing windows are *traditional indications* from dasha + transits, not predictions.
  Use the backtest with real life events to see whether they beat chance for you.
* Birth-time sensitivity is real: the Navamsa lagna can change within ~1–2 minutes, the sign
  within ~10 minutes (the report states this per chart).
* Strength scores are indicative, not full Shadbala.
* Offline geocoder fallback coordinates (≈60 Indian cities) are approximate and flagged.
