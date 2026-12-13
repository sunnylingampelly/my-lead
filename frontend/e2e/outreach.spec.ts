import { expect, test } from '@playwright/test'
import { createOrgAndApp, makePro, navTo, registerAndVerify, uniqueEmail, watchErrors } from './helpers'

/* Outreach (cold email) UI: mailbox presets, a sequence written with AI (simulated, free), adding prospects from the
 * results with an eligibility check, the outreach status on the results and the launch checks (compliance note).
 * No mailbox is connected here: "Test connection" would open a real SMTP/IMAP connection, which tests never do. */
test('outreach: sequence with AI draft, add prospects from results, launch needs a mailbox and the acknowledgement', async ({ page }) => {
  test.setTimeout(180_000)
  const email = uniqueEmail('outreach')
  await registerAndVerify(page, 'Olu Outreach', email)
  await createOrgAndApp(page, 'Chai Outbound', 'Chai Cold')
  makePro(email)
  await page.reload()
  const errors = watchErrors(page)

  await navTo(page, 'Prospect finder')
  await page.getByTestId('new-search').click()
  const dlg = page.getByRole('dialog')
  // Tap a business type and a city; the summary and the button follow.
  await expect(dlg.getByTestId('start-search')).toBeDisabled()
  await dlg.getByRole('button', { name: 'Dentists & clinics' }).click()
  await dlg.getByRole('group', { name: 'Country' }).getByRole('button', { name: 'India' }).click()
  await dlg.getByTestId('city-suggestions').getByRole('button', { name: 'Pune' }).click()
  await dlg.getByTestId('amount-10').click()
  await expect(dlg.getByTestId('search-summary')).toContainText('Pune, India')
  await dlg.getByRole('button', { name: 'More options' }).click()
  await dlg.getByLabel('Search name').fill('Pune dentists')
  await dlg.getByTestId('start-search').click()
  const rows = page.getByTestId('prospect-row')
  await expect(rows.first()).toBeVisible({ timeout: 30_000 })

  // Mailboxes: the connect choices; provider presets fill the servers and explain the app password.
  await page.getByTestId('mailboxes-tab').click()
  await expect(page).toHaveURL(/tab=mailboxes/)
  // Three ways to connect: Microsoft, Google (send-only, replies through Lead Orbit), or an app password. Sign-in is
  // not clicked: it would leave for Microsoft or Google. An option the server isn't set up for says so.
  await page.getByTestId('connect-mailbox').first().click()
  const chooser = page.getByTestId('connect-chooser')
  await expect(chooser.getByTestId('connect-microsoft')).toContainText('Sign in with Microsoft')
  await expect(chooser.getByTestId('connect-google')).toContainText('Sign in with Google')
  await expect(chooser.getByTestId('connect-google')).toContainText('Replies are tracked through Lead Orbit and forwarded to your Gmail')
  for (const id of ['connect-microsoft', 'connect-google']) {
    const opt = chooser.getByTestId(id)
    if (await opt.getByRole('button', { name: 'Sign in' }).isDisabled()) await expect(opt.getByTestId('connect-hint')).toContainText(/not set up/i)
  }
  await chooser.getByTestId('connect-password').getByRole('button', { name: 'Set up' }).click()
  const mb = page.getByRole('dialog')
  await expect(mb.getByTestId('preset-help')).toContainText(/app password/i)
  await mb.getByLabel('Provider').selectOption('zoho_in')
  await expect(mb).toContainText('smtppro.zoho.in')
  await mb.getByLabel('Provider').selectOption('custom')
  await expect(mb.getByLabel('SMTP server')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)

  // A sequence, drafted with AI.
  await page.getByTestId('sequences-tab').click()
  await page.getByTestId('new-sequence').first().click()
  await page.getByRole('dialog').getByLabel('Name').fill('Dentists in Pune')
  await page.getByTestId('create-sequence').click()
  await expect(page.getByRole('heading', { name: 'Dentists in Pune', level: 1 })).toBeVisible()
  await expect(page.getByTestId('sequence-stats')).toContainText('Emails sent')
  await page.getByTestId('ai-step-0').click()
  const ai = page.getByRole('dialog')
  await ai.getByLabel('What is the email about?').fill('Offer a free website audit to dental clinics')
  await ai.getByTestId('ai-draft-submit').click()
  await expect(page.locator('#step-0-subject')).not.toHaveValue('')
  await expect(page.locator('#step-0-body')).toContainText('{{first_name|there}}')
  await page.getByTestId('add-step').click()
  await page.locator('#step-1-body').fill('Just checking you saw my note, {{first_name|there}}.')
  await page.getByTestId('save-steps').click()
  await expect(page.getByText('Emails saved')).toBeVisible()
  await page.getByTestId('preview-sequence').click()
  await expect(page.getByTestId('rendered-steps')).toContainText('Unsubscribe')
  await page.keyboard.press('Escape')

  // Add companies from the results: a check first, then add.
  await page.getByRole('link', { name: 'Prospects' }).first().click()
  await expect(rows.first()).toBeVisible()
  await page.getByLabel('Select all on this page').check()
  await page.getByTestId('add-to-sequence').click()
  await page.getByTestId('check-add').click()
  await expect(page.getByTestId('add-check')).toContainText('can be added')
  const confirm = page.getByTestId('confirm-add')
  if (await confirm.isEnabled()) {
    await confirm.click()
    await expect(page.getByText(/added to Dentists in Pune/)).toBeVisible()
    await expect(page.getByTestId('outreach-status').first()).toContainText('Waiting for launch')
  } else {
    await page.keyboard.press('Escape')
  }

  // Launch: legal note and the acknowledgement; without a mailbox and a footer the launch is refused.
  await page.getByTestId('sequences-tab').click()
  await page.getByRole('link', { name: 'Dentists in Pune' }).click()
  await page.getByTestId('launch-sequence').click()
  const launch = page.getByRole('dialog')
  await expect(launch.getByTestId('legal-note')).toBeVisible()
  await expect(launch.getByTestId('confirm-launch')).toBeDisabled()
  await launch.getByTestId('ack').locator('input').check()
  await launch.getByTestId('confirm-launch').click()
  await expect(page.getByText('Choose at least one mailbox to send from')).toBeVisible()
  await expect(page.getByTestId('launch-sequence')).toBeVisible()
  expect(errors()).toEqual([])
})

