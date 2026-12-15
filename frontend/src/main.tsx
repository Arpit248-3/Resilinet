import { Component, lazy, StrictMode, Suspense, useEffect, useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowLeft,
  FlaskConical,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Smartphone,
  Users,
  WifiOff,
} from 'lucide-react'
import '@fontsource-variable/inter/wght.css'
import './styles.css'
import { Sheet } from './components/ui/sheet'
import { Button } from './components/ui/button'
import { demo } from './api/client'
import { useAppUpdate, useShell } from './pwa'
import { useCitizenSync } from './useCitizenSync'
import { Citizen } from './screens/Citizen'
import { navigation, opsNavigation, resolveOpsSection } from './navigation'
import type { OpsSession } from './screens/Operations'
import { disaster, exerciseMode } from './api/operational'

const Operations = lazy(() => import('./screens/Operations'))
const Console = lazy(() => import('./Console'))
const StakeholderPortal = lazy(() =>
  import('./screens/StakeholderPortal').then((m) => ({ default: m.StakeholderPortal })),
)
const PublicVerifier = lazy(() =>
  import('./screens/PublicVerifier').then((m) => ({ default: m.PublicVerifier })),
)

// Keep navigation and the local form reachable if a lazy chunk cannot load.
class ScreenBoundary extends Component<{ children: ReactNode; screen: string }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  componentDidUpdate(prev: Readonly<{ screen: string }>) {
    if (prev.screen !== this.props.screen && this.state.failed) this.setState({ failed: false })
  }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div className="state">
        <p role="alert">This screen could not load. Check your connection to the app and reload.</p>
        <Button onClick={() => location.reload()}>Reload app</Button>
      </div>
    )
  }
}

type InstallPromptEvent = Event & {
  prompt: () => Promise<void>
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>
}

