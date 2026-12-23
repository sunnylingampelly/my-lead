import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { BellOff, BellRing } from 'lucide-react'
import { toast } from 'sonner'
import { userApi } from '@/api/services'
import { errorMessage } from '@/api/client'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  currentPushSubscription,
  disablePush,
  enablePush,
  isIos,
  isStandalone,
  pushPermission,
  pushSupported,
  syncPush,
} from '@/lib/pwa'
import { cn } from '@/lib/utils'
import type { EmailAlertCategoryKey, EmailAlertPrefs, PushStatus } from '@/types/api'
import { productName } from '@/lib/brand'

const alertsKey = ['me', 'email-alerts'] as const
const pushKey = ['me', 'push'] as const

/** Account → Email alerts: which in-app notifications are also emailed to you, by category. All on by default.
 * When the platform has web push set up and this browser supports it, the same card turns push on for this device
 * and has a second switch per category for push. */
export function EmailAlertsCard() {
  const qc = useQueryClient()
  const prefs = useQuery({ queryKey: alertsKey, queryFn: userApi.emailAlerts })
  const push = useQuery({ queryKey: pushKey, queryFn: userApi.push, enabled: pushSupported() })
  const [saving, setSaving] = useState<EmailAlertCategoryKey | null>(null)
  const pushOn = !!push.data?.configured && !!push.data.public_key
  const pushPrefs = new Map(push.data?.categories.map((c) => [c.key, c.enabled]))
  // iPhone/iPad Safari has no push in a tab: only in the app added to the Home Screen.
  const iosHint = !pushSupported() && isIos() && !isStandalone()

  // Alert emails link to /account#email-alerts: scroll here once the page has rendered.
  const loaded = !!prefs.data
  useEffect(() => {
    if (loaded && window.location.hash === '#email-alerts') {
      document.getElementById('email-alerts')?.scrollIntoView({ behavior: 'smooth' })
    }
  }, [loaded])

  const toggle = async (key: EmailAlertCategoryKey, enabled: boolean) => {
    setSaving(key)
    try {
      qc.setQueryData<EmailAlertPrefs>(alertsKey, await userApi.updateEmailAlerts({ [key]: enabled }))
      toast.success(enabled ? 'Email alerts turned on' : 'Email alerts turned off')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setSaving(null)
    }
  }

  const togglePush = async (key: EmailAlertCategoryKey, enabled: boolean) => {
    setSaving(key)
    try {
      qc.setQueryData<PushStatus>(pushKey, await userApi.updatePush({ [key]: enabled }))
      toast.success(enabled ? 'Push alerts turned on' : 'Push alerts turned off')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setSaving(null)
    }
  }

  return (
    <Card id="email-alerts">
      <CardHeader>
        <CardTitle>{pushOn ? 'Email and push alerts' : 'Email alerts'}</CardTitle>
        <CardDescription>
          Get an email{pushOn ? ' or a notification on your phone' : ''} when something needs you, even when Lead
          Orbit isn&apos;t open. Alerts always appear in the notification bell too. Repeats about the same lead, task
          or chat are held back for a while.
        </CardDescription>
      </CardHeader>
      {pushOn && push.data?.public_key && <PushDeviceRow publicKey={push.data.public_key} />}
      {iosHint && (
        <p className="border-t px-5 py-3 text-xs text-muted-foreground" data-testid="push-ios-hint">
          On iPhone or iPad, add {productName()} to your Home Screen (Share, then Add to Home Screen) and open it from there
          to get push notifications.
        </p>
      )}
      {prefs.isLoading ? (
        <LoadingRows rows={4} />
      ) : prefs.isError ? (
        <ErrorState error={prefs.error} onRetry={() => prefs.refetch()} />
      ) : (
        <ul className="divide-y border-t">
          {pushOn && (
            <li className="flex items-center gap-4 px-5 py-2 text-xs font-medium text-muted-foreground" aria-hidden>
              <div className="flex-1">Alert</div>
              <div className="w-9 text-center">Email</div>
              <div className="w-9 text-center">Push</div>
            </li>
          )}
          {prefs.data?.categories.map((c) => (
            <li key={c.key} className="flex items-center gap-4 px-5 py-3">
              <div className="min-w-0 flex-1">
                <div id={`email-alert-${c.key}`} className="text-sm font-medium">{c.label}</div>
                <div className="text-xs text-muted-foreground">{c.description}</div>
              </div>
              <Toggle
                checked={c.enabled}
                labelledBy={`email-alert-${c.key}`}
                label={pushOn ? `Email: ${c.label}` : undefined}
                disabled={saving !== null}
                testId={`email-alert-toggle-${c.key}`}
                onChange={(v) => void toggle(c.key, v)}
              />
              {pushOn && (
                <Toggle
                  checked={pushPrefs.get(c.key) ?? true}
                  labelledBy={`email-alert-${c.key}`}
                  label={`Push: ${c.label}`}
                  disabled={saving !== null}
                  testId={`push-alert-toggle-${c.key}`}
                  onChange={(v) => void togglePush(c.key, v)}
                />
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

/** "Push notifications on this device": permission, subscribe/unsubscribe, and the browser-blocked state. */
function PushDeviceRow({ publicKey }: { publicKey: string }) {
  const [subscribed, setSubscribed] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  const [permission, setPermission] = useState(pushPermission)

  useEffect(() => {
    let alive = true
    void currentPushSubscription()
      .then(async (sub) => {
        const on = !!sub && pushPermission() === 'granted'
        if (alive) setSubscribed(on)
        // Keep the server's copy current (the browser may have rotated it, or it was cleaned up).
        if (sub && on) await syncPush(sub).catch(() => undefined)
      })
      .catch(() => alive && setSubscribed(false))
    return () => {
      alive = false
    }
  }, [])

  const turnOn = async () => {
    setBusy(true)
    try {
      await enablePush(publicKey)
      setSubscribed(true)
      toast.success('Push notifications are on for this device')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setPermission(pushPermission())
      setBusy(false)
    }
  }

  const turnOff = async () => {
    setBusy(true)
    try {
      await disablePush()
      setSubscribed(false)
      toast.success('Push notifications are off for this device')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const blocked = permission === 'denied'
  return (
    <div className="flex flex-wrap items-center gap-3 border-t px-5 py-3" data-testid="push-device">
      <div className="flex size-8 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
        {subscribed ? <BellRing className="size-4" /> : <BellOff className="size-4" />}
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-sm font-medium">Push notifications on this device</div>
        <div className="text-xs text-muted-foreground">
          {blocked
            ? `Notifications are blocked for ${productName()} in this browser. Allow them in the browser or phone settings, then reload.`
            : subscribed
              ? 'On. Alerts you turned on for push below appear on this device.'
              : 'Get alerts as notifications on this phone or computer. Each device is turned on separately.'}
        </div>
      </div>
      {subscribed === null ? null : subscribed ? (
        <Button size="sm" variant="outline" loading={busy} onClick={() => void turnOff()} data-testid="push-disable">
          Turn off
        </Button>
      ) : (
        <Button size="sm" loading={busy} disabled={blocked} onClick={() => void turnOn()} data-testid="push-enable">
          Turn on
        </Button>
      )}
    </div>
  )
}

function Toggle({ checked, onChange, labelledBy, label, disabled, testId }: {
  checked: boolean
  onChange: (v: boolean) => void
  labelledBy: string
  /** The switch's own name when a row has more than one (e.g. "Push: Leads"); else the row label names it. */
  label?: string
  disabled?: boolean
  testId?: string
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-labelledby={label ? undefined : labelledBy}
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      data-testid={testId}
      className={cn(
        'relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:opacity-50',
        checked ? 'bg-primary' : 'bg-muted-foreground/30',
      )}
    >
      <span className={cn('inline-block size-4 rounded-full bg-white shadow transition-transform', checked ? 'translate-x-4' : 'translate-x-0.5')} />
    </button>
  )
}
