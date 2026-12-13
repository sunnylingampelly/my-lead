/** The WhatsApp inbox: conversations (open / mine / unread / closed, search), the thread with delivery ticks, free
 *  replies inside Meta's 24-hour window and approved templates after it, assignment and close / reopen. Polls every
 *  ~5 s. On a test number, "Test tools" pretend someone wrote in and mark sent messages delivered or read. */
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, ArrowLeft, CheckCircle2, ExternalLink, FileText, FlaskConical, RotateCcw, Search, Send, Settings2 } from 'lucide-react'
import { WhatsAppIcon } from '@/components/icons/WhatsAppIcon'
import { errorMessage } from '@/api/client'
import { useCrmTeam } from '@/api/crm'
import { useWhatsAppStatus, whatsappApi, wqk } from '@/api/whatsapp'
import { EmptyState, ErrorState, FullPageSpinner, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn, formatDateTime, timeAgo } from '@/lib/utils'
import type { WaConversation, WaConversationDetail, WaMessage } from '@/types/whatsapp'
import { NotConnected, SendTemplateDialog, StatusTicks, WhatsAppOff } from './components'

const FILTERS: [string, string][] = [['open', 'Open'], ['mine', 'Mine'], ['unread', 'Unread'], ['closed', 'Closed']]
const POLL = 5000

const displayName = (c: WaConversation) => c.contact?.name || c.profile_name || c.phone

