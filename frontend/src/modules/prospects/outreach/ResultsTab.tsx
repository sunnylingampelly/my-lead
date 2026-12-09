// Outreach results: is cold email working? Counted from what was really sent and received (no open tracking).
// Headline numbers with the change against the previous period, sent and replies per day, which step gets answered,
// each sequence, each mailbox's bounce health, and the latest replies to jump into.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  BarChart3,
  CheckCircle2,
  Info,
  MailWarning,
  MessageSquareReply,
  Send,
  Sparkles,
  Trophy,
  UserMinus,
  XCircle,
} from 'lucide-react'
import { type OutreachResults, type ResultTotals, useOutreachResults, useSequences } from '@/api/outreach'
import { StatCard } from '@/components/audience'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Card } from '@/components/ui/card'
import { Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { useTheme } from '@/hooks/useTheme'
import { cn, timeAgo } from '@/lib/utils'

const PERIODS = [
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 90, label: '90 days' },
  { days: 0, label: 'All time' },
]
// Validated pair (dataviz palette check: colour-blind separation and contrast pass on both surfaces).
const SERIES = {
  light: { sent: '#2563eb', replies: '#d97706' },
  dark: { sent: '#3b82f6', replies: '#d97706' },
}
const LABELS: Record<string, { label: string; variant: 'success' | 'secondary' | 'warning' | 'default' }> = {
  interested: { label: 'Interested', variant: 'success' },
  not_interested: { label: 'Not interested', variant: 'secondary' },
  unsubscribe: { label: 'Asked to stop', variant: 'warning' },
  other: { label: 'Replied', variant: 'default' },
}

const pct = (r: number) => `${(r * 100).toFixed(r > 0 && r < 0.1 ? 1 : 0)}%`
const num = (n: number) => n.toLocaleString('en-IN')
const shortDate = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })

/** "▲ 2.4 pts" against the previous period; good is green only when up means good. */
function Delta({ now, before, rate, upIsGood = true }: { now: number; before?: number; rate?: boolean; upIsGood?: boolean }) {
  if (before === undefined) return null
  const diff = now - before
  if (Math.abs(diff) < (rate ? 0.0005 : 0.5)) return <span className="text-muted-foreground">Same as the previous period</span>
  const up = diff > 0
  const good = up === upIsGood
  const Icon = up ? ArrowUpRight : ArrowDownRight
  return (
    <span className={cn('inline-flex items-center gap-0.5 font-medium', good ? 'text-success-strong' : 'text-danger-strong')}>
      <Icon className="size-3.5" />
      {rate ? `${Math.abs(diff * 100).toFixed(1)} pts` : num(Math.abs(diff))}
      <span className="font-normal text-muted-foreground">&nbsp;vs previous</span>
    </span>
  )
}

function Kpis({ t, p }: { t: ResultTotals; p: ResultTotals | null }) {
  const bounceTone = t.sent >= 20 && t.bounce_rate >= 0.05 ? 'warning' : 'default'
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-5" data-testid="results-kpis">
      <StatCard label="Emails sent" value={num(t.sent)} icon={Send} hint={<>{num(t.contacted)} people · <Delta now={t.sent} before={p?.sent} /></>} />
      <StatCard
        label="Reply rate"
        value={pct(t.reply_rate)}
        icon={MessageSquareReply}
        hint={
          <>
            {num(t.replied)} replied · <Delta now={t.reply_rate} before={p?.reply_rate} rate />
          </>
        }
      />
      <StatCard label="Interested" value={num(t.interested)} icon={Sparkles} tone="success" hint={t.replied ? `${pct(t.interested / t.replied)} of replies` : 'From replies'} />
      <StatCard
        label="Bounce rate"
        value={pct(t.bounce_rate)}
        icon={MailWarning}
        tone={bounceTone}
        hint={bounceTone === 'warning' ? 'High: check your list and mailbox' : `${num(t.bounced)} bounced · keep under 2%`}
      />
      <StatCard label="Unsubscribed" value={num(t.unsubscribed)} icon={UserMinus} hint={t.contacted ? `${pct(t.unsubscribe_rate)} of people` : 'Opted out'} />
    </div>
  )
}

