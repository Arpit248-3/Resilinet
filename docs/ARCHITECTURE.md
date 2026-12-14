# ResiliNet architecture

The first integration target is one synthetic flood incident with intermittent
connectivity, one depot and four roles. Run the Python components in one backend
process initially. Their data types can be tested separately without the HTTP or
storage stack. The diagram describes the target workflow. Only health is live.

```mermaid
flowchart LR
    Field[Field client] --> Queue[(Local outbox)]
    Queue -->|Sync when connected| API[FastAPI and scoped access]
    API -->|Per-event acknowledgements| Queue
    Dashboard[Coordinator dashboard] --> API
    API --> Service[Application services]
    Service -->|Transactional writes| DB[(Incident data, receipts and audit)]
    DB -->|Consistent snapshot| Service
    Service -->|Text and signals| Intel[SOS and evidence]
    Intel -->|Needs and reasons| Service
    Service -->|Village data, demand, roads| Engine[Decision support]
    Engine -->|Advisory results| Service
    Service -->|Verify proof| Keys[Public key registry]
```

## Parallel work

| Owner | Focus | Boundary |
| --- | --- | --- |
| [Arpit](ARPIT_HANDOFF.md) | Frontend, offline queue, simulation, NLP, AI, explainability, evidence, priority, silent zones, allocation and routing | `frontend/` (planned), `intelligence/`, `decision_engine/`, frontend and end-to-end tests |
| [Himanshu](HIMANSHU_HANDOFF.md) | FastAPI, authentication, authorization, database, server sync, idempotency, inventory persistence and delivery verification | All of `backend/`, including dependency pins, test doubles and backend tests |

**Arpit and Himanshu must both agree before changing a shared contract.** This
includes `contracts/`, the [storage rules](DATA_MODEL.md), both Python
`interfaces.py` files and the [shared fixture formats and expectations](../datasets/README.md).
Arpit maintains the device outbox design and Himanshu maintains the server schema.
The same agreement applies to both SQL files. Preserve queued v1 events across changes.

