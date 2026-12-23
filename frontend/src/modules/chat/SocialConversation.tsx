/** One Messenger or Instagram conversation in the unified inbox: the messages (photos, videos, voice messages and
 *  files people send), a reply box that follows Meta's rules (free-form for 24 hours after their last message, then a
 *  "human agent" reply up to 7 days), and the contact / assignment panel with "Save as contact". */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, ArrowLeft, Check, CheckCheck, CheckCircle2, Clock, Download, ExternalLink, FileText, FlaskConical, RotateCcw, Send, UserPlus } from 'lucide-react'
import { cqk } from '@/api/chat'
import { errorMessage } from '@/api/client'
import { useCrmTeam } from '@/api/crm'
import { socialApi, sqk } from '@/api/social'
import { InstagramIcon } from '@/components/icons/InstagramIcon'
import { MessengerIcon } from '@/components/icons/MessengerIcon'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { downloadFile } from '@/lib/download'
import { cn, timeAgo } from '@/lib/utils'
import type { SocialConversationDetail, SocialMessage } from '@/types/social'
import { productName } from '@/lib/brand'

export function SocialChannelIcon({ channel, className }: { channel: 'messenger' | 'instagram'; className?: string }) {
  return channel === 'instagram'
    ? <InstagramIcon className={cn('size-3.5 shrink-0', className)} aria-label="Instagram" />
    : <MessengerIcon className={cn('size-3.5 shrink-0', className)} aria-label="Messenger" />
}

function untilText(iso: string | null) {
  if (!iso) return ''
  const ms = new Date(iso).getTime() - Date.now()
  if (ms <= 0) return 'now'
  const h = Math.floor(ms / 3_600_000)
  if (h >= 24) return `${Math.floor(h / 24)}d ${h % 24}h`
  return h ? `${h}h ${Math.floor((ms % 3_600_000) / 60_000)}m` : `${Math.max(1, Math.floor(ms / 60_000))}m`
}

export function SocialConversation({ id, onBack }: { id: string; onBack: () => void }) {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const api = socialApi(appId)
  const qc = useQueryClient()
  const d = useQuery({ queryKey: sqk.conversation(appId, id), queryFn: () => api.conversation(id), refetchInterval: 4000 })
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const listRef = useRef<HTMLDivElement>(null)
  const refresh = useCallback(() => {
    qc.invalidateQueries({ queryKey: sqk.conversation(appId, id) })
    qc.invalidateQueries({ queryKey: cqk.inbox(appId) })
  }, [qc, appId, id])
  const count = d.data?.messages.length ?? 0
  const unread = d.data?.unread ?? 0

  useEffect(() => {
    if (unread) api.read(id).then(() => qc.invalidateQueries({ queryKey: cqk.inbox(appId) })).catch(() => {})
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, unread])
  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight })
  }, [id, count])

  if (d.isLoading) return <div className="xl:col-span-2"><LoadingRows /></div>
  if (d.isError || !d.data) return <div className="xl:col-span-2"><ErrorState error={d.error} onRetry={() => d.refetch()} /></div>
  const c: SocialConversationDetail = d.data
  const closed = c.status === 'closed'
  const canAct = can('social.reply')
  const where = c.social_channel === 'instagram' ? 'Instagram' : 'Messenger'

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
      if (m.status === 'failed') toast.error(`${where} didn't accept the message${m.error ? `: ${m.error}` : ''}`)
      setText('')
    })
  }
  async function pretendReply() {
    if (!c.account) return
    await act(() => api.simulate(c.account!.id, { conversation_id: c.id, text: 'Thanks! Can you share more details?' }))
  }

  return (
    <>
      <section className="flex min-h-0 min-w-0 flex-col xl:border-r" aria-label={`${where} conversation`}>
        <header className="flex flex-wrap items-center gap-2 border-b px-3 py-2">
          <Button variant="ghost" size="icon" className="md:hidden" aria-label="Back to list" onClick={onBack}><ArrowLeft /></Button>
          <div className="min-w-0 flex-1">
            <p className="flex items-center gap-1.5 truncate text-sm font-semibold"><SocialChannelIcon channel={c.social_channel} /> {c.name}</p>
            <p className="truncate text-xs text-muted-foreground">
              {where}{c.username ? ` · @${c.username}` : ''}{c.account?.page_name ? ` · ${c.social_channel === 'instagram' && c.account.ig_username ? `@${c.account.ig_username}` : c.account.page_name}` : ''}
              {c.assignee ? ` · ${c.assignee.full_name}` : ''}
            </p>
          </div>
          {canAct && c.account?.simulated && (
            <Button size="sm" variant="ghost" loading={busy} onClick={pretendReply} title="Test Page: pretend this person wrote again" data-testid="social-pretend">
              <FlaskConical /> Test reply
            </Button>
          )}
          {canAct && (closed ? (
            <Button size="sm" variant="outline" loading={busy} onClick={() => act(() => api.reopen(id))}><RotateCcw /> Reopen</Button>
          ) : (
            <Button size="sm" variant="outline" loading={busy} onClick={() => act(() => api.close(id), 'Conversation closed')} data-testid="close-social"><CheckCircle2 /> Close</Button>
          ))}
        </header>
        <div ref={listRef} className="min-h-0 flex-1 space-y-2 overflow-y-auto bg-muted/20 p-4" role="log" data-testid="social-transcript">
          {c.messages.map((m) => <SocialMessageRow key={m.id} m={m} channel={c.social_channel} />)}
        </div>
        {canAct && (
          <div className="border-t p-3">
            {c.blocked ? (
              <p className="flex items-start gap-2 text-sm text-muted-foreground"><AlertTriangle className="mt-0.5 size-4 shrink-0" /> {c.blocked.message}</p>
            ) : !c.can_reply ? (
              <p className="text-sm text-muted-foreground">Your role can't reply to messages.</p>
            ) : (
              <form className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); send() }}>
                <div className="flex items-end gap-2">
                  <Textarea
                    aria-label={`Reply on ${where}`}
                    dir="auto"
                    rows={2}
                    maxLength={2000}
                    value={text}
                    placeholder={`Reply on ${where}…`}
                    className="min-h-[52px] flex-1 resize-y"
                    onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault()
                        send()
                      }
                    }}
                    data-testid="social-reply-input"
                  />
                  <Button type="submit" size="icon" aria-label="Send" disabled={busy || !text.trim()} data-testid="social-reply-send"><Send /></Button>
                </div>
                <p className="flex items-center gap-1 text-[11px] text-muted-foreground">
                  <Clock className="size-3" />
                  {c.reply_mode === 'open'
                    ? `You can reply freely for ${untilText(c.window_expires_at)}. Enter sends, Shift+Enter adds a line.`
                    : `More than 24 hours since their last message: replies are sent as a person answering (Meta's "human agent" rule) for ${untilText(c.window_expires_at)} more. No promotions.`}
                </p>
              </form>
            )}
          </div>
        )}
      </section>
      <SocialPanel c={c} onChange={refresh} />
    </>
  )
}

