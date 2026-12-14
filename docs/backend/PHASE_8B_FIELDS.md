# Phase 8B field index

Derived from the operational FastAPI schema at migration 0010. See the [endpoint guide](PHASE_8B_ENDPOINTS.md) for permissions, example payloads, retry rules and lifecycle constraints. A question mark means the property can be omitted. A slash separates alternatives including explicit null. Square brackets denote arrays. For bounds and nested free-form engine data read the running service at `/openapi.json`. All identifiers in braces are UUIDs.

| Method and path | Query parameters | Request | Success |
|---|---|---|---|
| `POST /api/disasters/{disaster_id}/plans/{plan_id}/approve` | `none` | `Command` | `200 Changed` |
| `PUT /api/disasters/{disaster_id}/assignments/{assignment_id}/owner` | `none` | `Reassign` | `200 Changed` |
| `GET /api/dashboard` | `limit? integer, offset? integer, disaster_id uuid, since? date-time / null` | `none` | `200 Dashboard` |
| `POST /api/disasters/{disaster_id}/allocations/propose` | `none` | `ProposePlanRequest` | `200 object` |
| `POST /api/disasters/{disaster_id}/plans/{plan_id}/execute` | `none` | `ExecutePlanRequest` | `200 ExecutionResult` |
| `GET /api/disasters/{disaster_id}/assignments/{assignment_id}` | `none` | `none` | `200 AssignmentDetailView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/pickup` | `none` | `CustodyActionRequest` | `200 AssignmentDetailView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/dispatch` | `none` | `DispatchRequest` | `200 AssignmentDetailView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/deliver` | `none` | `CustodyActionRequest` | `200 AssignmentDetailView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/return` | `none` | `CustodyActionRequest` | `200 AssignmentDetailView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/cancel` | `none` | `CancelAssignmentRequest` | `200 AssignmentDetailView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/hold` | `none` | `CancelAssignmentRequest` | `200 AssignmentDetailView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/fail` | `none` | `CancelAssignmentRequest` | `200 AssignmentDetailView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/reconcile` | `none` | `ReconcileAssignmentRequest` | `200 AssignmentDetailView` |
| `PUT /api/disasters/{disaster_id}/roads/nodes/{node_id}` | `none` | `RoadNodeUpsertRequest` | `200 Changed` |
| `PUT /api/disasters/{disaster_id}/roads/edges/{road_id}` | `none` | `RoadEdgeUpsertRequest` | `200 Changed` |
| `GET /api/disasters/{disaster_id}/roads/graph` | `none` | `none` | `200 object` |
| `GET /api/disasters/{disaster_id}/roads/nearest` | `latitude number, longitude number, max_distance_m? number, accuracy_m? number / null, limit? integer` | `none` | `200 object` |
| `POST /api/disasters/{disaster_id}/hazards/observations` | `none` | `HazardObservationRequest` | `200 HazardObservationResult` |
| `POST /api/disasters/{disaster_id}/hazards/{hazard_id}/decision` | `none` | `HazardDecisionRequest` | `200 HazardDecisionResult` |
| `PUT /api/disasters/{disaster_id}/assignments/{assignment_id}/route-target` | `none` | `RouteTargetRequest` | `200 AssignmentRouteView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/route/calculate` | `none` | `RouteCalculateRequest` | `200 AssignmentRouteView` |
| `GET /api/disasters/{disaster_id}/assignments/{assignment_id}/route` | `none` | `none` | `200 AssignmentRouteView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/route/ack` | `none` | `RouteAckRequest` | `200 AssignmentRouteView` |
| `POST /api/disasters/{disaster_id}/deliveries` | `none` | `DeliveryConfirmRequest` | `200 DeliveryDetailView` |
| `GET /api/disasters/{disaster_id}/deliveries/{delivery_id}` | `none` | `none` | `200 DeliveryDetailView` |
| `POST /api/disasters/{disaster_id}/deliveries/{delivery_id}/correct` | `none` | `DeliveryCorrectionRequest` | `200 DeliveryDetailView` |
| `GET /api/disasters/{disaster_id}/missions` | `volunteer_id? uuid / null, mission_status? assigned or acknowledged or en_route or arrived or completed or cancelled or reconciliation_required / null` | `none` | `200 MissionListResponse` |
| `GET /api/disasters/{disaster_id}/missions/{assignment_id}` | `none` | `none` | `200 MissionView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/acknowledge` | `none` | `MissionAckRequest` | `200 MissionView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/decline` | `none` | `MissionDeclineRequest` | `200 MissionView` |
| `POST /api/disasters/{disaster_id}/assignments/{assignment_id}/mission-status` | `none` | `MissionStatusRequest` | `200 MissionView` |
| `GET /api/disasters/{disaster_id}/responders/me/profile` | `none` | `none` | `200 ResponderProfileView` |
| `PUT /api/disasters/{disaster_id}/responders/me/availability` | `none` | `ResponderAvailabilityRequest` | `200 ResponderProfileView` |
| `POST /api/disasters/{disaster_id}/responders/me/heartbeat` | `none` | `ResponderHeartbeatRequest` | `200 ResponderProfileView` |
| `POST /api/disasters/{disaster_id}/responders/me/location-sharing/start` | `none` | `LocationSharingStartRequest` | `200 ResponderProfileView` |
| `POST /api/disasters/{disaster_id}/responders/me/location-sharing/stop` | `none` | `LocationSharingStopRequest` | `200 ResponderProfileView` |
| `POST /api/disasters/{disaster_id}/responders/telemetry` | `none` | `TelemetrySubmitRequest` | `200 TelemetryIngestResult` |
| `GET /api/disasters/{disaster_id}/responders/positions` | `volunteer_id? uuid / null, include_stopped? boolean` | `none` | `200 ResponderPositionsResponse` |
| `POST /api/disasters/{disaster_id}/intelligence/analyze` | `none` | `LiveAnalyzeRequest` | `200 LiveAnalyzeResponse` |
| `POST /api/disasters/{disaster_id}/simulation/run` | `none` | `LiveSimulationRequest` | `200 LiveSimulationResponse` |
| `POST /api/disasters/{disaster_id}/simulation/runs` | `none` | `SimulationRunStartRequest` | `200 SimulationRunView` |
| `GET /api/disasters/{disaster_id}/simulation/runs/{simulation_run_id}` | `none` | `none` | `200 SimulationRunView` |
| `POST /api/disasters/{disaster_id}/simulation/runs/{simulation_run_id}/pause` | `none` | `SimulationControlRequest` | `200 SimulationRunView` |
| `POST /api/disasters/{disaster_id}/simulation/runs/{simulation_run_id}/resume` | `none` | `SimulationControlRequest` | `200 SimulationRunView` |
| `POST /api/disasters/{disaster_id}/simulation/runs/{simulation_run_id}/reset` | `none` | `SimulationControlRequest` | `200 SimulationRunView` |
| `POST /api/disasters/{disaster_id}/simulation/runs/{simulation_run_id}/advance` | `none` | `SimulationStepRequest` | `200 SimulationRunView` |
| `POST /api/disasters/{disaster_id}/simulation/runs/{simulation_run_id}/step` | `none` | `SimulationStepRequest` | `200 SimulationRunView` |
| `GET /api/health/live` | `none` | `none` | `200 object` |
| `GET /api/health/ready` | `none` | `none` | `200 Health` |
| `GET /api/health` | `none` | `none` | `200 Health` |
| `GET /api/health/dependencies` | `none` | `none` | `200 DependencyHealth` |
| `GET /api/disasters/{disaster_id}/reports/{event_id}` | `none` | `none` | `200 ReportDetailView` |
| `GET /api/disasters/{disaster_id}/reports/{event_id}/status` | `details? boolean` | `none` | `200 PrivateStatus` |

