/** Voice → Your numbers: the business connects its own Exotel, Plivo or Twilio account; AI agents call from and answer its numbers. */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Copy, Phone, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { useVoiceConnections, voiceApi, vqk, type ConnectionsMeta, type VoiceConnection, type YourNumber } from '@/api/voice'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'

const money = (p: { per_minute: number; currency: string }) => (p.currency === 'INR' ? `₹${p.per_minute.toFixed(2)}` : `$${p.per_minute.toFixed(2)}`)

export function NumbersPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const q = useVoiceConnections(appId)
  const write = can('voice.write')
  const [connecting, setConnecting] = useState<VoiceConnection | 'new' | null>(null)
  const meta = q.data?.meta

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Voice', to: `/apps/${appId}/voice` }, { label: 'Your numbers' }]}
        title="Your numbers"
        description="Connect your own Exotel, Plivo or Twilio account. Your AI agents call from your numbers and answer calls to them."
        actions={
          write && (
            <Button onClick={() => setConnecting('new')} data-testid="voice-connect">
              <Plus /> Connect a provider
            </Button>
          )
        }
      />
      {q.isLoading ? (
        <LoadingRows rows={3} />
      ) : q.isError || !q.data || !meta ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <div className="grid gap-4">
          <p className="text-sm text-muted-foreground">
            Buy numbers from your provider and pay them for the calls. Lead Orbit runs the speech and AI for {money(meta.price.IN)} a minute in India and{' '}
            {money(meta.price.US)} a minute in the US, from your wallet.
            {!meta.live && ' Calls are simulated until live calling is switched on.'}
          </p>
          {q.data.items.length === 0 ? (
            <EmptyState
              icon={Phone}
              title="No phone provider connected"
              description="Connect the Exotel, Plivo or Twilio account that holds your numbers. You'll find the details in your provider's dashboard."
            />
          ) : (
            q.data.items.map((c) => <ConnectionCard key={c.id} c={c} meta={meta} write={write} onEdit={() => setConnecting(c)} />)
          )}
        </div>
      )}
      {connecting && meta && <ConnectDialog appId={appId} meta={meta} conn={connecting === 'new' ? null : connecting} onClose={() => setConnecting(null)} />}
    </>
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

function NumberRow({ n, kinds, write, busy, act }: {
  n: YourNumber
  kinds: { key: string; label: string }[]
  write: boolean
  busy: boolean
  act: (fn: () => Promise<unknown>, done?: string) => Promise<void>
}) {
  const { app } = useWorkspace()
  const appId = app!.id
  const api = voiceApi(appId)
  return (
    <tr className="border-t" data-testid="voice-number">
      <td className="py-2 pr-3">
        <span className="font-mono">{n.number}</span>
        {n.label && <span className="ml-2 text-muted-foreground">{n.label}</span>}
      </td>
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
          <Button size="icon" variant="ghost" aria-label={`Remove ${n.number}`} disabled={busy} onClick={() => void act(() => api.removeNumber(n.id), 'Number removed')}>
            <Trash2 />
          </Button>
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
      <DialogContent className="max-w-md">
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
          {p?.fields.map((f) => (
            <Field key={f.key} label={f.label} htmlFor={`vc-${f.key}`}>
              <Input
                id={`vc-${f.key}`}
                type={f.secret ? 'password' : 'text'}
                autoComplete="off"
                value={creds[f.key] ?? ''}
                onChange={(e) => setCreds({ ...creds, [f.key]: e.target.value.trim() })}
              />
            </Field>
          ))}
          {p?.regions && (
            <Field label="Exotel region" htmlFor="vc-region" hint="India accounts use the India region.">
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
