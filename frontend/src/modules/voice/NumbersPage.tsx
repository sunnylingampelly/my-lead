/** Voice → Your numbers: buy a number inside Lead Orbit (KYC on DigiLocker, monthly rent from the wallet), or connect your
 * own Exotel, Plivo or Twilio account. AI agents call from and answer these numbers. */
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { BadgeCheck, Copy, ExternalLink, FlaskConical, Phone, Plus, RefreshCw, Search, ShieldCheck, Trash2 } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { bqk } from '@/api/billing'
import { useVoiceConnections, useVoiceShop, voiceApi, vqk, type ConnectionsMeta, type ShopNumber, type ShopStatus, type VoiceConnection, type YourNumber } from '@/api/voice'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useWorkspace } from '@/hooks/useWorkspace'

/** Plain-language help for each provider: where its keys live, what each one looks like. */
const GUIDE: Record<string, { site: string; url: string; steps: string[]; fields: Record<string, { hint: string; example: string }> }> = {
  exotel: {
    site: 'my.exotel.com',
    url: 'https://my.exotel.com',
    steps: [
      'Sign in to your Exotel dashboard.',
      'Open Settings, then API Settings.',
      'Copy the Account SID, API Key and API Token shown there into the boxes below.',
    ],
    fields: {
      account_sid: { hint: 'Your Exotel account name, shown as "Account SID" on the API Settings page.', example: 'for example yourcompany1' },
      api_key: { hint: 'A long code from the API Settings page, not your email address.', example: 'a long string of letters and numbers' },
      api_token: { hint: 'The secret code next to the API Key, not your Exotel password.', example: 'a long string of letters and numbers' },
    },
  },
  plivo: {
    site: 'console.plivo.com',
    url: 'https://console.plivo.com/dashboard/',
    steps: ['Sign in to the Plivo console.', 'The Overview page shows your Auth ID and Auth Token (click the eye icon to reveal the token).', 'Copy both into the boxes below.'],
    fields: {
      auth_id: { hint: 'Shown as "Auth ID" on the Plivo Overview page.', example: 'starts with MA or SA, for example MAXXXXXXXXXXXXXXXXXX' },
      auth_token: { hint: 'Shown as "Auth Token" next to it. Not your Plivo password.', example: 'a long string of letters and numbers' },
    },
  },
  twilio: {
    site: 'console.twilio.com',
    url: 'https://console.twilio.com/',
    steps: ['Sign in to the Twilio console.', 'Scroll to "Account Info" on the home page.', 'Copy the Account SID and Auth Token (click "Show" to reveal it) into the boxes below.'],
    fields: {
      account_sid: { hint: 'Shown as "Account SID" under Account Info.', example: 'starts with AC, for example ACXXXXXXXXXXXXXXXX' },
      auth_token: { hint: 'Shown as "Auth Token" under Account Info. Not your Twilio password.', example: 'a 32-character code' },
    },
  },
}

const money = (p: { per_minute: number; currency: string }) => (p.currency === 'INR' ? `₹${p.per_minute.toFixed(2)}` : `$${p.per_minute.toFixed(2)}`)

