// Browser-side shortest-path routing over the pre-bundled South Bengaluru OSM road graph.
// Mirrors decision_engine/india_routing.py so offline corridor routing stays consistent with Python.

export type OsmDatasetNode = {
  node_id: string
  osm_node_id: number
  latitude: number
  longitude: number
}

export type OsmDatasetEdge = {
  edge_id: string
  osm_way_id: number
  road_name: string
  highway: string
  source_node_id: string
  destination_node_id: string
  oneway: boolean
  distance_m: number
  polyline: [number, number][]
}

export type OsmGraphDataset = {
  metadata: {
    region: string
    source: string
    license: string
    attribution: string
    bbox_lon_lat: number[]
    extracted_at_utc: string
    way_count: number
    node_count: number
    routable_segment_count: number
  }
  graph: {
    nodes: OsmDatasetNode[]
    edges: OsmDatasetEdge[]
  }
}

export type OsmBrowserPath = {
  status: 'found' | 'unreachable'
  nodeIds: string[]
  edgeIds: string[]
  osmWayIds: number[]
  roadNames: string[]
  distanceM: number | null
  polyline: [number, number][]
}

export type OsmBrowserRouteResult = {
  primary: OsmBrowserPath
  alternative: OsmBrowserPath | null
  excludedWays: { osmWayId: number; roadName: string; polyline: [number, number][] }[]
}

export type OsmRoutePreset = {
  id: string
  label: string
  originNodeId: string
  destNodeId: string
  suggestedBlockWayId: number
  suggestedBlockName: string
}

export const BENGALURU_ROUTE_PRESETS: OsmRoutePreset[] = [
  {
    id: '80ft-pattanagere',
    label: 'Rajarajeshwari West → Kenchenahalli Main Rd',
    originNodeId: '1835530405',
    destNodeId: '3125533428',
    suggestedBlockWayId: 172671171,
    suggestedBlockName: 'Residential road connector (way 172671171)',
  },
  {
    id: 'gokhale-corridor',
    label: 'Gokhale Rd South → 2nd Main Junction',
    originNodeId: '1835530405',
    destNodeId: '1835530447',
    suggestedBlockWayId: 172671169,
    suggestedBlockName: 'Residential connector (way 172671169)',
  },
  {
    id: 'uttarahalli-loop',
    label: 'Kenchenahalli Loop → 80 Feet North',
    originNodeId: '1835530405',
    destNodeId: '1838768335',
    suggestedBlockWayId: 172671171,
    suggestedBlockName: '80 Feet Road (way 172671171)',
  },
]

export function validateIndiaLatLon(lat: number, lon: number): boolean {
  return (
    Number.isFinite(lat) &&
    Number.isFinite(lon) &&
    lat >= 6.0 &&
    lat <= 37.6 &&
    lon >= 68.0 &&
    lon <= 97.5
  )
}

type AdjEdge = {
  to: string
  edge: OsmDatasetEdge
  reversed: boolean
}

