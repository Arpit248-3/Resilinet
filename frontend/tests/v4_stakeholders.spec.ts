import { expect, test } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'

test('Multi-stakeholder portal renders all 10 roles cleanly and passes Axe accessibility at desktop and 390px mobile', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto('/#portal')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(
    'ResiliNet Multi-Stakeholder Ecosystem',
  )

  for (const label of [
    'Citizen',
    'Community Volunteer',
    'Emergency Coordinator',
    'Field Responder & Rescue Team',
    'NGO & Relief Partner',
    'Logistics & Warehouse',
    'Medical Response Personnel',
    'Shelter & Relief Camp',
    'Auditor & Independent Verifier',
    'Disaster Administrator',
  ]) {
    await expect(page.getByRole('heading', { level: 2, name: label })).toBeVisible()
  }

  await expect(page.getByText('Connection URL only · Not a delivery receipt')).toBeVisible()
  const { violations } = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze()
  expect(violations).toEqual([])

  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})

test('Public Independent Receipt Verifier loads without staff login and stays responsive at 390px', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#verify')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(
    'Independent Receipt Verification Portal',
  )
  await expect(page.getByText(/Trusted Ed25519 Public Key Registry/)).toBeVisible()
  await expect(page.getByText(/does not prove physical supply handoff/i)).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})