export function NumbersPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const q = useVoiceConnections(appId)
  const write = can('voice.write')
  const [connecting, setConnecting] = useState<VoiceConnection | 'new' | null>(null)
  const meta = q.data?.meta
  const own = (q.data?.items ?? []).filter((c) => !c.managed)
  const bought = (q.data?.items ?? []).find((c) => c.managed) ?? null
  const [tab, setTab] = useState<string | null>(null)
  const current = tab ?? (own.length && !bought ? 'own' : 'buy')

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Voice', to: `/apps/${appId}/voice` }, { label: 'Your numbers' }]}
        title="Your numbers"
        description="The numbers your AI agents call from and answer. Buy one here in a few minutes, or connect a phone provider account you already have."
      />
      {q.isLoading ? (
        <LoadingRows rows={3} />
      ) : q.isError || !q.data || !meta ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <Tabs value={current} onValueChange={setTab}>
          <TabsList>
            <TabsTrigger value="buy" data-testid="voice-tab-buy">Buy a number</TabsTrigger>
            <TabsTrigger value="own" data-testid="voice-tab-own">Connect your own</TabsTrigger>
          </TabsList>
          <TabsContent value="buy">
            <BuyPanel appId={appId} meta={meta} bought={bought} write={write} />
          </TabsContent>
          <TabsContent value="own">
            <div className="grid gap-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <p className="max-w-2xl text-sm text-muted-foreground">
                  Already have an Exotel, Plivo or Twilio account? Connect it and use its numbers; you pay your provider for the calls. Lead Orbit runs the speech
                  and AI for {money(meta.price.IN)} a minute in India and {money(meta.price.US)} a minute in the US, from your wallet.
                  {!meta.live && ' Calls are simulated until live calling is switched on.'}
                </p>
                {write && (
                  <Button onClick={() => setConnecting('new')} data-testid="voice-connect">
                    <Plus /> Connect a provider
                  </Button>
                )}
              </div>
              {own.length === 0 ? (
                <EmptyState
                  icon={Phone}
                  title="No phone provider connected"
                  description="Connect the Exotel, Plivo or Twilio account that holds your numbers. We'll show you where to find the details."
                />
              ) : (
                own.map((c) => <ConnectionCard key={c.id} c={c} meta={meta} write={write} onEdit={() => setConnecting(c)} />)
              )}
            </div>
          </TabsContent>
        </Tabs>
      )}
      {connecting && meta && <ConnectDialog appId={appId} meta={meta} conn={connecting === 'new' ? null : connecting} onClose={() => setConnecting(null)} />}
    </>
  )
}

const inr = (v: number) => `₹${v.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`

/** Buying a number in Lead Orbit: KYC once, then pick a number; rent comes from the wallet every 30 days. */
function BuyPanel({ appId, meta, bought, write }: { appId: string; meta: ConnectionsMeta; bought: VoiceConnection | null; write: boolean }) {
  const [params, setParams] = useSearchParams()
  const back = params.get('kyc') === 'done'
  const s = useVoiceShop(appId, back)
  const qc = useQueryClient()
  useEffect(() => {
    if (back && s.data) {
      if (s.data.kyc_status === 'verified') toast.success('KYC verified. You can buy a number now.')
      void qc.invalidateQueries({ queryKey: vqk.connections(appId) })
      params.delete('kyc')
      setParams(params, { replace: true })
    }
  }, [back, s.data, params, setParams, qc, appId])
  if (s.isLoading) return <LoadingRows rows={2} />
  if (s.isError || !s.data) return <ErrorState error={s.error} onRetry={() => s.refetch()} />
  const shop = s.data
  if (!shop.available) {
    return (
      <EmptyState
        icon={Phone}
        title="Buying numbers here is coming soon"
        description="Meanwhile, connect an Exotel, Plivo or Twilio account you already have under “Connect your own”."
      />
    )
  }
  return (
    <div className="grid gap-4">
      <p className="max-w-3xl text-sm text-muted-foreground">
        Get an Indian number without signing up anywhere else. Lead Orbit buys it for you, and the rent and calls come from your wallet: {money(meta.price.IN)} a minute
        for the AI plus {inr(shop.minute_extra)} a minute for the phone line.
      </p>
      {shop.simulated && (
        <div className="flex items-start gap-2 rounded-lg border border-warning-border bg-warning-soft px-3 py-2.5 text-sm text-warning-strong" data-testid="shop-simulated">
          <FlaskConical className="mt-0.5 size-4 shrink-0" />
          <span>Test mode: the numbers below are made up, KYC is approved at once, and no real number is bought. The wallet is still charged so you can try billing.</span>
        </div>
      )}
      {shop.kyc_status !== 'verified' ? (
        <KycCard appId={appId} shop={shop} write={write} />
      ) : (
        <>
          {bought && bought.numbers.length > 0 && <BoughtNumbers appId={appId} c={bought} meta={meta} write={write} />}
          {write && <NumberSearch appId={appId} />}
        </>
      )}
    </div>
  )
}

