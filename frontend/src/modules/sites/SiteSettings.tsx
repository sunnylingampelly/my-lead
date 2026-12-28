/** Site settings in the editor: pages (names, addresses, menu, SEO), design (colour, fonts, corners), header & footer,
 * the domain (one from Domains, or another one with DNS steps) and the chat widget. */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { ArrowDown, ArrowUp, Check, Copy, ExternalLink, FileText, Globe, Loader2, MessageCircle, Palette, PanelTop, RefreshCw, Search, Trash2 } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { useDomains } from '@/api/domains'
import { sitesApi, sqk, useSiteEmbeds, type Site, type SitePage, type SiteSettings, type SiteTheme } from '@/api/sites'
import { Button } from '@/components/ui/button'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { cn } from '@/lib/utils'
import { FONT_LABELS } from './blocks'

export type SettingsTab = 'pages' | 'design' | 'header' | 'domain' | 'chat' | 'seo'

const TABS: { key: SettingsTab; label: string; icon: typeof FileText }[] = [
  { key: 'pages', label: 'Pages', icon: FileText },
  { key: 'design', label: 'Design', icon: Palette },
  { key: 'header', label: 'Header & footer', icon: PanelTop },
  { key: 'domain', label: 'Domain', icon: Globe },
  { key: 'chat', label: 'Chat widget', icon: MessageCircle },
  { key: 'seo', label: 'Google & sharing', icon: Search },
]

const COLOURS = ['#4f46e5', '#2563eb', '#0891b2', '#059669', '#65a30d', '#d97706', '#dc2626', '#db2777', '#7c3aed', '#0f172a']

export function SiteSettingsDialog({
  appId,
  site,
  tab,
  onTab,
  write,
  currentPageId,
  onOpenPage,
  onClose,
}: {
  appId: string
  site: Site
  tab: SettingsTab
  onTab: (t: SettingsTab) => void
  write: boolean
  currentPageId?: string
  onOpenPage: (id: string) => void
  onClose: () => void
}) {
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex h-[min(720px,92vh)] max-w-4xl flex-col gap-0 overflow-hidden p-0">
        <DialogHeader className="border-b px-6 py-4">
          <DialogTitle>Site settings</DialogTitle>
          <DialogDescription>Changes here are saved straight away and show on your site after you publish.</DialogDescription>
        </DialogHeader>
        <div className="flex min-h-0 flex-1">
          <nav className="w-48 shrink-0 space-y-0.5 border-r bg-muted/30 p-2" aria-label="Settings">
            {TABS.map((t) => (
              <button
                key={t.key}
                type="button"
                onClick={() => onTab(t.key)}
                className={cn(
                  'flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm hover:bg-muted',
                  tab === t.key && 'bg-card font-medium shadow-sm ring-1 ring-border',
                )}
                data-testid={`settings-${t.key}`}
              >
                <t.icon className="size-4 text-muted-foreground" />
                {t.label}
              </button>
            ))}
          </nav>
          <div className="min-w-0 flex-1 overflow-y-auto p-6">
            <fieldset disabled={!write} className="space-y-5">
              {tab === 'pages' && <PagesTab appId={appId} site={site} currentPageId={currentPageId} onOpenPage={onOpenPage} />}
              {tab === 'design' && <DesignTab appId={appId} site={site} />}
              {tab === 'header' && <HeaderTab appId={appId} site={site} />}
              {tab === 'domain' && <DomainTab appId={appId} site={site} />}
              {tab === 'chat' && <ChatTab appId={appId} site={site} />}
              {tab === 'seo' && <SeoTab appId={appId} site={site} />}
            </fieldset>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}

function useSiteUpdate(appId: string, site: Site) {
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<Site | unknown>, done?: string) => {
    setBusy(true)
    try {
      const s = await fn()
      if (s && typeof s === 'object' && 'id' in s) qc.setQueryData(sqk.one(appId, site.id), s)
      else await qc.invalidateQueries({ queryKey: sqk.one(appId, site.id) })
      qc.invalidateQueries({ queryKey: sqk.list(appId) })
      if (done) toast.success(done)
      return true
    } catch (e) {
      toast.error(errorMessage(e))
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, run, api: sitesApi(appId) }
}

