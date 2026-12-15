/** The WhatsApp inbox: conversations (open / mine / unread / closed, search), the thread with delivery ticks, free
 *  replies inside Meta's 24-hour window and approved templates after it, assignment and close / reopen. Polls every
 *  ~5 s. On a test number, "Test tools" pretend someone wrote in and mark sent messages delivered or read. */
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, ArrowLeft, CheckCheck, CheckCircle2, ExternalLink, FileText, FlaskConical, Lock, Paperclip, RotateCcw, Search, Send, Settings2, UserRound } from 'lucide-react'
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
import { cn, formatDateTime } from '@/lib/utils'
import type { WaConversation, WaConversationDetail, WaMessage } from '@/types/whatsapp'
import { NotConnected, SendTemplateDialog, WaAvatar, WaDayPill, WaMessageBubble, WaPill, WaWallpaper, WhatsAppOff } from './components'
import { dayKey, listTime } from './format'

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
            {simulated && can('whatsapp.reply') && (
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
      <Card className="grid h-[calc(100vh-190px)] min-h-[520px] overflow-hidden border-[#d1d7db] p-0 dark:border-[#222d34] md:grid-cols-[340px_minmax(0,1fr)] xl:grid-cols-[340px_minmax(0,1fr)_300px]">
        <aside className={cn('flex min-h-0 min-w-0 flex-col border-r border-[#e9edef] bg-white dark:border-[#222d34] dark:bg-[#111b21]', selected && 'hidden md:flex')}>
          <div className="flex items-center gap-3 bg-[#f0f2f5] px-4 py-2.5 dark:bg-[#202c33]">
            <WhatsAppIcon className="size-6" />
            <span className="flex-1 text-[15px] font-semibold text-[#111b21] dark:text-[#e9edef]">Chats</span>
            {!!list.data?.unread && <span className="rounded-full bg-[#25D366] px-2 py-0.5 text-[11px] font-semibold text-white">{list.data.unread}</span>}
          </div>
          <div className="space-y-2 px-3 pb-2 pt-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2 size-4 text-[#54656f] dark:text-[#8696a0]" />
              <input
                aria-label="Search conversations"
                placeholder="Search name or number"
                className="h-8 w-full rounded-lg bg-[#f0f2f5] pl-10 pr-3 text-[14px] text-[#111b21] outline-none placeholder:text-[#667781] focus:ring-1 focus:ring-[#00a884] dark:bg-[#202c33] dark:text-[#e9edef] dark:placeholder:text-[#8696a0]"
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </div>
            <div className="flex gap-1.5 overflow-x-auto" role="tablist" aria-label="Filter">
              {FILTERS.map(([k, label]) => (
                <button
                  key={k}
                  role="tab"
                  aria-selected={filter === k}
                  onClick={() => setFilter(k)}
                  className={cn(
                    'whitespace-nowrap rounded-full px-3 py-1 text-[13px] transition-colors',
                    filter === k ? 'bg-[#d9fdd3] text-[#008069] dark:bg-[#0a332c] dark:text-[#00a884]' : 'bg-[#f0f2f5] text-[#54656f] hover:bg-[#e9edef] dark:bg-[#202c33] dark:text-[#8696a0] dark:hover:bg-[#2a3942]',
                  )}
                >
                  {label}
                  {k === 'unread' && list.data?.unread ? ` ${list.data.unread}` : ''}
                </button>
              ))}
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto" data-testid="wa-conversation-list">
            {list.isLoading ? (
              <LoadingRows />
            ) : list.isError ? (
              <ErrorState error={list.error} onRetry={() => list.refetch()} />
            ) : !list.data?.items.length ? (
              <EmptyState icon={WhatsAppIcon} title="No chats" description={filter === 'open' ? 'When someone writes to your WhatsApp number, it shows up here.' : 'Nothing here right now.'} />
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
          <div className="hidden flex-col items-center justify-center gap-3 border-b-[6px] border-[#25D366] bg-[#f0f2f5] px-8 text-center dark:bg-[#222e35] md:flex xl:col-span-2">
            <WhatsAppIcon className="size-16 opacity-80" />
            <h2 className="text-2xl font-light text-[#41525d] dark:text-[#e9edef]">WhatsApp for {app!.name}</h2>
            <p className="max-w-md text-sm text-[#667781] dark:text-[#8696a0]">Pick a chat to reply. You can reply freely for 24 hours after someone writes to you; after that, send an approved template.</p>
          </div>
        )}
      </Card>
      {tools && <TestTools onClose={() => setTools(false)} onOpen={(id) => setParams({ c: id })} />}
    </div>
  )
}

