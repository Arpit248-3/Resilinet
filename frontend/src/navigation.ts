import {
  Activity,
  Boxes,
  BrainCircuit,
  Compass,
  FlaskConical,
  LayoutDashboard,
  Radio,
  ShieldCheck,
  Truck,
  type LucideIcon,
} from 'lucide-react'

export const navigation = [
  { key: 'command', label: 'Command', title: 'Command center', icon: LayoutDashboard },
  { key: 'intelligence', label: 'Intelligence', title: 'Intelligence center', icon: BrainCircuit },
  { key: 'logistics', label: 'Logistics', title: 'Resources & logistics', icon: Truck },
  { key: 'verification', label: 'Verification', title: 'Relief verification', icon: ShieldCheck },
  { key: 'simulation', label: 'Simulation', title: 'Simulation laboratory', icon: FlaskConical },
]

export type OpsSection =
  | 'operations'
  | 'overview'
  | 'incidents'
  | 'intelligence'
  | 'silent-zones'
  | 'map'
  | 'logistics'
  | 'missions'
  | 'verification'
  | 'simulation'

export type OpsNavItem = {
  key: OpsSection
  label: string
  title: string
  icon: LucideIcon
  group: 'command' | 'delivery'
  volunteerVisible?: boolean
}

export const opsNavigation: OpsNavItem[] = [
  { key: 'overview', label: 'Operations overview', title: 'Operations overview', icon: LayoutDashboard, group: 'command' },
  { key: 'incidents', label: 'Incidents', title: 'Incidents & report triage', icon: Activity, group: 'command' },
  { key: 'intelligence', label: 'Intelligence', title: 'AI intelligence breakdown', icon: BrainCircuit, group: 'command' },
  { key: 'silent-zones', label: 'Silent zones', title: 'Silent-zone investigation', icon: Radio, group: 'command' },
  { key: 'map', label: 'Geographic map', title: 'Operational map & routes', icon: Compass, group: 'command' },
  { key: 'logistics', label: 'Logistics', title: 'Logistics & allocation', icon: Boxes, group: 'delivery' },
  { key: 'missions', label: 'Missions', title: 'Missions & responder custody', icon: Truck, group: 'delivery', volunteerVisible: true },
  { key: 'verification', label: 'Verification', title: 'Delivery verification', icon: ShieldCheck, group: 'delivery', volunteerVisible: true },
  { key: 'simulation', label: 'Simulation lab', title: 'Simulation laboratory', icon: FlaskConical, group: 'delivery' },
]

export function resolveOpsSection(rawScreen: string): OpsSection {
  if (!rawScreen || rawScreen === 'operations') return 'operations'
  if (rawScreen === 'responder') return 'missions'
  const match = opsNavigation.find((n) => n.key === rawScreen)
  return match ? match.key : 'operations'
}