## AssignmentDetailView

```text
schema_version: 1
assignment_id: uuid
plan_id: uuid
incident_id: uuid
user_id: uuid
status: planned or dispatched or completed or cancelled
lifecycle_status: reserved or picked_up or in_transit or partially_delivered or fully_delivered or cancelled or held or failed or returned or reconciliation_required
version: integer
reconciliation_reason?: string / null
items: [AssignmentItemCustodyView]
```

## AssignmentItemCustodyView

```text
item_id: uuid
stock_id: uuid
resource_id: uuid
unit: piece or mL or g
authorized_qty: integer
reserved_qty: integer
picked_up_qty: integer
in_transit_qty: integer
delivered_qty: integer
returned_qty: integer
reconciled_loss_qty: integer
lots: [object]
```

## AssignmentRouteView

```text
schema_version: 1
assignment_id: uuid
assignment_version: integer
route_id?: uuid / null
route_version: integer
graph_version: integer
hazard_version: integer
status: pending or feasible or no_feasible_route or stale
reason_code?: string / null
requires_manual_review: boolean
superseded?: boolean = false
transport_mode: walking or motorcycle or car or truck
vehicle_mass_kg: integer / null
from_node_id: uuid
to_node_id: uuid
path_node_ids?: [uuid]
road_ids?: [uuid]
geometry?: [object]
distance_m?: integer / null
travel_time_s?: integer / null
alternative?: object / null
excluded_roads?: [RouteExcludeItem]
warnings?: [string]
uncertainty?: object
geometry_status?: polyline or straight_endpoints or unavailable_no_coordinates = unavailable_no_coordinates
routing_feasibility?: polyline or straight_endpoints or coarse_zone_only or staging_fallback or not_routable = not_routable
travel_time_note?: string / null
calculated_at?: date-time / null
server_as_of?: date-time / null
last_synced_at?: date-time / null
freshness_status: fresh or aging or stale or unknown
volunteer_ack_at?: date-time / null
volunteer_ack_route_id?: uuid / null
requires_acknowledgement?: boolean = false
offline_caveat: string
map_tiles_status?: unavailable_degraded or cached_snapshot = unavailable_degraded
simulation_mode: boolean
scenario_id?: string / null
history?: [object]
```

