import { expect, test } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'

for (const width of [1440, 1366, 1280, 390]) {
  test('responsive screens, console and accessibility checks at ' + width, async ({ page }) => {
    test.setTimeout(100_000)
    const errors: string[] = []
    page.on('pageerror', (err) => errors.push(err.message))
    await page.setViewportSize({
      width,
      height: width === 390 ? 844 : width === 1366 ? 768 : 900,
    })
    for (const [key, heading] of Object.entries({
      command: 'Command center',
      citizen: 'Report an emergency',
      intelligence: 'Intelligence center',
      logistics: 'Resources & logistics',
      verification: 'Relief verification',
      simulation: 'Simulation laboratory',
    })) {
      await page.goto('/#' + key)
      await expect(page.getByRole('heading', { level: 1 })).toHaveText(heading)
      await expect(page.locator('section').first()).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      expect(await page.evaluate(() => document.documentElement.scrollWidth), key).toBeLessThanOrEqual(
        width,
      )
      if (width !== 1280) {
        const { violations } = await new AxeBuilder({ page })
          .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag21a'])
          .analyze()
        for (const v of violations)
          errors.push(key + ' ' + v.id + ' ' + v.nodes[0].target + ' ' + v.nodes[0].failureSummary)
      }
    }
    expect(errors).toEqual([])
  })
}
