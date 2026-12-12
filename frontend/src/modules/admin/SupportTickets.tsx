/** Platform staff: every Help and support ticket. Filter and search on the left, the conversation on the right; reply
 * to the customer (emailed to them) or add an internal note, and set the status, priority and who owns it. */
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Inbox, Pencil, Plus, Search, Timer, Trash2 } from 'lucide-react'
import { staffApi } from '@/api/admin'
import { errorMessage } from '@/api/client'
import { adminSupportApi, duration, PRIORITY_LABEL, supportKeys, useSupportOptions, type AdminTicket, type SavedReply, type TicketPriority, type TicketStatus } from '@/api/support'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Pagination } from '@/components/audience'
import { cn, formatDateTime, timeAgo } from '@/lib/utils'
import { PriorityBadge, ReplyBox, StatusBadge, Thread } from '@/modules/support/ui'

const PAGE_SIZE = 30
const STATUS_TABS: { key: string; label: string }[] = [
  { key: 'active', label: 'Active' },
  { key: 'open', label: 'Open' },
  { key: 'in_progress', label: 'In progress' },
  { key: 'waiting', label: 'Waiting on customer' },
  { key: 'resolved', label: 'Resolved' },
  { key: 'closed', label: 'Closed' },
  { key: '', label: 'All' },
]
const STATUS_OPTIONS: { value: TicketStatus; label: string }[] = [
  { value: 'open', label: 'Open' },
  { value: 'in_progress', label: 'In progress' },
  { value: 'waiting', label: 'Waiting on customer' },
  { value: 'resolved', label: 'Resolved' },
  { value: 'closed', label: 'Closed' },
]