## CancelAssignmentRequest

```text
schema_version: 1
request_id: uuid
expected_version: integer
reason: string
```

## Changed

```text
schema_version: 1
entity_id: uuid
version: integer
```

## Command

```text
schema_version: 1
request_id: uuid
expected_version: integer
```

## CoordinateEnvelope

```text
latitude?: number / null
longitude?: number / null
accuracy_m?: number / null
source?: gps or manual or network or unknown = unknown
geojson?: GeoJSONPoint / null
```

## CustodyActionItem

```text
stock_id?: uuid / null
resource_id?: uuid / null
quantity: integer / string
unit?: piece or mL or L or g or kg / null
suitability?: suitable or quarantined or damaged or expired = suitable
```

## CustodyActionRequest

```text
schema_version: 1
request_id: uuid
expected_version: integer
items?: [CustodyActionItem] / null
reason?: string / null
```

## Dashboard

```text
schema_version: 1
disaster_id: uuid
mode: exercise or operational
as_of: string
page: Page
counts: object
jobs: object
hazards: object
signatures: object
assignments: object
reports: [backend__dashboard__Report]
incidents: [Incident]
demand: [Demand]
inventory: [Stock]
zones: [Zone]
tasks: [Task]
deliveries: [Delivery]
volunteers: [uuid]
responder_positions?: [ResponderPositionView]
freshness?: DashboardFreshness / null
```

## DashboardFreshness

```text
snapshot_at: string
since?: string / null
stale_assessments: integer
stale_routes: integer
fresh_responders: integer
stale_responders: integer
last_known_responders: integer
sharing_stopped_responders: integer
unavailable_responders: integer
```

## Delivery

```text
delivery_id: uuid
assignment_id: uuid
record_status: string
signature_status: string
receipt_id: uuid / null
evidence_status: string
requires_reconciliation: boolean
```

## DeliveryConfirmRequest

