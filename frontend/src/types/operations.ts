import { z } from 'zod'
import { disaster, RequestError } from '@/api/operational'
import type { LiveGraphEdge, LiveGraphNode } from '@/components/OperationsMap'

export const id = z.uuid()
const score = z.number().min(0).max(1).nullable()
const count = z.int().nonnegative()

export const snapshot = z.object({
  schema_version: z.literal(1),
  disaster_id: z.literal(disaster),
  as_of: z.iso.datetime({ offset: true }),
  counts: z.record(z.string(), count),
  signatures: z.record(z.string(), count),
  volunteers: z.array(id),
  inventory: z.array(
    z.object({
      resource_id: id,
      warehouse_id: id,
      warehouse: z.string(),
      resource: z.string(),
      unit: z.string(),
      reserved: count,
      on_hand: count,
      in_transit: count,
      available: count,
      delivered: count,
    }),
  ),
  reports: z.array(
    z.object({
      event_id: id,
      link_version: count,
      incident_id: id.nullable(),
      received_at: z.iso.datetime({ offset: true }).optional(),
      processing: z.string(),
      late: z.boolean(),
      urgency_score: score,
      confidence_score: score,
      summary: z.string().nullish(),
      needs: z.array(z.string()).nullish(),
      categories: z.array(z.string()).nullish(),
      requires_review: z.boolean().nullish(),
      emergency_review: z.boolean().nullish(),
      review_reasons: z.array(z.string()).nullish(),
      zone_name: z.string().nullish(),
      landmark: z.string().nullish(),
      location_status: z.string().nullish(),
    }),
  ),
  incidents: z.array(
    z.object({
      version: count,
      incident_id: id,
      state: z.string(),
      reports: count,
      urgency_score: score,
      priority_score: score,
      confidence_score: score,
      estimated_people: count.nullable(),
      stale: z.boolean(),
    }),
  ),
  demand: z.array(
    z.object({
      incident_id: id,
      resource_id: id,
      unit: z.string(),
      confirmed: count,
      outstanding: count,
      uncommitted: count,
    }),
  ),
  zones: z.array(
    z.object({
      zone_id: id,
      name: z.string(),
      classification: z.string().nullable(),
      observed_at: z.string().nullable(),
      estimated_risk: z.string().nullable(),
      outreach_candidate: z.boolean().nullable(),
      freshness: z.string().nullable(),
    }),
  ),
  tasks: z.array(
    z.object({ assignment_id: id, lifecycle_status: z.string(), route: z.string().nullable() }),
  ),
  deliveries: z.array(
    z.object({
      delivery_id: id,
      record_status: z.string(),
      receipt_id: id.nullable(),
      signature_status: z.string(),
      evidence_status: z.string(),
    }),
  ),
  responder_positions: z
    .array(
      z.object({
        user_id: id,
        username: z.string(),
        availability: z.string(),
        sharing_status: z.string(),
        position_status: z.string(),
        assignment_id: id.nullable(),
        latitude: z.number().nullable(),
        longitude: z.number().nullable(),
        accuracy_m: z.number().nullable(),
        location_source: z.string(),
        transport_mode: z.string(),
        observed_at: z.string().nullable(),
        received_at: z.string().nullable(),
        last_heartbeat_at: z.string().nullable(),
        age_seconds: z.int().nullable(),
      }),
    )
    .optional(),
})

export type Board = z.infer<typeof snapshot>
export type OpsReport = Board['reports'][number]
export type OpsIncident = Board['incidents'][number]
export type OpsZone = Board['zones'][number]

export type OpsSession = {
  token: string
  role: string
  inventory: boolean
  actor: string
  expires: string
}

export type Plan = {
  plan_id: string
  version: number
  items: { quantity: number; unit: string; incident_id: string }[]
}

export type Task = {
  assignment_id: string
  version: number
  lifecycle_status: string
  items: {
    unit: string
    resource_id: string
    reserved_qty: number
    in_transit_qty: number
    delivered_qty: number
  }[]
}

