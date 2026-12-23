import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  AlertCircle,
  Briefcase,
  Building2,
  CheckCircle2,
  CircleDashed,
  Factory,
  FlaskConical,
  GraduationCap,
  type LucideIcon,
  ShoppingBag,
  Sparkles,
  Stethoscope,
  Wrench,
} from 'lucide-react'
import { errorMessage } from '@/api/client'
import { onboardingApi } from '@/api/services'
import { ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, Input } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn } from '@/lib/utils'
import type { GoalKey, OnboardingApplyResponse, OnboardingItemKey, OnboardingOverview, OnboardingPackItem } from '@/types/api'
import { productName } from '@/lib/brand'

const ICONS: Record<string, LucideIcon> = {
  real_estate: Building2,
  education: GraduationCap,
  clinic: Stethoscope,
  agency: Briefcase,
  manufacturing: Factory,
  local_services: Wrench,
  ecommerce: ShoppingBag,
  other: Sparkles,
}

/** How many of an item the plan still has room for (null = no limit), for the "Starter has room for…" note.
 * `before` is what earlier chosen items take from the same limit (the automation starters use workflows first). */
function roomFor(item: OnboardingPackItem, room: OnboardingOverview['room'], before = 0): { left: number; wanted: number } | null {
  const map: Partial<Record<OnboardingItemKey, [keyof OnboardingOverview['room'], number]>> = {
    lead_sources: ['lead_sources', item.details.length],
    contact_fields: ['contact_fields', item.details.length],
    workflows: ['workflows', item.details.length],
    email_sequence: ['workflows', 1],
    booking_page: ['booking_pages', 1],
    chatbot: ['chatbots', 1],
    form: ['lead_forms', 1],
    voice_agent: ['voice_agents', 1],
  }
  const m = map[item.key]
  if (!m) return null
  const raw = room[m[0]]
  if (raw === null) return null
  const left = Math.max(0, raw - before)
  return left >= m[1] ? null : { left, wanted: m[1] }
}

/** Pack items left unticked for these goals: an item tied to goals is ticked only when one of them is chosen. With no
 * goals everything is ticked except the AI calling agent (it uses Starter's one agent). */
function skippedFor(goals: GoalKey[], itemGoals: OnboardingOverview['item_goals']): Set<OnboardingItemKey> {
  const out = new Set<OnboardingItemKey>()
  for (const [key, gs] of Object.entries(itemGoals) as [OnboardingItemKey, GoalKey[]][]) {
    if (goals.length ? !gs.some((g) => goals.includes(g)) : key === 'voice_agent') out.add(key)
  }
  return out
}

