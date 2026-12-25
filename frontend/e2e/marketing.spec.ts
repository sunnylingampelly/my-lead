import { expect, test } from '@playwright/test'

/** The public marketing site: home, the product pages, pricing. Visitors are signed out. */

const PRODUCTS = ['lead-forms', 'lead-sources', 'chatbot', 'email', 'voice', 'crm', 'booking-pages', 'prospect-finder', 'automation', 'analytics', 'ai-team']

test('home: hero, bento links to product pages, FAQ', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Capture every lead')
  await expect(page).toHaveTitle(/Lead Orbit/)
  await expect(page.locator('meta[name="description"]')).toHaveAttribute('content', /Lead forms/)

  // The animated product story has four tabs.
  await expect(page.getByRole('tab')).toHaveCount(4)
  await page.getByRole('tab', { name: /Close/ }).click()
  await expect(page.getByTestId('demo-crm')).toBeVisible()

  // A bento card opens its product page.
  const bento = page.locator('#products')
  await bento.scrollIntoViewIfNeeded()
  await bento.getByRole('link', { name: /Email campaigns/ }).click()
  await expect(page).toHaveURL(/\/products\/email$/)
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()

  // FAQ accordion.
  await page.goto('/#faq')
  await page.getByRole('button', { name: 'Do I need my own phone number for calls?' }).click()
  await expect(page.getByText(/places calls from numbers it manages/)).toBeVisible()
})

for (const slug of PRODUCTS) {
  test(`product page ${slug}: h1, demo, live pricing, FAQ`, async ({ page }) => {
    await page.goto(`/products/${slug}`)
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await expect(page.getByTestId(`demo-${slug}`)).toBeVisible()
    await expect(page).toHaveTitle(/Lead Orbit/)
    await expect(page.getByTestId('product-pricing')).toBeAttached()
  })
}

test('unknown product shows a friendly 404 inside the site', async ({ page }) => {
  await page.goto('/products/does-not-exist')
  await expect(page.getByRole('heading', { level: 1 })).toContainText('couldn’t find that product')
  await expect(page.getByRole('button', { name: 'Products' })).toBeVisible()
})

test('Products mega-menu opens and navigates (desktop)', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/pricing')
  const trigger = page.getByRole('button', { name: 'Products' })
  await trigger.click()
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  const menu = page.getByRole('navigation', { name: 'Products menu' })
  await expect(menu.getByRole('link')).toHaveCount(PRODUCTS.length)
  await menu.getByRole('link', { name: /^CRM/ }).click()
  await expect(page).toHaveURL(/\/products\/crm$/)

  // Keyboard: ArrowDown opens and focuses the first item, Escape closes.
  await trigger.focus()
  await page.keyboard.press('ArrowDown')
  await expect(page.getByRole('navigation', { name: 'Products menu' }).getByRole('link').first()).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
})

test('mobile menu works at 390px', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await page.getByRole('button', { name: 'Open menu' }).click()
  const sheet = page.getByRole('dialog', { name: 'Menu' })
  await expect(sheet).toBeVisible()
  await expect(sheet.getByRole('link', { name: /^SMS/ })).toHaveCount(0)
  await sheet.getByRole('link', { name: /^Voice/ }).click()
  await expect(page).toHaveURL(/\/products\/voice$/)
  await page.getByRole('button', { name: 'Open menu' }).click()
  await page.getByRole('dialog', { name: 'Menu' }).getByRole('link', { name: 'Pricing', exact: true }).click()
  await expect(page).toHaveURL(/\/pricing$/)
})

