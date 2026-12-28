/** One domain: when it expires and renewal (auto-renew from the wallet, renew now), one-click set-ups (email sending,
 * forward to a website, point to a server), the DNS records editor, and nameservers. */
import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  ArrowRightLeft,
  CalendarClock,
  Check,
  Globe,
  Lock,
  Mail,
  Pencil,
  Plus,
  RefreshCw,
  Server,
  ShieldCheck,
  Trash2,
  Unlock,
} from 'lucide-react'
import { errorMessage } from '@/api/client'
import { bqk } from '@/api/billing'
import { domainsApi, dqk, money, useDomain, useDomainDns, type DnsRecord, type DnsRecordIn, type Domain } from '@/api/domains'
import { ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Switch } from '@/modules/ai/components'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn } from '@/lib/utils'
import { DomainPhase } from './DomainsPage'

const fmtDate = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' }) : '-'

const TYPES = [
  { v: 'A', hint: 'Points the name to a server (IPv4 address)' },
  { v: 'AAAA', hint: 'Points the name to a server (IPv6 address)' },
  { v: 'CNAME', hint: 'Makes the name an alias of another host name' },
  { v: 'MX', hint: 'Where email for the domain is delivered' },
  { v: 'TXT', hint: 'Text, for SPF, DMARC and site verification' },
  { v: 'URL301', hint: 'Forwards visitors to another address (301 redirect)' },
  { v: 'CAA', hint: 'Which certificate authorities may issue SSL for the domain' },
  { v: 'NS', hint: 'Hands a subdomain to other nameservers' },
  { v: 'ALIAS', hint: 'Like CNAME, but allowed on the domain itself' },
]
const TTLS = [
  { v: 1800, label: 'Automatic (30 min)' },
  { v: 300, label: '5 minutes' },
  { v: 3600, label: '1 hour' },
  { v: 86400, label: '1 day' },
  { v: 60, label: '1 minute' },
]
const typeLabel = (t: string) => (t === 'URL301' ? 'Redirect' : t === 'URL' ? 'Redirect (302)' : t)

export function DomainDetailPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const { domainId = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const q = useDomain(appId, domainId)
  const write = can('settings.write')
  const tab = params.get('tab') ?? 'overview'
  const d = q.data

  return (
    <>
      <PageHeader
        breadcrumbs={[
          { label: org?.name ?? '' },
          { label: app!.name, to: `/apps/${appId}` },
          { label: 'Domains', to: `/apps/${appId}/domains` },
          { label: d?.name ?? 'Domain' },
        ]}
        title={d?.name ?? 'Domain'}
        description={d ? <DomainPhase d={d} /> : undefined}
        actions={
          d && d.status !== 'pending' && d.phase !== 'lost' && write ? <RenewButton appId={appId} d={d} billingUrl={`/orgs/${org?.id}/billing`} /> : null
        }
      />
      {q.isLoading ? (
        <LoadingRows rows={4} />
      ) : q.isError || !d ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : d.status === 'pending' ? (
        <Card>
          <CardContent className="p-8 text-center">
            <RefreshCw className="mx-auto mb-3 size-8 animate-spin text-primary" />
            <div className="text-lg font-semibold">Confirming {d.name} with the registry</div>
            <p className="mt-1 text-sm text-muted-foreground">This usually takes a few minutes. If it doesn't go through, the money goes back to your wallet automatically.</p>
          </CardContent>
        </Card>
      ) : (
        <Tabs value={tab} onValueChange={(v) => setParams({ tab: v }, { replace: true })}>
          <TabsList>
            <TabsTrigger value="overview">Overview</TabsTrigger>
            <TabsTrigger value="dns">DNS records</TabsTrigger>
            <TabsTrigger value="nameservers">Nameservers</TabsTrigger>
          </TabsList>
          <TabsContent value="overview" className="mt-4">
            <Overview appId={appId} d={d} write={write} />
          </TabsContent>
          <TabsContent value="dns" className="mt-4">
            <DnsTab appId={appId} d={d} write={write} />
          </TabsContent>
          <TabsContent value="nameservers" className="mt-4">
            <NameserversTab appId={appId} d={d} write={write} />
          </TabsContent>
        </Tabs>
      )}
    </>
  )
}

