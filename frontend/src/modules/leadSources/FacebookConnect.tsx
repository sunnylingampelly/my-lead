/** Facebook & Instagram lead ads: connect a Facebook Page (Facebook Login, or a test Page before Meta approves the
 *  app), choose which lead forms to accept, fetch recent leads, and on a test Page pretend a lead arrived. */
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, CheckCircle2, Download, FlaskConical, Unplug } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { leadSourcesApi, lsk } from '@/api/leadSources'
import { FacebookIcon } from '@/components/icons/FacebookIcon'
import { InstagramIcon } from '@/components/icons/InstagramIcon'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Badge } from '@/components/ui/misc'
import { formatDateTime, timeAgo } from '@/lib/utils'
import type { FacebookPageInfo, LeadSource } from '@/types/leadSources'
import { productName } from '@/lib/brand'

const RESULT: Record<string, { ok: boolean; text: string }> = {
  connected: { ok: true, text: 'Your Facebook Page is connected. New leads will arrive within seconds.' },
  choose_page: { ok: true, text: 'Signed in with Facebook. Choose the Page your lead ads run on.' },
  cancelled: { ok: false, text: 'Facebook sign-in was cancelled.' },
  no_pages: { ok: false, text: 'That Facebook account doesn’t manage any Pages. Sign in with an account that is an admin of your Page.' },
  in_use: { ok: false, text: `That Page already sends its leads to another ${productName()} lead source. Disconnect it there first.` },
  invalid_state: { ok: false, text: 'The sign-in link expired. Please try again.' },
  error: { ok: false, text: 'Facebook didn’t complete the connection. Please try again.' },
}

