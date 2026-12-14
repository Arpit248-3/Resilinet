# Phase 2 · Need priority and silent-zone review

Arpit owns this package. It runs with Python 3.11 and the standard library.
The output is a recommendation for human review only. Nothing in this package
dispatches resources, assigns responders, alters a report or writes to storage.

**All weights, proxies, category boundaries, review triggers and reporting
thresholds are experimental design assumptions requiring expert and community
validation.** The formula and two illustrative score examples come from page 9
of the original proposal. Page 21 motivates monitoring reporting gaps. Neither
example measures performance in a real disaster.

## Reproduce the examples

From the repository root in PowerShell, run the following commands.

```powershell
.\.venv\Scripts\python.exe -B -S -m decision_engine.demo
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q -W error decision_engine/tests
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q -W error
```

The [demo](demo.py) prints every contribution for the first case, recalculates
after a partial delivery and evaluates the [flood exercise](../datasets/README.md).
The raw counts in the two proposal examples are constructed synthetic inputs.

On December 14, 2026, the Phase 2 suite passed 60 tests in 0.24 s. The full
repository passed 179 tests in 3.92 s, including the existing 87 intelligence
and 32 backend tests. The demo ran with site packages disabled. A separate
local check validated both flood exercise flags and a complete synthetic
village assessment against the existing OpenAPI schemas. No live API was used.

## Need priority

[Priority version 1](priority.py) evaluates one scoped, unresolved need at one
cutoff. The caller is responsible for assembling contemporaneous inputs. Use a
non-identifying `source_ref` for the source snapshot or assessment record.
Each factor also records its source fields, input values, weight, normalized
value, contribution and any missing inputs.

```text
P = 0.30U + 0.25V + 0.15I + 0.15D + 0.10H + 0.05W
```

| Factor | Weight | Derivation in points from 0 to 100 |
| --- | ---: | --- |
| U · Urgency | 0.30 | 100 × urgency signal from a current unresolved report or a reviewed assessment. Pass `None` if urgency cannot be assessed. A Phase 1 result with no detected cue does not establish an observed zero. |
| V · Vulnerability | 0.25 | 100 × distinct affected people with assessed additional support needs / people at risk in the same cohort. Require a positive denominator and an explicit numerator. |
| I · Isolation | 0.15 | 100 × (1 − estimated connectivity). This is a communications proxy. It cannot establish physical access or route safety. |
| D · Unmet demand | 0.15 | 100 × (requested − verified fulfilled) / requested for one comparable unit. An explicit zero request with zero fulfilled gives zero. Missing fulfillment stays unknown. |
| H · Hazard exposure | 0.10 | 100 × village hazard severity at the cutoff. Check the currency and scope of the source estimate. |
| W · Waiting time | 0.05 | 100 × min(whole minutes unresolved / 1,440, 1). Measure from the start of the unresolved request to the cutoff. The 24-hour cap limits this factor to five points. |