function StatusTick({ m }: { m: SocialMessage }) {
  if (m.status === 'failed') return <span className="text-danger" title={m.error ?? 'Not sent'}>Not sent</span>
  if (m.status === 'sending') return <Clock className="inline size-3" aria-label="Sending" />
  if (m.status === 'read') return <CheckCheck className="inline size-3.5 text-sky-500" aria-label="Seen" />
  if (m.status === 'delivered') return <CheckCheck className="inline size-3.5" aria-label="Delivered" />
  return <Check className="inline size-3.5" aria-label="Sent" />
}

function SocialMessageRow({ m, channel }: { m: SocialMessage; channel: 'messenger' | 'instagram' }) {
  const incoming = m.direction === 'in'
  const outColor = channel === 'instagram' ? 'bg-gradient-to-br from-[#7c3aed] to-[#db2777] text-white' : 'bg-[#0866FF] text-white'
  return (
    <div className={cn('flex flex-col', incoming ? 'items-start' : 'items-end')}>
      {m.attachments.map((a) => <Attachment key={a.index} m={m} index={a.index} type={a.type} mime={a.mime_type} />)}
      {m.body && (
        <div className={cn('max-w-[80%] rounded-2xl px-3 py-2 text-sm', incoming ? 'bg-card ring-1 ring-border' : outColor, m.status === 'failed' && 'opacity-60')}>
          <p dir="auto" className="whitespace-pre-wrap break-words">{m.body}</p>
        </div>
      )}
      <p className="mt-0.5 flex items-center gap-1 text-[11px] text-muted-foreground">
        {!incoming && (m.author?.full_name ?? 'Sent from Meta')}
        {!incoming && ' · '}
        {timeAgo(m.created_at)}
        {m.tag === 'HUMAN_AGENT' && <Badge variant="outline" className="ml-1 px-1 py-0 text-[10px]">Human agent</Badge>}
        {!incoming && <StatusTick m={m} />}
      </p>
    </div>
  )
}

function Attachment({ m, index, type, mime }: { m: SocialMessage; index: number; type: string; mime: string | null }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const inline = ['image', 'video', 'audio'].includes(type)
  const blob = useQuery({
    queryKey: ['social', appId, 'attachment', m.id, index],
    queryFn: () => socialApi(appId).attachmentBlob(m.id, index),
    enabled: inline,
    staleTime: Infinity,
    retry: false,
  })
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!blob.data) return
    const u = URL.createObjectURL(blob.data)
    setUrl(u)
    return () => URL.revokeObjectURL(u)
  }, [blob.data])
  const label = type === 'image' ? 'Photo' : type === 'video' ? 'Video' : type === 'audio' ? 'Voice message' : 'File'
  if (!inline || blob.isError) {
    return (
      <div className="mb-1 flex w-60 items-center gap-3 rounded-xl bg-card px-3 py-2.5 ring-1 ring-border">
        <FileText className="size-7 shrink-0 text-muted-foreground" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm">{label}</p>
          <p className="text-[11px] text-muted-foreground">{blob.isError ? 'Not available' : mime?.split('/')[1]?.toUpperCase() ?? ''}</p>
        </div>
        {!blob.isError && (
          <Button size="icon" variant="ghost" aria-label={`Download ${label}`} onClick={() => void downloadFile(`/apps/${appId}/chat/inbox/social/messages/${m.id}/attachments/${index}?download=true`, label)}>
            <Download />
          </Button>
        )}
      </div>
    )
  }
  if (!url) return <div className="mb-1 h-40 w-56 animate-pulse rounded-xl bg-muted" />
  if (type === 'video') return <video src={url} controls className="mb-1 max-h-72 max-w-[80%] rounded-xl" />
  if (type === 'audio') return <audio src={url} controls className="mb-1 w-64 max-w-full" />
  return (
    <button type="button" onClick={() => window.open(url, '_blank', 'noopener')} className="mb-1 block" aria-label="Open photo">
      <img src={url} alt={m.body || 'Photo'} className="max-h-72 max-w-[80%] rounded-xl object-cover" />
    </button>
  )
}

