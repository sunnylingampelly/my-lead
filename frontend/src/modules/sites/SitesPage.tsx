/** Websites & domains → Websites: the workspace's websites, and "Create website" (template + free address). Each
 * website opens in the editor (SiteEditorPage). */
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { Check, ExternalLink, Globe, LayoutTemplate, Loader2, Pencil, Plus, X } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { sitesApi, sqk, useSites, useSiteTemplates, type Site, type SiteTemplate } from '@/api/sites'
import { ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn } from '@/lib/utils'

export function siteLink(s: Site) {
  return s.status === 'published' ? s.preview_url || s.url : null
}

export function SiteStatus({ s }: { s: Site }) {
  if (s.status !== 'published') return <Badge variant="secondary">Draft</Badge>
  if (s.has_changes) return <Badge variant="warning">Live · unpublished changes</Badge>
  return <Badge variant="success">Live</Badge>
}

/** A small drawing of the site: its colour, name and nav, like a browser tab. */
function Thumb({ s }: { s: Site }) {
  const primary = s.theme.primary || '#4f46e5'
  return (
    <div className="overflow-hidden rounded-t-xl border-b bg-white">
      <div className="flex items-center gap-1.5 border-b bg-slate-50 px-3 py-2">
        <span className="size-2 rounded-full bg-red-300" />
        <span className="size-2 rounded-full bg-amber-300" />
        <span className="size-2 rounded-full bg-emerald-300" />
        <span className="ml-2 truncate rounded bg-white px-2 py-0.5 text-[11px] text-slate-500 ring-1 ring-slate-200">{s.custom_domain || s.address}</span>
      </div>
      <div className="h-36 px-5 py-4" style={{ background: `linear-gradient(135deg, ${primary}1f, #ffffff 70%)` }}>
        <div className="flex items-center justify-between">
          <span className="truncate text-sm font-bold text-slate-800">{s.settings.logo_text || s.name}</span>
          <span className="flex gap-2">
            {[0, 1, 2].map((i) => (
              <span key={i} className="h-1.5 w-6 rounded bg-slate-300" />
            ))}
          </span>
        </div>
        <div className="mt-6 h-3 w-3/4 rounded bg-slate-800/80" />
        <div className="mt-2 h-2 w-1/2 rounded bg-slate-400/70" />
        <div className="mt-4 h-6 w-24 rounded-md" style={{ background: primary }} />
      </div>
    </div>
  )
}

export function SitesPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const write = can('settings.write')
  const list = useSites(appId)
  const [creating, setCreating] = useState(false)
  const items = list.data?.items ?? []

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Websites & domains' }, { label: 'Websites' }]}
        title="Websites"
        description="Build your business website by dragging blocks, with no code. It's online at once on a free address, and every form on it sends leads straight into your CRM."
        actions={
          write && items.length > 0 ? (
            <Button onClick={() => setCreating(true)} data-testid="create-site">
              <Plus className="size-4" /> Create website
            </Button>
          ) : undefined
        }
      />
      {list.isLoading ? (
        <Card>
          <LoadingRows />
        </Card>
      ) : list.isError ? (
        <Card>
          <ErrorState error={list.error} onRetry={() => list.refetch()} />
        </Card>
      ) : items.length === 0 ? (
        <Card className="overflow-hidden">
          <div className="bg-gradient-to-br from-indigo-50 via-card to-violet-50 px-6 py-14 text-center dark:from-indigo-950/40 dark:via-card dark:to-violet-950/30">
            <div className="mx-auto mb-4 flex size-14 items-center justify-center rounded-2xl bg-white shadow-sm ring-1 ring-indigo-100 dark:bg-white/5">
              <LayoutTemplate className="size-7 text-indigo-600" />
            </div>
            <h2 className="text-2xl font-semibold tracking-tight">Your website, ready in minutes</h2>
            <p className="mx-auto mt-2 max-w-xl text-muted-foreground">
              Pick a template, change the words and pictures, and publish. You get a free address like{' '}
              <span className="font-medium text-foreground">yourbusiness.{list.data?.base_domain || 'leadorbit.si'}</span>, and you can connect your own
              domain whenever you like.
            </p>
            {write ? (
              <Button size="lg" className="mt-6" onClick={() => setCreating(true)} data-testid="create-site">
                <Plus className="size-4" /> Create your website
              </Button>
            ) : (
              <p className="mt-6 text-sm text-muted-foreground">Ask an admin to create one.</p>
            )}
          </div>
        </Card>
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {items.map((s) => {
            const live = siteLink(s)
            return (
              <Card key={s.id} className="group overflow-hidden transition hover:shadow-md" data-testid="site-card">
                <Link to={`/apps/${appId}/sites/${s.id}`} aria-label={`Edit ${s.name}`}>
                  <Thumb s={s} />
                </Link>
                <div className="space-y-3 p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate font-semibold">{s.name}</div>
                      <div className="flex items-center gap-1 truncate text-sm text-muted-foreground">
                        <Globe className="size-3.5 shrink-0" />
                        {s.custom_domain && s.domain_status === 'active' ? s.custom_domain : s.address}
                      </div>
                    </div>
                    <SiteStatus s={s} />
                  </div>
                  <div className="flex gap-2">
                    <Button asChild size="sm" className="flex-1">
                      <Link to={`/apps/${appId}/sites/${s.id}`}>
                        <Pencil className="size-3.5" /> Edit
                      </Link>
                    </Button>
                    {live && (
                      <Button asChild size="sm" variant="outline">
                        <a href={live} target="_blank" rel="noreferrer">
                          <ExternalLink className="size-3.5" /> View
                        </a>
                      </Button>
                    )}
                  </div>
                </div>
              </Card>
            )
          })}
        </div>
      )}
      {creating && <CreateSiteDialog appId={appId} onClose={() => setCreating(false)} />}
    </>
  )
}

