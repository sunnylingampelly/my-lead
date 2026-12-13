/** WhatsApp > Setup: connect the business's WhatsApp number (Meta sign-up, or a test number), see its health, and
 *  disconnect. Meta sends the browser back here with ?connect=<result>. */
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, CheckCircle2, Copy, FlaskConical, Info, Plug, Unplug, X } from 'lucide-react'
import { WhatsAppIcon } from '@/components/icons/WhatsAppIcon'
import { ApiError, errorMessage } from '@/api/client'
import { useWhatsAppStatus, whatsappApi, wqk } from '@/api/whatsapp'
import { ErrorState, FullPageSpinner, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn, formatDate } from '@/lib/utils'
import { WhatsAppOff } from './components'

/** The results accounts.callback sends back (?connect=...). */
const CONNECT_RESULT: Record<string, { ok: boolean; text: string }> = {
  connected: { ok: true, text: 'Your WhatsApp number is connected.' },
  cancelled: { ok: false, text: 'Connecting was cancelled. Try again when you are ready.' },
  no_account: { ok: false, text: 'We couldn’t find a WhatsApp Business account in what you shared with Meta. Try again and pick your business account.' },
  no_number: { ok: false, text: 'Your WhatsApp Business account has no phone number yet. Add one in Meta, then connect again.' },
  invalid_state: { ok: false, text: 'That sign-in link expired or was opened in another browser. Start again from this page.' },
  error: { ok: false, text: 'Meta returned an error while connecting. Please try again in a few minutes.' },
}

const QUALITY: Record<string, { label: string; variant: 'success' | 'warning' | 'destructive' | 'secondary' }> = {
  GREEN: { label: 'High', variant: 'success' },
  YELLOW: { label: 'Medium', variant: 'warning' },
  RED: { label: 'Low', variant: 'destructive' },
}

const LIMIT: Record<string, string> = {
  TIER_50: '50 people a day',
  TIER_250: '250 people a day',
  TIER_1K: '1,000 people a day',
  TIER_10K: '10,000 people a day',
  TIER_100K: '100,000 people a day',
  TIER_UNLIMITED: 'Unlimited',
}

