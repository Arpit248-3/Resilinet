import { ArrowLeft, ArrowRight, Presentation } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { go } from '@/lib/utils'

export type GuidedStep = {
  step: number
  title: string
  problem: string
  detail: string
  actionLabel: string
  scenarioId?: string
  route?: string
  tab?: 'lab' | 'evidence'
  note: string
}

export const GUIDED_STEPS: GuidedStep[] = [
  {
    step: 1,
    title: 'Introduce the synthetic flood scenario',
    problem: 'Disconnected communities and partial situational awareness during floods.',
    detail:
      'Flood-v1 models five villages, North Depot (18 water packs, 10 food boxes), Ridge Shelter, and eight directed road segments with two initial closures (201 and 205).',
    actionLabel: 'Inspect baseline in Lab',
    scenarioId: 'baseline',
    tab: 'lab',
    note: 'Synthetic scenario only; geometry is schematic and unsuitable for physical navigation.',
  },
  {
    step: 2,
    title: 'Capture a citizen emergency report',
    problem: 'Field residents need low-friction reporting under stress without mandatory fields blocking submission.',
    detail:
      'Open Citizen SOS, choose a village, enter a short message (optional categories and headcount remain optional), and save locally with a stable client UUID.',
    actionLabel: 'Open Citizen SOS',
    route: 'citizen',
    note: 'Uses fictional exercise data; saving does not dispatch responders.',
  },
  {
    step: 3,
    title: 'Demonstrate genuine offline persistence',
    problem: 'Mobile networks fail during disasters; unsent reports must survive browser reload and tab restart.',
    detail:
      'After initial SW caching, disable network connectivity, save an SOS to IndexedDB, and reload offline. Local status honestly reports Pending synchronization.',
    actionLabel: 'Inspect Citizen Queue',
    route: 'citizen/queue',
    note: 'Offline capture is local browser storage — distinct from simulated community connectivity controls.',
  },
  {
    step: 4,
    title: 'Restore connectivity and verify acknowledgement',
    problem: 'Retrying after dropped connections or lost responses must never create duplicate records or false receipts.',
    detail:
      'Reconnecting triggers bounded batch replay with the exact original UUID. Only committed/replayed server receipts transition entries to Received by server.',
    actionLabel: 'View Citizen Sync',
    route: 'citizen/queue',
    note: 'Demo uses the loopback test server; real backend /api/v1/sync/events integration is pending.',
  },
  {
    step: 5,
    title: 'Review SOS NLP & multi-label classification',
    problem: 'Raw SOS messages contain typos, negations, uncertainties, and unstated quantities.',
    detail:
      'Compare verbatim report text with extracted spans, local TF-IDF classifier margins, and abstention flags. Missing information is preserved rather than guessed.',
    actionLabel: 'Open Intelligence Center',
    route: 'intelligence',
    note: 'English rule extraction governs; ML margins are uncalibrated second-opinion indicators.',
  },
  {
    step: 6,
    title: 'Explain 6-factor priority & emergency override',
    problem: 'Opaque rankings hide critical life-safety cues and conflate confidence with urgency.',
    detail:
      'Priority weights U (30%), V (25%), I (15%), D (15%), H (10%), and W (5%). Urgency ≥ 80 triggers independent human emergency review regardless of evidence confidence.',
    actionLabel: 'Test Conflicting Evidence',
    scenarioId: 'conflicting_evidence',
    tab: 'lab',
    note: 'Evidence confidence remains strictly separated from need priority.',
  },
  {
    step: 7,
    title: 'Investigate underreported silent zones',
    problem: 'Zero SOS reports from a high-hazard, low-connectivity village may signal communication blackout rather than safety.',
    detail:
      'Reed Crossing (95% hazard, 5% connectivity, 0 reports) and Silt Hollow (88%, 12%, 0 reports) trigger urgent outreach tasks without inferring casualty counts.',
    actionLabel: 'Run Silent-Zone Scenario',
    scenarioId: 'silent_zone_investigation',
    tab: 'lab',
    note: 'Population-normalized rates and missing baseline notices remain explicit.',
  },
  {
    step: 8,
    title: 'Introduce severe resource scarcity',
    problem: 'Limited relief stock creates sharp trade-offs when multiple communities need help.',
    detail:
      'Reducing water stock to 6 packs while Reed Crossing requests 9 urgent units leaves 21 critical units competing for 6 available units.',
    actionLabel: 'Trigger Critical Shortage',
    scenarioId: 'inventory_scarcity',
    tab: 'lab',
    note: 'Available stock is strictly conserved across all recommendations.',
  },
  {
    step: 9,
    title: 'Compare FCFS vs Priority under load limits',
    problem: 'First-come-first-served exhausts capacity on earlier noncritical requests; priority can reduce total package count.',
    detail:
      'Under capacity = 12, FCFS fills 10 food boxes + 1 water pack (0/12 critical). Priority fills 6 critical water packs (6/12 critical, 6 total packages).',
    actionLabel: 'Compare Load-Limited Trade-Off',
    scenarioId: 'tight_load_budget',
    tab: 'lab',
    note: 'Demonstrates honest trade-offs with no claims of global optimality.',
  },
  {
    step: 10,
    title: 'Reopen / close roads for alternative & unreachable routes',
    problem: 'Blocked bridges cut off villages while reopening corridors changes optimal hazard-weighted paths.',
    detail:
      'Reopening Road 201 creates a 600 m primary path with the 2.50 km detour as alternative; closing Road 203 isolates Willow Bend and escalates unmet demand.',
    actionLabel: 'Test Alternative Route (201)',
    scenarioId: 'reopen_road_201',
    tab: 'lab',
    note: 'Route cost is a relative penalty (distance × (1 + 2 × hazard)), never an ETA.',
  },
  {
    step: 11,
    title: 'Verify cryptographic delivery receipts',
    problem: 'Audit trails must detect statement tampering without mistaking digital signatures for physical handover.',
    detail:
      'Web Crypto Ed25519 verifies receipt DEL-701 against exercise key 601 and rejects tampered timestamps, while keeping physical delivery status Unconfirmed.',
    actionLabel: 'Open Relief Verification',
    route: 'verification',
    note: 'Live signing-key registry & revocation checks await Himanshu backend integration.',
  },
  {
    step: 12,
    title: 'Present verified Phase 3 experimental evidence',
    problem: 'Claims require reproducible measurements across both favorable and unfavorable conditions.',
    detail:
      'Inspect all 6 paired synthetic scenarios from decision_engine/phase3-results.json, per-SKU conservation, unmet gaps, and allocation-only microsecond medians.',
    actionLabel: 'Open Evidence Center',
    tab: 'evidence',
    note: 'All outcomes are synthetic benchmark data, never real humanitarian field results.',
  },
]

