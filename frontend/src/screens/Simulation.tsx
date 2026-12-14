import { useState } from 'react'
import { Download, FlaskConical, RotateCcw, SlidersHorizontal } from 'lucide-react'
import { type Operations, demo } from '@/api/client'
import { Button } from '@/components/ui/button'
import { code, pct, words } from '@/lib/utils'

export default function Simulation({ ops }: { ops: Operations }) {
  const [village, setVillage] = useState(ops.villages[0])
  const [inventory, setStock] = useState(ops.inventory)
  const [roads, setRoads] = useState(ops.roads)
  if (!demo || !village) return <p className="state">The lab requires the local flood exercise.</p>
  // These are edits to a private draft, never to the snapshot or the simulation engine.
  const scenario = {
    version: 'flood-v1',
    as_of: ops.as_of,
    villages: ops.villages.map((v) => (v.id === village.id ? village : v)),
    reports: ops.reports,
    inventory,
    depot: ops.depots[0],
    shelter: ops.shelters[0],
    roads,
    blockage_reports: ops.blockages.filter((b) => roads.some((r) => r.id === b.road_id && r.blocked)),
    potential_silent_zone_ids: ops.potential_silent_zones.map((z) => z.village_id),
  }
  const json = JSON.stringify(scenario, null, 2)
  return (
    <div className="stack">
      <p className="notice amber">
        Draft only. Phase 6 will run experiments and recalculate results. The exported scenario keeps
        baseline investigation labels and includes only recorded blockage observations on roads still
        closed.
      </p>
      <div className="two">
        <section className="panel">
          <div className="panel-head">
            <h2>
              <SlidersHorizontal />
              Exercise inputs
            </h2>
          </div>
          <div className="pad stack">
            <label>
              Target area
              <select
                value={village.id}
                onChange={(e) => setVillage(ops.villages.find((v) => v.id === e.target.value)!)}
              >
                {ops.villages.map((v) => (
                  <option value={v.id} key={v.id}>
                    {v.name}
                  </option>
                ))}
              </select>
            </label>
            <small>Choosing another area resets the previous area's estimates.</small>
            {(['hazard_severity', 'connectivity_estimate'] as const).map((field) => (
              <label key={field}>
                {words(field)} · {pct(village[field])}
                <input
                  type="range"
                  min={0}
                  max={100}
                  value={Math.round(village[field] * 100)}
                  onChange={(e) => setVillage({ ...village, [field]: Number(e.target.value) / 100 })}
                />
              </label>
            ))}
            {inventory.map((i, index) => (
              <label key={i.sku}>
                {words(i.sku)} · {i.on_hand} on hand
                <input
                  type="range"
                  min={i.reserved}
                  max={ops.inventory[index].on_hand}
                  value={i.on_hand}
                  onChange={(e) =>
                    setStock(
                      inventory.map((row) =>
                        row === i ? { ...i, on_hand: Number(e.target.value) } : row,
                      ),
                    )
                  }
                />
              </label>
            ))}
          </div>
        </section>
        <section className="panel">
          <div className="panel-head">
            <h2>
              <FlaskConical />
              Road closures
            </h2>
            <span className="count">{roads.filter((r) => r.blocked).length}</span>
          </div>
          <div className="pad stack">
            {roads.map((r) => (
              <label className="flex gap-3 items-center" key={r.id}>
                <input
                  type="checkbox"
                  checked={r.blocked}
                  onChange={() =>
                    setRoads(roads.map((row) => (row === r ? { ...r, blocked: !r.blocked } : row)))
                  }
                />
                {code(r.id)} · {ops.name(r.source_node_id)} → {ops.name(r.destination_node_id)}
              </label>
            ))}
          </div>
        </section>
      </div>
      <div className="flex gap-3 flex-wrap">
        <Button
          variant="outline"
          onClick={() => {
            setVillage(ops.villages[0])
            setStock(ops.inventory)
            setRoads(ops.roads)
          }}
        >
          <RotateCcw />
          Reset draft
        </Button>
        <a
          className="btn btn-primary btn-normal inline-flex font-semibold items-center gap-2"
          href={'data:application/json;charset=utf-8,' + encodeURIComponent(json)}
          download="flood-v1-draft.json"
        >
          <Download />
          Export draft
        </a>
      </div>
      <details className="panel pad">
        <summary>Scenario JSON</summary>
        <pre>{json}</pre>
      </details>
    </div>
  )
}
