import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test, type Page } from '@playwright/test'
import { createOrgAndApp, PASSWORD, uniqueEmail, watchErrors } from './helpers'

const backend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../backend')
const python = path.join(backend, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python')

/** A verified account made straight in the dev database: no email is sent (works whatever the email mode). */
function verifiedUser(email: string, name: string) {
  const code = `
import sys
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import User
from app.utils.time import utcnow
with SessionLocal() as db:
    db.add(User(email=sys.argv[1], full_name=sys.argv[2], password_hash=hash_password(sys.argv[3]), email_verified_at=utcnow()))
    db.commit()
`
  execFileSync(python, ['-c', code, email, name, PASSWORD], { cwd: backend })
}

// Two real Chromium browsers with fake cameras and microphones: the WebRTC call between them must connect and show
// each other's video (peer to peer on this machine; the API only relays the set-up messages).
test.use({
  launchOptions: { args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] },
  permissions: ['camera', 'microphone'],
})

async function remoteVideoPlaying(page: Page) {
  await expect
    .poll(
      async () =>
        page.evaluate(() => {
          const videos = [...document.querySelectorAll('video')] as HTMLVideoElement[]
          const remote = videos.find((v) => !v.muted)
          return remote ? remote.videoWidth : 0
        }),
      { timeout: 30_000 },
    )
    .toBeGreaterThan(0)
}

test('host and guest meet in a Lead Orbit Meet room', async ({ page, browser }) => {
  const errors = watchErrors(page)
  const email = uniqueEmail('meet')
  verifiedUser(email, 'Meera Host')
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await createOrgAndApp(page, 'Meet Clinic', 'Clinic')
  const appId = new URL(page.url()).pathname.split('/')[2]

  await page.goto(`/apps/${appId}/meetings`)
  await page.getByTestId('meeting-new').click()
  await page.getByLabel('Title').fill('Smile consultation')
  await page.getByTestId('meeting-create').click()
  const link = await page.locator('input[readonly]').inputValue()
  expect(link).toMatch(/\/m\/[A-Za-z0-9_-]+$/)

  // The host joins from the app.
  await page.getByRole('link', { name: 'Join now' }).click()
  await page.getByTestId('meet-join').click()
  await expect(page.getByText('Waiting for the other person to join…')).toBeVisible()

  // The guest joins from the link, in another browser on a phone-sized screen, without an account.
  const guestCtx = await browser.newContext({ permissions: ['camera', 'microphone'], viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
  const guest = await guestCtx.newPage()
  await guest.goto(new URL(link).pathname)
  await expect(guest.getByRole('heading', { name: 'Smile consultation' })).toBeVisible()
  await expect(guest.getByTestId('meet-brand')).toContainText('Meet Clinic')
  await guest.getByLabel('Your name').fill('Ravi Guest')
  await guest.getByTestId('meet-join').click()

  await remoteVideoPlaying(page)
  await remoteVideoPlaying(guest)
  await expect(page.getByText('Ravi Guest')).toBeVisible()
  if (process.env.MEET_SHOTS) await page.screenshot({ path: 'test-results/meet-host-in-call.png' })

  // Chat goes both ways, and each person sees their own messages too.
  await guest.getByRole('button', { name: 'Chat', exact: true }).click()
  await guest.getByLabel('Message').fill('Hello doctor')
  await guest.getByRole('button', { name: 'Send' }).click()
  await expect(guest.getByTestId('meet-chat').getByText('Hello doctor')).toBeVisible()
  await page.getByRole('button', { name: 'Chat', exact: true }).click()
  await expect(page.getByText('Hello doctor')).toBeVisible()
  await page.getByLabel('Message').fill('Hi Ravi')
  await page.getByRole('button', { name: 'Send' }).click()
  await expect(page.getByTestId('meet-chat').getByText('Hi Ravi')).toBeVisible()
  await expect(guest.getByTestId('meet-chat').getByText('Hi Ravi')).toBeVisible()
  if (process.env.MEET_SHOTS) await guest.screenshot({ path: 'test-results/meet-guest-phone-chat.png' })
  await guest.getByRole('button', { name: 'Close chat' }).click() // on a phone the chat covers the video

  // The camera, microphone and speaker can be changed during the call.
  await page.getByRole('button', { name: 'Camera, microphone and speaker' }).click()
  await expect(page.getByTestId('meet-devices').getByText('Camera')).toBeVisible()
  await page.getByRole('button', { name: 'Close', exact: true }).click()

  // Recording needs the guest's consent: asked, agreed, then both see that it's on.
  await page.getByTestId('meet-record').click()
  await expect(page.getByText('Asking everyone to agree to recording')).toBeVisible()
  await expect(guest.getByRole('dialog', { name: 'Meera Host wants to record this meeting' })).toBeVisible()
  await guest.getByTestId('consent-accept').click()
  await expect(page.getByText('Recording audio for meeting notes')).toBeVisible()
  await expect(guest.getByText('Recording audio for meeting notes')).toBeVisible()
  await page.getByTestId('meet-record').click() // stop
  await expect(page.getByText('Recording audio for meeting notes')).toBeHidden()

  // The guest leaves: the host is back to waiting.
  await guest.getByTestId('meet-leave').click()
  await expect(guest.getByText('You left the meeting.')).toBeVisible()
  await expect(page.getByText('Waiting for the other person to join…')).toBeVisible({ timeout: 15_000 })

  // The guest comes back, and the host ends the meeting for everyone.
  await guest.goto(new URL(link).pathname)
  await guest.getByLabel('Your name').fill('Ravi Guest')
  await guest.getByTestId('meet-join').click()
  await remoteVideoPlaying(page)
  await page.getByTestId('meet-end').click()
  await page.getByTestId('meet-end-confirm').click()
  await expect(page.getByText('You ended the meeting for everyone.')).toBeVisible()
  await expect(guest.getByText('The host ended the meeting.')).toBeVisible({ timeout: 15_000 })
  await guestCtx.close()
  expect(errors()).toEqual([])
})