export function GuidedDemo({
  current,
  setStep,
  onRunScenario,
  onOpenEvidence,
}: {
  current: number
  setStep: (n: number) => void
  onRunScenario: (id: string) => void
  onOpenEvidence: () => void
}) {
  const item = GUIDED_STEPS[current] ?? GUIDED_STEPS[0]

  function executeStep() {
    if (item.route) {
      const [screen, focus] = item.route.split('/')
      go(screen, focus)
      return
    }
    if (item.tab === 'evidence') {
      onOpenEvidence()
      return
    }
    if (item.scenarioId) onRunScenario(item.scenarioId)
  }

  return (
    <section className="panel">
      <div className="panel-head">
        <h2>
          <Presentation />
          Guided 12-step mentorship rehearsal
        </h2>
        <span className="count">
          Step {item.step} of {GUIDED_STEPS.length}
        </span>
      </div>
      <div className="pad stack">
        <div className="guided-strip" role="tablist" aria-label="Presentation steps">
          {GUIDED_STEPS.map((s, idx) => (
            <button
              key={s.step}
              type="button"
              role="tab"
              aria-selected={idx === current}
              className={'btn btn-small ' + (idx === current ? 'btn-primary' : 'btn-outline')}
              onClick={() => setStep(idx)}
            >
              {s.step}
            </button>
          ))}
        </div>
        <div className="stack-tight">
          <h3>
            Step {item.step} · {item.title}
          </h3>
          <p className="muted">
            <b>Problem addressed:</b> {item.problem}
          </p>
          <p>{item.detail}</p>
          <p className="notice amber">{item.note}</p>
        </div>
        <div className="between flex-wrap">
          <div className="flex gap-2">
            <Button
              variant="outline"
              disabled={current <= 0}
              onClick={() => setStep(Math.max(0, current - 1))}
            >
              <ArrowLeft /> Previous
            </Button>
            <Button
              variant="outline"
              disabled={current >= GUIDED_STEPS.length - 1}
              onClick={() => setStep(Math.min(GUIDED_STEPS.length - 1, current + 1))}
            >
              Next <ArrowRight />
            </Button>
          </div>
          <Button onClick={executeStep}>{item.actionLabel}</Button>
        </div>
      </div>
    </section>
  )
}
