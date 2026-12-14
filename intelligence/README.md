# Phase 1 · SOS intelligence and evidence fusion

Arpit owns this package. It runs locally with Python 3.11 and the standard library.
The rules and classifier cover English, including the synthetic `en-IN` exercise.
Outputs are advisory. A human must verify an action even when no ambiguity is flagged.

## Run from the repository root

```powershell
.\.venv\Scripts\python.exe -m intelligence.demo
.\.venv\Scripts\python.exe -m intelligence.evaluate
.\.venv\Scripts\python.exe -m pytest -q -W error intelligence/tests
.\.venv\Scripts\python.exe -m pytest -q -W error
```

The demo prints synthetic data only. The classifier ships as a
[versioned JSON file](models/synthetic-en-tfidf-v1.json). Inference requires no
installation, network, credentials or retraining. To reproduce the artifact run
`.\.venv\Scripts\python.exe -m intelligence.train` and then rerun evaluation.
Training writes the package's v1 artifact. Use a new version for changed data,
features, fitting settings or decision thresholds.

## Integration for Himanshu

Use [LocalIntelligence](__init__.py) as the implementation of
the unchanged [Intelligence protocol](interfaces.py). Inject it in the application
layer and call it after committing the original report. It imports no backend code.

```python
from datetime import datetime, timezone
from uuid import UUID

from intelligence import LocalIntelligence, RULE_VERSION, FUSION_VERSION
from intelligence.interfaces import EvidenceSignal, Intelligence, SosInput

engine: Intelligence = LocalIntelligence()
report = SosInput("Six people trapped near the school. Need 12 litres of water.", "en-IN")
analysis = engine.analyze_sos(report)
assert analysis.needs == ("rescue", "water")
assert analysis.people_estimate == 6
assert analysis.urgency_signal == 0.9

cutoff = datetime(2026, 12, 14, 9, tzinfo=timezone.utc)
signal = EvidenceSignal(UUID(int=1), "field_team", cutoff, "synthetic-team", True)
assessment = engine.assess_evidence((signal,), as_of=cutoff)
assert assessment.confidence == 0.5
```

- Map validated text and locale into `SosInput`. Keep the original report and
  its ID intact. Store the four `SosAnalysis` fields with `RULE_VERSION` and
  the UTC cutoff. Convert tuples to JSON arrays. Preserve unknown counts as null.
- Scope signals to one incident, village and claim first. In `flood-v1` the
  claim is that the village needs flood assistance. Pass real UUIDs, UTC
  datetimes, booleans and independent source keys. Repeated source keys represent
  correlated observations. A role alone cannot establish independence.
- Map `EvidenceAssessment.confidence` and `.reasons` to `evidence_confidence`
  and `evidence_reasons`. Record `FUSION_VERSION` in the combined algorithm
  version. Priority comes from a separate component. Omit an incomplete
  assessment when no eligible evidence or priority is available. Never use
  a missing result to close a report.
- The detailed objects below are local views. The closed wire schemas have no
  fields for snippets, review flags or model margins. Keep them out of shared
  response bodies and diagnostics. Route uncertain cases to a human. An analysis
  failure must leave the original record readable.

## Detailed local outputs

| Function | Result |
| --- | --- |
| `extract_sos(report: SosInput) -> SosDetails` | Shared analysis, categories, findings with exact original text slices, unknowns, contradictions, method, limitations and review reasons |
| `review_sos(report: SosInput) -> Review` | Rules plus a second opinion with raw per-label margins, vocabulary coverage and an abstention reason when applicable |
| `compare_reports(a: Observation, b: Observation, *, as_of: datetime) -> ReportComparison` | Original pair, relation, source independence, location and time distance, shared or conflicting claims and stale IDs |
| `fuse_evidence(signals: tuple[EvidenceSignal, ...], *, as_of: datetime) -> FusionDetails` | All input signals, per-event classifications, weights, shared assessment and review reasons |

Each detailed result has a `requires_review` property. Access that property
directly when displaying it. Dataclass serialization includes the underlying
fields only. Snippet offsets are Python string indices with an exclusive end.

| Synthetic input | Selected result |
| --- | --- |
| `No one is injured` | Injury denied, no injury count, needs `("unknown",)` |
| `We need water` | Water requested, quantity and headcount unknown |
| `Near the school` | Verbatim location, no coordinates, review required |
| `Need 5 litres of water. Actually need 7 litres of water.` | Water request retained, both amounts visible, quantity disputed |
| `No injuries. Two injured.` | Both claims preserved for review, no automatic medical alert |
| `Need food and water` | Rules and classifier both identify food and water |

