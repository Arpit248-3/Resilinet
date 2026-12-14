import { Component, lazy, StrictMode, Suspense, useEffect, useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { ArrowLeft, FlaskConical, Menu, Smartphone, WifiOff } from 'lucide-react'
import '@fontsource-variable/inter/wght.css'
import './styles.css'
import { Sheet } from './components/ui/sheet'
import { Button } from './components/ui/button'
import { demo } from './api/client'
import { useShell } from './pwa'
import { useCitizenSync } from './useCitizenSync'
import { Citizen } from './screens/Citizen'
import { navigation } from './navigation'

import type { OpsSession } from './screens/Operations'
import {disaster,exerciseMode} from './api/operational'
const Operations=lazy(()=>import('./screens/Operations'))
const Console = lazy(() => import('./Console'))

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
  const [online, setOnline] = useState(navigator.onLine)
  const [opsSession, setOpsSession] = useState<OpsSession | undefined>()
  const [installEvent, setInstallEvent] = useState<InstallPromptEvent | null>(null)
  const [screen, focus] = hash.slice(1).split('/')
  const field = screen === 'citizen'
  const ops=!!disaster&&(!screen||screen==='operations')
  const shell=useShell()
  const sync=useCitizenSync(online)
  const current = navigation.find((n) => n.key === screen) ?? navigation[0]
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
    document.title = 'ResiliNet · ' + (field ? 'Citizen SOS' : ops?'Operations':current.label)
    document.getElementById('main')?.focus({ preventScroll: true })
  }, [field, current, focus])
  const links = (
    <nav aria-label="Workspace" onClick={() => setMenu(false)}>
      {navigation.map(({ key, icon: Icon, label }) => (
        <a key={key} href={'#' + key} aria-current={current.key === key ? 'page' : undefined}>
          <Icon />
          {label}
        </a>
      ))}
    </nav>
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
          <a className="brand" href={disaster?'#operations':'#command'}>
            <img alt="" src="/mark.svg" />
            Resili<span>Net</span>
          </a>
          {field ? (
            <a href={disaster?'#operations':'#command'} className="back">
              <ArrowLeft />
              Command center
            </a>
          ) : (
            <>
              {disaster?<nav aria-label="Workspace"><a href="#operations">Operations</a><a href="#simulation">Simulation</a></nav>:links}
              <div className="top-right">
                <a className="field-link" href="#citizen">
                    <Smartphone />
                    Citizen SOS
                  </a>
                {!disaster&&<span className="role" aria-label="Coordinator view" title="Coordinator view">
                  CO
                </span>}
              </div>
            </>
          )}
        </div>
      </header>
      {!online && (
        <div role="status" className="offline">
          <WifiOff /> Offline ·{' '}
          {field?'You can save reports on a prepared device. Sync waits for a connection.':'Server data may be outdated. Reconnect and refresh.'}
        </div>
      )}
      {menu && (
        <Sheet title="Workspace" close={() => setMenu(false)}>
          {disaster?<nav><a href="#operations">Operations</a><a href="#simulation">Simulation</a><a href="#citizen">Citizen SOS</a></nav>:links}
        </Sheet>
      )}
      <main id="main" tabIndex={-1}>
        {field ? (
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
          <ScreenBoundary screen={ops?'operations':current.key}>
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
              {ops ? (
                <Operations online={online} session={opsSession} onSessionChange={setOpsSession} />
              ) : (
                <Console screen={current} focus={focus} rawScreen={screen} />
              )}
            </Suspense>
          </ScreenBoundary>
        )}
      </main>
      <footer>
        <FlaskConical />
        {disaster&&(field||ops)?(exerciseMode?'Synthetic drill · Persisted exercise records':'Operation · Server records'):demo ? 'Synthetic flood exercise · Local test server' : field?'Citizen API · Flood exercise':'Snapshot API · Read only'}
      </footer>
    </>
  )
}
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
