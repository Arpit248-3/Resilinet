# flood-v1 exercise

Everything here is synthetic. Locations, distances and closure reports describe a
test graph. Use its edge lengths directly. The fixture is unsuitable for navigation
or operational decisions.

- [flood-v1.json](flood-v1.json) is the original closed `FloodScenario` from
  [OpenAPI](../contracts/openapi.yaml). Its fixed cutoff is 2026-12-14 09:00 UTC.
- [flood-v1-context.json](flood-v1-context.json) adds incident `…500`, four users,
  a public test key, demand and conflicting evidence without changing the original
  file's shape. The suffixes below abbreviate the full UUIDs in those files.
- [seed.py](seed.py) builds the reference database. Run `python -m datasets.seed`
  from the root using the project environment, optionally adding a new filename.
  The importer creates five committed receipts plus an audit entry for each and
  one for triage. It does not insert recommendations, reservations or deliveries.

| ID | Place | Reports | Exercise |
| --- | --- | --- | --- |
| 001 | Willow Bend | 101 received | Roof rescue text, repeat sources, blocked direct road |
| 002 | Reed Crossing | None | High hazard and low connectivity, outreach candidate |
| 003 | Mill Bank | 102 triaged | Water shortage and detour junction |
| 004 | Silt Hollow | None | Second outreach candidate, direct road from Mill Bank blocked |
| 005 | High Meadow | 103 received | Food request and open road to shelter |
| 006 | North Depot | — | 18 water packs and 10 food boxes, none reserved |
| 007 | Ridge Shelter | — | Capacity 60 |

## Checks to reproduce

1. Count all villages, including those without reports. Compare with
   `potential_silent_zone_ids` only after generating candidates. These labels are
   scenario expectations and must stay out of algorithm inputs.
2. Evaluate Willow Bend signals `801–804` together. Two observations share the same
   source key. An independent team supports the claim and an older feed contradicts
   it. No numerical confidence or priority is asserted as ground truth.
3. The directed graph has eight roads. Observations `301` and `302` mark `201` and
   `205` blocked. From North Depot to Willow Bend the open detour is `202 → 203`
   for 1,700 + 800 = 2,500 metres. Temporarily block `202` to test disconnection.
4. Demand totals 27 water packs and 20 food boxes. Initial shortfalls are 9 and
   10 units respectively. The API reservation example `401` holds five water packs
   for Willow Bend. Check 18 on hand and 5 reserved. Release restores 18 and 0.
   On a separate branch, the signed delivery `701` produces 13 and 0.
5. The **report** and **road** examples in the sync request match existing receipts
   for citizen `501` and responder `502`. Coordinator `503` performs triage and
   reserves stock. Auditor `504` has read scope. Key `601` belongs to `502`.
   All passwords are absent. The fixed signed delivery example happens at 09:30 UTC,
   after the initial snapshot.
6. The [mixed sync example](../contracts/examples/sync-mixed.json) describes a
   subsequent request by the fixture citizen. Its four events must be compared
   against a fresh seed. Only event `104` should create a new report. The example
   describes future handler behavior and leaves the source files unchanged.

Use fresh in-memory databases or new files for separate runs. Keep these IDs stable
for existing contract examples. Introduce separately versioned files for a changed
scenario.
