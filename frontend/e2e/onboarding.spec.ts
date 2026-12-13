import { expect, test } from '@playwright/test'
import { choose, registerAndVerify, uniqueEmail } from './helpers'

/** First run: the signup industry prefills "What do you sell?", the pack applies, sample data comes and goes. */
test('industry setup pack with sample data, then remove the sample data', async ({ page }) => {
  await registerAndVerify(page, 'Riya Realty', uniqueEmail('realty'))
  await expect(page.getByRole('heading', { name: 'Set up your organization' })).toBeVisible()
  await page.getByLabel('Organization name').fill('Riya Homes')
  await choose(page.getByLabel('Industry'), 'Real estate')
  await page.getByLabel('Website').fill('https://riyahomes.example.com')
  await page.getByRole('button', { name: 'Continue' }).click()
  await page.getByLabel('Application name').fill('Riya Projects')
  await page.getByRole('button', { name: 'Create application' }).click()

  await expect(page.getByRole('heading', { name: 'What do you sell?' })).toBeVisible()
  await expect(page.getByTestId('industry-real_estate')).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByTestId('pack-item-pipeline')).toContainText('Site visit scheduled')
  await expect(page.getByTestId('pack-item-lead_sources')).toContainText('99acres')
  await page.getByLabel('Add sample data').check()
  await page.getByTestId('apply-pack').click()

  const results = page.getByTestId('setup-results')
  await expect(results).toBeVisible()
  await expect(page.getByTestId('result-pipeline')).toContainText('Property sales')
  await expect(page.getByTestId('result-lead_sources')).toContainText('Skipped') // Starter: 2 of 3
  await page.getByRole('link', { name: 'Go to the dashboard' }).click()

  await expect(page.getByTestId('checklist-setup_pack')).toBeVisible()
  await expect(page.getByTestId('checklist-lead_source')).toContainText('99acres')
  await page.getByTestId('remove-sample-data').click()
  await expect(page.getByTestId('sample-data-card')).toHaveCount(0)

  // Hiding the checklist is remembered on the server.
  await page.getByTestId('hide-checklist').click()
  await page.evaluate(() => localStorage.clear())
  await page.reload()
  await expect(page.getByTestId('show-checklist')).toBeVisible()
})
