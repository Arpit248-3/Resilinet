import { useState } from 'react'
import { AlertTriangle, BrainCircuit, FlaskConical, Play, RotateCcw, Route } from 'lucide-react'
import { disaster, request } from '@/api/operational'
import { Button } from '@/components/ui/button'

type CoverageMetrics = {
  demand: number
  simulated_fulfilled: number
  unmet: number
  fulfillment_fraction: number
}

type AllocOutcome = {
  village_id: string
  sku: string
  requested: number
  proposed: number
  unmet: number
  critical: boolean
  reachable: boolean
  reasons: string[]
}

type LiveSimResult = {
  simulation_only: boolean
  persisted: boolean
  as_of: string
  input_sha256: string
  elapsed_ms: number
  provenance: {
    seed: number
    capacity: number
    applied_operations: string[]
    versions?: Record<string, string>
  }
  warnings: string[]
  snapshot: {
    villages: { id: string; name: string; hazard_severity: number; connectivity_estimate: number | null }[]
    roads: { id: string; source_node_id: string; destination_node_id: string; distance_m: number; blocked: boolean }[]
    inventory: { depot_id: string; sku: string; on_hand: number; reserved: number }[]
  }
  allocation_fcfs: {
    critical: CoverageMetrics
    overall: CoverageMetrics
    stock_conserved: boolean
    load_used: number
    capacity_left: number
    outcomes: AllocOutcome[]
  }
  allocation_priority: {
    critical: CoverageMetrics
    overall: CoverageMetrics
    stock_conserved: boolean
    load_used: number
    capacity_left: number
    critical_escalations: string[]
    unreachable_requests: string[]
    outcomes: AllocOutcome[]
  }
  zone_reviews: Record<string, { classification: string; outreach_candidate?: boolean; reasons?: string[] }>
  route_reviews: Record<
    string,
    {
      primary: { route: { status: string; distance_m: number | null }; node_ids?: string[] }
      alternative: { route: { status: string; distance_m: number | null } } | null
      excluded: { road_id: string; reason: string }[]
    }
  >
  briefing: {
    headline: string
    allocation_summary?: string
    routing_alerts: string[]
    silent_zone_actions: string[]
    caveats: string[]
  }
}

