import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { userApi } from '@/api/services'
import { errorMessage } from '@/api/client'
import { ErrorState, LoadingRows } from '@/components/page'
import { Card, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import type { EmailAlertCategoryKey, EmailAlertPrefs } from '@/types/api'

const alertsKey = ['me', 'email-alerts'] as const

/** Account → Email alerts: which in-app notifications are also emailed to you, by category. All on by default. */
export function EmailAlertsCard() {
  const qc = useQueryClient()
  const prefs = useQuery({ queryKey: alertsKey, queryFn: userApi.emailAlerts })
  const [saving, setSaving] = useState<EmailAlertCategoryKey | null>(null)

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

  return (
    <Card id="email-alerts">
      <CardHeader>
        <CardTitle>Email alerts</CardTitle>
        <CardDescription>
          Get an email when something needs you, even when Lead Orbit isn&apos;t open. Alerts always appear in the
          notification bell too. Repeats about the same lead, task or chat are held back for a while.
        </CardDescription>
      </CardHeader>
      {prefs.isLoading ? (
        <LoadingRows rows={4} />
      ) : prefs.isError ? (
        <ErrorState error={prefs.error} onRetry={() => prefs.refetch()} />
      ) : (
        <ul className="divide-y border-t">
          {prefs.data?.categories.map((c) => (
            <li key={c.key} className="flex items-center gap-4 px-5 py-3">
              <div className="min-w-0 flex-1">
                <div id={`email-alert-${c.key}`} className="text-sm font-medium">{c.label}</div>
                <div className="text-xs text-muted-foreground">{c.description}</div>
              </div>
              <Toggle
                checked={c.enabled}
                labelledBy={`email-alert-${c.key}`}
                disabled={saving !== null}
                testId={`email-alert-toggle-${c.key}`}
                onChange={(v) => void toggle(c.key, v)}
              />
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function Toggle({ checked, onChange, labelledBy, disabled, testId }: {
  checked: boolean
  onChange: (v: boolean) => void
  labelledBy: string
  disabled?: boolean
  testId?: string
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-labelledby={labelledBy}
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
