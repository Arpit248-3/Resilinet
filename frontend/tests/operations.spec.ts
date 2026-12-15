import { expect, test } from '@playwright/test'
import sample from '../src/fixtures/operations.json' with { type: 'json' }
import { Snapshot, ReportEvent, Delivery, SigningKey } from '../src/api/contracts'
import { verifyStatement } from '../src/api/signature'
import { validateRoute, project } from '../src/api/client'

const baseline = sample.getIncidentSnapshot

test('route adapter rejects broken detours and preserves unreachable results', () => {
  const s = Snapshot.parse(baseline),
    depot = s.depots[0].id,
    willow = s.villages[0].id
  const path = Object.values(sample.calculateRoute)[0]
  expect(validateRoute(s, depot, willow, path).distance_m).toBe(2500)
  expect(() => validateRoute(s, depot, willow, { ...path, distance_m: 1 })).toThrow()
  expect(() =>
    validateRoute(s, depot, willow, { ...path, road_ids: [...path.road_ids].reverse() }),
  ).toThrow()
  s.roads.find((r) => r.id === path.road_ids[0])!.blocked = true
  expect(() => validateRoute(s, depot, willow, path)).toThrow()
  const disconnected = {
    status: 'unreachable',
    road_ids: [],
    distance_m: null,
    reasons: ['Access blocked'],
    as_of: s.as_of,
  }
  expect(validateRoute(s, depot, willow, disconnected)).toEqual(disconnected)
  expect(() => validateRoute(s, depot, willow, { ...disconnected, distance_m: 0 })).toThrow()
})

test('projections reject excessive allocations and leave missing scores unknown', () => {
  const s = Snapshot.parse(baseline)
  const altered = structuredClone(sample)
  altered.recommendAllocations.suggestions[1].quantity = 7
  expect(() => project(s, altered)).toThrow('Invalid allocation')
  expect(project(s).cases.filter((r) => r.priority === undefined)).toHaveLength(2)
})

test('closed contracts reject foreign fields, missing references and impossible stock', () => {
  const s = Snapshot.parse(baseline)
  expect(Snapshot.safeParse({ ...s, simulation: true }).success).toBe(false)
  expect(Snapshot.safeParse({ ...s, depots: [] }).success).toBe(false)
  expect(Snapshot.safeParse({ ...s, inventory: [{ ...s.inventory[0], reserved: 100 }] }).success).toBe(
    false,
  )
  expect(Snapshot.safeParse({ ...s, reports: [s.reports[0], s.reports[0]] }).success).toBe(false)
  expect(
    Snapshot.safeParse({
      ...s,
      villages: [{ ...s.villages[0], hazard_severity: 2 }, ...s.villages.slice(1)],
    }).success,
  ).toBe(false)
})

test('receipt checks bind statement bytes, issuer and key status', async () => {
  const d = Delivery.parse(sample.getDelivery),
    k = SigningKey.parse(sample.getSigningKey)
  expect(await verifyStatement(d, k)).toBe(true)
  expect(await verifyStatement({ ...d, observed_at: d.observed_at.replace('30:00', '31:00') }, k)).toBe(
    false,
  )
  expect(await verifyStatement({ ...d, issuer_id: d.id }, k)).toBe(false)
  expect(await verifyStatement(d, { ...k, revoked_at: d.observed_at })).toBe(false)
})

test('local map, keyboard details, layers, search and investigation', async ({ page, baseURL }) => {
  const external: string[] = []
  const origin = (baseURL ?? 'http://127.0.0.1:4173').replace(/\/$/, '') + '/'
  page.on('request', (r) => {
    if (/^https?:/.test(r.url()) && !r.url().startsWith(origin)) external.push(r.url())
  })
  await page.goto('/')
  const willow = page.getByRole('button', { name: 'Inspect Willow Bend' })
  await expect(willow).toBeVisible()
  await willow.press('Enter')
  await expect(page.getByRole('dialog')).toContainText('12.9100')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Zoom in' }).click()
  await page.getByRole('button', { name: 'Recenter' }).click()
  await page.getByRole('button', { name: 'Map layers' }).click()
  await page.getByRole('checkbox', { name: 'Incidents' }).uncheck()
  await expect(willow).toHaveCount(0)
  await page.getByRole('button', { name: 'Expand map' }).click()
  await expect(page.getByRole('dialog')).toContainText('Map explorer')
  await page.keyboard.press('Escape')
  const input = page.getByRole('searchbox')
  await input.fill('food')
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await input.fill('unknown-village')
  await page.getByText(/Clear search/).click()
  await expect(page.locator('tbody tr')).toHaveCount(3)
  await page.getByRole('button', { name: /View all 5/ }).click()
  await expect(page.getByText('Conflicting evidence')).toBeVisible()
  await page.getByText('Silent zone · Reed Crossing').click()
  await expect(page.getByText(/immediate welfare check/).first()).toBeVisible()
  await page.getByRole('button', { name: 'Review access routes' }).click()
  await expect(page.getByText('North Depot → Mill Bank → Willow Bend → Reed Crossing')).toBeVisible()
  expect(external).toEqual([])
})