export function SupportTickets() {
  const [params, setParams] = useSearchParams()
  const selected = params.get('ticket')
  const [status, setStatus] = useState('active')
  const [category, setCategory] = useState('')
  const [q, setQ] = useState('')
  const [page, setPage] = useState(1)
  const opts = useSupportOptions()
  const filters = { status: status || undefined, category: category || undefined, q: q.trim() || undefined, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE }
  const list = useQuery({ queryKey: supportKeys.admin(filters), queryFn: () => adminSupportApi.list(filters), placeholderData: keepPreviousData, refetchInterval: 60_000 })
  const open = (id: string) => {
    const next = new URLSearchParams(params)
    next.set('ticket', id)
    setParams(next, { replace: true })
  }
  const counts = list.data?.counts
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,420px)_minmax(0,1fr)]" data-testid="admin-tickets">
      <Card className="flex min-h-[560px] flex-col overflow-hidden">
        <div className="space-y-3 border-b p-3">
          {list.data?.first_response.median_minutes != null && (
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground" data-testid="first-response-median">
              <Timer className="size-3.5" /> Typical first reply: <span className="font-medium text-foreground">{duration(list.data.first_response.median_minutes)}</span> ({list.data.first_response.answered} answered in the last 30 days)
            </p>
          )}
          <div className="flex flex-wrap gap-1">
            {STATUS_TABS.map((t) => {
              const n = t.key === 'active' ? (counts ? counts.open + counts.in_progress + counts.waiting : undefined) : t.key ? counts?.[t.key as TicketStatus] : undefined
              return (
                <button
                  key={t.key}
                  type="button"
                  onClick={() => {
                    setStatus(t.key)
                    setPage(1)
                  }}
                  className={cn('rounded-full px-2.5 py-1 text-xs font-medium transition-colors', status === t.key ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground hover:text-foreground')}
                >
                  {t.label}
                  {n !== undefined && <span className="ml-1 opacity-70">{n}</span>}
                </button>
              )
            })}
          </div>
          <div className="flex gap-2">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                className="pl-8"
                placeholder="LO-1001, subject or email"
                value={q}
                onChange={(e) => {
                  setQ(e.target.value)
                  setPage(1)
                }}
                data-testid="tickets-search"
              />
            </div>
            <Select
              className="w-40"
              value={category}
              onChange={(e) => {
                setCategory(e.target.value)
                setPage(1)
              }}
              aria-label="Category"
            >
              <option value="">All categories</option>
              {opts.data?.categories.map((c) => (
                <option key={c.key} value={c.key}>
                  {c.label}
                </option>
              ))}
            </Select>
          </div>
        </div>
        <div className="flex-1 overflow-y-auto">
          {list.isLoading ? (
            <div className="p-3">
              <LoadingRows rows={6} />
            </div>
          ) : list.isError ? (
            <ErrorState error={list.error} onRetry={() => list.refetch()} />
          ) : !list.data?.items.length ? (
            <EmptyState icon={Inbox} title="No tickets here" description="Requests customers send from Help > Contact support show up here." />
          ) : (
            <ul className="divide-y">
              {list.data.items.map((t) => (
                <li key={t.id}>
                  <button
                    type="button"
                    onClick={() => open(t.id)}
                    className={cn('flex w-full gap-3 px-4 py-3 text-left transition-colors hover:bg-muted/50', selected === t.id && 'bg-accent')}
                    data-testid="ticket-row"
                  >
                    <span className={cn('mt-1.5 size-2 shrink-0 rounded-full', t.unread ? 'bg-primary' : 'bg-transparent')} />
                    <span className="min-w-0 flex-1 space-y-1">
                      <span className="flex items-center gap-2">
                        <span className={cn('min-w-0 flex-1 truncate text-sm', t.unread ? 'font-semibold' : 'font-medium')}>{t.subject}</span>
                        <span className="shrink-0 text-xs text-muted-foreground">{timeAgo(t.last_activity_at)}</span>
                      </span>
                      <span className="block truncate text-xs text-muted-foreground">
                        {t.ref} · {t.requester.name || t.requester.email}
                        {t.organization ? ` · ${t.organization}` : ''}
                      </span>
                      <span className="flex flex-wrap items-center gap-1.5">
                        <StatusBadge status={t.status} label={t.status_label} />
                        <PriorityBadge priority={t.priority} />
                        <span className="text-xs text-muted-foreground">{t.category_label}</span>
                        {t.assigned_to && <span className="text-xs text-muted-foreground">· {t.assigned_to}</span>}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        {list.data && list.data.total > PAGE_SIZE && <Pagination page={page} pageSize={PAGE_SIZE} total={list.data.total} onPage={setPage} />}
      </Card>
      {selected ? (
        <TicketPanel key={selected} id={selected} />
      ) : (
        <Card className="hidden items-center justify-center xl:flex">
          <EmptyState icon={Inbox} title="Choose a ticket" description="Open a ticket to read it, reply to the customer or add an internal note." />
        </Card>
      )}
    </div>
  )
}

function TicketPanel({ id }: { id: string }) {
  const qc = useQueryClient()
  const opts = useSupportOptions()
  const staff = useQuery({ queryKey: ['admin', 'staff'], queryFn: staffApi.list, staleTime: 5 * 60_000 })
  const q = useQuery({ queryKey: supportKeys.adminOne(id), queryFn: () => adminSupportApi.get(id) })
  const [internal, setInternal] = useState(false)
  const [after, setAfter] = useState<TicketStatus>('waiting')
  const replies = useQuery({ queryKey: supportKeys.savedReplies, queryFn: adminSupportApi.savedReplies, staleTime: 5 * 60_000 })
  const [manage, setManage] = useState(false)
  const [saveAs, setSaveAs] = useState<string | null>(null)
  if (q.isLoading) return <Card className="p-5"><LoadingRows rows={6} /></Card>
  if (q.isError || !q.data) return <Card><ErrorState error={q.error} onRetry={() => q.refetch()} /></Card>
  const t = q.data
  const done = (next: AdminTicket) => {
    qc.setQueryData(supportKeys.adminOne(id), next)
    void qc.invalidateQueries({ queryKey: ['admin', 'support-tickets'] })
  }
  const update = async (body: Parameters<typeof adminSupportApi.update>[1], message: string) => {
    try {
      done(await adminSupportApi.update(t.id, body))
      toast.success(message)
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }
  const info: [string, React.ReactNode][] = [
    ['From', <span key="f">{t.requester.name ? `${t.requester.name} · ` : ''}<a className="text-primary hover:underline" href={`mailto:${t.requester.email}`}>{t.requester.email}</a></span>],
    ['Organization', t.organization ? `${t.organization.name}${t.application ? ` · ${t.application.name}` : ''}` : '—'],
    ['Category', t.category_label],
    ['Opened', formatDateTime(t.created_at)],
    ['First reply', t.first_response_minutes == null ? 'Not answered yet' : `${duration(t.first_response_minutes)} after it was opened`],
    ['Page', t.page_url ?? '—'],
    ['Browser', t.user_agent ? <span key="b" className="line-clamp-2 break-all text-xs">{t.user_agent}</span> : '—'],
  ]
  return (
    <Card className="flex min-w-0 flex-col" data-testid="ticket-panel">
      <div className="space-y-3 border-b p-5">
        <div className="flex flex-wrap items-start gap-2">
          <div className="min-w-0 flex-1">
            <h2 className="text-lg font-semibold leading-snug">{t.subject}</h2>
            <p className="text-xs text-muted-foreground">{t.ref}</p>
          </div>
          <StatusBadge status={t.status} label={t.status_label} />
        </div>
        <div className="grid gap-2 sm:grid-cols-3">
          <label className="space-y-1 text-xs text-muted-foreground">
            Status
            <Select value={t.status} onChange={(e) => void update({ status: e.target.value as TicketStatus }, 'Status changed')} data-testid="ticket-status-select">
              {STATUS_OPTIONS.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </Select>
          </label>
          <label className="space-y-1 text-xs text-muted-foreground">
            Priority
            <Select value={t.priority} onChange={(e) => void update({ priority: e.target.value as TicketPriority }, 'Priority changed')}>
              {(Object.keys(PRIORITY_LABEL) as TicketPriority[]).map((p) => (
                <option key={p} value={p}>
                  {PRIORITY_LABEL[p]}
                </option>
              ))}
            </Select>
          </label>
          <label className="space-y-1 text-xs text-muted-foreground">
            Assigned to
            <Select
              value={t.assigned_to?.id ?? ''}
              onChange={(e) => void update(e.target.value ? { assigned_to_id: e.target.value } : { unassign: true }, 'Assignee changed')}
            >
              <option value="">Nobody</option>
              {staff.data?.filter((s) => s.is_active).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name || s.email}
                </option>
              ))}
            </Select>
          </label>
        </div>
        <dl className="grid gap-x-4 gap-y-1.5 text-sm sm:grid-cols-[110px_minmax(0,1fr)]">
          {info.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-muted-foreground">{k}</dt>
              <dd className="min-w-0 truncate">{v}</dd>
            </div>
          ))}
        </dl>
      </div>
      <div className="flex-1 space-y-6 p-5">
        <Thread messages={t.messages} staffSide />
        {opts.data && (
          <div className="border-t pt-5">
            <ReplyBox
              placeholder={internal ? 'A note for the team. The customer never sees it.' : 'Reply to the customer. They get it by email and in the app.'}
              sendLabel={internal ? 'Add note' : 'Send reply'}
              savedReplies={replies.data ?? []}
              firstName={(t.requester.name ?? '').split(' ')[0]}
              onManageReplies={() => setManage(true)}
              onSaveAsReply={(body) => setSaveAs(body)}
              limits={{ maxFiles: opts.data.max_files, maxMb: opts.data.max_file_mb, types: opts.data.file_types }}
              onSend={async (body, files) => {
                done(await adminSupportApi.reply(t.id, body, { internal, status: internal ? null : after }, files))
                toast.success(internal ? 'Note added' : 'Reply sent to the customer')
              }}
              extra={
                <>
                  <label className="flex items-center gap-2 text-sm">
                    <input type="checkbox" className="size-4 accent-primary" checked={internal} onChange={(e) => setInternal(e.target.checked)} data-testid="ticket-internal" />
                    Internal note
                  </label>
                  {!internal && (
                    <label className="flex items-center gap-2 text-sm text-muted-foreground">
                      then
                      <Select className="h-8 w-48" value={after} onChange={(e) => setAfter(e.target.value as TicketStatus)} aria-label="Status after replying">
                        <option value="waiting">Wait on customer</option>
                        <option value="in_progress">Keep in progress</option>
                        <option value="resolved">Mark resolved</option>
                      </Select>
                    </label>
                  )}
                </>
              }
            />
          </div>
        )}
      </div>
      <SavedRepliesDialog open={manage} onOpenChange={setManage} replies={replies.data ?? []} />
      <SavedRepliesDialog open={saveAs !== null} onOpenChange={(o) => !o && setSaveAs(null)} replies={replies.data ?? []} startWith={saveAs ?? undefined} />
    </Card>
  )
}

/** Add, edit and delete staff saved replies. `startWith` opens straight on a new reply with that text. */
function SavedRepliesDialog({ open, onOpenChange, replies, startWith }: { open: boolean; onOpenChange: (o: boolean) => void; replies: SavedReply[]; startWith?: string }) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState<SavedReply | 'new' | null>(null)
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [busy, setBusy] = useState(false)
  const [shown, setShown] = useState(false)
  if (open && !shown) {
    setShown(true)
    if (startWith !== undefined) {
      setEditing('new')
      setTitle('')
      setBody(startWith)
    } else setEditing(null)
  }
  if (!open && shown) setShown(false)
  const refresh = () => qc.invalidateQueries({ queryKey: supportKeys.savedReplies })
  const edit = (r: SavedReply | 'new') => {
    setEditing(r)
    setTitle(r === 'new' ? '' : r.title)
    setBody(r === 'new' ? '' : r.body)
  }
  const save = async () => {
    setBusy(true)
    try {
      if (editing === 'new') await adminSupportApi.addSavedReply({ title, body })
      else if (editing) await adminSupportApi.editSavedReply(editing.id, { title, body })
      await refresh()
      toast.success('Saved reply saved')
      if (startWith !== undefined) onOpenChange(false)
      else setEditing(null)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>{editing ? (editing === 'new' ? 'New saved reply' : 'Edit saved reply') : 'Saved replies'}</DialogTitle>
          <DialogDescription>Answers your team sends often. Write {'{first_name}'} where the customer's first name should go.</DialogDescription>
        </DialogHeader>
        {editing ? (
          <div className="space-y-4">
            <Field label="Title" htmlFor="sr-title">
              <Input id="sr-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={80} placeholder="e.g. Verify your sender email" data-testid="saved-reply-title" />
            </Field>
            <Field label="Reply" htmlFor="sr-body">
              <Textarea id="sr-body" rows={8} value={body} onChange={(e) => setBody(e.target.value)} maxLength={10000} />
            </Field>
            <DialogFooter>
              <Button variant="outline" onClick={() => (startWith !== undefined ? onOpenChange(false) : setEditing(null))}>
                Cancel
              </Button>
              <Button loading={busy} disabled={!title.trim() || !body.trim()} onClick={() => void save()} data-testid="saved-reply-save">
                Save
              </Button>
            </DialogFooter>
          </div>
        ) : (
          <div className="space-y-3">
            {replies.length ? (
              <ul className="max-h-96 divide-y overflow-y-auto rounded-md border">
                {replies.map((r) => (
                  <li key={r.id} className="flex items-start gap-2 px-3 py-2.5">
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-medium">{r.title}</div>
                      <div className="line-clamp-2 text-xs text-muted-foreground">{r.body}</div>
                    </div>
                    <Button variant="ghost" size="icon" aria-label={`Edit ${r.title}`} onClick={() => edit(r)}>
                      <Pencil />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`Delete ${r.title}`}
                      onClick={async () => {
                        try {
                          await adminSupportApi.removeSavedReply(r.id)
                          await refresh()
                        } catch (e) {
                          toast.error(errorMessage(e))
                        }
                      }}
                    >
                      <Trash2 />
                    </Button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">No saved replies yet.</p>
            )}
            <DialogFooter>
              <Button onClick={() => edit('new')}>
                <Plus /> New saved reply
              </Button>
            </DialogFooter>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
