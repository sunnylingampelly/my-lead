import { expect, test } from '@playwright/test'
import { PASSWORD, uniqueEmail, watchErrors } from './helpers'

/** "Continue with Google": Google itself is never contacted. /auth/providers and /auth/google/* are stubbed; the
 * finish step answers with a real session made through the API, so everything after it runs for real. */
test('continue with Google: button, the return trip, errors', async ({ page }) => {
  const errors = watchErrors(page, [/google\/finish/])
  await page.route('**/api/v1/auth/providers', (r) => r.fulfill({ json: { google: true } }))

  // The button is on sign-in, sign-up and passes `next` through.
  let startBody: { next?: string } | null = null
  await page.route('**/api/v1/auth/google/start', async (r) => {
    startBody = r.request().postDataJSON()
    // Stand-in for Google: come straight back the way the callback would.
    await r.fulfill({ json: { url: '/login?next=%2Faccount&via=google#google=stub-ticket-0123456789' } })
  })
  const email = uniqueEmail('google')
  const reg = await page.request.post('/api/v1/auth/register', {
    data: { email, password: PASSWORD, full_name: 'Gina Google' },
  })
  expect(reg.ok()).toBeTruthy()
  await page.context().clearCookies() // the stubbed finish step is what signs this browser in
  const session = { ...(await reg.json()), user: { ...(await reg.json()).user, has_password: false, google_linked: true } }
  let finishTicket = ''
  await page.route('**/api/v1/auth/google/finish', async (r) => {
    finishTicket = r.request().postDataJSON().ticket
    await r.fulfill({ json: session })
  })

  await page.goto('/register')
  await expect(page.getByRole('button', { name: 'Sign up with Google' })).toBeVisible()
  await page.goto('/login?next=%2Faccount')
  await page.getByRole('button', { name: 'Continue with Google' }).click()
  await expect(page).toHaveURL(/\/account$/)
  expect(startBody).toEqual({ next: '/account' })
  expect(finishTicket).toBe('stub-ticket-0123456789')
  // Signed in without a password: the account page offers to set one instead of "change password".
  await expect(page.getByTestId('set-password')).toBeVisible()
  await expect(page.getByLabel('Current password')).toHaveCount(0)

  // Errors coming back from the callback are explained.
  await page.context().clearCookies()
  await page.evaluate(() => localStorage.setItem('sc-session-hint', '0'))
  await page.unroute('**/api/v1/auth/google/finish')
  await page.goto('/login?google_error=cancelled')
  await expect(page.getByRole('alert')).toContainText('Google sign-in was cancelled.')
  await page.route('**/api/v1/auth/google/finish', (r) =>
    r.fulfill({ status: 401, json: { error: { code: 'GOOGLE_TICKET_INVALID', message: 'That Google sign-in has expired. Please try again.' } } }),
  )
  await page.goto('/login#google=expired-ticket-0123456789')
  await expect(page.getByRole('alert')).toContainText('That Google sign-in has expired')
  expect(page.url()).not.toContain('#google=')
  expect(errors()).toEqual([])
})

test('no Google button when the server has it off', async ({ page }) => {
  await page.route('**/api/v1/auth/providers', (r) => r.fulfill({ json: { google: false } }))
  await page.goto('/login')
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()
  await expect(page.getByTestId('google-signin')).toHaveCount(0)
})
