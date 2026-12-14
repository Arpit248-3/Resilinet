import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { renderToStaticMarkup } from 'react-dom/server'
import {
  Compass,
  Crosshair,
  Droplets,
  House,
  Layers,
  Map as MapIcon,
  Maximize2,
  Minus,
  Plus,
  RadioTower,
  TriangleAlert,
  Utensils,
  Warehouse,
  X,
  type LucideIcon,
} from 'lucide-react'
import { type Operations, demo } from '@/api/client'
import { code } from '@/lib/utils'
import { Button } from './ui/button'
import { Sheet } from './ui/sheet'
import { terrain } from './terrain'

type Point = [number, number]
const positions: Record<string, Point> = {
  '001': [360, 122],
  '002': [688, 69],
  '003': [343, 303],
  '004': [750, 245],
  '005': [550, 315],
  '006': [125, 108],
  '007': [884, 343],
}
const bends: Record<string, Point[]> = {
  '201': [
    [169, 99],
    [203, 120],
    [235, 120],
    [257, 147],
    [296, 147],
  ],
  '202': [
    [104, 151],
    [132, 183],
    [170, 186],
    [213, 233],
    [250, 238],
    [269, 281],
  ],
  '203': [
    [383, 259],
    [378, 220],
    [403, 186],
    [394, 154],
  ],
  '204': [
    [393, 92],
    [438, 111],
    [506, 101],
    [549, 78],
    [606, 104],
    [641, 97],
  ],
  '205': [
    [400, 271],
    [446, 285],
    [494, 255],
    [543, 228],
    [605, 255],
    [664, 246],
    [713, 261],
  ],
  '206': [
    [417, 335],
    [470, 306],
    [512, 303],
  ],
  '207': [
    [599, 320],
    [632, 288],
    [690, 294],
    [717, 267],
  ],
  '208': [
    [598, 373],
    [683, 359],
    [717, 369],
    [787, 344],
    [823, 361],
  ],
}
const latlng = ([x, y]: Point): Point => [-y, x]
const layers = {
  incidents: 'Incidents',
  zones: 'Silent zones',
  facilities: 'Facilities',
  roads: 'Road network',
}
type Layer = keyof typeof layers
type Props = {
  ops: Operations
  onSelect: (id: string) => void
  selectedId?: string
  destination?: string
  alternativeRoadIds?: string[]
  large?: boolean
}

function marker(Icon: LucideIcon, color: string, label: string, selected = false) {
  return L.divIcon({
    className: 'pin-wrap',
    iconSize: [32, 32],
    iconAnchor: [16, 16],
    html: renderToStaticMarkup(
      <div className={'pin ' + color + (selected ? ' selected' : '')}>
        <Icon />
        <span>{label}</span>
      </div>,
    ),
  })
}
function ring(x: number, y: number, r: number) {
  return Array.from({ length: 72 }, (_, j) => {
    const a = (j * Math.PI) / 36,
      t = r * (1 + 0.09 * Math.sin(a * 3) + 0.065 * Math.cos(a * 5) + 0.06 * Math.sin(a * 7))
    return latlng([x + t * Math.cos(a), y + t * 0.8 * Math.sin(a)])
  })
}