function KycCard({ appId, shop, write }: { appId: string; shop: ShopStatus; write: boolean }) {
  const qc = useQueryClient()
  const [type, setType] = useState(shop.business_type ?? 'proprietorship')
  const [busy, setBusy] = useState(false)
  const chosen = shop.business_types.find((t) => t.key === type)
  const start = async () => {
    setBusy(true)
    try {
      const r = await voiceApi(appId).startKyc({ business_type: type })
      if (r.url) {
        window.location.href = r.url
        return
      }
      await qc.invalidateQueries({ queryKey: vqk.shop(appId) })
      await qc.invalidateQueries({ queryKey: vqk.connections(appId) })
      if (r.kyc_status === 'verified') toast.success('KYC verified. You can buy a number now.')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const check = async () => {
    setBusy(true)
    try {
      const r = await voiceApi(appId).shop(true)
      qc.setQueryData([...vqk.shop(appId), false], r)
      toast[r.kyc_status === 'verified' ? 'success' : 'info'](r.kyc_status === 'verified' ? 'KYC verified' : 'Still waiting for the result')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card data-testid="shop-kyc">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ShieldCheck className="size-5 text-primary" /> Step 1: verify your business (KYC)
        </CardTitle>
        <CardDescription>
          Indian rules require every phone number to belong to a verified person or business. It takes about 5 minutes on DigiLocker and you do it once.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        {shop.kyc_status === 'pending' && (
          <p className="rounded-md border bg-muted/40 px-3 py-2">
            We're waiting for your KYC result. If you closed the page before finishing, start again below.
          </p>
        )}
        {shop.kyc_status === 'rejected' && (
          <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-warning-strong">
            Your KYC wasn't approved. Check that the details match your PAN exactly, then try again.
          </p>
        )}
        {write ? (
          <>
            <div className="grid max-w-md gap-4">
              <Field label="You are" htmlFor="kyc-type" hint={chosen ? `You'll need: ${chosen.needs}.` : undefined}>
                <Select id="kyc-type" value={type} onChange={(e) => setType(e.target.value)}>
                  {shop.business_types.map((t) => (
                    <option key={t.key} value={t.key}>
                      {t.label}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => void start()} loading={busy} data-testid="shop-kyc-start">
                <BadgeCheck /> {shop.kyc_status === 'not_started' ? 'Start KYC' : 'Start KYC again'}
              </Button>
              {shop.kyc_status === 'pending' && (
                <Button variant="outline" onClick={() => void check()} disabled={busy}>
                  Check status
                </Button>
              )}
            </div>
            <p className="text-xs text-muted-foreground">
              You'll go to our telecom partner Vobiz's secure page and come back here when done. Lead Orbit doesn't store your PAN or Aadhaar.
            </p>
          </>
        ) : (
          <p className="text-muted-foreground">Someone who can edit voice settings can complete KYC.</p>
        )}
      </CardContent>
    </Card>
  )
}

function NumberSearch({ appId }: { appId: string }) {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [term, setTerm] = useState('')
  const [items, setItems] = useState<ShopNumber[] | null>(null)
  const [loading, setLoading] = useState(false)
  const [buying, setBuying] = useState<ShopNumber | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let off = false
    setLoading(true)
    voiceApi(appId)
      .searchNumbers(term || undefined)
      .then((r) => !off && setItems(r.items))
      .catch((e) => !off && toast.error(errorMessage(e)))
      .finally(() => !off && setLoading(false))
    return () => {
      off = true
    }
  }, [appId, term])
  const buy = async () => {
    if (!buying) return
    setBusy(true)
    try {
      await voiceApi(appId).buyNumber({ number: buying.number })
      await qc.invalidateQueries({ queryKey: vqk.connections(appId) })
      void qc.invalidateQueries({ queryKey: bqk.all })
      toast.success(`${buying.number} is yours`)
      setItems((xs) => (xs ?? []).filter((x) => x.number !== buying.number))
      setBuying(null)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card data-testid="shop-search">
      <CardHeader>
        <CardTitle>Pick a number</CardTitle>
        <CardDescription>Search by digits you'd like in the number, or pick one from the list.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            setTerm(q.replace(/\D/g, ''))
          }}
        >
          <Input aria-label="Digits to search for" inputMode="numeric" placeholder="For example 80 or 2222" value={q} maxLength={12} onChange={(e) => setQ(e.target.value)} />
          <Button type="submit" variant="outline">
            <Search /> Search
          </Button>
        </form>
        {loading && !items ? (
          <LoadingRows rows={3} />
        ) : !items || items.length === 0 ? (
          <p className="text-muted-foreground">No numbers match. Try other digits.</p>
        ) : (
          <ul className="divide-y rounded-md border">
            {items.map((n) => (
              <li key={n.number} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2" data-testid="shop-number">
                <span>
                  <span className="font-mono">{n.number}</span>
                  {n.region && <span className="ml-2 text-muted-foreground">{n.region}</span>}
                </span>
                <span className="flex items-center gap-3">
                  <span className="text-muted-foreground">{inr(n.monthly_price)} / month</span>
                  <Button size="sm" onClick={() => setBuying(n)}>
                    Buy
                  </Button>
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
      <ConfirmDialog
        open={!!buying}
        onOpenChange={(o) => !o && setBuying(null)}
        title={buying ? `Buy ${buying.number}?` : ''}
        description={
          buying
            ? `${inr(buying.monthly_price)} a month from your wallet, charged now and then every 30 days. Release it any time; the current month isn't refunded.`
            : ''
        }
        confirmLabel="Buy number"
        loading={busy}
        onConfirm={() => void buy()}
      />
    </Card>
  )
}

function BoughtNumbers({ appId, c, meta, write }: { appId: string; c: VoiceConnection; meta: ConnectionsMeta; write: boolean }) {
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const act = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true)
    try {
      await fn()
      await qc.invalidateQueries({ queryKey: vqk.connections(appId) })
      void qc.invalidateQueries({ queryKey: bqk.all })
      if (done) toast.success(done)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card data-testid="shop-bought">
      <CardHeader>
        <CardTitle>Numbers you bought</CardTitle>
        <CardDescription>Rent is paid from your wallet every 30 days. If the wallet can't pay, the number is paused, and released after a week.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <thead className="text-xs text-muted-foreground">
              <tr>
                <th className="py-1.5 pr-3 font-medium">Number</th>
                <th className="py-1.5 pr-3 font-medium">Rent</th>
                <th className="py-1.5 pr-3 font-medium">Campaigns call from it</th>
                <th className="py-1.5 pr-3 font-medium">Answered by</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {c.numbers.map((n) => (
                <NumberRow key={n.id} n={n} kinds={meta.kinds[n.country] ?? []} write={write} busy={busy} act={act} rent />
              ))}
            </tbody>
          </table>
        </div>
        <InboundHelp c={c} appId={appId} />
      </CardContent>
    </Card>
  )
}

function ConnectionCard({ c, meta, write, onEdit }: { c: VoiceConnection; meta: ConnectionsMeta; write: boolean; onEdit: () => void }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [adding, setAdding] = useState(false)
  const act = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true)
    try {
      await fn()
      await qc.invalidateQueries({ queryKey: vqk.connections(appId) })
      if (done) toast.success(done)
      setRemoving(false)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const api = voiceApi(appId)
  return (
    <Card data-testid="voice-connection">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          {c.provider_name}
          {c.label && c.label !== c.provider_name && <span className="font-normal text-muted-foreground">{c.label}</span>}
          {c.status === 'active' ? <Badge variant="success">Connected</Badge> : <Badge variant="warning">Needs attention</Badge>}
        </CardTitle>
        <CardDescription>Account {c.account ?? '—'}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        {c.error && <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-warning-strong">{c.error}</p>}
        {c.numbers.length === 0 ? (
          <p className="text-muted-foreground">No numbers yet. Fetch them from {c.provider_name} or add one by hand.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead className="text-xs text-muted-foreground">
                <tr>
                  <th className="py-1.5 pr-3 font-medium">Number</th>
                  <th className="py-1.5 pr-3 font-medium">Type</th>
                  <th className="py-1.5 pr-3 font-medium">Campaigns call from it</th>
                  <th className="py-1.5 pr-3 font-medium">Answered by</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {c.numbers.map((n) => (
                  <NumberRow key={n.id} n={n} kinds={meta.kinds[n.country] ?? []} write={write} busy={busy} act={act} />
                ))}
              </tbody>
            </table>
          </div>
        )}
        <InboundHelp c={c} appId={appId} />
        {write && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void act(async () => {
              const r = await api.syncConnection(c.id)
              toast.success(r.note ?? (r.added ? `Added ${r.added} number${r.added === 1 ? '' : 's'}` : 'No new numbers found'))
            })}>
              <RefreshCw /> Fetch numbers
            </Button>
            <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
              <Plus /> Add a number
            </Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void act(() => api.checkConnection(c.id), 'Checked')}>
              Check connection
            </Button>
            <Button size="sm" variant="outline" onClick={onEdit}>
              Update details
            </Button>
            <Button size="sm" variant="ghost" className="text-danger-strong" onClick={() => setRemoving(true)}>
              Disconnect
            </Button>
          </div>
        )}
      </CardContent>
      {adding && <AddNumberDialog appId={appId} c={c} meta={meta} onClose={() => setAdding(false)} />}
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title={`Disconnect ${c.provider_name}?`}
        description="Campaigns stop calling from these numbers and AI agents stop answering them. Your numbers stay in your provider account."
        confirmLabel="Disconnect"
        destructive
        loading={busy}
        onConfirm={() => void act(() => api.disconnect(c.id), 'Disconnected')}
      />
    </Card>
  )
}

function NumberRow({ n, kinds, write, busy, act, rent = false }: {
  n: YourNumber
  kinds: { key: string; label: string }[]
  write: boolean
  busy: boolean
  act: (fn: () => Promise<unknown>, done?: string) => Promise<void>
  /** A number bought in Lead Orbit: show its rent instead of the type, and release instead of remove. */
  rent?: boolean
}) {
  const { app } = useWorkspace()
  const appId = app!.id
  const api = voiceApi(appId)
  const [releasing, setReleasing] = useState(false)
  return (
    <tr className="border-t" data-testid="voice-number">
      <td className="py-2 pr-3">
        <span className="font-mono">{n.number}</span>
        {n.label && <span className="ml-2 text-muted-foreground">{n.label}</span>}
      </td>
      {rent ? (
        <td className="py-2 pr-3">
          {n.monthly_price != null && `${inr(n.monthly_price)} / month`}
          {n.unpaid ? (
            <span className="ml-2 inline-flex items-center gap-2">
              <Badge variant="warning">Paused: rent unpaid</Badge>
              {write && (
                <Button size="sm" variant="outline" disabled={busy} onClick={() => void act(() => api.payNumber(n.id), 'Paid. The number works again.')}>
                  Pay now
                </Button>
              )}
            </span>
          ) : (
            n.paid_until && <span className="ml-2 text-xs text-muted-foreground">paid until {new Date(n.paid_until).toLocaleDateString()}</span>
          )}
        </td>
      ) : (
      <td className="py-2 pr-3">
        {write && kinds.length > 1 ? (
          <Select aria-label="Number type" value={n.kind} disabled={busy} onChange={(e) => void act(() => api.updateNumber(n.id, { kind: e.target.value }), 'Saved')}>
            {kinds.map((k) => (
              <option key={k.key} value={k.key}>
                {k.label}
              </option>
            ))}
          </Select>
        ) : (
          n.kind_label
        )}
      </td>
      )}
      <td className="py-2 pr-3">
        <input
          type="checkbox"
          aria-label="Campaigns call from this number"
          className="size-4 accent-primary"
          checked={n.outbound}
          disabled={!write || busy}
          onChange={(e) => void act(() => api.updateNumber(n.id, { outbound: e.target.checked }), e.target.checked ? 'Campaigns can call from it' : 'Campaigns won’t call from it')}
        />
      </td>
      <td className="py-2 pr-3">
        {n.inbound ? (
          <Link to={`/apps/${appId}/voice/receptionist`} className="hover:underline">
            {n.inbound.name}
            {n.inbound.status !== 'active' && ' (paused)'}
          </Link>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
      <td className="py-2 text-right">
        {write && (
          <Button size="icon" variant="ghost" aria-label={rent ? `Release ${n.number}` : `Remove ${n.number}`} disabled={busy}
            onClick={() => (rent ? setReleasing(true) : void act(() => api.removeNumber(n.id), 'Number removed'))}>
            <Trash2 />
          </Button>
        )}
        {rent && (
          <ConfirmDialog
            open={releasing}
            onOpenChange={setReleasing}
            title={`Release ${n.number}?`}
            description="The number stops calling and answering, and you won't be charged for it again. The current month isn't refunded, and you may not get this number back."
            confirmLabel="Release number"
            destructive
            loading={busy}
            onConfirm={() => void act(() => api.removeNumber(n.id), 'Number released').then(() => setReleasing(false))}
          />
        )}
      </td>
    </tr>
  )
}

function InboundHelp({ c, appId }: { c: VoiceConnection; appId: string }) {
  if (c.provider !== 'exotel') {
    return (
      <p className="text-muted-foreground">
        To have an AI agent answer one of these numbers, set it up in <Link to={`/apps/${appId}/voice/receptionist`} className="underline">AI receptionist</Link>. Lead Orbit points the number at your agent in{' '}
        {c.provider_name} for you.
      </p>
    )
  }
  return (
    <div className="grid gap-1.5">
      <p className="text-muted-foreground">
        To have an AI agent answer an ExoPhone, add a Voicebot applet to its call flow in Exotel and paste this private address into it. Then choose the agent in{' '}
        <Link to={`/apps/${appId}/voice/receptionist`} className="underline">AI receptionist</Link>.
      </p>
      {c.inbound_url ? (
        <div className="flex items-center gap-2">
          <code className="min-w-0 flex-1 truncate rounded-md border bg-muted px-2 py-1.5 text-xs">{c.inbound_url}</code>
          <Button size="sm" variant="outline" onClick={() => void navigator.clipboard?.writeText(c.inbound_url ?? '').then(() => toast.success('Address copied'))}>
            <Copy /> Copy
          </Button>
        </div>
      ) : (
        <p className="text-muted-foreground">Someone who can edit voice settings can copy the address here. Keep it private.</p>
      )}
    </div>
  )
}

function ConnectDialog({ appId, meta, conn, onClose }: { appId: string; meta: ConnectionsMeta; conn: VoiceConnection | null; onClose: () => void }) {
  const qc = useQueryClient()
  const [provider, setProvider] = useState<string>(conn?.provider ?? meta.providers[0]?.key ?? 'exotel')
  const [label, setLabel] = useState(conn?.label ?? '')
  const [region, setRegion] = useState(conn?.region ?? '')
  const [creds, setCreds] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const p = meta.providers.find((x) => x.key === provider)
  const guide = GUIDE[provider]
  const save = async () => {
    setBusy(true)
    try {
      const api = voiceApi(appId)
      const body = { label: label || null, credentials: creds, region: p?.regions ? region || p.regions[0] : null }
      const out = conn ? await api.updateConnection(conn.id, body) : await api.connect({ provider, ...body })
      await qc.invalidateQueries({ queryKey: vqk.connections(appId) })
      toast.success(conn ? 'Saved' : `${out.provider_name} connected${out.numbers.length ? ` with ${out.numbers.length} number${out.numbers.length === 1 ? '' : 's'}` : ''}`)
      onClose()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-md overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{conn ? `Update ${conn.provider_name} details` : 'Connect a phone provider'}</DialogTitle>
          <DialogDescription>
            {conn ? 'Paste the current details, for example after you change your token.' : 'Lead Orbit checks the details with your provider and stores them encrypted.'}
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-4">
          {!conn && (
            <Field label="Provider" htmlFor="vc-provider">
              <Select id="vc-provider" value={provider} onChange={(e) => { setProvider(e.target.value); setCreds({}) }}>
                {meta.providers.map((x) => (
                  <option key={x.key} value={x.key}>
                    {x.name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          {guide && (
            <div className="rounded-lg border bg-muted/40 px-3 py-2.5 text-sm" data-testid="voice-connect-guide">
              <p className="font-medium">Where to find these</p>
              <ol className="mt-1.5 list-decimal space-y-0.5 pl-5 text-muted-foreground">
                {guide.steps.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ol>
              <a href={guide.url} target="_blank" rel="noopener noreferrer" className="mt-2 inline-flex items-center gap-1 text-primary underline-offset-2 hover:underline">
                Open {guide.site} <ExternalLink className="size-3.5" />
              </a>
              <p className="mt-2 text-xs text-muted-foreground">These are codes from your {p?.name} account, not the email and password you sign in with.</p>
            </div>
          )}
          {p?.fields.map((f) => (
            <Field key={f.key} label={f.label} htmlFor={`vc-${f.key}`} hint={guide?.fields[f.key]?.hint}>
              <Input
                id={`vc-${f.key}`}
                name={`vc-${provider}-${f.key}`}
                type={f.secret ? 'password' : 'text'}
                autoComplete={f.secret ? 'new-password' : 'off'}
                data-1p-ignore
                data-lpignore="true"
                spellCheck={false}
                placeholder={guide?.fields[f.key]?.example}
                value={creds[f.key] ?? ''}
                onChange={(e) => setCreds({ ...creds, [f.key]: e.target.value.trim() })}
              />
            </Field>
          ))}
          {p?.regions && (
            <Field label="Exotel region" htmlFor="vc-region" hint="Pick India if you signed up with Exotel in India (most accounts). Singapore is for accounts outside India.">
              <Select id="vc-region" value={region || p.regions[0]} onChange={(e) => setRegion(e.target.value)}>
                {p.regions.map((r) => (
                  <option key={r} value={r}>
                    {r === 'api.in.exotel.com' ? 'India (Mumbai)' : 'Singapore'}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label="Name (optional)" htmlFor="vc-label">
            <Input id="vc-label" value={label} maxLength={80} placeholder={p?.name} onChange={(e) => setLabel(e.target.value)} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => void save()} loading={busy} disabled={!p || p.fields.some((f) => !creds[f.key])} data-testid="voice-connect-save">
            {conn ? 'Save' : 'Connect'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function AddNumberDialog({ appId, c, meta, onClose }: { appId: string; c: VoiceConnection; meta: ConnectionsMeta; onClose: () => void }) {
  const qc = useQueryClient()
  const [number, setNumber] = useState('')
  const [kind, setKind] = useState('')
  const [label, setLabel] = useState('')
  const [busy, setBusy] = useState(false)
  const country = number.replace(/\s/g, '').startsWith('+91') ? 'IN' : number.startsWith('+1') ? 'US' : null
  const kinds = country ? meta.kinds[country] ?? [] : []
  const chosen = kind && kinds.some((k) => k.key === kind) ? kind : country === 'IN' ? 'exophone' : country === 'US' ? 'local' : ''
  const save = async () => {
    setBusy(true)
    try {
      await voiceApi(appId).addNumber(c.id, { number, kind: chosen || null, label: label || null })
      await qc.invalidateQueries({ queryKey: vqk.connections(appId) })
      toast.success('Number added')
      onClose()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Add a number</DialogTitle>
          <DialogDescription>A number you already have in your {c.provider_name} account, in India or the US.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4">
          <Field label="Number" htmlFor="vn-number" hint="With the country code, for example +918044556677 or +14155550100.">
            <Input id="vn-number" value={number} maxLength={24} onChange={(e) => setNumber(e.target.value)} />
          </Field>
          {kinds.length > 0 && (
            <Field label="Type" htmlFor="vn-kind" hint="Decides which calls it may place: India's rules allow promotional calls only from 140-series numbers.">
              <Select id="vn-kind" value={chosen} onChange={(e) => setKind(e.target.value)}>
                {kinds.map((k) => (
                  <option key={k.key} value={k.key}>
                    {k.label}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label="Name (optional)" htmlFor="vn-label">
            <Input id="vn-label" value={label} maxLength={80} onChange={(e) => setLabel(e.target.value)} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => void save()} loading={busy} disabled={number.trim().length < 6}>
            Add
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