```text
schema_version: 1
event_id: uuid
assignment_id: uuid
expected_version: integer
captured_at: date-time
location?: Location / null
items: [DeliveryLineInput]
evidence_kind?: none or recipient_ack or camp_manager or field_inspection or reconciliation = none
evidence_ref?: string / null
reconcile_assignment_change?: boolean = false
reason?: string / null
```

## DeliveryCorrectionRequest

```text
schema_version: 1
request_id: uuid
expected_assignment_version: integer
action_kind: reverse or correct
reason: string
replacement_items?: [DeliveryLineInput] / null
captured_at?: date-time / null
```

## DeliveryDetailView

```text
schema_version: 1
delivery_id: uuid
event_id: uuid
assignment_id: uuid
disaster_id: uuid
volunteer_id: uuid
confirmed_by_id: uuid
status: accepted or duplicate
record_status: current or superseded or corrected
business_status: validated
evidence_status: none or submitted or needs_review or verified_evidence or rejected
signature_status: signature_pending or signed or signing_failed
requires_reconciliation: boolean
physical_delivery_confirmed: boolean
reported_at: string
received_at: string
validated_at: string
receipt_id?: uuid / null
signing_job_id: uuid
supersedes_delivery_id?: uuid / null
superseded_by_delivery_id?: uuid / null
items: [object]
assignment_lifecycle_status: string
assignment_version: integer
```

## DeliveryLineInput

```text
stock_id?: uuid / null
resource_id?: uuid / null
quantity: integer / string
unit: piece or mL or L or g or kg
```

## Demand

```text
incident_id: uuid
resource_id: uuid
unit: string
confirmed: integer
reserved: integer
in_transit: integer
delivered: integer
outstanding: integer
uncommitted: integer
```

## DependencyHealth

```text
status: ready or degraded or unavailable
ready: boolean
database: ready or unavailable or schema_missing
database_writable: boolean
migration_head_match: boolean
intelligence: ready or degraded
decision_engine: ready or degraded
routing: ready or degraded
simulation: ready or degraded
signing: ready or degraded
worker: ready or degraded
receipt_worker: ready or degraded
worker_queue: idle or active or backlogged or unavailable
```

## DispatchRequest

```text
schema_version: 1
request_id: uuid
expected_version: integer
override_reason?: string / null
require_verified_route?: boolean = false
```

## EvidenceSignalInput

```text
village_id: uuid
signal: object
```

## ExecutePlanRequest

```text
schema_version: 1
request_id: uuid
expected_version: integer
policy?: all_or_nothing or partial = all_or_nothing
volunteer_id?: uuid / null
contingency_overcommit?: boolean = false
contingency_reason?: string / null
medical_approval_reason?: string / null
```

## ExecutionItemOutcome

```text
incident_id: uuid
warehouse_id: uuid
resource_id: uuid
stock_id?: uuid / null
unit: piece or mL or g
requested_quantity: integer
accepted_quantity: integer
rejected_quantity: integer
reason?: string / null
assignment_id?: uuid / null
```

## ExecutionResult

```text
schema_version: 1
plan_id?: uuid / null
execution_id: uuid
status: committed or partial_committed
policy: all_or_nothing or partial
version: integer
assignment_ids: [uuid]
accepted_items: [ExecutionItemOutcome]
rejected_items: [ExecutionItemOutcome]
unfulfilled_items: [ExecutionItemOutcome]
```

## ExtraDemandRequest

```text
village_id: uuid
sku: string
quantity: integer
```

## GeoJSONPoint

```text
type: point
coordinates: [integer / number, integer / number]
```

## GeoPointView

```text
latitude?: number / null
longitude?: number / null
accuracy_m?: number / null
location_status: reported or unavailable
observed_at?: date-time / null
```

## HazardDecisionRequest

