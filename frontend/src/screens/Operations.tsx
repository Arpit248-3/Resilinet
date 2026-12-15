import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { z } from 'zod'
import { ShieldCheck } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { disaster, exerciseMode, request, RequestError, scopePath as base } from '@/api/operational'
import { localDeliveries } from '@/api/fieldDelivery'
import { OperationsMap } from '@/components/OperationsMap'
import { StatusBanner, OpsMetricStrip } from '@/components/ops/StatusBanner'
import { IncidentWorkspace } from '@/components/ops/IncidentWorkspace'
import { SilentZoneWorkspace } from '@/components/ops/SilentZoneWorkspace'
import { LogisticsWorkspace } from '@/components/ops/LogisticsWorkspace'
import { MissionWorkspace } from '@/components/ops/MissionWorkspace'
import { VerificationWorkspace } from '@/components/ops/VerificationWorkspace'
import { ExerciseDrill } from '@/components/ops/ExerciseDrill'
import { ReceiptQrTools } from '@/components/ops/ReceiptQrTools'
import {
  AdminOversightWorkspace,
  MedicalTriageWorkspace,
  NgoReliefWorkspace,
  ShelterCampWorkspace,
  VolunteerWorkspace,
} from '@/components/ops/StakeholderWorkspaces'
import {
  cmd,
  detail,
  id,
  readable,
  short,
  snapshot,
  uuid,
  type AllocSnapshot,
  type Board,
  type DependencyHealth,
  type Graph,
  type Hazard,
  type IncidentAssessmentDetail,
  type MissionSummaryView,
  type OpsSession,
  type Plan,
  type Receipt,
  type ResponderPositionItem,
  type ResponderProfileView,
  type Road,
  type Task,
  type ZoneAssessmentDetail,
} from '@/types/operations'
import type { OpsSection } from '@/navigation'
import './operations.css'

export type { OpsSession }

export default function Operations({
  online,
  section = 'operations',
  onNavigate,
  session: controlledSession,
  onSessionChange,
}: {
  online: boolean
  section?: OpsSection
  onNavigate?: (hash: string) => void
  session?: OpsSession
  onSessionChange?: (next: OpsSession | undefined) => void
}) {
  const [localSession, setLocalSession] = useState<OpsSession>()
  const session = onSessionChange ? controlledSession : localSession
  const set = onSessionChange ?? setLocalSession
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)

  useEffect(() => {
    if (!session) return
    const handle = setTimeout(
      () => {
        set(undefined)
        fail('Session expired. Sign in again.')
      },
      Math.max(0, Date.parse(session.expires) - Date.now()),
    )
    return () => clearTimeout(handle)
  }, [session, set])

  async function login(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    wait(true)
    fail('')
    try {
      const { access_token, expires_at } = z
        .object({ access_token: z.string(), expires_at: z.iso.datetime({ offset: true }) })
        .parse(
          await request('/api/auth/login', '', {
            username: form.get('username'),
            password: form.get('password'),
          }),
        )
      const roles = z
        .array(z.object({ disaster_id: id, role: z.string(), inventory_write: z.boolean() }))
        .parse(await request('/api/me/operations', access_token))
      const scope = roles.find((x) => x.disaster_id === disaster)
      if (!scope || !['coordinator', 'volunteer', 'administrator'].includes(scope.role))
        throw Error('Staff access required for this operation')
      const actor = id.parse(
        JSON.parse(atob(access_token.split('.')[1].replaceAll('-', '+').replaceAll('_', '/'))).sub,
      )
      set({
        token: access_token,
        actor,
        expires: expires_at,
        role: scope.role,
        inventory: scope.inventory_write,
      })
    } catch (err) {
      fail(detail(err))
    } finally {
      wait(false)
    }
  }

  async function logout() {
    set(undefined)
    if (session)
      try {
        await request('/api/auth/logout', session.token, undefined, 'POST')
      } catch {
        fail('Signed out locally. Server revocation could not be confirmed.')
      }
  }

  if (!session) {
    return (
      <div className="ops stack">
        {error && (
          <p role="alert" className="notice amber">
            {error}
          </p>
        )}
        <form onSubmit={login} className="panel pad stack ops-login">
          <div className="between flex-wrap gap-2">
            <h1>Staff sign-in</h1>
            <span className="source">
              <ShieldCheck /> {exerciseMode ? 'Synthetic drill' : 'Operations'} · {short(disaster)}
            </span>
          </div>
          <p className="muted">
            Sign in with your coordinator or volunteer account. Citizens can report emergencies without signing in.
          </p>
          <label>
            Username
            <input required name="username" autoComplete="username" />
          </label>
          <label>
            Password
            <input required name="password" type="password" autoComplete="current-password" />
          </label>
          <div className="ops-actions">
            <Button type="submit" disabled={!online || busy}>
              {busy ? 'Signing in…' : 'Sign in'}
            </Button>
            <a className="btn btn-outline btn-normal" href="#citizen">
              Guest SOS form
            </a>
          </div>
        </form>
      </div>
    )
  }

  return (
    <Desk
      session={session}
      online={online}
      section={section}
      onNavigate={onNavigate}
      onSignOut={logout}
    />
  )
}

