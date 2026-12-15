/** Bookings: upcoming and past appointments (filters and actions) and the booking pages that take them. */
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { CalendarCheck, ExternalLink, MoreHorizontal, Plus } from 'lucide-react'
import { ApiError, errorMessage } from '@/api/client'
import { bkk, bookingApi, useBooking, useBookingMeta, useBookingPages, useBookings } from '@/api/booking'
import { quotesApi } from '@/api/quotes'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn, formatDateTime, timeAgo } from '@/lib/utils'
import { CopyButton } from '@/modules/forms/ui'
import type { Booking, BookingFilters, BookingPayment, BookingStatus } from '@/types/booking'

const STATUS_META: Record<BookingStatus, { label: string; variant: 'success' | 'secondary' | 'warning' | 'destructive' | 'default' }> = {
  confirmed: { label: 'Confirmed', variant: 'success' },
  completed: { label: 'Completed', variant: 'default' },
  no_show: { label: 'No-show', variant: 'warning' },
  cancelled: { label: 'Cancelled', variant: 'destructive' },
  rescheduled: { label: 'Rescheduled', variant: 'secondary' },
}

export function BookingStatusBadge({ status }: { status: BookingStatus }) {
  const m = STATUS_META[status]
  return <Badge variant={m.variant}>{m.label}</Badge>
}

const timeRange = (b: Booking) => {
  const end = new Date(b.end_at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  return `${formatDateTime(b.start_at)} – ${end}`
}

export function BookingsPage() {
  const { app, org } = useWorkspace()
  const appId = app!.id
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') === 'pages' ? 'pages' : 'bookings'
  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Bookings' }]}
        title="Bookings"
        description="Let leads book a clinic visit, site visit, counselling session or consultation themselves. Every booking lands in Contacts, the CRM and your automations."
      />
      <Tabs value={tab} onValueChange={(v) => setParams((p) => { p.set('tab', v); return p }, { replace: true })}>
        <TabsList>
          <TabsTrigger value="bookings" data-testid="tab-bookings">Bookings</TabsTrigger>
          <TabsTrigger value="pages" data-testid="tab-booking-pages">Booking pages</TabsTrigger>
        </TabsList>
        <TabsContent value="bookings" className="mt-4">
          <BookingsList />
        </TabsContent>
        <TabsContent value="pages" className="mt-4">
          <PagesList />
        </TabsContent>
      </Tabs>
    </>
  )
}

// ------------------------------------------------------------------ bookings

