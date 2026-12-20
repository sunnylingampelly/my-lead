/** White label (Agency plan): the agency's brand (name, logos, favicon, colour, support contact) and its own address
 * for the app (custom domains verified over DNS). services/agency/brand.py and services/agency/domains.py. */
import { useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { CheckCircle2, Copy, ExternalLink, Globe, Palette, RefreshCw, Trash2, Upload, X } from 'lucide-react'
import { agencyApi, aqk, type AgencyDomain, type BrandImageKind, type BrandSettings, useBrand, useDomains } from '@/api/agency'
import { errorMessage } from '@/api/client'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, Input } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { timeAgo } from '@/lib/utils'

export function WhiteLabelPage() {
  const { orgId = '' } = useParams()
  const { org, canOrg } = useWorkspace()
  const allowed = !!org?.is_agency && canOrg('agency.read')
  const brand = useBrand(orgId, allowed)

  if (org && !allowed) {
    return (
      <div className="mx-auto max-w-4xl">
        <PageHeader title="Brand & domain" />
        <Card>
          <EmptyState
            icon={Palette}
            title={org.is_agency ? "You don't have access to the agency's brand" : 'White label is part of the Agency plan'}
            description="Show your agency's name, logo and colours instead of Lead Orbit, on your own address like crm.youragency.com."
            action={
              !org.is_agency && canOrg('billing.read') ? (
                <Button asChild>
                  <Link to={`/orgs/${orgId}/billing`}>See the Agency plan</Link>
                </Button>
              ) : undefined
            }
          />
        </Card>
      </div>
    )
  }

  const canManage = canOrg('agency.manage')
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <PageHeader
        title="Brand & domain"
        description="Your team, your clients and their customers see your agency's brand instead of Lead Orbit on your own address."
      />
      {brand.isLoading ? (
        <Card>
          <LoadingRows rows={4} />
        </Card>
      ) : brand.isError || !brand.data ? (
        <ErrorState error={brand.error} onRetry={() => brand.refetch()} />
      ) : (
        <>
          <BrandCard orgId={orgId} b={brand.data} canManage={canManage} />
          <DomainsCard orgId={orgId} canManage={canManage} />
        </>
      )}
    </div>
  )
}

const COLOR = /^#[0-9a-fA-F]{6}$/