test('pricing: live plan prices, comparison, rate card, calculator', async ({ page }) => {
  await page.goto('/pricing')
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Simple pricing')

  // INR: ₹4,999 + GST, fractional rates keep their decimals.
  await page.getByRole('radio', { name: '₹ INR' }).click()
  await expect(page.getByTestId('plan-pro')).toContainText('₹4,999')
  await expect(page.getByTestId('plan-pro')).toContainText('+ GST')
  await expect(page.getByTestId('rate-card')).toContainText('₹8.23') // AI calling agent, per started minute
  await expect(page.getByTestId('calculator')).toContainText('GST on top-ups')

  // USD: $49, no GST.
  await page.getByRole('radio', { name: '$ USD' }).click()
  await expect(page.getByTestId('plan-pro')).toContainText('$49')
  await expect(page.getByTestId('plan-pro')).not.toContainText('GST')

  // Comparison table.
  const table = page.getByTestId('comparison-table')
  await expect(table).toBeVisible()
  await expect(table).toContainText('AI calling agents')
  await expect(table).toContainText('Unlimited')
  // AI Team: pay per use on both plans, with the fair-use caps.
  await expect(table).toContainText('Pay per use')
  await expect(table).toContainText('Fair-use limit: 200/day')
  // Limits and Pro-only features read from the plans.
  await expect(table).toContainText('Booking pages')
  await expect(table).toContainText('Deal pipelines')
  await expect(table).toContainText('Automation workflows')
  await expect(table).toContainText('Sales rep role with own-records access')
  await expect(table).toContainText('API and webhooks')

  // Rate card in USD: the approved prices, including the metered AI rows.
  await page.getByRole('radio', { name: '$ USD' }).click()
  const rates = page.getByTestId('rate-card')
  // Voice is AI calls only: no recorded / text-to-speech call rate.
  await expect(rates.getByTestId('rate-voice_minute')).toHaveCount(0)
  await expect(rates.getByTestId('rate-voice_ai_minute')).toHaveText('$0.066')
  await expect(rates.getByTestId('rate-chat_reply')).toHaveText('$0.06')
  await expect(rates.getByTestId('rate-ai_assistant_message_typical')).toHaveText('≈ $0.04')
  await expect(rates.getByTestId('rate-ai_agent_run_typical')).toHaveText('≈ $0.12')
  await expect(rates).toContainText('metered, from $0.01')
  await expect(page.getByTestId('calculator')).toContainText('AI Assistant questions')
  await expect(page.getByTestId('calculator')).toContainText('AI agent runs')
  await page.getByRole('radio', { name: '₹ INR' }).click()
  await expect(rates.getByTestId('rate-voice_ai_minute')).toHaveText('₹8.23')
  await expect(page.getByRole('slider', { name: 'Voice call minutes' })).toHaveCount(0)

  // Calculator: Starter is cheaper at low volume; Pro wins at high volume.
  const result = page.getByTestId('calc-result')
  await result.scrollIntoViewIfNeeded()
  await expect(result).toHaveAttribute('data-cheaper', 'starter')
  const starterTotal = page.getByTestId('calc-starter-total')
  const before = await starterTotal.getAttribute('data-value')
  await page.getByLabel('Emails per month, exact number').fill('20000')
  await expect(starterTotal).not.toHaveAttribute('data-value', before ?? '')
  await page.getByRole('button', { name: 'Scaling' }).click()
  await expect(result).toHaveAttribute('data-cheaper', 'pro')
  await expect(page.getByTestId('calc-cheaper-pro')).toBeVisible()
  await expect(page.getByTestId('calc-break-even')).toContainText('Pro pays for itself')

  // The slider recomputes too. Calls are never discounted, so call minutes alone never make Pro cheaper.
  await page.getByRole('button', { name: 'Just starting' }).click()
  await expect(result).toHaveAttribute('data-cheaper', 'starter')
  await page.getByRole('slider', { name: 'AI calling minutes' }).fill('10000')
  await expect(starterTotal).not.toHaveAttribute('data-value', before ?? '')
  await expect(result).toHaveAttribute('data-cheaper', 'starter')
  await page.getByRole('slider', { name: 'AI agent runs' }).fill('10000')
  await expect(result).toHaveAttribute('data-cheaper', 'pro')
})

test('SMS is not offered: no product page, menu entry, bento card, rate or calculator input', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  // The old product URL shows the not-found page.
  await page.goto('/products/sms')
  await expect(page.getByTestId('product-coming-soon')).toHaveCount(0)
  await expect(page.locator('body')).not.toContainText('SMS')

  // Mega-menu and bento have no SMS entry.
  await page.goto('/')
  await page.getByRole('button', { name: 'Products' }).click()
  const menu = page.getByRole('navigation', { name: 'Products menu' })
  await expect(menu.getByRole('link', { name: /^Voice/ })).toBeVisible()
  await expect(menu.getByRole('link', { name: /^SMS/ })).toHaveCount(0)
  await expect(menu.getByTestId('soon-tag')).toHaveCount(0)
  await page.keyboard.press('Escape')
  const bento = page.locator('#products')
  await bento.scrollIntoViewIfNeeded()
  await expect(bento.getByRole('link', { name: /^SMS/ })).toHaveCount(0)
  await expect(bento).not.toContainText('SMS')
  await expect(page.locator('section').first()).not.toContainText('SMS')

  // Pricing: no SMS row or slider in any currency.
  await page.goto('/pricing')
  for (const currency of ['₹ INR', 'AED', '$ USD']) {
    await page.getByRole('radio', { name: currency }).click()
    await expect(page.getByTestId('rate-card')).toContainText('Email')
    await expect(page.getByTestId('rate-card')).not.toContainText(/SMS|per message part/)
  }
  await expect(page.getByTestId('calculator')).not.toContainText('SMS')
  await expect(page.getByRole('slider', { name: /SMS/ })).toHaveCount(0)
})

