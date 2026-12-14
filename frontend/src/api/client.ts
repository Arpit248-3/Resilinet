import { z } from 'zod'
import { Allocations, Delivery, Demand, Route, SigningKey, Snapshot } from './contracts'

const configuredBase = import.meta.env?.VITE_API_BASE_URL
export const demo = configuredBase == null
export const apiBase = (configuredBase ?? '').trim().replace(/\/$/, '')
type Exercise = typeof import('../fixtures/operations.json')
type Value<T> = T[keyof T]
export type Analysis = Value<Exercise['analysis']>
export type ZoneReview = Omit<Value<Exercise['zoneReviews']>, 'expected_reports' | 'anomaly_score'> & {
  expected_reports: number | null
  anomaly_score: number | null
}
type Investigation = ZoneReview
export type RoutePathDetail = {
  route: Route
  node_ids: string[]
  weighted_cost: number | null
  warnings: string[]
}
export type RouteReview = {
  as_of: string
  primary: RoutePathDetail
  alternative: RoutePathDetail | null
  excluded: { road_id: string; reason: string }[]
}
export type AllocationSummary = Exercise['allocationSummary']

export function validateRoute(s: Snapshot, from: string, to: string, value: unknown) {
  const route = Route.parse(value)
  let node = from
  let distance = 0
  for (const id of route.road_ids) {
    const road = s.roads.find((r) => r.id === id)
    if (!road || road.blocked || road.source_node_id !== node) throw Error('Discontinuous route')
    distance += road.distance_m
    node = road.destination_node_id
  }
  const known = [...s.depots, ...s.shelters, ...s.villages].map((site) => site.id)
  if (
    !known.includes(from) ||
    !known.includes(to) ||
    s.as_of !== route.as_of ||
    (route.status === 'found'
      ? node !== to || distance !== route.distance_m
      : from === to || route.distance_m !== null || route.road_ids.length)
  )
    throw Error('Invalid route')
  return route
}

// Keep UI-only explainers separate from the closed wire schemas.
export function project(s: Snapshot, fixture?: Exercise) {
  const sites = [...s.villages, ...s.depots, ...s.shelters]
  const analysis: Record<string, Analysis> = fixture?.analysis ?? {}
  const zones: Record<string, Investigation> = fixture?.zones ?? {}
  const routes: Record<string, Route> = {}
  const demands = Demand.array().parse(fixture?.demands ?? [])
  const plan = fixture && Allocations.parse(fixture.recommendAllocations)
  if (fixture && plan) {
    for (const [to, r] of Object.entries(fixture.calculateRoute)) {
      if (!s.villages.some((v) => v.id === to)) throw Error('Unknown destination')
      routes[to] = validateRoute(s, s.depots[0].id, to, r)
    }
    const totals = new Map(s.inventory.map((i) => [i.sku, i.on_hand - i.reserved]))
    const seen = new Set<string>()
    for (const row of plan.suggestions) {
      const key = row.village_id + row.sku
      const demand = demands.find((d) => d.village_id + d.sku === key)
      const remaining = (totals.get(row.sku) ?? 0) - row.quantity
      if (
        seen.has(key) ||
        plan.as_of !== s.as_of ||
        !demand ||
        demand.quantity < row.quantity ||
        remaining < 0 ||
        routes[row.village_id]?.status !== 'found'
      )
        throw Error('Invalid allocation')
      seen.add(key)
      totals.set(row.sku, remaining)
    }
  }
  const cases = s.reports
    .map((report) => {
      const detail: Analysis | undefined = analysis[report.id]
      const assessment = s.assessments.find((a) => a.village_id === report.village_id)?.assessment
      const priority = detail?.priority.score ?? (assessment && assessment.need_priority * 100)
      return {
        ...report,
        detail,
        assessment,
        priority,
        emergency: detail?.priority.emergency_review,
        village: s.villages.find((v) => v.id === report.village_id)!,
      }
    })
    .sort(
      (a, b) => Number(!!b.emergency) - Number(!!a.emergency) || (b.priority ?? -1) - (a.priority ?? -1),
    )
  const active = cases.filter((r) => r.status !== 'resolved')
  const proof = fixture && {
    statement: Delivery.parse(fixture.getDelivery),
    key: SigningKey.parse(fixture.getSigningKey),
    reservation: fixture.reserveInventory,
  }
  if (
    proof &&
    (proof.statement.reservation_id !== proof.reservation.id ||
      proof.reservation.responder_id !== proof.statement.issuer_id)
  )
    throw Error('Unrelated receipt')
  return {
    ...s,
    sites,
    cases,
    active,
    zones,
    zoneReviews: (fixture?.zoneReviews ?? {}) as Record<string, ZoneReview>,
    routeReviews: (fixture?.routeReviews ?? {}) as Record<string, RouteReview>,
    allocationSummary: fixture?.allocationSummary as AllocationSummary | undefined,
    demands,
    routes,
    proof,
    suggestions: plan?.suggestions ?? [],
    blockages: fixture?.blockages ?? [],
    closed: s.roads.filter((r) => r.blocked),
    name: (id: string) => sites.find((site) => site.id === id)?.name ?? 'Unknown location',
  }
}

export async function loadOperations(signal: AbortSignal, token?: string) {
  if (demo) {
    const fixture = (await import('../fixtures/operations.json')).default
    return project(Snapshot.parse(fixture.getIncidentSnapshot), fixture)
  }
  const headers: HeadersInit = token ? { Authorization: 'Bearer ' + token } : {}
  const response = await fetch(apiBase + '/api/v1/incident/snapshot', {
    signal,
    headers,
    cache: 'no-store',
    redirect: 'error',
  })
  if (!response.ok) throw Error('Snapshot request failed (HTTP ' + response.status + ').')
  return project(Snapshot.parse(await response.json()))
}
export type Operations = ReturnType<typeof project>
export type Case = Operations['cases'][number]
export type DemandRow = z.infer<typeof Demand>
