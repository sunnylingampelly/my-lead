import { expect, test } from '@playwright/test'
import { createOrgAndApp, navTo, pickTime, registerAndVerify, uniqueEmail } from './helpers'

// Set SHOTS=<dir> to save screenshots of the main voice screens for visual review.
const shot = async (page: import('@playwright/test').Page, name: string) => {
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}.png`, fullPage: true })
}

test('India voice: managed numbers, AI calls only, an AI agent, a campaign, outcomes, opt-out and the call log', async ({ page, browser }) => {
  test.setTimeout(240_000)
  const tag = String(Date.now()).slice(-5)
  await registerAndVerify(page, 'Vani Voice', uniqueEmail('voice'))
  await createOrgAndApp(page, 'Chai Calls', 'Chai Voice')

  // Contacts with consent to calls: one answers, one never answers, one presses 9.
  const priya = `+9198765${tag}`
  await navTo(page, 'Import')
  const csv = ['Name,Phone', `Priya Nair,${priya}`, 'Arun Das,+919876500000', 'Meera Iyer,+919876599999'].join('\n')
  await page.getByTestId('import-file').setInputFiles({ name: 'phones.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) })
  await page.getByRole('button', { name: /Validate/ }).click()
  await page.getByRole('button', { name: 'Continue' }).click()
  await page.getByRole('checkbox', { name: 'Voice calls', exact: true }).check()
  await page.getByLabel('Where was consent collected?').fill('Loyalty sign-up desk')
  await page.getByLabel('Consent evidence').fill('Signed loyalty forms')
  await page.getByRole('checkbox', { name: /I confirm/ }).check()
  await page.getByRole('button', { name: 'Start import' }).click()
  await expect(page.getByTestId('import-status')).toHaveText('Import complete', { timeout: 30_000 })

  // Quiet hours away from "now" (India time) so calls go out immediately.
  const now = new Date()
  const istHour = (now.getUTCHours() + 5 + (now.getUTCMinutes() + 30 >= 60 ? 1 : 0)) % 24
  const hh = (h: number) => `${String(h % 24).padStart(2, '0')}:00`
  await navTo(page, 'Settings')
  await page.getByRole('tab', { name: 'Delivery' }).click()
  await pickTime(page, page.getByLabel('Quiet hours start'), hh(istHour + 3))
  await pickTime(page, page.getByLabel('Quiet hours end'), hh(istHour + 4))
  await page.getByRole('button', { name: 'Save settings' }).click()
  await expect(page.getByRole('button', { name: 'Save settings' })).toBeDisabled()

  // India requires a DLT entity registration for calls.
  await page.goto(`/apps/${page.url().match(/\/apps\/([^/?#]+)/)![1]}/voice/registration`)
  await page.getByLabel('Principal Entity ID').fill('1101456789012345678')
  await page.getByRole('checkbox', { name: 'Confirm registration' }).check()
  await page.getByRole('button', { name: 'Save registration' }).click()
  await expect(page.getByTestId('registration-confirmed')).toBeVisible()

  // Phone numbers are Lead Orbit's job: nothing to get, choose or pay for, and no page for it.
  await navTo(page, 'AI calls')
  await expect(page.getByTestId('voice-setup')).not.toContainText('phone number')
  await expect(page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Phone numbers' })).toHaveCount(0)
  const appId = page.url().match(/\/apps\/([^/?#]+)/)![1]
  await page.goto(`/apps/${appId}/voice/numbers`)
  await expect(page).toHaveURL(new RegExp(`/apps/${appId}/voice$`))

  // Voice campaigns are AI calls only: no audio library, and old links lead to the voice overview.
  await expect(page.getByTestId('voice-setup')).toContainText('Create and activate an AI calling agent')
  await expect(page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Audio library' })).toHaveCount(0)
  await page.goto(`/apps/${appId}/voice/audio`)
  await expect(page).toHaveURL(new RegExp(`/apps/${appId}/voice$`))

  // A campaign before there is an agent: the AI agent step says how to get one; no recording or text-to-speech.
  await page.getByRole('button', { name: 'New voice campaign' }).first().click()
  await expect(page.getByLabel('Campaign name')).toBeVisible()
  await page.getByRole('button', { name: /Next: AI agent/ }).click()
  await expect(page.getByTestId('no-agents')).toContainText('You don’t have an AI agent yet')
  await expect(page.getByTestId('message-type-tts')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Text to speech' })).toHaveCount(0)
  await expect(page.getByText('Introduction')).toHaveCount(0)

  // ---------------------------------------------------------------- AI agent
  // Create from a template, test it in the browser (simulated without an API key), teach it a rule.
  await navTo(page, 'Calling agents')
  await page.getByTestId('new-agent').click()
  const na = page.getByRole('dialog')
  await expect(na.getByRole('radio', { name: /Lead qualification/ })).toHaveAttribute('aria-checked', 'true')
  await na.getByLabel('Agent name').fill('Maya')
  await na.getByTestId('create-agent').click()
  await expect(page.getByRole('heading', { name: 'Maya', exact: true })).toBeVisible()
  await expect(page.getByTestId('agent-status')).toHaveText('Draft')
  const chat = page.getByTestId('chat')
  await expect(chat.getByTestId('chat-agent').first()).toContainText('this is Maya calling from')
  await expect(page.getByTestId('simulated-badge')).toBeVisible()
  await page.getByLabel('Your reply').fill('Hi, who is this?')
  await page.getByRole('button', { name: 'Send' }).click()
  await expect(chat.getByTestId('chat-agent')).toHaveCount(2)
  await expect(chat.getByTestId('chat-user')).toHaveText('Hi, who is this?')
  await page.getByLabel('Your reply').fill("Yes, I'm interested. Call me back tomorrow.")
  await page.getByRole('button', { name: 'Send' }).click()
  await expect(chat.getByTestId('chat-agent')).toHaveCount(3)
  await page.getByTestId('evaluate').click()
  await expect(page.getByTestId('evaluation')).toContainText('Simulated summary')
  await expect(page.getByTestId('evaluation')).toContainText('Interest: Hot')
  await expect(page.getByTestId('evaluation')).toContainText('Timeline')
  await page.getByLabel('Add this as a rule').fill('Always offer a free tasting at our store.')
  await page.getByTestId('add-rule-button').click()
  await expect(page.getByLabel('Instructions')).toHaveValue(/- Always offer a free tasting at our store\.$/)
  await page.getByTestId('save-agent').click()
  await expect(page.getByTestId('save-agent')).toBeDisabled()
  await page.getByRole('button', { name: 'Restart conversation' }).click()
  await expect(chat.getByTestId('chat-agent')).toHaveCount(1)
  await page.getByTestId('toggle-agent').click()
  await expect(page.getByTestId('agent-status')).toHaveText('Active')

  // A campaign where the AI agent holds the conversation.
  await navTo(page, 'Call campaigns')
  await page.getByRole('button', { name: 'New voice campaign' }).first().click()
  await expect(page.getByLabel('Campaign name')).toBeVisible()
  await page.getByLabel('Campaign name').fill('Chai AI follow-up')
  await page.getByRole('radio', { name: 'Transactional', exact: true }).click()
  await expect(page.getByTestId('managed-number-note')).toBeVisible()
  await page.getByRole('button', { name: /Next: AI agent/ }).click()
  await page.getByRole('radio', { name: 'Maya' }).check()
  await expect(page.getByTestId('ai-price')).toContainText('₹8.23 per started minute')
  await expect(page.getByTestId('script-preview')).toContainText('this is Maya calling from')
  await page.getByRole('button', { name: /Next: Audience/ }).click()
  await page.getByText('All reachable contacts').click()
  await expect(page.getByTestId('eligible-count')).toHaveText('3')
  await page.getByRole('button', { name: /Next: Review/ }).click()
  await expect(page.getByTestId('cost-estimate')).toContainText('AI rate')
  // A test call to your own phone first: the agent calls, and the result shows right here (simulated).
  const tc = page.getByTestId('test-call')
  await tc.getByLabel('Your phone number').fill('+919876511122')
  await tc.getByTestId('test-call-start').click()
  await expect(tc.getByTestId('test-call-status')).toContainText('Call finished', { timeout: 30_000 })
  await expect(tc.getByTestId('test-call-status')).toContainText('Simulated')
  await shot(page, 'v2b-test-call')
  await expect(page.getByRole('link', { name: /chat with the agent in your browser/ })).toBeVisible()
  await expect(page.getByTestId('launch')).toBeEnabled()
  await page.getByTestId('launch').click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Start calling' }).click()

  // Report: Priya answered, Meera asked to stop (opted out), Arun never answers and waits for a retry.
  await expect(page.getByRole('heading', { name: 'Chai AI follow-up', level: 1 })).toBeVisible()
  await expect(page.getByText('Simulation mode.')).toBeVisible()
  await expect(page.getByTestId('outcomes')).toContainText('Answered', { timeout: 20_000 })
  await expect(page.getByTestId('report-kpis')).toContainText('Opted out1')
  await expect(page.getByTestId('waiting-banner')).toContainText('1 call will be retried')
  await expect(page.getByText(/AI agent “Maya”/)).toBeVisible()
  await shot(page, 'v3-report')

  // The simulated calls are in the development call log.
  const log = await browser.newPage()
  await log.goto('/dev/calls')
  await expect(log.getByTestId('call-log')).toContainText('this is Maya calling from')
  await log.close()

  // The call log: open an AI call and read the transcript, summary and captured fields.
  const aiCall = page.getByTestId('view-call').filter({ hasText: 'Simulated summary' }).first()
  await expect(aiCall).toBeVisible({ timeout: 30_000 })
  await aiCall.click()
  const detail = page.getByTestId('call-detail')
  await expect(detail.getByTestId('transcript')).toContainText('this is Maya calling from')
  await expect(detail.getByTestId('call-summary')).toContainText('Simulated summary')
  await expect(detail).toContainText('Captured')
  await shot(page, 'v4-ai-call')
  // The contact's CRM timeline has the AI call with a link back to it.
  await detail.getByRole('link', { name: 'Open contact' }).click()
  await page.getByRole('tab', { name: /CRM|Activity/ }).first().click()
  await expect(page.getByTestId('timeline-ai-call').first()).toContainText('Simulated summary')
  await expect(page.getByTestId('timeline-ai-call').first().getByRole('link', { name: 'View call' })).toBeVisible()
})