Keep overlapping vulnerability groups deduplicated. Do not infer a count from
age terms, total population or the number of submissions. The vulnerability
share describes a cohort and can miss the absolute scale of need. Display
headcounts alongside it. Never combine quantities with different units. A hold
does not count as verified fulfillment for this priority calculation. Allocation
has [separate stock and reservation rules](../docs/DATA_MODEL.md#state-and-transaction-rules).
A partial delivery here means a fraction of total need met across completed
deliveries. Individual reservations retain the existing all-or-nothing rule.

Ratios must be finite in [0, 1]. Counts and minutes are nonnegative integers
within the signed 64-bit storage range. Booleans are rejected as numbers.
Inconsistent counts raise `ValueError`. The calculation retains exact rational
values until presentation. Each unavailable factor contributes a possible
interval from zero to its full weight in points. The bounds are summed without
renormalization. No midpoint is substituted. An incomplete case has
`score=None` and category `incomplete`. The range is a mathematical bound,
not a statistical confidence interval.

Complete categories are `low` below 40, `moderate` from 40, `high` from 60
and `critical` from 80. **Check emergency review first.** An explicit
`life_threatening=True` or U ≥ 80 activates immediate human review even with
a low score, missing factors or weak corroboration. This mirrors the Phase 1
high-urgency review cue. A caller must pass through explicit life threats
even if automated extraction misses or disputes them. Never delay that
escalation for calculation or validation. Unknown life-threat status prompts
a separate check. `evidence_confidence` is optional display metadata and has
no coefficient, veto or effect on the emergency trigger.

### Verified synthetic examples

| Example | U | V | I | D | H | W | Score | Review |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| A | 95 | 90 | 95 | 80 | 90 | 60 | 89.25 | Emergency |
| B | 75 | 45 | 30 | 40 | 55 | 90 | 54.25 | Coordinator |
| A with V missing | 95 | unknown | 95 | 80 | 90 | 60 | 66.75–91.75 | Emergency |
| A after 60 of 100 units fulfilled | 95 | 90 | 95 | 40 | 90 | 60 | 83.25 | Emergency |

A contributes 28.50, 22.50, 14.25, 12.00, 9.00 and 3.00 points in order.
Moving a single normalized factor from 0 to 100 with the others fixed changes
P by 30, 25, 15, 15, 10 or 5 points respectively. This sensitivity is tested
in [test_priority.py](tests/test_priority.py).

## Silent-zone monitoring

Use [assess_zone or review_zones](silent_zones.py) with the full village list.
Count distinct committed report IDs per village across the incident at the
specified UTC cutoff. Include villages with zero reports. A missing count
stays unknown. `observed_at` is the oldest relevant operational observation
used for this screen, including the count refresh and hazard and connectivity
estimates. It is not the time of the last citizen message. Record updates to
a zero count too. Future timestamps and duplicate village IDs are rejected.

A candidate requires hazard ≥ 0.80 and either zero reports or a supported
reporting shortfall ≥ 50%. Known stale observations require a refresh first.
A flag means investigate access and coverage. Silence cannot establish safety,
casualties or the number of people affected.

| Condition in order | Handling |
| --- | --- |
| Operational observations at least 12 hours old | Classify as stale and suppress the current gap flag. Request a refresh at high priority for high or unknown hazard, otherwise standard. |
| Missing hazard, population or report count | Report insufficient data and request verification. Keep high-hazard silence visible even if only population is missing. |
| Unknown connectivity | Request a channel check. Never substitute a connection estimate. Give high hazard high investigation priority. |
| High hazard with sparse reporting and connectivity ≤ 0.20 | Urgent review for a potentially disconnected silent zone. Seek an alternative contact channel. |
| High hazard with connectivity ≥ 0.60 | Identify a connected high-risk zone. Verify intake if sparse. Use high investigation priority for sparse reporting and standard otherwise. |
| Other high hazard | Review limited access. Use high priority if sparse and standard otherwise. |
| Hazard below 0.40 and no reports | Record low estimated exposure with no reports. Request a scheduled check, routine if connected and standard otherwise. |
| Remaining cases | Monitor at standard priority when sparse or disconnected and routine otherwise. |

Missing freshness is marked unknown and any resulting flag is provisional.
Missing timing or reference information never becomes an invented observation.
For stale or incomplete screens inspect the detailed verification task even if
no `SilentZone` can be projected. The case's investigation priority describes
a need for verification only.

### Optional reporting comparison

Observed rate is 1,000 × received reports / estimated population. An optional
`ReportingReference` supplies independently selected report and population
totals from a comparable observation window with a source reference. Match
hazard context, duration and reporting access before using that reference.
The code cannot verify comparability. Reference bias may conceal systematic
underreporting. The five villages and three reports in `flood-v1` do not
supply an independent baseline.

Expected count is reference reports × village population / reference population.
With at least 10 reference reports, at least 3 expected reports and a usable
observation, shortfall is 100 × max(0, 1 − observed rate / reference rate).
Without support, return no anomaly score. The score describes a relative gap
and has no statistical significance or probability interpretation.

The exercise flagged **Reed Crossing** and **Silt Hollow** for urgent outreach.
Both have zero reports and unknown observation ages. The detector never reads
the expected labels. In the separate synthetic comparison below both zones
have hazard 0.90, connectivity 0.10 and a reference of 20 reports per 2,000.

| Population | Received | Per 1,000 | Expected | Shortfall | Candidate |
| ---: | ---: | ---: | ---: | ---: | --- |
| 400 | 4 | 10 | 4 | 0 | No |
| 2,000 | 4 | 2 | 20 | 80 | Yes |

Equal populations and proportional report counts have equal shortfalls when
the reference has enough support. These tests check the intended arithmetic
and behavior. They cannot establish fairness in deployment.

## Integration and reassessment

The [frozen interfaces](interfaces.py) omit several inputs. The package exposes
`Phase2Engine` for `PriorityScorer` and `SilentZoneDetector` only. Allocation
and routing remain outside Phase 2. The application layer can compose these
ports with [Phase 1](../intelligence/README.md) without either package
importing the other.

```python
from dataclasses import replace
from uuid import UUID
from decision_engine import Phase2Engine, PriorityCase, PriorityContext, assess_priority
from decision_engine.interfaces import PriorityInput, VillageSnapshot

village = VillageSnapshot(UUID(int=1), 730, 0.80, 0.72, 1)
assessment = PriorityInput(village, 0.90, 4, waiting_minutes=0)
context = PriorityContext(village_id=village.id, requested_units=12, fulfilled_units=0,
                          source_ref="synthetic-Willow-Bend")
case = PriorityCase.from_contract(assessment, context)
first = assess_priority(case, evidence_confidence=0.652)
assert first.emergency_review and first.score_range == (54.2, 79.2)

# Separate synthetic supplement for demonstration only.
updated = replace(context, vulnerable_people=2)
new = assess_priority(replace(case, context=updated), evidence_confidence=0.70)
assert new.score == 66.7 and first.score is None
assert Phase2Engine(updated).calculate_priority(assessment).score == 0.667
```

- Use `PriorityCase` directly for missing core observations. Use
  `PriorityCase.from_contract` for existing v1 inputs. Bind supplemental data to
  the same village, request and cutoff. Scope each engine instance to that case.
- Read the detailed review before projecting. `review.to_contract()` and the
  frozen priority method emit a 0–1 `Priority.score` for complete cases.
  Otherwise they raise `IncompletePriority` carrying `.review`. Preserve the
  task and range locally, and omit the incomplete wire assessment. Never
  substitute a bound or write a zero placeholder.
- `Phase2Engine.detect_silent_zones(villages, as_of=cutoff)` preserves the
  tuple of village IDs and reasons in the existing `SilentZone` objects.
  The frozen inputs provide neither observation times nor reference rates.
  Use `review_zones` for nullable observations and optional reference data.
- On each update build a new immutable case or zone observation and recompute.
  Refresh source references, waiting minutes, verified deliveries and sensor
  observations at one UTC cutoff. An evidence-only update changes confidence,
  while changed need indicators can change priority. Keep the input snapshots
  and versions for review. No state is retained across function calls.
