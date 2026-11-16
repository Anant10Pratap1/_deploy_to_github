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

Keep the single call for now, because the truncation and partial-failure risks that motivated
splitting are handled (Batch C: validation, partial-prefix fallback, fallback chain, deadline,
cache). Revisit **only if real-provider testing (not yet done, needs your approval) shows**:

* the 14 sections do not fit `LLM_MAX_OUTPUT_TOKENS` in the languages you sell, or
* partial readings occur on more than a few percent of requests.

If so, the move is *grouped* calls (Birth Profile + Lagna + Personality as the free group; the
remaining sections in two or three groups), reusing the existing validator per group. It is a
contained change to `report_service.generate_report`: `llm_guard.check_reading` already takes the
expected sections as a parameter.

## What was tested (and what was not)

* Section matching, ordering, empty-section and partial-prefix logic, for every provider finish reason,
  including translated headings: `tests/test_llm_hardening.py`, `tests/test_llm_reports.py` (scripted
  model replies; **no real model called**).
* "Every section individually" in the sense of *one real model producing each of the 14 sections* is
  **NOT RUN**. It needs your approval and a spend cap (proposal in the bug register, O3).