function BrandCard({ orgId, b, canManage }: { orgId: string; b: BrandSettings; canManage: boolean }) {
  const qc = useQueryClient()
  const [name, setName] = useState(b.name)
  const [color, setColor] = useState(b.primary_color)
  const [email, setEmail] = useState(b.support_email ?? '')
  const [url, setUrl] = useState(b.support_url ?? '')
  const [busy, setBusy] = useState(false)
  const errors = {
    name: name.trim().length < 2 ? "Enter your agency's name." : undefined,
    color: !COLOR.test(color) ? 'Use a colour like #4f46e5.' : undefined,
    email: email.trim() && !/^\S+@\S+\.\S+$/.test(email.trim()) ? 'Enter a valid email, or leave it blank.' : undefined,
    url: url.trim() && !/^https?:\/\/\S+\.\S+$/.test(url.trim()) ? 'Start the address with https://' : undefined,
  }

  const save = async () => {
    if (Object.values(errors).some(Boolean)) return
    setBusy(true)
    try {
      const d = await agencyApi.updateBrand(orgId, {
        name: name.trim(),
        primary_color: color,
        support_email: email.trim() || null,
        support_url: url.trim() || null,
      })
      qc.setQueryData(aqk.brand(orgId), d)
      toast.success('Brand saved')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Brand</CardTitle>
        <CardDescription>Shown on your own address: the sign-in page, the app, client reports, emails, forms and booking pages.</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="space-y-5"
          onSubmit={(e) => {
            e.preventDefault()
            void save()
          }}
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Agency name" htmlFor="brand-name" error={errors.name}>
              <Input id="brand-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={80} disabled={!canManage} />
            </Field>
            <Field label="Brand colour" htmlFor="brand-color" error={errors.color} hint="Buttons, links and highlights.">
              <div className="flex gap-2">
                <input
                  type="color"
                  aria-label="Pick the brand colour"
                  value={COLOR.test(color) ? color : '#4f46e5'}
                  onChange={(e) => setColor(e.target.value)}
                  disabled={!canManage}
                  className="h-9 w-12 cursor-pointer rounded-md border bg-background p-1"
                />
                <Input id="brand-color" value={color} onChange={(e) => setColor(e.target.value.trim())} maxLength={7} disabled={!canManage} />
              </div>
            </Field>
            <Field label="Support email (optional)" htmlFor="brand-email" error={errors.email} hint="Replies to report emails go here.">
              <Input id="brand-email" type="email" placeholder="support@youragency.com" value={email} onChange={(e) => setEmail(e.target.value)} disabled={!canManage} />
            </Field>
            <Field label="Help page (optional)" htmlFor="brand-url" error={errors.url}>
              <Input id="brand-url" placeholder="https://youragency.com/help" value={url} onChange={(e) => setUrl(e.target.value)} disabled={!canManage} />
            </Field>
          </div>

          <div className="grid gap-4 sm:grid-cols-3">
            <ImageSlot orgId={orgId} kind="logo" label="Logo" hint="For light backgrounds. PNG, JPG or WebP, up to 2 MB." url={b.logo_url} canManage={canManage} />
            <ImageSlot orgId={orgId} kind="logo_dark" label="Logo on dark" hint="For the dark sidebar. Optional." url={b.logo_dark_url} dark canManage={canManage} />
            <ImageSlot orgId={orgId} kind="favicon" label="Favicon" hint="Square, for the browser tab. PNG or ICO." url={b.favicon_url} canManage={canManage} />
          </div>

          {canManage && (
            <div className="flex justify-end">
              <Button type="submit" loading={busy}>
                Save brand
              </Button>
            </div>
          )}
        </form>
      </CardContent>
    </Card>
  )
}

function ImageSlot({
  orgId,
  kind,
  label,
  hint,
  url,
  dark,
  canManage,
}: {
  orgId: string
  kind: BrandImageKind
  label: string
  hint: string
  url: string | null
  dark?: boolean
  canManage: boolean
}) {
  const qc = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)

  const run = async (fn: () => Promise<BrandSettings>) => {
    setBusy(true)
    try {
      const d = await fn()
      qc.setQueryData(aqk.brand(orgId), (old: BrandSettings | undefined) => (old ? { ...old, [`${kind}_url`]: d[`${kind}_url` as keyof BrandSettings] } : d))
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-2">
      <div className="text-sm font-medium">{label}</div>
      <div className={`flex h-20 items-center justify-center rounded-md border ${dark ? 'bg-sidebar' : 'bg-muted/40'}`}>
        {url ? <img src={url} alt={label} className="max-h-14 max-w-[80%] object-contain" /> : <span className={`text-xs ${dark ? 'text-sidebar-muted' : 'text-muted-foreground'}`}>None</span>}
      </div>
      <p className="text-xs text-muted-foreground">{hint}</p>
      {canManage && (
        <div className="flex gap-1">
          <input
            ref={input}
            type="file"
            accept={kind === 'favicon' ? 'image/png,image/jpeg,image/webp,image/x-icon,.ico' : 'image/png,image/jpeg,image/webp'}
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (f) void run(() => agencyApi.uploadBrandImage(orgId, kind, f))
            }}
          />
          <Button type="button" variant="outline" size="sm" loading={busy} onClick={() => input.current?.click()}>
            <Upload /> {url ? 'Replace' : 'Upload'}
          </Button>
          {url && (
            <Button type="button" variant="ghost" size="sm" onClick={() => void run(() => agencyApi.removeBrandImage(orgId, kind))} aria-label={`Remove ${label}`}>
              <X />
            </Button>
          )}
        </div>
      )}
    </div>
  )
}

const STATUS: Record<AgencyDomain['status'], { label: string; variant: 'success' | 'warning' | 'destructive' | 'secondary' }> = {
  active: { label: 'Live', variant: 'success' },
  pending: { label: 'Waiting for DNS', variant: 'warning' },
  failed: { label: 'Not pointing here', variant: 'destructive' },
  suspended: { label: 'Suspended', variant: 'destructive' },
}