test('cached citizen shell reloads offline and synchronizes on reconnect', async ({
  page,
  context,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const requests: string[] = []
  page.on('request', (r) => {
    if (r.url().includes('operations-') || r.method() === 'POST') requests.push(r.url())
  })
  await page.goto('/#citizen')
  await expect(page.getByText('Ready offline')).toBeVisible()
  await expect(page.getByText('0 pending')).toBeVisible()
  await context.setOffline(true)
  await expect(page.getByText(/Offline ·/)).toBeVisible()
  await page.getByRole('combobox').selectOption({ label: 'Mill Bank' })
  await page.getByRole('textbox').fill('At the mill, water has run out')
  await page.getByRole('button', { name: 'Water' }).click()
  await page.getByRole('spinbutton').fill('4')
  await page.getByRole('button', { name: 'Save SOS to device' }).click()
  await expect(page.getByText(/No responder has been dispatched/)).toBeVisible()
  const row = await page.evaluate(async () => {
    const db = await new Promise<IDBDatabase>((resolve) => {
      const req = indexedDB.open('resilinet-flood-demo')
      req.onsuccess = () => resolve(req.result)
    })
    return new Promise<{ state: string; event: unknown; actor_id: string; incident_id: string }>(
      (resolve) => {
        const get = db.transaction('outbox').objectStore('outbox').getAll()
        get.onsuccess = () => resolve(get.result[0])
      },
    )
  })
  expect(row.state).toBe('queued')
  expect(row.actor_id.endsWith('501')).toBe(true)
  expect(row.incident_id.endsWith('500')).toBe(true)
  const event = ReportEvent.parse(row.event)
  expect(event.payload.text).toContain('4 people affected.')
  await page.reload()
  await expect(page.getByText('Ready offline')).toBeVisible()
  await expect(page.locator('.queue-link')).toContainText('1 pending')
  await page.locator('summary').click()
  await expect(page.locator('blockquote')).toContainText('At the mill')
  await expect(page.locator('summary')).toContainText(event.event_id.slice(0, 8))
  expect(requests).toEqual([])
  await context.setOffline(false)
  await expect(page.locator('summary')).toContainText('Received by server')
  await expect(page.locator('details')).toContainText('Test server receipt')
  expect(requests).toHaveLength(1)
  await page.getByText('Command center').click()
  await expect(page.getByRole('link', { name: /Pending sync/ })).toContainText('0')
})

test('human approval and release conserve demo stock and show the detour', async ({ page }) => {
  await page.goto('/#logistics')
  await expect(page.getByText('2.50 km · 2 segments')).toBeVisible()
  const water = page.locator('tbody tr').filter({ hasText: 'North Depot' }).first()
  await expect(water.locator('td').last()).toHaveText('18')
  await page.getByText('Review 12').click()
  await page.getByText('Approve demo hold').click()
  await expect(water.locator('td').last()).toHaveText('6')
  await page.getByText('Release 12').click()
  await page.getByText('Release demo hold').click()
  await expect(water.locator('td').last()).toHaveText('18')
  await page.getByRole('combobox').selectOption({ label: 'High Meadow' })
  await expect(page.getByText('North Depot → Mill Bank → High Meadow')).toBeVisible()
})

test('verification keeps physical confirmation separate', async ({ page }) => {
  await page.goto('/#verification')
  await page.getByRole('button', { name: 'Verify signature locally' }).click()
  await expect(page.getByRole('status')).toHaveText('Signature matches the exercise key')
  await expect(page.getByText('Unconfirmed')).toBeVisible()
})

test('mobile navigation exposes scoring and separates missing evidence from zero', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await page.getByRole('link', { name: 'Intelligence', exact: true }).click()
  await expect(page.getByText(/Contradiction flagged/)).toBeVisible()
  await expect(page.getByRole('row', { name: /Urgency 90.00 30% 27.00/ })).toBeVisible()
  await page.getByRole('combobox').selectOption({ label: 'Mill Bank · SOS-102' })
  await expect(page.getByText(/Evidence support is unknown/)).toBeVisible()
  await expect(page.getByText('Contradiction flagged')).toHaveCount(0)
})

test('draft export and reset preserve baseline', async ({ page }) => {
  await page.goto('/#simulation')
  await page.getByText('Scenario JSON').click()
  const original = await page.locator('pre').innerText()
  await page.getByRole('slider').first().press('End')
  await page.getByRole('checkbox').nth(1).check()
  const draft = JSON.parse(await page.locator('pre').innerText())
  expect(draft.villages[0].hazard_severity).toBe(1)
  expect(draft.roads[1].blocked).toBe(true)
  const download = page.waitForEvent('download')
  await page.getByText('Export draft').click()
  await (await download).saveAs(test.info().outputPath('draft.json'))
  await page.getByText('Reset draft').click()
  expect(await page.locator('pre').innerText()).toBe(original)
})

test('API mode refuses malformed snapshots, handles failures and empty data, never falls back', async ({
  page,
}) => {
  const route = '**/service/api/v1/incident/snapshot'
  await page.route(route, (r) => r.fulfill({ status: 503 }))
  const apiPort = Number(process.env.PLAYWRIGHT_API_PORT || Number(process.env.PLAYWRIGHT_PORT || 4173) + 1)
  await page.goto(`http://127.0.0.1:${apiPort}`)
  await expect(page.getByRole('alert')).toContainText('HTTP 503', { timeout: 30000 })
  await expect(page.getByText('Synthetic demo')).toHaveCount(0)
  await page.route(route, (r) => r.fulfill({ json: { ...baseline, villages: [] } }))
  await page.getByText('Retry').click()
  await expect(page.getByRole('alert')).toContainText('validate')
  await page.route(route, (r) =>
    r.fulfill({ json: { ...baseline, reports: [], assessments: [], potential_silent_zones: [] } }),
  )
  await page.getByText('Retry').click()
  await expect(page.getByText('No active reports in this snapshot.')).toBeVisible()
  await page.getByText('Citizen SOS').click()
  await expect(page.getByText('Sign in to set up this device')).toBeVisible()
  await expect(page.getByText('Test server')).toHaveCount(0)
})
