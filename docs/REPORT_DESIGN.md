# Report design: 14 sections — one model call, or fourteen?

## What "14 reports" is today

`plans.ALL_SECTIONS` lists **14 sections** of **one report**: Birth Profile, Lagna / Ascendant,
Personality, Present Life, Future / Destiny Themes, Karma Yoga / Life Purpose, Career, Wealth,
Marriage, Family, Spiritual / Sanatan Guidance, Cautions, Strengths and Potential, Dasha. The free plan
gets the first three. The calculated parts (chart, kundli, dasha table, numerology, yogas, timing) are
produced by Python with no model. A single model call writes the interpretation of all sections from
the calculated facts.

The business, FAQ and pricing pages say "**14 reports**". That wording promises something different
from what the product delivers (14 sections of one reading). I have **not** changed the marketing
copy: which claim you want to make is your decision. Options, cheapest first:

1. Reword to "a 14-section report" (accurate today; no engineering).
2. Keep "14 reports" and make it true by exposing each section as its own endpoint/result (needs the
   orchestrated design below).

## Evaluation: one call vs. orchestrated per-section calls

| | One call (current) | Fourteen separate calls | Orchestrated (e.g. 4 grouped calls) |
|---|---|---|---|
| Latency | one wait, 20–60 s typical (**not measured against a real provider**) | slowest section decides; parallel is fast but hits provider rate limits | in between |
| Cost | lowest: facts block sent once | highest: facts block sent 14× (input tokens ×14) | ~4× input |
| Failure blast radius | one truncation loses the tail; **now handled**: a clean prefix is shown with a notice, otherwise next model | one failure loses one section; retry just that one | one group |
| Consistency between sections | best (model sees the whole picture) | worst; sections can contradict each other | good within a group |
| Validation | all sections checked by number in one pass (`llm_guard`) | per-section length/format checks are trivial | per group |
| Token limit risk | highest, esp. Indic scripts | none | low |
| Marketing "14 reports" | misleading | true | arguable |

## Recommendation

Stage 2 kept the single call, because the truncation and partial-failure risks that motivated
splitting are handled (Batch C: validation, partial-prefix fallback, fallback chain, deadline,
cache). **Update after the live test (next section): the one real report was slow and partial, so
moving to grouped calls is the recommended first item of Stage 3.** The original criteria for moving were:

* the 14 sections do not fit `LLM_MAX_OUTPUT_TOKENS` in the languages you sell, or
* partial readings occur on more than a few percent of requests.

If so, the move is *grouped* calls (Birth Profile + Lagna + Personality as the free group; the
remaining sections in two or three groups), reusing the existing validator per group. It is a
contained change to `report_service.generate_report`: `llm_guard.check_reading` already takes the
expected sections as a parameter.

## Evidence from the one live test (Stage 2)

One real English report on the deployed site (single 14-section call, 11,097 input tokens):

| Attempt | Model | Result |
|---|---|---|
| 1 | `gemini-3.6-flash` (primary) | timed out at 45 s (504) |
| 2 | `gemini-3.5-flash` | timed out at 45 s (504) |
| 3, 4 | `gemini-2.0-flash`, `gemini-2.0-flash-lite` | 404, model not available |
| later | remaining budget of 6 s and 5 s | rejected by Google, 400 (deadline under 10 s) |
| final | `gemini-3.5-flash-lite` | answered after 175 s in total: 11 of 14 sections, 1,703 output tokens; served as a partial reading with a notice |

What this shows: the partial-reading fallback worked as designed (the customer got a clean prefix of
sections plus a notice, not an error), but a one-call report is **slow** (well over 45 s) on the
better models. That is the evidence the criterion above asked for, so grouped parallel calls are now
recommended for Stage 3. Stage 2's code fix only widens the time allowance for reports (100 s per attempt,
220 s total), drops the dead models from the default chain and refuses attempts that cannot succeed.
It does not make a report faster. This is one sample, not a rate.

## Implemented after that evidence

The report is now written as **three parallel calls** (sections 1–5, 6–10, 11–14; see `report_service.split_groups`).
Each call gets the same chart facts, writes only its slice, and is judged on its own by `llm_guard.check_reading`.
The slices are joined and renumbered 1–14. A slice no model can finish leaves a named gap and the rest is still
served with the notice; if every slice fails, the chart-only fallback is used as before. The free plan (3 sections)
is never split. `REPORT_PARALLEL_GROUPS=1` returns to one call. Cost: about three times the input tokens and three
simultaneous Gemini requests per report. **Measured speed-up: NOT YET MEASURED** (tests use scripted models).

## What was tested (and what was not)

* Section matching, ordering, empty-section and partial-prefix logic, for every provider finish reason,
  including translated headings: `tests/test_llm_hardening.py`, `tests/test_llm_reports.py` (scripted
  model replies; **no real model called**).
* "Every section individually" in the sense of *one real model producing each of the 14 sections* is
  **NOT RUN**. It needs your approval and a spend cap (proposal in the bug register, O3).