```text
schema_version: 1
request_id: uuid
expected_version: integer
decision: unverified or under_review or temporarily_restricted or confirmed_blocked or confirmed_restricted or cleared or stale_unknown
effective_severity: number / integer
blocked_modes?: [walking or motorcycle or car or truck or all] = []
mass_limit_override_kg?: integer / null
review_deadline_hours?: integer / null
staleness_hours?: integer = 6
source_event_ids?: [uuid] = []
reason: string
```

## HazardDecisionResult

```text
schema_version: 1
hazard_id: uuid
operational_state: unverified or under_review or temporarily_restricted or confirmed_blocked or confirmed_restricted or cleared or stale_unknown
version: integer
hazard_version: integer
invalidated_routes: integer
conflict_flag: boolean
```

## HazardObservationRequest

```text
schema_version: 1
event_id: uuid
hazard_id?: uuid / null
road_id?: uuid / null
zone_id?: uuid / null
hazard_type: flooding or landslide or bridge_collapse or debris or power_line or other
reported_severity: number / integer
affected_modes?: [walking or motorcycle or car or truck or all] = []
location?: CoordinateEnvelope / null
observed_at: date-time
evidence_refs?: [string] = []
description: string
simulation_mode?: boolean = false
scenario_id?: string / null
```

## HazardObservationResult

```text
schema_version: 1
event_id: uuid
hazard_id: uuid
verification_status: string
operational_state: unverified or under_review or temporarily_restricted or confirmed_blocked or confirmed_restricted or cleared or stale_unknown
precautionary: boolean
conflict_flag: boolean
hazard_version: integer
graph_version: integer
invalidated_routes: integer
```

## Health

```text
status: ready or degraded or unavailable
ready: boolean
database: ready or unavailable or schema_missing
intelligence: ready or degraded
routing: ready or degraded
signing: ready or degraded
```

## Incident

```text
incident_id: uuid
version: integer
state: string
reports: integer
confidence_score: number / null
urgency_score: number / null
priority_score: number / null
estimated_people: integer / null
emergency_review: boolean / null
stale: boolean
assessed_at: string / null
latitude?: number / null
longitude?: number / null
accuracy_m?: number / null
location_status?: reported or unavailable = unavailable
location_observed_at?: string / null
```

## LiveAnalyzeRequest

```text
schema_version: 1
text: string
locale?: string = en-in
location?: Location / null
```

## LiveAnalyzeResponse

```text
schema_version: 1
disaster_id: uuid
advisory_only?: true = true
persisted?: false = false
engine_version: string
classifier_version: string
urgency_signal: number
people_estimate: integer / null
needs: [string]
categories: [string]
findings: [LiveFindingView]
unknown_fields: [string]
contradictions: [string]
review_reasons: [string]
requires_review: boolean
classifier_labels: [string]
classifier_coverage: number / null
classifier_abstention: string / null
reasons: [string]
limitations: string
location_status?: string = unknown
device_location_present?: boolean = false
reported_incident_location_present?: boolean = false
verified_location?: boolean = false
```

## LiveFindingView

```text
field: string
status: string
snippet: string
start: integer
end: integer
reason: string
count?: integer / null
unit?: string / null
```

## LiveSimulationRequest

```text
schema_version: 1
seed?: integer = 1729
capacity?: integer = 100
max_hazard?: number / integer / null
hazard_overrides?: [VillageLevelOverride]
connectivity_overrides?: [VillageLevelOverride]
inventory_available?: [StockOverride]
sos_injections?: [SosInjectionRequest]
conflicting_villages?: [uuid]
road_states?: [RoadStateOverride]
extra_demands?: [ExtraDemandRequest]
evidence_signals?: [EvidenceSignalInput]
priority_overrides?: [PriorityProfileOverride]
unit_loads?: [StockOverride] / null
```

## LiveSimulationResponse

```text
schema_version: 1
disaster_id: uuid
simulation_only?: true = true
persisted?: false = false
as_of: string
input_sha256: string
elapsed_ms: number
provenance: object
warnings: [string]
snapshot: object
demands: [object]
priority_reviews: object
zone_reviews: object
evidence_reviews: object
sos_reviews: object
route_reviews: object
allocation_fcfs: object
allocation_priority: object
briefing: object
```