function DomainsCard({ orgId, canManage }: { orgId: string; canManage: boolean }) {
  const qc = useQueryClient()
  const q = useDomains(orgId)
  const [domain, setDomain] = useState('')
  const [busy, setBusy] = useState<string | null>(null)

  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: aqk.domains(orgId) }), qc.invalidateQueries({ queryKey: aqk.brand(orgId) })])

  const add = async () => {
    if (!domain.trim()) return
    setBusy('add')
    try {
      await agencyApi.addDomain(orgId, domain.trim())
      setDomain('')
      await refresh()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  const check = async (d: AgencyDomain) => {
    setBusy(d.id)
    try {
      const r = await agencyApi.checkDomain(orgId, d.id)
      await refresh()
      if (r.status === 'active') toast.success(r.live ? `${r.domain} is live` : `${r.domain} is verified. It goes live within a few minutes.`)
      else toast.info(r.error ?? 'Not ready yet')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  const remove = async (d: AgencyDomain) => {
    if (!window.confirm(`Remove ${d.domain}? People using it will need to sign in on the normal address.`)) return
    try {
      await agencyApi.removeDomain(orgId, d.id)
      await refresh()
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }

  const copy = async (v: string) => {
    await navigator.clipboard.writeText(v)
    toast.success('Copied')
  }

  const list = q.data?.domains ?? []
  const full = q.data ? list.length >= q.data.max : false
  return (
    <Card>
      <CardHeader>
        <CardTitle>Your address</CardTitle>
        <CardDescription>Use a subdomain of your own website, like crm.youragency.com. We set up the HTTPS certificate for you once DNS is in place.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        {canManage && !full && (
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              void add()
            }}
          >
            <Input aria-label="Domain" placeholder="crm.youragency.com" value={domain} onChange={(e) => setDomain(e.target.value)} maxLength={253} />
            <Button type="submit" loading={busy === 'add'} disabled={!domain.trim()}>
              Add domain
            </Button>
          </form>
        )}
        {q.isLoading ? (
          <LoadingRows rows={2} />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : list.length === 0 ? (
          <p className="text-sm text-muted-foreground">No domain yet. Until you add one, everyone uses the normal Lead Orbit address.</p>
        ) : (
          list.map((d) => (
            <div key={d.id} className="space-y-3 rounded-lg border p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Globe className="size-4 text-muted-foreground" />
                  <span className="font-medium">{d.domain}</span>
                  {d.status === 'active' && !d.live ? (
                    <Badge variant="secondary">Verified, going live</Badge>
                  ) : (
                    <Badge variant={STATUS[d.status].variant}>
                      {d.status === 'active' && <CheckCircle2 className="mr-1 size-3" />}
                      {STATUS[d.status].label}
                    </Badge>
                  )}
                </div>
                <div className="flex items-center gap-1">
                  {d.status === 'active' && d.live && (
                    <Button asChild variant="outline" size="sm">
                      <a href={d.url} target="_blank" rel="noreferrer">
                        <ExternalLink /> Open
                      </a>
                    </Button>
                  )}
                  {canManage && d.status !== 'suspended' && (
                    <Button variant="outline" size="sm" loading={busy === d.id} onClick={() => void check(d)}>
                      <RefreshCw /> Check now
                    </Button>
                  )}
                  {canManage && (
                    <Button variant="ghost" size="icon" onClick={() => void remove(d)} aria-label={`Remove ${d.domain}`} title="Remove">
                      <Trash2 />
                    </Button>
                  )}
                </div>
              </div>
              {d.error && d.status !== 'active' && <p className="text-sm text-warning-strong">{d.error}</p>}
              {d.status !== 'active' && (
                <div className="space-y-2">
                  <p className="text-sm text-muted-foreground">Add these two records where your domain's DNS is managed (GoDaddy, Cloudflare, Hostinger...). We check every hour.</p>
                  <div className="overflow-x-auto rounded-md border">
                    <table className="w-full text-sm">
                      <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
                        <tr>
                          <th className="px-3 py-2 font-medium">Type</th>
                          <th className="px-3 py-2 font-medium">Name</th>
                          <th className="px-3 py-2 font-medium">Value</th>
                        </tr>
                      </thead>
                      <tbody>
                        {d.records.map((r) => (
                          <tr key={r.type} className="border-t">
                            <td className="px-3 py-2 font-mono text-xs">{r.type}</td>
                            {[r.name, r.value].map((v) => (
                              <td key={v} className="px-3 py-2">
                                <span className="inline-flex items-center gap-1 break-all font-mono text-xs">
                                  {v}
                                  <button type="button" className="rounded p-1 text-muted-foreground hover:bg-muted" onClick={() => void copy(v)} aria-label={`Copy ${v}`}>
                                    <Copy className="size-3" />
                                  </button>
                                </span>
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
              {d.status === 'active' && !d.live && (
                <p className="text-xs text-muted-foreground">
                  Your DNS is right. We're setting up the secure address on our side, which takes a few minutes; this page updates by itself.
                </p>
              )}
              {d.status === 'active' && d.live && d.verified_at && (
                <p className="text-xs text-muted-foreground">
                  Live since {timeAgo(d.verified_at)}. Sign-up there is by invitation only; your clients sign in with the same email and password.
                </p>
              )}
            </div>
          ))
        )}
      </CardContent>
    </Card>
  )
}