export function FacebookConnect({ appId, source, write }: { appId: string; source: LeadSource; write: boolean }) {
  const fb = source.facebook as FacebookPageInfo
  const api = leadSourcesApi(appId)
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [busy, setBusy] = useState<string | null>(null)
  const [confirm, setConfirm] = useState(false)
  const result = params.get('facebook')

  useEffect(() => {
    if (!result) return
    const r = RESULT[result]
    if (r) (r.ok ? toast.success : toast.error)(r.text)
    const next = new URLSearchParams(params)
    next.delete('facebook')
    setParams(next, { replace: true })
  }, [result]) // eslint-disable-line react-hooks/exhaustive-deps

  const pages = useQuery({ queryKey: [...lsk.source(appId, source.id), 'fb-pages'], queryFn: () => api.fbPages(source.id), enabled: fb.choosing_page && write })
  const forms = useQuery({ queryKey: [...lsk.source(appId, source.id), 'fb-forms'], queryFn: () => api.fbForms(source.id), enabled: fb.connected })

  const set = (s: LeadSource) => {
    qc.setQueryData(lsk.source(appId, source.id), s)
    qc.invalidateQueries({ queryKey: lsk.all(appId) })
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

  if (!fb.connected) {
    return (
      <div className="space-y-4" data-testid="facebook-connect">
        {fb.status === 'error' && (
          <p className="flex items-start gap-2 rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-sm text-danger-strong">
            <AlertTriangle className="mt-0.5 size-4 shrink-0" /> Facebook stopped giving Lead Orbit access to {fb.page_name ?? 'your Page'}
            {fb.last_error ? ` (${fb.last_error})` : ''}. Connect it again.
          </p>
        )}
        {fb.choosing_page && write ? (
          <div className="space-y-2">
            <p className="text-sm font-medium">Choose the Page your lead ads run on</p>
            {pages.isLoading ? (
              <p className="text-sm text-muted-foreground">Loading your Pages…</p>
            ) : (
              <ul className="divide-y rounded-lg border">
                {pages.data?.map((p) => (
                  <li key={p.id} className="flex items-center gap-3 px-3 py-2.5">
                    <FacebookIcon className="size-5" />
                    <span className="min-w-0 flex-1 truncate text-sm">{p.name}</span>
                    {p.in_use ? (
                      <span className="text-xs text-muted-foreground">Used by another lead source</span>
                    ) : (
                      <Button size="sm" loading={busy === p.id} onClick={() => act(p.id, () => api.fbChoosePage(source.id, p.id), (s) => (set(s), toast.success(`Connected ${p.name}`)))}>
                        Use this Page
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <div className="rounded-xl border bg-muted/30 p-4">
            <div className="flex items-start gap-3">
              <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-white shadow-sm dark:bg-card">
                <FacebookIcon className="size-6" />
              </span>
              <div className="min-w-0 flex-1 space-y-1">
                <p className="font-medium">Connect your Facebook Page</p>
                <p className="text-sm text-muted-foreground">
                  Leads from your Facebook and <InstagramIcon className="inline size-3.5 align-[-2px]" /> Instagram lead ad forms arrive here within seconds, become contacts and can start your automations.
                </p>
              </div>
            </div>
            {write && (
              <div className="mt-4 flex flex-wrap gap-2">
                {fb.live ? (
                  <Button
                    className="bg-[#0866FF] text-white hover:bg-[#0756d8]"
                    loading={busy === 'connect'}
                    onClick={() => act('connect', () => api.fbConnect(source.id), (r) => (window.location.href = r.url))}
                    data-testid="facebook-login"
                  >
                    <FacebookIcon color="#fff" /> Connect with Facebook
                  </Button>
                ) : (
                  <>
                    <Button variant="outline" loading={busy === 'test'} onClick={() => act('test', () => api.fbConnectTest(source.id), (s) => (set(s), toast.success('Test Page connected')))} data-testid="facebook-test-page">
                      <FlaskConical /> Use a test Page
                    </Button>
                    <p className="basis-full text-xs text-muted-foreground">Connecting real Facebook Pages is switched on once Meta approves Lead Orbit. Until then, a test Page lets you try everything.</p>
                  </>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    )
  }

  const chosen = new Set(fb.form_ids)
  const toggleForm = (id: string) => {
    const next = new Set(chosen)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    void act('forms', () => api.fbSetForms(source.id, [...next]), set)
  }

  return (
    <div className="space-y-4" data-testid="facebook-connected">
      <div className="flex flex-wrap items-center gap-3 rounded-xl border p-3">
        <span className="flex size-10 items-center justify-center rounded-full bg-[#0866FF]/10">
          <FacebookIcon className="size-6" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2 font-medium">
            {fb.page_name}
            {fb.simulated ? (
              <Badge variant="warning">
                <FlaskConical className="size-3" /> Test Page
              </Badge>
            ) : (
              <Badge variant="success">
                <CheckCircle2 className="size-3" /> Connected
              </Badge>
            )}
          </p>
          <p className="text-xs text-muted-foreground">
            Facebook and Instagram lead ads on this Page
            {fb.last_lead_at ? (
              <>
                {' '}· last lead <span title={formatDateTime(fb.last_lead_at)}>{timeAgo(fb.last_lead_at)}</span>
              </>
            ) : (
              ' · no leads yet'
            )}
          </p>
        </div>
        {write && (
          <Button variant="ghost" size="sm" className="text-destructive" onClick={() => setConfirm(true)}>
            <Unplug /> Disconnect
          </Button>
        )}
      </div>
      {fb.last_error && (
        <p className="flex items-start gap-2 rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-xs text-warning-strong">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" /> {fb.last_error}
        </p>
      )}

      <div className="space-y-2">
        <p className="text-sm font-medium">Lead forms</p>
        {forms.isLoading ? (
          <p className="text-sm text-muted-foreground">Loading forms…</p>
        ) : forms.isError ? (
          <p className="text-sm text-destructive">{errorMessage(forms.error)}</p>
        ) : !forms.data?.length ? (
          <p className="text-sm text-muted-foreground">No lead forms on this Page yet. Create one in Meta Ads Manager; its leads will arrive automatically.</p>
        ) : (
          <>
            <p className="text-xs text-muted-foreground">{chosen.size ? 'Only leads from the ticked forms are added.' : 'Leads from every form are added. Tick forms to accept only those.'}</p>
            <ul className="space-y-1.5">
              {forms.data.map((f) => (
                <li key={f.id}>
                  <label className="flex items-center gap-2 text-sm">
                    <input type="checkbox" className="size-4 accent-[#0866FF]" checked={chosen.has(f.id)} disabled={!write || busy === 'forms'} onChange={() => toggleForm(f.id)} />
                    {f.name}
                    {f.status && f.status !== 'ACTIVE' && <Badge variant="outline">{f.status.toLowerCase()}</Badge>}
                  </label>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>

      {write && (
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            size="sm"
            loading={busy === 'fetch'}
            onClick={() =>
              act('fetch', () => api.fbFetch(source.id, 7), (r) => {
                if (r.error) toast.error(r.error)
                else toast.success(r.added ? `${r.added} new lead${r.added === 1 ? '' : 's'} added` : 'No new leads in the last 7 days')
                qc.invalidateQueries({ queryKey: lsk.all(appId) })
              })
            }
            data-testid="facebook-fetch"
          >
            <Download /> Fetch the last 7 days
          </Button>
          {fb.simulated && (
            <>
              <Button variant="outline" size="sm" loading={busy === 'sim-fb'} onClick={() => act('sim-fb', () => api.fbTestLead(source.id, 'fb'), () => (toast.success('Facebook test lead received'), qc.invalidateQueries({ queryKey: lsk.all(appId) })))} data-testid="facebook-sim-lead">
                <FacebookIcon /> Simulate a Facebook lead
              </Button>
              <Button variant="outline" size="sm" loading={busy === 'sim-ig'} onClick={() => act('sim-ig', () => api.fbTestLead(source.id, 'ig'), () => (toast.success('Instagram test lead received'), qc.invalidateQueries({ queryKey: lsk.all(appId) })))}>
                <InstagramIcon /> Simulate an Instagram lead
              </Button>
            </>
          )}
        </div>
      )}
      <p className="text-xs text-muted-foreground">New leads arrive the moment someone submits a form. {productName()} also checks every 15 minutes, so a lead is never missed.</p>

      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title={`Disconnect ${fb.page_name ?? 'this Page'}?`}
        description={`New leads from this Page stop arriving in ${productName()}. Contacts already added stay in your audience.`}
        confirmLabel="Disconnect"
        destructive
        loading={busy === 'disconnect'}
        onConfirm={() => act('disconnect', () => api.fbDisconnect(source.id), (s) => (set(s), setConfirm(false), toast.success('Facebook Page disconnected')))}
      />
    </div>
  )
}