function useRefresh(appId: string, id: string) {
  const qc = useQueryClient()
  return (d?: Domain) => {
    if (d) qc.setQueryData(dqk.one(appId, id), d)
    qc.invalidateQueries({ queryKey: dqk.all(appId) })
  }
}

function RenewButton({ appId, d, billingUrl }: { appId: string; d: Domain; billingUrl: string }) {
  const qc = useQueryClient()
  const refresh = useRefresh(appId, d.id)
  const [open, setOpen] = useState(false)
  const [years, setYears] = useState(1)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const expired = d.status === 'expired'
  const go = async () => {
    setBusy(true)
    setError(null)
    try {
      const nd = await domainsApi(appId).renew(d.id, years)
      refresh(nd)
      qc.invalidateQueries({ queryKey: bqk.all })
      toast.success(`${d.name} renewed until ${fmtDate(nd.expires_at)}`)
      setOpen(false)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <Button variant={expired || d.phase === 'expiring' ? 'default' : 'outline'} onClick={() => setOpen(true)} data-testid="renew-domain">
        <RefreshCw className="size-4" /> {expired ? 'Renew and restore' : 'Renew now'}
      </Button>
      <Dialog open={open} onOpenChange={(o) => !busy && setOpen(o)}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Renew {d.name}</DialogTitle>
            <DialogDescription>
              {expired ? 'It expired, but you can still get it back. ' : `It now expires on ${fmtDate(d.expires_at)}. `}
              The time is added to the current term.
            </DialogDescription>
          </DialogHeader>
          <Field htmlFor="dd-f1" label="Add">
            <Select id="dd-f1" value={String(years)} onChange={(e) => setYears(Number(e.target.value))}>
              {[1, 2, 3, 4, 5].map((y) => (
                <option key={y} value={y}>
                  {y} year{y > 1 ? 's' : ''}
                  {d.renew_price ? ` (about ${money(d.renew_price * y, d.currency)})` : ''}
                </option>
              ))}
            </Select>
          </Field>
          {error && (
            <p role="alert" className="rounded-lg bg-danger-soft p-3 text-sm text-danger-strong">
              {error}{' '}
              {/wallet/i.test(error) && (
                <Link to={billingUrl} className="font-medium underline">
                  Add money
                </Link>
              )}
            </p>
          )}
          <DialogFooter>
            <Button variant="ghost" onClick={() => setOpen(false)} disabled={busy}>
              Cancel
            </Button>
            <Button onClick={go} loading={busy}>
              Pay from wallet
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

function Overview({ appId, d, write }: { appId: string; d: Domain; write: boolean }) {
  const refresh = useRefresh(appId, d.id)
  const [saving, setSaving] = useState<string | null>(null)
  const update = async (body: { auto_renew?: boolean; locked?: boolean }, key: string) => {
    setSaving(key)
    try {
      refresh(await domainsApi(appId).update(d.id, body))
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setSaving(null)
    }
  }
  // How far through its term the domain is, for the bar.
  const total = d.registered_at && d.expires_at ? new Date(d.expires_at).getTime() - new Date(d.registered_at).getTime() : 0
  const usedPct = total > 0 ? Math.min(100, Math.max(0, ((Date.now() - new Date(d.registered_at!).getTime()) / total) * 100)) : 0
  const lost = d.phase === 'lost'

  return (
    <div className="space-y-6">
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardContent className="p-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <CalendarClock className="size-4" /> {d.status === 'expired' ? 'Expired on' : 'Expires on'}
                </div>
                <div className="mt-1 text-2xl font-semibold">{fmtDate(d.expires_at)}</div>
                {d.days_left != null && d.days_left >= 0 && <div className="text-sm text-muted-foreground">{d.days_left} days left</div>}
              </div>
              <div className="text-right text-sm">
                <div className="text-muted-foreground">Renews at</div>
                <div className="font-semibold">{money(d.renew_price, d.currency)}/year</div>
              </div>
            </div>
            <div className="mt-4 h-2 overflow-hidden rounded-full bg-muted">
              <div
                className={cn('h-full rounded-full', d.phase === 'expiring' ? 'bg-warning' : d.status === 'expired' ? 'bg-destructive' : 'bg-primary')}
                style={{ width: `${d.status === 'expired' ? 100 : usedPct}%` }}
              />
            </div>
            <div className="mt-1 flex justify-between text-xs text-muted-foreground">
              <span>Registered {fmtDate(d.registered_at)}</span>
              <span>{fmtDate(d.expires_at)}</span>
            </div>
            {d.renewal_problem && !d.renewal_problem.startsWith('confirming') && (
              <p className="mt-4 rounded-lg bg-warning-soft p-3 text-sm text-warning-strong">{d.renewal_problem}. Top up your wallet, or renew now.</p>
            )}
            {d.status === 'expired' && !lost && (
              <p className="mt-4 rounded-lg bg-danger-soft p-3 text-sm text-danger-strong">
                Websites and email on this domain have stopped. Renew it soon to get it back before someone else can register it.
              </p>
            )}
            {lost && (
              <p className="mt-4 rounded-lg bg-danger-soft p-3 text-sm text-danger-strong">This domain expired too long ago to renew here. Contact support.</p>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardContent className="space-y-5 p-6">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2 font-medium">
                  <RefreshCw className="size-4 text-primary" /> Auto-renew
                </div>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {d.auto_renew && d.auto_renew_on ? `From your wallet on ${fmtDate(d.auto_renew_on)}.` : "Off: you'll get reminders, and renew it yourself."}
                </p>
              </div>
              <Switch
                checked={d.auto_renew}
                onChange={(v) => update({ auto_renew: v }, 'renew')}
                label="Auto-renew"
                disabled={!write || saving === 'renew' || d.status !== 'active'}
                testId="auto-renew"
              />
            </div>
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2 font-medium">
                  {d.locked ? <Lock className="size-4 text-primary" /> : <Unlock className="size-4 text-warning-strong" />} Transfer lock
                </div>
                <p className="mt-0.5 text-xs text-muted-foreground">{d.locked ? 'Nobody can move it to another registrar.' : 'Unlocked: it can be transferred out.'}</p>
              </div>
              <Switch checked={d.locked} onChange={(v) => update({ locked: v }, 'lock')} label="Transfer lock" disabled={!write || saving === 'lock' || d.status !== 'active'} />
            </div>
            <div className="flex items-start gap-2">
              <ShieldCheck className={cn('mt-0.5 size-4', d.privacy ? 'text-success-strong' : 'text-muted-foreground')} />
              <div>
                <div className="font-medium">WHOIS privacy {d.privacy ? 'on' : 'not available'}</div>
                <p className="text-xs text-muted-foreground">
                  {d.privacy ? "Your name, address and phone are hidden from public lookups, free." : "This extension's registry doesn't offer it."}
                </p>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>
      {d.status === 'active' && <QuickSetups appId={appId} d={d} write={write} />}
    </div>
  )
}

function QuickSetups({ appId, d, write }: { appId: string; d: Domain; write: boolean }) {
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [busy, setBusy] = useState<string | null>(null)
  const [redirect, setRedirect] = useState('')
  const [ip, setIp] = useState('')
  const custom = d.custom_nameservers.length > 0
  const run = async (preset: 'email' | 'redirect' | 'website', value?: string) => {
    setBusy(preset)
    try {
      const res = await domainsApi(appId).preset(d.id, preset, value)
      qc.setQueryData(dqk.dns(appId, d.id), { custom_nameservers: [], records: res.records })
      res.done.forEach((m) => toast.success(m))
      if (preset === 'email') toast.message('DNS changes reach the whole internet within about an hour.')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  // Arriving from "Send email from it" right after buying.
  useEffect(() => {
    if (params.get('setup') === 'email' && write && !custom) {
      params.delete('setup')
      setParams(params, { replace: true })
      void run('email')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <div>
      <h2 className="mb-1 text-lg font-semibold">Set it up in one click</h2>
      <p className="mb-3 text-sm text-muted-foreground">
        {custom ? 'This domain uses other nameservers, so set-ups happen there.' : 'We add the right DNS records for you. You can always fine-tune them under DNS records.'}
      </p>
      <div className="grid gap-4 md:grid-cols-3">
        <Card>
          <CardHeader className="pb-3">
            <Mail className="mb-1 size-6 text-primary" />
            <CardTitle className="text-base">Send email from {d.name}</CardTitle>
            <CardDescription>SPF, DKIM and DMARC, so Lead Orbit emails reach the inbox and not spam.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            <Button className="w-full" onClick={() => run('email')} loading={busy === 'email'} disabled={!write || custom} data-testid="setup-email">
              Set up email sending
            </Button>
            <Link to={`/apps/${appId}/email/senders`} className="block text-center text-xs text-primary hover:underline">
              Then add a sender like hello@{d.name}
            </Link>
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-3">
            <ArrowRightLeft className="mb-1 size-6 text-primary" />
            <CardTitle className="text-base">Forward to a website</CardTitle>
            <CardDescription>Send visitors of {d.name} and www to another address.</CardDescription>
          </CardHeader>
          <CardContent className="flex gap-2">
            <Input value={redirect} onChange={(e) => setRedirect(e.target.value)} placeholder="https://yoursite.com" disabled={!write || custom} aria-label="Forward to" />
            <Button variant="outline" onClick={() => run('redirect', redirect.trim())} loading={busy === 'redirect'} disabled={!write || custom || !redirect.trim()}>
              Save
            </Button>
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-3">
            <Server className="mb-1 size-6 text-primary" />
            <CardTitle className="text-base">Connect a website</CardTitle>
            <CardDescription>Point {d.name} and www to your hosting server's IP address.</CardDescription>
          </CardHeader>
          <CardContent className="flex gap-2">
            <Input value={ip} onChange={(e) => setIp(e.target.value)} placeholder="203.0.113.10" disabled={!write || custom} aria-label="Server IP" />
            <Button variant="outline" onClick={() => run('website', ip.trim())} loading={busy === 'website'} disabled={!write || custom || !ip.trim()}>
              Save
            </Button>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

const blank = (): DnsRecordIn => ({ type: 'A', name: '@', value: '', ttl: 1800, priority: 10 })

function RecordForm({ value, onChange, domain }: { value: DnsRecordIn; onChange: (v: DnsRecordIn) => void; domain: string }) {
  const t = TYPES.find((x) => x.v === value.type)
  const placeholder =
    value.type === 'A' ? '203.0.113.10' : value.type === 'AAAA' ? '2001:db8::1' : value.type === 'MX' ? 'mx.zoho.in' : value.type === 'TXT' ? 'v=spf1 include:... ~all' : value.type === 'URL301' ? 'https://yoursite.com' : value.type === 'CAA' ? '0 issue "letsencrypt.org"' : 'target.example.com'
  return (
    <div className="grid gap-3 md:grid-cols-[130px_1fr_2fr_auto_160px]">
      <Field htmlFor="dd-f2" label="Type">
        <Select id="dd-f2" value={value.type} onChange={(e) => onChange({ ...value, type: e.target.value })}>
          {TYPES.map((x) => (
            <option key={x.v} value={x.v}>
              {typeLabel(x.v)}
            </option>
          ))}
        </Select>
      </Field>
      <Field htmlFor="dd-f3" label="Name" hint={`@ is ${domain} itself`}>
        <Input id="dd-f3" value={value.name} onChange={(e) => onChange({ ...value, name: e.target.value })} placeholder="@ or www" />
      </Field>
      <Field htmlFor="dd-f4" label={value.type === 'URL301' ? 'Forward to' : value.type === 'TXT' ? 'Value' : 'Points to'} hint={t?.hint}>
        <Input id="dd-f4" value={value.value} onChange={(e) => onChange({ ...value, value: e.target.value })} placeholder={placeholder} />
      </Field>
      {value.type === 'MX' ? (
        <Field htmlFor="dd-f5" label="Priority">
          <Input id="dd-f5" type="number" className="w-20" value={value.priority ?? 10} onChange={(e) => onChange({ ...value, priority: Number(e.target.value) })} />
        </Field>
      ) : (
        <span className="hidden md:block" />
      )}
      <Field htmlFor="dd-f6" label="TTL">
        <Select id="dd-f6" value={String(value.ttl ?? 1800)} onChange={(e) => onChange({ ...value, ttl: Number(e.target.value) })}>
          {TTLS.map((x) => (
            <option key={x.v} value={x.v}>
              {x.label}
            </option>
          ))}
        </Select>
      </Field>
    </div>
  )
}

function DnsTab({ appId, d, write }: { appId: string; d: Domain; write: boolean }) {
  const qc = useQueryClient()
  const q = useDomainDns(appId, d.id, d.status === 'active')
  const [draft, setDraft] = useState<DnsRecordIn>(blank)
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<DnsRecord | null>(null)
  const [editDraft, setEditDraft] = useState<DnsRecordIn>(blank)
  const [deleting, setDeleting] = useState<DnsRecord | null>(null)
  const [filter, setFilter] = useState('')
  const set = (records: DnsRecord[]) => qc.setQueryData(dqk.dns(appId, d.id), { custom_nameservers: [], records })

  if (d.status !== 'active')
    return <p className="rounded-xl border bg-card p-6 text-sm text-muted-foreground">Renew the domain to change its records.</p>
  if (q.isLoading) return <LoadingRows rows={4} />
  if (q.isError || !q.data) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (q.data.custom_nameservers.length)
    return (
      <Card>
        <CardContent className="p-6 text-sm">
          <div className="font-medium">Records are managed at your other nameservers</div>
          <p className="mt-1 text-muted-foreground">{q.data.custom_nameservers.join(', ')}. Switch back to Lead Orbit's DNS under Nameservers to edit them here.</p>
        </CardContent>
      </Card>
    )

  const add = async () => {
    setAdding(true)
    try {
      set((await domainsApi(appId).addRecord(d.id, draft)).records)
      toast.success('Record added')
      setDraft(blank())
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setAdding(false)
    }
  }
  const save = async () => {
    if (!editing) return
    try {
      set((await domainsApi(appId).updateRecord(d.id, editing.id, editDraft)).records)
      toast.success('Record saved')
      setEditing(null)
    } catch (e) {
      toast.error(errorMessage(e))
      q.refetch()
    }
  }
  const records = q.data.records.filter((r) => !filter || `${r.name} ${r.type} ${r.value}`.toLowerCase().includes(filter.toLowerCase()))

  return (
    <div className="space-y-4">
      {write && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Add a record</CardTitle>
            <CardDescription>Changes usually reach the whole internet within an hour.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <RecordForm value={draft} onChange={setDraft} domain={d.name} />
            <div className="flex justify-end">
              <Button onClick={add} loading={adding} disabled={!draft.value.trim()} data-testid="add-record">
                <Plus className="size-4" /> Add record
              </Button>
            </div>
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader className="flex-row items-center justify-between gap-3 space-y-0 pb-3">
          <CardTitle className="text-base">Records ({q.data.records.length})</CardTitle>
          <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter" className="h-8 w-48" aria-label="Filter records" />
        </CardHeader>
        <CardContent className="p-0">
          <Table>
            <THead>
              <TR>
                <TH className="w-28">Type</TH>
                <TH>Name</TH>
                <TH>Points to</TH>
                <TH className="w-24">TTL</TH>
                <TH className="w-24" />
              </TR>
            </THead>
            <TBody>
              {records.map((r) => (
                <TR key={r.id} data-testid="dns-row">
                  <TD>
                    <Badge variant="outline" className="whitespace-nowrap">
                      {typeLabel(r.type)}
                    </Badge>
                  </TD>
                  <TD className="font-mono text-xs">{r.name}</TD>
                  <TD className="max-w-md break-all font-mono text-xs">
                    {r.type === 'MX' && <span className="mr-1 text-muted-foreground">{r.priority}</span>}
                    {r.value}
                  </TD>
                  <TD className="text-xs text-muted-foreground">{TTLS.find((t) => t.v === r.ttl)?.label.replace(/ \(.*\)/, '') ?? `${r.ttl}s`}</TD>
                  <TD className="text-right">
                    {write && (
                      <div className="flex justify-end gap-1">
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label="Edit record"
                          onClick={() => {
                            setEditing(r)
                            setEditDraft({ type: r.type, name: r.name, value: r.value, ttl: r.ttl, priority: r.priority })
                          }}
                        >
                          <Pencil className="size-4" />
                        </Button>
                        <Button variant="ghost" size="icon" aria-label="Delete record" onClick={() => setDeleting(r)}>
                          <Trash2 className="size-4" />
                        </Button>
                      </div>
                    )}
                  </TD>
                </TR>
              ))}
              {!records.length && (
                <TR>
                  <TD colSpan={5} className="py-8 text-center text-sm text-muted-foreground">
                    No records{filter ? ' match' : ''}.
                  </TD>
                </TR>
              )}
            </TBody>
          </Table>
        </CardContent>
      </Card>

      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>Edit record</DialogTitle>
          </DialogHeader>
          <RecordForm value={editDraft} onChange={setEditDraft} domain={d.name} />
          <DialogFooter>
            <Button variant="ghost" onClick={() => setEditing(null)}>
              Cancel
            </Button>
            <Button onClick={save}>Save</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title="Delete this record?"
        description={deleting ? `${typeLabel(deleting.type)} ${deleting.name} → ${deleting.value}. Anything relying on it stops working.` : ''}
        confirmLabel="Delete"
        destructive
        onConfirm={async () => {
          if (!deleting) return
          try {
            set((await domainsApi(appId).deleteRecord(d.id, deleting.id)).records)
            toast.success('Record deleted')
          } catch (e) {
            toast.error(errorMessage(e))
            q.refetch()
          }
          setDeleting(null)
        }}
      />
    </div>
  )
}

function NameserversTab({ appId, d, write }: { appId: string; d: Domain; write: boolean }) {
  const refresh = useRefresh(appId, d.id)
  const qc = useQueryClient()
  const [mode, setMode] = useState<'ours' | 'custom'>(d.custom_nameservers.length ? 'custom' : 'ours')
  const [list, setList] = useState<string[]>(d.custom_nameservers.length ? d.custom_nameservers : ['', ''])
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    try {
      const nd = await domainsApi(appId).nameservers(d.id, mode === 'ours' ? [] : list.filter((x) => x.trim()))
      refresh(nd)
      qc.invalidateQueries({ queryKey: dqk.dns(appId, d.id) })
      toast.success(mode === 'ours' ? "Using Lead Orbit's DNS" : 'Nameservers saved')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const option = (key: 'ours' | 'custom', title: string, desc: string, Icon: typeof Globe) => (
    <button
      type="button"
      onClick={() => setMode(key)}
      disabled={!write}
      className={cn('flex w-full items-start gap-3 rounded-xl border p-4 text-left transition-colors', mode === key ? 'border-primary bg-accent' : 'hover:bg-muted/40')}
    >
      <Icon className="mt-0.5 size-5 text-primary" />
      <div className="flex-1">
        <div className="font-medium">{title}</div>
        <div className="text-sm text-muted-foreground">{desc}</div>
      </div>
      {mode === key && <Check className="size-5 text-primary" />}
    </button>
  )
  return (
    <Card>
      <CardContent className="space-y-4 p-6">
        {option('ours', "Lead Orbit's DNS (recommended)", 'Edit records here and use the one-click set-ups.', Globe)}
        {option('custom', 'Other nameservers', 'Use your hosting company or Cloudflare to manage the records instead.', Server)}
        {mode === 'custom' && (
          <div className="space-y-2 pl-1">
            {list.map((ns, i) => (
              <div key={i} className="flex gap-2">
                <Input
                  value={ns}
                  onChange={(e) => setList((l) => l.map((x, j) => (j === i ? e.target.value : x)))}
                  placeholder={`ns${i + 1}.example.com`}
                  disabled={!write}
                  aria-label={`Nameserver ${i + 1}`}
                />
                {list.length > 2 && (
                  <Button variant="ghost" size="icon" aria-label="Remove" onClick={() => setList((l) => l.filter((_, j) => j !== i))}>
                    <Trash2 className="size-4" />
                  </Button>
                )}
              </div>
            ))}
            {list.length < 6 && write && (
              <Button variant="link" size="sm" className="h-auto p-0" onClick={() => setList((l) => [...l, ''])}>
                <Plus className="size-3.5" /> Add nameserver
              </Button>
            )}
          </div>
        )}
        {write && (
          <div className="flex justify-end">
            <Button onClick={save} loading={busy}>
              Save
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