function TemplateCard({ t, selected, onClick }: { t: SiteTemplate; selected: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={selected}
      className={cn(
        'relative rounded-xl border bg-card p-3 text-left transition hover:border-primary/60',
        selected && 'border-primary ring-2 ring-primary/30',
      )}
      data-testid={`template-${t.key}`}
    >
      <div className="mb-2 h-14 rounded-lg" style={{ background: t.key === 'blank' ? '#f1f5f9' : `linear-gradient(135deg, ${t.primary}, ${t.primary}55)` }} />
      <div className="text-sm font-semibold">{t.label}</div>
      <div className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{t.description}</div>
      {selected && (
        <span className="absolute right-2 top-2 flex size-5 items-center justify-center rounded-full bg-primary text-primary-foreground">
          <Check className="size-3" />
        </span>
      )}
    </button>
  )
}

function CreateSiteDialog({ appId, onClose }: { appId: string; onClose: () => void }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const templates = useSiteTemplates(appId)
  const api = sitesApi(appId)
  const [name, setName] = useState('')
  const [template, setTemplate] = useState('business')
  const [sub, setSub] = useState('')
  const [subTouched, setSubTouched] = useState(false)
  const [check, setCheck] = useState<{ sub: string; valid: boolean; available: boolean } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const base = templates.data?.base_domain || 'leadorbit.si'

  // The address follows the name until it is edited.
  useEffect(() => {
    if (subTouched || !name.trim()) return
    const t = setTimeout(() => api.suggest(name).then((r) => setSub(r.subdomain)).catch(() => {}), 300)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [name, subTouched])

  useEffect(() => {
    if (!sub) return setCheck(null)
    const t = setTimeout(
      () =>
        api
          .checkSubdomain(sub)
          .then((r) => setCheck({ sub, valid: r.valid, available: r.available }))
          .catch(() => setCheck(null)),
      300,
    )
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sub])

  const ok = name.trim() && sub && check?.sub === sub && check.valid && check.available
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!ok) return
    setBusy(true)
    setError(null)
    try {
      const s = await api.create({ name: name.trim(), template, subdomain: sub })
      qc.invalidateQueries({ queryKey: sqk.list(appId) })
      navigate(`/apps/${appId}/sites/${s.id}`)
    } catch (err) {
      setError(errorMessage(err))
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-h-[92vh] max-w-2xl overflow-y-auto">
        <form onSubmit={submit}>
          <DialogHeader>
            <DialogTitle>Create a website</DialogTitle>
            <DialogDescription>Choose a starting point. You can change every word, picture and colour afterwards.</DialogDescription>
          </DialogHeader>
          <div className="space-y-5 py-4">
            <Field htmlFor="site-name" label="Business or website name">
              <Input id="site-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Acme Solar" autoFocus maxLength={120} data-testid="site-name" />
            </Field>
            <div>
              <div className="mb-2 text-sm font-medium">Template</div>
              {templates.isLoading ? (
                <Loader2 className="size-5 animate-spin text-muted-foreground" />
              ) : (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  {(templates.data?.items || []).map((t) => (
                    <TemplateCard key={t.key} t={t} selected={template === t.key} onClick={() => setTemplate(t.key)} />
                  ))}
                </div>
              )}
            </div>
            <Field htmlFor="site-sub" label="Free address" hint="You can connect your own domain later.">
              <div className="flex items-center overflow-hidden rounded-md border border-input bg-card focus-within:ring-2 focus-within:ring-ring">
                <span className="pl-3 text-sm text-muted-foreground">https://</span>
                <input
                  id="site-sub"
                  value={sub}
                  onChange={(e) => {
                    setSubTouched(true)
                    setSub(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, '').slice(0, 40))
                  }}
                  className="h-9 min-w-0 flex-1 bg-transparent px-1 text-sm outline-none"
                  data-testid="site-sub"
                />
                <span className="pr-3 text-sm text-muted-foreground">.{base}</span>
              </div>
              {sub && check?.sub === sub && (
                <p className={cn('flex items-center gap-1 text-xs font-medium', check.valid && check.available ? 'text-emerald-600' : 'text-destructive')}>
                  {check.valid && check.available ? <Check className="size-3.5" /> : <X className="size-3.5" />}
                  {!check.valid ? 'Use 3 to 40 letters, numbers or hyphens' : check.available ? `${sub}.${base} is free` : `${sub}.${base} is taken`}
                </p>
              )}
            </Field>
            {error && (
              <p role="alert" className="text-sm font-medium text-destructive">
                {error}
              </p>
            )}
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={!ok} loading={busy} data-testid="create-site-submit">
              Create website
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
