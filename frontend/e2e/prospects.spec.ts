import { expect, type Page, test } from '@playwright/test'
import { createOrgAndApp, makePro, navTo, registerAndVerify, uniqueEmail } from './helpers'

const shot = async (page: Page, name: string) => {
  if (!process.env.SHOTS) return
  await page.waitForTimeout(600) // let panels finish sliding in
  await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` })
}

test('prospects: a search finds and researches companies, verify an email, add one to the CRM, exclude another', async ({ page }) => {
  test.setTimeout(150_000)
  const email = uniqueEmail('prospect')
  await registerAndVerify(page, 'Pia Prospector', email)
  await createOrgAndApp(page, 'Chai Growth', 'Chai Sales')
  makePro(email) // the Prospect finder is a Pro feature
  await page.reload()

  await navTo(page, 'Prospect finder')
  await expect(page.getByRole('heading', { name: 'Prospects', level: 1 })).toBeVisible()
  await expect(page.getByTestId('prospects-simulated')).toBeVisible()

  // A search: what they do, where, and who to reach.
  await page.getByTestId('new-search').click()
  const dlg = page.getByRole('dialog')
  // Tap a business type and a city; the summary and the button follow.
  await expect(dlg.getByTestId('start-search')).toBeDisabled()
  await dlg.getByLabel('What do they do?').fill('dentist')
  await dlg.getByLabel('What do they do?').press('Enter')
  await dlg.getByRole('group', { name: 'Country' }).getByRole('button', { name: 'India' }).click()
  await dlg.getByTestId('city-suggestions').getByRole('button', { name: 'Pune' }).click()
  await dlg.getByTestId('amount-10').click()
  await expect(dlg.getByTestId('search-summary')).toContainText('Pune, India')
  await dlg.getByRole('button', { name: 'More options' }).click()
  await dlg.getByLabel('Search name').fill('Pune dentists')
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

test('prospects: the live progress panel shows each stage of a search', async ({ page }) => {
  test.setTimeout(90_000)
  const email = uniqueEmail('progress')
  await registerAndVerify(page, 'Rhea Runner', email)
  await createOrgAndApp(page, 'Radar Co', 'Radar Sales')
  makePro(email)
  await page.reload()

  // The backend's run is instant in development, so the run's state is played back from the network layer.
  const started = new Date(Date.now() - 25_000).toISOString()
  let state: 'running' | 'researching' | 'done' = 'running'
  const search = () => ({
    id: 's1', name: 'Pune dentists', status: 'active', source: 'auto', max_per_run: 25, schedule: 'manual', auto_verify: true,
    criteria: { keywords: ['dentist'], locations: [{ city: 'Pune', country: 'IN' }], titles: [], hiring: [] },
    companies_found: state === 'running' ? 0 : 20, last_run_at: started, next_run_at: null, created_at: started,
    last_run: {
      status: state === 'running' ? 'running' : 'done', source: 'auto', simulated: false, found: 23,
      new_companies: state === 'running' ? 0 : 20, error: null, stats: null, started_at: started,
      finished_at: state === 'running' ? null : new Date().toISOString(),
    },
  })
  await page.route('**/prospects/searches', (r) => (r.request().method() === 'GET' ? r.fulfill({ json: [search()] }) : r.continue()))
  await page.route('**/prospects/meta', async (r) => {
    const real = await (await r.fetch()).json()
    real.live = true
    real.counts = { ...real.counts, companies: state === 'running' ? 0 : 20, queued: state === 'researching' ? 8 : 0, researched: state === 'researching' ? 12 : 20 }
    await r.fulfill({ json: real })
  })

  await navTo(page, 'Prospect finder')
  const panel = page.getByTestId('search-progress')
  await expect(panel).toHaveAttribute('data-phase', 'discovering')
  await expect(panel).toContainText('Searching for dentist in Pune')
  await expect(panel.locator('[data-state="current"]')).toContainText('Search open business data')
  await shot(page, 'progress-1-discovering')

  state = 'researching'
  await page.reload()
  await expect(panel).toHaveAttribute('data-phase', 'researching')
  await expect(panel).toContainText('12 of 20 websites read')
  await expect(panel.locator('[data-state="current"]')).toContainText('Read company websites')
  await shot(page, 'progress-2-researching')

  state = 'done'
  await page.reload()
  await expect(panel).toHaveAttribute('data-phase', 'done')
  await expect(panel).toContainText('Search finished: 20 new companies')
  await shot(page, 'progress-3-done')
  await panel.getByRole('button', { name: 'Dismiss' }).first().click()
  await expect(panel).toHaveCount(0)
})

test('prospects: describe the search in your own words and the form fills in', async ({ page }) => {
  test.setTimeout(90_000)
  const email = uniqueEmail('prompt')
  await registerAndVerify(page, 'Priya Prompt', email)
  await createOrgAndApp(page, 'Prompt Co', 'Prompt Sales')
  makePro(email)
  await page.reload()

  await navTo(page, 'Prospect finder')
  await page.getByTestId('new-search').click()
  const dlg = page.getByRole('dialog')
  await dlg.getByLabel("Describe who you're looking for").fill('Dentists and clinics in Pune and Mumbai, reach the owner, 25 companies')
  await dlg.getByTestId('fill-from-prompt').click()
  await expect(dlg.getByTestId('prompt-result')).toContainText('Filled in for free')
  const summary = dlg.getByTestId('search-summary')
  await expect(summary).toContainText('Dentist and Clinic')
  await expect(summary).toContainText('Pune and Mumbai (India)')
  await expect(summary).toContainText('Reach the Owner')
  await expect(summary).toContainText('Up to 25 companies')
  await expect(dlg.getByRole('button', { name: 'Dentists & clinics' })).toHaveAttribute('aria-pressed', 'true')

  // Something it can't place: it says what's missing instead of guessing.
  await dlg.getByLabel("Describe who you're looking for").fill('bakeries')
  await dlg.getByLabel("Describe who you're looking for").press('Enter')
  await expect(dlg.getByTestId('prompt-result')).toContainText("couldn't find a city")
  await dlg.getByTestId('start-search').click()
  await expect(page.getByTestId('prospect-row').first()).toBeVisible({ timeout: 30_000 })
})