function SocialPanel({ c, onChange }: { c: SocialConversationDetail; onChange: () => void }) {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const api = socialApi(appId)
  const team = useCrmTeam(appId, can('social.reply'))
  const [saving, setSaving] = useState(false)
  const k = c.contact
  return (
    <aside className="hidden min-h-0 overflow-y-auto p-4 text-sm xl:block" aria-label="Contact details">
      <h2 className="flex items-center gap-1.5 font-semibold"><SocialChannelIcon channel={c.social_channel} className="size-4" /> {k?.name || c.name}</h2>
      {c.username && <p className="text-xs text-muted-foreground">@{c.username}</p>}
      <div className="mt-2"><Badge variant={c.status === 'open' ? 'success' : 'secondary'}>{c.status === 'open' ? 'Open' : 'Closed'}</Badge></div>
      {k ? (
        <div className="mt-3 space-y-1 rounded-md border p-2 text-xs">
          {k.email && <p className="break-all">Email: <span className="font-medium">{k.email}</span></p>}
          {k.phone && <p>Phone: <span className="font-medium">{k.phone}</span></p>}
          <p>Lifecycle: <span className="font-medium">{k.lifecycle_stage}</span> · Score {k.lead_score}</p>
          <p>Owner: <span className="font-medium">{k.owner?.full_name ?? 'Unassigned'}</span></p>
          <Link className="inline-flex items-center gap-1 font-medium text-primary hover:underline" to={`/apps/${appId}/audience/contacts/${k.id}`}>
            <ExternalLink className="size-3" /> Open contact
          </Link>
        </div>
      ) : (
        <div className="mt-3 space-y-2 rounded-md border border-dashed p-2 text-xs text-muted-foreground">
          <p>Not a contact yet. When they share an email or phone number in the chat, {productName()} adds them automatically.</p>
          {can('social.reply') && can('crm.write') && (
            <Button size="sm" variant="outline" onClick={() => setSaving(true)} data-testid="social-save-contact"><UserPlus /> Save as contact</Button>
          )}
        </div>
      )}
      {can('social.reply') && (
        <div className="mt-4">
          <Field label="Assigned to" htmlFor="social-assignee">
            <Select
              id="social-assignee"
              value={c.assignee?.id ?? ''}
              onChange={async (e) => {
                try {
                  await api.assign(c.id, e.target.value || null)
                  onChange()
                } catch (err) {
                  toast.error(errorMessage(err))
                }
              }}
            >
              <option value="">Unassigned</option>
              {c.assignee && !team.data?.some((u) => u.id === c.assignee!.id) && <option value={c.assignee.id}>{c.assignee.full_name}</option>}
              {team.data?.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
            </Select>
          </Field>
        </div>
      )}
      {saving && <SaveContactDialog c={c} onClose={() => setSaving(false)} onSaved={onChange} />}
    </aside>
  )
}

function SaveContactDialog({ c, onClose, onSaved }: { c: SocialConversationDetail; onClose: () => void; onSaved: () => void }) {
  const { app } = useWorkspace()
  const api = socialApi(app!.id)
  const [name, setName] = useState(c.name)
  const [email, setEmail] = useState('')
  const [phone, setPhone] = useState('')
  const [busy, setBusy] = useState(false)
  async function save(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    try {
      await api.saveContact(c.id, { name: name.trim() || undefined, email: email.trim() || undefined, phone: phone.trim() || undefined })
      toast.success('Saved as a contact')
      onSaved()
      onClose()
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Save as contact</DialogTitle>
          <DialogDescription>Add their email or phone number. If a contact with it already exists, this conversation is linked to it.</DialogDescription>
        </DialogHeader>
        <form className="space-y-3" onSubmit={save}>
          <Field label="Name" htmlFor="sc-name"><Input id="sc-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Email" htmlFor="sc-email"><Input id="sc-email" type="email" value={email} maxLength={320} onChange={(e) => setEmail(e.target.value)} /></Field>
          <Field label="Phone" htmlFor="sc-phone"><Input id="sc-phone" value={phone} maxLength={40} placeholder="+91 98765 43210" onChange={(e) => setPhone(e.target.value)} /></Field>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" loading={busy} disabled={!email.trim() && !phone.trim()}>Save contact</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
