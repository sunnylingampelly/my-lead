/** Mailboxes for cold email: your own addresses, connected with SMTP + IMAP and an app password. Lead Orbit sends
 * each email from the mailbox itself (never from a shared sending service) and reads replies and bounces over IMAP. */
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, CheckCircle2, Inbox, Mail, Pause, Pencil, Play, Plus, RefreshCw, Trash2, XCircle } from 'lucide-react'
import { errorMessage } from '@/api/client'
import {
  type Mailbox,
  type MailboxInput,
  type MailboxPreset,
  type MailboxProvider,
  type OutreachMeta,
  oqk,
  outreachApi,
  type TestResult,
  useMailboxes,
  useOutreachMeta,
} from '@/api/outreach'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Checkbox } from '@/components/audience'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { PasswordInput } from '@/components/ui/password-input'
import { useWorkspace } from '@/hooks/useWorkspace'
import { timeAgo } from '@/lib/utils'

const STATUS: Record<Mailbox['status'], { label: string; variant: 'success' | 'warning' | 'destructive' }> = {
  active: { label: 'Active', variant: 'success' },
  paused: { label: 'Paused', variant: 'warning' },
  error: { label: 'Sign-in failed', variant: 'destructive' },
}

export function MailboxesTab({ appId }: { appId: string }) {
  const { can } = useWorkspace()
  const manage = can('settings.write')
  const qc = useQueryClient()
  const meta = useOutreachMeta(appId)
  const q = useMailboxes(appId)
  const [editing, setEditing] = useState<Mailbox | 'new' | null>(null)
  const [deleting, setDeleting] = useState<Mailbox | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const api = outreachApi(appId)
  const refresh = () => qc.invalidateQueries({ queryKey: oqk.mailboxes(appId) })

  const act = async (id: string, fn: () => Promise<unknown>, done?: string) => {
    setBusy(id)
    try {
      await fn()
      if (done) toast.success(done)
      await refresh()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  const test = (m: Mailbox) =>
    act(m.id, async () => {
      const r = await api.testMailbox(m.id)
      if (r.ok) toast.success('Sending and reading both work')
      else toast.error([r.smtp.ok ? null : `Sending: ${r.smtp.error}`, r.imap.ok ? null : `Reading: ${r.imap.error}`].filter(Boolean).join(' '))
    })

  return (
    <>
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-2xl text-sm text-muted-foreground">
          Cold emails are sent from your own mailboxes, one at a time, with a daily limit and random gaps between emails. Replies and bounces are read
          from the same mailbox. Connect with an app password; signing in with Google or Microsoft is coming later.
        </p>
        {manage && (
          <Button onClick={() => setEditing('new')} data-testid="connect-mailbox">
            <Plus /> Connect mailbox
          </Button>
        )}
      </div>
      {q.isLoading || meta.isLoading ? (
        <LoadingRows rows={3} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data?.length ? (
        <EmptyState
          icon={Inbox}
          title="No mailboxes yet"
          description="Connect a Gmail, Google Workspace, Zoho, Outlook, Hostinger, GoDaddy or other mailbox to send sequences from it."
          action={manage ? <Button onClick={() => setEditing('new')}><Plus /> Connect mailbox</Button> : undefined}
        />
      ) : (
        <div className="grid gap-3 md:grid-cols-2" data-testid="mailboxes">
          {q.data.map((m) => (
            <Card key={m.id} className="p-4" data-testid="mailbox-card">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <Mail className="size-4 text-muted-foreground" />
                    <span className="truncate font-medium">{m.email}</span>
                    <Badge variant={STATUS[m.status].variant}>{STATUS[m.status].label}</Badge>
                  </div>
                  <div className="mt-0.5 text-xs text-muted-foreground">
                    {m.from_name} · {meta.data?.presets.find((p) => p.key === m.provider)?.label ?? m.provider}
                  </div>
                </div>
                {manage && (
                  <div className="flex shrink-0 gap-1">
                    <Button size="icon" variant="ghost" title="Test connection" aria-label="Test connection" disabled={busy === m.id} onClick={() => test(m)}>
                      <RefreshCw className={busy === m.id ? 'animate-spin' : undefined} />
                    </Button>
                    <Button size="icon" variant="ghost" title="Edit" aria-label="Edit" onClick={() => setEditing(m)}>
                      <Pencil />
                    </Button>
                    {m.status === 'active' ? (
                      <Button size="icon" variant="ghost" title="Pause" aria-label="Pause" disabled={busy === m.id} onClick={() => act(m.id, () => api.updateMailbox(m.id, { status: 'paused' }), 'Mailbox paused')}>
                        <Pause />
                      </Button>
                    ) : (
                      <Button size="icon" variant="ghost" title="Resume" aria-label="Resume" disabled={busy === m.id} onClick={() => act(m.id, () => api.updateMailbox(m.id, { status: 'active' }), 'Mailbox resumed')}>
                        <Play />
                      </Button>
                    )}
                    <Button size="icon" variant="ghost" title="Remove" aria-label="Remove" onClick={() => setDeleting(m)}>
                      <Trash2 />
                    </Button>
                  </div>
                )}
              </div>
              {(m.paused_reason || m.last_error) && m.status !== 'active' && (
                <div className="mt-3 flex gap-2 rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-xs text-warning-strong" data-testid="mailbox-problem">
                  <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                  <span>{m.paused_reason ?? m.last_error}</span>
                </div>
              )}
              <dl className="mt-3 grid grid-cols-3 gap-2 text-xs">
                <div>
                  <dt className="text-muted-foreground">Sent (24 h)</dt>
                  <dd className="font-medium">
                    {m.sent_24h} / {m.cap_today}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">Daily limit</dt>
                  <dd className="font-medium">{m.warmup ? `Warming up (${m.cap_today} of ${m.daily_cap})` : m.daily_cap}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">Replies checked</dt>
                  <dd className="font-medium">{m.last_checked_at ? timeAgo(m.last_checked_at) : 'Not yet'}</dd>
                </div>
              </dl>
            </Card>
          ))}
        </div>
      )}
      {editing && meta.data && <MailboxDialog appId={appId} meta={meta.data} mailbox={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Remove ${deleting?.email ?? 'mailbox'}?`}
        description="Sequences stop sending from it. Prospects waiting for it move to another mailbox of the sequence, or wait until you add one."
        confirmLabel="Remove"
        destructive
        loading={busy === deleting?.id}
        onConfirm={() => deleting && act(deleting.id, () => api.deleteMailbox(deleting.id), 'Mailbox removed').then(() => setDeleting(null))}
      />
    </>
  )
}

function fromPreset(p: MailboxPreset): Pick<MailboxInput, 'smtp_host' | 'smtp_port' | 'smtp_security' | 'imap_host' | 'imap_port' | 'imap_security'> {
  return { smtp_host: p.smtp_host, smtp_port: p.smtp_port, smtp_security: p.smtp_security, imap_host: p.imap_host, imap_port: p.imap_port, imap_security: p.imap_security }
}

function MailboxDialog({ appId, meta, mailbox, onClose }: { appId: string; meta: OutreachMeta; mailbox: Mailbox | null; onClose: () => void }) {
  const qc = useQueryClient()
  const api = outreachApi(appId)
  const gmail = meta.presets.find((p) => p.key === 'gmail') ?? meta.presets[0]
  const [f, setF] = useState<MailboxInput>(() =>
    mailbox
      ? {
          provider: mailbox.provider,
          email: mailbox.email,
          username: mailbox.username,
          password: '',
          from_name: mailbox.from_name,
          smtp_host: mailbox.smtp_host,
          smtp_port: mailbox.smtp_port,
          smtp_security: mailbox.smtp_security,
          imap_host: mailbox.imap_host,
          imap_port: mailbox.imap_port,
          imap_security: mailbox.imap_security,
          daily_cap: mailbox.daily_cap,
          warmup: mailbox.warmup,
          min_delay_seconds: mailbox.min_delay_seconds,
          max_delay_seconds: mailbox.max_delay_seconds,
          signature: mailbox.signature,
          footer: mailbox.footer,
        }
      : {
          provider: gmail.key,
          email: '',
          username: '',
          password: '',
          from_name: '',
          ...fromPreset(gmail),
          daily_cap: meta.limits.default_daily_cap,
          warmup: true,
          min_delay_seconds: 120,
          max_delay_seconds: 360,
          signature: '',
          footer: '',
        },
  )
  const [result, setResult] = useState<TestResult | null>(null)
  const [busy, setBusy] = useState<'test' | 'save' | null>(null)
  const set = (patch: Partial<MailboxInput>) => {
    setF((x) => ({ ...x, ...patch }))
    setResult(null)
  }
  const preset = meta.presets.find((p) => p.key === f.provider)
  const custom = f.provider === 'custom'
  const L = meta.limits
  const payload = (): MailboxInput => ({ ...f, username: f.username?.trim() || null, signature: f.signature?.trim() || null, footer: f.footer?.trim() || null })

  const test = async () => {
    if (mailbox && !f.password) {
      // Saved password: test the saved settings.
      setBusy('test')
      try {
        setResult(await api.testMailbox(mailbox.id))
      } catch (e) {
        toast.error(errorMessage(e))
      } finally {
        setBusy(null)
      }
      return
    }
    setBusy('test')
    try {
      setResult(await api.testSettings(payload()))
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  const save = async () => {
    setBusy('save')
    try {
      if (mailbox) {
        const body: Partial<MailboxInput> = payload()
        if (!f.password) delete body.password
        const r = await api.updateMailbox(mailbox.id, body)
        if (r.test && !r.test.ok) {
          setResult(r.test)
          toast.error('Saved, but the connection test failed')
          await qc.invalidateQueries({ queryKey: oqk.mailboxes(appId) })
          return
        }
        toast.success('Mailbox saved')
      } else {
        await api.createMailbox(payload())
        toast.success(`${f.email} connected`)
      }
      await qc.invalidateQueries({ queryKey: oqk.mailboxes(appId) })
      onClose()
    } catch (e) {
      const err = e as { response?: { data?: { error?: { details?: { test?: TestResult } } } } }
      const t = err.response?.data?.error?.details?.test
      if (t) setResult(t)
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  const delays = `${Math.round(f.min_delay_seconds / 60)}–${Math.round(f.max_delay_seconds / 60)} minutes`

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{mailbox ? `Edit ${mailbox.email}` : 'Connect a mailbox'}</DialogTitle>
          <DialogDescription>Sending uses SMTP and replies are read with IMAP. Your password is stored encrypted and never shown again.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Provider" htmlFor="mb-provider" className="sm:col-span-2">
            <Select
              id="mb-provider"
              value={f.provider}
              onChange={(e) => {
                const p = meta.presets.find((x) => x.key === e.target.value)
                if (p) set({ provider: p.key as MailboxProvider, ...(p.key === 'custom' ? {} : fromPreset(p)) })
              }}
            >
              {meta.presets.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.label}
                </option>
              ))}
            </Select>
          </Field>
          {preset?.help && <p className="-mt-2 text-xs text-muted-foreground sm:col-span-2" data-testid="preset-help">{preset.help}</p>}
          <Field label="Email address" htmlFor="mb-email">
            <Input id="mb-email" type="email" autoComplete="off" value={f.email} disabled={!!mailbox} onChange={(e) => set({ email: e.target.value })} placeholder="you@yourcompany.com" />
          </Field>
          <Field label="Sender name" htmlFor="mb-name">
            <Input id="mb-name" value={f.from_name} maxLength={120} onChange={(e) => set({ from_name: e.target.value })} placeholder="Priya from Acme" />
          </Field>
          <Field label="App password" htmlFor="mb-pass" hint={mailbox ? 'Leave empty to keep the saved password.' : 'An app password, not your normal sign-in password.'}>
            <PasswordInput id="mb-pass" autoComplete="new-password" value={f.password} onChange={(e) => set({ password: e.target.value })} />
          </Field>
          <Field label="Username" htmlFor="mb-user" hint="Leave empty to use the email address.">
            <Input id="mb-user" autoComplete="off" value={f.username ?? ''} onChange={(e) => set({ username: e.target.value })} />
          </Field>
          {custom || mailbox ? (
            <>
              <Field label="SMTP server" htmlFor="mb-smtp">
                <div className="flex gap-2">
                  <Input id="mb-smtp" value={f.smtp_host} onChange={(e) => set({ smtp_host: e.target.value })} placeholder="smtp.example.com" />
                  <Select aria-label="SMTP port" className="w-28" value={`${f.smtp_port}/${f.smtp_security}`} onChange={(e) => {
                    const [port, sec] = e.target.value.split('/')
                    set({ smtp_port: Number(port), smtp_security: sec as MailboxInput['smtp_security'] })
                  }}>
                    <option value="465/ssl">465 SSL</option>
                    <option value="587/starttls">587 TLS</option>
                    <option value="2525/starttls">2525 TLS</option>
                    <option value="25/starttls">25 TLS</option>
                  </Select>
                </div>
              </Field>
              <Field label="IMAP server" htmlFor="mb-imap">
                <div className="flex gap-2">
                  <Input id="mb-imap" value={f.imap_host} onChange={(e) => set({ imap_host: e.target.value })} placeholder="imap.example.com" />
                  <Select aria-label="IMAP port" className="w-28" value={`${f.imap_port}/${f.imap_security}`} onChange={(e) => {
                    const [port, sec] = e.target.value.split('/')
                    set({ imap_port: Number(port), imap_security: sec as MailboxInput['imap_security'] })
                  }}>
                    <option value="993/ssl">993 SSL</option>
                    <option value="143/starttls">143 TLS</option>
                  </Select>
                </div>
              </Field>
            </>
          ) : (
            <p className="text-xs text-muted-foreground sm:col-span-2">
              Servers: {f.smtp_host}:{f.smtp_port} (sending) and {f.imap_host}:{f.imap_port} (replies).
            </p>
          )}
          <Field label="Daily limit" htmlFor="mb-cap" hint={`Up to ${L.max_daily_cap} a day. ${L.default_daily_cap} is a safe start for a new address.`}>
            <Input id="mb-cap" type="number" min={1} max={L.max_daily_cap} value={f.daily_cap} onChange={(e) => set({ daily_cap: Math.max(1, Math.min(L.max_daily_cap, Number(e.target.value) || 1)) })} />
          </Field>
          <Field label="Gap between emails" htmlFor="mb-gap" hint={`A random wait of ${delays} between two emails.`}>
            <Select
              id="mb-gap"
              value={`${f.min_delay_seconds}-${f.max_delay_seconds}`}
              onChange={(e) => {
                const [a, b] = e.target.value.split('-').map(Number)
                set({ min_delay_seconds: a, max_delay_seconds: b })
              }}
            >
              {[[60, 180], [120, 360], [180, 600], [300, 900], [f.min_delay_seconds, f.max_delay_seconds]]
                .filter(([a, b], i, all) => all.findIndex(([x, y]) => x === a && y === b) === i)
                .map(([a, b]) => (
                  <option key={`${a}-${b}`} value={`${a}-${b}`}>
                    {Math.round(a / 60)}–{Math.round(b / 60)} minutes
                  </option>
                ))}
            </Select>
          </Field>
          <label className="flex items-start gap-2 text-sm sm:col-span-2">
            <Checkbox checked={f.warmup} onChange={(e) => set({ warmup: e.target.checked })} className="mt-0.5" />
            <span>
              Warm up this address
              <span className="block text-xs text-muted-foreground">
                Starts at {L.warmup_start} emails a day and adds {L.warmup_step} each day until the daily limit. Recommended for new addresses.
              </span>
            </span>
          </label>
          <Field label="Signature" htmlFor="mb-sig" className="sm:col-span-2">
            <Textarea id="mb-sig" rows={3} maxLength={2000} value={f.signature ?? ''} onChange={(e) => set({ signature: e.target.value })} placeholder={'Priya Sharma\nFounder, Acme'} />
          </Field>
          <Field label="Footer: your business name and postal address" htmlFor="mb-footer" className="sm:col-span-2" hint="Shown under every email with the unsubscribe link. A sequence can use its own footer instead.">
            <Textarea id="mb-footer" rows={2} maxLength={1000} value={f.footer ?? ''} onChange={(e) => set({ footer: e.target.value })} placeholder={'Acme Pvt Ltd, 12 MG Road, Bengaluru 560001, India'} />
          </Field>
        </div>
        {result && <TestResultView result={result} />}
        <DialogFooter>
          <Button variant="outline" onClick={test} disabled={!!busy || !f.email || (!mailbox && !f.password)} loading={busy === 'test'} data-testid="test-mailbox">
            Test connection
          </Button>
          <Button onClick={save} disabled={!!busy || !f.email || !f.from_name.trim() || (!mailbox && !f.password)} loading={busy === 'save'} data-testid="save-mailbox">
            {mailbox ? 'Save' : 'Test and connect'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function TestResultView({ result }: { result: TestResult }) {
  const row = (label: string, r: TestResult['smtp']) => (
    <div className="flex gap-2 text-sm">
      {r.ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success-strong" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-destructive" />}
      <div>
        <span className="font-medium">{label}: </span>
        {r.ok ? 'works' : r.error}
        {!r.ok && r.detail && <div className="mt-0.5 break-all text-xs text-muted-foreground">Server said: {r.detail}</div>}
      </div>
    </div>
  )
  return (
    <div className="space-y-2 rounded-md border bg-muted/40 p-3" data-testid="mailbox-test-result">
      {row('Sending (SMTP)', result.smtp)}
      {row('Reading replies (IMAP)', result.imap)}
    </div>
  )
}
