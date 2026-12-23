/** Mailboxes for cold email: your own addresses. Sign in with Microsoft (sending and replies through Microsoft Graph),
 * sign in with Google (send-only: replies come back through Lead Orbit's inbound address and are forwarded to Gmail), or
 * connect any provider with SMTP + IMAP and an app password. Each email is sent from the mailbox itself (never from a
 * shared sending service). */
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, CheckCircle2, ChevronDown, Copy, Inbox, KeyRound, Link2, Mail, Pause, Pencil, Play, Plus, RefreshCw, Trash2, XCircle } from 'lucide-react'
import { errorMessage } from '@/api/client'
import {
  type Mailbox,
  type MailboxAuth,
  type MailboxDns,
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
import { productName } from '@/lib/brand'

const STATUS: Record<Mailbox['status'], { label: string; variant: 'success' | 'warning' | 'destructive' }> = {
  active: { label: 'Active', variant: 'success' },
  paused: { label: 'Paused', variant: 'warning' },
  error: { label: 'Sign-in failed', variant: 'destructive' },
}

const AUTH_LABEL: Record<MailboxAuth, string> = { password: 'App password', microsoft: 'Microsoft', google: 'Google' }
type OAuthProvider = 'microsoft' | 'google'
const PROVIDER_LABEL: Record<OAuthProvider, string> = { microsoft: 'Microsoft', google: 'Google' }

/** What the sign-in callback sent back (?mailbox_oauth=...). */
function oauthResultMessage(result: string, provider: OAuthProvider, account: string | null): { ok: boolean; text: string } {
  const who = PROVIDER_LABEL[provider] ?? 'Microsoft or Google'
  switch (result) {
    case 'connected':
      return { ok: true, text: `${account ?? 'Mailbox'} connected with ${who}` }
    case 'reconnected':
      return { ok: true, text: `${account ?? 'Mailbox'} reconnected` }
    case 'admin_consented':
      return { ok: true, text: 'Your administrator approved Lead Orbit. Now sign in with Microsoft.' }
    case 'cancelled':
      return { ok: false, text: 'Sign-in was cancelled. Nothing was connected.' }
    case 'invalid_state':
      return { ok: false, text: 'The sign-in expired or was finished in another browser. Please try again.' }
    case 'missing_scopes':
      return { ok: false, text: `Some permissions weren't allowed. Sign in with ${who} again and allow everything Lead Orbit asks for.` }
    case 'admin_consent':
      return { ok: false, text: 'Your organisation needs an administrator to approve Lead Orbit first. See "Need admin approval?" below.' }
    case 'wrong_account':
      return { ok: false, text: `You signed in as ${account ?? 'another account'}, which isn't this mailbox. Reconnect with the same account.` }
    case 'no_email':
      return { ok: false, text: `That ${who} account has no email address to send from.` }
    case 'forbidden':
      return { ok: false, text: "You don't have permission to connect mailboxes in this app." }
    case 'plan':
      return { ok: false, text: 'Outreach is part of the Pro plan.' }
    case 'plan_limit':
      return { ok: false, text: 'Your Starter plan includes 1 cold email mailbox. Upgrade to Pro to connect more.' }
    default:
      return { ok: false, text: `Signing in with ${who} didn't work. Please try again.` }
  }
}

export function MailboxesTab({ appId }: { appId: string }) {
  const { can } = useWorkspace()
  const manage = can('settings.write')
  const qc = useQueryClient()
  const meta = useOutreachMeta(appId)
  const q = useMailboxes(appId)
  const [editing, setEditing] = useState<Mailbox | 'new' | null>(null)
  const [choosing, setChoosing] = useState(false)
  const [adminHelp, setAdminHelp] = useState(false)
  const [deleting, setDeleting] = useState<Mailbox | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const api = outreachApi(appId)
  const refresh = () => qc.invalidateQueries({ queryKey: oqk.mailboxes(appId) })

  // Back from "Sign in with Microsoft / Google": show the result once, then drop it from the address.
  const [params, setParams] = useSearchParams()
  const shown = useRef<string | null>(null)
  useEffect(() => {
    const result = params.get('mailbox_oauth')
    if (!result) return
    const key = params.toString()
    if (shown.current !== key) {
      shown.current = key
      const provider = (params.get('provider') === 'google' ? 'google' : 'microsoft') as OAuthProvider
      const m = oauthResultMessage(result, provider, params.get('account'))
      if (m.ok) toast.success(m.text)
      else toast.error(m.text, { duration: 10000 })
      if (result === 'admin_consent') setAdminHelp(true)
      void qc.invalidateQueries({ queryKey: oqk.mailboxes(appId) })
    }
    const n = new URLSearchParams(params)
    for (const k of ['mailbox_oauth', 'provider', 'account']) n.delete(k)
    setParams(n, { replace: true })
  }, [params, setParams, qc, appId])

  /** Sends this browser tab to Microsoft or Google; it comes back to this page. */
  const signIn = async (provider: OAuthProvider, mailboxId?: string) => {
    setBusy(mailboxId ?? provider)
    try {
      const { url } = await api.oauthStart(provider, mailboxId)
      window.location.assign(url)
    } catch (e) {
      toast.error(errorMessage(e))
      setBusy(null)
    }
  }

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
      const l = testLabels(m.auth_type)
      if (r.ok) toast.success(m.auth_type === 'google' ? 'Sending and reply tracking both work' : 'Sending and reading both work')
      else toast.error([r.smtp.ok ? null : `${l.send}: ${r.smtp.error}`, r.imap.ok ? null : `${l.read}: ${r.imap.error}`].filter(Boolean).join(' '))
    })
  const oauth = meta.data?.oauth

  return (
    <>
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-2xl text-sm text-muted-foreground">
          Cold emails are sent from your own mailboxes, one at a time, with a daily limit and random gaps between emails. Sign in with Microsoft or
          Google, or connect any mailbox with an app password.
        </p>
        {manage && (
          <Button onClick={() => setChoosing(true)} data-testid="connect-mailbox">
            <Plus /> Connect mailbox
          </Button>
        )}
      </div>
      {adminHelp && oauth?.microsoft.admin_consent_url && (
        <AdminConsentHelp url={oauth.microsoft.admin_consent_url} className="mb-3" onClose={() => setAdminHelp(false)} />
      )}
      {q.isLoading || meta.isLoading ? (
        <LoadingRows rows={3} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data?.length ? (
        <EmptyState
          icon={Inbox}
          title="No mailboxes yet"
          description="Connect a Gmail, Google Workspace, Zoho, Outlook, Hostinger, GoDaddy or other mailbox to send sequences from it."
          action={manage ? <Button onClick={() => setChoosing(true)}><Plus /> Connect mailbox</Button> : undefined}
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
                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                    <Badge variant={m.auth_type === 'password' ? 'secondary' : 'outline'} data-testid="mailbox-auth">
                      {m.auth_type === 'password' ? <KeyRound className="size-3" /> : <Link2 className="size-3" />}
                      {m.auth_type === 'password' ? AUTH_LABEL.password : `Signed in with ${AUTH_LABEL[m.auth_type]}`}
                    </Badge>
                    {m.reply_tracking === 'missing' && (
                      <Badge variant="warning" title="The platform's inbound email domain isn't set up" data-testid="reply-tracking-missing">
                        <AlertTriangle className="size-3" /> Reply tracking unavailable
                      </Badge>
                    )}
                    <span>
                      {m.from_name}
                      {m.auth_type === 'password' && ` · ${meta.data?.presets.find((p) => p.key === m.provider)?.label ?? m.provider}`}
                    </span>
                  </div>
                </div>
                {manage && (
                  <div className="flex shrink-0 gap-1">
                    {m.auth_type !== 'password' && (m.needs_reconnect || m.status === 'error') && (
                      <Button size="sm" variant="outline" disabled={!!busy} loading={busy === m.id} onClick={() => signIn(m.auth_type as OAuthProvider, m.id)} data-testid="reconnect-mailbox">
                        Reconnect
                      </Button>
                    )}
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
                  <dd className="font-medium">
                    {m.auth_type === 'google' ? (m.reply_tracking === 'inbound' ? `Through ${productName()}` : 'Not available') : m.last_checked_at ? timeAgo(m.last_checked_at) : 'Not yet'}
                  </dd>
                </div>
              </dl>
              {m.auth_type === 'google' && (
                <div className="mt-3 space-y-2 border-t pt-3 text-xs text-muted-foreground" data-testid="gmail-notes">
                  {m.reply_tracking === 'missing' ? (
                    <p className="text-warning-strong">
                      Reply tracking for Gmail needs the platform's inbound email domain, so sequences can't send from this mailbox yet. Ask your Lead
                      Orbit admin, or connect this Gmail with an app password instead.
                    </p>
                  ) : (
                    <p>Replies come back through {productName()}. Bounces go to your Gmail and aren't seen here.</p>
                  )}
                  <label className="flex items-center gap-2 text-foreground">
                    <Checkbox
                      checked={m.forward_replies}
                      disabled={!manage || busy === m.id}
                      onChange={(e) =>
                        act(m.id, () => api.updateMailbox(m.id, { forward_replies: e.target.checked }), e.target.checked ? 'Replies will be forwarded to your Gmail' : `Replies stay in ${productName()} only`)
                      }
                      data-testid="forward-replies"
                    />
                    Forward a copy of each reply to {m.email}
                  </label>
                </div>
              )}
              <DomainHealth appId={appId} mailboxId={m.id} />
            </Card>
          ))}
        </div>
      )}
      {choosing && meta.data && (
        <ConnectChooser
          meta={meta.data}
          busy={busy}
          onClose={() => setChoosing(false)}
          onSignIn={(p) => signIn(p)}
          onPassword={() => {
            setChoosing(false)
            setEditing('new')
          }}
        />
      )}
      {editing && meta.data && <MailboxDialog appId={appId} meta={meta.data} mailbox={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Remove ${deleting?.email ?? 'mailbox'}?`}
        description={[
          'Sequences stop sending from it. Prospects waiting for it move to another mailbox of the sequence, or wait until you add one.',
          deleting?.auth_type === 'google' ? "Lead Orbit's access to this Google account is given back." : null,
          deleting?.auth_type === 'microsoft'
            ? 'Lead Orbit deletes its sign-in. To remove the app from your Microsoft account too, open myapps.microsoft.com (work or school) or account.live.com/consent/Manage (personal) and remove Lead Orbit.'
            : null,
        ]
          .filter(Boolean)
          .join(' ')}
        confirmLabel="Remove"
        destructive
        loading={busy === deleting?.id}
        onConfirm={() => deleting && act(deleting.id, () => api.deleteMailbox(deleting.id), 'Mailbox removed').then(() => setDeleting(null))}
      />
    </>
  )
}

const DNS_STATUS: Record<MailboxDns['status'], { label: string; variant: 'success' | 'warning' | 'destructive' | 'secondary' }> = {
  healthy: { label: 'Domain set up', variant: 'success' },
  partial: { label: 'Domain partly set up', variant: 'warning' },
  at_risk: { label: 'Domain not set up', variant: 'destructive' },
  error: { label: "Couldn't check domain", variant: 'secondary' },
  free_mail: { label: 'Free email address', variant: 'secondary' },
  disabled: { label: 'Domain checks off', variant: 'secondary' },
}

/** SPF, DKIM, DMARC and MX for the domain a mailbox sends from: what is wrong and the record to add. */
function DomainHealth({ appId, mailboxId }: { appId: string; mailboxId: string }) {
  const [open, setOpen] = useState(false)
  const [selector, setSelector] = useState('')
  const [checking, setChecking] = useState(false)
  const key = ['outreach', appId, 'mailbox-dns', mailboxId] as const
  const qc = useQueryClient()
  const q = useQuery({ queryKey: key, queryFn: () => outreachApi(appId).mailboxDns(mailboxId), staleTime: 10 * 60_000 })
  const recheck = async () => {
    setChecking(true)
    try {
      qc.setQueryData(key, await outreachApi(appId).mailboxDns(mailboxId, { force: true, selector: selector.trim() }))
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setChecking(false)
    }
  }
  const d = q.data
  if (q.isLoading) return <div className="mt-3 border-t pt-3 text-xs text-muted-foreground">Checking the domain…</div>
  if (!d || d.status === 'disabled') return null
  const st = DNS_STATUS[d.status]
  const copy = (v: string) => navigator.clipboard.writeText(v).then(() => toast.success('Copied'))
  return (
    <div className="mt-3 border-t pt-3 text-xs" data-testid="mailbox-dns">
      <button type="button" className="flex w-full items-center gap-2 text-left" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <Badge variant={st.variant} data-testid="mailbox-dns-status">
          {st.label}
        </Badge>
        <span className="text-muted-foreground">
          {d.status === 'free_mail' ? `${d.domain} is managed by its provider` : `SPF, DKIM, DMARC and MX for ${d.domain}`}
        </span>
        {d.records.length > 0 && <ChevronDown className={`ml-auto size-3.5 transition-transform ${open ? 'rotate-180' : ''}`} />}
      </button>
      {d.status === 'free_mail' && (
        <p className="mt-2 text-muted-foreground">
          Free addresses (Gmail, Outlook.com, Yahoo) work for small volumes. For cold email, a mailbox on your own domain with SPF, DKIM and DMARC lands in the inbox more
          often.
        </p>
      )}
      {open && d.records.length > 0 && (
        <div className="mt-2 space-y-2">
          {d.records.map((r) => (
            <div key={r.key} className="rounded-md border p-2" data-testid={`dns-${r.key}`}>
              <div className="flex items-center gap-1.5">
                {r.status === 'pass' ? <CheckCircle2 className="size-3.5 text-success" /> : r.status === 'error' ? <AlertTriangle className="size-3.5 text-warning-strong" /> : <XCircle className="size-3.5 text-destructive" />}
                <span className="font-medium">{r.label}</span>
                <span className="truncate text-muted-foreground">{r.host}</span>
              </div>
              <p className="mt-1 text-muted-foreground">{r.detail}</p>
              {r.status !== 'pass' && r.expected && (
                <div className="mt-1 flex items-center gap-1 rounded bg-muted px-2 py-1 font-mono">
                  <span className="min-w-0 flex-1 break-all">
                    {r.type} {r.host}: {r.expected}
                  </span>
                  <Button size="icon" variant="ghost" className="size-6" aria-label="Copy record" onClick={() => copy(r.expected ?? '')}>
                    <Copy className="size-3" />
                  </Button>
                </div>
              )}
            </div>
          ))}
          <div className="flex items-center gap-2">
            <Input className="h-8 max-w-[180px]" placeholder="DKIM selector (optional)" value={selector} onChange={(e) => setSelector(e.target.value)} aria-label="DKIM selector" />
            <Button size="sm" variant="outline" onClick={recheck} loading={checking} data-testid="dns-recheck">
              <RefreshCw /> Check again
            </Button>
            {d.provider_label && <span className="text-muted-foreground">Provider: {d.provider_label}</span>}
          </div>
          <p className="text-muted-foreground">DNS changes can take up to an hour to show. Sending isn't blocked while you fix these.</p>
        </div>
      )}
    </div>
  )
}

function testLabels(auth: MailboxAuth): { send: string; read: string } {
  if (auth === 'microsoft') return { send: 'Sending (Microsoft)', read: 'Reading replies (Microsoft)' }
  if (auth === 'google') return { send: 'Sending (Gmail)', read: `Reply tracking (through ${productName()})` }
  return { send: 'Sending (SMTP)', read: 'Reading replies (IMAP)' }
}

/** Shown when a work account says "Need admin approval": the link an IT admin opens once for the organisation. */
function AdminConsentHelp({ url, className, onClose }: { url: string; className?: string; onClose?: () => void }) {
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url)
      toast.success('Link copied')
    } catch {
      toast.error('Copy failed: select the link and copy it')
    }
  }
  return (
    <div className={`rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-xs text-warning-strong ${className ?? ''}`} data-testid="admin-consent-help">
      <p className="font-medium">Need admin approval?</p>
      <p className="mt-0.5">
        Some organisations only let an administrator approve new apps. Send this link to your Microsoft 365 admin. They open it once and approve
        Lead Orbit for everyone, then you can sign in.
      </p>
      <div className="mt-1.5 flex items-center gap-2">
        <code className="min-w-0 flex-1 truncate rounded bg-background/70 px-1.5 py-0.5 text-foreground">{url}</code>
        <Button size="sm" variant="outline" onClick={copy}>
          <Copy /> Copy link
        </Button>
        {onClose && (
          <Button size="sm" variant="ghost" onClick={onClose}>
            Close
          </Button>
        )}
      </div>
    </div>
  )
}

/** The three ways to connect a mailbox. Sign-in options the server isn't set up for are shown disabled with a hint. */
function ConnectChooser({ meta, busy, onClose, onSignIn, onPassword }: {
  meta: OutreachMeta
  busy: string | null
  onClose: () => void
  onSignIn: (p: OAuthProvider) => void
  onPassword: () => void
}) {
  const o = meta.oauth
  const notSetUp = "Not set up on this Lead Orbit server yet. Ask your Lead Orbit admin, or use an app password."
  const option = (p: {
    id: string
    title: string
    sub: string
    note?: string
    warn?: string | null
    disabled?: boolean
    hint?: string | null
    onClick: () => void
    loading?: boolean
  }) => (
    <div className="rounded-lg border p-3" data-testid={`connect-${p.id}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="font-medium">{p.title}</div>
          <div className="text-xs text-muted-foreground">{p.sub}</div>
          {p.note && <div className="mt-1 text-xs text-muted-foreground">{p.note}</div>}
          {p.warn && <div className="mt-1 text-xs text-warning-strong">{p.warn}</div>}
          {p.hint && <div className="mt-1 text-xs text-muted-foreground" data-testid="connect-hint">{p.hint}</div>}
        </div>
        <Button className="shrink-0" variant={p.disabled ? 'outline' : 'default'} disabled={p.disabled || !!busy} loading={p.loading} onClick={p.onClick}>
          {p.id === 'password' ? 'Set up' : 'Sign in'}
        </Button>
      </div>
    </div>
  )
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-w-xl" data-testid="connect-chooser">
        <DialogHeader>
          <DialogTitle>Connect a mailbox</DialogTitle>
          <DialogDescription>Emails are sent from this mailbox itself. Lead Orbit never sees your password when you sign in.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          {option({
            id: 'microsoft',
            title: 'Sign in with Microsoft',
            sub: 'Outlook, Hotmail and Microsoft 365. Sends and reads replies and bounces.',
            disabled: !o.microsoft.available,
            hint: o.microsoft.available ? null : notSetUp,
            loading: busy === 'microsoft',
            onClick: () => onSignIn('microsoft'),
          })}
          {o.microsoft.available && o.microsoft.admin_consent_url && <AdminConsentHelp url={o.microsoft.admin_consent_url} />}
          {option({
            id: 'google',
            title: 'Sign in with Google',
            sub: 'Gmail and Google Workspace. Send-only permission.',
            note: 'Replies are tracked through Lead Orbit and forwarded to your Gmail. Bounces stay in your Gmail.',
            warn: o.google.available && !o.inbound_ready
              ? "Reply tracking for Gmail isn't set up on this server, so sequences can't send from a Gmail signed in this way yet. Use an app password instead, or ask your Lead Orbit admin."
              : null,
            disabled: !o.google.available,
            hint: o.google.available ? null : notSetUp,
            loading: busy === 'google',
            onClick: () => onSignIn('google'),
          })}
          {option({
            id: 'password',
            title: 'Use an app password (any provider)',
            sub: 'Gmail, Zoho, Outlook, Hostinger, GoDaddy or any mailbox with SMTP and IMAP.',
            onClick: onPassword,
          })}
        </div>
      </DialogContent>
    </Dialog>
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
          smtp_host: mailbox.smtp_host ?? '',
          smtp_port: mailbox.smtp_port ?? 465,
          smtp_security: mailbox.smtp_security ?? 'ssl',
          imap_host: mailbox.imap_host ?? '',
          imap_port: mailbox.imap_port ?? 993,
          imap_security: mailbox.imap_security ?? 'ssl',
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
  /** Signed in with Microsoft or Google: no provider, server or password settings. */
  const signedIn = !!mailbox && mailbox.auth_type !== 'password'
  const payload = (): MailboxInput => ({ ...f, username: f.username?.trim() || null, signature: f.signature?.trim() || null, footer: f.footer?.trim() || null })
  const signedInPayload = (): Partial<MailboxInput> => {
    const p = payload()
    return {
      from_name: p.from_name,
      daily_cap: p.daily_cap,
      warmup: p.warmup,
      min_delay_seconds: p.min_delay_seconds,
      max_delay_seconds: p.max_delay_seconds,
      signature: p.signature,
      footer: p.footer,
    }
  }

  const test = async () => {
    if (mailbox && (signedIn || !f.password)) {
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
        const body: Partial<MailboxInput> = signedIn ? signedInPayload() : payload()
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
          <DialogDescription>
            {signedIn
              ? `Signed in with ${AUTH_LABEL[mailbox.auth_type]} as ${mailbox.account ?? mailbox.email}. To use another account, remove this mailbox and sign in again.`
              : 'Sending uses SMTP and replies are read with IMAP. Your password is stored encrypted and never shown again.'}
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 sm:grid-cols-2">
          {signedIn ? (
            <Field label="Email address" htmlFor="mb-email">
              <Input id="mb-email" value={f.email} disabled />
            </Field>
          ) : (
          <>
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
          </>
          )}
          <Field label="Sender name" htmlFor="mb-name">
            <Input id="mb-name" value={f.from_name} maxLength={120} onChange={(e) => set({ from_name: e.target.value })} placeholder="Priya from Acme" />
          </Field>
          {!signedIn && (
          <>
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
          </>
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
        {result && <TestResultView result={result} auth={mailbox?.auth_type ?? 'password'} />}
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

function TestResultView({ result, auth }: { result: TestResult; auth: MailboxAuth }) {
  const l = testLabels(auth)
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
      {row(l.send, result.smtp)}
      {row(l.read, result.imap)}
    </div>
  )
}