function Results({ appId, data }: { appId: string; data: OnboardingApplyResponse }) {
  return (
    <Card data-testid="setup-results">
      <CardHeader>
        <CardTitle>Your workspace is set up</CardTitle>
        <CardDescription>Everything below is a draft you can change. Nothing is sent until you switch it on.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <ul className="divide-y rounded-lg border">
          {data.results.map((r) => (
            <li key={r.key} className="flex gap-3 p-3 text-sm" data-testid={`result-${r.key}`}>
              {r.status === 'skipped' ? (
                <AlertCircle className="mt-0.5 size-4 shrink-0 text-warning-strong" />
              ) : r.status === 'exists' ? (
                <CircleDashed className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
              ) : (
                <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success-strong" />
              )}
              <div className="min-w-0">
                <div className="font-medium">{r.label}</div>
                {r.created.length > 0 && <p className="text-muted-foreground">Set up: {r.created.join(', ')}</p>}
                {r.existing.length > 0 && <p className="text-muted-foreground">Already there: {r.existing.join(', ')}</p>}
                {r.skipped.map((s) => (
                  <p key={s} className="text-warning-strong">
                    Skipped: {s}
                  </p>
                ))}
              </div>
            </li>
          ))}
        </ul>
        {data.sample.present && (
          <p className="text-sm text-muted-foreground">
            Sample data added: {data.sample.contacts} contacts tagged “sample”, {data.sample.deals} deals and {data.sample.tasks} tasks. Remove them from the
            dashboard whenever you like.
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button asChild>
            <Link to={`/apps/${appId}`}>Go to the dashboard</Link>
          </Button>
          <Button variant="outline" asChild>
            <Link to={`/apps/${appId}/lead-sources`}>Connect lead sources</Link>
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

/** "What do you sell?": pick an industry and apply its setup pack (each part optional), with optional sample data. */
export function SetupPackPage() {
  const { app, org } = useWorkspace()
  const appId = app!.id
  const navigate = useNavigate()
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['apps', appId, 'onboarding'], queryFn: () => onboardingApi.get(appId) })
  const d = q.data
  const [industry, setIndustry] = useState<string | null>(null)
  const [goals, setGoals] = useState<GoalKey[] | null>(null)
  const [skipped, setSkipped] = useState<Set<OnboardingItemKey>>(new Set())
  const [sample, setSample] = useState(false)
  const [website, setWebsite] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<OnboardingApplyResponse | null>(null)

  useEffect(() => {
    if (d && industry === null) setIndustry(d.industry ?? d.suggested_industry)
  }, [d, industry])

  useEffect(() => {
    if (d && goals === null) {
      setGoals(d.goals)
      setSkipped(skippedFor(d.goals, d.item_goals))
    }
  }, [d, goals])

  const goalsChanged = !!d && !!goals && (goals.length !== d.goals.length || goals.some((g) => !d.goals.includes(g)))
  const toggleGoal = (g: GoalKey) => {
    if (!d) return
    const next = (goals ?? []).includes(g) ? (goals ?? []).filter((x) => x !== g) : [...(goals ?? []), g]
    setGoals(next)
    setSkipped(skippedFor(next, d.item_goals))
  }

  const pack = useMemo(() => (d && industry ? d.packs[industry] ?? [] : []), [d, industry])
  const chosen = pack.filter((i) => !skipped.has(i.key)).map((i) => i.key)
  const needsWebsite = chosen.includes('chatbot') && !d?.website

  const toggle = (k: OnboardingItemKey) =>
    setSkipped((s) => {
      const n = new Set(s)
      if (n.has(k)) n.delete(k)
      else n.add(k)
      return n
    })

  const apply = async () => {
    if (!industry) return
    setBusy(true)
    try {
      const r = await onboardingApi.apply(appId, {
        industry,
        items: chosen,
        website: website.trim() || null,
        sample_data: sample,
        ...(goals ? { goals } : {}),
      })
      setResult(r)
      // ['apps'] also covers the application list, so the sidebar picks up the goals.
      await qc.invalidateQueries({ queryKey: ['apps'] })
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Set up' }]}
        title="Set up your workspace"
        description={`Tell us what you want to do and what you sell. ${productName()} shows the modules you need and sets up a pipeline, a form, automations and more for your kind of business. You can change it all later.`}
      />
      {q.isLoading ? (
        <Card>
          <LoadingRows rows={6} />
        </Card>
      ) : q.isError || !d ? (
        <Card>
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        </Card>
      ) : result ? (
        <Results appId={appId} data={result} />
      ) : (
        <div className="space-y-6">
          {!d.can_apply && (
            <Card>
              <CardContent className="p-4 text-sm text-muted-foreground">Ask an owner or admin to set up this application. You can look around meanwhile.</CardContent>
            </Card>
          )}
          <Card>
            <CardHeader>
              <CardTitle>What do you want {productName()} to do?</CardTitle>
              <CardDescription>Pick one or more. Your menu shows these first; everything else stays under “More” in the sidebar.</CardDescription>
            </CardHeader>
            <CardContent>
              <div role="group" aria-label="Your goals" className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {d.goal_options.map((g) => {
                  const on = (goals ?? []).includes(g.key)
                  return (
                    <button
                      key={g.key}
                      type="button"
                      aria-pressed={on}
                      onClick={() => toggleGoal(g.key)}
                      data-testid={`goal-${g.key}`}
                      className={cn(
                        'flex items-start gap-2.5 rounded-lg border p-3 text-left text-sm transition-colors',
                        on ? 'border-primary bg-primary/5 ring-1 ring-primary' : 'hover:border-primary/40 hover:bg-muted/40',
                      )}
                    >
                      <CheckCircle2 className={cn('mt-0.5 size-4 shrink-0', on ? 'text-primary' : 'text-muted-foreground/40')} aria-hidden />
                      <span className="min-w-0">
                        <span className="block font-medium leading-tight">{g.label}</span>
                        <span className="mt-0.5 block text-xs text-muted-foreground">{g.hint}</span>
                      </span>
                    </button>
                  )
                })}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>What do you sell?</CardTitle>
              <CardDescription>{d.industry ? 'Chosen earlier. Pick another to see its setup.' : 'Suggested from your sign-up. Pick the closest match.'}</CardDescription>
            </CardHeader>
            <CardContent>
              <div role="radiogroup" aria-label="What do you sell?" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {d.industries.map((i) => {
                  const Icon = ICONS[i.key] ?? Sparkles
                  const on = industry === i.key
                  return (
                    <button
                      key={i.key}
                      type="button"
                      role="radio"
                      aria-checked={on}
                      onClick={() => setIndustry(i.key)}
                      data-testid={`industry-${i.key}`}
                      className={cn(
                        'flex min-h-[72px] flex-col items-start gap-2 rounded-lg border p-3 text-left text-sm transition-colors',
                        on ? 'border-primary bg-primary/5 ring-1 ring-primary' : 'hover:border-primary/40 hover:bg-muted/40',
                      )}
                    >
                      <Icon className={cn('size-4', on ? 'text-primary' : 'text-muted-foreground')} aria-hidden />
                      <span className="font-medium leading-tight">{i.label}</span>
                    </button>
                  )
                })}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Your setup pack</CardTitle>
              <CardDescription>
                Fits the {d.plan === 'pro' ? 'Pro' : 'Starter'} plan. Forms, the chatbot and workflows are saved as drafts for you to review.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2">
              {pack.map((item) => {
                const on = !skipped.has(item.key)
                const workflowsFirst = item.key === 'email_sequence' && !skipped.has('workflows') ? (pack.find((i) => i.key === 'workflows')?.details.length ?? 0) : 0
                const room = roomFor(item, d.room, workflowsFirst)
                return (
                  <label
                    key={item.key}
                    className={cn('flex cursor-pointer gap-3 rounded-lg border p-3 transition-colors', on ? 'bg-card' : 'bg-muted/30 opacity-70')}
                    data-testid={`pack-item-${item.key}`}
                  >
                    <input type="checkbox" className="mt-1 size-4 shrink-0" checked={on} onChange={() => toggle(item.key)} aria-label={item.label} />
                    <div className="min-w-0 flex-1 text-sm">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">{item.label}</span>
                        <span className="text-muted-foreground">· {item.title}</span>
                        {d.applied_items.includes(item.key) && <Badge variant="secondary">Set up before</Badge>}
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {item.details.map((x) => (
                          <span key={x} className="rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                            {x}
                          </span>
                        ))}
                      </div>
                      {item.note && <p className="mt-1.5 text-xs text-muted-foreground">{item.note}</p>}
                      {room && (
                        <p className="mt-1 text-xs text-warning-strong">
                          Your plan has room for {room.left} more{room.left === 0 ? '' : ` of ${room.wanted}`}; the rest are skipped. Pro removes the limit.
                        </p>
                      )}
                    </div>
                  </label>
                )
              })}
              {needsWebsite && (
                <Field label="Your website" htmlFor="setup-website" hint="The chatbot only runs on your own website.">
                  <Input id="setup-website" placeholder="https://yourbusiness.in" value={website} onChange={(e) => setWebsite(e.target.value)} />
                </Field>
              )}
              <label className="flex cursor-pointer gap-3 rounded-lg border border-dashed p-3" data-testid="sample-data-option">
                <input type="checkbox" className="mt-1 size-4 shrink-0" checked={sample} onChange={(e) => setSample(e.target.checked)} aria-label="Add sample data" />
                <div className="text-sm">
                  <div className="flex items-center gap-2 font-medium">
                    <FlaskConical className="size-4 text-primary" aria-hidden /> Add sample data
                  </div>
                  <p className="mt-0.5 text-muted-foreground">
                    10 sample contacts tagged “sample”, 3 deals and 2 tasks marked [Sample], so you can try things out. They are never messaged, and one click on the dashboard removes
                    exactly these.
                  </p>
                </div>
              </label>
            </CardContent>
          </Card>

          <div className="flex flex-wrap gap-2">
            <Button onClick={apply} loading={busy} disabled={!d.can_apply || !industry || (chosen.length === 0 && !sample && !goalsChanged)} data-testid="apply-pack">
              Set up my workspace
            </Button>
            <Button variant="ghost" onClick={() => navigate(`/apps/${appId}`)} data-testid="skip-setup">
              Skip for now
            </Button>
          </div>
        </div>
      )}
    </>
  )
}
