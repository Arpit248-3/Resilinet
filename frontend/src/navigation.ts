import {
  Activity,
  Award,
  Boxes,
  BrainCircuit,
  Building2,
  Compass,
  FlaskConical,
  HeartPulse,
  Home,
  LayoutDashboard,
  Radio,
  ShieldCheck,
  Truck,
  Users,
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
  | 'portal'
  | 'verify'
  | 'volunteer'
  | 'incidents'
  | 'intelligence'
  | 'silent-zones'
  | 'map'
  | 'logistics'
  | 'missions'
  | 'ngo'
  | 'medical'
  | 'shelter'
  | 'admin'
  | 'verification'
  | 'simulation'

export type OpsNavItem = {
  key: OpsSection
  label: string
  title: string
  icon: LucideIcon
  group: 'command' | 'delivery' | 'stakeholders'
  volunteerVisible?: boolean
}

export const opsNavigation: OpsNavItem[] = [
  { key: 'portal', label: 'Stakeholder portal', title: 'Stakeholder entry portal', icon: Users, group: 'command', volunteerVisible: true },
  { key: 'overview', label: 'Operations overview', title: 'Operations overview', icon: LayoutDashboard, group: 'command' },
  { key: 'incidents', label: 'Incidents', title: 'Incidents & report triage', icon: Activity, group: 'command' },
  { key: 'intelligence', label: 'Intelligence', title: 'AI intelligence breakdown', icon: BrainCircuit, group: 'command' },
  { key: 'silent-zones', label: 'Silent zones', title: 'Silent-zone investigation', icon: Radio, group: 'command' },
  { key: 'map', label: 'Geographic map', title: 'Operational map & routes', icon: Compass, group: 'command' },
  { key: 'volunteer', label: 'Volunteer tasks', title: 'Community volunteer workspace', icon: Radio, group: 'delivery', volunteerVisible: true },
  { key: 'missions', label: 'Missions', title: 'Missions & responder custody', icon: Truck, group: 'delivery', volunteerVisible: true },
  { key: 'logistics', label: 'Logistics', title: 'Logistics & allocation', icon: Boxes, group: 'delivery' },
  { key: 'verification', label: 'Staff verification', title: 'Delivery verification', icon: ShieldCheck, group: 'delivery', volunteerVisible: true },
  { key: 'verify', label: 'Public verifier', title: 'Independent receipt verification', icon: ShieldCheck, group: 'stakeholders', volunteerVisible: true },
  { key: 'ngo', label: 'NGO relief', title: 'NGO & relief coordination', icon: Building2, group: 'stakeholders' },
  { key: 'medical', label: 'Medical triage', title: 'Medical response view', icon: HeartPulse, group: 'stakeholders' },
  { key: 'shelter', label: 'Shelter & camps', title: 'Shelter & relief camps', icon: Home, group: 'stakeholders' },
  { key: 'admin', label: 'Administration', title: 'Disaster administration oversight', icon: Award, group: 'stakeholders' },
  { key: 'simulation', label: 'Simulation lab', title: 'Simulation laboratory', icon: FlaskConical, group: 'delivery' },
]

export function resolveOpsSection(rawScreen: string): OpsSection {
  if (!rawScreen || rawScreen === 'operations') return 'operations'
  if (rawScreen === 'responder') return 'missions'
  const match = opsNavigation.find((n) => n.key === rawScreen)
  return match ? match.key : 'operations'
}