function DailyTip({ active, payload }: { active?: boolean; payload?: { payload: OutreachResults['daily'][number] }[] }) {
  if (!active || !payload?.length) return null
  const d = payload[0]!.payload
  return (
    <div className="rounded-md border bg-popover px-3 py-2 text-xs shadow-pop">
      <div className="font-medium text-foreground">{shortDate(d.date)}</div>
      <div className="mt-1 text-muted-foreground">
        Sent <span className="font-semibold tabular-nums text-foreground">{num(d.sent)}</span>
      </div>
      <div className="text-muted-foreground">
        Replies <span className="font-semibold tabular-nums text-foreground">{num(d.replies)}</span>
      </div>
    </div>
  )
}

function DailyChart({ r }: { r: OutreachResults }) {
  const { resolved } = useTheme()
  const c = SERIES[resolved === 'dark' ? 'dark' : 'light']
  const [table, setTable] = useState(false)
  return (
    <Card className="p-4" data-testid="results-daily">
      <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-1">
        <h3 className="mr-auto text-sm font-semibold">Emails sent and replies per day</h3>
        {/* Legend with totals: names every series, so colour is never the only cue. */}
        <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="size-2.5 rounded-sm" style={{ background: c.sent }} /> Sent <strong className="tabular-nums text-foreground">{num(r.totals.sent)}</strong>
        </span>
        <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="size-2.5 rounded-sm" style={{ background: c.replies }} /> Replies <strong className="tabular-nums text-foreground">{num(r.totals.replied)}</strong>
        </span>
        <button className="text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline" onClick={() => setTable((t) => !t)}>
          {table ? 'View chart' : 'View as table'}
        </button>
      </div>
      {table ? (
        <div className="max-h-[240px] overflow-y-auto rounded-md border">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-muted">
              <tr>
                <th className="px-3 py-1.5 text-left font-medium">Date</th>
                <th className="px-3 py-1.5 text-right font-medium">Sent</th>
                <th className="px-3 py-1.5 text-right font-medium">Replies</th>
              </tr>
            </thead>
            <tbody>
              {[...r.daily].reverse().map((d) => (
                <tr key={d.date} className="border-t">
                  <td className="px-3 py-1">{shortDate(d.date)}</td>
                  <td className="px-3 py-1 text-right tabular-nums">{num(d.sent)}</td>
                  <td className="px-3 py-1 text-right tabular-nums">{num(d.replies)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div style={{ height: 240 }} role="img" aria-label={`${r.totals.sent} emails sent and ${r.totals.replied} replies between ${shortDate(r.from)} and ${shortDate(r.to)}`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={r.daily} margin={{ top: 4, right: 8, bottom: 0, left: -12 }} barGap={2} barCategoryGap="20%">
              <CartesianGrid vertical={false} stroke="hsl(var(--border))" />
              <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 11, fill: 'hsl(var(--muted-foreground))' }} tickLine={false} axisLine={false} minTickGap={28} />
              <YAxis tick={{ fontSize: 11, fill: 'hsl(var(--muted-foreground))' }} tickLine={false} axisLine={false} width={44} allowDecimals={false} />
              <Tooltip content={<DailyTip />} cursor={{ fill: 'hsl(var(--muted))', opacity: 0.6 }} />
              <Bar dataKey="sent" name="Sent" fill={c.sent} radius={[4, 4, 0, 0]} maxBarSize={14} />
              <Bar dataKey="replies" name="Replies" fill={c.replies} radius={[4, 4, 0, 0]} maxBarSize={14} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </Card>
  )
}

function ReplyMix({ t }: { t: ResultTotals }) {
  const rows = [
    { key: 'interested', label: 'Interested', n: t.interested },
    { key: 'not_interested', label: 'Not interested', n: t.not_interested },
    { key: 'unsubscribe', label: 'Asked to stop', n: t.unsubscribe_requests },
    { key: 'other', label: 'Other replies', n: t.other_replies },
  ]
  const max = Math.max(1, ...rows.map((r) => r.n))
  return (
    <Card className="p-4" data-testid="results-mix">
      <h3 className="text-sm font-semibold">What people said</h3>
      <p className="mb-3 text-xs text-muted-foreground">{num(t.replied)} people replied. Each reply is sorted automatically; you can change it in the Inbox.</p>
      <div className="space-y-2.5">
        {rows.map((r) => (
          <div key={r.key} className="grid grid-cols-[110px_1fr_36px] items-center gap-2 text-xs">
            <span className="text-muted-foreground">{r.label}</span>
            <div className="h-2 rounded-full bg-muted">
              <div className="h-2 rounded-full bg-primary transition-all" style={{ width: `${(r.n / max) * 100}%`, minWidth: r.n ? 6 : 0 }} />
            </div>
            <span className="text-right font-medium tabular-nums">{num(r.n)}</span>
          </div>
        ))}
      </div>
      {t.out_of_office > 0 && <p className="mt-3 text-[11px] text-muted-foreground">{num(t.out_of_office)} out-of-office auto-replies are not counted as replies.</p>}
    </Card>
  )
}

function Steps({ r }: { r: OutreachResults }) {
  const top = Math.max(0.0001, ...r.steps.map((s) => s.reply_rate))
  return (
    <Card className="overflow-hidden" data-testid="results-steps">
      <div className="px-4 pt-4">
        <h3 className="text-sm font-semibold">Which email gets answered</h3>
        <p className="text-xs text-muted-foreground">
          Replies to each step of {r.sequence ? `“${r.sequence.name}”` : 'your sequences'}.{' '}
          {r.best_step ? 'Use what works in the best step in your other emails.' : 'The best step is marked once a step has sent 10 emails.'}
        </p>
      </div>
      {r.steps.length ? (
        <Table>
          <THead>
            <TR>
              <TH>Step</TH>
              <TH className="text-right">Sent</TH>
              <TH className="text-right">Replies</TH>
              <TH className="w-[38%]">Reply rate</TH>
            </TR>
          </THead>
          <TBody>
            {r.steps.map((s) => (
              <TR key={s.step} data-testid="results-step">
                <TD>
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{s.step === 1 ? 'First email' : `Follow-up ${s.step - 1}`}</span>
                    {r.best_step === s.step && (
                      <Badge variant="success" className="gap-1">
                        <Trophy className="size-3" /> Best
                      </Badge>
                    )}
                  </div>
                  {s.subject && (
                    <div className="max-w-[280px] truncate text-xs text-muted-foreground">
                      {s.variants ? 'A: ' : ''}
                      {s.subject}
                    </div>
                  )}
                  {s.variants && s.subject_b && <div className="max-w-[280px] truncate text-xs text-muted-foreground">B: {s.subject_b}</div>}
                  {s.variants && (
                    <div className="mt-1.5 space-y-0.5" data-testid="results-ab">
                      {s.variants.map((v) => (
                        <div key={v.variant} className="flex items-center gap-1.5 text-xs">
                          <span className="font-medium">{v.variant}</span>
                          <span className="text-muted-foreground">
                            {num(v.sent)} sent · {num(v.replied)} replied · {pct(v.reply_rate)}
                          </span>
                          {v.winner && (
                            <Badge variant="success" className="gap-1">
                              <Trophy className="size-3" /> Winner
                            </Badge>
                          )}
                        </div>
                      ))}
                      {!s.variants.some((v) => v.winner) && (
                        <div className="text-xs text-muted-foreground">A winner is marked once each subject has sent 10 emails.</div>
                      )}
                    </div>
                  )}
                </TD>
                <TD className="text-right tabular-nums">{num(s.sent)}</TD>
                <TD className="text-right tabular-nums">{num(s.replied)}</TD>
                <TD>
                  <div className="flex items-center gap-2">
                    <div className="h-2 flex-1 rounded-full bg-muted">
                      <div className="h-2 rounded-full bg-primary" style={{ width: `${(s.reply_rate / top) * 100}%`, minWidth: s.replied ? 6 : 0 }} />
                    </div>
                    <span className="w-12 text-right text-xs font-medium tabular-nums">{pct(s.reply_rate)}</span>
                  </div>
                </TD>
              </TR>
            ))}
          </TBody>
        </Table>
      ) : (
        <p className="px-4 pb-4 pt-2 text-sm text-muted-foreground">No emails sent in this period.</p>
      )}
    </Card>
  )
}

const HEALTH = {
  new: { label: 'Too early to tell', icon: Info, variant: 'secondary' as const, tip: 'Shown after 20 emails' },
  good: { label: 'Healthy', icon: CheckCircle2, variant: 'success' as const, tip: 'Bounces under 2%' },
  warning: { label: 'Watch', icon: AlertTriangle, variant: 'warning' as const, tip: 'Bounces 2–5%: clean your list' },
  serious: { label: 'At risk', icon: XCircle, variant: 'destructive' as const, tip: 'Bounces over 5%: pause and check your list' },
}

function Mailboxes({ r }: { r: OutreachResults }) {
  return (
    <Card className="overflow-hidden" data-testid="results-mailboxes">
      <div className="px-4 pt-4">
        <h3 className="text-sm font-semibold">Mailbox health</h3>
        <p className="text-xs text-muted-foreground">Bounces hurt every later email from that address. A mailbox pauses by itself after 3 bounces, or over 5% of its last 50 emails.</p>
      </div>
      {r.mailboxes.length ? (
        <Table>
          <THead>
            <TR>
              <TH>Mailbox</TH>
              <TH className="text-right">Sent</TH>
              <TH className="text-right">Replies</TH>
              <TH className="text-right">Bounces</TH>
              <TH>Health</TH>
            </TR>
          </THead>
          <TBody>
            {r.mailboxes.map((m) => {
              const h = HEALTH[m.health]
              return (
                <TR key={m.id}>
                  <TD>
                    <div className="font-medium">{m.email}</div>
                    {m.status !== 'active' && <div className="text-xs text-warning-strong">{m.status === 'paused' ? 'Paused' : 'Needs attention'}</div>}
                  </TD>
                  <TD className="text-right tabular-nums">{num(m.sent)}</TD>
                  <TD className="text-right tabular-nums">{num(m.replied)}</TD>
                  <TD className="text-right tabular-nums">
                    {num(m.bounced)} <span className="text-xs text-muted-foreground">({pct(m.bounce_rate)})</span>
                  </TD>
                  <TD>
                    <Badge variant={h.variant} className="gap-1" title={h.tip}>
                      <h.icon className="size-3" /> {h.label}
                    </Badge>
                  </TD>
                </TR>
              )
            })}
          </TBody>
        </Table>
      ) : (
        <p className="px-4 pb-4 pt-2 text-sm text-muted-foreground">No mailboxes connected.</p>
      )}
    </Card>
  )
}

function Sequences({ r, appId, onPick }: { r: OutreachResults; appId: string; onPick: (id: string) => void }) {
  if (r.sequence) return null
  return (
    <Card className="overflow-hidden" data-testid="results-sequences">
      <div className="px-4 pt-4">
        <h3 className="text-sm font-semibold">Sequences</h3>
        <p className="text-xs text-muted-foreground">Busiest first. Pick one to see its steps.</p>
      </div>
      <Table>
        <THead>
          <TR>
            <TH>Sequence</TH>
            <TH className="text-right">Sent</TH>
            <TH className="text-right">People</TH>
            <TH className="text-right">Reply rate</TH>
            <TH className="text-right">Interested</TH>
            <TH className="text-right">Bounces</TH>
            <TH className="text-right">Unsubscribed</TH>
          </TR>
        </THead>
        <TBody>
          {r.sequences.map((s) => (
            <TR key={s.id} data-testid="results-sequence">
              <TD>
                <button className="text-left font-medium hover:underline" onClick={() => onPick(s.id)}>
                  {s.name}
                </button>
                <div className="text-xs text-muted-foreground">
                  {s.status === 'active' ? 'Sending' : s.status === 'draft' ? 'Draft' : s.status === 'paused' ? 'Paused' : 'Finished'} · {s.steps} {s.steps === 1 ? 'step' : 'steps'} ·{' '}
                  <Link to={`/apps/${appId}/prospects/sequences/${s.id}`} className="hover:underline">
                    Open
                  </Link>
                </div>
              </TD>
              <TD className="text-right tabular-nums">{num(s.sent)}</TD>
              <TD className="text-right tabular-nums">{num(s.contacted)}</TD>
              <TD className="text-right tabular-nums">
                {pct(s.reply_rate)} <span className="text-xs text-muted-foreground">({num(s.replied)})</span>
              </TD>
              <TD className="text-right tabular-nums">{num(s.interested)}</TD>
              <TD className="text-right tabular-nums">{pct(s.bounce_rate)}</TD>
              <TD className="text-right tabular-nums">{num(s.unsubscribed)}</TD>
            </TR>
          ))}
        </TBody>
      </Table>
    </Card>
  )
}

function RecentReplies({ r, appId }: { r: OutreachResults; appId: string }) {
  return (
    <Card className="p-4" data-testid="results-recent">
      <h3 className="text-sm font-semibold">Latest replies</h3>
      {r.recent_replies.length ? (
        <ul className="mt-2 divide-y">
          {r.recent_replies.map((x) => {
            const l = LABELS[x.classification] ?? LABELS.other
            return (
              <li key={x.id} className="flex items-start gap-3 py-2.5 text-sm">
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium">
                    {x.name || 'Someone'}
                    {x.company && <span className="font-normal text-muted-foreground"> · {x.company}</span>}
                  </div>
                  <div className="truncate text-xs text-muted-foreground">
                    {x.subject || 'No subject'}
                    {x.sequence && !r.sequence ? ` · ${x.sequence}` : ''}
                  </div>
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1">
                  <Badge variant={l.variant}>{l.label}</Badge>
                  <span className="text-[11px] text-muted-foreground">
                    {timeAgo(x.received_at)}
                    {x.thread_id && (
                      <>
                        {' · '}
                        <Link className="text-primary hover:underline" to={`/apps/${appId}/chat/inbox?e=${x.thread_id}`}>
                          Open
                        </Link>
                      </>
                    )}
                  </span>
                </div>
              </li>
            )
          })}
        </ul>
      ) : (
        <p className="mt-2 text-sm text-muted-foreground">No replies in this period yet. Most replies come after the first follow-up.</p>
      )}
    </Card>
  )
}

export function ResultsTab({ appId, initialSequence }: { appId: string; initialSequence?: string }) {
  const [days, setDays] = useState(30)
  const [sequenceId, setSequenceId] = useState(initialSequence ?? '')
  const seqs = useSequences(appId)
  const q = useOutreachResults(appId, days, sequenceId)

  if (q.isLoading) return <LoadingRows rows={5} />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const r = q.data!
  if (!seqs.data?.length && !r.totals.sent)
    return <EmptyState icon={BarChart3} title="No results yet" description="Launch a sequence and your results appear here: emails sent, replies, who's interested, and which email works best." />

  return (
    <div className="space-y-4" data-testid="outreach-results">
      {/* Filters in one row above everything they change. */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded-lg border bg-muted/40 p-0.5" role="group" aria-label="Period">
          {PERIODS.map((p) => (
            <button
              key={p.days}
              type="button"
              aria-pressed={days === p.days}
              onClick={() => setDays(p.days)}
              className={cn('rounded-md px-3 py-1 text-xs font-medium transition', days === p.days ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground')}
            >
              {p.label}
            </button>
          ))}
        </div>
        <Select aria-label="Sequence" className="w-auto" value={sequenceId} onChange={(e) => setSequenceId(e.target.value)}>
          <option value="">All sequences</option>
          {(seqs.data ?? []).map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </Select>
        <span className="ml-auto text-xs text-muted-foreground">
          {shortDate(r.from)} – {shortDate(r.to)}
          {q.isFetching && ' · updating…'}
        </span>
      </div>

      <Kpis t={r.totals} p={r.previous} />
      <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
        <DailyChart r={r} />
        <ReplyMix t={r.totals} />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Steps r={r} />
        <RecentReplies r={r} appId={appId} />
      </div>
      <Sequences r={r} appId={appId} onPick={setSequenceId} />
      <Mailboxes r={r} />
      <p className="flex items-start gap-1.5 text-[11px] text-muted-foreground">
        <Info className="mt-px size-3.5 shrink-0" />
        Opens aren’t tracked: tracking pixels in cold email push it into spam, so results count real replies. Days follow your workspace timezone ({r.timezone}).
      </p>
    </div>
  )
}
