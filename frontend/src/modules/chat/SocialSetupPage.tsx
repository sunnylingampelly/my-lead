/** Messenger & Instagram: connect a Facebook Page (and the Instagram professional account linked to it) so people's
 *  DMs land in the inbox. Facebook Login once Meta approves Lead Orbit, a test Page until then. */
import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, CheckCircle2, FlaskConical, Inbox, Unplug } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { socialApi, sqk } from '@/api/social'
import { FacebookIcon } from '@/components/icons/FacebookIcon'
import { InstagramIcon } from '@/components/icons/InstagramIcon'
import { MessengerIcon } from '@/components/icons/MessengerIcon'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { timeAgo } from '@/lib/utils'
import type { SocialAccount, SocialOverview } from '@/types/social'
import { productName } from '@/lib/brand'

const RESULT: Record<string, { ok: boolean; text: string }> = {
  connected: { ok: true, text: 'Your Page is connected. New Messenger and Instagram messages will show up in the inbox.' },
  choose_page: { ok: true, text: 'Signed in with Facebook. Choose the Page to connect.' },
  cancelled: { ok: false, text: 'Facebook sign-in was cancelled.' },
  no_pages: { ok: false, text: 'That Facebook account doesn’t manage any Pages. Sign in with an account that is an admin of your Page.' },
  in_use: { ok: false, text: `That Page’s messages already go to another ${productName()} workspace. Disconnect it there first.` },
  invalid_state: { ok: false, text: 'The sign-in link expired. Please try again.' },
  error: { ok: false, text: 'Facebook didn’t complete the connection. Please try again.' },
}

