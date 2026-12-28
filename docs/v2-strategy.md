# Value Screener V2

V2 is the live strategy layer used by the weekly workflow. It keeps the existing
data providers, sector cache, catalyst classifier, analyst writer, and email
report, while changing the selection policy based on the first live cohorts.

## Why V2 exists

The first tracked cohorts showed that the original composite could allow a stock
with very weak valuation to qualify when technical/quality scores were high.
They also showed weak early results from very fresh declines, while older
dislocations that had begun to stabilize performed better. V2 converts those
observations into explicit eligibility and ranking rules without fitting dozens
of new parameters to a small sample.

## V2 funnel

1. Detect a dislocation using the existing pullback/RSI candidate generator.
2. Require sufficient, usable valuation evidence.
3. Require a blended valuation score of at least 60/100.
4. Require normalized financial-health coverage and the existing quality floor.
5. Keep the structural-catalyst veto, market-cap floor, and earnings blackout.
6. Rank eligible names with the existing composite weights, but use a technical
   score that rewards dislocation plus stabilization rather than extreme
   oversold conditions alone.
7. Treat 70+ as a strong candidate, 62-69.9 as a candidate, and below 62 as a
   near-miss/non-selection.
8. Log every post-pullback candidate, not only selected picks.

## Technical score

The V2 technical score is 0-100 and contains four components:

- Dislocation (30): grows from the 10% pullback floor and caps near 35%.
- Decline maturity (25): fresh declines under 30 sessions receive no maturity
  credit; the score ramps up through roughly 120 sessions.
- RSI stability (25): rewards the 40-65 recovery/neutral zone rather than making
  ever-lower RSI automatically better.
- Stabilization (20): rewards positive trailing-20-session movement first,
  then price holding above the 50-day average.

The pullback/RSI screen still creates the opportunity set. The V2 score decides
whether that dislocation looks investable rather than simply severe.

## Valuation eligibility

A stock must have:

- value score >= 60/100; and
- at least three usable value-evidence metrics from earnings yield, FCF yield,
  EV/EBITDA, P/B, P/S, sector-relative valuation, or P/E vs history.

Analyst upside can still inform the blended valuation score, but it does not
count toward the minimum evidence coverage.

## Quality handling

V2 normalizes quality over numeric observations that are actually available.
This avoids treating an unavailable metric such as yfinance interest coverage as
an automatic failure. The familiar 0-9 health score is retained for display.

## Outcome measurement

New outcomes use the first trading close on or after each target horizon
(7/30/90/180 days), rather than using the price on whatever later weekly run
happened to notice that a horizon was due. Non-finite outcomes are repaired when
possible and ignored in summary statistics if they cannot be repaired.

US picks use SPY. New TSX picks use XIU.TO. Legacy V1 records retain their
original SPY benchmark so old `bench_at_pick` values are never reinterpreted.

## Learning / V1 shadow

`candidate_log.json` records every post-pullback V2 candidate, including
near-misses and hard rejects, plus subsequent benchmark-relative outcomes.
Each candidate also records the legacy V1 score/qualification result calculated
on the same stock and date. This creates a contemporaneous V1-vs-V2 shadow
comparison without continuing to email V1 picks.

Do not tune weights from a handful of observations. Prefer stable cohort
evidence across multiple one-month outcomes, then confirm with 3- and 6-month
results before making larger strategy changes.

### Catalyst evidence and retrieval monitoring

News retrieval records `ok`, `no_headlines`, or `provider_error` separately.
Missing news (including the legacy `No recent headlines retrieved` placeholder)
and retrieval failures produce `unknown`, never a structural veto. Unknown uses
the existing default catalyst score of 30; weights and other eligibility gates
are unchanged. A structural veto requires an exact supplied headline with an
explicit negative event; neutral mentions, denials, and resolved issues do not
qualify. The deterministic fallback examines all headlines for such evidence.
The evidence check is deliberately conservative and rule based; it cannot
independently verify the publisher or capture every possible negative event.

Candidate and pick signals preserve retrieval status/error, category, reason,
evidence, classifier source/error, and structural-veto status. Each V2 run emits
`catalyst_monitoring.json` and prints counts and rates for provider failures,
empty news, unknown classifications, structural vetoes, and classifier fallbacks.
All rates use evaluated post-pullback candidates as denominator; zero candidates
has null rates. Weekly Actions retains this file as an artifact and adds the
metrics to its job summary, including manual runs. Compare these rates between
runs to detect news outages or classifier degradation. Manual runs remain
non-official and do not persist picks or send the production email.

The news provider and classifier are shared with V1, so these evidence and
retrieval corrections also apply to its daily/shadow classifications.

## Paired research (prospective, not production filters)

The weekly runner freezes up to ten ranks per arm in candidate_log.json,
under trial_v1 (experiment schema version 1). All arms see the same scan,
open-bet exclusions, price data, fundamentals, news and catalyst verdicts.
Nothing here changes live picks, factor weights, or valuation requirements.

- V1 and V2 controls retain their respective gates and 60/62 cutoffs. The
  research V1 control, unlike the preserved legacy v1_shadow fields, ignores
  stale negative days until earnings. Both still veto upcoming earnings in
  0–3 days. Common arms rank only names qualifying for both controls.
- Test whether immediate post-report volatility hurts results: separately
  exclude days 1–7, 1–14 and 1–30 (calendar days, inclusive) for each control.
  The latest earlier finite Reported EPS observation from yfinance is used;
  forecasts and same-day reports are not assumed known before the open.
  One additional history lookup per eligible candidate, shared by all arms.
  Failures or missing dates pass through all windows and lower reported
  coverage. No historical guesses from calendar forecasts or veto messages.
- Separately test whether V2 waits too long for a recovery by halving only its
  stabilization points (up to 2 composite points removed). No analogous V1
  bonus exists. Preserve the 62 floor and rerank before observing returns.

The weekly digest uses only official, matched dates represented in all arms,
SPY for US and XIU.TO for Toronto, excluding invalid return pairs without
substituting lower-ranked names. Win means strictly positive excess. Counts
are pick observations, not independent bets. The small-sample flag (<12
dates or <100 observations in any arm) is a caution, not a confidence test.
Do not promote a variant based on these exploratory results alone.

## Price audit

For pre-open screens, the reference session is the last close strictly before
the screen date. The exit is the first completed close on/after the target,
within eight calendar days. Fetch both together with actions and auto_adjust
disabled (split-adjusted Close, not dividend-adjusted Adj Close). Validate
the recorded price against that entry and *all* later splits in the series,
including reverse splits and actions after the target. Use the recorded price
divided by that cumulative factor, never re-adjust the exit. Unknown or
inconsistent quotes remain pending for retry. No new data provider or key.

The first live pass audits historical stock and benchmark legs across the
pick and candidate logs, reusing symbol windows per run. checked_horizons
avoids rechecking completed legs. Preserve finite non-split history and
original signals; split_audit stores original values, dates, prices and
actions. V1 historical reporting still uses its separate corrected maps.
New price-only observations use the same pre-open convention for benchmarks.

Initial repair: SNDK traded 8:1 adjusted on 2026-11-20. Seven candidate
returns and the two corresponding Nov 16 pick returns used incompatible
price bases. Repriced against dated closes, not rounded historical returns.
Sources: [issuer filing](https://investor.sandisk.com/static-files/91c17135-5e20-4671-820e-736c80b4765c)
and [price history](https://stockanalysis.com/stocks/sndk/history/).
