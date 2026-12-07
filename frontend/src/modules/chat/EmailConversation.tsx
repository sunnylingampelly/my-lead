/** One email conversation in the unified inbox: the lead's replies (quoted history trimmed, the full message one
 *  click away), replies sent from the inbox, a reply box that sends a threaded email from a verified sender, and the
 *  contact / assignment panel. */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { ArrowLeft, CheckCircle2, ExternalLink, Mail, RotateCcw, Send } from 'lucide-react'
import { chatApi, cqk } from '@/api/chat'
import { errorMessage } from '@/api/client'
import { useCrmTeam } from '@/api/crm'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Field, Select, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn, timeAgo } from '@/lib/utils'
import type { EmailThreadDetail, EmailThreadMessage } from '@/types/chat'

export function EmailConversation({ id, onBack }: { id: string; onBack: () => void }) {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const api = chatApi(appId)
  const qc = useQueryClient()
  const d = useQuery({ queryKey: cqk.emailThread(appId, id), queryFn: () => api.emailThread(id), refetchInterval: 10_000 })
  const [text, setText] = useState('')
  const [sender, setSender] = useState('')
  const [busy, setBusy] = useState(false)
  const listRef = useRef<HTMLDivElement>(null)
  const refresh = useCallback(() => {
    qc.invalidateQueries({ queryKey: cqk.emailThread(appId, id) })
    qc.invalidateQueries({ queryKey: cqk.inbox(appId) })
  }, [qc, appId, id])
  const count = d.data?.messages.length ?? 0

  useEffect(() => {
    if (count) api.emailRead(id).then(() => qc.invalidateQueries({ queryKey: cqk.inbox(appId) })).catch(() => {})
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, count])

  if (d.isLoading) return <div className="xl:col-span-2"><LoadingRows /></div>
  if (d.isError || !d.data) return <div className="xl:col-span-2"><ErrorState error={d.error} onRetry={() => d.refetch()} /></div>
  const t: EmailThreadDetail = d.data
  const closed = t.status === 'closed'
  const canAct = can('chat.reply')
  const replyAllowed = t.can_reply && !t.blocked && t.senders.length > 0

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
      await api.emailReply(id, body, sender || t.default_sender_id)
      setText('')
    }, 'Reply sent')
  }

  return (
    <>
      <section className="flex min-h-0 min-w-0 flex-col xl:border-r" aria-label="Email conversation">
        <header className="flex flex-wrap items-center gap-2 border-b px-3 py-2">
          <Button variant="ghost" size="icon" className="md:hidden" aria-label="Back to list" onClick={onBack}><ArrowLeft /></Button>
          <div className="min-w-0 flex-1">
            <p className="flex items-center gap-1.5 truncate text-sm font-semibold"><Mail className="size-3.5 shrink-0" /> {t.name}</p>
            <p className="truncate text-xs text-muted-foreground">{t.subject}{t.assignee ? ` · ${t.assignee.full_name}` : ''}</p>
          </div>
          {canAct && (closed ? (
            <Button size="sm" variant="outline" loading={busy} onClick={() => act(() => api.emailReopen(id))}><RotateCcw /> Reopen</Button>
          ) : (
            <Button size="sm" variant="outline" loading={busy} onClick={() => act(() => api.emailClose(id), 'Conversation closed')} data-testid="close-email"><CheckCircle2 /> Close</Button>
          ))}
        </header>
        <div ref={listRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto bg-muted/20 p-4" role="log" data-testid="email-transcript">
          {t.messages.map((m) => <EmailMessageRow key={m.id} m={m} />)}
        </div>
        {canAct && (
          <div className="border-t p-3">
            {t.blocked ? (
              <p className="text-sm text-muted-foreground">{t.blocked.message}</p>
            ) : !t.can_reply ? (
              <p className="text-sm text-muted-foreground">Your role can't send email.</p>
            ) : !t.senders.length ? (
              <p className="text-sm text-muted-foreground">
                Add and verify an email sender to reply. <Link className="text-primary hover:underline" to={`/apps/${appId}/email/senders`}>Email senders</Link>
              </p>
            ) : (
              <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); send() }}>
                {t.senders.length > 1 && (
                  <Select aria-label="Send from" className="h-8 text-xs" value={sender || t.default_sender_id || ''} onChange={(e) => setSender(e.target.value)}>
                    {t.senders.map((s) => <option key={s.id} value={s.id}>{s.from_name} &lt;{s.from_email}&gt;</option>)}
                  </Select>
                )}
                <div className="flex items-end gap-2">
                  <Textarea
                    aria-label="Reply by email"
                    dir="auto"
                    rows={3}
                    maxLength={20000}
                    value={text}
                    placeholder={`Reply to ${t.email ?? t.name} by email…`}
                    className="min-h-[64px] flex-1 resize-y"
                    onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                        e.preventDefault()
                        send()
                      }
                    }}
                    data-testid="email-reply-input"
                  />
                  <Button type="submit" size="icon" aria-label="Send email" disabled={busy || !replyAllowed || !text.trim()} data-testid="email-reply-send"><Send /></Button>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  {t.via === 'outreach_mailbox'
                    ? `Sent from your mailbox ${t.senders[0]?.from_email ?? ''} in the same thread. Ctrl+Enter sends.`
                    : 'Sent as an email in the same thread and charged like a one-off email. Ctrl+Enter sends.'}
                </p>
              </form>
            )}
          </div>
        )}
      </section>
      <EmailPanel t={t} onChange={refresh} />
    </>
  )
}