export function SocialSetupPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const api = socialApi(appId)
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [busy, setBusy] = useState<string | null>(null)
  const [disconnecting, setDisconnecting] = useState<SocialAccount | null>(null)
  const write = can('settings.write')
  const result = params.get('social')

  useEffect(() => {
    if (!result) return
    const r = RESULT[result]
    if (r) (r.ok ? toast.success : toast.error)(r.text)
    setParams({}, { replace: true })
  }, [result]) // eslint-disable-line react-hooks/exhaustive-deps

  const on = !!app?.social_dms_enabled
  const ov = useQuery({ queryKey: sqk.overview(appId), queryFn: () => api.overview(), enabled: on })
  const pages = useQuery({ queryKey: sqk.pages(appId), queryFn: () => api.pages(), enabled: !!ov.data?.choosing_page && write })

  const set = (o: SocialOverview) => {
    qc.setQueryData(sqk.overview(appId), o)
    qc.invalidateQueries({ queryKey: sqk.pages(appId) })
  }
  async function act<T>(key: string, fn: () => Promise<T>, after?: (r: T) => void) {
    setBusy(key)
    try {
      const r = await fn()
      after?.(r)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  const header = (
    <PageHeader
      title="Messenger & Instagram"
      description={`Answer Facebook Messenger and Instagram DMs from the ${productName()} inbox.`}
      breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Chat', to: `/apps/${appId}/chat` }, { label: 'Messenger & Instagram' }]}
      actions={<Button variant="outline" asChild><Link to={`/apps/${appId}/chat/inbox`}><Inbox /> Open inbox</Link></Button>}
    />
  )
  if (!on)
    return (
      <div>
        {header}
        <EmptyState icon={MessengerIcon} title="Messenger & Instagram are coming soon" description={`Answering Facebook Messenger and Instagram DMs from the ${productName()} inbox is on its way. We'll let you know when it's ready.`} />
      </div>
    )
  if (ov.isLoading) return <div>{header}<LoadingRows /></div>
  if (ov.isError || !ov.data) return <div>{header}<ErrorState error={ov.error} onRetry={() => ov.refetch()} /></div>
  const o = ov.data

  return (
    <div className="space-y-4">
      {header}
      {o.accounts.map((a) => (
        <Card key={a.id} className="space-y-3 p-4" data-testid="social-account">
          <div className="flex flex-wrap items-center gap-3">
            <span className="flex size-10 items-center justify-center rounded-full bg-[#0866FF]/10"><FacebookIcon className="size-6" /></span>
            <div className="min-w-0 flex-1">
              <p className="flex items-center gap-2 font-medium">
                {a.page_name ?? 'Facebook Page'}
                {a.simulated && <Badge variant="outline">Test Page</Badge>}
                {a.status === 'connected' ? <Badge variant="success">Connected</Badge> : <Badge variant="warning">Needs reconnecting</Badge>}
              </p>
              <p className="text-xs text-muted-foreground">
                {a.ig_username ? <>Instagram <span className="font-medium">@{a.ig_username}</span></> : 'No Instagram professional account linked to this Page'}
                {a.last_message_at ? ` · last message ${timeAgo(a.last_message_at)}` : ''}
              </p>
            </div>
            {write && (
              <Button size="sm" variant="ghost" onClick={() => setDisconnecting(a)}><Unplug /> Disconnect</Button>
            )}
          </div>
          {a.status === 'error' && (
            <p className="flex items-start gap-2 rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-sm text-danger-strong">
              <AlertTriangle className="mt-0.5 size-4 shrink-0" /> Facebook stopped giving Lead Orbit access to this Page{a.last_error ? ` (${a.last_error})` : ''}. Connect it again.
            </p>
          )}
          <div className="grid gap-2 sm:grid-cols-2">
            <ChannelToggle
              icon={<MessengerIcon className="size-5" />}
              label="Messenger"
              hint="Messages to your Facebook Page"
              checked={a.messenger_enabled}
              disabled={!write || busy !== null}
              onChange={(v) => act(`m-${a.id}`, () => api.setChannels(a.id, { messenger_enabled: v }), set)}
            />
            <ChannelToggle
              icon={<InstagramIcon className="size-5" />}
              label="Instagram"
              hint={a.ig_username ? `DMs to @${a.ig_username}` : 'Link an Instagram professional account to the Page in Meta Business Suite, then reconnect'}
              checked={a.instagram_enabled && !!a.ig_username}
              disabled={!write || busy !== null || !a.ig_username}
              onChange={(v) => act(`i-${a.id}`, () => api.setChannels(a.id, { instagram_enabled: v }), set)}
            />
          </div>
          {a.simulated && can('social.reply') && (
            <div className="flex flex-wrap items-center gap-2 rounded-md bg-muted/40 p-3 text-sm">
              <FlaskConical className="size-4 text-muted-foreground" />
              <span className="flex-1 text-muted-foreground">Try it: pretend someone sent your Page a message.</span>
              <Button size="sm" variant="outline" loading={busy === `sm-${a.id}`} data-testid="simulate-messenger"
                onClick={() => act(`sm-${a.id}`, () => api.simulate(a.id, { channel: 'messenger', text: 'Hi! Is this still available? What is the price?' }), (r) => navigate(`/apps/${appId}/chat/inbox?s=${r.conversation_id}`))}>
                <MessengerIcon /> Messenger message
              </Button>
              <Button size="sm" variant="outline" loading={busy === `si-${a.id}`} data-testid="simulate-instagram"
                onClick={() => act(`si-${a.id}`, () => api.simulate(a.id, { channel: 'instagram', text: 'Loved your latest post 😍 Do you deliver to Pune?' }), (r) => navigate(`/apps/${appId}/chat/inbox?s=${r.conversation_id}`))}>
                <InstagramIcon /> Instagram DM
              </Button>
            </div>
          )}
        </Card>
      ))}

      {o.choosing_page && write ? (
        <Card className="space-y-2 p-4">
          <p className="text-sm font-medium">Choose the Page to connect</p>
          {pages.isLoading ? (
            <p className="text-sm text-muted-foreground">Loading your Pages…</p>
          ) : (
            <ul className="divide-y rounded-lg border">
              {pages.data?.map((p) => (
                <li key={p.id} className="flex items-center gap-3 px-3 py-2.5">
                  <FacebookIcon className="size-5" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm">{p.name}</p>
                    <p className="truncate text-xs text-muted-foreground">{p.ig_username ? `Instagram @${p.ig_username}` : 'No Instagram account linked'}</p>
                  </div>
                  {p.in_use ? (
                    <span className="text-xs text-muted-foreground">Used by another workspace</span>
                  ) : (
                    <Button size="sm" loading={busy === p.id} onClick={() => act(p.id, () => api.choosePage(p.id), (r) => (set(r), toast.success(`Connected ${p.name}`)))}>
                      Use this Page
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      ) : (
        <Card className="p-4">
          <div className="flex items-start gap-3">
            <span className="flex shrink-0 gap-1">
              <MessengerIcon className="size-8" />
              <InstagramIcon className="size-8" />
            </span>
            <div className="min-w-0 flex-1 space-y-1">
              <p className="font-medium">{o.accounts.length ? 'Connect another Page' : 'Connect your Facebook Page'}</p>
              <p className="text-sm text-muted-foreground">
                Messages to your Page on Messenger, and DMs to the Instagram professional account linked to it, arrive in the inbox next to website chats and emails.
                People who share an email or phone number become contacts automatically. There is no extra charge for these messages.
              </p>
            </div>
          </div>
          {write && (
            <div className="mt-4 flex flex-wrap gap-2">
              {o.live ? (
                <Button className="bg-[#0866FF] text-white hover:bg-[#0756d8]" loading={busy === 'connect'} data-testid="social-facebook-login"
                  onClick={() => act('connect', () => api.connect(), (r) => (window.location.href = r.url))}>
                  <FacebookIcon color="#fff" /> Connect with Facebook
                </Button>
              ) : (
                <>
                  <Button variant="outline" loading={busy === 'test'} data-testid="social-test-page"
                    disabled={o.accounts.some((a) => a.simulated)}
                    onClick={() => act('test', () => api.connectTest(), (r) => (set(r), toast.success('Test Page connected')))}>
                    <FlaskConical /> Use a test Page
                  </Button>
                  <p className="basis-full text-xs text-muted-foreground">Connecting real Facebook Pages is switched on once Meta approves Lead Orbit. Until then, a test Page lets you try everything.</p>
                </>
              )}
            </div>
          )}
          {!write && <p className="mt-3 text-xs text-muted-foreground">Ask an admin to connect your Page.</p>}
        </Card>
      )}

      <Card className="space-y-1 p-4 text-sm text-muted-foreground">
        <p className="flex items-center gap-1.5 font-medium text-foreground"><CheckCircle2 className="size-4" /> Meta’s reply rules</p>
        <p>You can reply freely for 24 hours after a person’s last message. From 24 hours to 7 days, replies go out as a person answering (no promotions). After 7 days, wait for them to write again.</p>
      </Card>

      <ConfirmDialog
        open={!!disconnecting}
        onOpenChange={(v) => !v && setDisconnecting(null)}
        title={`Disconnect ${disconnecting?.page_name ?? 'this Page'}?`}
        description="New Messenger and Instagram messages will stop coming in. Past conversations stay in the inbox."
        confirmLabel="Disconnect"
        destructive
        loading={busy === 'disconnect'}
        onConfirm={() => disconnecting && act('disconnect', () => api.disconnect(disconnecting.id), (r) => (set(r), setDisconnecting(null), toast.success('Disconnected')))}
      />
    </div>
  )
}

function ChannelToggle({ icon, label, hint, checked, disabled, onChange }: { icon: React.ReactNode; label: string; hint: string; checked: boolean; disabled: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-70">
      {icon}
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium">{label}</span>
        <span className="block text-xs text-muted-foreground">{hint}</span>
      </span>
      <input type="checkbox" className="mt-1 size-4 accent-primary" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} aria-label={`Receive ${label} messages`} />
    </label>
  )
}