function dijkstraPath(
  dataset: OsmGraphDataset,
  originId: string,
  destId: string,
  blockedWays: Set<number>,
  blockedEdges: Set<string>,
): OsmBrowserPath {
  const nodeMap = new Map(dataset.graph.nodes.map((n) => [n.node_id, n]))
  if (!nodeMap.has(originId) || !nodeMap.has(destId)) {
    return {
      status: 'unreachable',
      nodeIds: [],
      edgeIds: [],
      osmWayIds: [],
      roadNames: [],
      distanceM: null,
      polyline: [],
    }
  }
  if (originId === destId) {
    const pt = nodeMap.get(originId)!
    return {
      status: 'found',
      nodeIds: [originId],
      edgeIds: [],
      osmWayIds: [],
      roadNames: [],
      distanceM: 0,
      polyline: [[pt.latitude, pt.longitude]],
    }
  }

  const adj = new Map<string, AdjEdge[]>()
  for (const e of dataset.graph.edges) {
    if (blockedWays.has(e.osm_way_id) || blockedEdges.has(e.edge_id)) continue
    if (!adj.has(e.source_node_id)) adj.set(e.source_node_id, [])
    adj.get(e.source_node_id)!.push({ to: e.destination_node_id, edge: e, reversed: false })
    if (!e.oneway) {
      if (!adj.has(e.destination_node_id)) adj.set(e.destination_node_id, [])
      adj.get(e.destination_node_id)!.push({ to: e.source_node_id, edge: e, reversed: true })
    }
  }

  const dist = new Map<string, number>([[originId, 0]])
  const prev = new Map<string, { from: string; step: AdjEdge }>()
  const unvisited = new Set<string>(dataset.graph.nodes.map((n) => n.node_id))

  while (unvisited.size > 0) {
    let cur: string | null = null
    let bestD = Infinity
    for (const nid of unvisited) {
      const d = dist.get(nid) ?? Infinity
      if (d < bestD) {
        bestD = d
        cur = nid
      }
    }
    if (cur === null || bestD === Infinity || cur === destId) break
    unvisited.delete(cur)

    for (const step of adj.get(cur) ?? []) {
      if (!unvisited.has(step.to)) continue
      const cand = bestD + step.edge.distance_m
      const existing = dist.get(step.to) ?? Infinity
      if (cand < existing) {
        dist.set(step.to, cand)
        prev.set(step.to, { from: cur, step })
      }
    }
  }

  if (!prev.has(destId)) {
    return {
      status: 'unreachable',
      nodeIds: [],
      edgeIds: [],
      osmWayIds: [],
      roadNames: [],
      distanceM: null,
      polyline: [],
    }
  }

  const steps: AdjEdge[] = []
  const nodeIds: string[] = [destId]
  let walk = destId
  while (walk !== originId) {
    const link = prev.get(walk)!
    steps.push(link.step)
    walk = link.from
    nodeIds.push(walk)
  }
  steps.reverse()
  nodeIds.reverse()

  const edgeIds: string[] = []
  const osmWayIds: number[] = []
  const roadNames: string[] = []
  const polyline: [number, number][] = []
  let totalM = 0

  for (const s of steps) {
    edgeIds.push(s.edge.edge_id)
    if (!osmWayIds.includes(s.edge.osm_way_id)) osmWayIds.push(s.edge.osm_way_id)
    if (roadNames[roadNames.length - 1] !== s.edge.road_name) roadNames.push(s.edge.road_name)
    totalM += s.edge.distance_m
    const pts = s.reversed ? [...s.edge.polyline].reverse() : s.edge.polyline
    if (polyline.length && polyline[polyline.length - 1][0] === pts[0][0] && polyline[polyline.length - 1][1] === pts[0][1]) {
      polyline.push(...pts.slice(1))
    } else {
      polyline.push(...pts)
    }
  }

  return {
    status: 'found',
    nodeIds,
    edgeIds,
    osmWayIds,
    roadNames,
    distanceM: Math.round(totalM * 10) / 10,
    polyline,
  }
}

export function calculateBrowserOsmRoute(
  dataset: OsmGraphDataset,
  originId: string,
  destId: string,
  blockedWayIds: number[],
): OsmBrowserRouteResult {
  const blockedWays = new Set(blockedWayIds)
  const excludedWays: OsmBrowserRouteResult['excludedWays'] = []
  const seenExcluded = new Set<number>()
  for (const e of dataset.graph.edges) {
    if (blockedWays.has(e.osm_way_id)) {
      if (!seenExcluded.has(e.osm_way_id)) {
        seenExcluded.add(e.osm_way_id)
        excludedWays.push({ osmWayId: e.osm_way_id, roadName: e.road_name, polyline: e.polyline })
      }
    }
  }

  const primary = dijkstraPath(dataset, originId, destId, blockedWays, new Set())
  let alternative: OsmBrowserPath | null = null
  if (primary.status === 'found' && primary.edgeIds.length > 0) {
    for (const cutEdge of primary.edgeIds) {
      const cand = dijkstraPath(dataset, originId, destId, blockedWays, new Set([cutEdge]))
      if (cand.status === 'found' && cand.edgeIds.join(',') !== primary.edgeIds.join(',')) {
        if (
          !alternative ||
          (cand.distanceM ?? Infinity) < (alternative.distanceM ?? Infinity)
        ) {
          alternative = cand
        }
      }
    }
  }

  return { primary, alternative, excludedWays }
}