## Location

```text
latitude?: number / null
longitude?: number / null
accuracy_m?: number / null
source?: gps or manual or network or unknown = unknown
captured_at?: date-time / null
landmark?: string / null
```

## LocationSharingStartRequest

```text
schema_version: 1
request_id: uuid
observed_at?: date-time / null
transport_mode?: foot or walking or motorcycle or car or truck or boat or unknown / null
```

## LocationSharingStopRequest

```text
schema_version: 1
request_id: uuid
observed_at?: date-time / null
clear_latest?: boolean = false
```

## MissionAckRequest

```text
schema_version: 1
request_id: uuid
expected_version?: integer / null
expected_mission_version?: integer / null
observed_at?: date-time / null
note?: string / null
```

## MissionDeclineRequest

```text
schema_version: 1
request_id: uuid
expected_version?: integer / null
expected_mission_version?: integer / null
reason: string
observed_at?: date-time / null
```

## MissionListResponse

```text
schema_version: 1
disaster_id: uuid
missions: [MissionView]
```

## MissionStatusRequest

```text
schema_version: 1
request_id: uuid
status: en_route or arrived or held or resumed or aborted or reassignment_required
expected_version?: integer / null
expected_mission_version?: integer / null
observed_at?: date-time / null
override_reason?: string / null
reason?: string / null
note?: string / null
```

## MissionView

```text
schema_version: 1
assignment_id: uuid
disaster_id: uuid
incident_id: uuid
plan_id: uuid
volunteer_id: uuid
assignment_status: planned or dispatched or completed or cancelled
lifecycle_status: reserved or picked_up or in_transit or partially_delivered or fully_delivered or cancelled or held or failed or returned or reconciliation_required
mission_status: assigned or acknowledged or en_route or arrived or completed or cancelled or reconciliation_required
version: integer
mission_version: integer
acknowledged_at?: date-time / null
en_route_at?: date-time / null
arrived_at?: date-time / null
completed_at?: date-time / null
updated_at: date-time
incident_state: string
urgency_score?: number / null
confidence_score?: number / null
priority_score?: number / null
estimated_people?: integer / null
incident_location: GeoPointView
incident_location_basis?: reported_centroid or unknown = unknown
destination_basis?: coordinator_selected_node or unselected = unselected
incident_site_verified?: false = false
destination_node_id?: uuid / null
destination_location?: GeoPointView / null
route_status?: string / null
route_version?: integer / null
route_requires_acknowledgement?: boolean = false
routing_feasibility?: polyline or straight_endpoints or coarse_zone_only or staging_fallback or not_routable = not_routable
extended_status?: string / null
decline_reason?: string / null
reassignment_required?: boolean = false
last_note?: string / null
items: [AssignmentItemCustodyView]
```

## Page

```text
limit?: integer = 25
offset?: integer = 0
```

## PolylineVertex

```text
latitude: number / integer
longitude: number / integer
```

## PriorityProfileOverride

```text
village_id: uuid
urgency_signal?: number / integer / null
people_at_risk?: integer / null
vulnerable_people?: integer / null
waiting_minutes?: integer / null
```

## PrivateStatus

```text
schema_version: 1
event_id: uuid
status: received or processing or assessed or review
processing_status?: string / null
dependency_state?: string / null
incident_state?: string / null
assignment_state?: response_assigned or response_in_progress / null
late?: boolean / null
```

## ProposePlanRequest

```text
schema_version: 1
plan_id: uuid
warehouse_id?: uuid / null
expires_hours?: integer = 24
```

## Reassign

```text
schema_version: 1
request_id: uuid
expected_version: integer
volunteer_id: uuid
```

## ReconcileAssignmentItem

```text
stock_id?: uuid / null
resource_id?: uuid / null
lost_quantity?: integer / string = 0
unit?: piece or mL or L or g or kg / null
```

## ReconcileAssignmentRequest

