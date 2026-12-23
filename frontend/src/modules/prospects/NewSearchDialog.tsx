// "New prospect search": a guided form. Pick a business type and cities with a tap (or type your own), choose who
// to reach and how many, and a live summary shows what will run and what it costs. Extra settings are folded away.
import { type KeyboardEvent, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Building2, CheckCircle2, ChevronDown, CircleAlert, Loader2, MapPin, Plus, Radar, Sparkles, UserRound, Wand2, X } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { type CompanySize, pqk, type ProspectCountry, prospectsApi, type ProspectsMeta, type SearchInput } from '@/api/prospects'
import { Checkbox } from '@/components/audience'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { useWorkspace } from '@/hooks/useWorkspace'
import { formatMoney } from '@/lib/money'
import { cn } from '@/lib/utils'
import { AMOUNTS, CITIES, COUNTRY, INDUSTRIES, PROMPT_EXAMPLES, SIZES } from './searchOptions'
import { productName } from '@/lib/brand'

type Loc = { city: string; country: ProspectCountry }

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
const listText = (xs: string[]) => (xs.length <= 1 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`)

function Step({ n, title, hint, children }: { n: number; title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <div className="flex items-start gap-3">
        <span className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-semibold text-primary-foreground">{n}</span>
        <div>
          <h3 className="font-semibold leading-6">{title}</h3>
          {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
        </div>
      </div>
      <div className="pl-9">{children}</div>
    </section>
  )
}

function Chip({ children, onRemove, label }: { children: React.ReactNode; onRemove: () => void; label: string }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-primary/30 bg-accent py-1 pl-2.5 pr-1 text-xs font-medium text-accent-foreground">
      {children}
      <button type="button" onClick={onRemove} aria-label={label} className="rounded-full p-0.5 hover:bg-primary/15">
        <X className="size-3" />
      </button>
    </span>
  )
}

function Pill({ on, onClick, children, testId }: { on: boolean; onClick: () => void; children: React.ReactNode; testId?: string }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      data-testid={testId}
      className={cn('rounded-full border px-3 py-1.5 text-xs font-medium transition', on ? 'border-primary bg-primary text-primary-foreground shadow-sm' : 'bg-card hover:border-primary/40 hover:bg-muted')}
    >
      {children}
    </button>
  )
}

export function NewSearchDialog({ appId, meta, preset, onClose }: { appId: string; meta: ProspectsMeta; preset?: string[]; onClose: (created: boolean) => void }) {
  const qc = useQueryClient()
  const { app } = useWorkspace()
  const home = (['IN', 'AE', 'US'].includes(app?.default_country ?? '') ? app!.default_country : 'IN') as ProspectCountry
  const [keywords, setKeywords] = useState<string[]>(preset ?? [])
  const [kwText, setKwText] = useState('')
  const [country, setCountry] = useState<ProspectCountry>(home)
  const [locations, setLocations] = useState<Loc[]>([])
  const [cityText, setCityText] = useState('')
  const [titles, setTitles] = useState<string[]>(['Founder', 'Owner', 'CEO'])
  const [max, setMax] = useState(50)
  const [more, setMore] = useState(false)
  const [name, setName] = useState('')
  const [hiring, setHiring] = useState('')
  const [schedule, setSchedule] = useState<SearchInput['schedule']>('manual')
  const [source, setSource] = useState<SearchInput['source']>('auto')
  const [size, setSize] = useState<CompanySize | ''>('')
  const [autoVerify, setAutoVerify] = useState(true)
  const [saving, setSaving] = useState(false)
  const [prompt, setPrompt] = useState('')
  const [reading, setReading] = useState(false)
  const [readNote, setReadNote] = useState<{ text: string; warn: boolean } | null>(null)

  // "Describe it": the server reads the sentence (free rules, AI only for what they miss) and the form is filled.
  const fillFromPrompt = async () => {
    const text = prompt.trim()
    if (!text || reading) return
    setReading(true)
    try {
      const r = await prospectsApi(appId).understand(text)
      if (r.keywords.length) setKeywords(r.keywords.slice(0, 20))
      if (r.locations.length) {
        setLocations(r.locations.slice(0, 10))
        setCountry(r.locations[0].country)
      }
      if (r.titles.length) setTitles(r.titles)
      if (r.count) setMax(AMOUNTS.find((a) => a >= r.count!) ?? 200)
      if (r.size) setSize(r.size)
      if (r.hiring.length) setHiring(r.hiring.join(', '))
      if (r.schedule) setSchedule(r.schedule)
      if (r.size || r.hiring.length || r.schedule) setMore(true)
      setKwText('')
      setCityText('')
      const gaps = r.missing.map((m) => (m === 'keywords' ? 'the type of business' : 'a city')).join(' and ')
      const how = r.method === 'ai' ? `Read with AI${r.charged ? ` (${formatMoney(r.charged.amount, r.charged.currency)} from your wallet)` : ''}` : 'Filled in for free'
      setReadNote(
        gaps
          ? { text: `${how}. We couldn't find ${gaps}: pick it below.`, warn: true }
          : { text: `${how}. Check the details below, then press Find companies.`, warn: false },
      )
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setReading(false)
    }
  }

  const split = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean)
  // Text still in a box counts too: nobody should lose a keyword or city for not pressing Enter.
  const kw = [...new Set([...keywords, ...split(kwText).map((x) => x.toLowerCase())])]
  const locs = [...locations, ...split(cityText).map((city) => ({ city, country }))].filter(
    (l, i, all) => all.findIndex((x) => x.city.toLowerCase() === l.city.toLowerCase() && x.country === l.country) === i,
  )
  const autoName = kw.length && locs.length ? `${cap(kw[0])} in ${locs[0].city}${locs.length > 1 ? ` +${locs.length - 1}` : ''}` : ''
  const valid = kw.length > 0 && locs.length > 0 && locs.length <= 10
  const estimate = useMemo(() => max * meta.prices.company, [max, meta.prices])

  const addKeywords = (s: string) => {
    const add = split(s).map((x) => x.toLowerCase())
    if (add.length) setKeywords((k) => [...new Set([...k, ...add])].slice(0, 20))
    setKwText('')
  }
  const addCities = (s: string) => {
    const add = split(s)
    if (add.length) setLocations((ls) => [...ls, ...add.map((city) => ({ city, country }))].filter((l, i, all) => all.findIndex((x) => x.city.toLowerCase() === l.city.toLowerCase() && x.country === l.country) === i).slice(0, 10))
    setCityText('')
  }
  const onEnter = (fn: (s: string) => void, text: string, clear: () => void) => (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault()
      fn(text)
    } else if (e.key === 'Backspace' && !text) clear()
  }
  const industryOn = (keys: string[]) => keys.every((k) => keywords.includes(k))
  const toggleIndustry = (keys: string[]) => setKeywords((k) => (keys.every((x) => k.includes(x)) ? k.filter((x) => !keys.includes(x)) : [...new Set([...k, ...keys])]))
  const cityOn = (city: string) => locations.some((l) => l.city === city && l.country === country)
  const toggleCity = (city: string) =>
    setLocations((ls) => (ls.some((l) => l.city === city && l.country === country) ? ls.filter((l) => !(l.city === city && l.country === country)) : [...ls, { city, country }].slice(0, 10)))

  const save = async () => {
    setSaving(true)
    try {
      await prospectsApi(appId).createSearch({
        name: (name.trim() || autoName).slice(0, 120),
        criteria: { keywords: kw, locations: locs.map((l) => ({ city: l.city.trim(), country: l.country })), size: size || null, titles, hiring: split(hiring) },
        source,
        max_per_run: max,
        schedule,
        auto_verify: autoVerify,
        run_now: true,
      })
      await qc.invalidateQueries({ queryKey: pqk.all(appId) })
      toast.success('Search started. Companies appear as they are found.')
      onClose(true)
    } catch (e) {
      toast.error(errorMessage(e))
      setSaving(false)
    }
  }

  const missing = !kw.length ? 'Pick a business type to continue' : !locs.length ? 'Pick at least one city to continue' : null
  const mixedCountries = new Set(locs.map((l) => l.country)).size > 1

  return (
    <Dialog open onOpenChange={(o) => !o && onClose(false)}>
      <DialogContent className="max-w-5xl gap-0 overflow-hidden p-0">
        <DialogHeader className="border-b px-6 py-4">
          <DialogTitle className="flex items-center gap-2">
            <Radar className="size-5 text-primary" /> Find new customers
          </DialogTitle>
          <DialogDescription>Tell us who you sell to. {productName()} finds matching businesses, reads their websites and finds the person to contact.</DialogDescription>
        </DialogHeader>
        <div className="grid md:grid-cols-[1fr_320px]">
          <div className="max-h-[70vh] space-y-7 overflow-y-auto px-6 py-5">
            <section className="rounded-xl border border-primary/25 bg-gradient-to-br from-accent/70 via-card to-card p-4" data-testid="search-prompt">
              <label htmlFor="ps-prompt" className="flex items-center gap-2 text-sm font-semibold">
                <Sparkles className="size-4 text-primary" /> Describe who you're looking for
              </label>
              <p className="mt-0.5 text-xs text-muted-foreground">Write it the way you'd say it. We fill in the form below for you to check.</p>
              <Textarea
                id="ps-prompt"
                rows={2}
                maxLength={600}
                className="mt-2.5 resize-none bg-background"
                placeholder="e.g. Dentists and clinics in Pune and Mumbai, reach the owner, 25 companies"
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    void fillFromPrompt()
                  }
                }}
              />
              <div className="mt-2.5 flex flex-wrap items-center gap-2">
                <Button size="sm" onClick={() => void fillFromPrompt()} disabled={!prompt.trim() || reading} data-testid="fill-from-prompt">
                  {reading ? <Loader2 className="animate-spin" /> : <Wand2 />} {reading ? 'Reading…' : 'Fill the form'}
                </Button>
                {!prompt &&
                  PROMPT_EXAMPLES.map((ex) => (
                    <button key={ex} type="button" onClick={() => setPrompt(ex)} className="rounded-full border bg-card px-2.5 py-1 text-[11px] text-muted-foreground transition hover:border-primary/40 hover:text-foreground">
                      {ex}
                    </button>
                  ))}
              </div>
              {readNote && (
                <p className={cn('mt-2.5 flex items-start gap-1.5 text-xs', readNote.warn ? 'text-warning-strong' : 'text-success-strong')} role="status" data-testid="prompt-result">
                  {readNote.warn ? <CircleAlert className="mt-px size-3.5 shrink-0" /> : <CheckCircle2 className="mt-px size-3.5 shrink-0" />}
                  {readNote.text}
                </p>
              )}
            </section>
            <div className="flex items-center gap-3 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              <span className="h-px flex-1 bg-border" /> or choose step by step <span className="h-px flex-1 bg-border" />
            </div>
            <Step n={1} title="What kind of business?" hint="Tap one or more, or type your own.">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" data-testid="industry-grid">
                {INDUSTRIES.map((ind) => {
                  const on = industryOn(ind.keywords)
                  const Icon = ind.icon
                  return (
                    <button
                      key={ind.label}
                      type="button"
                      aria-pressed={on}
                      onClick={() => toggleIndustry(ind.keywords)}
                      className={cn(
                        'flex items-center gap-2 rounded-lg border px-2.5 py-2 text-left text-xs font-medium transition',
                        on ? 'border-primary bg-accent text-accent-foreground ring-1 ring-primary' : 'bg-card hover:border-primary/40 hover:bg-muted',
                      )}
                    >
                      <Icon className={cn('size-4 shrink-0', on ? 'text-primary' : 'text-muted-foreground')} />
                      <span className="leading-tight">{ind.label}</span>
                    </button>
                  )
                })}
              </div>
              <div className="mt-3 flex min-h-10 flex-wrap items-center gap-1.5 rounded-md border bg-background px-2 py-1.5 focus-within:ring-2 focus-within:ring-ring">
                {keywords.map((k) => (
                  <Chip key={k} label={`Remove ${k}`} onRemove={() => setKeywords((x) => x.filter((y) => y !== k))}>
                    {k}
                  </Chip>
                ))}
                <input
                  aria-label="What do they do?"
                  className="min-w-40 flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-muted-foreground"
                  placeholder={keywords.length ? 'Add another…' : 'Or type a business, e.g. dentist, then Enter'}
                  value={kwText}
                  onChange={(e) => setKwText(e.target.value)}
                  onKeyDown={onEnter(addKeywords, kwText, () => setKeywords((k) => k.slice(0, -1)))}
                  onBlur={() => addKeywords(kwText)}
                />
              </div>
            </Step>

            <Step n={2} title="Where are they?" hint="Businesses inside each city's boundary are searched.">
              <div className="mb-3 inline-flex rounded-lg border bg-muted/40 p-0.5" role="group" aria-label="Country">
                {(Object.keys(COUNTRY) as ProspectCountry[]).map((k) => (
                  <button
                    key={k}
                    type="button"
                    aria-pressed={country === k}
                    onClick={() => setCountry(k)}
                    className={cn('rounded-md px-3 py-1 text-xs font-medium transition', country === k ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground')}
                  >
                    {COUNTRY[k]}
                  </button>
                ))}
              </div>
              <div className="flex flex-wrap gap-1.5" data-testid="city-suggestions">
                {CITIES[country].map((c) => (
                  <Pill key={c} on={cityOn(c)} onClick={() => toggleCity(c)}>
                    {c}
                  </Pill>
                ))}
              </div>
              <div className="mt-3 flex min-h-10 flex-wrap items-center gap-1.5 rounded-md border bg-background px-2 py-1.5 focus-within:ring-2 focus-within:ring-ring">
                {locations.map((l) => (
                  <Chip key={`${l.city}-${l.country}`} label={`Remove ${l.city}`} onRemove={() => setLocations((x) => x.filter((y) => y !== l))}>
                    <MapPin className="size-3" />
                    {l.city}
                    {l.country !== country && <span className="opacity-70">· {COUNTRY[l.country]}</span>}
                  </Chip>
                ))}
                <input
                  aria-label="City"
                  className="min-w-40 flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-muted-foreground"
                  placeholder={locations.length ? 'Add another city…' : `Another city in ${COUNTRY[country]}, then Enter`}
                  value={cityText}
                  onChange={(e) => setCityText(e.target.value)}
                  onKeyDown={onEnter(addCities, cityText, () => setLocations((l) => l.slice(0, -1)))}
                  onBlur={() => addCities(cityText)}
                />
              </div>
              {locs.length > 10 && <p className="mt-1 text-xs text-destructive">Up to 10 cities per search.</p>}
            </Step>

            <Step n={3} title="Who do you want to talk to?" hint="People with these titles on the company's own team pages come first. Names are never guessed.">
              <div className="flex flex-wrap gap-1.5">
                {meta.title_presets.map((t) => (
                  <Pill key={t} on={titles.includes(t)} onClick={() => setTitles((x) => (x.includes(t) ? x.filter((y) => y !== t) : [...x, t]))}>
                    {t}
                  </Pill>
                ))}
              </div>
            </Step>

            <Step n={4} title="How many companies?">
              <div className="flex flex-wrap gap-1.5" role="group" aria-label="Companies per run">
                {AMOUNTS.map((n) => (
                  <Pill key={n} on={max === n} onClick={() => setMax(n)} testId={`amount-${n}`}>
                    Up to {n}
                  </Pill>
                ))}
              </div>
            </Step>

            <div className="rounded-lg border">
              <button type="button" onClick={() => setMore((m) => !m)} aria-expanded={more} className="flex w-full items-center justify-between px-4 py-3 text-sm font-medium hover:bg-muted/50">
                More options
                <span className="flex items-center gap-2 text-xs font-normal text-muted-foreground">
                  Name, repeat, company size, hiring, data source
                  <ChevronDown className={cn('size-4 transition', more && 'rotate-180')} />
                </span>
              </button>
              {more && (
                <div className="grid gap-4 border-t px-4 py-4">
                  <Field label="Search name" htmlFor="ps-name" hint="Leave empty to use the suggested name.">
                    <Input id="ps-name" value={name} onChange={(e) => setName(e.target.value)} placeholder={autoName || 'Dentists in Pune'} maxLength={120} />
                  </Field>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Field label="Run" htmlFor="ps-schedule" hint="Repeating searches only add companies you don't have yet.">
                      <Select id="ps-schedule" value={schedule} onChange={(e) => setSchedule(e.target.value as SearchInput['schedule'])}>
                        <option value="manual">Once (run again when I click Run)</option>
                        <option value="daily">Every day</option>
                        <option value="weekly">Every week</option>
                      </Select>
                    </Field>
                    <Field label="Company size" htmlFor="ps-size" hint="Most small businesses don't publish one: they're kept, just ranked lower.">
                      <Select id="ps-size" value={size} onChange={(e) => setSize(e.target.value as CompanySize | '')}>
                        <option value="">Any size</option>
                        {SIZES.map((x) => (
                          <option key={x} value={x}>
                            {x} employees
                          </option>
                        ))}
                      </Select>
                    </Field>
                    <Field label="Hiring for" htmlFor="ps-hiring" hint="Rank companies higher when their site lists these open roles.">
                      <Input id="ps-hiring" value={hiring} onChange={(e) => setHiring(e.target.value)} placeholder="marketing, sales" />
                    </Field>
                    <Field label="Data source" htmlFor="ps-source">
                      <Select id="ps-source" value={source} onChange={(e) => setSource(e.target.value as SearchInput['source'])}>
                        <option value="auto">All free sources (recommended)</option>
                        <option value="osm">OpenStreetMap</option>
                        <option value="wikidata" disabled={meta.live && !meta.sources.wikidata}>
                          Wikidata (larger companies)
                        </option>
                        <option value="overture" disabled={meta.live && !meta.sources.overture}>
                          Overture Maps (local copy){meta.live && !meta.sources.overture ? ': not imported' : ''}
                        </option>
                      </Select>
                    </Field>
                  </div>
                  <label className="flex items-start gap-2 text-sm">
                    <Checkbox checked={autoVerify} onChange={(e) => setAutoVerify(e.target.checked)} aria-label="Check emails automatically" />
                    <span>
                      Check every email found automatically (free)
                      <span className="block text-xs text-muted-foreground">Syntax, disposable providers and the domain's mail servers. Mailboxes are never probed.</span>
                    </span>
                  </label>
                </div>
              )}
            </div>
          </div>

          <aside className="flex flex-col gap-4 border-t bg-muted/30 px-5 py-5 md:border-l md:border-t-0" data-testid="search-summary">
            <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Your search</div>
            <div className="space-y-3 text-sm">
              <div className="flex gap-2.5">
                <Building2 className="mt-0.5 size-4 shrink-0 text-primary" />
                <span className={cn(!kw.length && 'text-muted-foreground')}>{kw.length ? listText(kw.map(cap)) : 'Which businesses?'}</span>
              </div>
              <div className="flex gap-2.5">
                <MapPin className="mt-0.5 size-4 shrink-0 text-primary" />
                <span className={cn(!locs.length && 'text-muted-foreground')}>
                  {locs.length ? listText(locs.map((l) => (mixedCountries || locs.length === 1 ? `${l.city}, ${COUNTRY[l.country]}` : l.city))) + (!mixedCountries && locs.length > 1 ? ` (${COUNTRY[locs[0].country]})` : '') : 'Where?'}
                </span>
              </div>
              <div className="flex gap-2.5">
                <UserRound className="mt-0.5 size-4 shrink-0 text-primary" />
                <span className={cn(!titles.length && 'text-muted-foreground')}>{titles.length ? `Reach the ${listText(titles)}` : 'Anyone named on their site'}</span>
              </div>
              <div className="flex gap-2.5">
                <Sparkles className="mt-0.5 size-4 shrink-0 text-primary" />
                <span>
                  Up to {max} companies{schedule !== 'manual' ? `, ${schedule === 'daily' ? 'every day' : 'every week'}` : ''}
                </span>
              </div>
            </div>
            <div className="rounded-lg border bg-card px-3 py-2.5 text-sm" data-testid="search-estimate">
              {meta.live ? (
                <>
                  <div className="text-xs text-muted-foreground">Costs at most</div>
                  <div className="text-lg font-semibold">{formatMoney(estimate, meta.currency)}</div>
                  <div className="text-xs text-muted-foreground">
                    {formatMoney(meta.prices.company, meta.currency)} per new company found, from your wallet. You only pay for what's found. Email checks are free.
                  </div>
                </>
              ) : (
                <>Sample data: made-up companies, nothing is charged.</>
              )}
            </div>
            <div className="mt-auto space-y-2">
              <Button className="w-full" size="lg" disabled={!valid || saving} onClick={save} data-testid="start-search">
                <Radar /> {saving ? 'Starting…' : 'Find companies'}
              </Button>
              {missing && <p className="text-center text-xs text-muted-foreground">{missing}</p>}
              <Button variant="ghost" className="w-full" onClick={() => onClose(false)}>
                Cancel
              </Button>
            </div>
            <p className="text-[11px] leading-snug text-muted-foreground" data-testid="search-attribution">
              Data: {meta.attribution.join(' · ')}. Websites are read politely (public pages only, robots.txt respected).
            </p>
          </aside>
        </div>
      </DialogContent>
    </Dialog>
  )
}

export function QuickStart({ onPick }: { onPick: (keywords: string[]) => void }) {
  return (
    <div className="mx-auto mt-2 grid max-w-3xl grid-cols-2 gap-2 sm:grid-cols-4" data-testid="quick-start">
      {INDUSTRIES.slice(0, 8).map((ind) => {
        const Icon = ind.icon
        return (
          <button
            key={ind.label}
            type="button"
            onClick={() => onPick(ind.keywords)}
            className="flex flex-col items-center gap-1.5 rounded-lg border bg-card px-3 py-3 text-xs font-medium transition hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-sm"
          >
            <Icon className="size-5 text-primary" />
            {ind.label}
          </button>
        )
      })}
      <button type="button" onClick={() => onPick([])} className="col-span-2 flex items-center justify-center gap-1.5 rounded-lg border border-dashed px-3 py-3 text-xs font-medium text-muted-foreground hover:border-primary/40 hover:text-foreground sm:col-span-4">
        <Plus className="size-4" /> Something else
      </button>
    </div>
  )
}