function App() {
  const [hash, setHash] = useState(location.hash)
  const [menu, setMenu] = useState(false)
  const [collapsed, setCollapsed] = useState(false)
  const [online, setOnline] = useState(navigator.onLine)
  const [opsSession, setOpsSession] = useState<OpsSession | undefined>()
  const [installEvent, setInstallEvent] = useState<InstallPromptEvent | null>(null)
  const [screen, focus] = hash.slice(1).split('/')
  const field = screen === 'citizen'
  const portalPage = screen === 'portal'
  const verifyPage = screen === 'verify'
  const opsSection = disaster ? resolveOpsSection(screen) : null
  const ops = !!disaster && !field && !portalPage && !verifyPage && opsSection !== 'simulation'
  const shell = useShell()
  const { updateReady, applyUpdate } = useAppUpdate(online && !field && !opsSession)
  const sync = useCitizenSync(online)
  const current = navigation.find((n) => n.key === screen) ?? navigation[0]
  const activeOpsNav =
    opsNavigation.find((n) => n.key === (opsSection === 'operations' ? 'overview' : opsSection)) ??
    opsNavigation[0]
  const visibleOpsLinks = opsNavigation.filter(
    (item) => opsSession?.role !== 'volunteer' || item.volunteerVisible,
  )

  useEffect(() => {
    const navigate = () => {
      setHash(location.hash)
      setMenu(false)
      window.scrollTo(0, 0)
    }
    const network = () => setOnline(navigator.onLine)
    const onInstallPrompt = (e: Event) => {
      e.preventDefault()
      setInstallEvent(e as InstallPromptEvent)
    }
    const onInstalled = () => setInstallEvent(null)
    window.addEventListener('hashchange', navigate)
    window.addEventListener('online', network)
    window.addEventListener('offline', network)
    window.addEventListener('beforeinstallprompt', onInstallPrompt)
    window.addEventListener('appinstalled', onInstalled)
    return () => {
      window.removeEventListener('hashchange', navigate)
      window.removeEventListener('online', network)
      window.removeEventListener('offline', network)
      window.removeEventListener('beforeinstallprompt', onInstallPrompt)
      window.removeEventListener('appinstalled', onInstalled)
    }
  }, [])

  useEffect(() => {
    document.title =
      'ResiliNet · ' +
      (field
        ? 'Citizen SOS'
        : portalPage
          ? 'Stakeholder Portal'
          : verifyPage
            ? 'Public Verifier'
            : disaster
              ? activeOpsNav.title
              : current.label)
    document.getElementById('main')?.focus({ preventScroll: true })
  }, [field, portalPage, verifyPage, activeOpsNav.title, current.label, focus])

  const fallbackLinks = (
    <nav aria-label="Workspace" onClick={() => setMenu(false)}>
      {navigation.map(({ key, icon: Icon, label }) => (
        <a key={key} href={'#' + key} aria-current={current.key === key ? 'page' : undefined}>
          <Icon />
          {label}
        </a>
      ))}
    </nav>
  )

  const renderSidebarLinks = (compactIcons: boolean) => (
    <nav aria-label="Operations navigation" onClick={() => setMenu(false)}>
      {(['command', 'delivery', 'stakeholders'] as const).map((group) => {
        const items = visibleOpsLinks.filter((i) => i.group === group)
        if (items.length === 0) return null
        const groupLabel =
          group === 'command'
            ? 'Command'
            : group === 'delivery'
              ? 'Delivery & Lab'
              : 'Ecosystem'
        return (
          <div className="cmd-nav-group" key={group}>
            {!compactIcons && <span className="cmd-nav-label">{groupLabel}</span>}
            {items.map(({ key, icon: Icon, label }) => {
              const isCurrent =
                key === 'overview'
                  ? opsSection === 'overview' || opsSection === 'operations'
                  : opsSection === key
              return (
                <a
                  key={key}
                  href={'#' + key}
                  title={compactIcons ? label : undefined}
                  aria-current={isCurrent ? 'page' : undefined}
                >
                  <Icon />
                  {!compactIcons && <span>{label}</span>}
                </a>
              )
            })}
          </div>
        )
      })}
    </nav>
  )

  const mainContent = field ? (
    <Citizen
      sync={sync}
      shell={shell}
      canInstall={!!installEvent}
      onInstall={async () => {
        if (!installEvent) return
        await installEvent.prompt()
        await installEvent.userChoice
        setInstallEvent(null)
      }}
    />
  ) : (
    <ScreenBoundary screen={ops ? 'connected-ops' : current.key}>
      <Suspense
        fallback={
          <div role="status" aria-label="Loading workspace" className="workspace stack">
            <div className="page-head">
              <div className="skeleton skeleton-title" />
            </div>
            <div className="panel pad skeleton skeleton-block" />
          </div>
        }
      >
        {portalPage ? (
          <StakeholderPortal
            online={online}
            session={opsSession}
            onNavigate={(targetHash) => {
              location.hash = targetHash
            }}
          />
        ) : verifyPage ? (
          <PublicVerifier
            online={online}
            token={opsSession?.token}
            onNavigate={(targetHash) => {
              location.hash = targetHash
            }}
          />
        ) : ops ? (
          <Operations
            online={online}
            section={opsSection ?? 'operations'}
            onNavigate={(targetHash) => {
              location.hash = targetHash
            }}
            session={opsSession}
            onSessionChange={setOpsSession}
          />
        ) : (
          <Console
            screen={current}
            focus={focus}
            rawScreen={screen}
            opsToken={opsSession?.token}
            opsRole={opsSession?.role}
          />
        )}
      </Suspense>
    </ScreenBoundary>
  )

  return (
    <>
      <a
        className="skip"
        href="#main"
        onClick={(e) => {
          e.preventDefault()
          document.getElementById('main')?.focus()
        }}
      >
        Skip to content
      </a>
      <header className="top">
        <div className="top-inner">
          {!field && (
            <Button
              className="hamburger"
              variant="ghost"
              size="icon"
              aria-label="Open navigation"
              onClick={() => setMenu(true)}
            >
              <Menu />
            </Button>
          )}
          {disaster && !field && (
            <Button
              className="sidebar-toggle"
              variant="ghost"
              size="icon"
              aria-expanded={!collapsed}
              aria-label={collapsed ? 'Expand sidebar navigation' : 'Collapse sidebar navigation'}
              onClick={() => setCollapsed((v) => !v)}
            >
              {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
            </Button>
          )}
          <a className="brand" href={disaster ? '#operations' : '#command'}>
            <img alt="" src="/mark.svg" />
            Resili<span>Net</span>
          </a>
          {field ? (
            <div className="top-right">
              <a href="#portal" className="field-link">
                <Users />
                Stakeholders
              </a>
              <a href={disaster ? '#operations' : '#command'} className="back">
                <ArrowLeft />
                Command center
              </a>
            </div>
          ) : (
            <>
              {disaster ? (
                <div className="top-env">
                  <span className="source">
                    {exerciseMode ? 'Synthetic flood drill' : 'Active server operation'}
                  </span>
                  {opsSession && (
                    <span className="badge teal">
                      {opsSession.role === 'coordinator'
                        ? 'Coordinator'
                        : opsSession.role === 'administrator'
                          ? 'Administrator'
                          : 'Volunteer'}
                    </span>
                  )}
                </div>
              ) : (
                fallbackLinks
              )}
              <div className="top-right">
                {updateReady && (
                  <Button type="button" size="sm" variant="outline" onClick={applyUpdate}>
                    Reload updated UI
                  </Button>
                )}
                <a className="field-link" href="#portal">
                  <Users />
                  Portal
                </a>
                <a className="field-link" href="#citizen">
                  <Smartphone />
                  Citizen SOS
                </a>
                {!disaster && (
                  <span className="role" aria-label="Coordinator view" title="Coordinator view">
                    CO
                  </span>
                )}
              </div>
            </>
          )}
        </div>
      </header>
      {!online && (
        <div role="status" className="offline">
          <WifiOff /> Offline ·{' '}
          {field
            ? 'You can save reports on a prepared device. Sync waits for a connection.'
            : 'Server data may be outdated. Reconnect and refresh.'}
        </div>
      )}
      {menu && (
        <Sheet title="Workspace" close={() => setMenu(false)}>
          {disaster ? (
            <>
              {renderSidebarLinks(false)}
              <nav aria-label="Field access" onClick={() => setMenu(false)}>
                <a href="#citizen">
                  <Smartphone />
                  <span>Citizen SOS</span>
                </a>
              </nav>
            </>
          ) : (
            fallbackLinks
          )}
        </Sheet>
      )}
      {disaster && !field ? (
        <div className={`cmd-layout${collapsed ? ' cmd-collapsed' : ''}`}>
          <aside className={`cmd-sidebar${collapsed ? ' collapsed' : ''}`}>
            {renderSidebarLinks(collapsed)}
          </aside>
          <main id="main" tabIndex={-1} className="cmd-main">
            {mainContent}
          </main>
        </div>
      ) : (
        <main id="main" tabIndex={-1}>
          {mainContent}
        </main>
      )}
      <footer>
        <FlaskConical />
        {disaster && (field || ops)
          ? exerciseMode
            ? 'Synthetic drill · Persisted exercise records · UI v0.4.0 (Phase 8B)'
            : 'Operation · Server records · UI v0.4.0 (Phase 8B)'
          : demo
            ? 'Synthetic flood exercise · Local test server · UI v0.4.0 (Phase 8B)'
            : field
              ? 'Citizen API · Flood exercise · UI v0.4.0'
              : 'Snapshot API · Read only · UI v0.4.0'}
      </footer>
    </>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