export function WhatsAppInboxPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const enabled = !!app?.whatsapp_enabled
  const status = useWhatsAppStatus(appId, enabled)
  const [params, setParams] = useSearchParams()
  const selected = params.get('c')
  const [filter, setFilter] = useState('open')
  const [q, setQ] = useState('')
  const [tools, setTools] = useState(false)
  const connected = !!status.data?.connected

  const list = useQuery({
    queryKey: [...wqk.conversations(appId), filter, q],
    queryFn: () => whatsappApi(appId).conversations({ filter, q: q.trim() || undefined }),
    refetchInterval: POLL,
    enabled: enabled && connected,
  })

  if (!enabled) return <WhatsAppOff />
  if (status.isLoading) return <FullPageSpinner />
  if (status.isError) return <ErrorState error={status.error} onRetry={() => status.refetch()} />

  const crumbs = [{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'WhatsApp' }]
  if (!connected)
    return (
      <div>
        <PageHeader title="WhatsApp inbox" breadcrumbs={crumbs} />
        <Card>
          <NotConnected what="the inbox" />
        </Card>
      </div>
    )
  const simulated = !!status.data?.account?.simulated

  return (
    <div>
      <PageHeader
        title="WhatsApp inbox"
        description={
          <span className="flex flex-wrap items-center gap-2">
            Messages to {status.data?.account?.display_phone ?? 'your number'}
            {simulated && (
              <Badge variant="warning">
                <FlaskConical className="size-3" /> Test number
              </Badge>
            )}
            {!!list.data?.unread && <Badge>{list.data.unread} unread</Badge>}
          </span>
        }
        breadcrumbs={crumbs}
        actions={
          <>
            {simulated && can('chat.reply') && (
              <Button variant="outline" onClick={() => setTools(true)} data-testid="wa-test-tools">
                <FlaskConical /> Test tools
              </Button>
            )}
            {can('settings.read') && (
              <Button variant="outline" size="icon" aria-label="WhatsApp setup" asChild>
                <Link to={`/apps/${appId}/whatsapp/setup`}>
                  <Settings2 />
                </Link>
              </Button>
            )}
          </>
        }
      />
      <Card className="grid h-[calc(100vh-190px)] min-h-[520px] overflow-hidden md:grid-cols-[300px_minmax(0,1fr)] xl:grid-cols-[300px_minmax(0,1fr)_280px]">
        <aside className={cn('flex min-h-0 min-w-0 flex-col border-r', selected && 'hidden md:flex')}>
          <div className="space-y-2 border-b p-3">
            <div className="flex gap-1 overflow-x-auto" role="tablist" aria-label="Filter">
              {FILTERS.map(([k, label]) => (
                <button
                  key={k}
                  role="tab"
                  aria-selected={filter === k}
                  onClick={() => setFilter(k)}
                  className={cn('whitespace-nowrap rounded-md px-2 py-1 text-xs font-medium', filter === k ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted')}
                >
                  {label}
                  {k === 'unread' && list.data?.unread ? ` ${list.data.unread}` : ''}
                </button>
              ))}
            </div>
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
              <Input aria-label="Search conversations" placeholder="Search name or number" className="pl-8" value={q} onChange={(e) => setQ(e.target.value)} />
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto" data-testid="wa-conversation-list">
            {list.isLoading ? (
              <LoadingRows />
            ) : list.isError ? (
              <ErrorState error={list.error} onRetry={() => list.refetch()} />
            ) : !list.data?.items.length ? (
              <EmptyState icon={WhatsAppIcon} title="No conversations" description={filter === 'open' ? 'When someone writes to your WhatsApp number, it shows up here.' : 'Nothing here right now.'} />
            ) : (
              <ul>
                {list.data.items.map((c) => (
                  <ConversationRow key={c.id} c={c} active={c.id === selected} onClick={() => setParams({ c: c.id })} />
                ))}
              </ul>
            )}
          </div>
        </aside>
        {selected ? (
          <Conversation key={selected} id={selected} onBack={() => setParams({})} />
        ) : (
          <div className="hidden items-center justify-center md:flex xl:col-span-2">
            <EmptyState icon={WhatsAppIcon} title="Pick a conversation" description="Reply freely for 24 hours after someone writes to you. After that, send an approved template." />
          </div>
        )}
      </Card>
      {tools && <TestTools onClose={() => setTools(false)} onOpen={(id) => setParams({ c: id })} />}
    </div>
  )
}

function ConversationRow({ c, active, onClick }: { c: WaConversation; active: boolean; onClick: () => void }) {
  return (
    <li>
      <button type="button" onClick={onClick} data-testid="wa-conversation-row" className={cn('flex w-full flex-col gap-0.5 border-b px-3 py-2.5 text-left hover:bg-muted/50', active && 'bg-accent/60')}>
        <div className="flex items-center gap-2">
          <span className={cn('min-w-0 flex-1 truncate text-sm', c.unread ? 'font-semibold' : 'font-medium')}>{displayName(c)}</span>
          {c.last_message_at && <span className="shrink-0 text-[11px] text-muted-foreground">{timeAgo(c.last_message_at)}</span>}
        </div>
        <p className="truncate text-xs text-muted-foreground" dir="auto">
          {c.preview}
        </p>
        <div className="flex flex-wrap items-center gap-1">
          {c.status === 'closed' ? <Badge variant="secondary">Closed</Badge> : c.window_open ? <Badge variant="success">Can reply</Badge> : <Badge variant="outline">Template only</Badge>}
          {c.contact?.opted_out && <Badge variant="warning">Opted out</Badge>}
          {c.assignee && <span className="truncate text-[11px] text-muted-foreground">→ {c.assignee.name}</span>}
          {c.unread > 0 && <span className="ml-auto rounded-full bg-primary px-1.5 text-[10px] font-semibold text-primary-foreground">{c.unread}</span>}
        </div>
      </button>
    </li>
  )
}

// ------------------------------------------------------------------ one conversation

function Conversation({ id, onBack }: { id: string; onBack: () => void }) {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const api = whatsappApi(appId)
  const qc = useQueryClient()
  const d = useQuery({ queryKey: wqk.conversation(appId, id), queryFn: () => api.conversation(id), refetchInterval: POLL })
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [pick, setPick] = useState(false)
  const listRef = useRef<HTMLDivElement>(null)
  const lastCount = useRef(0)
  const n = d.data?.messages.length ?? 0

  // Opening a conversation clears its unread count on the server: refresh the list once it has loaded.
  const loaded = !!d.data
  useEffect(() => {
    if (loaded) qc.invalidateQueries({ queryKey: wqk.conversations(appId) })
  }, [loaded, qc, appId])
  useEffect(() => {
    if (n !== lastCount.current) {
      lastCount.current = n
      listRef.current?.scrollTo({ top: listRef.current.scrollHeight })
    }
  }, [n])

  if (d.isLoading) return <div className="xl:col-span-2"><LoadingRows /></div>
  if (d.isError || !d.data) return <div className="xl:col-span-2"><ErrorState error={d.error} onRetry={() => d.refetch()} /></div>
  const c: WaConversationDetail = d.data
  const closed = c.status === 'closed'
  const reply = can('chat.reply')

  const refresh = () => {
    qc.invalidateQueries({ queryKey: wqk.conversation(appId, id) })
    qc.invalidateQueries({ queryKey: wqk.conversations(appId) })
  }
  async function act(fn: () => Promise<unknown>, ok?: string) {
    setBusy(true)
    try {
      await fn()
      if (ok) toast.success(ok)
      refresh()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  async function send() {
    const body = text.trim()
    if (!body) return
    await act(async () => {
      const m = await api.reply(id, body)
      setText('')
      if (m.status === 'failed') toast.error(m.error ? `WhatsApp didn’t accept it: ${m.error}` : 'WhatsApp didn’t accept the message')
    })
  }

  return (
    <>
      <section className="flex min-h-0 min-w-0 flex-col xl:border-r" aria-label="Conversation">
        <header className="flex flex-wrap items-center gap-2 border-b px-3 py-2">
          <Button variant="ghost" size="icon" className="md:hidden" aria-label="Back to list" onClick={onBack}>
            <ArrowLeft />
          </Button>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold">{displayName(c)}</p>
            <p className="truncate text-xs text-muted-foreground">
              {c.phone}
              {c.assignee ? ` · ${c.assignee.name}` : ''}
              {closed ? ' · Closed' : ''}
            </p>
          </div>
          {c.contact && (
            <Button variant="ghost" size="sm" asChild className="xl:hidden">
              <Link to={`/apps/${appId}/audience/contacts/${c.contact.id}`}>
                <ExternalLink /> Contact
              </Link>
            </Button>
          )}
          {reply &&
            (closed ? (
              <Button size="sm" variant="outline" loading={busy} onClick={() => act(() => api.setStatus(id, 'open'))}>
                <RotateCcw /> Reopen
              </Button>
            ) : (
              <Button size="sm" variant="outline" loading={busy} onClick={() => act(() => api.setStatus(id, 'closed'), 'Conversation closed')} data-testid="wa-close">
                <CheckCircle2 /> Close
              </Button>
            ))}
        </header>
        <div ref={listRef} className="min-h-0 flex-1 space-y-2 overflow-y-auto bg-[#efeae2] p-4 dark:bg-muted/20" role="log" aria-live="polite" data-testid="wa-thread">
          {c.messages.length === 0 && <p className="text-center text-xs text-muted-foreground">No messages yet.</p>}
          {c.messages.map((m) => (
            <Bubble key={m.id} m={m} />
          ))}
        </div>
        {reply && (
          <div className="border-t p-3">
            {c.contact?.opted_out && (
              <p className="mb-2 flex items-start gap-2 rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-xs text-warning-strong">
                <AlertTriangle className="mt-0.5 size-3.5 shrink-0" /> They replied STOP, so marketing messages won’t be sent to them. You can still answer their questions.
              </p>
            )}
            {c.window_open ? (
              <form
                className="flex items-end gap-2"
                onSubmit={(e) => {
                  e.preventDefault()
                  send()
                }}
              >
                <Textarea
                  aria-label="Reply"
                  dir="auto"
                  rows={2}
                  maxLength={4096}
                  value={text}
                  placeholder="Write a reply…"
                  className="min-h-[44px] flex-1 resize-none"
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault()
                      send()
                    }
                  }}
                  data-testid="wa-reply-input"
                />
                <Button type="button" variant="outline" size="icon" aria-label="Send a template" title="Send a template" onClick={() => setPick(true)} disabled={!c.contact}>
                  <FileText />
                </Button>
                <Button type="submit" size="icon" aria-label="Send" disabled={busy || !text.trim()} data-testid="wa-reply-send">
                  <Send />
                </Button>
              </form>
            ) : (
              <div className="flex flex-col gap-2 rounded-md border bg-muted/40 px-3 py-2.5 text-sm sm:flex-row sm:items-center" data-testid="wa-window-closed">
                <p className="flex-1 text-muted-foreground">More than 24 hours since they last wrote — send a template.</p>
                <Button size="sm" onClick={() => setPick(true)} disabled={!c.contact} data-testid="wa-pick-template">
                  <FileText /> Send a template
                </Button>
              </div>
            )}
            {!c.contact && <p className="mt-1 text-xs text-muted-foreground">Templates need a contact; this number isn’t linked to one yet.</p>}
            {c.window_open && c.window_closes_at && (
              <p className="mt-1 text-[11px] text-muted-foreground" title={formatDateTime(c.window_closes_at)}>
                Free replies until {formatDateTime(c.window_closes_at)}
              </p>
            )}
          </div>
        )}
      </section>
      <DetailsPanel c={c} onChange={refresh} />
      <SendTemplateDialog
        open={pick}
        onClose={() => setPick(false)}
        marketingBlocked={!c.contact?.whatsapp_consent || !!c.contact?.opted_out}
        onSend={async (templateId, variables) => {
          try {
            const m = await api.sendTemplate(id, templateId, variables)
            if (m.status === 'failed') toast.error(m.error ? `WhatsApp didn’t accept it: ${m.error}` : 'WhatsApp didn’t accept the message')
            else toast.success('Template sent')
            setPick(false)
            refresh()
          } catch (e) {
            toast.error(errorMessage(e))
          }
        }}
      />
    </>
  )
}

