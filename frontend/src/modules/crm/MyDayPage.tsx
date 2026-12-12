/** /apps/:appId/crm/today: My day. Overdue and today's tasks (tick them off here), today's bookings and video
 * meetings (join, or tell the guest you're running late), deals going cold and new leads assigned in the last day. */
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlarmClock, CalendarDays, CheckCircle2, Circle, Snowflake, UserPlus, Video } from 'lucide-react'
import { bookingApi } from '@/api/booking'
import { errorMessage } from '@/api/client'
import { cqk, crmApi } from '@/api/crm'
import { ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Badge } from '@/components/ui/misc'
import { useUser } from '@/hooks/useAuth'
import { cn, timeAgo } from '@/lib/utils'
import type { MyDay, Task } from '@/types/crm'
import { money } from './format'

const time = (iso: string) => new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })

function greeting() {
  const h = new Date().getHours()
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'
}

function Section({ icon: Icon, title, count, children, empty, action }: { icon: typeof AlarmClock; title: string; count: number; children: React.ReactNode; empty: string; action?: React.ReactNode }) {
  return (
    <Card className="flex flex-col">
      <div className="flex items-center gap-2 border-b px-4 py-3">
        <Icon className="size-4 text-muted-foreground" />
        <h2 className="text-sm font-semibold">{title}</h2>
        {count > 0 && <Badge variant="secondary">{count}</Badge>}
        <span className="ml-auto">{action}</span>
      </div>
      {count > 0 ? <ul className="divide-y">{children}</ul> : <p className="px-4 py-6 text-center text-sm text-muted-foreground">{empty}</p>}
    </Card>
  )
}

