import { expect, test } from '@playwright/test'
import {
  ApiError,
  calculateRoute,
  partitionDatabaseName,
  reserveInventory,
  triageReport,
  validateGpsSample,
} from '../src/api/live'
import { enqueueBoundedTelemetry, isTelemetryStale, MAX_TELEMETRY_QUEUE } from '../src/responderQueue'

test('pre-integration API isolation, GPS bounds, and bounded responder telemetry unit rules', () => {
  // Separation of exercise and live persistent storage
  expect(partitionDatabaseName(true, '')).toBe('resilinet-flood-demo')
  expect(partitionDatabaseName(false, 'http://127.0.0.1:8000/')).toBe('resilinet-citizen-http://127.0.0.1:8000')
  expect(partitionDatabaseName(false, 'http://127.0.0.1:8000')).not.toBe(partitionDatabaseName(true, ''))

  // Invalid GPS coordinates must fail validation cleanly
  for (const bad of [
    { latitude: 95, longitude: 77.5, accuracy_m: 10, observed_at: '2026-12-14T10:00:00Z' },
    { latitude: 12.9, longitude: -181, accuracy_m: 10, observed_at: '2026-12-14T10:00:00Z' },
    { latitude: 12.9, longitude: 77.5, accuracy_m: 0, observed_at: '2026-12-14T10:00:00Z' },
    { latitude: Number.NaN, longitude: 77.5, accuracy_m: 10, observed_at: '2026-12-14T10:00:00Z' },
  ]) {
    expect(() => validateGpsSample(bad)).toThrow()
  }

  // Staleness threshold and bounded out-of-order queue
  const now = Date.parse('2026-12-14T10:10:00Z')
  expect(isTelemetryStale('2026-12-14T10:08:00Z', now)).toBe(false)
  expect(isTelemetryStale('2026-12-14T10:02:00Z', now)).toBe(true)

  let q = enqueueBoundedTelemetry([], '00000000-0000-4000-8000-000000000502', {
    latitude: 12.91,
    longitude: 77.52,
    accuracy_m: 15,
    observed_at: '2026-12-14T10:05:00Z',
  })
  // Older sample inserted later stays sorted strictly chronologically and queue caps at MAX_TELEMETRY_QUEUE
  for (let i = 0; i < 25; i++) {
    q = enqueueBoundedTelemetry(q, '00000000-0000-4000-8000-000000000502', {
      latitude: 12.91 + i * 0.0001,
      longitude: 77.52,
      accuracy_m: 12,
      observed_at: `2026-12-14T10:${String(i).padStart(2, '0')}:00Z`,
    })
  }
  expect(q).toHaveLength(MAX_TELEMETRY_QUEUE)
  expect(q[q.length - 1].observed_at).toBe('2026-12-14T10:24:00Z')
  expect(new ApiError(403, 'forbidden', 'Denied').status).toBe(403)
})

test('geographic street corridor renders ODbL attribution and disables external OSM tiles offline', async ({
  page,
  context,
  baseURL,
}) => {
  if (!baseURL) throw new Error('Playwright must supply the approved preview origin')
  const origin = new URL(baseURL).origin
  const external: string[] = []
  page.on('request', (r) => {
    if (/^https?:/.test(r.url()) && new URL(r.url()).origin !== origin) external.push(r.url())
  })
  await page.goto('/#command')
  await page.getByRole('button', { name: 'Switch to WGS84 geographic view' }).click()
  await expect(page.getByText('© OpenStreetMap contributors (ODbL)')).toBeVisible()
  await page.getByRole('button', { name: 'Map layers' }).click()
  const osmToggle = page.getByRole('checkbox', { name: /OSM street tiles/ })
  await expect(osmToggle).not.toBeChecked()
  await context.setOffline(true)
  await expect(osmToggle).toBeDisabled()
  expect(external).toEqual([])
})

test('responder workspace enforces consent, gates unapproved v0.2 actions, and stores bounded foreground GPS', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['geolocation'])
  await context.setGeolocation({ latitude: 12.9212, longitude: 77.5318, accuracy: 16 })
  await page.goto('/#responder')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Responder workspace')
  await expect(page.getByText(/Pre-integration Responder Workspace/)).toBeVisible()
  await expect(page.getByText(/No authorized mission assignments/)).toBeVisible()
  await expect(page.getByText(/0\/20 queued/)).toBeVisible()

  await page.getByRole('button', { name: 'Start sharing location' }).click()
  await expect(page.getByText('Fresh foreground fix')).toBeVisible()
  await expect(page.getByText(/12\.92120° N, 77\.53180° E/)).toBeVisible()
  await expect(page.getByText(/1\/20 queued/)).toBeVisible()

  await page.getByRole('button', { name: 'Stop sharing location' }).click()
  await expect(page.getByText('Foreground location sharing stopped.')).toBeVisible()
})

test('OpenAPI v0.1 typed adapters parse valid server JSON and reject HTTP failures without fallback', async () => {
  const prevOrigin = (globalThis as unknown as { location?: { origin: string } }).location
  const prevFetch = globalThis.fetch
  ;(globalThis as unknown as { location: { origin: string } }).location = { origin: 'http://127.0.0.1:4178' }

  try {
    const sampleUuid = '00000000-0000-4000-8000-000000000101'
    const villageUuid = '00000000-0000-4000-8000-000000000001'
    const depotUuid = '00000000-0000-4000-8000-000000000006'
    const resUuid = '00000000-0000-4000-8000-000000000401'

    globalThis.fetch = (async (url: string | URL) => {
      const s = String(url)
      if (s.endsWith('/triage')) {
        return new Response(
          JSON.stringify({
            id: sampleUuid,
            village_id: villageUuid,
            text: 'Need drinking water',
            locale: 'en-IN',
            observed_at: '2026-12-14T09:00:00Z',
            status: 'triaged',
          }),
          { status: 200 },
        )
      }
      if (s.endsWith('/inventory/reservations')) {
        return new Response(
          JSON.stringify({
            code: 'state_conflict',
            message: 'Insufficient stock',
            request_id: sampleUuid,
            details: [],
          }),
          { status: 409 },
        )
      }
      return new Response(
        JSON.stringify({
          status: 'unreachable',
          as_of: '2026-12-14T09:00:00Z',
          road_ids: [],
          distance_m: null,
          reasons: ['All inbound roads closed'],
        }),
        { status: 200 },
      )
    }) as typeof fetch

    const triaged = await triageReport('http://127.0.0.1:8000', 'tok', sampleUuid, {
      status: 'triaged',
      reason: 'Coordinator reviewed',
    })
    expect(triaged.status).toBe('triaged')

    const route = await calculateRoute('http://127.0.0.1:8000', 'tok', {
      from_node_id: depotUuid,
      to_node_id: villageUuid,
    })
    expect(route.status).toBe('unreachable')
    expect(route.distance_m).toBeNull()

    await expect(
      reserveInventory('http://127.0.0.1:8000', 'tok', {
        id: resUuid,
        depot_id: depotUuid,
        village_id: villageUuid,
        sku: 'water_pack',
        quantity: 5,
        reason: 'Test allocation hold',
      }),
    ).rejects.toMatchObject({ status: 409, code: 'state_conflict' })

    // Non-loopback plain HTTP must fail before network request
    await expect(
      calculateRoute('http://example.com', 'tok', { from_node_id: depotUuid, to_node_id: villageUuid }),
    ).rejects.toMatchObject({ code: 'insecure_transport' })
  } finally {
    globalThis.fetch = prevFetch
    if (prevOrigin) (globalThis as unknown as { location: { origin: string } }).location = prevOrigin
  }
})