export function WhatsAppSetupPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const api = whatsappApi(appId)
  const qc = useQueryClient()
  const status = useWhatsAppStatus(appId, !!app?.whatsapp_enabled)
  const [params, setParams] = useSearchParams()
  const [busy, setBusy] = useState<'meta' | 'test' | 'off' | null>(null)
  const [confirmOff, setConfirmOff] = useState(false)
  const [metaMissing, setMetaMissing] = useState(false)
  const result = params.get('connect')
  const manage = can('settings.write')

  useEffect(() => {
    if (result === 'connected') qc.invalidateQueries({ queryKey: wqk.all(appId) })
  }, [result, qc, appId])

  if (!app?.whatsapp_enabled) return <WhatsAppOff />
  if (status.isLoading) return <FullPageSpinner />
  if (status.isError || !status.data) return <ErrorState error={status.error} onRetry={() => status.refetch()} />
  const s = status.data
  const a = s.connected ? s.account : null

  const refresh = () => qc.invalidateQueries({ queryKey: wqk.all(appId) })
  const connectMeta = async () => {
    setBusy('meta')
    try {
      const { url } = await api.connect()
      window.location.href = url
    } catch (e) {
      if (e instanceof ApiError && e.code === 'META_NOT_CONFIGURED') setMetaMissing(true)
      else toast.error(errorMessage(e))
      setBusy(null)
    }
  }
  const connectTest = async () => {
    setBusy('test')
    try {
      await api.connectTest()
      toast.success('Test number connected. Try the inbox and templates.')
      refresh()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  const disconnect = async () => {
    setBusy('off')
    try {
      await api.disconnect()
      toast.success('WhatsApp disconnected')
      setConfirmOff(false)
      refresh()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  const banner = result ? (CONNECT_RESULT[result] ?? { ok: false, text: 'Connecting didn’t finish. Please try again.' }) : null

  return (
    <div className="space-y-6">
      <PageHeader
        title="WhatsApp setup"
        description="Connect your WhatsApp Business number to chat with leads and send approved messages."
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app.name, to: `/apps/${appId}` }, { label: 'WhatsApp', to: `/apps/${appId}/whatsapp` }, { label: 'Setup' }]}
      />

      {banner && (
        <div
          role="status"
          data-testid="connect-result"
          className={cn('flex items-start gap-2 rounded-lg border px-4 py-3 text-sm', banner.ok ? 'border-success-border bg-success-soft text-success-strong' : 'border-warning-border bg-warning-soft text-warning-strong')}
        >
          {banner.ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0" /> : <AlertTriangle className="mt-0.5 size-4 shrink-0" />}
          <span className="flex-1">{banner.text}</span>
          <button
            type="button"
            aria-label="Dismiss"
            onClick={() => {
              const next = new URLSearchParams(params)
              next.delete('connect')
              setParams(next, { replace: true })
            }}
          >
            <X className="size-4" />
          </button>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <WhatsAppIcon className="size-5 text-primary" /> Your WhatsApp number
            </CardTitle>
            <CardDescription>{a ? 'Messages to and from this number appear in the WhatsApp inbox.' : 'No number connected yet.'}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {a ? (
              <>
                <dl className="grid gap-4 text-sm sm:grid-cols-2" data-testid="wa-account">
                  <div>
                    <dt className="text-xs text-muted-foreground">Number</dt>
                    <dd className="flex flex-wrap items-center gap-2 font-medium">
                      {a.display_phone ?? '—'}
                      {a.simulated && (
                        <Badge variant="warning">
                          <FlaskConical className="size-3" /> Test number
                        </Badge>
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Business name shown to people</dt>
                    <dd className="font-medium">{a.verified_name ?? '—'}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Quality rating</dt>
                    <dd>{a.quality_rating ? <Badge variant={QUALITY[a.quality_rating]?.variant ?? 'secondary'}>{QUALITY[a.quality_rating]?.label ?? a.quality_rating}</Badge> : '—'}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Messaging limit (new people)</dt>
                    <dd className="font-medium">{a.messaging_limit ? (LIMIT[a.messaging_limit] ?? a.messaging_limit) : '—'}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Connected</dt>
                    <dd>
                      {formatDate(a.connected_at)}
                      {a.connected_by && <span className="text-muted-foreground"> by {a.connected_by}</span>}
                    </dd>
                  </div>
                </dl>
                {a.last_error && (
                  <p className="flex items-start gap-2 rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-sm text-danger-strong">
                    <AlertTriangle className="mt-0.5 size-4 shrink-0" /> {a.last_error}
                  </p>
                )}
                {a.simulated && (
                  <p className="rounded-md bg-muted/60 px-3 py-2 text-xs text-muted-foreground">
                    A test number never reaches real phones. Use the test tools in the{' '}
                    <Link className="font-medium text-primary hover:underline" to={`/apps/${appId}/whatsapp`}>
                      inbox
                    </Link>{' '}
                    to pretend someone wrote to you, then connect your real number with Meta when you are ready.
                  </p>
                )}
                {manage && (
                  <div className="flex flex-wrap gap-2">
                    {a.simulated && s.configured && (
                      <Button onClick={connectMeta} loading={busy === 'meta'}>
                        <Plug /> Connect your real number
                      </Button>
                    )}
                    <Button variant="outline" className="text-destructive" onClick={() => setConfirmOff(true)} data-testid="wa-disconnect">
                      <Unplug /> Disconnect
                    </Button>
                  </div>
                )}
              </>
            ) : manage ? (
              <div className="space-y-3">
                <p className="text-sm text-muted-foreground">
                  You’ll sign in with Facebook, choose (or create) your WhatsApp Business account and pick the number to use. It takes about five minutes.
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button onClick={connectMeta} loading={busy === 'meta'} data-testid="wa-connect-meta">
                    <Plug /> Connect with Meta
                  </Button>
                  {!s.live && (
                    <Button variant="outline" onClick={connectTest} loading={busy === 'test'} data-testid="wa-connect-test">
                      <FlaskConical /> Use a test number
                    </Button>
                  )}
                </div>
                {metaMissing && (
                  <p className="flex items-start gap-2 rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong" data-testid="meta-not-configured">
                    <Info className="mt-0.5 size-4 shrink-0" />
                    Connecting real numbers isn’t ready on Lead Orbit yet. Use a test number to try everything in the meantime.
                  </p>
                )}
              </div>
            ) : (
              <p className="text-sm text-muted-foreground">Ask an admin of this application to connect the WhatsApp number.</p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>How it works</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="space-y-3 text-sm">
              <li>
                <span className="font-medium">You pay Meta for messages directly.</span>{' '}
                <span className="text-muted-foreground">Meta bills your business for the template messages you send.</span>
              </li>
              <li>
                <span className="font-medium">Lead Orbit adds a small fee per template message</span>{' '}
                <span className="text-muted-foreground">from your wallet. Replies inside the 24-hour window have no Lead Orbit fee.</span>
              </li>
              <li>
                <span className="font-medium">24-hour reply window.</span>{' '}
                <span className="text-muted-foreground">After someone writes to you, you can reply freely for 24 hours. After that, only an approved template can be sent.</span>
              </li>
              <li>
                <span className="font-medium">Marketing needs an opt-in.</span>{' '}
                <span className="text-muted-foreground">Promotions go only to people who agreed to WhatsApp messages. Anyone who replies STOP is opted out automatically.</span>
              </li>
            </ul>
          </CardContent>
        </Card>
      </div>

      {manage && (
        <details className="rounded-lg border bg-card px-4 py-3 text-sm" data-testid="wa-advanced">
          <summary className="cursor-pointer font-medium">Advanced: webhook address</summary>
          <p className="mt-2 text-muted-foreground">Lead Orbit sets this up for you when you connect with Meta. You only need it if Meta support asks for it.</p>
          <div className="mt-2 flex items-center gap-2">
            <code className="min-w-0 flex-1 truncate rounded bg-muted px-2 py-1 font-mono text-xs">{s.webhook_url}</code>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                navigator.clipboard
                  .writeText(s.webhook_url)
                  .then(() => toast.success('Copied'))
                  .catch(() => toast.error('Couldn’t copy. Select the address and copy it.'))
              }}
            >
              <Copy /> Copy
            </Button>
          </div>
        </details>
      )}

      <ConfirmDialog
        open={confirmOff}
        onOpenChange={setConfirmOff}
        title="Disconnect WhatsApp?"
        description="You won’t receive or send WhatsApp messages until you connect again. Conversations and templates are kept."
        confirmLabel="Disconnect"
        destructive
        loading={busy === 'off'}
        onConfirm={disconnect}
      />
    </div>
  )
}
