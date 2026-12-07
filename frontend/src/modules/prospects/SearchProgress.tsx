import { useEffect, useMemo, useState } from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { AlertTriangle, Check, Database, Globe, MapPin, Radar, Sparkles, X } from 'lucide-react'
import type { ProspectSearch, ProspectsMeta } from '@/api/prospects'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

type Phase = 'starting' | 'discovering' | 'researching' | 'done' | 'failed' | 'no_credit'

const STEPS = [
  { key: 'locate', label: 'Find the area', icon: MapPin },
  { key: 'discover', label: 'Search open business data', icon: Database },
  { key: 'research', label: 'Read company websites', icon: Globe },
  { key: 'score', label: 'Score and save', icon: Sparkles },
] as const

const SHOW_FINISHED_MS = 3 * 60_000 // a finished run's summary stays for a few minutes unless dismissed

const ts = (v: string | null | undefined) => (v ? new Date(v).getTime() : 0)

function clock(ms: number) {
  const s = Math.max(0, Math.floor(ms / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/** The search whose progress to show: the one that started (or was created) most recently. */
function latest(searches: ProspectSearch[]) {
  return [...searches].sort((a, b) => Math.max(ts(b.last_run?.started_at), ts(b.created_at)) - Math.max(ts(a.last_run?.started_at), ts(a.created_at)))[0]
}

function phaseOf(s: ProspectSearch, queued: number, watchStartedAt: number, now: number): Phase | null {
  const run = s.last_run
  const waiting = watchStartedAt > 0 && (!run || ts(run.started_at) < watchStartedAt - 5_000)
  if (waiting) return 'starting'
  if (!run) return null
  if (run.status === 'running') return 'discovering'
  if (run.status === 'no_credit') return now - ts(run.finished_at ?? run.started_at) < SHOW_FINISHED_MS ? 'no_credit' : null
  if (run.status === 'failed') return now - ts(run.finished_at ?? run.started_at) < SHOW_FINISHED_MS ? 'failed' : null
  if (queued > 0 && run.new_companies > 0) return 'researching'
  return now - ts(run.finished_at ?? run.started_at) < SHOW_FINISHED_MS ? 'done' : null
}

function messages(phase: Phase, where: string, what: string, live: boolean): string[] {
  if (phase === 'starting') return ['Starting your search…', 'Getting a worker ready…']
  if (phase === 'discovering')
    return live
      ? [`Finding ${where} on the map…`, `Asking OpenStreetMap for ${what}…`, 'Checking Wikidata for larger companies…', 'Merging duplicates and skipping companies you already have…']
      : ['Creating sample companies…', 'Merging duplicates and skipping companies you already have…']
  return ['Reading contact and about pages…', 'Looking for business emails and phone numbers…', 'Finding the people named on team pages…', 'Checking that email domains receive mail…', 'Scoring each company against your search…']
}

/**
 * Live progress for the most recent prospect search: an animated radar, the four stages (area, open data, websites,
 * scoring), rotating status lines, an elapsed clock and a real "websites read" bar once companies are found. Polling
 * comes from the searches and meta queries (they refresh every few seconds while work is in progress).
 */
export function SearchProgress({
  searches,
  meta,
  watchStartedAt,
  onShowCompanies,
}: {
  searches: ProspectSearch[] | undefined
  meta: ProspectsMeta | undefined
  watchStartedAt: number
  onShowCompanies: () => void
}) {
  const reduce = useReducedMotion()
  const [now, setNow] = useState(() => Date.now())
  const [dismissed, setDismissed] = useState<string | null>(null)
  const s = useMemo(() => (searches?.length ? latest(searches) : undefined), [searches])
  const queued = meta?.counts.queued ?? 0
  const phase = s ? phaseOf(s, queued, watchStartedAt, now) : null
  const runKey = s ? `${s.id}:${s.last_run?.started_at ?? 'new'}` : ''
  const visible = !!phase && !(dismissed === runKey && (phase === 'done' || phase === 'failed' || phase === 'no_credit'))

  useEffect(() => {
    if (!visible) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [visible])

  if (!s || !phase || !visible) return null

  const run = s.last_run
  const where = s.criteria.locations.map((l) => l.city || l.country).filter(Boolean).join(', ') || 'your area'
  const what = s.criteria.keywords.join(', ') || 'matching businesses'
  const active = phase === 'starting' || phase === 'discovering' || phase === 'researching'
  const lines = active ? messages(phase, where, what, !!meta?.live) : []
  const line = lines.length ? lines[Math.floor(now / 2600) % lines.length] : ''
  const started = phase === 'starting' ? watchStartedAt : ts(run?.started_at)
  const elapsed = now - started
  // Step index: 0 area, 1 open data, 2 websites, 3 scoring; 4 = all done.
  const step = phase === 'starting' ? 0 : phase === 'discovering' ? (elapsed < 4000 ? 0 : 1) : phase === 'researching' ? 2 : phase === 'done' ? 4 : 1
  const total = run?.new_companies ?? 0
  const read = Math.max(0, Math.min(total, total - queued))
  const pct = total > 0 ? Math.round((read / total) * 100) : 0

  const failedTone = phase === 'failed' || phase === 'no_credit'
  return (
    <motion.div
      initial={reduce ? false : { opacity: 0, y: -8 }}
      animate={{ opacity: 1, y: 0 }}
      className={cn(
        'relative mb-6 overflow-hidden rounded-xl border p-4 sm:p-5',
        failedTone ? 'border-destructive/30 bg-destructive/5' : phase === 'done' ? 'border-emerald-500/30 bg-emerald-500/5' : 'border-primary/25 bg-primary/[0.04]',
      )}
      role="status"
      aria-live="polite"
      data-testid="search-progress"
      data-phase={phase}
    >
      <div className="flex items-start gap-4">
        <RadarIcon phase={phase} reduce={!!reduce} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <h2 className="truncate font-semibold">
              {phase === 'done'
                ? `Search finished: ${run?.new_companies ?? 0} new ${run?.new_companies === 1 ? 'company' : 'companies'}`
                : phase === 'failed'
                  ? 'The search couldn’t finish'
                  : phase === 'no_credit'
                    ? 'Search stopped: your wallet is empty'
                    : `Searching for ${what} in ${where}`}
            </h2>
            {active && <span className="shrink-0 font-mono text-xs tabular-nums text-muted-foreground">{clock(elapsed)}</span>}
          </div>
          <p className="mt-0.5 min-h-5 text-sm text-muted-foreground">
            {active ? (
              <motion.span key={line} initial={reduce ? false : { opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className="inline-block">
                {line}
              </motion.span>
            ) : phase === 'done' ? (
              total > 0 ? (
                `Every company was researched${run?.found && run.found > total ? `, and ${run.found - total} already in your list or on your do-not-contact list were skipped` : ''}.`
              ) : (
                'No new companies matched this time. Try a broader keyword, another city, or a bigger area.'
              )
            ) : phase === 'no_credit' ? (
              'Add credit to your wallet and run the search again to find more companies.'
            ) : (
              run?.error || 'The open-data services didn’t answer. Please try again in a few minutes.'
            )}
          </p>

          <ol className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4" aria-label="Search steps">
            {STEPS.map((st, i) => {
              const done = i < step
              const current = i === step && active
              const Icon = st.icon
              return (
                <li
                  key={st.key}
                  className={cn(
                    'flex items-center gap-2 rounded-lg border px-2.5 py-2 text-xs transition-colors',
                    done ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300' : current ? 'border-primary/40 bg-background text-foreground shadow-sm' : 'border-transparent bg-muted/50 text-muted-foreground',
                  )}
                  data-state={done ? 'done' : current ? 'current' : 'todo'}
                >
                  <span className={cn('relative flex size-5 shrink-0 items-center justify-center rounded-full', done ? 'bg-emerald-500 text-white' : current ? 'bg-primary text-primary-foreground' : 'bg-muted')}>
                    {done ? <Check className="size-3" /> : <Icon className="size-3" />}
                    {current && !reduce && <span className="absolute inset-0 animate-ping rounded-full bg-primary/40" aria-hidden />}
                  </span>
                  <span className="truncate font-medium">{st.label}</span>
                </li>
              )
            })}
          </ol>

          {active && (
            <div className="mt-4">
              {phase === 'researching' ? (
                <>
                  <div className="mb-1.5 flex justify-between text-xs text-muted-foreground">
                    <span>
                      {read} of {total} websites read
                    </span>
                    <span className="tabular-nums">{pct}%</span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-muted">
                    <motion.div className="h-full rounded-full bg-gradient-to-r from-primary to-violet-500" initial={false} animate={{ width: `${Math.max(4, pct)}%` }} transition={{ duration: 0.6 }} />
                  </div>
                </>
              ) : (
                <div className="relative h-2 overflow-hidden rounded-full bg-muted" aria-hidden>
                  {reduce ? (
                    <div className="h-full w-1/3 rounded-full bg-primary/60" />
                  ) : (
                    <motion.div
                      className="absolute inset-y-0 w-1/3 rounded-full bg-gradient-to-r from-transparent via-primary to-transparent"
                      animate={{ x: ['-100%', '300%'] }}
                      transition={{ duration: 1.6, repeat: Infinity, ease: 'easeInOut' }}
                    />
                  )}
                </div>
              )}
              <p className="mt-2 text-xs text-muted-foreground">
                {phase === 'researching'
                  ? 'Companies appear in the list as soon as they are found; their details fill in as each website is read. You can leave this page.'
                  : 'Searching open data can take up to a minute or two for a big city. You can leave this page; the search keeps running.'}
              </p>
            </div>
          )}

          {!active && (
            <div className="mt-4 flex flex-wrap gap-2">
              {phase === 'done' && total > 0 && (
                <Button size="sm" onClick={onShowCompanies}>
                  See companies
                </Button>
              )}
              <Button size="sm" variant="ghost" onClick={() => setDismissed(runKey)}>
                Dismiss
              </Button>
            </div>
          )}
        </div>
        {!active && (
          <button type="button" onClick={() => setDismissed(runKey)} className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Dismiss">
            <X className="size-4" />
          </button>
        )}
      </div>
    </motion.div>
  )
}

function RadarIcon({ phase, reduce }: { phase: Phase; reduce: boolean }) {
  if (phase === 'done')
    return (
      <span className="flex size-12 shrink-0 items-center justify-center rounded-full bg-emerald-500 text-white shadow-sm">
        <Check className="size-6" />
      </span>
    )
  if (phase === 'failed' || phase === 'no_credit')
    return (
      <span className="flex size-12 shrink-0 items-center justify-center rounded-full bg-destructive/15 text-destructive">
        <AlertTriangle className="size-6" />
      </span>
    )
  return (
    <span className="relative flex size-12 shrink-0 items-center justify-center" aria-hidden>
      {!reduce && (
        <>
          <span className="absolute inset-0 animate-ping rounded-full bg-primary/20 [animation-duration:2s]" />
          <span className="absolute inset-1 rounded-full bg-[conic-gradient(from_0deg,transparent_0deg,rgb(99_102_241/0.45)_60deg,transparent_90deg)] animate-spin [animation-duration:2.4s]" />
        </>
      )}
      <span className="absolute inset-1 rounded-full border border-primary/30" />
      <span className="absolute inset-3 rounded-full border border-primary/20" />
      <span className="relative flex size-7 items-center justify-center rounded-full bg-primary text-primary-foreground shadow">
        <Radar className="size-4" />
      </span>
    </span>
  )
}
