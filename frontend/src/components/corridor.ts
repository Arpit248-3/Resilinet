// Pre-bundled South Bengaluru OpenStreetMap road corridor dataset (© OpenStreetMap contributors, ODbL 1.0).
// Geographic shapes provide real Indian road-network orientation and remain strictly distinct from synthetic disaster hazards.

import corridorData from '@/data/bengaluruCorridor.json'

export type CorridorSegment = {
  id: string
  osm_way_id?: number
  name: string
  highway?: string
  oneway?: boolean
  coordinates: [number, number][]
}

export const OSM_ATTRIBUTION = corridorData.metadata.attribution || '© OpenStreetMap contributors (ODbL)'
export const BENGALURU_CORRIDOR_METADATA = corridorData.metadata
export const SOUTH_CORRIDOR_SEGMENTS: CorridorSegment[] = corridorData.segments as CorridorSegment[]