test('voice is AI calls only: no recorded or text-to-speech calls on the site', async ({ page }) => {
  await page.goto('/products/voice')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await expect(page.locator('main')).toContainText('AI agent')
  await expect(page.locator('body')).not.toContainText(/text-to-speech|recorded message|prerecorded/i)
  await page.goto('/pricing')
  await expect(page.getByTestId('rate-card')).toContainText('AI calling agent')
  await expect(page.getByTestId('rate-card')).not.toContainText(/text-to-speech|recorded/i)
  await expect(page.getByTestId('calculator')).not.toContainText('Voice call minutes')
})

test('voice: India-first copy, only languages that work on live calls', async ({ page }) => {
  await page.goto('/products/voice')
  const main = page.locator('main')
  await expect(main).toContainText('Hindi')
  await expect(main).toContainText('TRAI rules in India')
  // Spanish and Arabic can't take live calls (Sarvam speech): not promised as live languages.
  await expect(main).not.toContainText(/Spanish \(US\)|English or Spanish/)
  // "Coming soon" follows the server switch (VOICE_ENABLED): the badge shows exactly when calls are off.
  const live = await page.evaluate(() => fetch('/api/v1/public/pricing?currency=INR').then((r) => r.json()).then((d) => d.voice_enabled === true))
  await expect(page.getByTestId('product-coming-soon')).toHaveCount(live ? 0 : 1)
})

test('home: India highlights and no WhatsApp claim', async ({ page }) => {
  await page.goto('/')
  const highlights = page.locator('#highlights')
  await highlights.scrollIntoViewIfNeeded()
  await expect(highlights).toContainText('IndiaMART')
  await expect(highlights).toContainText('Hinglish')
  await expect(highlights).toContainText('Booking pages')
  await expect(page.locator('body')).not.toContainText('WhatsApp')
})

test('pricing in AED: toggle, Pro at AED 179 and the UAE note', async ({ page }) => {
  await page.goto('/pricing')
  await page.getByRole('radio', { name: 'AED' }).click()
  await expect(page.getByRole('radio', { name: 'AED' })).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByTestId('plan-pro')).toContainText(/AED\s179/)
  await expect(page.getByTestId('plan-pro')).not.toContainText('GST')
  await expect(page.getByTestId('uae-pricing-note')).toContainText('reverse charge')
  await expect(page.getByTestId('uae-pricing-note')).toContainText('TRN')
})

test('no horizontal scroll at 390px', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  for (const path of ['/', '/products/voice', '/pricing']) {
    await page.goto(path)
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    const sw = await page.evaluate(() => document.documentElement.scrollWidth)
    expect(sw, path).toBeLessThanOrEqual(391)
  }
})

test('renders with reduced motion', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Capture every lead')
  await expect(page.getByTestId('demo-lead-forms')).toBeVisible()
  await page.goto('/products/automation')
  await expect(page.getByTestId('demo-automation')).toBeVisible()
  await page.goto('/pricing')
  await expect(page.getByTestId('plan-pro')).toBeVisible()
})

test('start free opens sign-up', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('link', { name: /Start free/ }).first().click()
  await expect(page).toHaveURL(/\/register$/)
})

test('policy pages: contact, terms, refunds and privacy, linked from the footer', async ({ page }) => {
  await page.goto('/')
  const policies = page.getByRole('navigation', { name: 'Policies' })
  await policies.getByRole('link', { name: 'Refunds & Cancellations' }).click()
  await expect(page).toHaveURL(/\/refund-policy$/)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Refunds & Cancellations')
  await expect(page.getByText(/Indian Rupees \(INR\)/).first()).toBeVisible()

  await page.goto('/contact')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Contact us')
  await expect(page.getByTestId('contact-cards').getByRole('link', { name: 'support@leadorbit.si' })).toBeVisible()
  await expect(page.getByText('Business name')).toBeVisible()

  await page.goto('/terms')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Terms & Conditions')
  await expect(page.locator('#main').getByRole('link', { name: 'Prospect finder' })).toBeVisible()

  await page.goto('/privacy-policy')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Privacy policy')
  // Google's review reads this: the Gmail scope, what it is used for, and the Limited Use statement.
  const mail = page.getByRole('heading', { name: '6. Gmail and Microsoft mailboxes (Outreach)' }).locator('..')
  await expect(mail).toContainText('gmail.send')
  await expect(mail).toContainText('Limited Use requirements')
})

test('the app waits out a deploy instead of showing an error', async ({ page }) => {
  // The web server answers 503 UPDATING while the backend restarts; reads are retried until it is back.
  let calls = 0
  await page.route('**/api/v1/public/pricing**', async (route) => {
    calls += 1
    if (calls <= 2) {
      await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: { code: 'UPDATING', message: 'Lead Orbit is being updated.' } }) })
    } else {
      await route.continue()
    }
  })
  await page.goto('/pricing')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await expect.poll(() => calls, { timeout: 15_000 }).toBeGreaterThanOrEqual(3)
})