export type Road = {
  status: string
  distance_m: number | null
  road_ids: string[]
  calculated_at: string | null
  requires_manual_review: boolean
  reason_code?: string | null
  freshness_status?: string
  map_tiles_status?: string
  offline_caveat?: string
  warnings?: string[]
  excluded_roads?: { road_id: string; reason: string }[]
  alternative?: { distance_m?: number; road_ids?: string[] } | null
}

export type Graph = {
  nodes: LiveGraphNode[]
  edges: LiveGraphEdge[]
  simulation_mode: boolean
  scenario_id: string | null
}

export type Hazard = {
  hazard_id: string
  road_id: string | null
  hazard_type?: string
  operational_state: string
  version: number
  stale: boolean
  reason?: string
}

export type ZoneAssessmentDetail = {
  assessment_id: string
  zone_id: string
  zone_version: number
  algorithm_version: string
  classification: string
  estimated_risk: string
  confidence: number | null
  freshness: string
  outreach_candidate: boolean
  suspected_unmet_demand: boolean
  stale: boolean
  recommended_action: string
  reason_codes: string[]
}

export type IncidentAssessmentDetail = {
  incident_id: string
  incident_version: number
  evidence_revision: number
  urgency_score: number | null
  confidence_score: number | null
  priority_score: number | null
  people_estimate: number | null
  emergency_review: boolean
  requires_review: boolean
  stale: boolean
  override_stale: boolean
  override: {
    actor_id: string
    reason: string
    recorded_at: string
    override: Record<string, unknown>
    original_assessment?: Record<string, unknown> | null
  } | null
  history: {
    job_id: string
    event_id?: string
    status: string
    nlp_version: string
    evidence_version: string
    priority_version: string
    snapshot_fingerprint: string
    computed_at: string
    output: {
      needs?: string[]
      categories?: string[]
      score_min?: number | null
      score_max?: number | null
      unknown_fields?: string[]
      contradictions?: string[]
      review_reasons?: string[]
      missing_inputs?: string[]
      reasons?: string[]
      limitations?: string
    }
  }[]
}

export type AllocSnapshot = {
  incomplete_cases: { incident_id: string; reason: string }[]
  inventory: {
    name: string
    unit: string
    on_hand: number
    allocatable: number
    expired_or_unsuitable: number
    restricted_medical: boolean
  }[]
  unmet_escalations: {
    incident_id: string | null
    zone_id?: string | null
    sku?: string
    unmet?: number
    critical?: boolean
    reachable?: boolean | null
    recommended_action?: string
    reasons?: string[]
  }[]
  unavailable_engines: string[]
}

export type StockRecord = {
  stock_id: string
  warehouse_id: string
  resource_id: string
  on_hand: number
  reserved: number
  version: number
}

export type StockDetailView = {
  stock_id: string
  warehouse_id: string
  resource_id: string
  unit: string
  on_hand: number
  reserved: number
  available: number
  allocatable: number
  version: number
  category: string
  restricted_medical: boolean
  lots: {
    lot_id?: string
    lot_code?: string
    suitability?: string
    on_hand?: number
    reserved?: number
    expires_at?: string | null
  }[]
}

export type ReviewRecord = {
  event_id: string
  assignment_id: string
  received_at: string
  reason: string
  recovery_reason: string | null
  decision: string | null
}

export type DependencyHealth = {
  status: string
  ready: boolean
  database: string
  database_writable: boolean
  migration_head_match: boolean
  intelligence: string
  decision_engine: string
  routing: string
  simulation: string
  signing: string
  worker: string
  receipt_worker: string
  worker_queue: string
}

export type ResponderPositionItem = {
  user_id: string
  username: string
  availability: string
  sharing_status: string
  position_status: string
  assignment_id: string | null
  latitude: number | null
  longitude: number | null
  accuracy_m: number | null
  location_source: string
  transport_mode: string
  observed_at: string | null
  received_at: string | null
  last_heartbeat_at: string | null
  age_seconds: number | null
}