function Bubble({ m }: { m: WaMessage }) {
  const inbound = m.direction === 'in'
  return (
    <div className={cn('flex flex-col', inbound ? 'items-start' : 'items-end')} data-testid="wa-message">
      <div
        dir="auto"
        className={cn(
          'max-w-[80%] whitespace-pre-wrap break-words rounded-lg px-3 py-2 text-sm shadow-sm',
          inbound ? 'rounded-tl-none bg-card' : 'rounded-tr-none bg-[#d9fdd3] text-zinc-900 dark:bg-emerald-900/60 dark:text-zinc-50',
          m.status === 'failed' && 'ring-1 ring-destructive',
        )}
      >
        {m.kind === 'template' && (
          <p className="mb-1 flex items-center gap-1 text-[11px] font-medium text-muted-foreground">
            <FileText className="size-3" /> Template{m.campaign_id ? ' · broadcast' : ''}
          </p>
        )}
        {m.body || <span className="italic text-muted-foreground">[{m.kind}]</span>}
      </div>
      <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
        {!inbound && (m.author?.name ?? (m.campaign_id ? 'Broadcast' : 'Lead Orbit'))}
        {!inbound && ' · '}
        <span title={formatDateTime(m.created_at)}>{timeAgo(m.created_at)}</span>
        {!inbound && <StatusTicks status={m.status} error={m.error} />}
        {m.status === 'failed' && m.error && <span className="text-destructive">{m.error}</span>}
      </p>
    </div>
  )
}

