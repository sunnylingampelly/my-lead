/** Help and support for customers: /support (your tickets and a new request) and /support/:ticketId (the
 * conversation with Lead Orbit's team). Tickets are emailed to the support team; replies come back here and by email. */
import { useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { CheckCircle2, ChevronRight, LifeBuoy, Mail, Plus } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { supportApi, supportKeys, useSupportOptions, type TicketPriority } from '@/api/support'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { useWorkspace } from '@/hooks/useWorkspace'
import { productName, whiteLabel } from '@/lib/brand'
import { cn, formatDateTime, timeAgo } from '@/lib/utils'
import { FilePicker, ReplyBox, StatusBadge, Thread } from './ui'

const URGENCY: { value: TicketPriority; label: string }[] = [
  { value: 'normal', label: 'Normal: a question or a small problem' },
  { value: 'high', label: 'High: something important isn’t working' },
  { value: 'urgent', label: `Urgent: I can’t use ${productName()} or I’m losing leads or money` },
  { value: 'low', label: 'Low: a suggestion, no rush' },
]

/** An agency's clients and team get help from the agency (on its own address, its support contacts), not from
 * Lead Orbit: Lead Orbit supports the agency itself (docs/AGENCY_MODEL.md, section 10). */
function AgencySupport({ agency }: { agency: string }) {
  const brand = whiteLabel()
  const name = brand?.name ?? agency
  return (
    <>
      <PageHeader title="Help and support" description={`${name} looks after your account. Contact them for help.`} breadcrumbs={[{ label: 'Help and support' }]} />
      <Card data-testid="agency-support">
        <EmptyState
          icon={LifeBuoy}
          title={`Contact ${name}`}
          description={
            brand?.support_email || brand?.support_url
              ? 'Questions, problems or changes to your account: get in touch and they will help.'
              : `Questions, problems or changes to your account: get in touch with your contact at ${name}.`
          }
          action={
            brand?.support_url || brand?.support_email ? (
              <div className="flex flex-wrap justify-center gap-2">
                {brand.support_url && (
                  <Button asChild>
                    <a href={brand.support_url} target="_blank" rel="noopener noreferrer">
                      Get help
                    </a>
                  </Button>
                )}
                {brand.support_email && (
                  <Button asChild variant={brand.support_url ? 'outline' : 'default'}>
                    <a href={`mailto:${brand.support_email}`}>
                      <Mail /> {brand.support_email}
                    </a>
                  </Button>
                )}
              </div>
            ) : undefined
          }
        />
      </Card>
    </>
  )
}

/** /support: your requests, newest activity first. `?new=1` opens the form (from the Help menu). */
export function SupportPage() {
  const { search, state } = useLocation()
  const [open, setOpen] = useState(() => new URLSearchParams(search).has('new'))
  const from = (state as { from?: string } | null)?.from ?? null
  // From an error screen's "Contact support": start with the error, as a bug report.
  const seenError = (state as { error?: string } | null)?.error ?? null
  const { org } = useWorkspace()
  const agencyHelp = !!org && (whiteLabel() !== null || org.role === 'client') && org.role !== 'owner' && org.role !== 'admin'
  const q = useQuery({ queryKey: supportKeys.mine, queryFn: supportApi.list, enabled: !agencyHelp })
  if (agencyHelp && org) return <AgencySupport agency={org.name} />
  return (
    <>
      <PageHeader
        title="Help and support"
        description="Tell us what's wrong and our team will get back to you, usually within one working day. You'll get our replies here and by email."
        breadcrumbs={[{ label: 'Help and support' }]}
        actions={
          <Button onClick={() => setOpen(true)} data-testid="support-new">
            <Plus /> New request
          </Button>
        }
      />
      {q.isLoading ? (
        <LoadingRows rows={4} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data?.length ? (
        <EmptyState
          icon={LifeBuoy}
          title="No requests yet"
          description="If something isn't working, or you have a question about billing, AI calls or anything else, we're here to help."
          action={
            <Button onClick={() => setOpen(true)}>
              <Plus /> Contact support
            </Button>
          }
        />
      ) : (
        <Card className="divide-y" data-testid="support-list">
          {q.data.map((t) => (
            <Link key={t.id} to={`/support/${t.id}`} className="flex items-center gap-4 px-5 py-4 transition-colors hover:bg-muted/40">
              <span className={cn('size-2 shrink-0 rounded-full', t.unread ? 'bg-primary' : 'bg-transparent')} aria-label={t.unread ? 'New reply' : undefined} />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className={cn('truncate', t.unread ? 'font-semibold' : 'font-medium')}>{t.subject}</span>
                  <StatusBadge status={t.status} label={t.status_label} />
                </div>
                <div className="mt-0.5 text-xs text-muted-foreground">
                  {t.ref} · {t.category_label} · updated {timeAgo(t.last_activity_at)}
                </div>
              </div>
              <ChevronRight className="size-4 text-muted-foreground" />
            </Link>
          ))}
        </Card>
      )}
      <NewTicketDialog open={open} onOpenChange={setOpen} from={from} seenError={seenError} />
    </>
  )
}

function NewTicketDialog({ open, onOpenChange, from, seenError }: { open: boolean; onOpenChange: (o: boolean) => void; from: string | null; seenError: string | null }) {
  const { org, app } = useWorkspace()
  const opts = useSupportOptions()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [category, setCategory] = useState(seenError ? 'bug' : '')
  const [subject, setSubject] = useState('')
  const [description, setDescription] = useState(seenError ? `I saw this error: “${seenError}”\n\nWhat I was doing: ` : '')
  const [priority, setPriority] = useState<TicketPriority>('normal')
  const [files, setFiles] = useState<File[]>([])
  const [busy, setBusy] = useState(false)
  const [tried, setTried] = useState(false)
  const valid = category && subject.trim().length >= 3 && description.trim().length > 0
  const submit = async () => {
    setTried(true)
    if (!valid) return
    setBusy(true)
    try {
      const t = await supportApi.create({
        category,
        subject: subject.trim(),
        description: description.trim(),
        priority,
        organization_id: org?.id,
        application_id: app?.id,
        page_url: from,
        files,
      })
      await qc.invalidateQueries({ queryKey: supportKeys.mine })
      toast.success(`Request ${t.ref} sent. We'll email you when we reply.`)
      onOpenChange(false)
      setCategory('')
      setSubject('')
      setDescription('')
      setPriority('normal')
      setFiles([])
      setTried(false)
      navigate(`/support/${t.id}`)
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
          <DialogTitle>Contact support</DialogTitle>
          <DialogDescription>Describe the problem and we'll get back to you. Screenshots help us fix things faster.</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault()
            void submit()
          }}
        >
          <Field label="What is it about?" htmlFor="st-category" error={tried && !category ? 'Choose a category' : undefined}>
            <Select id="st-category" value={category} onChange={(e) => setCategory(e.target.value)} data-testid="support-category">
              <option value="">Choose a category…</option>
              {opts.data?.categories.map((c) => (
                <option key={c.key} value={c.key}>
                  {c.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Subject" htmlFor="st-subject" error={tried && subject.trim().length < 3 ? 'Add a short subject' : undefined}>
            <Input id="st-subject" value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={200} placeholder="e.g. My wallet top-up hasn't arrived" data-testid="support-subject" />
          </Field>
          <Field
            label="Describe the problem"
            htmlFor="st-description"
            hint="What were you doing, what did you expect, and what happened instead? Include any error message you saw."
            error={tried && !description.trim() ? 'Describe the problem' : undefined}
          >
            <Textarea id="st-description" rows={6} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={10000} data-testid="support-description" />
          </Field>
          <Field label="How urgent is it?" htmlFor="st-priority">
            <Select id="st-priority" value={priority} onChange={(e) => setPriority(e.target.value as TicketPriority)}>
              {URGENCY.map((u) => (
                <option key={u.value} value={u.value}>
                  {u.label}
                </option>
              ))}
            </Select>
          </Field>
          {opts.data && (
            <Field label="Attachments (optional)" htmlFor="st-files">
              <FilePicker files={files} onChange={setFiles} maxFiles={opts.data.max_files} maxMb={opts.data.max_file_mb} types={opts.data.file_types} />
            </Field>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={busy} data-testid="support-submit">
              Send request
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** /support/:ticketId: the conversation, reply, and mark as resolved. */
export function SupportTicketPage() {
  const { ticketId = '' } = useParams()
  const qc = useQueryClient()
  const opts = useSupportOptions()
  const q = useQuery({ queryKey: supportKeys.one(ticketId), queryFn: () => supportApi.get(ticketId), refetchInterval: 60_000 })
  const [busy, setBusy] = useState(false)
  if (q.isLoading) return <LoadingRows rows={5} />
  if (q.isError || !q.data) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const t = q.data
  const refresh = (next: unknown) => {
    qc.setQueryData(supportKeys.one(ticketId), next)
    void qc.invalidateQueries({ queryKey: supportKeys.mine })
  }
  const active = ['open', 'in_progress', 'waiting'].includes(t.status)
  return (
    <>
      <PageHeader
        title={t.subject}
        description={`${t.ref} · ${t.category_label} · opened ${formatDateTime(t.created_at)}`}
        breadcrumbs={[{ label: 'Help and support', to: '/support' }, { label: t.ref }]}
        actions={
          active && (
            <Button
              variant="outline"
              loading={busy}
              onClick={async () => {
                setBusy(true)
                try {
                  refresh(await supportApi.resolve(t.id))
                  toast.success('Marked as resolved. Reply any time to reopen it.')
                } catch (e) {
                  toast.error(errorMessage(e))
                } finally {
                  setBusy(false)
                }
              }}
              data-testid="ticket-resolve"
            >
              <CheckCircle2 /> Mark as resolved
            </Button>
          )
        }
      />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="space-y-6 p-5 lg:col-span-2">
          <Thread messages={t.messages} staffSide={false} />
          {opts.data && (
            <div className="border-t pt-5">
              <ReplyBox
                placeholder={active ? 'Add more details or answer our question…' : 'Still having trouble? Reply to reopen this request…'}
                limits={{ maxFiles: opts.data.max_files, maxMb: opts.data.max_file_mb, types: opts.data.file_types }}
                onSend={async (body, files) => refresh(await supportApi.reply(t.id, body, files))}
              />
            </div>
          )}
        </Card>
        <Card className="h-fit space-y-3 p-5 text-sm">
          <div className="flex items-center justify-between gap-2">
            <span className="text-muted-foreground">Status</span>
            <StatusBadge status={t.status} label={t.status_label} />
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-muted-foreground">Request</span>
            <span className="font-medium">{t.ref}</span>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-muted-foreground">Last update</span>
            <span>{timeAgo(t.last_activity_at)}</span>
          </div>
          <p className="flex gap-2 rounded-md bg-muted p-3 text-xs text-muted-foreground">
            <Mail className="mt-0.5 size-3.5 shrink-0" />
            We email you when our team replies. Replying here keeps everything in one place.
          </p>
        </Card>
      </div>
    </>
  )
}