### Extraction policy

[English rules](sos.py) split clauses, apply a bounded correction dictionary
and classify findings as reported, denied, uncertain or context. A shortage
differs from a denied request. Medicine and injury map to the shared `medical`
need. Flood, road and connectivity observations remain separate categories.
The maximum positive cue determines urgency, from 0.30 for a connectivity problem
to 0.90 for a rescue cue. Repetition never raises it. These are prototype policy
values without clinical validation. An unknown category has zero detected cues.

[Counts](quantities.py) use explicit adjacent integer numerals or English words
through 99. Ranges, estimates, decimals and conflicting totals stay unresolved.
Subgroups and supplies are never summed into headcount. A direct count such as
`4 trapped` can supply a headcount. A landmark is preserved as text only.

### Incident comparison and fusion

[Comparison](evidence.py) expects reports within one incident. Matching IDs
require identical observations to count as a replay. Changed fields produce an ID
collision. For distinct IDs use a two-hour window, supplied coordinates within
500 metres or the same village when coordinates are unavailable, and comparable
claims. Different quantities in matching units trigger review. Similarity only
suggests a candidate. It never deletes, combines or authenticates a report.
Server-side replay validation remains authoritative.

Fusion takes already scoped evidence. Observations after the cutoff and conflicting
versions of one ID are excluded from scoring. For each source and stance, keep
the strongest freshness weight `2 ** (-age_hours / 6)`. At 12 hours observations
are stale and can no longer establish fresh corroboration. They still contribute
their discounted weight. Unknown authors share a pool whose strongest weight
can replace a weaker total for that stance but cannot add an independent vote.

With support weight S and opposition weight O, the score is `S / (1 + S + O)`.
Two fresh known supporting sources establish corroboration. Opposing signals
still force review. An empty input yields zero support and a review flag.
The score estimates support for a claim only. It is neither a probability nor
a severity rating. The example Willow Bend signals give **0.6520** rounded,
two fresh independent supporters and one stale dissenting observation.

## Synthetic model evaluation

The [training file](data/synthetic-train-v1.txt) groups two paraphrases for each
of 64 invented incidents. The [held-out file](data/synthetic-heldout-v1.txt)
contains 32 separate incidents, including eight messages without positive labels.
Each line contains an incident ID, space-separated labels and one or more texts,
separated by vertical bars. Tests reject shared IDs and identical normalized text
across the split. Incident grouping is manually authored, so these checks cannot
exclude every semantic resemblance.

[Training](train.py) fits TF-IDF word unigrams and adjacent bigrams on 128
training texts only. Eight class-balanced logistic classifiers use seeded
stochastic updates with seed 1729. This small standard-library implementation
keeps the existing Python lock intact and stores coefficients as inspectable JSON.
[Prediction](classifier.py) uses a raw margin threshold of 0.4. Fewer than two
tokens, under 40% known tokens, an unsupported locale or no passing label cause
abstention. The review wrapper also abstains on denials, uncertainty and disputes.
A model disagreement requests review and never alters the deterministic analysis.

On December 14, the [raw model evaluation](evaluate.py) produced **13 abstentions
in 32 messages**. Abstentions count as empty predictions. Each row includes all
held-out positives for that category. These results describe the synthetic model
alone, without the rule guard.

| Category | TP | FP | FN | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Rescue | 3 | 1 | 2 | 0.750 | 0.600 | 0.667 |
| Medical | 3 | 0 | 1 | 1.000 | 0.750 | 0.857 |
| Water | 3 | 0 | 1 | 1.000 | 0.750 | 0.857 |
| Food | 1 | 0 | 3 | 1.000 | 0.250 | 0.400 |
| Shelter | 3 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| Flood | 2 | 0 | 2 | 1.000 | 0.500 | 0.667 |
| Road hazard | 2 | 0 | 2 | 1.000 | 0.500 | 0.667 |
| Connectivity loss | 3 | 0 | 1 | 1.000 | 0.750 | 0.857 |

### Limitations

The small synthetic holdout cannot establish real-world accuracy. Food recall
was particularly weak, and the raw model added a rescue label to one connectivity
report. Margins and policy scores are uncalibrated. English patterns can miss
slang, complex negation, indirect requests and changes of subject. The rules
cannot resolve changing events, verify sources or infer whether nearby reports
refer to the same people. Time and distance thresholds are illustrative. No part
of this phase performs triage, dispatch, routing, authentication or persistence.
