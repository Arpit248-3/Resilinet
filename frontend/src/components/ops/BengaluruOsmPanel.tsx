import { useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import { AlertTriangle, Compass, RotateCcw, Route as RouteIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  BENGALURU_ROUTE_PRESETS,
  calculateBrowserOsmRoute,
  type OsmGraphDataset,
} from '@/lib/osmRouting'

export function BengaluruOsmPanel() {
  const [dataset, setDataset] = useState<OsmGraphDataset | null>(null)
  const [loadError, setLoadError] = useState('')
  const [presetId, setPresetId] = useState(BENGALURU_ROUTE_PRESETS[0].id)
  const [blockedWays, setBlockedWays] = useState<number[]>([])
  const mapElRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<L.Map | null>(null)

  useEffect(() => {
    let active = true
    import('@/data/bengaluruGraph.json')
      .then((mod) => {
        if (active) setDataset(mod.default as unknown as OsmGraphDataset)
      })
      .catch(() => {
        if (active) setLoadError('Could not load local South Bengaluru OSM road graph.')
      })
    return () => {
      active = false
    }
  }, [])

  const preset =
    BENGALURU_ROUTE_PRESETS.find((p) => p.id === presetId) ?? BENGALURU_ROUTE_PRESETS[0]

  const unblockedBaseline = useMemo(() => {
    if (!dataset) return null
    return calculateBrowserOsmRoute(dataset, preset.originNodeId, preset.destNodeId, [])
  }, [dataset, preset])

  const routeResult = useMemo(() => {
    if (!dataset) return null
    return calculateBrowserOsmRoute(dataset, preset.originNodeId, preset.destNodeId, blockedWays)
  }, [dataset, preset, blockedWays])

  const toggleableWays = useMemo(() => {
    if (!dataset || !unblockedBaseline) return []
    const byWay = new Map<number, string>()
    for (const edge of dataset.graph.edges) {
      if (unblockedBaseline.primary.osmWayIds.includes(edge.osm_way_id)) {
        if (!byWay.has(edge.osm_way_id)) byWay.set(edge.osm_way_id, edge.road_name)
      }
    }
    return Array.from(byWay.entries()).map(([wayId, name]) => ({ wayId, name }))
  }, [dataset, unblockedBaseline])

  useEffect(() => {
    const el = mapElRef.current
    if (!el || !dataset || !routeResult) return

    const map = L.map(el, {
      crs: L.CRS.EPSG3857,
      attributionControl: false,
      zoomControl: false,
      zoomAnimation: false,
      fadeAnimation: false,
      scrollWheelZoom: false,
      minZoom: 13,
      maxZoom: 18,
    })
    mapRef.current = map

    const blockedSet = new Set(blockedWays)
    for (const edge of dataset.graph.edges) {
      const isBlocked = blockedSet.has(edge.osm_way_id)
      L.polyline(edge.polyline, {
        color: isBlocked ? '#ff7680' : '#3a5570',
        weight: isBlocked ? 4 : 1.7,
        dashArray: isBlocked ? '6 5' : undefined,
        opacity: isBlocked ? 0.95 : 0.65,
      })
        .addTo(map)
        .bindTooltip(
          `${edge.road_name} (way ${edge.osm_way_id}) · ${edge.distance_m} m${isBlocked ? ' · SIMULATED BLOCKED' : ''}`,
        )
    }

    if (routeResult.alternative && routeResult.alternative.polyline.length >= 2) {
      L.polyline(routeResult.alternative.polyline, {
        color: '#6fb4ff',
        weight: 4,
        dashArray: '8 6',
        opacity: 0.9,
      })
        .addTo(map)
        .bindTooltip(
          `Alternative route · ${(routeResult.alternative.distanceM ?? 0).toFixed(1)} m`,
        )
    }

    if (routeResult.primary.status === 'found' && routeResult.primary.polyline.length >= 2) {
      L.polyline(routeResult.primary.polyline, {
        color: '#43dfc6',
        weight: 5,
        opacity: 0.95,
      })
        .addTo(map)
        .bindTooltip(
          `Active shortest path · ${(routeResult.primary.distanceM ?? 0).toFixed(1)} m`,
        )
    }

    const originNode = dataset.graph.nodes.find((n) => n.node_id === preset.originNodeId)
    const destNode = dataset.graph.nodes.find((n) => n.node_id === preset.destNodeId)
    const fitPts: [number, number][] = []
    if (originNode) {
      fitPts.push([originNode.latitude, originNode.longitude])
      L.circleMarker([originNode.latitude, originNode.longitude], {
        radius: 7,
        color: '#ffffff',
        weight: 2,
        fillColor: '#0d9488',
        fillOpacity: 1,
      })
        .addTo(map)
        .bindTooltip(`Origin junction #${originNode.node_id}`)
    }
    if (destNode) {
      fitPts.push([destNode.latitude, destNode.longitude])
      L.circleMarker([destNode.latitude, destNode.longitude], {
        radius: 7,
        color: '#ffffff',
        weight: 2,
        fillColor: '#e83a4e',
        fillOpacity: 1,
      })
        .addTo(map)
        .bindTooltip(`Destination junction #${destNode.node_id}`)
    }

    if (routeResult.primary.polyline.length >= 2) {
      fitPts.push(...routeResult.primary.polyline)
    } else if (unblockedBaseline?.primary.polyline.length) {
      fitPts.push(...unblockedBaseline.primary.polyline)
    }
    if (fitPts.length >= 2) {
      map.fitBounds(L.latLngBounds(fitPts), { padding: [36, 36], animate: false })
    }
    L.control.scale({ imperial: false, position: 'bottomright' }).addTo(map)

    return () => {
      mapRef.current = null
      map.remove()
    }
  }, [dataset, routeResult, blockedWays, preset, unblockedBaseline])

  if (loadError) return <p className="red">{loadError}</p>
  if (!dataset || !routeResult) {
    return <p className="muted">Loading offline South Bengaluru OSM corridor graph…</p>
  }

  return (
    <div className="stack">
      <div className="notice teal">
        <Compass />
        <div>
          <strong>REAL GEOGRAPHY — SIMULATED DISASTER EXERCISE</strong>
          <div>
            <small>
              {dataset.metadata.region} · {dataset.metadata.way_count} OSM ways /{' '}
              {dataset.metadata.node_count} intersections /{' '}
              {dataset.metadata.routable_segment_count} directed segments ·{' '}
              {dataset.metadata.attribution} ({dataset.metadata.license}). Road closures below are
              simulated disaster interruptions.
            </small>
          </div>
        </div>
      </div>

      <section className="panel pad stack">
        <div className="between flex-wrap gap-2">
          <h2>
            <RouteIcon /> South Bengaluru OSM Shortest-Path &amp; Detour Engine (Offline Vector Graph)
          </h2>
          <div className="flex gap-2 flex-wrap">
            {blockedWays.length > 0 && (
              <Button type="button" size="sm" variant="outline" onClick={() => setBlockedWays([])}>
                <RotateCcw /> Clear closures ({blockedWays.length})
              </Button>
            )}
          </div>
        </div>

        <div className="selector">
          <label>
            Corridor mission route
            <select
              value={presetId}
              onChange={(e) => {
                setPresetId(e.target.value)
                setBlockedWays([])
              }}
            >
              {BENGALURU_ROUTE_PRESETS.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </label>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() =>
              setBlockedWays((prev) =>
                prev.includes(preset.suggestedBlockWayId)
                  ? prev.filter((id) => id !== preset.suggestedBlockWayId)
                  : [...prev, preset.suggestedBlockWayId],
              )
            }
          >
            {blockedWays.includes(preset.suggestedBlockWayId)
              ? `Reopen ${preset.suggestedBlockName}`
              : `Simulate blocking ${preset.suggestedBlockName}`}
          </Button>
        </div>

        <div className="stack-tight">
          <small className="muted">Toggle simulated disaster closures on active primary OSM ways:</small>
          <div className="flex gap-2 flex-wrap">
            {toggleableWays.map(({ wayId, name }) => {
              const blocked = blockedWays.includes(wayId)
              return (
                <button
                  key={wayId}
                  type="button"
                  aria-pressed={blocked}
                  className={`btn btn-small ${blocked ? 'btn-destructive' : 'btn-outline'}`}
                  onClick={() =>
                    setBlockedWays((prev) =>
                      prev.includes(wayId) ? prev.filter((id) => id !== wayId) : [...prev, wayId],
                    )
                  }
                >
                  {blocked ? `Blocked: ${name}` : `Passable: ${name}`} (#{wayId})
                </button>
              )
            })}
          </div>
        </div>

        <div
          ref={mapElRef}
          className="ops-map"
          aria-label="South Bengaluru OpenStreetMap road corridor routing map"
        />

        <div className="ops-two-col">
          <div className="ops-ai-box stack-tight">
            <div className="between">
              <strong>Calculated route result</strong>
              <span className={`ops-tag ${routeResult.primary.status === 'found' ? 'teal' : 'red'}`}>
                {routeResult.primary.status === 'found' ? 'Route found' : 'Unreachable'}
              </span>
            </div>
            {routeResult.primary.status === 'found' ? (
              <>
                <p className="teal">
                  <b>{(routeResult.primary.distanceM ?? 0).toFixed(1)} m</b> (
                  {((routeResult.primary.distanceM ?? 0) / 1000).toFixed(2)} km) ·{' '}
                  {routeResult.primary.edgeIds.length} street segment(s)
                </p>
                <small>
                  <b>Streets:</b> {routeResult.primary.roadNames.join(' → ')}
                </small>
                <small className="muted">
                  OSM Ways: {routeResult.primary.osmWayIds.join(', ')}
                </small>
              </>
            ) : (
              <p className="red">
                <AlertTriangle className="inline w-4 h-4 mr-1" /> Destination unreachable under active
                simulated Bengaluru road closures. Clear a road closure above to restore access.
              </p>
            )}
          </div>

          <div className="ops-ai-box stack-tight">
            <strong>Alternative detour &amp; excluded OSM ways</strong>
            {routeResult.alternative ? (
              <small className="teal">
                Detour available: {(routeResult.alternative.distanceM ?? 0).toFixed(1)} m via{' '}
                {routeResult.alternative.roadNames.join(' → ')}
              </small>
            ) : (
              <small className="muted">No distinct secondary detour under current closure set.</small>
            )}
            <small className="muted">
              Excluded ways ({routeResult.excludedWays.length}):{' '}
              {routeResult.excludedWays.length > 0
                ? routeResult.excludedWays.map((w) => `${w.roadName} (#${w.osmWayId})`).join(', ')
                : 'None — all 180 OSM ways open.'}
            </small>
            <small className="muted">
              Extracted {dataset.metadata.extracted_at_utc.slice(0, 10)} · {dataset.metadata.attribution}
            </small>
          </div>
        </div>
      </section>
    </div>
  )
}
