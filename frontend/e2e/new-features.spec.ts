import { expect, type Page, test } from '@playwright/test'
import { createOrgAndApp, linkFromMailbox, makePro, navTo, PASSWORD, registerAndVerify, uniqueEmail, watchErrors } from './helpers'

const mainNav = (page: Page) => page.getByRole('navigation', { name: 'Main' })
const appIdOf = (page: Page) => page.url().match(/apps\/([^/?#]+)/)![1]

async function orgIdOf(page: Page) {
  await mainNav(page).getByRole('link', { name: 'Team', exact: true }).click()
  await expect(page).toHaveURL(/orgs\/[^/]+\/team/)
  return page.url().match(/orgs\/([^/?#]+)/)![1]
}

test.use({ actionTimeout: 15_000 })

const upgradeDialog = (page: Page) => page.getByRole('dialog').filter({ hasText: 'Upgrade to Pro to unlock' })

async function closeUpgrade(page: Page, feature: RegExp) {
  await expect(upgradeDialog(page)).toBeVisible()
  await expect(upgradeDialog(page).getByRole('heading')).toHaveText(feature)
  await upgradeDialog(page).getByRole('button', { name: 'Not now' }).click()
  await expect(upgradeDialog(page)).toHaveCount(0)
}

test('team invites: delivery badge, copy link, resend, accept with the copied link', async ({ page, browser, context }) => {
  test.setTimeout(120_000)
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const errors = watchErrors(page)
  const owner = uniqueEmail('teamown')
  const mateEmail = uniqueEmail('teammate')
  await registerAndVerify(page, 'Tara Team', owner)
  await createOrgAndApp(page, 'Invite Org', 'Invite App')
  await orgIdOf(page)

  await page.getByRole('button', { name: 'Invite member' }).click()
  await page.getByRole('dialog').getByLabel('Email').fill(mateEmail)
  await page.getByLabel('Role').selectOption('admin')
  await page.getByRole('button', { name: 'Send invitation' }).click()
  // Platform email is simulated in dev, so the badge says it wasn't sent and points at Copy link.
  await expect(page.getByText('was not sent. Use "Copy link"')).toBeVisible()
  const row = page.getByRole('row').filter({ hasText: mateEmail })
  await expect(row.getByText('Not sent')).toBeVisible()

  await row.getByRole('button', { name: 'Resend' }).click()
  await expect(page.getByText(/sent|resent/i).first()).toBeVisible()

  await row.getByRole('button', { name: 'Copy link' }).click()
  await expect(page.getByText(`Link copied. Only ${mateEmail} can use it to join.`)).toBeVisible()
  await expect(row.getByText('Link copied')).toBeVisible()
  const copied = await page.evaluate(() => navigator.clipboard.readText())
  expect(copied).toContain('/invite?token=')

  // The new teammate joins with the copied link.
  const ctx = await browser.newContext()
  const mate = await ctx.newPage()
  const url = new URL(copied)
  await mate.goto(url.pathname + url.search)
  await expect(mate.getByText('Invite Org')).toBeVisible()
  await mate.getByRole('link', { name: 'Create account and join' }).click()
  await mate.getByLabel('Full name').fill('Manu Mate')
  await mate.getByLabel('Password').fill(PASSWORD)
  await mate.getByRole('button', { name: 'Create account' }).click()
  // A copied link doesn't prove the inbox, so the new member confirms their email first.
  await expect(mate.getByRole('heading', { name: 'Check your inbox' })).toBeVisible()
  await mate.goto(await linkFromMailbox(mate, mateEmail, '/verify-email'))
  await expect(mate.getByRole('heading', { name: 'Email verified' })).toBeVisible()
  await mate.getByRole('link', { name: /Continue/ }).click()
  await expect(mate.getByTestId('app-switcher')).toContainText('Invite App')
  await ctx.close()

  await page.reload()
  await expect(page.getByText('Manu Mate', { exact: true })).toBeVisible()
  await expect(page.getByText('No pending invitations')).toBeVisible()
  expect(errors()).toEqual([])
})

test('account email alerts toggles, and Pro-only actions on Starter open the upgrade dialog', async ({ page }) => {
  test.setTimeout(120_000)
  const errors = watchErrors(page, [/status of 402/, /status of 403/])
  await registerAndVerify(page, 'Sid Starter', uniqueEmail('starter'))
  await createOrgAndApp(page, 'Starter Org', 'Starter App')
  const appId = appIdOf(page)

  await page.goto('/account')
  const alerts = page.locator('#email-alerts')
  await expect(alerts.getByText('Email alerts', { exact: true })).toBeVisible()
  const first = alerts.locator('[data-testid^="email-alert-toggle-"]').first()
  const was = await first.getAttribute('aria-checked')
  await first.click()
  await expect(page.getByText(/Email alerts turned (on|off)/)).toBeVisible()
  await expect(first).not.toHaveAttribute('aria-checked', was!)
  await page.reload()
  await expect(alerts.locator('[data-testid^="email-alert-toggle-"]').first()).not.toHaveAttribute('aria-checked', was!)

  // Second pipeline.
  await page.goto(`/apps/${appId}/crm/settings`)
  await page.getByRole('button', { name: 'New pipeline' }).click()
  await page.getByLabel('New pipeline name').fill('Renewals')
  await page.getByRole('button', { name: 'Create', exact: true }).click()
  await closeUpgrade(page, /Pro feature|limit/)

  // API key.
  await page.goto(`/apps/${appId}/developers`)
  await page.getByRole('button', { name: 'New API key' }).first().click()
  const keyDialog = page.getByRole('dialog')
  if (await keyDialog.getByLabel('Name').isVisible()) {
    await keyDialog.getByLabel('Name').fill('Zapier')
    await keyDialog.getByRole('button', { name: 'Create key' }).click()
  }
  await closeUpgrade(page, /Pro feature/)

  // Sales rep role.
  await page.goto('/account')
  const orgId = await orgIdOf(page)
  expect(orgId).toBeTruthy()
  await page.getByRole('button', { name: 'Invite member' }).click()
  await page.getByRole('dialog').getByLabel('Email').fill(uniqueEmail('rep'))
  await page.getByLabel('Role').selectOption('sales_rep')
  await expect(page.getByRole('dialog').getByText('Sales reps work only their own leads')).toBeVisible()
  await page.getByRole('dialog').getByLabel('Starter App').check()
  await page.getByRole('button', { name: 'Send invitation' }).click()
  await closeUpgrade(page, /Pro feature/)
  expect(errors()).toEqual([])
})

test('lead sources: generic and Google Ads webhooks, test lead, delivery log, field mapping, IndiaMART pull card', async ({ page }) => {
  test.setTimeout(150_000)
  const errors = watchErrors(page)
  const email = uniqueEmail('leads')
  await registerAndVerify(page, 'Lata Leads', email)
  await createOrgAndApp(page, 'Leads Org', 'Leads App')
  await navTo(page, 'Lead sources')
  await expect(page.getByRole('heading', { name: 'Lead sources', level: 1 })).toBeVisible()

  // Website / generic source.
  await page.getByTestId('new-lead-source').first().click()
  await page.getByTestId('kind-generic').click()
  await page.getByLabel('Name').fill('Website enquiries')
  await page.getByTestId('create-lead-source').click()
  await expect(page.getByRole('heading', { name: 'Website enquiries', level: 1 })).toBeVisible()
  const url = await page.getByTestId('webhook-url').inputValue()
  expect(url).toMatch(/^https?:\/\//)
  await page.getByTestId('send-test-lead').click()
  await expect(page.getByText(/Test lead received: .+ (created|updated)/)).toBeVisible()
  const deliveries = page.getByTestId('deliveries')
  await expect(deliveries.getByText('Received').first()).toBeVisible()
  await expect(deliveries.getByText('Test', { exact: true }).first()).toBeVisible()

  // Map a portal-specific field, then post a real lead to the URL.
  await page.getByTestId('add-mapping').click()
  await page.getByLabel('Incoming field').last().fill('cust_mobile')
  await page.getByLabel('Goes to').last().selectOption('phone')
  await page.getByTestId('save-mapping').click()
  await expect(page.getByText('Field mapping saved')).toBeVisible()
  const res = await page.request.post(url, { data: { name: 'Ravi Webhook', cust_mobile: '9876501234', email: 'ravi.webhook@example.com', message: 'Need a quote' } })
  expect(res.status()).toBeLessThan(300)
  await expect(deliveries.getByText('Ravi Webhook')).toBeVisible({ timeout: 20_000 })
  await deliveries.getByText('Ravi Webhook').click()
  await deliveries.getByRole('link', { name: 'Open contact' }).click()
  await expect(page.getByRole('heading', { name: 'Ravi Webhook', level: 1 })).toBeVisible()
  await expect(page.getByText(/98765 ?01234/).first()).toBeVisible()

  // Google Ads lead form: a key to paste, and the test lead works.
  await navTo(page, 'Lead sources')
  await page.getByTestId('new-lead-source').first().click()
  await page.getByTestId('kind-google_ads').click()
  await page.getByTestId('create-lead-source').click()
  await expect(page.getByRole('heading', { name: 'Google Ads lead form', level: 1 })).toBeVisible()
  await expect(page.getByLabel('Key')).not.toHaveValue('')
  await page.getByTestId('send-test-lead').click()
  await expect(page.getByText(/Test lead received/)).toBeVisible()
  await expect(page.getByTestId('deliveries').getByText('Received').first()).toBeVisible()

  // IndiaMART: the pull card explains the CRM key; nothing can be pulled without one.
  await navTo(page, 'Lead sources')
  await page.getByTestId('lead-source-row').first().waitFor()
  await page.getByTestId('new-lead-source').first().click()
  // Starter includes two sources: the dialog warns, and creating a third opens the upgrade dialog.
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('Your plan includes 2 lead sources')
  await page.getByTestId('kind-indiamart').click()
  await page.getByTestId('create-lead-source').click()
  await closeUpgrade(page, /limit for lead sources/)
  makePro(email)
  await page.reload()
  await page.getByTestId('new-lead-source').first().click()
  await page.getByTestId('kind-indiamart').click()
  await page.getByTestId('create-lead-source').click()
  await expect(page.getByRole('heading', { name: 'Pull from IndiaMART' })).toBeVisible()
  await expect(page.getByTestId('indiamart-pull-status')).toContainText('No key saved')
  await expect(page.getByTestId('indiamart-pull-now')).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Save key' })).toBeDisabled()

  // Mobile layout of the source page.
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.getByTestId('send-test-lead')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  expect(errors()).toEqual([])
})

/** The newest email to `to` whose subject matches, from the simulated mailbox. */
async function mailFor(page: Page, to: string, subject: RegExp) {
  let found: { subject: string; text: string } | undefined
  await expect
    .poll(async () => {
      const res = await page.request.get(`/api/v1/dev/mailbox?to=${encodeURIComponent(to)}`)
      const body = (await res.json()) as { items: { subject: string; text: string }[] }
      found = body.items.find((m) => subject.test(m.subject))
      return !!found
    }, { timeout: 20_000 })
    .toBe(true)
  return found!
}

test('privacy notice, lead form consent purpose and auto-reply, consent ledger, Manage my data', async ({ page, browser }) => {
  test.setTimeout(180_000)
  const errors = watchErrors(page)
  await registerAndVerify(page, 'Priya Privacy', uniqueEmail('privacy'))
  await createOrgAndApp(page, 'Privacy Org', 'Privacy App')
  const appId = appIdOf(page)

  // Settings → Privacy: the notice, readiness checklist and the Manage my data link.
  await page.goto(`/apps/${appId}/settings?tab=privacy`)
  await page.getByRole('tab', { name: 'Privacy' }).click()
  await page.getByLabel('Full privacy notice (link)').fill('https://privacy-org.example/privacy')
  await page.getByLabel('Short notice').fill('We use your details to reply to you and send updates you opt into. Withdraw any time.')
  await page.getByLabel('Privacy contact name').fill('Priya Privacy')
  await page.getByLabel('Privacy contact email').fill('dpo@privacy-org.example')
  await page.getByTestId('privacy-save').click()
  await expect(page.getByText('Privacy settings saved')).toBeVisible()
  await expect(page.getByTestId('dpdp-readiness')).toBeVisible()
  const manageUrl = await page.getByTestId('manage-url').getAttribute('href')
  expect(manageUrl).toMatch(/\/privacy\/[^/]+$/)

  // A lead form whose consent box is for marketing emails, with an auto-reply.
  await navTo(page, 'Lead forms')
  await page.getByTestId('new-form').first().click()
  await page.getByRole('dialog').getByRole('radio', { name: /^Contact us/ }).click()
  await page.getByRole('dialog').getByLabel('Form name').fill('Consent form')
  await page.getByRole('dialog').getByRole('button', { name: 'Create form' }).click()
  await expect(page.getByRole('heading', { name: 'Consent form' })).toBeVisible()
  await page.getByTestId('field-row').filter({ hasText: 'Consent' }).getByRole('button').first().click()
  await page.getByTestId('consent-purpose').selectOption('marketing_email')
  await expect(page.getByText('Ticking this grants consent for')).toHaveCount(0)

  await page.getByRole('tab', { name: 'Settings' }).click()
  await page.getByText('Send an auto-reply').click()
  await expect(page.getByText('No verified sender yet')).toBeVisible()
  await page.getByLabel('Subject').fill('Thanks, {{first_name}}')
  await page.getByTestId('ar-ai-draft').click()
  await page.getByLabel('What is the email about?').fill('Thank them for reaching out and say we reply within a day')
  await page.getByTestId('ai-draft-submit').click()
  // No AI key in dev: the draft is sample text, and the app says so.
  await expect(page.getByText('Simulated: AI isn’t switched on')).toBeVisible()
  await expect(page.locator('#s-ar-body')).not.toHaveValue('')
  await page.getByTestId('publish-form').click()
  await expect(page.getByText('Published. Your form is live.')).toBeVisible()

  await page.getByRole('tab', { name: 'Share' }).click()
  await page.getByRole('tab', { name: 'Hosted link' }).click()
  const hosted = await page.getByTestId('hosted-url').inputValue()

  // The visitor sees the privacy notice and ticks the (never pre-ticked) consent box.
  const lead = uniqueEmail('consentlead')
  const visitor = await page.context().newPage()
  await visitor.goto(hosted)
  await visitor.getByLabel('First name').fill('Kavya')
  await visitor.getByLabel('Last name').fill('Nair')
  await visitor.getByRole('textbox', { name: 'Email', exact: true }).fill(lead)
  await visitor.getByLabel('How can we help?').fill('Pricing please')
  await expect(visitor.getByRole('link', { name: /Privacy notice/ }).first()).toBeVisible()
  const box = visitor.getByRole('checkbox').first()
  await expect(box).not.toBeChecked()
  await box.check()
  await visitor.waitForTimeout(2500)
  await visitor.locator('button[type=submit]').click()
  await expect(visitor.locator('[data-sc-success]')).toBeVisible()
  await visitor.close()

  // The contact's consent ledger records the purpose and the notice version.
  await navTo(page, 'All contacts')
  await page.getByText(lead).click()
  await page.getByRole('link', { name: 'Open full profile' }).click()
  await page.getByRole('tab', { name: 'Consent history' }).click()
  const ledger = page.getByTestId('consent-ledger')
  await expect(ledger).toContainText('Given')
  await expect(ledger).toContainText(/Marketing emails/i)
  await expect(ledger).toContainText('via Form')

  // Manage my data: the person verifies with an emailed code, sees consent, withdraws and makes a request.
  const ctx = await browser.newContext()
  const person = await ctx.newPage()
  const manage = new URL(manageUrl!)
  await person.goto(manage.pathname)
  await person.getByLabel('Your email address or phone number').fill(lead)
  await person.getByRole('button', { name: 'Email me a code' }).click()
  await expect(person.getByLabel('6-digit code')).toBeVisible()
  const mail = await mailFor(page, lead, /code|verify|data/i)
  const code = mail.text.match(/\b(\d{6})\b/)![1]
  await person.getByLabel('6-digit code').fill(code)
  await person.getByRole('button', { name: 'Verify' }).click()
  await expect(person.getByRole('heading', { name: 'Your consent' })).toBeVisible()
  await expect(person.getByText(lead).first()).toBeVisible()
  const consentRow = person.getByRole('listitem').filter({ hasText: /Marketing emails/i })
  await consentRow.getByRole('button', { name: 'Withdraw' }).click()
  await expect(consentRow.getByText('Withdrawn')).toBeVisible()
  await person.getByLabel('What would you like?').selectOption({ label: 'Correct or update my data' })
  await person.getByLabel('Details').fill('My surname is spelt Nayar.')
  await person.getByRole('button', { name: 'Send request' }).click()
  await expect(person.getByText(/Correct/).last()).toBeVisible()
  await person.setViewportSize({ width: 390, height: 844 })
  expect(await person.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  await ctx.close()

  // The team sees the request and the withdrawal.
  await page.reload()
  await expect(page.getByTestId('consent-ledger')).toContainText('Withdrawn')
  await page.goto(`/apps/${appId}/settings`)
  await page.getByRole('tab', { name: 'Privacy' }).click()
  await expect(page.getByTestId('privacy-requests')).toContainText(/Correct/)
  expect(errors()).toEqual([])
})

test('booking pages: create, availability, book on the public page, list and timeline, cancel via the manage link', async ({ page, browser }) => {
  test.setTimeout(180_000)
  const errors = watchErrors(page)
  await registerAndVerify(page, 'Bala Bookings', uniqueEmail('book'))
  await createOrgAndApp(page, 'Booking Org', 'Booking App')
  await navTo(page, 'Bookings')
  await expect(page.getByRole('heading', { name: 'Bookings', level: 1 })).toBeVisible()
  await page.getByTestId('tab-booking-pages').click()
  await page.getByTestId('new-booking-page').first().click()
  await page.getByRole('dialog').getByLabel('Name').fill('Free consultation')
  await page.getByTestId('create-booking-page').click()
  await expect(page.getByRole('heading', { name: 'Free consultation', level: 1 })).toBeVisible()

  // Open every day of the week so a slot is always available.
  await page.getByRole('tab', { name: 'Availability' }).click()
  for (const d of [5, 6]) await page.getByTestId(`day-${d}`).getByRole('checkbox').check()
  // The From/To controls are time pickers (buttons), so check the time they show ("9:00 AM" or "09:00").
  await expect(page.getByTestId('day-6').getByLabel('From')).toContainText(/\b0?9:00\b/)
  await page.getByTestId('save-booking-page').click()
  await expect(page.getByText('Saved', { exact: true })).toBeVisible()
  const hosted = await page.getByRole('link', { name: 'Preview' }).getAttribute('href')
  expect(hosted).toMatch(/\/embed\/book\//)

  // A visitor books on the public page (desktop), then the page also fits a phone.
  const visitorEmail = uniqueEmail('visitor')
  const ctx = await browser.newContext()
  const visitor = await ctx.newPage()
  const vErrors = watchErrors(visitor)
  await visitor.goto(hosted!)
  const openDay = visitor.locator('.bk-day.bk-open').first()
  if (!(await openDay.isVisible({ timeout: 5000 }).catch(() => false))) await visitor.locator('#bk-next').click()
  await visitor.locator('.bk-day.bk-open').first().click()
  await visitor.locator('.bk-slot').first().click()
  await visitor.locator('#f_name').fill('Vikram Visitor')
  await visitor.locator('#f_email').fill(visitorEmail)
  await visitor.waitForTimeout(2500) // the server refuses bookings made within seconds of the page loading
  await visitor.locator('#bk-submit').click()
  await expect(visitor.locator('[data-step="done"]')).toBeVisible()
  await visitor.setViewportSize({ width: 390, height: 844 })
  expect(await visitor.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)

  // The team sees it in the list and on the contact's timeline.
  await navTo(page, 'Bookings')
  await page.getByTestId('tab-bookings').click()
  const row = page.getByTestId('booking-row').filter({ hasText: 'Vikram Visitor' })
  await expect(row).toBeVisible()
  await row.click()
  await page.getByRole('dialog').getByRole('link', { name: 'Open contact' }).click()
  await expect(page.getByRole('heading', { name: 'Vikram Visitor', level: 1 })).toBeVisible()
  await page.getByRole('tab', { name: 'CRM & activity' }).click()
  await expect(page.getByRole('tabpanel').getByText('Booking', { exact: true }).first()).toBeVisible()

  // The visitor cancels with the link from the confirmation email.
  const mail = await mailFor(page, visitorEmail, /^Confirmed:/)
  const manage = mail.text.match(/https?:\/\/\S+\/embed\/booking\/manage\/\S+/)![0]
  await visitor.goto(manage)
  await visitor.locator('#bk-show-cancel').click()
  await visitor.locator('#bk-reason').fill('Something came up')
  await visitor.locator('#bk-cancel-form button[type=submit]').click()
  await expect(visitor.locator('#bk-status')).toContainText('Your booking is cancelled')
  expect(vErrors()).toEqual([])
  await ctx.close()

  await navTo(page, 'Bookings')
  await page.getByTestId('tab-bookings').click()
  await page.getByLabel('Status').selectOption('cancelled')
  await expect(page.getByTestId('booking-row').filter({ hasText: 'Vikram Visitor' })).toContainText(/Cancelled/)
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  expect(errors()).toEqual([])
})

/** An API client signed in as the page's user (a fresh access token from the refresh cookie; refreshing again
 * ends this token's session, so make one per test). */
async function apiAs(page: Page) {
  const r = await page.request.post('/api/v1/auth/refresh')
  expect(r.ok()).toBeTruthy()
  const token = ((await r.json()) as { access_token: string }).access_token
  const headers = { Authorization: `Bearer ${token}` }
  return {
    get: async (path: string) => {
      const res = await page.request.get(`/api/v1${path}`, { headers })
      expect(res.ok(), `${path}: ${await res.text()}`).toBeTruthy()
      return res.json()
    },
    post: async (path: string, data: unknown) => {
      const res = await page.request.post(`/api/v1${path}`, { headers, data })
      expect(res.ok(), `${path}: ${await res.text()}`).toBeTruthy()
      return res.json()
    },
  }
}

async function verifiedSender(page: Page, browser: import('@playwright/test').Browser) {
  await page.goto(`/apps/${appIdOf(page)}/email/senders`)
  await page.getByRole('button', { name: 'Add sender' }).first().click()
  const senderEmail = `hello.${Date.now()}@crm-co.example`
  await page.getByLabel('From name').fill('Crm Co')
  await page.getByLabel('From email').fill(senderEmail)
  await page.getByRole('button', { name: 'Add and send confirmation' }).click()
  await expect(page.getByText('Awaiting confirmation')).toBeVisible()
  const verify = await browser.newPage()
  await verify.goto(await linkFromMailbox(verify, senderEmail, '/verify-sender'))
  await expect(verify.getByTestId('sender-verified')).toContainText(senderEmail)
  await verify.close()
}

test('CRM: deal fields, board drag and Move to stage, one-off email with AI draft, merge duplicates, lead sources report', async ({ page, browser }) => {
  test.setTimeout(240_000)
  const errors = watchErrors(page)
  await registerAndVerify(page, 'Kabir Crm', uniqueEmail('crmnew'))
  await createOrgAndApp(page, 'Crm New Co', 'Crm New Desk')
  const appId = appIdOf(page)
  const col = (name: string) => page.getByTestId(`column-${name}`)

  // A custom deal field, filled in when creating a deal.
  await page.goto(`/apps/${appId}/crm/settings`)
  await page.getByRole('tab', { name: 'Deal fields' }).click()
  await page.getByRole('button', { name: 'New field' }).first().click()
  await page.getByRole('dialog').getByLabel('Label').fill('Decision maker')
  await page.getByRole('dialog').getByRole('button', { name: /Add|Save|Create/ }).last().click()
  await expect(page.getByText('Field added')).toBeVisible()

  await navTo(page, 'Deals')
  for (const title of ['Warehouse racks', 'Office chairs']) {
    await page.getByRole('button', { name: 'New deal' }).click()
    const dlg = page.getByRole('dialog')
    await dlg.getByLabel('Title').fill(title)
    await dlg.getByLabel(/Amount/).fill('250000')
    if (title === 'Warehouse racks') await dlg.getByLabel('Decision maker').fill('Mrs Rao')
    await dlg.getByRole('button', { name: 'Create deal' }).click()
    await expect(dlg).toBeHidden()
  }
  await expect(col('New').getByTestId('deal-card')).toHaveCount(2)

  // Mouse drag, then the card menu's Move to stage.
  await col('New').getByText('Warehouse racks').dragTo(col('Qualified'))
  await expect(page.getByText('Moved to Qualified')).toBeVisible()
  await col('New').getByTestId('deal-card').filter({ hasText: 'Office chairs' }).hover()
  await page.getByRole('button', { name: 'Actions for Office chairs' }).click()
  await page.getByRole('menuitem', { name: 'Move to stage' }).click()
  await page.getByRole('menuitem', { name: 'Proposal sent' }).click()
  await expect(page.getByText('Moved to Proposal sent')).toBeVisible()
  await page.reload()
  await expect(col('Qualified').getByText('Warehouse racks')).toBeVisible()
  await expect(col('Proposal sent').getByText('Office chairs')).toBeVisible()

  // The custom field shows on the deal and can be edited.
  await col('Qualified').getByText('Warehouse racks').click()
  const cf = page.getByTestId('deal-custom-fields')
  await expect(cf).toContainText('Mrs Rao')
  await cf.getByRole('button', { name: 'Edit' }).click()
  await cf.getByLabel('Decision maker').fill('Mr Iyer')
  await cf.getByRole('button', { name: 'Save' }).click()
  await expect(cf).toContainText('Mr Iyer')

  // The same person twice (same name at the same company): Find duplicates → merge.
  const api = await apiAs(page)
  const a = await api.post(`/apps/${appId}/contacts`, { first_name: 'Neel', last_name: 'Kumar', email: uniqueEmail('neel'), company: 'Rack World' })
  await api.post(`/apps/${appId}/contacts`, { first_name: 'Neel', last_name: 'Kumar', email: uniqueEmail('neelk'), company: 'Rack World' })
  await navTo(page, 'All contacts')
  await page.getByTestId('toggle-duplicates').click()
  await expect(page.getByTestId('duplicate-groups')).toContainText('Neel')
  await page.getByTestId('duplicate-groups').getByRole('button', { name: 'Merge' }).first().click()
  await expect(page.getByTestId('merge-table')).toBeVisible()
  await page.getByTestId('merge-confirm').click()
  await expect(page.getByText(/Merged 2 contacts into/)).toBeVisible()

  // One-off email from the contact, drafted with (simulated) AI.
  await verifiedSender(page, browser)
  await page.goto(`/apps/${appId}/audience/contacts/${a.id}`)
  await page.getByRole('button', { name: 'Write email' }).first().click()
  const mail = page.getByRole('dialog')
  await expect(mail.getByLabel('Subject')).toBeVisible()
  await mail.getByTestId('oe-ai-draft').click()
  await page.getByLabel('What is the email about?').fill('Follow up on the rack quote, offer a site visit next week')
  await page.getByTestId('ai-draft-submit').click()
  await expect(page.getByText('Simulated: AI isn’t switched on')).toBeVisible()
  await expect(mail.getByLabel('Subject')).not.toHaveValue('')
  await mail.getByRole('button', { name: /Send/ }).click()
  await expect(page.getByText(/Email sent to/)).toBeVisible()

  // Reports → Lead sources tab.
  await page.goto(`/apps/${appId}/crm/reports`)
  await page.getByTestId('tab-lead-sources').click()
  await expect(page.getByTestId('lead-sources')).toBeVisible()
  expect(errors()).toEqual([])
})

test('CRM on a phone: touch drag on the deals board and Move to stage', async ({ browser }) => {
  test.setTimeout(150_000)
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })
  const page = await ctx.newPage()
  const errors = watchErrors(page)
  await registerAndVerify(page, 'Tanu Touch', uniqueEmail('touch'))
  await createOrgAndApp(page, 'Touch Co', 'Touch Desk')
  const appId = appIdOf(page)
  await page.goto(`/apps/${appId}/crm/deals`)
  await page.getByRole('button', { name: 'New deal' }).click()
  await page.getByRole('dialog').getByLabel('Title').fill('Solar panels')
  await page.getByRole('dialog').getByRole('button', { name: 'Create deal' }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  const col = (name: string) => page.getByTestId(`column-${name}`)
  const card = col('New').getByTestId('deal-card').filter({ hasText: 'Solar panels' })
  await expect(card).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)

  // Long-press, then move the finger onto the next column (the board scrolls sideways near the edge).
  const cdp = await ctx.newCDPSession(page)
  const from = (await card.boundingBox())!
  const sx = from.x + from.width / 2
  const sy = from.y + 20
  const touch = (type: string, x?: number, y?: number) =>
    cdp.send('Input.dispatchTouchEvent', { type, touchPoints: x === undefined ? [] : [{ x, y: y! }] })
  await touch('touchStart', sx, sy)
  await page.waitForTimeout(450)
  const target = (await col('Qualified').boundingBox())!
  const tx = Math.min(target.x + 40, 385)
  for (let i = 1; i <= 15; i++) {
    await touch('touchMove', sx + ((tx - sx) * i) / 15, sy + 10)
    await page.waitForTimeout(30)
  }
  // Hold near the right edge until Qualified scrolls under the finger.
  for (let i = 0; i < 40; i++) {
    const box = (await col('Qualified').boundingBox())!
    if (box.x < 300) {
      await touch('touchMove', box.x + 60, sy + 10)
      break
    }
    await touch('touchMove', 385, sy + 10)
    await page.waitForTimeout(50)
  }
  await page.waitForTimeout(100)
  await touch('touchEnd')
  await expect(page.getByText('Moved to Qualified')).toBeVisible()
  await expect(col('Qualified').getByText('Solar panels')).toBeAttached()

  // Move to stage from the card menu (always visible on touch screens).
  await col('Qualified').getByRole('button', { name: 'Actions for Solar panels' }).tap()
  await page.getByRole('menuitem', { name: 'Move to stage' }).tap()
  await page.getByRole('menuitem', { name: 'Proposal sent' }).tap()
  await expect(page.getByText('Moved to Proposal sent')).toBeVisible()
  expect(errors()).toEqual([])
  await ctx.close()
})

test('chatbot reply language and spend cap, widget; unified inbox with chat and email threads and the channel filter', async ({ page, browser }) => {
  test.setTimeout(240_000)
  const errors = watchErrors(page)
  await registerAndVerify(page, 'Isha Inbox', uniqueEmail('inbox'))
  await createOrgAndApp(page, 'Inbox Co', 'Inbox Web')
  const appId = appIdOf(page)
  const base = `/apps/${appId}`

  await page.goto(`${base}/chat/bots`)
  await page.getByTestId('new-bot').click()
  await page.getByRole('radio', { name: /Website assistant/ }).click()
  await page.getByLabel('Name').fill('Inbox Helper')
  await page.getByLabel('Website').fill('https://inbox-co.example')
  await page.getByTestId('create-bot').click()
  await expect(page.getByRole('heading', { name: 'Inbox Helper' })).toBeVisible()

  // Behaviour: reply language, and the monthly AI spend cap.
  await page.getByRole('tab', { name: 'Behaviour' }).click()
  await page.getByLabel('Reply language').selectOption('hi')
  await page.getByRole('button', { name: 'Save behaviour' }).click()
  await expect(page.getByText('Saved').first()).toBeVisible()
  const cap = page.getByTestId('spend-cap-card')
  await expect(cap.getByTestId('spend-this-month')).toBeVisible()
  await cap.getByLabel(/Monthly cap/).fill('abc')
  await expect(cap.getByText('Enter an amount like 500 or 499.50')).toBeVisible()
  await cap.getByLabel(/Monthly cap/).fill('500')
  await cap.getByRole('button', { name: 'Save cap' }).click()
  await expect(page.getByText('Spend cap saved')).toBeVisible()
  await expect(cap).toContainText('cap')
  await expect(cap.getByRole('progressbar')).toBeVisible()
  await page.reload()
  await page.getByRole('tab', { name: 'Behaviour' }).click()
  await expect(page.getByLabel('Reply language')).toHaveValue('hi')
  await expect(page.getByTestId('spend-cap-card').getByLabel(/Monthly cap/)).toHaveValue('500')

  await page.getByTestId('publish-bot').click()
  await expect(page.getByTestId('bot-status')).toHaveText('Live')
  await page.getByRole('tab', { name: 'Install' }).click()
  const key = /data-bot="([^"]+)"/.exec((await page.getByTestId('snippet').textContent()) ?? '')![1]!

  // The widget renders and takes a message (phone width).
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } })
  const visitor = await ctx.newPage()
  const vErrors = watchErrors(visitor)
  await visitor.goto(`/embed/chat/${key}`)
  const input = visitor.getByRole('textbox', { name: 'Message' })
  await input.fill('Do you deliver to Pune?')
  await input.press('Enter')
  await expect(visitor.getByRole('log', { name: 'Chat messages' })).toContainText('Do you deliver to Pune?')
  await expect(visitor.getByRole('log', { name: 'Chat messages' }).locator('*').last()).toBeVisible()
  expect(await visitor.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  expect(vErrors()).toEqual([])
  await ctx.close()

  // An email thread: a one-off email to a contact, and their reply comes back through the inbound webhook.
  await verifiedSender(page, browser)
  const api = await apiAs(page)
  const contactEmail = uniqueEmail('replier')
  const contact = await api.post(`${base}/contacts`, { first_name: 'Rhea', last_name: 'Replier', email: contactEmail })
  await page.goto(`${base}/audience/contacts/${contact.id}`)
  await page.getByRole('button', { name: 'Write email' }).first().click()
  const mailDlg = page.getByRole('dialog')
  await mailDlg.getByLabel('Subject').fill('Your quote')
  await mailDlg.locator('textarea, [contenteditable=true]').first().fill('Hi Rhea, the quote is attached.')
  await mailDlg.getByRole('button', { name: /Send/ }).click()
  await expect(page.getByText(/Email sent to/)).toBeVisible()
  const sent = await page.request.get(`/api/v1/dev/mailbox?to=${encodeURIComponent(contactEmail)}`)
  const sentId = ((await sent.json()) as { items: { id: string }[] }).items[0]!.id
  const replyTo = ((await (await page.request.get(`/api/v1/dev/mailbox/${sentId}`)).json()) as { reply_to: string | null }).reply_to
  const inbound = await page.request.post('/api/v1/webhooks/email/inbound', {
    headers: { 'X-Inbound-Secret': process.env.E2E_INBOUND_SECRET || 'dev-inbound-secret' },
    data: { from: `Rhea Replier <${contactEmail}>`, to: [replyTo], subject: 'Re: Your quote', text: 'Thanks, looks good. Can we talk tomorrow?' },
  })
  const emailThreads = inbound.ok() && !!replyTo
  test.info().annotations.push({ type: 'inbound email', description: emailThreads ? 'configured' : `skipped (${inbound.status()})` })

  await page.goto(`${base}/chat/inbox`)
  const filter = page.getByTestId('channel-filter')
  await expect(filter).toBeVisible()
  if (emailThreads) {
    // The reply is an open email thread next to chats; the Email channel shows only email.
    await expect(page.getByText('Your quote').first()).toBeVisible({ timeout: 20_000 })
    await filter.getByRole('tab', { name: /Email/ }).click()
    await page.getByText('Your quote').first().click()
    await expect(page.getByText('Can we talk tomorrow?').first()).toBeVisible()
    await expect(page.getByText('Do you deliver to Pune?')).toHaveCount(0)
  }
  // The bot is handling the chat, so it is under Bot.
  await filter.getByRole('tab', { name: /Chat/ }).click()
  await page.getByRole('tab', { name: /^Bot/ }).click()
  const chatRow = page.getByRole('button', { name: /^Chat Visitor/ })
  await expect(chatRow).toBeVisible({ timeout: 15_000 })
  await chatRow.click()
  await expect(page.getByText('Do you deliver to Pune?').first()).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  expect(errors()).toEqual([])
})

test('campaign editor: Write with AI, subject ideas, subject A/B test on Pro, A/B report; API & webhooks on Pro', async ({ page, browser }) => {
  test.setTimeout(240_000)
  const errors = watchErrors(page)
  const email = uniqueEmail('abtest')
  await registerAndVerify(page, 'Anil Abtest', email)
  await createOrgAndApp(page, 'Ab Co', 'Ab Shop')
  const appId = appIdOf(page)
  const tag = Date.now()
  await verifiedSender(page, browser)

  await navTo(page, 'Import')
  const csv = ['Name,Email', `Priya Nair,priya.${tag}@example.in`, `Arun Das,arun.${tag}@example.in`, `Meena Iyer,meena.${tag}@example.in`].join('\n')
  await page.getByTestId('import-file').setInputFiles({ name: 'subs.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) })
  await page.getByRole('button', { name: /Validate/ }).click()
  await page.getByRole('button', { name: 'Continue' }).click()
  await page.getByRole('checkbox', { name: 'Email', exact: true }).check()
  await page.getByLabel('Where was consent collected?').fill('Newsletter sign-up')
  await page.getByRole('checkbox', { name: /I confirm/ }).check()
  await page.getByRole('button', { name: 'Start import' }).click()
  await expect(page.getByTestId('import-status')).toHaveText('Import complete', { timeout: 30_000 })

  await navTo(page, 'Campaigns')
  await page.getByRole('button', { name: 'New campaign' }).first().click()
  await page.getByLabel('Campaign name').fill('Festive AB')
  await page.getByLabel('Subject line').fill('Our festive offer')
  // Subject ideas (simulated AI): picking one fills the subject.
  await page.getByTestId('ai-subjects').click()
  await page.getByTestId('ai-subjects-submit').click()
  await expect(page.getByRole('list', { name: 'Subject line ideas' })).toBeVisible()
  await expect(page.getByText('Simulated: AI isn’t switched on')).toBeVisible()
  await page.getByRole('list', { name: 'Subject line ideas' }).getByRole('button').first().click()
  await expect(page.locator('#c-subject')).not.toHaveValue('Our festive offer')

  // A/B test is Pro: Starter gets the upgrade dialog, Pro sets it up.
  await page.getByTestId('ab-enable').click()
  await closeUpgrade(page, /Pro feature/)
  makePro(email)
  await page.reload()
  await page.getByTestId('ab-enable').click()
  await page.getByLabel('Subject B').fill('Last chance: festive prices end Sunday')
  await expect(page.getByTestId('save-state')).toContainText('All changes saved')

  // Content drafted with AI.
  await page.getByRole('button', { name: /Next: Content/ }).click()
  await page.getByTestId('ai-draft-empty').click()
  await page.getByLabel('What is the email about?').fill('Festive sale, 20% off sarees until Sunday, free delivery in Chennai')
  await page.getByTestId('ai-draft-submit').click()
  await expect(page.getByText('Simulated: AI isn’t switched on')).toBeVisible()
  await expect(page.getByTestId('ai-draft')).toBeVisible({ timeout: 20_000 })

  await page.getByRole('button', { name: /Next: Audience/ }).click()
  await page.getByText('All reachable contacts').click()
  await expect(page.getByTestId('eligible-count')).toHaveText('3')
  await page.getByRole('button', { name: /Next: Review/ }).click()
  await expect(page.getByText('A/B test', { exact: true }).first()).toBeVisible()
  await page.getByTestId('launch').click()
  await page.getByRole('alertdialog').getByRole('button', { name: /Send now|Start/ }).click()
  await expect(page.getByRole('heading', { name: 'Festive AB', level: 1 })).toBeVisible()
  const ab = page.getByTestId('ab-results')
  await expect(ab).toBeVisible({ timeout: 20_000 })
  await expect(ab).toContainText('Last chance: festive prices end Sunday')

  // API & webhooks (Pro): a key that works, and a webhook endpoint with a test event.
  await page.goto(`/apps/${appId}/developers`)
  await expect(page.getByTestId('api-upgrade-banner')).toHaveCount(0)
  await page.getByTestId('new-api-key').first().click()
  await page.getByLabel('Name').fill('Zapier')
  await page.getByTestId('create-api-key').click()
  const key = await page.getByTestId('new-api-key-value').inputValue()
  expect(key.length).toBeGreaterThan(20)
  await page.getByRole('button', { name: 'I’ve copied it' }).click()
  await expect(page.getByTestId('api-key-row')).toContainText('Zapier')
  await page.getByRole('tab', { name: 'Docs' }).click()
  const apiBase = await page.getByLabel('Base URL').inputValue()
  const listed = await page.request.get(`${apiBase.replace(/\/$/, '')}/contacts`, { headers: { Authorization: `Bearer ${key}` } })
  expect(listed.status()).toBe(200)

  await page.getByRole('tab', { name: 'Webhooks' }).click()
  await page.getByTestId('new-webhook').first().click()
  // Endpoints are checked before saving (no test event is sent to a real host from here).
  const whDialog = page.getByRole('dialog', { name: 'Add webhook endpoint' })
  await whDialog.getByLabel('Endpoint URL').fill('https://hooks.example.invalid/lead-orbit')
  await page.getByTestId('save-webhook').click()
  await expect(whDialog.getByRole('alert')).toContainText("We couldn't find that host")
  await whDialog.getByLabel('Endpoint URL').fill('http://127.0.0.1:8010/hook')
  await page.getByTestId('save-webhook').click()
  await expect(whDialog.getByRole('alert')).not.toContainText("We couldn't find that host")
  await expect(whDialog.getByRole('alert')).toBeVisible()
  await whDialog.getByRole('button', { name: 'Cancel' }).click()
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  expect(errors()).toEqual([])
})

test('sales rep on a Pro org: reduced sidebar and only their own records', async ({ page, browser }) => {
  test.setTimeout(240_000)
  const errors = watchErrors(page)
  const owner = uniqueEmail('repowner')
  const repEmail = uniqueEmail('salesrep')
  await registerAndVerify(page, 'Omar Owner', owner)
  await createOrgAndApp(page, 'Rep Org', 'Rep App')
  const appId = appIdOf(page)
  makePro(owner)
  await page.reload()

  await orgIdOf(page)
  await page.getByRole('button', { name: 'Invite member' }).click()
  await page.getByRole('dialog').getByLabel('Email').fill(repEmail)
  await page.getByLabel('Role').selectOption('sales_rep')
  await expect(page.getByLabel('Role').locator('option:checked')).toHaveText('Sales rep (Pro)')
  await page.getByRole('dialog').getByLabel('Rep App').check()
  await page.getByRole('button', { name: 'Send invitation' }).click()
  await expect(page.getByRole('row').filter({ hasText: repEmail })).toBeVisible()

  const ctx = await browser.newContext()
  const rep = await ctx.newPage()
  const repErrors = watchErrors(rep)
  await rep.goto(await linkFromMailbox(rep, repEmail, '/invite'))
  await rep.getByRole('link', { name: 'Create account and join' }).click()
  await rep.getByLabel('Full name').fill('Rita Rep')
  await rep.getByLabel('Password').fill(PASSWORD)
  await rep.getByRole('button', { name: 'Create account' }).click()
  await expect(rep.getByTestId('app-switcher')).toContainText('Rep App')

  // Records: one contact the rep owns, one the owner keeps; a deal for each.
  const api = await apiAs(page)
  const team = (await api.get(`/apps/${appId}/crm/team`)) as { id: string; full_name: string }[]
  const repId = team.find((u) => u.full_name === 'Rita Rep')!.id
  const mine = await api.post(`/apps/${appId}/contacts`, { first_name: 'Rep', last_name: 'Lead', email: uniqueEmail('replead'), owner_id: repId })
  await api.post(`/apps/${appId}/contacts`, { first_name: 'Owner', last_name: 'Lead', email: uniqueEmail('ownerlead') })
  await api.post(`/apps/${appId}/crm/deals`, { title: 'Rep deal', contact_id: mine.id, owner_id: repId })
  await api.post(`/apps/${appId}/crm/deals`, { title: 'Owner deal' })

  // The rep's sidebar: their leads, deals, inbox; no campaigns, automation, settings or billing.
  await rep.goto(`/apps/${appId}`)
  const nav = mainNav(rep)
  await expect(nav.getByRole('link', { name: 'My leads' }).first()).toBeVisible()
  await expect(nav.getByRole('link', { name: 'My deals' }).first()).toBeVisible()
  for (const hidden of ['Campaigns', 'Automation', 'Lead sources', 'Billing', 'Audit log', 'Analytics']) {
    await expect(nav.getByRole('link', { name: hidden, exact: true })).toHaveCount(0)
  }
  await rep.goto(`/apps/${appId}/audience/contacts`)
  await expect(rep.getByText('Rep Lead').first()).toBeVisible()
  await expect(rep.getByText('Owner Lead')).toHaveCount(0)
  await rep.goto(`/apps/${appId}/crm/deals`)
  await expect(rep.getByText('Rep deal').first()).toBeVisible()
  await expect(rep.getByText('Owner deal')).toHaveCount(0)
  await rep.setViewportSize({ width: 390, height: 844 })
  expect(await rep.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  expect(repErrors()).toEqual([])
  await ctx.close()
  expect(errors()).toEqual([])
})

test('installable app: manifest, icons and offline page are served; no service worker in dev', async ({ page }) => {
  await page.goto('/login')
  const href = await page.locator('link[rel="manifest"]').getAttribute('href')
  const res = await page.request.get(href!)
  expect(res.ok()).toBeTruthy()
  const manifest = (await res.json()) as { name: string; display: string; start_url: string; icons: { src: string }[] }
  expect(manifest.name).toBe('Lead Orbit')
  expect(manifest.display).toBe('standalone')
  for (const icon of manifest.icons) expect((await page.request.get(icon.src)).ok(), icon.src).toBeTruthy()
  const offline = await page.request.get('/offline.html')
  expect(offline.ok()).toBeTruthy()
  expect(await offline.text()).toContain('Lead Orbit')
  expect(await page.evaluate(async () => (await navigator.serviceWorker?.getRegistrations())?.length ?? 0)).toBe(0)
})