function DetailsPanel({ c, onChange }: { c: WaConversationDetail; onChange: () => void }) {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const team = useCrmTeam(appId, can('chat.reply'))
  return (
    <aside className="hidden min-h-0 overflow-y-auto p-4 text-sm xl:block" aria-label="Contact details">
      <h2 className="font-semibold">{displayName(c)}</h2>
      <p className="text-xs text-muted-foreground">{c.phone}</p>
      {c.profile_name && c.contact?.name !== c.profile_name && <p className="text-xs text-muted-foreground">WhatsApp name: {c.profile_name}</p>}
      {c.contact ? (
        <div className="mt-3 space-y-1.5 rounded-md border p-2 text-xs">
          <p>
            WhatsApp opt-in:{' '}
            {c.contact.opted_out ? (
              <Badge variant="warning">Opted out (STOP)</Badge>
            ) : c.contact.whatsapp_consent ? (
              <Badge variant="success">Given</Badge>
            ) : (
              <Badge variant="secondary">Not given</Badge>
            )}
          </p>
          {!c.contact.whatsapp_consent && !c.contact.opted_out && <p className="text-muted-foreground">Utility templates and replies are fine; marketing templates need their opt-in.</p>}
          <Link className="inline-flex items-center gap-1 font-medium text-primary hover:underline" to={`/apps/${appId}/audience/contacts/${c.contact.id}`} data-testid="wa-open-contact">
            <ExternalLink className="size-3" /> Open contact
          </Link>
        </div>
      ) : (
        <p className="mt-3 text-xs text-muted-foreground">Not linked to a contact yet.</p>
      )}
      <div className="mt-3 text-xs">
        {c.window_open && c.window_closes_at ? (
          <p className="text-success-strong">Reply window open until {formatDateTime(c.window_closes_at)}</p>
        ) : (
          <p className="text-muted-foreground">Reply window closed: only templates can be sent.</p>
        )}
      </div>
      {can('chat.reply') && (
        <div className="mt-4">
          <Field label="Assigned to" htmlFor="wa-assign">
            <Select
              id="wa-assign"
              value={c.assignee?.id ?? ''}
              onChange={async (e) => {
                try {
                  await whatsappApi(appId).assign(c.id, e.target.value || null)
                  onChange()
                } catch (err) {
                  toast.error(errorMessage(err))
                }
              }}
            >
              <option value="">Unassigned</option>
              {c.assignee && !team.data?.some((u) => u.id === c.assignee!.id) && <option value={c.assignee.id}>{c.assignee.name}</option>}
              {team.data?.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.full_name || u.email}
                </option>
              ))}
            </Select>
          </Field>
        </div>
      )}
    </aside>
  )
}