function ConversationRow({ c, active, onClick }: { c: WaConversation; active: boolean; onClick: () => void }) {
  const name = displayName(c)
  const ours = (c.preview ?? '').startsWith('You: ')
  return (
    <li>
      <button
        type="button"
        onClick={onClick}
        data-testid="wa-conversation-row"
        className={cn('flex w-full items-center gap-3 px-3 text-left hover:bg-[#f5f6f6] dark:hover:bg-[#202c33]', active && 'bg-[#f0f2f5] dark:bg-[#2a3942]')}
      >
        <WaAvatar name={name} size={46} />
        <div className="min-w-0 flex-1 border-b border-[#e9edef] py-3 dark:border-[#222d34]">
          <div className="flex items-baseline gap-2">
            <span className={cn('min-w-0 flex-1 truncate text-[16px] text-[#111b21] dark:text-[#e9edef]', c.unread && 'font-semibold')}>{name}</span>
            {c.last_message_at && <span className={cn('shrink-0 text-[12px]', c.unread ? 'font-medium text-[#1fa855]' : 'text-[#667781] dark:text-[#8696a0]')}>{listTime(c.last_message_at)}</span>}
          </div>
          <div className="mt-0.5 flex items-center gap-1.5">
            <p className="min-w-0 flex-1 truncate text-[14px] text-[#667781] dark:text-[#8696a0]" dir="auto">
              {ours ? <CheckCheck className="mr-0.5 inline size-4 align-[-3px]" /> : null}
              {ours ? (c.preview ?? '').slice(5) : c.preview}
            </p>
            {c.status === 'closed' && <span className="shrink-0 rounded bg-[#f0f2f5] px-1.5 text-[11px] text-[#667781] dark:bg-[#202c33] dark:text-[#8696a0]">Closed</span>}
            {c.contact?.opted_out && <span className="shrink-0 rounded bg-[#ffeecd] px-1.5 text-[11px] text-[#8a6d1f] dark:bg-[#3b3015] dark:text-[#ffd279]">STOP</span>}
            {c.unread > 0 && <span className="flex h-5 min-w-5 shrink-0 items-center justify-center rounded-full bg-[#25D366] px-1.5 text-[11px] font-semibold text-white">{c.unread}</span>}
          </div>
          {c.assignee && <p className="mt-0.5 truncate text-[11.5px] text-[#667781] dark:text-[#8696a0]">→ {c.assignee.name}</p>}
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
  const fileRef = useRef<HTMLInputElement>(null)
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
  const reply = can('whatsapp.reply')
  const name = displayName(c)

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

  async function attach(file: File) {
    if (file.size > 16 * 1024 * 1024) {
      toast.error('WhatsApp accepts files up to 16 MB')
      return
    }
    await act(async () => {
      const m = await api.sendMedia(id, file, text)
      setText('')
      if (m.status === 'failed') toast.error(m.error ? `WhatsApp didn’t accept it: ${m.error}` : 'WhatsApp didn’t accept the file')
    })
  }

  const iconBtn = 'inline-flex size-9 items-center justify-center rounded-full text-[#54656f] hover:bg-black/5 disabled:opacity-50 dark:text-[#aebac1] dark:hover:bg-white/10'

  return (
    <>
      <section className="flex min-h-0 min-w-0 flex-col xl:border-r xl:border-[#e9edef] xl:dark:border-[#222d34]" aria-label="Conversation">
        <header className="flex items-center gap-3 bg-[#f0f2f5] px-4 py-2 dark:bg-[#202c33]">
          <button type="button" className={cn(iconBtn, 'md:hidden')} aria-label="Back to chats" onClick={onBack}>
            <ArrowLeft className="size-5" />
          </button>
          <WaAvatar name={name} size={40} />
          <div className="min-w-0 flex-1">
            <p className="truncate text-[16px] text-[#111b21] dark:text-[#e9edef]">{name}</p>
            <p className="truncate text-[13px] text-[#667781] dark:text-[#8696a0]">
              {c.phone}
              {c.assignee ? ` · ${c.assignee.name}` : ''}
              {closed ? ' · Closed' : ''}
            </p>
          </div>
          {c.contact && (
            <Link to={`/apps/${appId}/audience/contacts/${c.contact.id}`} className={cn(iconBtn, 'xl:hidden')} aria-label="Open contact" title="Open contact">
              <UserRound className="size-5" />
            </Link>
          )}
          {reply &&
            (closed ? (
              <button type="button" className={iconBtn} disabled={busy} onClick={() => act(() => api.setStatus(id, 'open'))} aria-label="Reopen chat" title="Reopen chat">
                <RotateCcw className="size-5" />
              </button>
            ) : (
              <button type="button" className={iconBtn} disabled={busy} onClick={() => act(() => api.setStatus(id, 'closed'), 'Chat closed')} aria-label="Close chat" title="Close chat" data-testid="wa-close">
                <CheckCircle2 className="size-5" />
              </button>
            ))}
        </header>
        <div ref={listRef} className="min-h-0 flex-1 overflow-y-auto" role="log" aria-live="polite" data-testid="wa-thread">
          <WaWallpaper className="min-h-full px-[5%] py-3">
            <Thread messages={c.messages} />
          </WaWallpaper>
        </div>
        {reply && (
          <div className="bg-[#f0f2f5] px-3 py-2 dark:bg-[#202c33]">
            {c.contact?.opted_out && (
              <p className="mb-2 flex items-start gap-2 rounded-lg bg-[#ffeecd] px-3 py-2 text-xs text-[#54656f] dark:bg-[#1d2a30] dark:text-[#ffd279]">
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
                <button type="button" className={iconBtn} aria-label="Attach a photo or file" title="Attach a photo or file (what you typed becomes its caption)" onClick={() => fileRef.current?.click()} disabled={busy} data-testid="wa-attach">
                  <Paperclip className="size-5" />
                </button>
                <input
                  ref={fileRef}
                  type="file"
                  className="hidden"
                  accept=".jpg,.jpeg,.png,.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,.csv,.mp4,.3gp,.mp3,.ogg,.aac,.m4a,.amr"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    e.target.value = ''
                    if (f) void attach(f)
                  }}
                  data-testid="wa-file-input"
                />
                <button type="button" className={iconBtn} aria-label="Send a template" title="Send a template" onClick={() => setPick(true)} disabled={!c.contact}>
                  <FileText className="size-5" />
                </button>
                <textarea
                  aria-label="Reply"
                  dir="auto"
                  rows={1}
                  maxLength={4096}
                  value={text}
                  placeholder="Type a message"
                  className="max-h-32 min-h-[42px] flex-1 resize-none rounded-lg bg-white px-3 py-2.5 text-[15px] text-[#111b21] outline-none placeholder:text-[#667781] dark:bg-[#2a3942] dark:text-[#e9edef] dark:placeholder:text-[#8696a0]"
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault()
                      send()
                    }
                  }}
                  data-testid="wa-reply-input"
                />
                <button
                  type="submit"
                  aria-label="Send"
                  disabled={busy || !text.trim()}
                  className="inline-flex size-[42px] shrink-0 items-center justify-center rounded-full bg-[#00a884] text-white shadow hover:bg-[#008f72] disabled:opacity-50"
                  data-testid="wa-reply-send"
                >
                  <Send className="size-5" />
                </button>
              </form>
            ) : (
              <div className="flex flex-col items-center gap-2 py-1 text-center" data-testid="wa-window-closed">
                <p className="rounded-lg bg-[#ffeecd] px-3 py-1.5 text-[12.5px] text-[#54656f] dark:bg-[#1d2a30] dark:text-[#ffd279]">More than 24 hours since they last wrote, so WhatsApp only allows an approved template now.</p>
                <button
                  type="button"
                  onClick={() => setPick(true)}
                  disabled={!c.contact}
                  className="inline-flex items-center gap-2 rounded-full bg-[#00a884] px-4 py-2 text-sm font-medium text-white hover:bg-[#008f72] disabled:opacity-50"
                  data-testid="wa-pick-template"
                >
                  <FileText className="size-4" /> Send a template
                </button>
              </div>
            )}
            {!c.contact && <p className="mt-1 text-xs text-[#667781]">Templates need a contact; this number isn’t linked to one yet.</p>}
            {c.window_open && c.window_closes_at && (
              <p className="mt-1 pl-12 text-[11px] text-[#667781] dark:text-[#8696a0]" title={formatDateTime(c.window_closes_at)}>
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

/** Messages grouped like WhatsApp: a day pill when the date changes, a tail on the first bubble of each run. */
function Thread({ messages }: { messages: WaMessage[] }) {
  if (!messages.length) return <WaPill tone="notice">No messages yet.</WaPill>
  return (
    <>
      <WaPill tone="notice">
        <Lock className="mr-1 inline size-3 align-[-1px]" />
        Messages here go through your WhatsApp Business number.
      </WaPill>
      {messages.map((m, i) => {
        const prev = messages[i - 1]
        const newDay = !prev || dayKey(prev.created_at) !== dayKey(m.created_at)
        const first = newDay || prev.direction !== m.direction
        return (
          <div key={m.id}>
            {newDay && <WaDayPill iso={m.created_at} />}
            <WaMessageBubble m={m} first={first} />
          </div>
        )
      })}
    </>
  )
}

function DetailsPanel({ c, onChange }: { c: WaConversationDetail; onChange: () => void }) {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const team = useCrmTeam(appId, can('whatsapp.reply'))
  const name = displayName(c)
  return (
    <aside className="hidden min-h-0 overflow-y-auto bg-[#f0f2f5] text-sm dark:bg-[#0b141a] xl:block" aria-label="Contact details">
      <div className="bg-[#f0f2f5] px-4 py-3.5 text-[15px] text-[#111b21] dark:bg-[#202c33] dark:text-[#e9edef]">Contact info</div>
      <div className="flex flex-col items-center gap-1 bg-white px-4 py-6 text-center dark:bg-[#111b21]">
        <WaAvatar name={name} size={96} />
        <h2 className="mt-2 text-lg text-[#111b21] dark:text-[#e9edef]">{name}</h2>
        <p className="text-[14px] text-[#667781] dark:text-[#8696a0]">{c.phone}</p>
        {c.profile_name && c.contact?.name !== c.profile_name && <p className="text-xs text-[#667781] dark:text-[#8696a0]">~{c.profile_name}</p>}
      </div>
      <div className="mt-2 space-y-2 bg-white px-4 py-3 text-xs dark:bg-[#111b21]">
        <p className="text-[13px] text-[#667781] dark:text-[#8696a0]">WhatsApp opt-in</p>
        {c.contact ? (
          <>
            <p>
              {c.contact.opted_out ? (
                <Badge variant="warning">Opted out (STOP)</Badge>
              ) : c.contact.whatsapp_consent ? (
                <Badge variant="success">Given</Badge>
              ) : (
                <Badge variant="secondary">Not given</Badge>
              )}
            </p>
            {!c.contact.whatsapp_consent && !c.contact.opted_out && <p className="text-[#667781] dark:text-[#8696a0]">Utility templates and replies are fine; marketing templates need their opt-in.</p>}
            <Link className="inline-flex items-center gap-1 font-medium text-[#008069] hover:underline dark:text-[#00a884]" to={`/apps/${appId}/audience/contacts/${c.contact.id}`} data-testid="wa-open-contact">
              <ExternalLink className="size-3" /> Open contact
            </Link>
          </>
        ) : (
          <p className="text-[#667781]">Not linked to a contact yet.</p>
        )}
      </div>
      <div className="mt-2 bg-white px-4 py-3 text-xs dark:bg-[#111b21]">
        <p className="text-[13px] text-[#667781] dark:text-[#8696a0]">Reply window</p>
        {c.window_open && c.window_closes_at ? (
          <p className="mt-1 text-[#008069] dark:text-[#00a884]">Open until {formatDateTime(c.window_closes_at)}</p>
        ) : (
          <p className="mt-1 text-[#667781] dark:text-[#8696a0]">Closed: only templates can be sent.</p>
        )}
      </div>
      {can('whatsapp.reply') && (
        <div className="mt-2 bg-white px-4 py-3 dark:bg-[#111b21]">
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
