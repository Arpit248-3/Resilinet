import { useState } from 'react'
import { z } from 'zod'
import { Button } from '@/components/ui/button'
import { disaster, request, scopePath as base } from '@/api/operational'
import { detail, readable, type OpsSession } from '@/types/operations'

const drillResult = z.object({
  simulation_run_id: z.uuid(),
  step_index: z.int(),
  max_steps: z.int(),
  status: z.enum(['running', 'paused', 'completed']),
  current_stage: z.string().nullable(),
  simulated_state: z.object({
    reports: z.int().optional(),
    reserved: z.int().optional(),
    delivered: z.int().optional(),
    route_invalidated: z.boolean().optional(),
    replacement_route: z.object({ distance_m: z.number() }).optional(),
    simulated_receipt: z.object({ verified_in_exercise: z.boolean() }).optional(),
    simulated_dashboard: z.object({ in_transit: z.int(), reconciliation_errors: z.int() }).optional(),
  }),
})

export function ExerciseDrill({ session, online }: { session: OpsSession; online: boolean }) {
  const key = 'drill.' + disaster + '.' + session.actor
  const [view, show] = useState<z.infer<typeof drillResult>>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const state = view?.simulated_state
  const disabled = !online || busy

  async function control(action: 'start' | 'step' | 'pause' | 'resume' | 'reset' | 'load', steps = 1) {
    if (disabled) return
    wait(true)
    fail('')
    try {
      const id = action === 'start' ? crypto.randomUUID() : sessionStorage.getItem(key)
      if (!id) throw new Error('No drill in this tab')
      const url =
        base +
        '/simulation/runs' +
        (action === 'start' ? '' : '/' + id + (action === 'load' ? '' : '/' + action))
      const body =
        action === 'load'
          ? undefined
          : {
              schema_version: 1,
              request_id: crypto.randomUUID(),
              ...(action === 'start' ? { simulation_run_id: id } : {}),
              ...(action === 'step' ? { steps, expected_step_index: view?.step_index } : {}),
            }
      const result = drillResult.parse(await request(url, session.token, body))
      sessionStorage.setItem(key, result.simulation_run_id)
      show(result)
    } catch (e) {
      fail(detail(e))
    } finally {
      wait(false)
    }
  }

  return (
    <details className="panel pad stack">
      <summary>Willow Bend exercise</summary>
      <p className="muted">
        Replay an isolated flood response. Building the exercise may take up to 25 seconds. No live
        stock or missions change.
      </p>
      <div className="ops-actions">
        <Button disabled={disabled} onClick={() => control('start')}>
          Start drill
        </Button>
        <Button variant="outline" disabled={disabled} onClick={() => control('load')}>
          Load last drill
        </Button>
        {view?.status === 'running' && (
          <>
            <Button disabled={disabled} onClick={() => control('step')}>
              Next event
            </Button>
            <Button
              disabled={disabled}
              onClick={() => control('step', view.max_steps - view.step_index)}
            >
              Finish drill
            </Button>
            <Button variant="outline" disabled={disabled} onClick={() => control('pause')}>
              Pause drill
            </Button>
          </>
        )}
        {view?.status === 'paused' && (
          <Button disabled={disabled} onClick={() => control('resume')}>
            Resume drill
          </Button>
        )}
        {view && (
          <Button variant="outline" disabled={disabled} onClick={() => control('reset')}>
            Reset drill
          </Button>
        )}
      </div>
      {busy && <p role="status">Updating drill…</p>}
      {error && (
        <p role="alert" className="notice amber">
          {error}
        </p>
      )}
      {view && (
        <p role="status">
          Drill {view.status} · {view.step_index}/{view.max_steps} ·{' '}
          {readable(view.current_stage ?? 'ready')}
        </p>
      )}
      {state && (
        <ul>
          {state.reports !== undefined && <li>{state.reports} exercise reports</li>}
          {state.reserved !== undefined && <li>{state.reserved} packs initially reserved</li>}
          {state.route_invalidated && <li>Flooding closed the original route</li>}
          {state.replacement_route && <li>Detour · {state.replacement_route.distance_m} m</li>}
          {state.delivered !== undefined && <li>{state.delivered} packs delivered</li>}
          {state.simulated_receipt?.verified_in_exercise && <li>Exercise receipt verified</li>}
          {state.simulated_dashboard && (
            <li>
              {state.simulated_dashboard.in_transit} in transit ·{' '}
              {state.simulated_dashboard.reconciliation_errors} reconciliation errors
            </li>
          )}
        </ul>
      )}
    </details>
  )
}