test('outreach results: empty at first, then the numbers, steps, mailboxes and a sequence filter', async ({ page }) => {
  test.setTimeout(120_000)
  const email = uniqueEmail('results')
  await registerAndVerify(page, 'Rita Results', email)
  await createOrgAndApp(page, 'Result Co', 'Result Sales')
  makePro(email)
  await page.reload()
  const errors = watchErrors(page)

  await navTo(page, 'Prospect finder')
  await page.getByTestId('results-tab').click()
  await expect(page).toHaveURL(/tab=results/)
  await expect(page.getByText('No results yet')).toBeVisible()

  // A period with activity, played back from the network layer (sending needs a real mailbox).
  const totals = { sent: 120, contacted: 80, replied: 9, reply_rate: 0.1125, interested: 4, not_interested: 3, unsubscribe_requests: 1, other_replies: 1, out_of_office: 2, bounced: 2, bounce_rate: 0.0167, unsubscribed: 1, unsubscribe_rate: 0.0125 }
  const asked: string[] = []
  await page.route('**/outreach/results**', async (route) => {
    const url = new URL(route.request().url())
    asked.push(url.search)
    const one = url.searchParams.get('sequence_id')
    await route.fulfill({
      json: {
        days: Number(url.searchParams.get('days')), from: '2026-11-09', to: '2026-12-08', timezone: 'Asia/Kolkata',
        sequence: one ? { id: one, name: 'Pune dentists' } : null,
        totals, previous: { ...totals, sent: 100, reply_rate: 0.08 },
        daily: Array.from({ length: 30 }, (_, i) => ({ date: new Date(Date.UTC(2026, 10, 9 + i)).toISOString().slice(0, 10), sent: i % 7 === 5 ? 0 : 5, replies: i % 9 === 0 ? 1 : 0 })),
        steps: [
          { step: 1, subject: 'Quick question, {{company}}', sent: 80, replied: 3, bounced: 2, reply_rate: 0.0375 },
          { step: 2, subject: null, sent: 40, replied: 6, bounced: 0, reply_rate: 0.15 },
        ],
        best_step: 2,
        sequences: [{ id: 'seq1', name: 'Pune dentists', status: 'active', steps: 2, ...totals }],
        mailboxes: [{ id: 'mb1', email: 'sales@acme.example', auth_type: 'google', status: 'active', daily_cap: 30, sent: 120, bounced: 2, bounce_rate: 0.0167, replied: 9, health: 'good' }],
        recent_replies: [{ id: 'r1', received_at: new Date().toISOString(), classification: 'interested', subject: 'Re: Quick question', thread_id: null, name: 'Asha Rao', company: 'Smile Dental', sequence: 'Pune dentists' }],
        opens_tracked: false,
      },
    })
  })
  await page.reload()
  await page.getByTestId('results-tab').click()
  const kpis = page.getByTestId('results-kpis')
  await expect(kpis).toContainText('120')
  await expect(kpis).toContainText('11%')
  await expect(kpis).toContainText('3.3 pts')
  await expect(page.getByTestId('results-step')).toHaveCount(2)
  await expect(page.getByTestId('results-step').nth(1)).toContainText('Best')
  await expect(page.getByTestId('results-mailboxes')).toContainText('Healthy')
  await expect(page.getByTestId('results-recent')).toContainText('Smile Dental')
  await expect(page.getByTestId('results-mix')).toContainText('2 out-of-office auto-replies are not counted')

  // Table view of the chart, then a period and a sequence.
  await page.getByTestId('results-daily').getByRole('button', { name: 'View as table' }).click()
  await expect(page.getByTestId('results-daily').locator('tbody tr')).toHaveCount(30)
  await page.getByRole('group', { name: 'Period' }).getByRole('button', { name: '90 days' }).click()
  await expect.poll(() => asked.some((s) => s.includes('days=90'))).toBe(true)
  await page.getByTestId('results-sequence').getByRole('button', { name: 'Pune dentists' }).click()
  await expect.poll(() => asked.some((s) => s.includes('sequence_id=seq1'))).toBe(true)
  await expect(page.getByTestId('results-sequences')).toHaveCount(0)
  expect(errors()).toEqual([])
})