const SECTION_TITLES: Record<OpsSection, string> = {
  operations: 'Response overview',
  overview: 'Response overview',
  portal: 'Stakeholder portal',
  verify: 'Independent receipt verification',
  volunteer: 'Community volunteer workspace',
  incidents: 'Incidents & report triage',
  intelligence: 'AI intelligence breakdown',
  'silent-zones': 'Silent-zone investigation',
  map: 'Operational map & routes',
  logistics: 'Logistics & allocation',
  missions: 'Missions & responder custody',
  ngo: 'NGO & relief coordination',
  medical: 'Medical response triage view',
  shelter: 'Shelter & relief camp view',
  admin: 'Disaster administration oversight',
  verification: 'Delivery verification',
  simulation: 'Simulation laboratory',
}

function Desk({
  session,
  online,
  section,
  onNavigate,
  onSignOut,
}: {
  session: OpsSession
  online: boolean
  section: OpsSection
  onNavigate?: (hash: string) => void
  onSignOut: () => Promise<void>
}) {
  const { token, role, actor, inventory } = session
  const coordinator = role === 'coordinator'
  const [data, show] = useState<Board>()
  const [plan, propose] = useState<Plan>()
  const [volunteer, assign] = useState('')
  const [tasks, list] = useState<{ assignment_id: string }[]>([])
  const [task, select] = useState<Task>()
  const [route, routeTo] = useState<Road>()
  const [graph, map] = useState<Graph>()
  const [hazards, flag] = useState<Hazard[]>([])
  const [pending, queue] = useState<Awaited<ReturnType<typeof localDeliveries>>>([])
  const [amount, enter] = useState('')
  const [message, notify] = useState('')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [offset, page] = useState(0)
  const [receipt, setReceipt] = useState<Receipt>()
  const [verification, verified] = useState('')
  const [asOf, stamp] = useState('')
  const [zoneDetails, setZoneDetails] = useState<ZoneAssessmentDetail[]>([])
  const [allocSnap, setAllocSnap] = useState<AllocSnapshot>()
  const [intelByIncident, setIntelByIncident] = useState<Record<string, IncidentAssessmentDetail>>({})
  const [openIntel, setOpenIntel] = useState<Record<string, boolean>>({})
  const [selectedIncidentId, setSelectedIncidentId] = useState('')
  const [selectedZoneId, setSelectedZoneId] = useState<string | null>(null)
  const [autoPoll, setAutoPoll] = useState(true)
  const [fromNodeId, setFromNodeId] = useState('')
  const [toNodeId, setToNodeId] = useState('')
  const [travelMode, setTravelMode] = useState<'car' | 'truck' | 'motorcycle' | 'walking'>('car')
  const [dependencies, setDependencies] = useState<DependencyHealth>()
  const [responderPositions, setResponderPositions] = useState<ResponderPositionItem[]>([])
  const [missions, setMissions] = useState<MissionSummaryView[]>([])
  const [myProfile, setMyProfile] = useState<ResponderProfileView>()

  const get = useCallback(
    <T,>(url: string, body?: object, method?: string) => request<T>(base + url, token, body, method),
    [token],
  )

  async function run(fn: () => Promise<void>) {
    if (busy) return
    wait(true)
    fail('')
    notify('')
    try {
      await fn()
    } catch (e) {
      fail(detail(e))
    } finally {
      wait(false)
    }
  }

  async function loadTask(aid: string) {
    const next = await get<Task>('/assignments/' + aid)
    select(next)
    routeTo(undefined)
    try {
      routeTo(await get<Road>('/assignments/' + aid + '/route'))
    } catch (e) {
      if (!(e instanceof RequestError && e.status === 404)) throw e
    }
    stamp(new Date().toISOString())
  }

  async function inspectIncident(incidentId: string) {
    setSelectedIncidentId(incidentId)
    if (openIntel[incidentId]) {
      setOpenIntel((prev) => ({ ...prev, [incidentId]: false }))
      return
    }
    const detailData = await get<IncidentAssessmentDetail>('/incidents/' + incidentId + '/assessment')
    setIntelByIncident((prev) => ({ ...prev, [incidentId]: detailData }))
    setOpenIntel((prev) => ({ ...prev, [incidentId]: true }))
  }

  async function refresh(aid = task?.assignment_id, start = offset) {
    if (coordinator) {
      const [current, roadGraph, hazardList, zoneList, snapView] = await Promise.all([
        request<Board>('/api/dashboard?disaster_id=' + disaster + '&offset=' + start, token).then((raw) =>
          snapshot.parse(raw),
        ),
        get<Graph>('/roads/graph'),
        get<Hazard[]>('/hazards'),
        get<ZoneAssessmentDetail[]>('/zones/assessments'),
        get<AllocSnapshot>('/allocation-snapshot'),
      ])
      show(current)
      page(start)
      stamp(current.as_of)
      map(roadGraph)
      flag(hazardList)
      setZoneDetails(zoneList)
      setAllocSnap(snapView)
      if (!selectedIncidentId && current.incidents[0]) {
        setSelectedIncidentId(current.incidents[0].incident_id)
      }
      if (current.responder_positions) {
        setResponderPositions(current.responder_positions)
      }
      if (!dependencies) {
        void request<DependencyHealth>('/api/health/dependencies', '')
          .then(setDependencies)
          .catch(() => undefined)
      }
      if (section === 'missions') {
        void get<{ missions: MissionSummaryView[] }>('/missions')
          .then((res) => setMissions(res.missions))
          .catch(() => undefined)
      }
      if (aid) await loadTask(aid)
    } else {
      const mine = await get<{ assignment_id: string }[]>('/records/assignments')
      list(mine)
      const [profRes, missionRes, graphRes, hazardRes] = await Promise.allSettled([
        get<ResponderProfileView>('/responders/me/profile'),
        get<{ missions: MissionSummaryView[] }>('/missions'),
        get<Graph>('/roads/graph'),
        get<Hazard[]>('/hazards'),
      ])
      if (profRes.status === 'fulfilled') setMyProfile(profRes.value)
      if (missionRes.status === 'fulfilled') setMissions(missionRes.value.missions)
      if (graphRes.status === 'fulfilled') map(graphRes.value)
      if (hazardRes.status === 'fulfilled') flag(hazardRes.value)
      if (mine.length)
        await loadTask(mine.find((x) => x.assignment_id === aid)?.assignment_id ?? mine[0].assignment_id)
      else {
        select(undefined)
        routeTo(undefined)
      }
      queue(await localDeliveries(actor))
    }
  }

  useEffect(() => {
    if (online) void run(async () => refresh())
  }, [online])

  useEffect(() => {
    if (!coordinator || !online || section !== 'missions') return
    void get<{ missions: MissionSummaryView[] }>('/missions')
      .then((res) => setMissions(res.missions))
      .catch(() => undefined)
  }, [coordinator, get, online, section])

  useEffect(() => {
    if (!coordinator || !online || !autoPoll) return
    const timer = setInterval(() => {
      if (busy) return
      void request<Board>('/api/dashboard?disaster_id=' + disaster + '&offset=' + offset, token)
        .then((raw) => snapshot.parse(raw))
        .then((current) => {
          show(current)
          stamp(current.as_of)
        })
        .catch(() => {})
    }, 10000)
    return () => clearInterval(timer)
  }, [autoPoll, busy, coordinator, offset, online, token])

  const from =
    graph?.nodes.find((n) => n.node_id === fromNodeId) ??
    graph?.nodes.find((n) => ['depot', 'warehouse'].includes(n.kind))
  const to =
    graph?.nodes.find((n) => n.node_id === toNodeId) ?? graph?.nodes.find((n) => n.kind === 'village')

  async function calculate() {
    if (!task || !from || !to) return
    const root = '/assignments/' + task.assignment_id
    const targetChanged =
      !route ||
      from.node_id !== graph?.nodes.find((n) => ['depot', 'warehouse'].includes(n.kind))?.node_id ||
      to.node_id !== graph?.nodes.find((n) => n.kind === 'village')?.node_id ||
      travelMode !== 'car'
    if (targetChanged)
      await get(
        root + '/route-target',
        {
          ...cmd(task.version),
          from_node_id: from.node_id,
          to_node_id: to.node_id,
          transport_mode: travelMode,
        },
        'PUT',
      )
    await get(root + '/route/calculate', { schema_version: 1, request_id: uuid() })
    await refresh()
  }

  async function block() {
    if (!route || !graph) return
    await get('/hazards/observations', {
      schema_version: 1,
      event_id: uuid(),
      road_id: route.road_ids[0],
      hazard_type: 'flooding',
      reported_severity: 0.95,
      affected_modes: ['car'],
      observed_at: new Date().toISOString(),
      description: 'Exercise observation of deep floodwater',
      simulation_mode: graph.simulation_mode,
      scenario_id: graph.scenario_id,
    })
    await refresh()
  }

  async function check(r: Receipt) {
    const result = z
      .object({
        cryptographic_valid: z.boolean(),
        trusted_issuer: z.boolean(),
        record_status: z.string(),
        physical_delivery_confirmed: z.boolean(),
      })
      .parse(
        await request('/api/receipts/verify', '', {
          schema_version: 1,
          receipt: r.receipt,
          signature_b64: r.signature_b64,
        }),
      )
    verified(
      (result.cryptographic_valid && result.trusted_issuer
        ? 'Signature verified'
        : 'Signature rejected') +
        ' · ' +
        readable(result.record_status) +
        ' · ' +
        (result.physical_delivery_confirmed
          ? 'Independent evidence verified'
          : 'Physical handoff unconfirmed'),
    )
  }

  const metric = data?.counts
  const owner = volunteer || data?.volunteers[0]
  const disabled = !online || busy
  const unassignedCount = data?.reports.filter((r) => !r.incident_id).length ?? 0
  const staleHint = Boolean(
    data?.incidents.some((i) => i.stale) ||
      zoneDetails.some((z) => z.stale) ||
      (metric && metric.stale_routes > 0),
  )
  const heading = coordinator
    ? SECTION_TITLES[section]
    : section === 'volunteer'
      ? 'Community volunteer workspace'
      : section === 'verification'
        ? 'Delivery verification'
        : !['missions', 'operations', 'overview'].includes(section)
          ? 'Access restricted'
          : 'My assignments'

  return (
    <div className="ops stack">
      <StatusBanner
        title={heading}
        online={online}
        asOf={data?.as_of || asOf}
        coordinator={coordinator}
        autoPoll={autoPoll}
        onTogglePoll={setAutoPoll}
        onRefresh={() => run(() => refresh())}
        onSignOut={() => void onSignOut()}
        disabled={disabled}
        loading={busy}
        error={error}
        message={message}
        staleHint={staleHint}
        dependencies={dependencies}
      />

      {coordinator && !data && busy && (
        <div role="status" aria-label="Loading operational workspace" className="stack">
          <div className="panel pad skeleton skeleton-line wide" />
          <div className="ops-cockpit">
            <div className="panel pad skeleton skeleton-block" />
            <div className="panel pad skeleton skeleton-block" />
          </div>
        </div>
      )}

      {!coordinator && section === 'volunteer' && (
        <VolunteerWorkspace
          actor={actor}
          missions={missions}
          tasks={tasks}
          graph={graph}
          hazards={hazards}
          disabled={disabled}
          onRun={run}
          requestApi={get}
          onRefresh={() => refresh()}
          onNavigate={onNavigate}
        />
      )}

      {!coordinator && section === 'verification' && (
        <section className="panel pad stack">
          <h2>Volunteer / Responder Receipt Verification</h2>
          <small className="muted">
            Global delivery lists require coordinator RBAC; use the offline/online Ed25519 QR verifier
            below for signed handover receipts.
          </small>
          <ReceiptQrTools online={online} token={token} defaultDisasterId={disaster} />
        </section>
      )}

      {!coordinator &&
        !['volunteer', 'missions', 'operations', 'overview', 'verification'].includes(section) && (
          <section className="panel pad stack">
            <h2>Access Restricted by Backend RBAC</h2>
            <p className="notice amber">
              Your authenticated backend role is <strong>{session.role}</strong>. FastAPI{' '}
              <code>access_grants</code> restricts <code>{section}</code> endpoints to coordinator accounts
              (direct API calls from this token return HTTP 403 forbidden).
            </p>
            <div className="ops-actions">
              <Button type="button" onClick={() => onNavigate?.('#volunteer')}>
                Open Volunteer Tasks
              </Button>
              <Button type="button" variant="outline" onClick={() => onNavigate?.('#missions')}>
                Open Responder Missions
              </Button>
            </div>
          </section>
        )}

      {!coordinator && ['missions', 'operations', 'overview'].includes(section) && (
        <MissionWorkspace
          coordinator={false}
          actor={actor}
          token={token}
          data={data}
          tasks={tasks}
          missions={missions}
          myProfile={myProfile}
          onProfileChange={setMyProfile}
          task={task}
          route={route}
          graph={graph}
          hazards={hazards}
          pending={pending}
          amount={amount}
          setAmount={enter}
          fromNodeId={fromNodeId}
          setFromNodeId={setFromNodeId}
          toNodeId={toNodeId}
          setToNodeId={setToNodeId}
          travelMode={travelMode}
          setTravelMode={setTravelMode}
          disabled={disabled}
          busy={busy}
          online={online}
          onRun={run}
          requestApi={get}
          onRefresh={refresh}
          onLoadTask={loadTask}
          onCalculate={calculate}
          onBlock={block}
          setPending={queue}
          onNotify={notify}
        />
      )}

      {coordinator && data && metric && (
        <>
          <OpsMetricStrip
            counts={metric}
            unassignedCount={unassignedCount}
            onNavigate={onNavigate}
          />
          {exerciseMode && coordinator && (section === 'operations' || section === 'overview') && (
            <ExerciseDrill session={session} online={online} />
          )}

          {(section === 'overview' || section === 'operations') && (
            <div className="ops-cockpit">
              <div className="stack">
                {graph && (
                  <OperationsMap
                    nodes={graph.nodes}
                    edges={graph.edges}
                    hazards={hazards}
                    zones={data.zones}
                    responders={responderPositions}
                    route={route}
                    simulationMode={graph.simulation_mode}
                    online={online}
                    compact
                    highlightZoneId={selectedZoneId}
                    onSelectZone={setSelectedZoneId}
                  />
                )}
                {allocSnap && allocSnap.unmet_escalations.length > 0 && (
                  <section className="panel pad stack-tight">
                    <div className="between flex-wrap gap-2">
                      <b className="amber">
                        Resource shortfall alert · {allocSnap.unmet_escalations.length} escalation(s)
                      </b>
                      {onNavigate && (
                        <Button size="sm" variant="outline" onClick={() => onNavigate('#logistics')}>
                          Open logistics
                        </Button>
                      )}
                    </div>
                    <small className="muted">
                      {allocSnap.unmet_escalations
                        .slice(0, 2)
                        .map((e) =>
                          e.incident_id
                            ? `Incident ${short(e.incident_id)}: ${e.unmet ?? 0} unmet`
                            : `Zone ${short(e.zone_id ?? '')}: outreach flagged`,
                        )
                        .join(' · ')}
                    </small>
                  </section>
                )}
              </div>

              <div className="stack">
                <SilentZoneWorkspace
                  data={data}
                  zoneDetails={zoneDetails}
                  disabled={disabled}
                  compact
                  onRun={run}
                  requestApi={get}
                  onRefresh={() => refresh()}
                  onOpenSection={onNavigate}
                />
                <IncidentWorkspace
                  data={data}
                  disabled={disabled}
                  mode={section}
                  selectedIncidentId={selectedIncidentId}
                  onSelectIncident={setSelectedIncidentId}
                  intelByIncident={intelByIncident}
                  openIntel={openIntel}
                  onInspectIncident={inspectIncident}
                  onIntelUpdated={(incidentId, detailData) =>
                    setIntelByIncident((prev) => ({ ...prev, [incidentId]: detailData }))
                  }
                  onRun={run}
                  requestApi={get}
                  onRefresh={() => refresh()}
                  onOpenSection={onNavigate}
                />
              </div>
            </div>
          )}

          {section === 'incidents' && (
            <IncidentWorkspace
              data={data}
              disabled={disabled}
              mode="incidents"
              selectedIncidentId={selectedIncidentId}
              onSelectIncident={setSelectedIncidentId}
              intelByIncident={intelByIncident}
              openIntel={openIntel}
              onInspectIncident={inspectIncident}
              onIntelUpdated={(incidentId, detailData) =>
                setIntelByIncident((prev) => ({ ...prev, [incidentId]: detailData }))
              }
              onRun={run}
              requestApi={get}
              onRefresh={() => refresh()}
            />
          )}

          {section === 'intelligence' && (
            <IncidentWorkspace
              data={data}
              disabled={disabled}
              mode="intelligence"
              selectedIncidentId={selectedIncidentId}
              onSelectIncident={setSelectedIncidentId}
              intelByIncident={intelByIncident}
              openIntel={openIntel}
              onInspectIncident={inspectIncident}
              onIntelUpdated={(incidentId, detailData) =>
                setIntelByIncident((prev) => ({ ...prev, [incidentId]: detailData }))
              }
              onRun={run}
              requestApi={get}
              onRefresh={() => refresh()}
            />
          )}

          {section === 'silent-zones' && (
            <SilentZoneWorkspace
              data={data}
              zoneDetails={zoneDetails}
              disabled={disabled}
              onRun={run}
              requestApi={get}
              onRefresh={() => refresh()}
            />
          )}

          {section === 'map' && (
            <div className="stack">
              {graph && (
                <OperationsMap
                  nodes={graph.nodes}
                  edges={graph.edges}
                  hazards={hazards}
                  zones={data.zones}
                  responders={responderPositions}
                  route={route}
                  simulationMode={graph.simulation_mode}
                  online={online}
                  highlightZoneId={selectedZoneId}
                  onSelectZone={setSelectedZoneId}
                />
              )}
              <LogisticsWorkspace
                data={data}
                allocSnap={allocSnap}
                plan={plan}
                setPlan={propose}
                owner={owner}
                setVolunteer={assign}
                task={task}
                tasks={data.tasks}
                route={route}
                graph={graph}
                hazards={hazards}
                fromNodeId={fromNodeId}
                setFromNodeId={setFromNodeId}
                toNodeId={toNodeId}
                setToNodeId={setToNodeId}
                travelMode={travelMode}
                setTravelMode={setTravelMode}
                canWriteInventory={inventory}
                disabled={disabled}
                onRun={run}
                requestApi={get}
                onRefresh={refresh}
                onLoadTask={loadTask}
                onCalculate={calculate}
                onBlock={block}
                onNotify={notify}
              />
            </div>
          )}

          {section === 'logistics' && (
            <LogisticsWorkspace
              data={data}
              allocSnap={allocSnap}
              plan={plan}
              setPlan={propose}
              owner={owner}
              setVolunteer={assign}
              task={task}
              tasks={data.tasks}
              route={route}
              graph={graph}
              hazards={hazards}
              fromNodeId={fromNodeId}
              setFromNodeId={setFromNodeId}
              toNodeId={toNodeId}
              setToNodeId={setToNodeId}
              travelMode={travelMode}
              setTravelMode={setTravelMode}
              canWriteInventory={inventory}
              disabled={disabled}
              onRun={run}
              requestApi={get}
              onRefresh={refresh}
              onLoadTask={loadTask}
              onCalculate={calculate}
              onBlock={block}
              onNotify={notify}
            />
          )}

          {section === 'missions' && (
            <MissionWorkspace
              coordinator
              actor={actor}
              token={token}
              data={data}
              tasks={data.tasks}
              missions={missions}
              responderPositions={responderPositions}
              task={task}
              route={route}
              graph={graph}
              hazards={hazards}
              pending={pending}
              amount={amount}
              setAmount={enter}
              fromNodeId={fromNodeId}
              setFromNodeId={setFromNodeId}
              toNodeId={toNodeId}
              setToNodeId={setToNodeId}
              travelMode={travelMode}
              setTravelMode={setTravelMode}
              disabled={disabled}
              busy={busy}
              online={online}
              onRun={run}
              requestApi={get}
              onRefresh={refresh}
              onLoadTask={loadTask}
              onCalculate={calculate}
              onBlock={block}
              setPending={queue}
              onNotify={notify}
            />
          )}

          {section === 'volunteer' && (
            <VolunteerWorkspace
              actor={actor}
              missions={missions}
              tasks={tasks}
              graph={graph}
              hazards={hazards}
              disabled={disabled}
              onRun={run}
              requestApi={get}
              onRefresh={() => refresh()}
              onNavigate={onNavigate}
            />
          )}

          {section === 'ngo' && (
            <NgoReliefWorkspace
              data={data}
              allocSnap={allocSnap}
              onNavigate={(target) => onNavigate?.(target)}
            />
          )}

          {section === 'medical' && (
            <MedicalTriageWorkspace
              data={data}
              onNavigate={(target) => onNavigate?.(target)}
            />
          )}

          {section === 'shelter' && (
            <ShelterCampWorkspace
              data={data}
              onNavigate={(target) => onNavigate?.(target)}
            />
          )}

          {section === 'admin' && (
            <AdminOversightWorkspace
              data={data}
              dependencies={dependencies}
              onNavigate={(target) => onNavigate?.(target)}
            />
          )}

          {section === 'verification' && (
            <VerificationWorkspace
              data={data}
              receipt={receipt}
              verification={verification}
              disabled={disabled}
              online={online}
              token={token}
              onRun={run}
              requestApi={get}
              onSelectReceipt={setReceipt}
              onClearVerification={() => verified('')}
              onCheck={check}
              onNotify={notify}
            />
          )}

          {section === 'operations' && (
            <div className="stack">
              <SilentZoneWorkspace
                data={data}
                zoneDetails={zoneDetails}
                disabled={disabled}
                onRun={run}
                requestApi={get}
                onRefresh={() => refresh()}
              />
              <LogisticsWorkspace
                data={data}
                allocSnap={allocSnap}
                plan={plan}
                setPlan={propose}
                owner={owner}
                setVolunteer={assign}
                task={task}
                tasks={data.tasks}
                route={route}
                graph={graph}
                hazards={hazards}
                fromNodeId={fromNodeId}
                setFromNodeId={setFromNodeId}
                toNodeId={toNodeId}
                setToNodeId={setToNodeId}
                travelMode={travelMode}
                setTravelMode={setTravelMode}
                canWriteInventory={inventory}
                disabled={disabled}
                onRun={run}
                requestApi={get}
                onRefresh={refresh}
                onLoadTask={loadTask}
                onCalculate={calculate}
                onBlock={block}
                onNotify={notify}
              />
              <VerificationWorkspace
                data={data}
                receipt={receipt}
                verification={verification}
                disabled={disabled}
                online={online}
                token={token}
                onRun={run}
                requestApi={get}
                onSelectReceipt={setReceipt}
                onClearVerification={() => verified('')}
                onCheck={check}
                onNotify={notify}
              />
            </div>
          )}

          <div className="ops-actions">
            <Button
              disabled={disabled || !offset}
              variant="outline"
              onClick={() => run(() => refresh(undefined, offset - 25))}
            >
              Previous
            </Button>
            <small>Page {offset / 25 + 1} · Totals cover the full operation</small>
            <Button
              disabled={
                disabled || !Object.values(data).some((v) => Array.isArray(v) && v.length === 25)
              }
              variant="outline"
              onClick={() => run(() => refresh(undefined, offset + 25))}
            >
              Next
            </Button>
          </div>
        </>
      )}
    </div>
  )
}