```text
schema_version: 1
request_id: uuid
expected_version: integer
reason: string
items?: [ReconcileAssignmentItem] = []
```

## ReportDetailView

```text
schema_version: 1
event_id: uuid
disaster_id: uuid
text: string
occurred_at?: date-time / null
captured_at: date-time
received_at: date-time
affected_people?: integer / null
clock_suspect: boolean
corrects_event_id?: uuid / null
location_status: reported or unavailable
location?: ReportLocationView / null
processing_status?: string / null
dependency_state?: string / null
incident_id?: uuid / null
assessment_status?: pending or failed or available or unavailable / null
summary?: string / null
needs?: [string] / null
categories?: [string] / null
requires_review?: boolean / null
emergency_review?: boolean / null
review_reasons?: [string] / null
zone_name?: string / null
assessed_location_status?: string / null
```

## ReportLocationView

```text
latitude?: number / null
longitude?: number / null
accuracy_m?: number / null
source?: gps or manual or network or unknown = unknown
captured_at?: date-time / null
landmark?: string / null
zone_id?: uuid / null
```

## ResponderAvailabilityRequest

```text
schema_version: 1
request_id: uuid
availability: available or on_mission or off_duty
transport_mode?: foot or walking or motorcycle or car or truck or boat or unknown / null
expected_version?: integer / null
```

## ResponderHeartbeatRequest

```text
schema_version: 1
request_id: uuid
availability?: available or on_mission or off_duty / null
transport_mode?: foot or walking or motorcycle or car or truck or boat or unknown / null
observed_at?: date-time / null
```

## ResponderPositionView

```text
user_id: uuid
username: string
availability: available or on_mission or off_duty / unknown
sharing_status: active or stopped or unavailable
position_status: fresh or stale or last_known or sharing_stopped or unavailable
assignment_id?: uuid / null
latitude?: number / null
longitude?: number / null
accuracy_m?: number / null
location_source?: gps or manual or network or unknown = unknown
transport_mode?: foot or walking or motorcycle or car or truck or boat or unknown = unknown
observed_at?: date-time / null
received_at?: date-time / null
last_heartbeat_at?: date-time / null
age_seconds?: integer / null
```

## ResponderPositionsResponse

```text
schema_version: 1
disaster_id: uuid
retrieved_at: date-time
positions: [ResponderPositionView]
```

## ResponderProfileView

```text
schema_version: 1
disaster_id: uuid
user_id: uuid
availability: available or on_mission or off_duty / unknown
availability_updated_at: date-time
sharing_status: active or stopped or unavailable
sharing_seq: integer
sharing_started_at?: date-time / null
sharing_stopped_at?: date-time / null
latest_event_id?: uuid / null
latest_assignment_id?: uuid / null
latest_latitude?: number / null
latest_longitude?: number / null
latest_accuracy_m?: number / null
latest_observed_at?: date-time / null
latest_received_at?: date-time / null
location_source?: gps or manual or network or unknown = unknown
transport_mode?: foot or walking or motorcycle or car or truck or boat or unknown = unknown
last_heartbeat_at?: date-time / null
latest_sharing_seq?: integer = 0
latest_client_seq?: integer / null
version: integer
updated_at: date-time
```

## RoadEdgeUpsertRequest

```text
schema_version: 1
request_id: uuid
expected_version: integer
source_node_id: uuid
destination_node_id: uuid
distance_m: integer
baseline_hazard_severity?: number / integer = 0.0
allowed_modes?: [walking or motorcycle or car or truck] = ['walking', 'motorcycle', 'car', 'truck']
mass_limit_kg?: integer / null
simulation_mode?: boolean = false
scenario_id?: string / null
polyline?: [PolylineVertex] / null
way_id?: string / null
road_name?: string / null
```

## RoadNodeUpsertRequest

```text
schema_version: 1
request_id: uuid
expected_version: integer
name: string
kind: village or depot or shelter or junction or warehouse or incident
zone_id?: uuid / null
location?: CoordinateEnvelope / null
simulation_mode?: boolean = false
scenario_id?: string / null
```

