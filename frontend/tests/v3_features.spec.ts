import { expect, test } from '@playwright/test'
import { buildAdvisoryClusters } from '../src/lib/candidateClusters'
import type { OpsReport, ReportDetailResult } from '../src/types/operations'

test('South Bengaluru OSM routing tab displays real ODbL geography and detours around blocked way', async ({
  page,
}) => {
  await page.goto('/#simulation')
  await page.getByRole('tab', { name: 'Bengaluru OSM Routing' }).click()

  await expect(page.getByText('REAL GEOGRAPHY — SIMULATED DISASTER EXERCISE')).toBeVisible()
  await expect(page.getByText(/© OpenStreetMap contributors \(ODbL\)/).first()).toBeVisible()
  await expect(page.getByText(/1208\.8 m/)).toBeVisible()
  await expect(page.getByText(/OSM Ways: .*172671171/)).toBeVisible()

  await page.getByRole('button', { name: /Simulate blocking Residential road connector/i }).click()
  await expect(page.getByText(/1330\.6 m/)).toBeVisible()
  await expect(page.getByText(/Excluded ways \(1\): Residential road \(#172671171\)/)).toBeVisible()
})

test('Citizen mobile tabs switch cleanly between SOS, Offline QR verification, and Corroboration without horizontal overflow', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#citizen')

  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Report an emergency')
  await expect(page.getByLabel('Where are you?')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)

  await page.getByRole('tab', { name: /Verify QR receipt/i }).click()
  await expect(page.getByText('Verify signed relief delivery QR receipt')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)

  await page.getByRole('tab', { name: /Corroboration/i }).click()
  await expect(page.getByText('Independent community corroboration')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)

  await page.getByRole('button', { name: 'Confirm flooded / urgent conditions' }).click()
  await expect(page.getByLabel('What happened?')).toHaveValue(/Corroborating witness update/)
})

test('Advisory candidate cluster grouping respects proximity, time window, and zone separation', () => {
  const reports: OpsReport[] = [
    {
      event_id: '11111111-1111-4000-8000-000000000001',
      link_version: 0,
      incident_id: null,
      received_at: '2026-12-14T10:00:00Z',
      processing: 'completed',
      late: false,
      urgency_score: 0.85,
      confidence_score: 0.65,
      summary: 'Floodwater near Pattanagere School gate blocking road',
      needs: ['water', 'rescue'],
      categories: ['flood', 'road_hazard'],
      zone_name: 'Willow Bend',
      landmark: 'Pattanagere School',
    },
    {
      event_id: '11111111-1111-4000-8000-000000000002',
      link_version: 0,
      incident_id: null,
      received_at: '2026-12-14T10:15:00Z',
      processing: 'completed',
      late: false,
      urgency_score: 0.8,
      confidence_score: 0.6,
      summary: 'Residents stranded at Pattanagere School compound needing water',
      needs: ['water', 'rescue'],
      categories: ['flood'],
      zone_name: 'Willow Bend',
      landmark: 'Pattanagere School',
    },
    {
      // Different zone -> must not join Pattanagere cluster
      event_id: '11111111-1111-4000-8000-000000000003',
      link_version: 0,
      incident_id: null,
      received_at: '2026-12-14T10:12:00Z',
      processing: 'completed',
      late: false,
      urgency_score: 0.75,
      confidence_score: 0.55,
      summary: 'Residents stranded needing water',
      needs: ['water', 'rescue'],
      categories: ['flood'],
      zone_name: 'Reed Crossing',
      landmark: 'Reed Bridge',
    },
  ]
  const details: Record<string, ReportDetailResult> = {
    '11111111-1111-4000-8000-000000000001': {
      event_id: '11111111-1111-4000-8000-000000000001',
      text: 'Floodwater near Pattanagere School',
      captured_at: '2026-12-14T10:00:00Z',
      received_at: '2026-12-14T10:00:00Z',
      location_status: 'reported_and_device_location',
      location: { latitude: 12.912, longitude: 77.508, accuracy_m: 15, source: 'gps' },
    },
    '11111111-1111-4000-8000-000000000002': {
      event_id: '11111111-1111-4000-8000-000000000002',
      text: 'Residents stranded near Pattanagere School',
      captured_at: '2026-12-14T10:15:00Z',
      received_at: '2026-12-14T10:15:00Z',
      location_status: 'reported_and_device_location',
      location: { latitude: 12.9129, longitude: 77.5088, accuracy_m: 18, source: 'gps' },
    },
  }

  const clusters = buildAdvisoryClusters(reports, details)
  expect(clusters).toHaveLength(1)
  expect(clusters[0].members.map((m) => m.event_id)).toEqual([
    '11111111-1111-4000-8000-000000000001',
    '11111111-1111-4000-8000-000000000002',
  ])
})
