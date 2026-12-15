import { useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import '@/map.css'
import { renderToStaticMarkup } from 'react-dom/server'
import {
  Compass,
  House,
  Layers,
  MapPin,
  Minus,
  Plus,
  RadioTower,
  Scan,
  TriangleAlert,
  Warehouse,
  type LucideIcon,
} from 'lucide-react'
import { OSM_ATTRIBUTION, SOUTH_CORRIDOR_SEGMENTS } from './corridor'
import { Button } from './ui/button'

export type LiveGraphNode = {
  node_id: string
  zone_id: string | null
  name: string
  kind: string
  latitude: number | null
  longitude: number | null
}

export type LiveGraphEdge = {
  road_id: string
  source_node_id: string
  destination_node_id: string
  distance_m: number
  baseline_hazard_severity: number
  polyline?: [number, number][] | null
  road_name?: string | null
  geometry_status?: string | null
}

export type LiveResponderMarker = {
  user_id: string
  username: string
  availability: string
  sharing_status: string
  position_status: string
  latitude: number | null
  longitude: number | null
  accuracy_m: number | null
  observed_at: string | null
  age_seconds: number | null
}

export type LiveHazard = {
  hazard_id: string
  road_id: string | null
  hazard_type?: string
  operational_state: string
  stale: boolean
  reason?: string
}

export type LiveZone = {
  zone_id: string
  name: string
  classification: string | null
  estimated_risk: string | null
  outreach_candidate: boolean | null
}

export type LiveRoute = {
  status: string
  distance_m: number | null
  road_ids: string[]
  reason_code?: string | null
  freshness_status?: string
  map_tiles_status?: string
}

const SCHEMATIC_X: Record<string, [number, number]> = {
  Depot: [160, 260],
  Ford: [440, 140],
  Ridge: [440, 320],
  Willow: [760, 230],
}

function makePin(Icon: LucideIcon, tone: string, label: string, active: boolean) {
  return L.divIcon({
    className: 'pin-wrap',
    iconSize: [32, 32],
    iconAnchor: [16, 16],
    html: renderToStaticMarkup(
      <div className={`pin ${tone}${active ? ' pin-selected' : ''}`}>
        <Icon />
        <span>{label}</span>
      </div>,
    ),
  })
}

function nodeAppearance(kind: string, silentCandidate: boolean): [LucideIcon, string] {
  if (kind === 'depot' || kind === 'warehouse') return [Warehouse, 'teal']
  if (silentCandidate) return [RadioTower, 'purple']
  if (kind === 'village' || kind === 'incident') return [House, 'red']
  if (kind === 'shelter') return [House, 'blue']
  return [MapPin, 'slate']
}

function edgeStyle(
  roadId: string,
  hazards: LiveHazard[],
  activeRoads: Set<string>,
  routeFeasible: boolean,
) {
  const activeHazards = hazards.filter((h) => h.road_id === roadId && h.operational_state !== 'cleared')
  const blocked = activeHazards.some((h) =>
    ['confirmed_blocked', 'confirmed_restricted', 'temporarily_restricted'].includes(
      h.operational_state,
    ),
  )
  if (blocked) {
    return {
      color: '#ff7680',
      weight: 4,
      dashArray: '7 5',
      label: activeHazards[0]?.operational_state ?? 'blocked',
    }
  }
  if (activeHazards.length > 0) {
    return {
      color: '#ffc065',
      weight: 3.5,
      dashArray: '5 5',
      label: activeHazards[0].operational_state,
    }
  }
  if (routeFeasible && activeRoads.has(roadId)) {
    return { color: '#43dfc6', weight: 5, dashArray: undefined, label: 'Calculated route' }
  }
  return { color: '#4f6d8a', weight: 2.5, dashArray: undefined, label: 'Passable road edge' }
}

export function OperationsMap({
  nodes,
  edges,
  hazards,
  zones,
  responders = [],
  route,
  simulationMode,
  online,
  compact = false,
  highlightZoneId,
  onSelectZone,
}: {
  nodes: LiveGraphNode[]
  edges: LiveGraphEdge[]
  hazards: LiveHazard[]
  zones: LiveZone[]
  responders?: LiveResponderMarker[]
  route?: LiveRoute
  simulationMode: boolean
  online: boolean
  compact?: boolean
  highlightZoneId?: string | null
  onSelectZone?: (zoneId: string) => void
}) {
  const containerRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<L.Map | null>(null)
  const fitRef = useRef<() => void>(() => {})
  const geoNodes = useMemo(
    () =>
      nodes.filter(
        (n): n is LiveGraphNode & { latitude: number; longitude: number } =>
          typeof n.latitude === 'number' &&
          Number.isFinite(n.latitude) &&
          typeof n.longitude === 'number' &&
          Number.isFinite(n.longitude),
      ),
    [nodes],
  )
  const hasGeo = geoNodes.length === nodes.length && nodes.length > 0
  const [schematic, setSchematic] = useState(false)
  const [osmTiles, setOsmTiles] = useState(false)
  const [layersOpen, setLayersOpen] = useState(false)
  const [visibleLayers, setVisibleLayers] = useState({
    corridor: true,
    roads: true,
    hazards: true,
    responders: true,
    zones: true,
  })
  const [selectedNodeId, setSelectedNodeId] = useState<string>('')

  useEffect(() => {
    const el = containerRef.current
    if (!el || nodes.length === 0) return
    const useSimple = schematic || !hasGeo
    const map = L.map(el, {
      crs: useSimple ? L.CRS.Simple : L.CRS.EPSG3857,
      attributionControl: false,
      zoomControl: false,
      zoomAnimation: false,
      fadeAnimation: false,
      scrollWheelZoom: false,
      minZoom: useSimple ? -1 : 10,
      maxZoom: useSimple ? 3 : 18,
    })
    mapRef.current = map

    const coordById = new Map<string, [number, number]>()
    nodes.forEach((n, idx) => {
      if (!useSimple && n.latitude !== null && n.longitude !== null) {
        coordById.set(n.node_id, [n.latitude, n.longitude])
      } else {
        const preset = SCHEMATIC_X[n.name] ?? [180 + idx * 170, 220 + ((idx % 2) * 90 - 45)]
        coordById.set(n.node_id, [-preset[1], preset[0]])
      }
    })

    if (!useSimple) {
      if (osmTiles && online) {
        L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
          maxZoom: 18,
          opacity: 0.45,
        }).addTo(map)
      }
      if (visibleLayers.corridor) {
        for (const seg of SOUTH_CORRIDOR_SEGMENTS) {
          L.polyline(seg.coordinates, {
            color: '#3e5c78',
            weight: 2,
            dashArray: '4 4',
            opacity: 0.72,
          })
            .addTo(map)
            .bindTooltip(`${seg.name}${seg.highway ? ` (${seg.highway})` : ''} · ${OSM_ATTRIBUTION}`)
        }
      }
      L.control.scale({ imperial: false, position: 'bottomright' }).addTo(map)
    }

    const activeRoads = new Set(route?.road_ids ?? [])
    const routeFeasible = route?.status === 'feasible'
    if (visibleLayers.roads) {
      for (const edge of edges) {
        const a = coordById.get(edge.source_node_id)
        const b = coordById.get(edge.destination_node_id)
        if (!a || !b) continue
        const style = edgeStyle(
          edge.road_id,
          visibleLayers.hazards ? hazards : [],
          activeRoads,
          routeFeasible,
        )
        const hasPolyline = !useSimple && Array.isArray(edge.polyline) && edge.polyline.length >= 2
        const shapePts = hasPolyline ? edge.polyline! : [a, b]
        const geomNote = hasPolyline ? 'Validated polyline' : 'Straight endpoints (schematic)'
        L.polyline(shapePts, {
          color: style.color,
          weight: style.weight,
          dashArray: style.dashArray,
          opacity: 0.92,
        })
          .addTo(map)
          .bindTooltip(
            `${edge.road_name || edge.road_id.slice(0, 8)} · ${edge.distance_m} m · ${style.label.replaceAll('_', ' ')} · ${geomNote}`,
          )
      }
    }

    if (!useSimple && visibleLayers.responders) {
      for (const resp of responders) {
        if (
          typeof resp.latitude !== 'number' ||
          !Number.isFinite(resp.latitude) ||
          typeof resp.longitude !== 'number' ||
          !Number.isFinite(resp.longitude)
        ) {
          continue
        }
        const tone =
          resp.position_status === 'fresh'
            ? 'teal'
            : resp.position_status === 'stale'
              ? 'amber'
              : 'slate'
        const ringColor =
          tone === 'teal' ? '#43dfc6' : tone === 'amber' ? '#ffc065' : '#94a3b8'
        if (typeof resp.accuracy_m === 'number' && Number.isFinite(resp.accuracy_m) && resp.accuracy_m > 0) {
          L.circle([resp.latitude, resp.longitude], {
            radius: Math.max(5, resp.accuracy_m),
            color: ringColor,
            weight: 1.5,
            fillColor: ringColor,
            fillOpacity: 0.14,
            interactive: false,
          }).addTo(map)
        }
        const ageText = resp.age_seconds != null ? `${resp.age_seconds}s ago` : 'unrecorded'
        const accText = resp.accuracy_m != null ? ` · ±${Math.round(resp.accuracy_m)}m` : ''
        L.marker([resp.latitude, resp.longitude], {
          icon: makePin(MapPin, tone, `${resp.username}`, false),
        })
          .addTo(map)
          .bindTooltip(
            `Responder ${resp.username} · ${resp.position_status.replaceAll('_', ' ')} (${ageText}${accText})`,
          )
      }
    }

    const zoneById = new Map(zones.map((z) => [z.zone_id, z]))
    if (visibleLayers.zones) {
      for (const node of nodes) {
        const pt = coordById.get(node.node_id)
        if (!pt) continue
        const z = node.zone_id ? zoneById.get(node.zone_id) : undefined
        const silentCandidate = Boolean(z?.outreach_candidate)
        const [Icon, tone] = nodeAppearance(node.kind, silentCandidate)
        const active =
          selectedNodeId === node.node_id ||
          (Boolean(highlightZoneId) && node.zone_id === highlightZoneId)
        const coordLabel =
          node.latitude !== null && node.longitude !== null
            ? `${node.latitude.toFixed(4)}°N, ${node.longitude.toFixed(4)}°E`
            : 'Unmapped coordinates'
        const marker = L.marker(pt, { icon: makePin(Icon, tone, node.name, active) })
          .addTo(map)
          .bindTooltip(
            `${node.name} (${node.kind}) · ${coordLabel}${z ? ` · Zone ${z.name} (${z.estimated_risk ?? 'unassessed'})` : ''}`,
          )
        marker.on('click', () => {
          setSelectedNodeId(node.node_id)
          if (node.zone_id && onSelectZone) onSelectZone(node.zone_id)
        })
      }
    }

    const fit = () => {
      if (!el.isConnected) return
      map.invalidateSize()
      const pts = [...coordById.values()]
      if (pts.length > 0) {
        map.fitBounds(L.latLngBounds(pts), { padding: [42, 42], animate: false })
      }
    }
    fitRef.current = fit
    fit()

    return () => {
      mapRef.current = null
      map.remove()
    }
  }, [
    edges,
    hazards,
    hasGeo,
    highlightZoneId,
    nodes,
    onSelectZone,
    online,
    osmTiles,
    responders,
    route?.road_ids,
    route?.status,
    schematic,
    selectedNodeId,
    visibleLayers,
    zones,
  ])

  const selectedNode =
    nodes.find((n) => n.node_id === selectedNodeId) ??
    (highlightZoneId ? nodes.find((n) => n.zone_id === highlightZoneId) : undefined) ??
    nodes[0]
  const selectedZone = selectedNode?.zone_id
    ? zones.find((z) => z.zone_id === selectedNode.zone_id)
    : undefined
  const connectedEdges = selectedNode
    ? edges.filter(
        (e) =>
          e.source_node_id === selectedNode.node_id || e.destination_node_id === selectedNode.node_id,
      )
    : []

  const polylineCount = edges.filter((e) => e.geometry_status === 'polyline').length
  const liveResponderCount = responders.filter(
    (r) => r.position_status === 'fresh' && r.latitude !== null && r.longitude !== null,
  ).length
  const trackedResponderCount = responders.filter(
    (r) => r.latitude !== null && r.longitude !== null,
  ).length

  if (nodes.length === 0) {
    return (
      <section className="panel pad">
        <h2>
          <Compass /> Operational road &amp; zone map
        </h2>
        <p className="muted">No road graph nodes loaded yet for this operation.</p>
      </section>
    )
  }

  return (
    <section className="panel pad stack-tight">
      <div className="between flex-wrap gap-2">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <h2>
              <Compass /> {simulationMode ? 'Synthetic road & zone map' : 'Live operational map'}
            </h2>
            {!schematic && hasGeo && (
              <span className="ops-badge-geo">
                {simulationMode
                  ? 'REAL GEOGRAPHY — SIMULATED DISASTER EXERCISE'
                  : 'REAL GEOGRAPHY — BENGALURU OSM (ODbL)'}
              </span>
            )}
          </div>
          <small className="muted">
            {schematic
              ? 'Schematic topology view · Coordinates preserved in details'
              : `WGS84 geographic graph · ${OSM_ATTRIBUTION}`}{' '}
            ·{' '}
            {route?.map_tiles_status === 'cached_snapshot'
              ? 'Cached tile snapshot'
              : `Offline vector overlay · Geometry: ${polylineCount}/${edges.length} polyline(s) · Responders: ${liveResponderCount} fresh / ${trackedResponderCount} mapped`}
          </small>
        </div>
        <div className="ops-actions">
          {hasGeo && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setSchematic((v) => !v)}
            >
              {schematic ? 'Switch to WGS84 view' : 'Switch to schematic'}
            </Button>
          )}
          {!schematic && hasGeo && (
            <div className="ops-layer-wrap">
              <Button
                type="button"
                size="sm"
                variant="outline"
                aria-expanded={layersOpen}
                onClick={() => setLayersOpen((v) => !v)}
              >
                <Layers /> Map layers
              </Button>
              {layersOpen && (
                <fieldset className="ops-layer-menu">
                  <legend className="sr-only">Map layers</legend>
                  {(
                    [
                      ['corridor', `Bengaluru OSM roads (${SOUTH_CORRIDOR_SEGMENTS.length})`],
                      ['roads', 'Operational road edges & routes'],
                      ['hazards', 'Blocked & restricted hazards'],
                      ['responders', 'Responder GPS & accuracy rings'],
                      ['zones', 'Zones & silent-zone beacons'],
                    ] as const
                  ).map(([key, labelText]) => (
                    <label key={key}>
                      <input
                        type="checkbox"
                        checked={visibleLayers[key]}
                        onChange={() =>
                          setVisibleLayers((prev) => ({ ...prev, [key]: !prev[key] }))
                        }
                      />
                      {labelText}
                    </label>
                  ))}
                  <label>
                    <input
                      type="checkbox"
                      checked={osmTiles}
                      disabled={!online}
                      onChange={(e) => setOsmTiles(e.target.checked)}
                    />
                    OSM street tiles {!online && '(offline)'}
                  </label>
                </fieldset>
              )}
            </div>
          )}
          <div className="ops-zoom-group" role="group" aria-label="Map zoom controls">
            <Button
              type="button"
              size="sm"
              variant="outline"
              aria-label="Zoom in map"
              onClick={() => mapRef.current?.zoomIn()}
            >
              <Plus />
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              aria-label="Zoom out map"
              onClick={() => mapRef.current?.zoomOut()}
            >
              <Minus />
            </Button>
            <Button type="button" size="sm" variant="outline" onClick={() => fitRef.current()}>
              <Scan /> Fit view
            </Button>
          </div>
        </div>
      </div>

      <div
        ref={containerRef}
        className={`ops-map${compact ? ' ops-map-compact' : ''}`}
        aria-label="Operational road and hazard map"
      />

      {selectedNode && (
        <div className="ops-map-inspector">
          <div className="between flex-wrap gap-2">
            <div className="flex items-center gap-2 flex-wrap">
              <strong>{selectedNode.name}</strong>
              <span className="ops-tag">{selectedNode.kind}</span>
              {selectedZone && (
                <span className={`ops-tag ${selectedZone.outreach_candidate ? 'purple' : 'teal'}`}>
                  {selectedZone.name} ·{' '}
                  {selectedZone.outreach_candidate
                    ? 'Silent-zone alert'
                    : selectedZone.estimated_risk ?? 'unassessed'}
                </span>
              )}
            </div>
            <small className="muted">
              {selectedNode.latitude !== null && selectedNode.longitude !== null
                ? `${selectedNode.latitude.toFixed(4)}° N, ${selectedNode.longitude.toFixed(4)}° E`
                : 'Unmapped WGS84 coordinates'}
            </small>
          </div>
          {connectedEdges.length > 0 && (
            <small className="muted">
              Connected roads:{' '}
              {connectedEdges
                .map((edge) => {
                  const roadHazard = hazards.find(
                    (h) => h.road_id === edge.road_id && h.operational_state !== 'cleared',
                  )
                  return `${edge.road_id.slice(0, 8)} (${edge.distance_m} m${
                    roadHazard ? ` · ${roadHazard.operational_state.replaceAll('_', ' ')}` : ''
                  })`
                })
                .join(' · ')}
            </small>
          )}
        </div>
      )}

      <div className="ops-legend">
        <span>
          <i className="ops-swatch teal" /> Calculated route
        </span>
        <span>
          <i className="ops-swatch red" /> Blocked hazard
        </span>
        <span>
          <i className="ops-swatch amber" /> Unverified hazard
        </span>
        <span>
          <i className="ops-swatch purple" /> Silent-zone alert
        </span>
        {hazards.some((h) => h.operational_state !== 'cleared') && (
          <span className="amber">
            <TriangleAlert className="inline w-4 h-4 mr-1" />
            {hazards.filter((h) => h.operational_state !== 'cleared').length} active hazard(s)
          </span>
        )}
      </div>
    </section>
  )
}