export function RegionMap({
  ops,
  onSelect,
  selectedId,
  destination,
  alternativeRoadIds,
  large,
}: Props) {
  const ref = useRef<HTMLDivElement>(null)
  const api = useRef<{ zoom: (n: number) => void; reset: () => void }>(null)
  const callback = useRef(onSelect)
  callback.current = onSelect
  const [expanded, expand] = useState(false)
  const [options, show] = useState(false)
  const [coordinateMode, setCoordinateMode] = useState(false)
  const [visible, setVisible] = useState({ incidents: true, zones: true, facilities: true, roads: true })
  const title = destination ? 'Route map' : 'Incident map'
  const useSchematic = demo && !coordinateMode
  useEffect(() => {
    if (!ref.current || !ops.sites.length) return
    let active = true
    const container = ref.current
    const map = L.map(container, {
      crs: L.CRS.Simple,
      attributionControl: false,
      zoomControl: false,
      zoomAnimation: false,
      fadeAnimation: false,
      markerZoomAnimation: false,
      zoomSnap: 0,
      zoomDelta: 0.5,
      scrollWheelZoom: false,
      maxZoom: 4,
      minZoom: -2,
      maxBoundsViscosity: 1,
    })
    const points = new Map(
      ops.sites.map((site) => [
        site.id,
        useSchematic
          ? latlng(positions[code(site.id)])
          : ([site.location.latitude * 10000, site.location.longitude * 10000] as Point),
      ]),
    )
    const extent = L.latLngBounds([...points.values()])
    const background: L.LatLngBoundsExpression = [
      [-600, -220],
      [200, 1220],
    ]
    if (useSchematic) {
      L.imageOverlay(terrain(), background).addTo(map)
      map.setMaxBounds(background)
    }
    function reset() {
      if (!active || !container.isConnected) return
      map.invalidateSize()
      if (useSchematic) {
        const scale = Math.min(container.clientHeight / 404, container.clientWidth / 980)
        const zoom = Math.log2(Math.max(0.32, scale))
        map.setMinZoom(zoom)
        map.setView([-200, 500], zoom, { animate: false })
      } else map.fitBounds(extent, { padding: [54, 54], animate: false })
    }
    reset()
    api.current = { zoom: (d) => active && map.setZoom(map.getZoom() + d, { animate: false }), reset }
    const observer = new ResizeObserver(reset)
    observer.observe(container)
    const path = destination ? ops.routes[destination]?.road_ids : undefined
    const altPath = alternativeRoadIds?.length ? alternativeRoadIds : undefined
    const group = (id: string): [Layer, LucideIcon, string] => {
      const item = ops.active.find((r) => r.village_id === id)
      if (ops.potential_silent_zones.some((z) => z.village_id === id))
        return ['zones', RadioTower, 'purple']
      if (ops.depots.some((d) => d.id === id)) return ['facilities', Warehouse, 'teal']
      if (ops.shelters.some((d) => d.id === id)) return ['facilities', House, 'teal']
      if (item?.emergency) return ['incidents', TriangleAlert, 'red']
      return [
        'incidents',
        item?.detail?.sos.analysis.needs.includes('food') ? Utensils : Droplets,
        item ? 'amber' : 'blue',
      ]
    }
    for (const v of ops.villages) {
      const [layer, , color] = group(v.id)
      if (useSchematic && visible[layer] && ['red', 'purple'].includes(color)) {
        const [x, y] = positions[code(v.id)]
        L.polygon(ring(x, y, color === 'red' ? 98 : 88), {
          color: color === 'red' ? '#ff6268' : '#b183ff',
          weight: 1.5,
          dashArray: '6 5',
          opacity: 0.95,
          fillOpacity: 0.16,
          interactive: false,
        }).addTo(map)
      }
    }
    for (const road of ops.roads) {
      const isPrimary = path?.includes(road.id)
      const isAlternative = !isPrimary && altPath?.includes(road.id)
      if (!visible.roads && !isPrimary && !isAlternative) continue
      const p = [
        points.get(road.source_node_id)!,
        ...(useSchematic ? bends[code(road.id)].map(latlng) : []),
        points.get(road.destination_node_id)!,
      ]
      const text =
        'Road ' +
        code(road.id) +
        ' · ' +
        road.distance_m +
        ' m · ' +
        Math.round(road.hazard_severity * 100) +
        '% hazard' +
        (road.blocked ? ' · Blocked' : isPrimary ? ' · Primary route' : isAlternative ? ' · Alternative route' : '')
      L.polyline(p, {
        color: '#091725',
        weight: isPrimary ? 8 : isAlternative ? 7 : 5,
        opacity: 0.85,
        interactive: false,
      }).addTo(map)
      L.polyline(p, {
        color: road.blocked ? '#ff7875' : isPrimary ? '#32f9d7' : isAlternative ? '#77baff' : '#a3b8c7',
        weight: isPrimary ? 5 : isAlternative ? 4 : road.blocked ? 3 : 2,
        dashArray: road.blocked ? '6 7' : isAlternative ? '8 6' : undefined,
        opacity: isPrimary || isAlternative || road.blocked ? 1 : 0.85,
      })
        .addTo(map)
        .bindTooltip(text)
      if (road.blocked)
        L.marker(p[Math.floor(p.length / 2)], {
          icon: L.divIcon({
            className: 'closure',
            html: renderToStaticMarkup(<X />),
            iconSize: [18, 18],
          }),
          keyboard: false,
          title: text,
        })
          .addTo(map)
          .bindTooltip(text)
    }
    for (const site of ops.sites) {
      const [layer, Icon, color] = group(site.id)
      if (!visible[layer]) continue
      const isUnreachableDest =
        destination === site.id && ops.routes[destination]?.status === 'unreachable'
      const pinColor = isUnreachableDest ? 'red' : color
      const pin = L.marker(points.get(site.id)!, {
        icon: marker(
          Icon,
          pinColor,
          site.name + (isUnreachableDest ? ' (Unreachable)' : ''),
          selectedId === site.id || destination === site.id,
        ),
        title: site.name,
        riseOnHover: true,
        alt: site.name,
      })
        .addTo(map)
        .on('click', () => callback.current(site.id))
      const el = pin.getElement()!
      el.setAttribute('aria-label', 'Inspect ' + site.name)
      el.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          callback.current(site.id)
        }
      })
    }
    return () => {
      active = false
      observer.disconnect()
      map.remove()
      api.current = null
    }
  }, [ops, visible, destination, alternativeRoadIds, selectedId, useSchematic])

  return (
    <section className={'panel map-panel ' + (large ? 'full' : '')}>
      <div className="panel-head">
        <h2>
          <MapIcon />
          {title}
        </h2>
        <div className="flex gap-2 items-center flex-wrap">
          <small>
            {useSchematic
              ? 'Synthetic schematic · Not for navigation'
              : 'Fixture coordinate plot · No remote tiles'}
          </small>
          {demo && (
            <Button
              variant="outline"
              size="sm"
              aria-label={coordinateMode ? 'Switch to schematic view' : 'Switch to coordinate plot'}
              aria-pressed={coordinateMode}
              onClick={() => setCoordinateMode(!coordinateMode)}
            >
              <Compass />
              <span>{coordinateMode ? 'Schematic' : 'Coords'}</span>
            </Button>
          )}
          <Button
            variant="outline"
            size="sm"
            aria-label="Map layers"
            aria-expanded={options}
            onClick={() => show(!options)}
          >
            <Layers />
            <span>Layers</span>
          </Button>
          {!large && (
            <Button variant="ghost" size="icon" aria-label="Expand map" onClick={() => expand(true)}>
              <Maximize2 />
            </Button>
          )}
        </div>
      </div>
      <div className="geo">
        {ops.sites.length ? (
          <div className="leaf-map" ref={ref} aria-label={title} role="region" />
        ) : (
          <p className="pad muted">No locations available.</p>
        )}
        {options && (
          <fieldset className="layer-menu">
            {(Object.keys(layers) as Layer[]).map((key) => (
              <label key={key}>
                <input
                  type="checkbox"
                  checked={visible[key]}
                  onChange={() => setVisible({ ...visible, [key]: !visible[key] })}
                />
                {layers[key]}
              </label>
            ))}
          </fieldset>
        )}
        {!!ops.sites.length && (
          <div className="zoom">
            <button aria-label="Zoom in" onClick={() => api.current?.zoom(0.5)}>
              <Plus />
            </button>
            <button aria-label="Zoom out" onClick={() => api.current?.zoom(-0.5)}>
              <Minus />
            </button>
            <button aria-label="Recenter" onClick={() => api.current?.reset()}>
              <Crosshair />
            </button>
          </div>
        )}
      </div>
      <div className="legend">
        <span>
          <i className="red" />
          Critical
        </span>
        <span>
          <i className="amber" />
          Incident
        </span>
        <span>
          <i className="purple" />
          Silent zone
        </span>
        <span>
          <i className="teal" />
          Facility
        </span>
        <span>
          <i className="line red" />
          Blocked road
        </span>
        {destination && (
          <span>
            <i className="line teal" />
            Route
          </span>
        )}
        {alternativeRoadIds && alternativeRoadIds.length > 0 && (
          <span>
            <i className="line blue" />
            Alternative
          </span>
        )}
      </div>
      {expanded && (
        <Sheet title="Map explorer" wide close={() => expand(false)}>
          <RegionMap
            large
            ops={ops}
            destination={destination}
            alternativeRoadIds={alternativeRoadIds}
            onSelect={(id) => {
              expand(false)
              onSelect(id)
            }}
          />
        </Sheet>
      )}
    </section>
  )
}
