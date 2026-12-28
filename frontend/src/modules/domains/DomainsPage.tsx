/** Websites & domains → Domains: find and buy a domain (paid from the wallet, registered in Lead Orbit's Namecheap account), and
 * the workspace's domains with when they expire. Each domain opens its own page (DNS, renewal, nameservers). */
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import {
  ArrowRight,
  BadgeCheck,
  CalendarClock,
  Check,
  ChevronRight,
  FlaskConical,
  Globe,
  Loader2,
  Lock,
  Mail,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Wallet,
  X,
} from 'lucide-react'
import { ApiError, errorMessage } from '@/api/client'
import { bqk } from '@/api/billing'
import {
  domainsApi,
  dqk,
  money,
  useDomains,
  useDomainSearch,
  useDomainsStatus,
  type Domain,
  type DomainContact,
  type DomainOffer,
  type DomainsStatus,
} from '@/api/domains'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { ALL_COUNTRIES } from '@/lib/regions'
import { cn } from '@/lib/utils'

const fmtDate = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '-'

export function DomainPhase({ d }: { d: Pick<Domain, 'phase' | 'days_left'> }) {
  if (d.phase === 'pending')
    return (
      <Badge variant="secondary">
        <Loader2 className="size-3 animate-spin" />
        Confirming
      </Badge>
    )
  if (d.phase === 'expiring') return <Badge variant="warning">Expires in {d.days_left} day{d.days_left === 1 ? '' : 's'}</Badge>
  if (d.phase === 'expired') return <Badge variant="destructive">Expired</Badge>
  if (d.phase === 'lost') return <Badge variant="destructive">Expired (can't renew)</Badge>
  return <Badge variant="success">Active</Badge>
}

export function DomainsPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const write = can('settings.write')
  const status = useDomainsStatus(appId)
  const list = useDomains(appId)
  const [params, setParams] = useSearchParams()
  const q = params.get('q') ?? ''
  const [text, setText] = useState(q)
  const [buying, setBuying] = useState<DomainOffer | null>(null)
  useEffect(() => setText(q), [q])

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const v = text.trim()
    if (v) setParams({ q: v }, { replace: false })
  }
  const items = list.data?.items ?? []

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Websites & domains' }, { label: 'Domains' }]}
        title="Domains"
        description="Get a domain for your business in a minute. It's paid from your wallet, renews by itself, and its email and website records are set up for you."
      />

      {/* Search: the first thing on the page, like a registrar's home page. */}
      <div className="relative mb-8 overflow-hidden rounded-2xl border bg-gradient-to-br from-indigo-50 via-card to-violet-50 p-6 shadow-sm sm:p-10 dark:from-indigo-950/40 dark:via-card dark:to-violet-950/30">
        <div className="mx-auto max-w-3xl text-center">
          <div className="mb-3 inline-flex items-center gap-1.5 rounded-full bg-white/70 px-3 py-1 text-xs font-medium text-indigo-700 ring-1 ring-indigo-200 dark:bg-white/5 dark:text-indigo-300 dark:ring-indigo-500/30">
            <Sparkles className="size-3.5" /> Free WHOIS privacy · DNS included · Auto-renew from wallet
          </div>
          <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">Find your perfect domain</h2>
          <p className="mt-1.5 text-muted-foreground">Type your business name. We'll show what's free across .com, .in, .co.in and more.</p>
          <form onSubmit={submit} className="mt-6 flex flex-col gap-2 sm:flex-row">
            <div className="relative flex-1">
              <Globe className="pointer-events-none absolute left-4 top-1/2 size-5 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder="yourbusiness.com"
                aria-label="Domain name"
                autoFocus={!items.length}
                className="h-14 rounded-xl pl-12 text-lg shadow-sm"
                data-testid="domain-search"
              />
            </div>
            <Button type="submit" size="lg" className="h-14 rounded-xl px-8 text-base" disabled={!text.trim() || status.data?.available === false}>
              <Search className="size-5" /> Search
            </Button>
          </form>
          {status.data && !status.data.available && (
            <p className="mt-3 text-sm text-muted-foreground">
              Buying domains isn't switched on yet.
              {status.data.setup_hint && <span className="mt-1 block font-medium text-amber-700 dark:text-amber-400">{status.data.setup_hint}</span>}
            </p>
          )}
          {status.data?.available && status.data.setup_hint && (
            <p className="mt-3 text-sm font-medium text-amber-700 dark:text-amber-400" data-testid="domains-setup-hint">
              {status.data.setup_hint}
            </p>
          )}
          {status.data?.simulated && status.data.available && (
            <p className="mt-3 inline-flex items-center gap-1.5 text-xs text-muted-foreground">
              <FlaskConical className="size-3.5" /> Test mode: nothing is registered, but your wallet is charged so you can try the whole flow.
            </p>
          )}
        </div>
      </div>

      {q && <SearchResults appId={appId} q={q} write={write} onBuy={setBuying} />}

      <section className="mt-10">
        <div className="mb-3 flex items-end justify-between">
          <div>
            <h2 className="text-lg font-semibold">Your domains</h2>
            <p className="text-sm text-muted-foreground">Renewals come out of your wallet {status.data?.renew_days_before ?? 7} days before a domain expires.</p>
          </div>
        </div>
        {list.isLoading ? (
          <LoadingRows rows={2} />
        ) : list.isError ? (
          <ErrorState error={list.error} onRetry={() => list.refetch()} />
        ) : !items.length ? (
          <EmptyState icon={Globe} title="No domains yet" description="Search above to find one. Most are ready to use within a minute." />
        ) : (
          <div className="divide-y rounded-xl border bg-card shadow-sm">
            {items.map((d) => (
              <Link
                key={d.id}
                to={`/apps/${appId}/domains/${d.id}`}
                className="group flex flex-col gap-3 p-4 transition-colors hover:bg-muted/40 sm:flex-row sm:items-center"
                data-testid="domain-row"
              >
                <div className="flex min-w-0 flex-1 items-center gap-3">
                  <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300">
                    <Globe className="size-5" />
                  </span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate font-semibold">{d.name}</span>
                      <DomainPhase d={d} />
                    </div>
                    <div className="mt-0.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                      <span className="inline-flex items-center gap-1">
                        <CalendarClock className="size-3.5" /> Expires {fmtDate(d.expires_at)}
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <RefreshCw className="size-3.5" /> Auto-renew {d.auto_renew ? 'on' : 'off'}
                      </span>
                      {d.privacy && (
                        <span className="inline-flex items-center gap-1">
                          <ShieldCheck className="size-3.5" /> Privacy on
                        </span>
                      )}
                    </div>
                    {d.renewal_problem && !d.renewal_problem.startsWith('confirming') && (
                      <p className="mt-1 text-xs font-medium text-warning-strong">{d.renewal_problem}</p>
                    )}
                  </div>
                </div>
                <span className="inline-flex items-center gap-1 text-sm font-medium text-primary">
                  Manage <ChevronRight className="size-4 transition-transform group-hover:translate-x-0.5" />
                </span>
              </Link>
            ))}
          </div>
        )}
      </section>

      {buying && status.data && (
        <Checkout appId={appId} offer={buying} status={status.data} billingUrl={`/orgs/${org?.id}/billing`} onClose={() => setBuying(null)} />
      )}
    </>
  )
}