function Section({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <div>
        <h3 className="font-semibold">{title}</h3>
        {description && <p className="text-sm text-muted-foreground">{description}</p>}
      </div>
      {children}
    </section>
  )
}

// ------------------------------------------------------------------ pages

function PagesTab({ appId, site, currentPageId, onOpenPage }: { appId: string; site: Site; currentPageId?: string; onOpenPage: (id: string) => void }) {
  const { run, api } = useSiteUpdate(appId, site)
  const pages = site.pages ?? []
  const [editing, setEditing] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<SitePage | null>(null)
  const move = (i: number, d: -1 | 1) => {
    const ids = pages.map((p) => p.id)
    const j = i + d
    if (j < 0 || j >= ids.length) return
    ;[ids[i], ids[j]] = [ids[j], ids[i]]
    void run(() => api.reorder(site.id, ids))
  }
  return (
    <Section title="Pages" description="The order here is the order of your site's menu.">
      <div className="divide-y rounded-lg border">
        {pages.map((p, i) => (
          <div key={p.id}>
            <div className="flex items-center gap-2 px-3 py-2.5">
              <div className="flex flex-col">
                <button type="button" aria-label="Move up" className="text-muted-foreground hover:text-foreground disabled:opacity-30" disabled={i === 0} onClick={() => move(i, -1)}>
                  <ArrowUp className="size-3.5" />
                </button>
                <button type="button" aria-label="Move down" className="text-muted-foreground hover:text-foreground disabled:opacity-30" disabled={i === pages.length - 1} onClick={() => move(i, 1)}>
                  <ArrowDown className="size-3.5" />
                </button>
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 text-sm font-medium">
                  <span className="truncate">{p.title}</span>
                  {p.is_home && <Badge variant="secondary">Home</Badge>}
                  {!p.show_in_nav && <Badge variant="outline">Not in menu</Badge>}
                </div>
                <div className="truncate text-xs text-muted-foreground">/{p.slug}</div>
              </div>
              {p.id !== currentPageId && (
                <Button type="button" size="sm" variant="ghost" onClick={() => onOpenPage(p.id)}>
                  Edit page
                </Button>
              )}
              <Button type="button" size="sm" variant="outline" onClick={() => setEditing(editing === p.id ? null : p.id)}>
                Settings
              </Button>
              {!p.is_home && (
                <Button type="button" size="icon" variant="ghost" aria-label={`Delete ${p.title}`} onClick={() => setDeleting(p)}>
                  <Trash2 className="size-4 text-muted-foreground" />
                </Button>
              )}
            </div>
            {editing === p.id && <PageForm key={p.id} appId={appId} site={site} page={p} onDone={() => setEditing(null)} />}
          </div>
        ))}
      </div>
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete "${deleting?.title}"?`}
        description="The page and everything on it are deleted. If your site is live, it disappears when you publish next."
        confirmLabel="Delete page"
        destructive
        onConfirm={async () => {
          const p = deleting!
          if (await run(() => api.deletePage(site.id, p.id), `${p.title} deleted`)) {
            setDeleting(null)
            if (p.id === currentPageId) onOpenPage(pages[0].id)
          }
        }}
      />
    </Section>
  )
}

function PageForm({ appId, site, page, onDone }: { appId: string; site: Site; page: SitePage; onDone: () => void }) {
  const { busy, run, api } = useSiteUpdate(appId, site)
  const [f, setF] = useState({
    title: page.title,
    slug: page.slug,
    show_in_nav: page.show_in_nav,
    seo_title: page.seo_title ?? '',
    seo_description: page.seo_description ?? '',
  })
  const id = (n: number) => `pg-${page.id.slice(0, 6)}-${n}`
  return (
    <form
      className="grid gap-3 border-t bg-muted/20 px-4 py-4 sm:grid-cols-2"
      onSubmit={async (e) => {
        e.preventDefault()
        const body = { ...f, slug: page.is_home ? undefined : f.slug }
        if (await run(() => api.updatePage(site.id, page.id, body), 'Page saved')) onDone()
      }}
    >
      <Field htmlFor={id(1)} label="Name in the menu">
        <Input id={id(1)} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} maxLength={120} />
      </Field>
      <Field htmlFor={id(2)} label="Address" hint={page.is_home ? 'The home page is always at /' : undefined}>
        <div className="flex items-center rounded-md border border-input bg-card focus-within:ring-2 focus-within:ring-ring">
          <span className="pl-3 text-sm text-muted-foreground">/</span>
          <input
            id={id(2)}
            value={f.slug}
            disabled={page.is_home}
            onChange={(e) => setF({ ...f, slug: e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, '') })}
            className="h-9 min-w-0 flex-1 bg-transparent px-1 text-sm outline-none disabled:opacity-60"
          />
        </div>
      </Field>
      <Field htmlFor={id(3)} label="Title on Google" hint="About 60 characters. Leave empty to use the page name." className="sm:col-span-2">
        <Input id={id(3)} value={f.seo_title} onChange={(e) => setF({ ...f, seo_title: e.target.value })} maxLength={120} />
      </Field>
      <Field htmlFor={id(4)} label="Description on Google" hint="One or two sentences, about 155 characters." className="sm:col-span-2">
        <Textarea id={id(4)} rows={2} value={f.seo_description} onChange={(e) => setF({ ...f, seo_description: e.target.value })} maxLength={300} />
      </Field>
      <label className="flex items-center gap-2 text-sm sm:col-span-2">
        <input type="checkbox" checked={f.show_in_nav} onChange={(e) => setF({ ...f, show_in_nav: e.target.checked })} />
        Show in the menu and footer
      </label>
      <div className="flex justify-end gap-2 sm:col-span-2">
        <Button type="button" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" loading={busy}>
          Save page
        </Button>
      </div>
    </form>
  )
}

// ------------------------------------------------------------------ design

function DesignTab({ appId, site }: { appId: string; site: Site }) {
  const { run, api } = useSiteUpdate(appId, site)
  const t = site.theme
  const set = (theme: SiteTheme) => run(() => api.update(site.id, { theme }))
  const primary = t.primary || '#4f46e5'
  return (
    <>
      <Section title="Brand colour" description="Buttons, links and highlights use it.">
        <div className="flex flex-wrap items-center gap-2">
          {COLOURS.map((c) => (
            <button
              key={c}
              type="button"
              aria-label={`Colour ${c}`}
              onClick={() => set({ primary: c })}
              className={cn('flex size-9 items-center justify-center rounded-full ring-offset-2 transition', primary.toLowerCase() === c && 'ring-2 ring-foreground')}
              style={{ background: c }}
            >
              {primary.toLowerCase() === c && <Check className="size-4 text-white" />}
            </button>
          ))}
          <label className="ml-2 flex items-center gap-2 text-sm text-muted-foreground">
            Your own
            <input type="color" value={primary} onChange={(e) => set({ primary: e.target.value })} className="h-9 w-12 cursor-pointer rounded border" aria-label="Pick a colour" />
          </label>
        </div>
      </Section>
      <Section title="Fonts">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field htmlFor="ds-1" label="Text">
            <Select id="ds-1" value={t.font || 'inter'} onChange={(e) => set({ font: e.target.value })}>
              {Object.entries(FONT_LABELS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </Select>
          </Field>
          <Field htmlFor="ds-2" label="Headings">
            <Select id="ds-2" value={t.heading_font || t.font || 'inter'} onChange={(e) => set({ heading_font: e.target.value })}>
              {Object.entries(FONT_LABELS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </Select>
          </Field>
        </div>
      </Section>
      <Section title="Corners">
        <div className="flex gap-2">
          {(['sharp', 'soft', 'round'] as const).map((r) => (
            <button
              key={r}
              type="button"
              onClick={() => set({ radius: r })}
              className={cn('flex flex-col items-center gap-2 rounded-lg border px-5 py-3 text-sm capitalize hover:border-primary/60', (t.radius || 'soft') === r && 'border-primary ring-2 ring-primary/30')}
            >
              <span className="h-6 w-12 border-2 border-foreground/60" style={{ borderRadius: { sharp: 3, soft: 8, round: 14 }[r] }} />
              {r}
            </button>
          ))}
        </div>
      </Section>
    </>
  )
}

// ------------------------------------------------------------------ header & footer

function SettingsForm({ appId, site, fields, children }: { appId: string; site: Site; fields: (keyof SiteSettings)[]; children: (f: SiteSettings, set: (p: SiteSettings) => void) => React.ReactNode }) {
  const { busy, run, api } = useSiteUpdate(appId, site)
  const [f, setF] = useState<SiteSettings>(() => Object.fromEntries(fields.map((k) => [k, site.settings[k] ?? (k === 'socials' ? {} : '')])) as SiteSettings)
  return (
    <form
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault()
        void run(() => api.update(site.id, { settings: f }), 'Saved')
      }}
    >
      {children(f, (p) => setF({ ...f, ...p }))}
      <div className="flex justify-end">
        <Button type="submit" loading={busy}>
          Save
        </Button>
      </div>
    </form>
  )
}

function HeaderTab({ appId, site }: { appId: string; site: Site }) {
  return (
    <SettingsForm
      appId={appId}
      site={site}
      fields={['logo_text', 'logo_url', 'logo_text_with_image', 'nav_cta_label', 'nav_cta_link', 'footer_text', 'phone', 'email', 'address', 'socials']}
    >
      {(f, set) => (
        <>
          <Section title="Logo">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field htmlFor="hd-1" label="Name shown as the logo">
                <Input id="hd-1" value={f.logo_text || ''} onChange={(e) => set({ logo_text: e.target.value })} maxLength={60} />
              </Field>
              <Field htmlFor="hd-2" label="Logo picture address (optional)" hint="https://… a PNG or SVG">
                <Input id="hd-2" value={f.logo_url || ''} onChange={(e) => set({ logo_url: e.target.value })} placeholder="https://…/logo.png" />
              </Field>
            </div>
            {f.logo_url && (
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={!!f.logo_text_with_image} onChange={(e) => set({ logo_text_with_image: e.target.checked })} />
                Show the name next to the picture
              </label>
            )}
          </Section>
          <Section title="Menu button" description="A button at the right of the menu, like “Book a call”.">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field htmlFor="hd-3" label="Button text">
                <Input id="hd-3" value={f.nav_cta_label || ''} onChange={(e) => set({ nav_cta_label: e.target.value })} maxLength={40} placeholder="Get a quote" />
              </Field>
              <Field htmlFor="hd-4" label="Button link">
                <Input id="hd-4" value={f.nav_cta_link || ''} onChange={(e) => set({ nav_cta_link: e.target.value })} placeholder="/contact" />
              </Field>
            </div>
          </Section>
          <Section title="Footer">
            <Field htmlFor="hd-5" label="A line about your business">
              <Textarea id="hd-5" rows={2} value={f.footer_text || ''} onChange={(e) => set({ footer_text: e.target.value })} maxLength={300} />
            </Field>
            <div className="grid gap-3 sm:grid-cols-3">
              <Field htmlFor="hd-6" label="Phone">
                <Input id="hd-6" value={f.phone || ''} onChange={(e) => set({ phone: e.target.value })} maxLength={40} />
              </Field>
              <Field htmlFor="hd-7" label="Email">
                <Input id="hd-7" value={f.email || ''} onChange={(e) => set({ email: e.target.value })} maxLength={120} />
              </Field>
              <Field htmlFor="hd-8" label="Address">
                <Input id="hd-8" value={f.address || ''} onChange={(e) => set({ address: e.target.value })} maxLength={200} />
              </Field>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              {(['instagram', 'facebook', 'linkedin', 'x', 'youtube'] as const).map((k, i) => (
                <Field key={k} htmlFor={`hd-s${i}`} label={{ instagram: 'Instagram', facebook: 'Facebook', linkedin: 'LinkedIn', x: 'X (Twitter)', youtube: 'YouTube' }[k]}>
                  <Input id={`hd-s${i}`} value={f.socials?.[k] || ''} onChange={(e) => set({ socials: { ...f.socials, [k]: e.target.value } })} placeholder="https://…" />
                </Field>
              ))}
            </div>
          </Section>
        </>
      )}
    </SettingsForm>
  )
}

function SeoTab({ appId, site }: { appId: string; site: Site }) {
  return (
    <SettingsForm appId={appId} site={site} fields={['description', 'share_image', 'favicon_url']}>
      {(f, set) => (
        <Section title="Google & sharing" description="How your site looks in Google results and when someone shares a link on WhatsApp or social media. Each page can have its own title and description under Pages.">
          <Field htmlFor="seo-1" label="Description of your business" hint="Used for pages that have no description of their own.">
            <Textarea id="seo-1" rows={3} value={f.description || ''} onChange={(e) => set({ description: e.target.value })} maxLength={300} />
          </Field>
          <Field htmlFor="seo-2" label="Sharing picture address" hint="Shown in link previews. 1200 × 630 works best.">
            <Input id="seo-2" value={f.share_image || ''} onChange={(e) => set({ share_image: e.target.value })} placeholder="https://…" />
          </Field>
          <Field htmlFor="seo-3" label="Browser tab icon address (favicon)">
            <Input id="seo-3" value={f.favicon_url || ''} onChange={(e) => set({ favicon_url: e.target.value })} placeholder="https://…/icon.png" />
          </Field>
        </Section>
      )}
    </SettingsForm>
  )
}

// ------------------------------------------------------------------ chat widget

function ChatTab({ appId, site }: { appId: string; site: Site }) {
  const { run, api } = useSiteUpdate(appId, site)
  const embeds = useSiteEmbeds(appId)
  const bots = embeds.data?.chatbots ?? []
  const current = site.settings.chat_bot_id || ''
  return (
    <Section title="Chat widget" description="Your Lead Orbit chatbot answers visitors on every page and turns chats into leads.">
      {bots.length === 0 ? (
        <p className="rounded-lg border bg-muted/30 p-4 text-sm text-muted-foreground">
          You have no chatbots yet.{' '}
          <Link to={`/apps/${appId}/chat`} className="text-primary hover:underline">
            Create one under Website chat
          </Link>
          , then choose it here.
        </p>
      ) : (
        <Field htmlFor="chat-bot" label="Chatbot">
          <Select id="chat-bot" value={current} onChange={(e) => void run(() => api.update(site.id, { settings: { chat_bot_id: e.target.value } }), 'Saved')}>
            <option value="">No chat widget</option>
            {bots.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
                {b.live ? '' : ' (not live yet)'}
              </option>
            ))}
          </Select>
        </Field>
      )}
      {current && !bots.find((b) => b.id === current)?.live && (
        <p className="text-sm text-amber-600">This chatbot is not live, so it won't show on your site until you switch it on under Website chat.</p>
      )}
    </Section>
  )
}

// ------------------------------------------------------------------ domain

function Copyable({ value }: { value: string }) {
  const [done, setDone] = useState(false)
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard?.writeText(value)
        setDone(true)
        setTimeout(() => setDone(false), 1500)
      }}
      className="group flex w-full items-center justify-between gap-2 rounded border bg-card px-2 py-1 text-left font-mono text-xs hover:border-primary/50"
    >
      <span className="break-all">{value}</span>
      {done ? <Check className="size-3.5 shrink-0 text-emerald-600" /> : <Copy className="size-3.5 shrink-0 text-muted-foreground group-hover:text-foreground" />}
    </button>
  )
}

function DomainTab({ appId, site }: { appId: string; site: Site }) {
  const { busy, run, api } = useSiteUpdate(appId, site)
  const domains = useDomains(appId)
  const [other, setOther] = useState('')
  const [disconnecting, setDisconnecting] = useState(false)
  const mine = (domains.data?.items ?? []).filter((d) => d.phase === 'active' || d.phase === 'expiring')

  return (
    <>
      <Section title="Free address" description="Always works, even after you connect your own domain.">
        <div className="flex items-center gap-2 rounded-lg border bg-muted/30 px-3 py-2 text-sm">
          <Globe className="size-4 text-muted-foreground" />
          <span className="font-medium">{site.address}</span>
        </div>
      </Section>

      {site.custom_domain ? (
        <Section title="Your domain">
          <div className="rounded-lg border p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-medium">
                <Globe className="size-4" /> {site.custom_domain}
              </div>
              {site.domain_status === 'active' ? (
                <Badge variant="success">{site.domain_live ? 'Connected' : 'Connected · securing with HTTPS'}</Badge>
              ) : site.domain_status === 'failed' ? (
                <Badge variant="destructive">Not pointing here any more</Badge>
              ) : (
                <Badge variant="warning">Waiting for DNS</Badge>
              )}
            </div>
            {site.domain_status === 'active' && !site.domain_live && (
              <p className="mt-2 text-sm text-muted-foreground">It usually goes live within a few minutes, with a free HTTPS certificate.</p>
            )}
            {site.domain_status !== 'active' && (site.domain_records?.length ?? 0) > 0 && (
              <div className="mt-4 space-y-3">
                <p className="text-sm">
                  Add these records where you bought <strong>{site.custom_domain}</strong> (GoDaddy, Hostinger, BigRock…). DNS changes can take up to a few hours.
                </p>
                <div className="overflow-hidden rounded-lg border">
                  <table className="w-full text-sm">
                    <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
                      <tr>
                        <th className="px-3 py-2 font-medium">Type</th>
                        <th className="px-3 py-2 font-medium">Name / host</th>
                        <th className="px-3 py-2 font-medium">Value</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {site.domain_records!.map((r, i) => (
                        <tr key={i} className="align-top">
                          <td className="whitespace-nowrap px-3 py-2">
                            <Badge variant="outline">{r.type}</Badge>
                          </td>
                          <td className="px-3 py-2">
                            <Copyable value={r.host} />
                          </td>
                          <td className="px-3 py-2">
                            <Copyable value={r.value} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Button type="button" variant="outline" size="sm" loading={busy} onClick={() => run(() => api.checkDomain(site.id))} data-testid="check-domain">
                  <RefreshCw className="size-4" /> Check now
                </Button>
              </div>
            )}
            <div className="mt-4 flex gap-2 border-t pt-3">
              {site.domain_status === 'active' && (
                <Button asChild size="sm" variant="outline">
                  <a href={`https://${site.custom_domain}`} target="_blank" rel="noreferrer">
                    <ExternalLink className="size-4" /> Open
                  </a>
                </Button>
              )}
              <Button type="button" size="sm" variant="ghost" onClick={() => setDisconnecting(true)}>
                Disconnect
              </Button>
            </div>
          </div>
          <ConfirmDialog
            open={disconnecting}
            onOpenChange={setDisconnecting}
            title={`Disconnect ${site.custom_domain}?`}
            description={`Your site stays online at ${site.address}. The domain's DNS records are left as they are.`}
            confirmLabel="Disconnect"
            onConfirm={async () => {
              if (await run(() => api.disconnectDomain(site.id), 'Domain disconnected')) setDisconnecting(false)
            }}
          />
        </Section>
      ) : (
        <>
          <Section title="A domain from Lead Orbit" description="One click: we set up its DNS for you, and it's live within minutes.">
            {domains.isLoading ? (
              <Loader2 className="size-5 animate-spin text-muted-foreground" />
            ) : mine.length ? (
              <div className="divide-y rounded-lg border">
                {mine.map((d) => (
                  <div key={d.id} className="flex items-center justify-between gap-2 px-3 py-2.5">
                    <span className="flex items-center gap-2 text-sm font-medium">
                      <Globe className="size-4 text-muted-foreground" /> {d.name}
                    </span>
                    <Button type="button" size="sm" loading={busy} onClick={() => run(() => api.connectDomain(site.id, { domain_id: d.id }), `${d.name} connected`)} data-testid="connect-own-domain">
                      Connect
                    </Button>
                  </div>
                ))}
              </div>
            ) : (
              <div className="flex items-center justify-between gap-3 rounded-lg border bg-gradient-to-r from-indigo-50 to-violet-50 p-4 dark:from-indigo-950/40 dark:to-violet-950/30">
                <p className="text-sm">Get a .com, .in or .co.in for your business, paid from your wallet.</p>
                <Button asChild size="sm">
                  <Link to={`/apps/${appId}/domains`}>Find a domain</Link>
                </Button>
              </div>
            )}
          </Section>
          <Section title="A domain you already own" description="Bought somewhere else? Connect it and we'll show the DNS records to add.">
            <form
              className="flex gap-2"
              onSubmit={(e) => {
                e.preventDefault()
                if (other.trim()) void run(() => api.connectDomain(site.id, { domain: other.trim() }))
              }}
            >
              <Input value={other} onChange={(e) => setOther(e.target.value)} placeholder="yourbusiness.com" aria-label="Your domain" data-testid="other-domain" />
              <Button type="submit" variant="outline" disabled={!other.trim()} loading={busy}>
                Connect
              </Button>
            </form>
          </Section>
        </>
      )}
    </>
  )
}
