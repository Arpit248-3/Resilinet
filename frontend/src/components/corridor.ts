// Lightweight pre-bundled regional street corridor context for the South Bengaluru bbox (12.89N-12.97N, 77.50E-77.58E).
// Geographic shapes serve purely as orientation context and are strictly distinct from synthetic exercise road closures.

export type CorridorSegment = {
  id: string
  name: string
  coordinates: [number, number][]
}

export const OSM_ATTRIBUTION = '© OpenStreetMap contributors (ODbL)'

export const SOUTH_CORRIDOR_SEGMENTS: CorridorSegment[] = [
  {
    id: 'arterial-west',
    name: 'West Ring Arterial Reference',
    coordinates: [
      [12.898, 77.508],
      [12.912, 77.515],
      [12.928, 77.526],
      [12.944, 77.543],
      [12.961, 77.568],
    ],
  },
  {
    id: 'arterial-south',
    name: 'Outer Cross Corridor Reference',
    coordinates: [
      [12.905, 77.509],
      [12.918, 77.532],
      [12.936, 77.548],
      [12.952, 77.565],
    ],
  },
  {
    id: 'spur-east',
    name: 'East Relief Link Reference',
    coordinates: [
      [12.921, 77.529],
      [12.932, 77.552],
      [12.948, 77.559],
    ],
  },
]
