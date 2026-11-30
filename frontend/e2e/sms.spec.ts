import { expect, test } from '@playwright/test'
import { createOrgAndApp, registerAndVerify, uniqueEmail } from './helpers'

// SMS is not offered (SMS_ENABLED=false): nothing about it appears in the app, old /sms links lead to the
// application overview, and the API refuses SMS actions.

test('SMS is not offered: no SMS anywhere in the app, old links go to the overview', async ({ page }) => {
  await registerAndVerify(page, 'Sana Shah', uniqueEmail('nosms'))
  await createOrgAndApp(page, 'Chai Co', 'Chai App')
  const appId = page.url().match(/\/apps\/([^/?]+)/)![1]
  const base = `/apps/${appId}`

  // Sidebar: no SMS entry.
  const nav = page.getByRole('navigation', { name: 'Main' })
  await expect(nav.getByRole('link', { name: 'Voice', exact: true }).or(nav.getByRole('button', { name: 'Show Voice pages' })).first()).toBeVisible()
  await expect(nav.getByText('SMS', { exact: true })).toHaveCount(0)
  await expect(nav.getByTestId('nav-badge-SMS')).toHaveCount(0)

  // Old SMS links lead to the application overview.
  for (const path of ['/sms', '/sms/campaigns', '/sms/campaigns/new', '/sms/registration', '/sms/inbox']) {
    await page.goto(base + path)
    await expect(page, path).toHaveURL(new RegExp(`${base}$`))
  }

  // Dashboard: no SMS channel card, no SMS setup step, no SMS text.
  await expect(page.getByTestId('channel-email')).toBeVisible()
  await expect(page.getByTestId('channel-sms')).toHaveCount(0)
  await expect(page.getByRole('main')).not.toContainText(/\bSMS\b/)

  // Command palette: nothing about SMS.
  await page.keyboard.press('Control+k')
  await page.keyboard.type('SMS')
  await expect(page.getByRole('option', { name: /SMS/ })).toHaveCount(0)
  await page.keyboard.press('Escape')

  // Automation: no SMS step and no SMS-reply trigger.
  await page.goto(`${base}/automation`)
  await page.getByRole('button', { name: 'New workflow' }).first().click()
  await page.getByTestId('starter-welcome').click()
  await expect(page.getByTestId('node-trigger')).toContainText('Contact is created')
  await expect(page.getByRole('button', { name: 'Add Send email' }).first()).toBeVisible()
  await expect(page.getByTestId('step-soon-send_sms')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /SMS/ })).toHaveCount(0)
  await page.getByTestId('node-trigger').click()
  await expect(page.getByLabel('Start when').locator('option', { hasText: /SMS/ })).toHaveCount(0)

  // Analytics and billing: no SMS.
  await page.goto(`${base}/analytics`)
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await expect(page.getByTestId('analytics-sms-soon')).toHaveCount(0)
  await expect(page.getByRole('main')).not.toContainText(/\bSMS\b|\bTexts\b/)

  // The API refuses SMS actions.
  const r = await page.evaluate(async (appId) => {
    const tok = (await (await fetch('/api/v1/auth/refresh', { method: 'POST', credentials: 'include' })).json()).access_token
    const res = await fetch(`/api/v1/apps/${appId}/sms/campaigns`, { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${tok}` }, body: JSON.stringify({ name: 'Nope' }) })
    return { status: res.status, body: await res.json() }
  }, appId)
  expect(r.status).toBe(422)
  expect(r.body.error.code).toBe('SMS_COMING_SOON')
})