function EmailMessageRow({ m }: { m: EmailThreadMessage }) {
  const [full, setFull] = useState(false)
  const incoming = m.direction === 'in'
  return (
    <div className={cn('flex flex-col', incoming ? 'items-start' : 'items-end')}>
      <div className={cn('max-w-[85%] rounded-xl px-3 py-2 text-sm', incoming ? 'bg-card ring-1 ring-border' : 'bg-primary text-primary-foreground')}>
        <p dir="auto" className="whitespace-pre-wrap break-words">{full && m.body_full ? m.body_full : m.body}</p>
        {m.body_full && (
          <button type="button" className={cn('mt-1 text-[11px] font-medium hover:underline', incoming ? 'text-primary' : 'text-primary-foreground/80')} onClick={() => setFull(!full)}>
            {full ? 'Hide quoted text' : 'Show full message'}
          </button>
        )}
      </div>
      <p className="mt-0.5 text-[11px] text-muted-foreground">
        {incoming ? (m.from_name || m.from_email) : (m.author?.full_name ?? m.from_name ?? 'You')} · {timeAgo(m.created_at)}
      </p>
    </div>
  )
}

function EmailPanel({ t, onChange }: { t: EmailThreadDetail; onChange: () => void }) {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const api = chatApi(appId)
  const team = useCrmTeam(appId, can('chat.reply'))
  const c = t.contact
  return (
    <aside className="hidden min-h-0 overflow-y-auto p-4 text-sm xl:block" aria-label="Contact details">
      <h2 className="font-semibold">{c?.name || t.name}</h2>
      <dl className="mt-2 grid gap-1 text-xs">
        {(c?.email || t.email) && <div><dt className="inline text-muted-foreground">Email: </dt><dd className="inline break-all">{c?.email || t.email}</dd></div>}
        {c?.phone && <div><dt className="inline text-muted-foreground">Phone: </dt><dd className="inline">{c.phone}</dd></div>}
        {c?.company && <div><dt className="inline text-muted-foreground">Company: </dt><dd className="inline">{c.company}</dd></div>}
      </dl>
      <div className="mt-2"><Badge variant={t.status === 'open' ? 'success' : 'secondary'}>{t.status === 'open' ? 'Open' : 'Closed'}</Badge></div>
      {c ? (
        <div className="mt-3 space-y-1 rounded-md border p-2 text-xs">
          <p>Lifecycle: <span className="font-medium">{c.lifecycle_stage}</span> · Score {c.lead_score}</p>
          <p>Owner: <span className="font-medium">{c.owner?.full_name ?? 'Unassigned'}</span></p>
          <Link className="inline-flex items-center gap-1 font-medium text-primary hover:underline" to={`/apps/${appId}/audience/contacts/${c.id}`}>
            <ExternalLink className="size-3" /> Open contact
          </Link>
        </div>
      ) : (
        <p className="mt-3 text-xs text-muted-foreground">This sender isn't a contact.</p>
      )}
      {can('chat.reply') && (
        <div className="mt-4">
          <Field label="Assigned to" htmlFor="email-assignee">
            <Select
              id="email-assignee"
              value={t.assignee?.id ?? ''}
              onChange={async (e) => {
                try {
                  await api.emailAssign(t.id, e.target.value || null)
                  onChange()
                } catch (err) {
                  toast.error(errorMessage(err))
                }
              }}
            >
              <option value="">Unassigned</option>
              {t.assignee && !team.data?.some((u) => u.id === t.assignee!.id) && <option value={t.assignee.id}>{t.assignee.full_name}</option>}
              {team.data?.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
            </Select>
          </Field>
        </div>
      )}
    </aside>
  )
}
