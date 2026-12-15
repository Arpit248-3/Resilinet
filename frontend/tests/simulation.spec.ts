import { expect, test } from '@playwright/test'

test('simulation lab executes Python-verified disaster operations, routing, and allocation comparisons', async ({
  page,
}) => {
  await page.goto('/#simulation')
  await expect(page.getByText('Scenario operations (Python-verified)')).toBeVisible()

  // 1. Reopen Road 201 -> direct primary route + alternative route overlay
  await page.getByRole('button', { name: 'Reopen Road 201' }).click()
  await expect(page.getByText('0.60 km · 1 segments · penalty cost 1680')).toBeVisible()
  await expect(page.getByText('Alternative route available')).toBeVisible()
  await expect(page.getByText(/2\.50 km/)).toBeVisible()

  // 2. Close Road 203 -> unreachable Willow Bend + stock conservation + deterministic briefing
  await page.getByRole('button', { name: 'Close Road 203' }).click()
  await expect(page.getByText(/Destination unreachable under active road closures/)).toBeVisible()
  await expect(page.getByText('203 · Mill Bank → Willow Bend · Reported closure')).toBeVisible()
  await expect(page.getByText('Deterministic operational briefing')).toBeVisible()
  await expect(page.getByText(/Willow Bend: Unreachable under active road closures/)).toBeVisible()

  // 3. Critical water scarcity & tight load budget trade-offs
  await page.getByRole('button', { name: 'Inventory Scarcity' }).click()
  await expect(page.getByText(/Crit 0\/21 · All 16\/56/)).toBeVisible()
  await expect(page.getByText(/Crit 6\/21 · All 16\/56/)).toBeVisible()

  await page.getByRole('button', { name: 'Tight Load Budget' }).click()
  await expect(page.getByText(/Crit 0\/12 · All 11\/47/)).toBeVisible()
  await expect(page.getByText(/Crit 6\/12 · All 6\/47/)).toBeVisible()

  // 4. Conflicting evidence and SOS NLP inspector (verified vs pending integration)
  await page.getByRole('button', { name: 'Add Conflicting Evidence' }).click()
  await expect(page.getByText(/Contradiction retained for human review/)).toBeVisible()

  const sosBox = page.getByLabel('Fictional SOS message (en-IN)')
  await expect(sosBox).toHaveValue(/Two children need drinking water/)
  await expect(page.getByText(/High urgency cue requires human verification/)).toBeVisible()
  await sosBox.fill('Custom uncomputed report about bridge damage')
  await expect(page.getByText(/Pending backend integration: live arbitrary SOS text extraction/)).toBeVisible()

  // 5. Reset returns to baseline
  await page.getByRole('button', { name: /Reset scenario/ }).click()
  await expect(page.getByText('2.50 km · 2 segments · penalty cost 3512')).toBeVisible()
})

test('guided presentation and experimental evidence center display verified Phase 3 data', async ({
  page,
}) => {
  await page.goto('/#simulation')

  // Guided 12-step rehearsal
  await page.getByRole('tab', { name: /Guided Presentation/ }).click()
  await expect(page.getByText('Step 1 · Introduce the synthetic flood scenario')).toBeVisible()
  await page.getByRole('tab', { name: '10', exact: true }).click()
  await expect(page.getByText(/Reopen \/ close roads/)).toBeVisible()
  await page.getByRole('button', { name: 'Test Alternative Route (201)' }).click()
  await expect(page.getByText('Alternative route available')).toBeVisible()

  // Experimental Evidence Center (phase3-results.json verified data)
  await page.getByRole('tab', { name: /Experimental Evidence Center/ }).click()
  await expect(page.getByText('Priority 12 / 12 vs FCFS 3 / 12')).toBeVisible()
  await expect(page.getByText('Priority 6 / 12 critical · 6 total vs 11')).toBeVisible()
  await expect(page.getByText(/decision_engine\/phase3-results\.json/).first()).toBeVisible()

  // Inspect tight load budget scenario in Evidence Center
  const row = page.locator('tbody tr').filter({ hasText: 'Tight load budget' })
  await row.getByRole('button', { name: 'Inspect' }).click()
  await expect(page.getByRole('heading', { name: /Tight load budget · Outcomes/ })).toBeVisible()
  await expect(page.getByText('FCFS 1 · Priority 1')).toBeVisible()
})
