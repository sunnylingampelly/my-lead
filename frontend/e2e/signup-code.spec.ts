import { expect, test } from '@playwright/test'
import { PASSWORD, uniqueEmail } from './helpers'

/** The 6-digit code from the newest verification email in the simulated mailbox. */
async function codeFromMailbox(page: import('@playwright/test').Page, email: string): Promise<string> {
  let code = ''
  await expect
    .poll(async () => {
      const res = await page.request.get(`/api/v1/dev/mailbox?to=${encodeURIComponent(email)}`)
      const body = (await res.json()) as { items: { text: string; subject: string }[] }
      const m = body.items.map((i) => i.text.match(/Your verification code: (\d{6})/)).find(Boolean)
      code = m ? m[1] : ''
      return code
    })
    .toMatch(/^\d{6}$/)
  return code
}

test('sign up with the 6-digit code: wrong code, paste, welcome', async ({ page }) => {
  const email = uniqueEmail('code')
  await page.goto('/register')
  await page.getByLabel('Full name').fill('Cora Code')
  await page.getByLabel('Work email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('heading', { name: 'Check your inbox' })).toBeVisible()
  await expect(page.getByRole('button', { name: /Send a new code in \d+s/ })).toBeDisabled()

  const code = await codeFromMailbox(page, email)
  const wrong = code === '000000' ? '111111' : '000000'
  await page.getByTestId('code-0').click()
  await page.keyboard.type(wrong)
  await expect(page.getByTestId('code-error')).toContainText('tries left')
  await expect(page.getByTestId('code-0')).toHaveValue('')

  // Pasting the whole code fills every box and submits by itself.
  await page.getByTestId('code-0').focus()
  await page.evaluate((c) => {
    const dt = new DataTransfer()
    dt.setData('text', c)
    document.activeElement?.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }))
  }, `${code.slice(0, 3)} ${code.slice(3)}`)
  await expect(page.getByRole('heading', { name: 'Set up your organization' })).toBeVisible()

  await expect
    .poll(async () => {
      const res = await page.request.get(`/api/v1/dev/mailbox?to=${encodeURIComponent(email)}`)
      const body = (await res.json()) as { items: { subject: string }[] }
      return body.items.map((i) => i.subject)
    })
    .toContain('Welcome to Lead Orbit, Cora!')
})