export function LiveCustomSimulation({
  opsToken,
  opsRole,
}: {
  opsToken?: string
  opsRole?: string
}) {
  const [seed, setSeed] = useState(1729)
  const [capacity, setCapacity] = useState(80)
  const [waterStock, setWaterStock] = useState(18)
  const [foodStock, setFoodStock] = useState(10)
  const [sosVillageId, setSosVillageId] = useState('00000000-0000-4000-8000-000000000001')
  const [sosText, setSosText] = useState('')
  const [sosSku, setSosSku] = useState<'water_pack' | 'food_box'>('water_pack')
  const [sosQty, setSosQty] = useState(12)
  const [closedRoadIds, setClosedRoadIds] = useState<string[]>(['00000000-0000-4000-8000-000000000201'])
  const [conflictVillageId, setConflictVillageId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<LiveSimResult>()

  const canRun = Boolean(disaster && opsToken && opsRole === 'coordinator')

  if (!disaster || !canRun) {
    return (
      <section className="panel pad stack">
        <div className="between flex-wrap gap-2">
          <h2>
            <FlaskConical /> Live custom Python simulation
          </h2>
          <span className="badge muted">Requires coordinator session</span>
        </div>
        <p className="notice amber">
          Sign in with your coordinator account under <a href="#operations">Operations overview</a> to run
          live isolated simulations through <code>POST /api/disasters/{'{id}'}/simulation/run</code> (backed by{' '}
          <code>decision_engine.orchestrator.run_live_simulation</code>). All outputs remain isolated (
          <code>persisted: false</code>).
        </p>
      </section>
    )
  }

  const roads = result?.snapshot.roads ?? [
    { id: '00000000-0000-4000-8000-000000000201', source_node_id: 'Depot', destination_node_id: 'Willow', distance_m: 1200, blocked: true },
    { id: '00000000-0000-4000-8000-000000000202', source_node_id: 'Depot', destination_node_id: 'Mill', distance_m: 900, blocked: false },
    { id: '00000000-0000-4000-8000-000000000203', source_node_id: 'Mill', destination_node_id: 'Willow', distance_m: 1400, blocked: false },
  ]
  const villages = result?.snapshot.villages ?? [
    { id: '00000000-0000-4000-8000-000000000001', name: 'Willow Bend', hazard_severity: 0.8, connectivity_estimate: 0.72 },
    { id: '00000000-0000-4000-8000-000000000002', name: 'Reed Crossing', hazard_severity: 0.95, connectivity_estimate: 0.05 },
    { id: '00000000-0000-4000-8000-000000000003', name: 'Mill Bank', hazard_severity: 0.65, connectivity_estimate: 0.82 },
    { id: '00000000-0000-4000-8000-000000000004', name: 'Silt Hollow', hazard_severity: 0.88, connectivity_estimate: 0.12 },
    { id: '00000000-0000-4000-8000-000000000005', name: 'High Meadow', hazard_severity: 0.25, connectivity_estimate: 0.75 },
  ]
  const villageName = (id: string) => villages.find((v) => v.id === id)?.name ?? id.slice(0, 8)

  async function executeLiveRun() {
    if (busy || !opsToken) return
    setBusy(true)
    setError('')
    try {
      const roadStates = roads.map((r) => ({
        road_id: r.id,
        blocked: closedRoadIds.includes(r.id),
      }))
      const payload = {
        schema_version: 1,
        seed,
        capacity,
        inventory_available: [
          { sku: 'water_pack', quantity: waterStock },
          { sku: 'food_box', quantity: foodStock },
        ],
        sos_injections: sosText.trim()
          ? [{ village_id: sosVillageId, text: sosText.trim(), locale: 'en-IN', sku: sosSku, quantity: sosQty }]
          : [],
        conflicting_villages: conflictVillageId ? [conflictVillageId] : [],
        road_states: roadStates,
      }
      const res = await request<LiveSimResult>(
        `/api/disasters/${disaster}/simulation/run`,
        opsToken,
        payload,
        'POST',
      )
      setResult(res)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Simulation execution failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="stack">
      <section className="panel pad stack">
        <div className="between flex-wrap gap-2">
          <div>
            <h2>
              <FlaskConical /> Live custom Python simulation engine
            </h2>
            <small className="muted">
              Executes <code>decision_engine.orchestrator.run_live_simulation</code> via FastAPI (
              <code>simulation_only: true</code> · <code>persisted: false</code>)
            </small>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              setSeed(1729)
              setCapacity(80)
              setWaterStock(18)
              setFoodStock(10)
              setSosText('')
              setClosedRoadIds(['00000000-0000-4000-8000-000000000201'])
              setConflictVillageId('')
            }}
          >
            <RotateCcw /> Reset inputs
          </Button>
        </div>

        <div className="ops-two-col">
          <div className="stack">
            <div className="ops-actions">
              <label>
                Seed
                <input type="number" min={1} max={999999} value={seed} onChange={(e) => setSeed(Number(e.target.value))} />
              </label>
              <label>
                Vehicle capacity
                <input type="number" min={1} max={500} value={capacity} onChange={(e) => setCapacity(Number(e.target.value))} />
              </label>
              <label>
                Water packs
                <input type="number" min={0} max={500} value={waterStock} onChange={(e) => setWaterStock(Number(e.target.value))} />
              </label>
              <label>
                Food boxes
                <input type="number" min={0} max={500} value={foodStock} onChange={(e) => setFoodStock(Number(e.target.value))} />
              </label>
            </div>

            <div className="stack-tight">
              <label>
                Inject new fictional SOS (optional)
                <textarea
                  rows={2}
                  placeholder="e.g. Six people trapped by flash floodwater, two elderly need medical help, drinking water exhausted"
                  value={sosText}
                  onChange={(e) => setSosText(e.target.value)}
                />
              </label>
              <div className="ops-actions">
                <label>
                  Village
                  <select value={sosVillageId} onChange={(e) => setSosVillageId(e.target.value)}>
                    {villages.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Requested SKU
                  <select value={sosSku} onChange={(e) => setSosSku(e.target.value as 'water_pack' | 'food_box')}>
                    <option value="water_pack">water_pack</option>
                    <option value="food_box">food_box</option>
                  </select>
                </label>
                <label>
                  Quantity
                  <input type="number" min={1} max={200} value={sosQty} onChange={(e) => setSosQty(Number(e.target.value))} />
                </label>
              </div>
            </div>
          </div>

          <div className="stack">
            <label>
              Inject conflicting evidence report in village
              <select value={conflictVillageId} onChange={(e) => setConflictVillageId(e.target.value)}>
                <option value="">None</option>
                {villages.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
              </select>
            </label>
            <div className="stack-tight">
              <small className="muted">Road closures (Real NetworkX recalculation):</small>
              {roads.slice(0, 6).map((r) => {
                const blocked = closedRoadIds.includes(r.id)
                return (
                  <label key={r.id} className="ops-inline-check">
                    <input
                      type="checkbox"
                      checked={blocked}
                      onChange={() =>
                        setClosedRoadIds((prev) =>
                          prev.includes(r.id) ? prev.filter((id) => id !== r.id) : [...prev, r.id],
                        )
                      }
                    />
                    Road {r.id.slice(-4)} ({r.distance_m} m)
                  </label>
                )
              })}
            </div>
          </div>
        </div>

        <div className="ops-actions">
          <Button type="button" disabled={busy} onClick={() => void executeLiveRun()}>
            <Play /> {busy ? 'Running Python engine…' : 'Run live Python simulation'}
          </Button>
        </div>

        {error && (
          <p className="notice amber" role="alert">
            <AlertTriangle /> {error}
          </p>
        )}
      </section>

      {result && (
        <div className="stack">
          <div className="ops-two-col">
            <section className="panel pad stack-tight">
              <b>FCFS baseline</b>
              <p>
                Critical coverage: <b>{Math.round(result.allocation_fcfs.critical.fulfillment_fraction * 100)}%</b> (
                {result.allocation_fcfs.critical.simulated_fulfilled}/{result.allocation_fcfs.critical.demand})
              </p>
              <p>
                Overall coverage: <b>{Math.round(result.allocation_fcfs.overall.fulfillment_fraction * 100)}%</b> (
                {result.allocation_fcfs.overall.simulated_fulfilled}/{result.allocation_fcfs.overall.demand} · Unmet{' '}
                {result.allocation_fcfs.overall.unmet})
              </p>
              <small className="muted">
                Stock conserved: {result.allocation_fcfs.stock_conserved ? 'Yes' : 'No'} · Load used:{' '}
                {result.allocation_fcfs.load_used}/{capacity}
              </small>
            </section>

            <section className="panel pad stack-tight">
              <b className="teal">Priority-based allocation (Humanitarian)</b>
              <p>
                Critical coverage:{' '}
                <b className="teal">
                  {Math.round(result.allocation_priority.critical.fulfillment_fraction * 100)}%
                </b>{' '}
                ({result.allocation_priority.critical.simulated_fulfilled}/
                {result.allocation_priority.critical.demand})
              </p>
              <p>
                Overall coverage: <b>{Math.round(result.allocation_priority.overall.fulfillment_fraction * 100)}%</b> (
                {result.allocation_priority.overall.simulated_fulfilled}/{result.allocation_priority.overall.demand} ·
                Unmet {result.allocation_priority.overall.unmet})
              </p>
              <small className="muted">
                Stock conserved: {result.allocation_priority.stock_conserved ? 'Yes' : 'No'} · Load used:{' '}
                {result.allocation_priority.load_used}/{capacity}
              </small>
            </section>
          </div>

          <section className="panel pad stack-tight">
            <div className="between flex-wrap gap-2">
              <b>
                <BrainCircuit className="inline w-4 h-4 mr-1" /> Live Engine Output &amp; Provenance
              </b>
              <small className="muted">
                {result.elapsed_ms.toFixed(1)} ms · Input SHA {result.input_sha256.slice(0, 12)} ·
                Persisted: {String(result.persisted)}
              </small>
            </div>
            <p>{result.briefing.headline}</p>
            {result.allocation_priority.outcomes.map((o, idx) => (
              <small key={idx} className="muted">
                <b>{villageName(o.village_id)}</b> ({o.sku}): requested {o.requested}, proposed {o.proposed}, unmet{' '}
                {o.unmet}, reachable {o.reachable ? 'yes' : 'NO'} — {o.reasons.join(' ')}
              </small>
            ))}
            {Object.entries(result.route_reviews).map(([vid, rv]) => (
              <small key={vid}>
                <Route className="inline w-3 h-3 mr-1" /> <b>{villageName(vid)}</b>: primary{' '}
                {rv.primary.route.status} ({rv.primary.route.distance_m ?? 'unreachable'} m)
                {rv.alternative?.route ? ` · alt ${rv.alternative.route.status} (${rv.alternative.route.distance_m ?? '—'} m)` : ''}
                {rv.excluded.length > 0 ? ` · excluded: ${rv.excluded.map((e) => e.reason).join(', ')}` : ''}
              </small>
            ))}
          </section>
        </div>
      )}
    </div>
  )
}
