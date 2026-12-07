import { expect, type Page, test } from '@playwright/test'
import { createOrgAndApp, navTo, registerAndVerify, uniqueEmail } from './helpers'

const shot = async (page: Page, name: string) => {
  if (!process.env.SHOTS) return
  await page.waitForTimeout(600) // let panels finish sliding in
  await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` })
}

test('prospects: a search finds and researches companies, verify an email, add one to the CRM, exclude another', async ({ page }) => {
  test.setTimeout(150_000)
  await registerAndVerify(page, 'Pia Prospector', uniqueEmail('prospect'))
  await createOrgAndApp(page, 'Chai Growth', 'Chai Sales')

  await navTo(page, 'Prospects')
  await expect(page.getByRole('heading', { name: 'Prospects', level: 1 })).toBeVisible()
  await expect(page.getByTestId('prospects-simulated')).toBeVisible()

  // A search: what they do, where, and who to reach.
  await page.getByTestId('new-search').click()
  const dlg = page.getByRole('dialog')
  await dlg.getByLabel('Search name').fill('Pune dentists')
  await dlg.getByLabel('What do they do?').fill('dentist')
  await dlg.getByLabel('City 1').fill('Pune')
  await dlg.getByLabel('Country 1').selectOption('IN')
  await dlg.getByLabel('Companies per run').selectOption('10')
  await expect(dlg.getByTestId('search-estimate')).toContainText('nothing is charged')
  await dlg.getByTestId('start-search').click()

  // Companies appear, researched and scored, best fit first.
  const rows = page.getByTestId('prospect-row')
  await expect(rows.first()).toBeVisible({ timeout: 30_000 })
  await expect(rows).toHaveCount(8)
  await expect(page.getByTestId('prospect-kpis')).toContainText('Business emails')
  await expect(page.getByTestId('export-csv')).toBeVisible()
  await expect(page.getByTestId('export-xlsx')).toBeVisible()
  await shot(page, 'p1-companies')

  // Open the top company: decision makers with emails, website signals with sources.
  await rows.first().click()
  const detail = page.getByTestId('prospect-detail')
  await expect(detail.getByTestId('prospect-person').first()).toBeVisible()
  await expect(detail.getByTestId('prospect-signal').first()).toBeVisible()
  await expect(detail.getByTestId('prospect-person').first()).toContainText('@')
  await expect(detail.getByTestId('score-breakdown')).toContainText('Business email')
  await expect(detail.getByTestId('attribution')).toContainText('Sample data')
  const verify = detail.getByTestId('verify')
  if (await verify.count()) {
    await verify.first().click()
    await expect(page.getByText('Email checked')).toBeVisible()
  }
  await shot(page, 'p2-detail')
  await page.getByTestId('promote').click()
  await expect(page.getByText(/added to the CRM/)).toBeVisible()
  await expect(page.getByRole('link', { name: 'Open in CRM' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('prospect-detail')).toBeHidden()
  // The closing panel (and its backdrop) catches clicks until it is fully removed.
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(rows.first()).toContainText('In CRM')

  // Another company goes on the do-not-contact list and disappears from the list.
  await rows.nth(1).click()
  await expect(page.getByTestId('prospect-detail')).toBeVisible()
  await page.getByTestId('exclude').click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Do not contact' }).click()
  await expect(page.getByText('Added to do not contact')).toBeVisible()
  await expect(page.getByTestId('prospect-detail')).toBeHidden()
  await expect(rows).toHaveCount(7)
  await page.getByRole('tab', { name: 'Do not contact' }).click()
  await expect(page.getByTestId('exclusion-row')).toHaveCount(1)

  // The search card shows its last run.
  await page.getByRole('tab', { name: 'Searches' }).click()
  await expect(page.getByTestId('search-card')).toContainText('Pune dentists')
  await expect(page.getByTestId('search-run')).toContainText('simulated')
  await shot(page, 'p3-searches')
})