function SearchResults({ appId, q, write, onBuy }: { appId: string; q: string; write: boolean; onBuy: (o: DomainOffer) => void }) {
  const s = useDomainSearch(appId, q)
  const qc = useQueryClient()
  const [all, setAll] = useState(false)
  useEffect(() => setAll(false), [q])
  // Namecheap refused our account: refresh the status so a platform admin sees why.
  const setupProblem = s.error instanceof ApiError && s.error.code === 'DOMAINS_SETUP'
  useEffect(() => {
    if (setupProblem) qc.invalidateQueries({ queryKey: dqk.status(appId) })
  }, [setupProblem, qc, appId])
  if (s.isLoading)
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border bg-card p-10 text-muted-foreground">
        <Loader2 className="size-5 animate-spin" /> Checking which names are free...
      </div>
    )
  if (s.isError) return <ErrorState error={s.error} onRetry={() => s.refetch()} />
  if (!s.data) return null
  const { exact, suggestions, taken } = s.data
  return (
    <div className="space-y-6" data-testid="domain-results">
      {/* The exact name: big, like a registrar's "it's available!" card. */}
      <Card className={cn('overflow-hidden border-2', exact.available ? 'border-success-border' : 'border-border')}>
        <CardContent className="flex flex-col gap-4 p-6 sm:flex-row sm:items-center">
          <div className="min-w-0 flex-1">
            {exact.available ? (
              <Badge variant="success" className="mb-2">
                <BadgeCheck className="size-3.5" /> Available
              </Badge>
            ) : (
              <Badge variant="destructive" className="mb-2">
                <X className="size-3.5" /> {exact.premium ? 'Premium name, not sold here' : 'Already taken'}
              </Badge>
            )}
            <div className="break-all text-2xl font-semibold tracking-tight sm:text-3xl">{exact.domain}</div>
            {exact.available ? (
              <p className="mt-1 text-sm text-muted-foreground">
                {exact.min_years > 1 ? `${exact.min_years} years minimum · ` : ''}Renews at {money(exact.renew_price, exact.currency)}/year
                {exact.privacy ? ' · Free WHOIS privacy' : ''}
              </p>
            ) : (
              <p className="mt-1 text-sm text-muted-foreground">Good news: there are free alternatives below.</p>
            )}
          </div>
          {exact.available && (
            <div className="flex items-center gap-4 sm:flex-col sm:items-end sm:gap-2">
              <div className="text-right">
                <div className="text-2xl font-bold">{money(exact.total, exact.currency)}</div>
                <div className="text-xs text-muted-foreground">
                  for {exact.min_years > 1 ? `${exact.min_years} years` : 'the first year'}
                </div>
              </div>
              <Button size="lg" disabled={!write} onClick={() => onBuy(exact)} data-testid="buy-exact">
                Buy now <ArrowRight className="size-4" />
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      {suggestions.length > 0 && (
        <div>
          <h3 className="mb-2 text-sm font-semibold text-muted-foreground">More options for "{s.data.query}"</h3>
          <div className="divide-y rounded-xl border bg-card shadow-sm">
            {(all ? suggestions : suggestions.slice(0, 6)).map((o) => (
              <div key={o.domain} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <div className="flex min-w-0 flex-1 items-center gap-2">
                  <span className="truncate font-medium">
                    {s.data.query}
                    <span className="text-primary">.{o.tld}</span>
                  </span>
                  {o.popular && <Badge variant="default">Popular</Badge>}
                  {o.min_years > 1 && <Badge variant="secondary">{o.min_years} years min.</Badge>}
                </div>
                <div className="text-right">
                  <div className="font-semibold">{money(o.total, o.currency)}</div>
                  <div className="text-xs text-muted-foreground">renews {money(o.renew_price, o.currency)}/yr</div>
                </div>
                <Button variant="outline" size="sm" disabled={!write} onClick={() => onBuy(o)}>
                  Buy
                </Button>
              </div>
            ))}
          </div>
          {!all && suggestions.length > 6 && (
            <Button variant="ghost" className="mt-2 w-full" onClick={() => setAll(true)}>
              Show {suggestions.length - 6} more extensions
            </Button>
          )}
        </div>
      )}
      {taken.length > 0 && <p className="text-xs text-muted-foreground">Already taken: {taken.join(', ')}</p>}
    </div>
  )
}

const EMPTY: DomainContact = {
  first_name: '',
  last_name: '',
  organization: '',
  email: '',
  phone: '',
  address1: '',
  address2: '',
  city: '',
  state: '',
  postal_code: '',
  country: 'IN',
}

function Checkout({ appId, offer, status, billingUrl, onClose }: { appId: string; offer: DomainOffer; status: DomainsStatus; billingUrl: string; onClose: () => void }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [years, setYears] = useState(offer.min_years)
  const [autoRenew, setAutoRenew] = useState(true)
  const [editing, setEditing] = useState(!status.contact)
  const [contact, setContact] = useState<DomainContact>(status.contact ?? EMPTY)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<Domain | null>(null)
  const total = useMemo(
    () => offer.prices?.[String(years)] ?? (offer.total ?? 0) + Math.max(0, years - offer.min_years) * (offer.renew_price ?? 0),
    [offer, years],
  )
  const short = status.wallet_available < total
  const set = (k: keyof DomainContact) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setContact((c) => ({ ...c, [k]: e.target.value }))

  const pay = async () => {
    setBusy(true)
    setError(null)
    try {
      const d = await domainsApi(appId).buy({ domain: offer.domain, years, auto_renew: autoRenew, contact: editing ? contact : null })
      qc.invalidateQueries({ queryKey: dqk.all(appId) })
      qc.invalidateQueries({ queryKey: bqk.all })
      setDone(d)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-h-[92vh] max-w-xl overflow-y-auto">
        {done ? (
          <div className="py-4 text-center" data-testid="domain-bought">
            <div className="mx-auto mb-4 flex size-14 items-center justify-center rounded-full bg-success-soft text-success-strong">
              <Check className="size-7" />
            </div>
            <DialogTitle className="text-xl">{done.status === 'pending' ? 'Almost there!' : `${done.name} is yours!`}</DialogTitle>
            <DialogDescription className="mt-2">
              {done.status === 'pending'
                ? "We're confirming the registration with the registry. This usually takes a few minutes; we'll let you know. If it doesn't go through, the money goes back to your wallet."
                : 'Your domain is registered. What would you like to do with it?'}
            </DialogDescription>
            {done.status === 'active' && (
              <div className="mt-6 grid gap-2 text-left sm:grid-cols-2">
                <button
                  type="button"
                  onClick={() => navigate(`/apps/${appId}/domains/${done.id}?setup=email`)}
                  className="rounded-xl border p-4 text-left transition-colors hover:border-primary hover:bg-accent"
                >
                  <Mail className="mb-2 size-5 text-primary" />
                  <div className="font-medium">Send email from it</div>
                  <div className="text-xs text-muted-foreground">Set up SPF, DKIM and DMARC in one click</div>
                </button>
                <button
                  type="button"
                  onClick={() => navigate(`/apps/${appId}/domains/${done.id}?tab=dns`)}
                  className="rounded-xl border p-4 text-left transition-colors hover:border-primary hover:bg-accent"
                >
                  <Globe className="mb-2 size-5 text-primary" />
                  <div className="font-medium">Connect a website</div>
                  <div className="text-xs text-muted-foreground">Point it to your site, or forward it</div>
                </button>
              </div>
            )}
            <Button variant="ghost" className="mt-4" onClick={onClose}>
              Done
            </Button>
          </div>
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>Get {offer.domain}</DialogTitle>
              <DialogDescription>Paid from your wallet. You can switch auto-renew off any time.</DialogDescription>
            </DialogHeader>

            <div className="space-y-5">
              <div className="rounded-xl border bg-muted/30 p-4">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="text-lg font-semibold">{offer.domain}</div>
                    <ul className="mt-2 space-y-1 text-sm text-muted-foreground">
                      <li className="flex items-center gap-2">
                        <ShieldCheck className="size-4 text-success-strong" />
                        {offer.privacy ? 'WHOIS privacy: free, hides your details' : 'WHOIS privacy: not offered for this extension'}
                      </li>
                      <li className="flex items-center gap-2">
                        <Globe className="size-4 text-success-strong" /> DNS managed here, email set-up in one click
                      </li>
                      <li className="flex items-center gap-2">
                        <Lock className="size-4 text-success-strong" /> Transfer lock on
                      </li>
                    </ul>
                  </div>
                  <Select value={String(years)} onChange={(e) => setYears(Number(e.target.value))} aria-label="Term" className="w-32">
                    {[1, 2, 3, 4, 5]
                      .filter((y) => y >= offer.min_years)
                      .map((y) => (
                        <option key={y} value={y}>
                          {y} year{y > 1 ? 's' : ''}
                        </option>
                      ))}
                  </Select>
                </div>
                <label className="mt-4 flex cursor-pointer items-start gap-2 text-sm">
                  <input type="checkbox" className="mt-0.5" checked={autoRenew} onChange={(e) => setAutoRenew(e.target.checked)} />
                  <span>
                    <span className="font-medium">Auto-renew from my wallet</span>
                    <span className="block text-xs text-muted-foreground">
                      {money(offer.renew_price, offer.currency)}/year, {status.renew_days_before} days before it expires. We remind you 30, 7 and 1 days before.
                    </span>
                  </span>
                </label>
              </div>

              <div>
                <div className="mb-2 flex items-center justify-between">
                  <h3 className="text-sm font-semibold">Domain owner</h3>
                  {status.contact && (
                    <Button variant="link" size="sm" className="h-auto p-0" onClick={() => setEditing((v) => !v)}>
                      {editing ? 'Use saved details' : 'Edit'}
                    </Button>
                  )}
                </div>
                {!editing && status.contact ? (
                  <div className="rounded-xl border p-3 text-sm">
                    <div className="font-medium">
                      {status.contact.first_name} {status.contact.last_name}
                      {status.contact.organization ? ` · ${status.contact.organization}` : ''}
                    </div>
                    <div className="text-muted-foreground">
                      {status.contact.email} · {status.contact.phone}
                    </div>
                    <div className="text-muted-foreground">
                      {status.contact.city}, {status.contact.state}, {status.contact.country}
                    </div>
                  </div>
                ) : (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <Field htmlFor="dc-f1" label="First name">
                      <Input id="dc-f1" value={contact.first_name} onChange={set('first_name')} autoComplete="given-name" />
                    </Field>
                    <Field htmlFor="dc-f2" label="Last name">
                      <Input id="dc-f2" value={contact.last_name} onChange={set('last_name')} autoComplete="family-name" />
                    </Field>
                    <Field htmlFor="dc-f3" label="Business name (optional)" className="sm:col-span-2">
                      <Input id="dc-f3" value={contact.organization ?? ''} onChange={set('organization')} autoComplete="organization" />
                    </Field>
                    <Field htmlFor="dc-f4" label="Email">
                      <Input id="dc-f4" type="email" value={contact.email} onChange={set('email')} autoComplete="email" />
                    </Field>
                    <Field htmlFor="dc-f5" label="Phone" hint="With country code, like +91 98765 43210">
                      <Input id="dc-f5" value={contact.phone} onChange={set('phone')} autoComplete="tel" placeholder="+91 98765 43210" />
                    </Field>
                    <Field htmlFor="dc-f6" label="Address" className="sm:col-span-2">
                      <Input id="dc-f6" value={contact.address1} onChange={set('address1')} autoComplete="address-line1" />
                    </Field>
                    <Field htmlFor="dc-f7" label="City">
                      <Input id="dc-f7" value={contact.city} onChange={set('city')} autoComplete="address-level2" />
                    </Field>
                    <Field htmlFor="dc-f8" label="State">
                      <Input id="dc-f8" value={contact.state} onChange={set('state')} autoComplete="address-level1" />
                    </Field>
                    <Field htmlFor="dc-f9" label="PIN / postal code">
                      <Input id="dc-f9" value={contact.postal_code} onChange={set('postal_code')} autoComplete="postal-code" />
                    </Field>
                    <Field htmlFor="dc-f10" label="Country">
                      <Select id="dc-f10" value={contact.country} onChange={set('country')}>
                        {ALL_COUNTRIES.map((c) => (
                          <option key={c.code} value={c.code}>
                            {c.name}
                          </option>
                        ))}
                      </Select>
                    </Field>
                    <p className="text-xs text-muted-foreground sm:col-span-2">
                      Registries need the owner's real details. {offer.privacy ? 'WHOIS privacy keeps them out of public lookups.' : ''} We save them for your next domain.
                    </p>
                  </div>
                )}
              </div>

              <div className="flex items-center justify-between rounded-xl border p-4">
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Wallet className="size-4" /> Wallet: {money(status.wallet_available, status.currency)}
                </div>
                <div className="text-right">
                  <div className="text-xs text-muted-foreground">Total today</div>
                  <div className="text-xl font-bold">{money(total, offer.currency)}</div>
                </div>
              </div>
              {short && (
                <p className="rounded-lg bg-warning-soft p-3 text-sm text-warning-strong">
                  Your wallet is short by {money(total - status.wallet_available, status.currency)}.{' '}
                  <Link to={billingUrl} className="font-medium underline">
                    Add money
                  </Link>{' '}
                  and come back.
                </p>
              )}
              {error && (
                <p role="alert" className="rounded-lg bg-danger-soft p-3 text-sm text-danger-strong">
                  {error}
                </p>
              )}
            </div>

            <DialogFooter>
              <Button variant="ghost" onClick={onClose} disabled={busy}>
                Cancel
              </Button>
              <Button onClick={pay} loading={busy} disabled={short} data-testid="pay-domain">
                Pay {money(total, offer.currency)} from wallet
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
