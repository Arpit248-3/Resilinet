// Advisory client-side projection of candidate-cluster-v1 over authorized unassigned coordinator reports.
// Mirrors intelligence/clustering.py bounds so redundant SOS clusters never auto-merge or sum counts.

import type { OpsReport, ReportDetailResult } from '@/types/operations'

export type AdvisoryCluster = {
  clusterId: string
  anchor: OpsReport
  members: OpsReport[]
  cohesionScore: number
  sharedCategories: string[]
  sharedNeeds: string[]
  areaHints: string[]
  maxDiameterM: number | null
  timeSpanMinutes: number
  missingCoordCount: number
  explanation: string[]
}

const HARD_WINDOW_MS = 12 * 3600_000
const PREFERRED_WINDOW_MS = 4 * 3600_000
const MAX_DIAMETER_M = 1800

function haversineM(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6_371_000
  const p1 = (lat1 * Math.PI) / 180
  const p2 = (lat2 * Math.PI) / 180
  const dp = ((lat2 - lat1) * Math.PI) / 180
  const dl = ((lon2 - lon1) * Math.PI) / 180
  const a =
    Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2
  return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)))
}

function jaccard(a: Set<string>, b: Set<string>): number {
  if (a.size === 0 || b.size === 0) return 0
  let hit = 0
  for (const x of a) if (b.has(x)) hit++
  return hit / (a.size + b.size - hit)
}

function tokens(text?: string | null): Set<string> {
  if (!text) return new Set()
  return new Set(
    text
      .toLowerCase()
      .split(/[^a-z0-9]+/)
      .filter((w) => w.length >= 3 && !['need', 'needs', 'people', 'near', 'with', 'that'].includes(w)),
  )
}