// ------------------------------------------------------------------ test number tools

function TestTools({ onClose, onOpen }: { onClose: () => void; onOpen: (conversationId: string) => void }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const api = whatsappApi(appId)
  const qc = useQueryClient()
  const [form, setForm] = useState({ phone: '+91 98765 43210', name: 'Test Lead', text: 'Hi! I’d like to know your prices.' })
  const [busy, setBusy] = useState<string | null>(null)
  const outbox = useQuery({ queryKey: wqk.outbox(appId), queryFn: () => api.testOutbox(20) })
  const refresh = () => qc.invalidateQueries({ queryKey: wqk.all(appId) })

  const inbound = async () => {
    setBusy('in')
    try {
      const r = await api.testInbound({ phone: form.phone, text: form.text, name: form.name || null })
      toast.success('Message received')
      refresh()
      if (r.conversation_id) {
        onOpen(r.conversation_id)
        onClose()
      }
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  const receipts = async (status: 'delivered' | 'read') => {
    setBusy(status)
    try {
      const r = await api.testReceipts(status)
      toast.success(r.updated ? `${r.updated} message${r.updated === 1 ? '' : 's'} marked ${status}` : 'No sent messages to update')
      refresh()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Test tools</DialogTitle>
          <DialogDescription>Your test number never reaches real phones. Pretend someone wrote to you, and play Meta’s delivery receipts.</DialogDescription>
        </DialogHeader>
        <section className="space-y-3">
          <h3 className="text-sm font-semibold">Pretend someone wrote to you</h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Their number (with country code)" htmlFor="tt-phone">
              <Input id="tt-phone" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} maxLength={20} />
            </Field>
            <Field label="Their WhatsApp name" htmlFor="tt-name">
              <Input id="tt-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} maxLength={120} />
            </Field>
          </div>
          <Field label="Message" htmlFor="tt-text" hint="Try STOP or START to see opt-out and opt-in work.">
            <Textarea id="tt-text" rows={2} value={form.text} onChange={(e) => setForm({ ...form, text: e.target.value })} maxLength={1000} />
          </Field>
          <Button onClick={inbound} loading={busy === 'in'} disabled={!form.phone.trim() || !form.text.trim()} data-testid="tt-inbound">
            Receive message
          </Button>
        </section>
        <section className="space-y-2 border-t pt-4">
          <h3 className="text-sm font-semibold">Delivery receipts</h3>
          <p className="text-xs text-muted-foreground">Mark the messages you sent as delivered or read, as Meta would.</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" onClick={() => receipts('delivered')} loading={busy === 'delivered'}>
              Mark delivered
            </Button>
            <Button variant="outline" size="sm" onClick={() => receipts('read')} loading={busy === 'read'} data-testid="tt-read">
              Mark read
            </Button>
          </div>
        </section>
        <section className="space-y-2 border-t pt-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold">Test outbox</h3>
            <Button variant="ghost" size="sm" onClick={() => outbox.refetch()}>
              Refresh
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">What would have been sent to Meta, newest first.</p>
          {outbox.isLoading ? (
            <LoadingRows rows={2} />
          ) : outbox.isError ? (
            <ErrorState error={outbox.error} onRetry={() => outbox.refetch()} />
          ) : !outbox.data?.items.length ? (
            <p className="text-sm text-muted-foreground">Nothing sent yet.</p>
          ) : (
            <ul className="max-h-64 space-y-2 overflow-y-auto">
              {outbox.data.items.map((m, i) => (
                <li key={String(m.id ?? i)} className="rounded-md border bg-muted/30 p-2">
                  <pre className="whitespace-pre-wrap break-all font-mono text-[11px]">{JSON.stringify(m, null, 2)}</pre>
                </li>
              ))}
            </ul>
          )}
        </section>
      </DialogContent>
    </Dialog>
  )
}
