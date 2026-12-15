import { useEffect, useRef, useState } from 'react'

type Shell = 'Checking offline access' | 'Ready offline' | 'Offline cache unavailable' | 'Dev mode · no offline reload'
let installation: Promise<Shell> | undefined

async function install(): Promise<Shell> {
  if (!import.meta.env.PROD) return 'Dev mode · no offline reload'
  if (!window.isSecureContext || !('serviceWorker' in navigator)) return 'Offline cache unavailable'
  try {
    const reg = await navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' })
    if (navigator.onLine) void reg.update().catch(() => undefined)
    const ready = await navigator.serviceWorker.ready
    const cached = await new Promise<boolean>((resolve) => {
      const channel = new MessageChannel()
      const timer = setTimeout(() => {
        channel.port1.close()
        resolve(false)
      }, 5000)
      channel.port1.onmessage = (event) => {
        clearTimeout(timer)
        channel.port1.close()
        resolve(event.data === true)
      }
      if (!ready.active) {
        clearTimeout(timer)
        channel.port1.close()
        resolve(false)
        return
      }
      ready.active.postMessage('check-shell', [channel.port2])
    })
    if (cached) return 'Ready offline'
  } catch {
    /* Storage rejection must not prevent foreground use. */
  }
  return 'Offline cache unavailable'
}

export function useShell() {
  const [status, setStatus] = useState<Shell>('Checking offline access')
  useEffect(() => {
    installation ??= Promise.race([
      install(),
      new Promise<Shell>((resolve) => setTimeout(() => resolve('Offline cache unavailable'), 30000)),
    ])
    void installation.then(setStatus)
  }, [])
  return status
}

export function useAppUpdate(canAutoReload: boolean) {
  const [waitingWorker, setWaitingWorker] = useState<ServiceWorker | null>(null)
  const reloadOnSwapRef = useRef(false)

  useEffect(() => {
    if (!import.meta.env.PROD || !window.isSecureContext || !('serviceWorker' in navigator)) return
    let active = true

    const attachRegistration = (reg: ServiceWorkerRegistration) => {
      if (!active) return
      if (reg.waiting && navigator.serviceWorker.controller) {
        setWaitingWorker(reg.waiting)
      }
      reg.addEventListener('updatefound', () => {
        const next = reg.installing
        if (!next) return
        next.addEventListener('statechange', () => {
          if (!active) return
          if (next.state === 'installed' && navigator.serviceWorker.controller) {
            setWaitingWorker(reg.waiting ?? next)
          }
        })
      })
    }

    const onControllerChange = () => {
      if (!reloadOnSwapRef.current) return
      reloadOnSwapRef.current = false
      const last = Number(sessionStorage.getItem('resilinet-sw-reload-ts') || '0')
      if (Date.now() - last < 5000) return
      sessionStorage.setItem('resilinet-sw-reload-ts', String(Date.now()))
      window.location.reload()
    }
    navigator.serviceWorker.addEventListener('controllerchange', onControllerChange)

    void navigator.serviceWorker
      .getRegistration()
      .then((reg) => {
        if (!reg) return
        attachRegistration(reg)
        if (navigator.onLine) void reg.update().catch(() => undefined)
      })
      .catch(() => undefined)

    return () => {
      active = false
      navigator.serviceWorker.removeEventListener('controllerchange', onControllerChange)
    }
  }, [])

  useEffect(() => {
    if (!waitingWorker || !canAutoReload) return
    const last = Number(sessionStorage.getItem('resilinet-sw-reload-ts') || '0')
    if (Date.now() - last < 5000) return
    reloadOnSwapRef.current = true
    waitingWorker.postMessage('skip-waiting')
  }, [waitingWorker, canAutoReload])

  return {
    updateReady: Boolean(waitingWorker),
    applyUpdate: () => {
      if (!waitingWorker) return
      sessionStorage.removeItem('resilinet-sw-reload-ts')
      reloadOnSwapRef.current = true
      waitingWorker.postMessage('skip-waiting')
    },
  }
}