export function buildAdvisoryClusters(
  reports: OpsReport[],
  detailsByEvent: Record<string, ReportDetailResult> = {},
): AdvisoryCluster[] {
  const unassigned = reports
    .filter((r) => !r.incident_id)
    .slice()
    .sort((a, b) => (a.received_at ?? '').localeCompare(b.received_at ?? '') || a.event_id.localeCompare(b.event_id))

  if (unassigned.length < 2) return []

  const getCoords = (r: OpsReport): [number, number] | null => {
    const loc = detailsByEvent[r.event_id]?.location
    if (loc && typeof loc.latitude === 'number' && typeof loc.longitude === 'number') {
      return [loc.latitude, loc.longitude]
    }
    return null
  }

  const getClaims = (r: OpsReport): Set<string> =>
    new Set([...(r.categories ?? []), ...(r.needs ?? [])].map((x) => x.toLowerCase()))

  const getTimeMs = (r: OpsReport): number | null => {
    const t = r.received_at ? Date.parse(r.received_at) : NaN
    return Number.isFinite(t) ? t : null
  }

  const pairScore = (a: OpsReport, b: OpsReport): { sim: number; distM: number | null; veto: boolean } => {
    const ta = getTimeMs(a)
    const tb = getTimeMs(b)
    const gapMs = ta !== null && tb !== null ? Math.abs(ta - tb) : 0
    if (ta !== null && tb !== null && gapMs > HARD_WINDOW_MS) {
      return { sim: 0, distM: null, veto: true }
    }
    const temporal =
      ta === null || tb === null
        ? 0.55
        : gapMs <= PREFERRED_WINDOW_MS
          ? 0.8 + 0.2 * (1 - gapMs / PREFERRED_WINDOW_MS)
          : Math.max(0, 1 - gapMs / HARD_WINDOW_MS)

    const ca = getCoords(a)
    const cb = getCoords(b)
    let distM: number | null = null
    let spatial = 0
    if (ca && cb) {
      distM = haversineM(ca[0], ca[1], cb[0], cb[1])
      if (distM > MAX_DIAMETER_M) return { sim: 0, distM, veto: true }
      spatial = Math.exp(-distM / 750)
    } else if (a.zone_name && b.zone_name && a.zone_name.toLowerCase() !== b.zone_name.toLowerCase()) {
      return { sim: 0, distM: null, veto: true }
    }

    const claimSim = jaccard(getClaims(a), getClaims(b))
    const lmSim = jaccard(
      tokens([a.zone_name, a.landmark].filter(Boolean).join(' ')),
      tokens([b.zone_name, b.landmark].filter(Boolean).join(' ')),
    )
    const textSim = jaccard(tokens(a.summary), tokens(b.summary))
    const zoneBonus =
      a.zone_name && b.zone_name && a.zone_name.toLowerCase() === b.zone_name.toLowerCase()
        ? 0.2
        : 0

    const sim = ca && cb
      ? 0.38 * spatial + 0.16 * temporal + 0.24 * claimSim + 0.14 * textSim + 0.08 * lmSim
      : Math.min(
          0.78,
          0.2 * temporal + 0.28 * claimSim + 0.22 * textSim + 0.18 * lmSim + zoneBonus,
        )

    return { sim, distM, veto: false }
  }

  const used = new Set<string>()
  const out: AdvisoryCluster[] = []

  for (let i = 0; i < unassigned.length; i++) {
    const anchor = unassigned[i]
    if (used.has(anchor.event_id)) continue
    used.add(anchor.event_id)
    const members = [anchor]
    const sims: number[] = []

    for (let j = i + 1; j < unassigned.length; j++) {
      const cand = unassigned[j]
      if (used.has(cand.event_id)) continue
      const vsAnchor = pairScore(anchor, cand)
      if (vsAnchor.veto || vsAnchor.sim < 0.52) continue

      let ok = true
      for (const ex of members.slice(1)) {
        const vsEx = pairScore(ex, cand)
        if (vsEx.veto || (vsEx.distM !== null && vsEx.distM > MAX_DIAMETER_M)) {
          ok = false
          break
        }
      }
      if (!ok) continue
      used.add(cand.event_id)
      members.push(cand)
      sims.push(vsAnchor.sim)
    }

    if (members.length < 2) continue

    const coords = members.map(getCoords).filter((c): c is [number, number] => c !== null)
    let maxDiam: number | null = null
    if (coords.length >= 2) {
      let maxD = 0
      for (let x = 0; x < coords.length; x++) {
        for (let y = x + 1; y < coords.length; y++) {
          maxD = Math.max(maxD, haversineM(coords[x][0], coords[x][1], coords[y][0], coords[y][1]))
        }
      }
      maxDiam = Math.round(maxD)
    }
    const times = members.map(getTimeMs).filter((t): t is number => t !== null)
    const spanMin = times.length >= 2 ? Math.round((Math.max(...times) - Math.min(...times)) / 60_000) : 0
    const missingCoords = members.length - coords.length

    const sharedCats = Array.from(
      new Set(members.flatMap((m) => (m.categories ?? []).map((c) => c.toLowerCase()))),
    ).sort()
    const sharedNeeds = Array.from(
      new Set(members.flatMap((m) => (m.needs ?? []).map((n) => n.toLowerCase()))),
    ).sort()
    const areaHints = Array.from(
      new Set(members.flatMap((m) => [m.zone_name, m.landmark].filter((x): x is string => Boolean(x)))),
    )

    const meanCohesion = Math.round((sims.reduce((a, b) => a + b, 0) / sims.length) * 100) / 100
    const explanation = [
      `${members.length} unassigned SOS reports align by emergency needs/categories and area within ${spanMin} min.`,
      'Counts are NEVER automatically summed; confirm individually before linking to an incident.',
    ]
    if (missingCoords > 0) {
      explanation.push(
        `${missingCoords} report(s) lack loaded GPS coordinates (certainty capped until detail inspected).`,
      )
    }

    out.push({
      clusterId: `cluster-${anchor.event_id.slice(0, 8)}`,
      anchor,
      members,
      cohesionScore: meanCohesion,
      sharedCategories: sharedCats,
      sharedNeeds: sharedNeeds,
      areaHints,
      maxDiameterM: maxDiam,
      timeSpanMinutes: spanMin,
      missingCoordCount: missingCoords,
      explanation,
    })
  }

  return out
}