function BookingsList() {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const [params, setParams] = useSearchParams()
  const [filters, setFilters] = useState<BookingFilters>({ when: 'upcoming' })
  const q = useBookings(appId, filters)
  const pages = useBookingPages(appId)
  const meta = useBookingMeta(appId)
  const openId = params.get('booking')
  const setOpen = (id: string | null) =>
    setParams((p) => {
      if (id) p.set('booking', id)
      else p.delete('booking')
      return p
    })
  const set = (patch: Partial<BookingFilters>) => setFilters((f) => ({ ...f, ...patch }))

  return (
    <Card className="min-w-0">
      <div className="flex flex-wrap items-end gap-3 border-b p-4">
        <Field label="When" htmlFor="bk-when" className="w-36">
          <Select id="bk-when" value={filters.when} onChange={(e) => set({ when: e.target.value as BookingFilters['when'] })}>
            <option value="upcoming">Upcoming</option>
            <option value="past">Past</option>
            <option value="all">All</option>
          </Select>
        </Field>
        <Field label="Status" htmlFor="bk-status" className="w-40">
          <Select id="bk-status" value={filters.status ?? ''} onChange={(e) => set({ status: (e.target.value || undefined) as BookingStatus | undefined })}>
            <option value="">Any status</option>
            {(Object.keys(STATUS_META) as BookingStatus[]).map((s) => (
              <option key={s} value={s}>{STATUS_META[s].label}</option>
            ))}
          </Select>
        </Field>
        <Field label="Booking page" htmlFor="bk-page" className="w-48">
          <Select id="bk-page" value={filters.page_id ?? ''} onChange={(e) => set({ page_id: e.target.value || undefined })}>
            <option value="">All pages</option>
            {pages.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </Select>
        </Field>
        <Field label="Host" htmlFor="bk-host" className="w-48">
          <Select id="bk-host" value={filters.host_id ?? ''} onChange={(e) => set({ host_id: e.target.value || undefined })}>
            <option value="">Anyone</option>
            {meta.data?.hosts.map((h) => <option key={h.id} value={h.id}>{h.full_name || h.email}</option>)}
          </Select>
        </Field>
      </div>
      {q.isLoading ? (
        <LoadingRows />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data?.length ? (
        <EmptyState icon={CalendarCheck} title="No bookings here" description="Share a booking page link or embed it on your website. Bookings show up here as they arrive." />
      ) : (
        <div className="overflow-x-auto">
          <Table>
            <THead>
              <TR>
                <TH>When</TH>
                <TH>Who</TH>
                <TH>Page</TH>
                <TH>Host</TH>
                <TH>Status</TH>
                <TH className="w-10"><span className="sr-only">Actions</span></TH>
              </TR>
            </THead>
            <TBody>
              {q.data.map((b) => (
                <TR key={b.id} className="cursor-pointer" onClick={() => setOpen(b.id)} data-testid="booking-row">
                  <TD className="whitespace-nowrap tabular-nums">{timeRange(b)}</TD>
                  <TD>
                    <span className="block font-medium">{b.name}</span>
                    <span className="block text-xs text-muted-foreground">{b.email ?? b.phone}</span>
                  </TD>
                  <TD className="text-muted-foreground">{b.page_name}</TD>
                  <TD className="text-muted-foreground">{b.host_name ?? '—'}</TD>
                  <TD><BookingStatusBadge status={b.status} /></TD>
                  <TD onClick={(e) => e.stopPropagation()}>
                    <BookingActions booking={b} write={can('bookings.write')} />
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </div>
      )}
      <BookingDialog id={openId} onClose={() => setOpen(null)} />
    </Card>
  )
}

function BookingActions({ booking: b, write }: { booking: Booking; write: boolean }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [cancelling, setCancelling] = useState(false)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const started = new Date(b.start_at).getTime() <= Date.now()
  const open = b.status === 'confirmed' || b.status === 'no_show' || b.status === 'completed'

  const setStatus = async (status: 'cancelled' | 'no_show' | 'completed', extra: { reason?: string } = {}) => {
    setBusy(true)
    try {
      await bookingApi(appId).setStatus(b.id, { status, ...extra })
      await qc.invalidateQueries({ queryKey: bkk.all(appId) })
      toast.success(status === 'cancelled' ? 'Booking cancelled. We emailed the visitor.' : `Marked as ${STATUS_META[status].label.toLowerCase()}`)
      setCancelling(false)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon" aria-label="Booking actions" data-testid="booking-actions">
            <MoreHorizontal />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {b.contact_id && <DropdownMenuItem onSelect={() => navigate(`/apps/${appId}/audience/contacts/${b.contact_id}`)}>Open contact</DropdownMenuItem>}
          {write && b.status === 'confirmed' && !started && <DropdownMenuItem onSelect={() => setCancelling(true)}>Cancel booking…</DropdownMenuItem>}
          {write && open && started && b.status !== 'completed' && <DropdownMenuItem onSelect={() => setStatus('completed')}>Mark completed</DropdownMenuItem>}
          {write && open && started && b.status !== 'no_show' && <DropdownMenuItem onSelect={() => setStatus('no_show')}>Mark no-show</DropdownMenuItem>}
        </DropdownMenuContent>
      </DropdownMenu>
      <ConfirmDialog
        open={cancelling}
        onOpenChange={setCancelling}
        title="Cancel this booking?"
        description={`${b.name} gets an email that the booking on ${formatDateTime(b.start_at)} is cancelled. The time becomes free again.`}
        confirmLabel="Cancel booking"
        destructive
        loading={busy}
        onConfirm={() => setStatus('cancelled', { reason: reason.trim() || undefined })}
      >
        <Field label="Reason (shown to the visitor)" htmlFor="bk-reason">
          <Textarea id="bk-reason" rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
      </ConfirmDialog>
    </>
  )
}

function BookingDialog({ id, onClose }: { id: string | null; onClose: () => void }) {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const q = useBooking(appId, id)
  const b = q.data
  return (
    <Dialog open={!!id} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{b ? `${b.page_name ?? 'Booking'} with ${b.name}` : 'Booking'}</DialogTitle>
          <DialogDescription>{b ? timeRange(b) : q.isError ? errorMessage(q.error) : 'Loading…'}</DialogDescription>
        </DialogHeader>
        {b && (
          <dl className="grid grid-cols-[8rem_1fr] gap-x-3 gap-y-2 text-sm">
            <dt className="text-muted-foreground">Status</dt>
            <dd><BookingStatusBadge status={b.status} /></dd>
            <dt className="text-muted-foreground">Host</dt>
            <dd>{b.host_name ?? '—'}</dd>
            {b.email && (<><dt className="text-muted-foreground">Email</dt><dd className="break-all">{b.email}</dd></>)}
            {b.phone && (<><dt className="text-muted-foreground">Phone</dt><dd>{b.phone}</dd></>)}
            {b.visitor_timezone && (<><dt className="text-muted-foreground">Their time zone</dt><dd>{b.visitor_timezone.replace(/_/g, ' ')}</dd></>)}
            {Object.entries(b.answers).map(([k, a]) => (
              <div key={k} className="contents">
                <dt className="text-muted-foreground">{a.label}</dt>
                <dd className="whitespace-pre-line">{a.value}</dd>
              </div>
            ))}
            {b.meeting_url && (
              <>
                <dt className="text-muted-foreground">Video call</dt>
                <dd className="break-all">
                  <a href={b.meeting_url} target="_blank" rel="noopener noreferrer" className="text-primary underline underline-offset-2">{b.meeting_url}</a>
                  {b.meeting_url.includes('/m/') && (
                    <div className="mt-1">
                      <Button asChild size="sm">
                        <Link to={`/apps/${appId}/meetings`}>Open in Meetings</Link>
                      </Button>
                    </div>
                  )}
                </dd>
              </>
            )}
            {b.payment && (
              <>
                <dt className="text-muted-foreground">Payment</dt>
                <dd><BookingPaymentRow payment={b.payment} write={can('crm.write')} /></dd>
              </>
            )}
            {b.cancel_reason && (<><dt className="text-muted-foreground">Cancel reason</dt><dd>{b.cancel_reason}</dd></>)}
            <dt className="text-muted-foreground">Booked</dt>
            <dd>{timeAgo(b.created_at)}</dd>
          </dl>
        )}
        <DialogFooter>
          {b?.contact_id && (
            <Button asChild variant="outline">
              <Link to={`/apps/${appId}/audience/contacts/${b.contact_id}`}>Open contact</Link>
            </Button>
          )}
          {b && <BookingActions booking={b} write={can('bookings.write')} />}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

const PAY_LABEL: Record<BookingPayment['status'], string> = {
  pending: 'Not paid yet',
  claimed: 'Reported paid: check your bank',
  paid: 'Paid',
  cancelled: 'Cancelled',
}

function BookingPaymentRow({ payment: p, write }: { payment: BookingPayment; write: boolean }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const act = async (action: 'confirm' | 'reject') => {
    setBusy(true)
    try {
      await quotesApi(appId).paymentAction(p.id, action)
      await qc.invalidateQueries({ queryKey: bkk.all(appId) })
      toast.success(action === 'confirm' ? 'Payment confirmed' : 'Marked as not received')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-1" data-testid="booking-payment">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">₹{p.amount.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
        <Badge variant={p.status === 'paid' ? 'success' : p.status === 'claimed' ? 'warning' : 'secondary'}>{PAY_LABEL[p.status]}</Badge>
      </div>
      {p.reference && <p className="text-xs text-muted-foreground">UTR {p.reference}</p>}
      {(p.status === 'pending' || p.status === 'claimed') && (
        <div className="flex flex-wrap gap-2">
          <CopyButton text={p.url} label="Copy payment link" />
          {write && (
            <Button size="sm" onClick={() => act('confirm')} loading={busy} data-testid="booking-payment-confirm">
              Confirm received
            </Button>
          )}
          {write && p.status === 'claimed' && (
            <Button size="sm" variant="outline" onClick={() => act('reject')} disabled={busy}>
              Not received
            </Button>
          )}
        </div>
      )}
    </div>
  )
}

// ------------------------------------------------------------------ pages

function PagesList() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const navigate = useNavigate()
  const qc = useQueryClient()
  const q = useBookingPages(appId)
  const meta = useBookingMeta(appId)
  const write = can('bookings.write')
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const usage = meta.data?.usage
  const atLimit = !!usage && usage.limit !== null && usage.used >= usage.limit

  const create = async () => {
    if (!name.trim()) return
    setBusy(true)
    try {
      const p = await bookingApi(appId).create(name.trim())
      await qc.invalidateQueries({ queryKey: bkk.all(appId) })
      setCreating(false)
      setName('')
      navigate(`/apps/${appId}/bookings/pages/${p.id}`)
    } catch (e) {
      if (e instanceof ApiError && e.code === 'PLAN_LIMIT') setCreating(false)
      else toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const newButton = write && (
    <Button onClick={() => setCreating(true)} data-testid="new-booking-page">
      <Plus /> New booking page
    </Button>
  )

  return (
    <>
      <div className="mb-3 flex items-center justify-end gap-3">
        {usage && usage.limit !== null && (
          <span className={cn('text-xs', atLimit ? 'font-medium text-warning-strong' : 'text-muted-foreground')}>
            {usage.used} of {usage.limit} booking {usage.limit === 1 ? 'page' : 'pages'}
          </span>
        )}
        {newButton}
      </div>
      <Card className="min-w-0">
        {q.isLoading ? (
          <LoadingRows />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : !q.data?.length ? (
          <EmptyState
            icon={CalendarCheck}
            title="No booking pages yet"
            description="Create a page for each kind of appointment (a 30-minute consultation, a site visit…), set your hours and share the link."
            action={newButton}
          />
        ) : (
          <ul className="divide-y">
            {q.data.map((p) => (
              <li key={p.id} className="flex flex-wrap items-center gap-3 p-4" data-testid="booking-page-row">
                <span className="size-2.5 shrink-0 rounded-full" style={{ background: p.color }} aria-hidden />
                <Link to={`/apps/${appId}/bookings/pages/${p.id}`} className="min-w-0 flex-1">
                  <span className="block truncate font-medium hover:underline">{p.name}</span>
                  <span className="block text-xs text-muted-foreground">
                    {p.duration_minutes} min · {p.upcoming_count} upcoming · {p.last_booked_at ? `last booked ${timeAgo(p.last_booked_at)}` : 'no bookings yet'}
                  </span>
                </Link>
                <Badge variant={p.enabled ? 'success' : 'secondary'}>{p.enabled ? 'On' : 'Off'}</Badge>
                <CopyButton text={p.embed.hosted_url} label="Copy link" />
                <Button asChild size="sm" variant="ghost">
                  <a href={p.embed.hosted_url} target="_blank" rel="noopener noreferrer" aria-label={`Open ${p.name}`}>
                    <ExternalLink />
                  </a>
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>New booking page</DialogTitle>
            <DialogDescription>Name the appointment visitors book, like “Free consultation” or “Site visit”. You set hours and questions next.</DialogDescription>
          </DialogHeader>
          {atLimit && (
            <div className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong" role="alert">
              Your plan includes {usage?.limit} booking {usage?.limit === 1 ? 'page' : 'pages'}.{' '}
              {org && <a className="font-medium underline" href={`/orgs/${org.id}/billing`}>Upgrade to Pro</a>} for unlimited pages.
            </div>
          )}
          <Field label="Name" htmlFor="bp-name">
            <Input id="bp-name" value={name} maxLength={120} autoFocus onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && create()} />
          </Field>
          <DialogFooter>
            <Button variant="outline" onClick={() => setCreating(false)}>Cancel</Button>
            <Button onClick={create} loading={busy} disabled={!name.trim()} data-testid="create-booking-page">Create</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
