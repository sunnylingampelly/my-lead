import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, type Locator, type Page } from '@playwright/test'

export const PASSWORD = 'E2eSecretPass1'

const backend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../backend')
const python = path.join(backend, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python')

/**
 * Put every organization `email` belongs to on Pro for a month without charging the wallet (dev database only;
 * the same thing backend/tests/conftest.py make_pro does). Reload the page afterwards to pick up the plan.
 */
export function makePro(email: string) {
  const code = `
import sys
from datetime import timedelta
from sqlalchemy import func, select
from app.core.database import SessionLocal
from app.models import User
from app.models.organization import OrganizationMember
from app.models.billing import Subscription
from app.services.billing import subscriptions
from app.utils.time import utcnow
with SessionLocal() as db:
    user = db.scalar(select(User).where(func.lower(User.email) == sys.argv[1].lower()))
    for org_id in db.scalars(select(OrganizationMember.organization_id).where(OrganizationMember.user_id == user.id)):
        sub = subscriptions.get(db, org_id) or Subscription(organization_id=org_id)
        now = utcnow().replace(microsecond=0)
        sub.plan, sub.status, sub.scheduled_plan, sub.cancel_at_period_end = "pro", "active", None, False
        sub.current_period_start, sub.current_period_end = now, now + timedelta(days=30)
        db.add(sub)
    db.commit()
`
  execFileSync(python, ['-c', code, email], { cwd: backend })
}

/** Collect console errors and failed API requests on a page; call the returned function to read them. */
export function watchErrors(page: Page, ignore: RegExp[] = []) {
  const errors: string[] = []
  const skip = (s: string) => ignore.some((r) => r.test(s))
  page.on('console', (m) => {
    // 4xx answers are expected (validation, plan prompts); the response listener below catches 5xx.
    // Sandboxed email previews (srcdoc iframes without allow-scripts) make Chromium log a harmless notice.
    const benign = m.text().startsWith('Failed to load resource') || m.text().startsWith("Blocked script execution in 'about:srcdoc'")
    if (m.type() === 'error' && !benign && !skip(m.text())) errors.push(`console: ${m.text()}`)
  })
  page.on('pageerror', (e) => {
    if (!skip(e.message)) errors.push(`pageerror: ${e.message}`)
  })
  page.on('response', (r) => {
    const line = `${r.status()} ${r.request().method()} ${r.url()}`
    if (r.status() >= 500 && !skip(line)) errors.push(line)
  })
  return () => errors
}

export function uniqueEmail(prefix: string) {
  return `${prefix}.${Date.now()}.${Math.floor(Math.random() * 1e6)}@example.com`
}

/** Read the newest link to `path` from the simulated mailbox for `email`. */
export async function linkFromMailbox(page: Page, email: string, path: string): Promise<string> {
  let link: string | undefined
  await expect
    .poll(async () => {
      const res = await page.request.get(`/api/v1/dev/mailbox?to=${encodeURIComponent(email)}`)
      const body = (await res.json()) as { items: { text: string }[] }
      for (const m of body.items) {
        const match = m.text.match(new RegExp(`https?://[^\\s]+${path.replace('/', '\\/')}\\?token=[^\\s]+`))
        if (match) {
          link = match[0]
          return true
        }
      }
      return false
    })
    .toBe(true)
  const url = new URL(link!)
  return url.pathname + url.search
}

export async function registerAndVerify(page: Page, name: string, email: string) {
  await page.goto('/register')
  await page.getByLabel('Full name').fill(name)
  await page.getByLabel('Work email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('heading', { name: 'Check your inbox' })).toBeVisible()
  await page.goto(await linkFromMailbox(page, email, '/verify-email'))
  await expect(page.getByRole('heading', { name: 'Email verified' })).toBeVisible()
  await page.getByRole('link', { name: 'Continue setup' }).click()
}

export async function createOrgAndApp(page: Page, orgName: string, appName: string, market: 'IN' | 'AE' | 'US' = 'IN') {
  await expect(page.getByRole('heading', { name: 'Set up your organization' })).toBeVisible()
  await page.getByLabel('Organization name').fill(orgName)
  await choose(page.getByLabel('Primary market'), market)
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('heading', { name: 'Create your first application' })).toBeVisible()
  await page.getByLabel('Application name').fill(appName)
  await page.getByRole('button', { name: 'Create application' }).click()
  // The first application continues to "What do you sell?" (industry setup pack), which can be skipped.
  await expect(page.getByRole('heading', { name: 'What do you sell?' })).toBeVisible()
  await page.getByTestId('skip-setup').click()
  await expect(page.getByText(`Here's what's happening in ${appName}.`)).toBeVisible()
}

/** Click a sidebar link; opens its category (Get leads, Contacts, Sales, Email, AI calls, ...) first when the link
 * lives inside it (one category is open at a time). */
export async function navTo(page: Page, name: string) {
  const nav = page.getByRole('navigation', { name: 'Main' })
  const link = nav.getByRole('link', { name, exact: true })
  for (const group of ['Get leads', 'Contacts', 'Sales', 'Email', 'AI calls', 'Website chat', 'WhatsApp', 'Automation & AI', 'Settings', 'Organization']) {
    if (await link.isVisible()) break
    const toggle = nav.getByRole('button', { name: group, exact: true })
    if ((await toggle.isVisible()) && (await toggle.getAttribute('aria-expanded')) !== 'true') await toggle.click()
  }
  await link.click()
}

/**
 * Pick an option in one of the app's drop-downs (the shared `Select`: a button that opens a list, not a native
 * <select>). `trigger` is the drop-down's button (find it by its label or test id). `option` is the option's value,
 * or its exact text when no option has that value; `{ label }` matches the text and `{ index }` the position.
 */
export async function choose(trigger: Locator, option: string | { label: string } | { index: number }) {
  const page = trigger.page()
  await trigger.click()
  // The open list is rendered in a portal at the end of the body.
  const list = page.getByRole('listbox').last()
  await expect(list).toBeVisible()
  let item: Locator
  if (typeof option !== 'string') {
    item = 'index' in option ? list.getByRole('option').nth(option.index) : list.getByRole('option', { name: option.label, exact: true })
  } else {
    const byValue = list.locator(`[role="option"][data-value=${JSON.stringify(option)}]`)
    item = (await byValue.count()) ? byValue : list.getByRole('option', { name: option, exact: true })
  }
  await item.first().click()
  await expect(list).toBeHidden()
}

/**
 * Pick a time in one of the app's TimePickers (they are buttons that open a list, not <input type="time">).
 * `trigger` is the picker's button (find it by its label or test id); `hhmm` must be on the picker's step
 * (every 15 minutes unless the screen says otherwise), e.g. "09:00".
 */
export async function pickTime(page: Page, trigger: Locator, hhmm: string) {
  await trigger.click()
  await page.getByRole('listbox', { name: 'Times' }).locator(`[role="option"][data-time="${hhmm}"]`).click()
}

/**
 * Pick a day in one of the app's DatePickers or DateTimePickers (buttons that open a calendar, not native date
 * inputs). Opens the picker, moves month by month to `ymd` ("YYYY-MM-DD") and clicks that day. A DatePicker closes
 * on its own; for a DateTimePicker pass `time` ("HH:mm") to pick it too, and the popover is closed with Done.
 */
export async function pickDate(page: Page, trigger: Locator, ymd: string, time?: string) {
  await trigger.click()
  const dialog = page.locator('[data-radix-popper-content-wrapper]').last()
  const day = dialog.locator(`[data-day="${ymd}"]:not([data-outside]) button`)
  for (let i = 0; i < 240 && !(await day.isVisible()); i++) {
    // The first day of the month on show tells us which way to go.
    const shown = await dialog.locator('[data-day]:not([data-outside])').first().getAttribute('data-day')
    const forward = (shown ?? '').slice(0, 7) < ymd.slice(0, 7)
    await dialog.getByRole('button', { name: forward ? /next month/i : /previous month/i }).click()
  }
  await day.click()
  if (time) {
    await dialog.locator(`[role="option"][data-time="${time}"]`).click()
    await dialog.getByRole('button', { name: 'Done' }).click()
  }
}