Arpit can start with the client fixtures below. Himanshu can start with a seeded
database and [test-only overrides](BACKEND_HANDOFF.md#work-independently-of-the-algorithms).
Their first integration check uses the same [mixed batch](../contracts/examples/sync-mixed.json)
for client recovery and server replay.

Keep adapters for HTTP, persistence and authentication in `backend/`. Neither
domain package imports the other, FastAPI, SQLAlchemy or backend state. The caller
owns ID parsing, UTC conversion, snapshot assembly, validation, persistence and
algorithm version labels. Preserve input dataclasses, tuple outputs and named
arguments when replacing an implementation.

## Client fixtures

Arpit can work with local JSON and a mock transport. No frontend app or mock
server ships with the foundation. Use OpenAPI operation IDs for fixture lookup
and the examples under each response's `application/json` entry. Keep the same
client types when switching a route to the real transport.

1. For the exercise, use the synthetic village, depot, shelter and road IDs in
   [flood-v1.json](../datasets/flood-v1.json). The [context file](../datasets/flood-v1-context.json)
   supplies test identities and the responder assignment ID. Live field directory
   provisioning is outside v1. Never expose the whole exercise to a citizen client.
2. Mock `createToken` with the selected fixture user’s ID and role and the exercise
   incident ID. Use `actor_id` and `incident_id` for the local outbox partition.
   Keep both outside submitted events. The token example is inert.
3. For `syncEvents`, load [sync-mixed.json](../contracts/examples/sync-mixed.json).
   Send just `request` to the mock and return just `response`. Match IDs, including
   out-of-order responses. Mark 101 and 104 acknowledged, 102 and 105 for review.
   A transport failure keeps the original IDs available to retry. Never acknowledge
   an incomplete or mismatched response.
4. Build a coordinator snapshot locally from the following projection. Here
   `flood` is the parsed scenario. No scoring service is required.

```js
const { as_of, villages, reports, inventory, roads, depot, shelter } = flood
const snapshot = {
  as_of, villages, reports, inventory, roads,
  depots: [depot], shelters: [shelter],
  assessments: [], potential_silent_zones: []
}
```

The expected labels and blockage observations are fixture metadata. Sending
the raw scenario as a snapshot would violate the closed response schema.
Use the OpenAPI reservation, route and proof examples for separate screens.
Switch each mock to HTTP only after its handler passes the corresponding tests.

## API and permissions

Use [OpenAPI](../contracts/openapi.yaml) as the wire contract. A verified bearer
principal supplies the actor, current role and incident scope. Recheck membership
and record ownership on every protected operation. Role visibility in a client is
only a convenience.

| Who | Allowed within scope |
| --- | --- |
| Public | Health, token exchange, lookup of public verification keys |
| Citizen | Submit own reports and read those reports |
| Responder | Report road conditions, read incident reports, calculate routes, list own active assignments, submit and read own delivery proofs |
| Coordinator | Submit reports and road observations, read and triage reports, view snapshot and recommendations, calculate routes, list, reserve and release stock, read deliveries |
| Auditor | Read incident reports, snapshot and verified deliveries |

The API uses `/api/v1` and event schema version `1`. The document and scaffold
are at `0.1.0` during foundation development. Keep examples and consumers in sync
when changing closed objects. Coordinate incompatible changes through a new version
and retain decoding for queued events during migration.

## Data flow and decision boundaries

1. Persist an immutable event on the device before showing it as queued. Send it
   with the next authenticated batch. Only a committed or replayed receipt confirms
   server acceptance. See [sync rules](DATA_MODEL.md#sync-and-recovery).
2. Commit domain records and audit before analysis. Run advisory work outside the
   write transaction. Assemble inputs at one UTC cutoff. Include the algorithm
   version and reasons so a result can be reviewed. Keep prior records on failure.
3. Give coordinators both confidence and need priority. A repeated source is
   correlated evidence. Missing reports in exposed, poorly connected villages
   merit outreach review. Neither silence nor weak confidence closes a request.
4. A person approves triage, reservation, dispatch and release. Routes describe a
   road snapshot. Surface its age, handle disconnection explicitly and require field
   confirmation. A signature binds an issuer to a statement. Physical handover and
   current key trust remain separate checks.

| Port method | Input and output rules |
| --- | --- |
| `analyze_sos` | Text plus locale yields needs, urgency, optional headcount and reasons. Use `unknown` and `None` for missing information |
| `assess_evidence` | Signals for one claim at `as_of` yield confidence and reasons. Preserve source keys, disagreement and observation times |
| `calculate_priority` | Village, urgency, optional people at risk and nonnegative waiting minutes yield need priority and reasons |
| `detect_silent_zones` | All villages at `as_of`, including zero counts, yield potential outreach flags with reasons |
| `recommend_allocations` | Outstanding demand by village and SKU plus available stock at one depot yield positive suggestions bounded by both. No writes |
| `calculate_route` | Directed edges, known nodes and `as_of` yield ordered unblocked road IDs and metres or an explicit unreachable result |

All ratios are finite numbers in [0, 1]. Use timezone-aware UTC datetimes, UUIDs,
integer units and explicit reasons. Validate returned IDs, ranges, stock totals and
route continuity before display. For the prototype, count distinct committed reports
by village across the incident. For current need use unresolved reports only. A
missing assessment stays absent. Do not invent a zero score. Scoring coefficients,
decision algorithms, media ingestion, vehicle constraints, hardware relays and
multi-depot optimization remain outside this foundation.

## Verification and privacy

The [smoke suite](../backend/tests/) checks contract examples, data relationships,
SQL transitions, signature bytes, interface isolation and scaffold health.
Handler authorization, actual disconnect recovery, concurrent server writes and
real-world performance still require integration tests. Use synthetic fixtures and
sanitized evidence. Exclude personal data, report text, tokens and keys from
diagnostics. Restrict dashboard access to the authorized incident.