export function MyDayPage() {
  const { appId = '' } = useParams()
  const user = useUser()
  const qc = useQueryClient()
  const q = useQuery({ queryKey: cqk.myDay(appId), queryFn: () => crmApi(appId).myDay(), refetchInterval: 120_000 })
  const [done, setDone] = useState<Set<string>>(new Set())
  if (q.isLoading) return <LoadingRows rows={6} />
  if (q.isError || !q.data) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const d: MyDay = q.data
  const base = `/apps/${appId}`

  const complete = async (t: Task) => {
    setDone((s) => new Set(s).add(t.id))
    try {
      await crmApi(appId).updateTask(t.id, { status: 'done' })
      toast.success('Task done')
      void qc.invalidateQueries({ queryKey: cqk.taskSummary(appId) })
    } catch (e) {
      setDone((s) => {
        const n = new Set(s)
        n.delete(t.id)
        return n
      })
      toast.error(errorMessage(e))
    }
  }
  const late = async (id: string, minutes: number) => {
    try {
      await bookingApi(appId).runningLate(id, minutes)
      toast.success(`We emailed the guest that you're about ${minutes} minutes late`)
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }
  const taskRow = (t: Task, overdue: boolean) => {
    const isDone = done.has(t.id)
    return (
      <li key={t.id} className="flex items-start gap-3 px-4 py-2.5">
        <button type="button" className="mt-0.5 text-muted-foreground hover:text-primary disabled:opacity-60" onClick={() => void complete(t)} disabled={isDone} aria-label={`Mark “${t.title}” as done`}>
          {isDone ? <CheckCircle2 className="size-4 text-success-strong" /> : <Circle className="size-4" />}
        </button>
        <div className="min-w-0 flex-1">
          <Link to={`${base}/crm/tasks?task=${t.id}`} className={cn('text-sm font-medium hover:underline', isDone && 'text-muted-foreground line-through')}>
            {t.title}
          </Link>
          <div className="text-xs text-muted-foreground">
            {t.due_at && <span className={cn(overdue && 'font-medium text-danger-strong')}>{overdue ? `Overdue · was due ${timeAgo(t.due_at)}` : `Due ${time(t.due_at)}`}</span>}
            {t.contact && (
              <>
                {' · '}
                <Link to={`${base}/audience/contacts/${t.contact.id}`} className="hover:underline">
                  {t.contact.name}
                </Link>
              </>
            )}
            {t.deal && ` · ${t.deal.name}`}
          </div>
        </div>
      </li>
    )
  }
  const first = (user.full_name || '').split(' ')[0]
  const nothing = !d.counts.overdue && !d.counts.today && !d.agenda.length && !d.deals_going_cold.length && !d.new_leads.length
  return (
    <>
      <PageHeader
        title={`${greeting()}${first ? `, ${first}` : ''}`}
        description={
          nothing
            ? 'Nothing needs you right now. Enjoy the calm, or get ahead on your pipeline.'
            : [
                d.counts.overdue && `${d.counts.overdue} overdue`,
                d.counts.today && `${d.counts.today} task${d.counts.today === 1 ? '' : 's'} due today`,
                d.agenda.length && `${d.agenda.length} meeting${d.agenda.length === 1 ? '' : 's'}`,
                d.counts.new_leads && `${d.counts.new_leads} new lead${d.counts.new_leads === 1 ? '' : 's'}`,
              ]
                .filter(Boolean)
                .join(' · ')
        }
      />
      <div className="grid gap-4 lg:grid-cols-2" data-testid="my-day">
        <div className="space-y-4">
          <Section icon={AlarmClock} title="Tasks" count={d.counts.overdue + d.counts.today} empty="No tasks due today." action={
            <Link to={`${base}/crm/tasks`} className="text-xs font-medium text-primary hover:underline">All tasks</Link>
          }>
            {d.overdue.map((t) => taskRow(t, true))}
            {d.today.map((t) => taskRow(t, false))}
          </Section>
          <Section icon={UserPlus} title="New leads for you" count={d.new_leads.length} empty="No new leads assigned to you in the last 24 hours.">
            {d.new_leads.map((l) => (
              <li key={l.id} className="flex items-center gap-3 px-4 py-2.5">
                <div className="min-w-0 flex-1">
                  <Link to={`${base}/audience/contacts/${l.id}`} className="text-sm font-medium hover:underline">
                    {l.name}
                  </Link>
                  <div className="truncate text-xs text-muted-foreground">{[l.email, l.phone, `arrived ${timeAgo(l.created_at)}`].filter(Boolean).join(' · ')}</div>
                </div>
                {l.lead_score > 0 && <Badge variant={l.lead_score >= 70 ? 'destructive' : 'outline'}>{l.lead_score}</Badge>}
              </li>
            ))}
          </Section>
        </div>
        <div className="space-y-4">
          <Section icon={CalendarDays} title="Today's meetings" count={d.agenda.length} empty="No bookings or meetings today.">
            {d.agenda.map((a) => (
              <li key={`${a.kind}-${a.id}`} className={cn('flex flex-wrap items-center gap-3 px-4 py-2.5', a.past && 'opacity-60')}>
                <div className="w-16 shrink-0 text-sm font-semibold tabular-nums">{time(a.start)}</div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="truncate text-sm font-medium">{a.title}</span>
                    {a.live && <Badge variant="success">Live now</Badge>}
                  </div>
                  {a.contact_id && (
                    <Link to={`${base}/audience/contacts/${a.contact_id}`} className="text-xs text-muted-foreground hover:underline">
                      View contact
                    </Link>
                  )}
                </div>
                {a.can_run_late && !a.past && (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button size="sm" variant="outline" data-testid="running-late">
                        Running late
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuLabel>Email the guest that you're late by</DropdownMenuLabel>
                      {[5, 10, 15, 20, 30].map((m) => (
                        <DropdownMenuItem key={m} onSelect={() => void late(a.id, m)}>
                          About {m} minutes
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuContent>
                  </DropdownMenu>
                )}
                {a.join_url && !a.past && (
                  <Button size="sm" asChild>
                    <a href={a.kind === 'meeting' ? `${base}/meetings/${a.id}/room` : a.join_url} target={a.kind === 'meeting' ? undefined : '_blank'} rel="noreferrer">
                      <Video /> Join
                    </a>
                  </Button>
                )}
              </li>
            ))}
          </Section>
          <Section icon={Snowflake} title="Deals going cold" count={d.counts.deals_going_cold} empty="None of your deals are going cold." action={
            <Link to={`${base}/crm/deals?owner=me`} className="text-xs font-medium text-primary hover:underline">My deals</Link>
          }>
            {d.deals_going_cold.map((x) => (
              <li key={x.id} className="flex items-center gap-3 px-4 py-2.5">
                <div className="min-w-0 flex-1">
                  <Link to={`${base}/crm/deals/${x.id}`} className="text-sm font-medium hover:underline">
                    {x.title}
                  </Link>
                  <div className="text-xs text-muted-foreground">
                    {x.stage}
                    {x.idle_days != null && ` · no activity for ${x.idle_days} day${x.idle_days === 1 ? '' : 's'}`}
                  </div>
                </div>
                {x.amount > 0 && <span className="text-sm tabular-nums">{money(x.amount, x.currency)}</span>}
              </li>
            ))}
          </Section>
        </div>
      </div>
    </>
  )
}