## RoadStateOverride

```text
road_id: uuid
blocked: boolean
```

## RouteAckRequest

```text
schema_version: 1
request_id: uuid
expected_version: integer
route_id: uuid
```

## RouteCalculateRequest

```text
schema_version: 1
request_id?: uuid / null
include_precautionary_blocks?: boolean = true
as_of?: date-time / null
```

## RouteExcludeItem

```text
road_id: uuid
reason: string
```

## RouteTargetRequest

```text
schema_version: 1
request_id: uuid
expected_version: integer
from_node_id: uuid
to_node_id: uuid
transport_mode: walking or motorcycle or car or truck
vehicle_mass_kg?: integer / null
max_hazard?: number / null
```

## SimulationControlRequest

```text
schema_version: 1
request_id: uuid
```

## SimulationRunStartRequest

```text
schema_version: 1
simulation_run_id: uuid
request_id: uuid
spec?: LiveSimulationRequest
```

## SimulationRunView

```text
schema_version: 1
disaster_id: uuid
simulation_run_id: uuid
simulation_mode?: true = true
persisted_to_operational_db?: false = false
status: running or paused or completed or reset
seed: integer
step_index: integer
max_steps: integer
current_stage?: string / null
input_sha256: string
step_history?: [object]
simulated_state?: object
created_at: date-time
updated_at: date-time
```

## SimulationStepRequest

```text
schema_version: 1
request_id: uuid
steps?: integer = 1
expected_step_index?: integer / null
```

## SosInjectionRequest

```text
village_id: uuid
text: string
locale?: string = en-in
sku?: string / null
quantity?: integer / null
```

## Stock

```text
warehouse_id: uuid
warehouse: string
stock_id: uuid
resource_id: uuid
resource: string
unit: string
version: integer
on_hand: integer
reserved: integer
available: integer
in_transit: integer
delivered: integer
```

## StockOverride

```text
sku: string
quantity: integer
```

## Task

```text
assignment_id: uuid
incident_id: uuid
version: integer
lifecycle_status: string
mission_status?: string = assigned
route: string / null
route_version: integer / null
volunteer_id: uuid
```

## TelemetryIngestResult

```text
schema_version: 1
disaster_id: uuid
user_id: uuid
event_id: uuid
assignment_id?: uuid / null
status: accepted or duplicate or ignored_stale or rejected_sharing_stopped
accepted_as_latest: boolean
rejection_reason?: string / null
sharing_status: active or stopped or unavailable
position_status: fresh or stale or last_known or sharing_stopped or unavailable
location_source?: gps or manual or network or unknown = unknown
observed_at: date-time
received_at: date-time
```

## TelemetrySubmitRequest

```text
schema_version: 1
event_id: uuid
assignment_id?: uuid / null
latitude: number
longitude: number
accuracy_m: number
observed_at: date-time
sharing_active?: boolean = true
location_source?: gps or manual or network or unknown = unknown
transport_mode?: foot or walking or motorcycle or car or truck or boat or unknown / null
sharing_seq?: integer / null
client_seq?: integer / null
```

## VillageLevelOverride

```text
village_id: uuid
level: number / integer
```

## Zone

```text
zone_id: uuid
name: string
classification: string / null
estimated_risk: urgent or high or standard or routine or unknown / null
suspected_unmet_demand: boolean / null
outreach_candidate: boolean / null
freshness: string / null
observed_at: string / null
computed_at: string / null
```

## backend__dashboard__Report

```text
event_id: uuid
link_version: integer
incident_id: uuid / null
received_at: string
late: boolean
processing: string
assessment_status?: pending or failed or available or unavailable = pending
urgency_score: number / null
confidence_score: number / null
summary?: string / null
needs?: [string] / null
categories?: [string] / null
requires_review?: boolean / null
emergency_review?: boolean / null
review_reasons?: [string] / null
zone_id?: uuid / null
zone_name?: string / null
landmark?: string / null
location_status?: string = unavailable
```
