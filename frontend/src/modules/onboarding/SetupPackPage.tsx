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
import type { OnboardingApplyResponse, OnboardingItemKey, OnboardingOverview, OnboardingPackItem } from '@/types/api'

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

/** How many of an item the plan still has room for (null = no limit), for the "Starter has room for…" note. */
function roomFor(item: OnboardingPackItem, room: OnboardingOverview['room']): { left: number; wanted: number } | null {
  const map: Partial<Record<OnboardingItemKey, [keyof OnboardingOverview['room'], number]>> = {
    lead_sources: ['lead_sources', item.details.length],
    contact_fields: ['contact_fields', item.details.length],
    workflows: ['workflows', item.details.length],
    booking_page: ['booking_pages', 1],
    chatbot: ['chatbots', 1],
    form: ['lead_forms', 1],
  }
  const m = map[item.key]
  if (!m) return null
  const left = room[m[0]]
  return left === null || left >= m[1] ? null : { left, wanted: m[1] }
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
  const [skipped, setSkipped] = useState<Set<OnboardingItemKey>>(new Set())
  const [sample, setSample] = useState(false)
  const [website, setWebsite] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<OnboardingApplyResponse | null>(null)

  useEffect(() => {
    if (d && industry === null) setIndustry(d.industry ?? d.suggested_industry)
  }, [d, industry])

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
      const r = await onboardingApi.apply(appId, { industry, items: chosen, website: website.trim() || null, sample_data: sample })
      setResult(r)
      await qc.invalidateQueries({ queryKey: ['apps', appId] })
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
        title="What do you sell?"
        description="Lead Orbit sets up a pipeline, a form, a chatbot, a booking page, automations and lead sources for your kind of business. Untick anything you don't want; you can change it all later."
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
              <CardTitle>Your business</CardTitle>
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
                const room = roomFor(item, d.room)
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
            <Button onClick={apply} loading={busy} disabled={!d.can_apply || !industry || (chosen.length === 0 && !sample)} data-testid="apply-pack">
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