export type ResponderProfileView = {
  schema_version: number
  disaster_id: string
  user_id: string
  availability: string
  availability_updated_at: string | null
  sharing_status: string
  sharing_seq: number
  sharing_started_at?: string | null
  sharing_stopped_at?: string | null
  latest_latitude?: number | null
  latest_longitude?: number | null
  latest_accuracy_m?: number | null
  latest_observed_at?: string | null
  location_source?: string | null
  transport_mode?: string | null
  version: number
  updated_at: string
}

export type MissionSummaryView = {
  assignment_id: string
  incident_id: string
  volunteer_id: string
  assignment_status: string
  lifecycle_status: string
  mission_status: string
  extended_status?: string | null
  version: number
  mission_version: number
  route_status?: string | null
  route_requires_acknowledgement?: boolean
  destination_node_id?: string | null
  reassignment_required?: boolean
  updated_at: string
}

export type LiveAnalyzeResult = {
  schema_version: number
  disaster_id: string
  advisory_only?: boolean
  persisted?: boolean
  engine_version: string
  classifier_version: string
  urgency_signal: number
  people_estimate: number | null
  needs: string[]
  categories: string[]
  findings: {
    field: string
    status: string
    snippet: string
    reason: string
    count?: number | null
    unit?: string | null
  }[]
  unknown_fields: string[]
  contradictions: string[]
  review_reasons: string[]
  requires_review: boolean
  classifier_labels: string[]
  classifier_coverage: number | null
  classifier_abstention: string | null
  reasons: string[]
  limitations: string
  location_status?: string
  device_location_present?: boolean
  reported_incident_location_present?: boolean
  verified_location?: boolean
}

export type ReportDetailResult = {
  event_id: string
  text: string
  captured_at: string
  received_at: string
  location_status: string
  location: {
    latitude: number | null
    longitude: number | null
    accuracy_m: number | null
    source: string | null
    landmark?: string | null
    observed_at?: string | null
  } | null
  processing_status?: string | null
  summary?: string | null
  zone_name?: string | null
}

export type Receipt = {
  receipt: {
    receipt_schema_version?: number
    receipt_id?: string
    delivery_id?: string
    event_id?: string
    assignment_id?: string
    disaster_id?: string
    warehouse_ids?: string[]
    custody_refs?: string[]
    volunteer_id?: string
    attestation_type?: string
    issuer_id?: string
    issued_at?: string
    reported_at?: string
    recorded_at?: string
    observed_at?: string
    key_id?: string
    items: {
      resource_id?: string
      resource_name?: string
      stock_id?: string
      unit?: string
      quantity: number
    }[]
  }
  signature_b64: string
}

export const uuid = () => crypto.randomUUID()
export const cmd = (expected_version: number) => ({
  schema_version: 1 as const,
  request_id: uuid(),
  expected_version,
})
export const percent = (v: number | null) => (v === null ? 'Unknown' : Math.round(100 * v) + '%')
export const short = (key: string) => key.slice(0, 8)
export const readable = (v: string) => v.replaceAll('_', ' ')
export const detail = (e: unknown) =>
  e instanceof RequestError
    ? 'HTTP ' + e.status + ' · ' + readable(e.message)
    : e instanceof z.ZodError
      ? 'Response failed validation'
      : e instanceof Error
        ? e.message
        : 'Request failed'

export function zoneTone(zone: OpsZone): 'purple' | 'amber' | 'teal' | 'muted' {
  if (zone.outreach_candidate || zone.classification === 'high_risk_disconnected_silent_zone') return 'purple'
  if (zone.classification === 'insufficient_information' || !zone.classification) return 'amber'
  if (zone.classification === 'monitor') return 'teal'
  return 'muted'
}

export function zoneClassificationLabel(classification: string | null, outreach: boolean | null): string {
  if (outreach || classification === 'high_risk_disconnected_silent_zone') return 'High-risk silent zone'
  if (classification === 'low_risk_no_reports') return 'Low risk · No reports'
  if (classification === 'monitor') return 'Monitoring'
  if (classification === 'insufficient_information' || !classification) return 'Insufficient data'
  return readable(classification)
}
