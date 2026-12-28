/** The website editor: Puck, full screen, with Lead Orbit's blocks (blocks.tsx). Changes save by themselves as a draft;
 * "Publish" puts every page live. Pages, design, header & footer, the domain and the chat widget are in Site settings. */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { Puck, type Data } from '@puckeditor/core'
// Without Puck's @import of a font from its CDN: the app's Content-Security-Policy blocks it, and a blocked
// import fails this page's whole stylesheet (and so the page).
import '@puckeditor/core/no-external.css'
import { toast } from 'sonner'
import { ArrowLeft, Check, ChevronDown, CloudOff, ExternalLink, FileText, Loader2, Plus, Rocket, Settings2 } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { SITE_CSS, sitesApi, sqk, useSite, useSiteEmbeds, useSitePage, type Site } from '@/api/sites'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input } from '@/components/ui/form-controls'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn } from '@/lib/utils'
import { siteConfig, themeStyle, type SiteMetadata } from './blocks'
import { SiteSettingsDialog, type SettingsTab } from './SiteSettings'
import { siteLink, SiteStatus } from './SitesPage'

type SaveState = 'saved' | 'saving' | 'pending' | 'error'

/** Puts the site's stylesheet and fonts into the editor's canvas (an iframe), so blocks look as they will live. */
function CanvasStyles({ children, document: doc, families }: { children: ReactNode; document?: Document; families: string }) {
  useEffect(() => {
    if (!doc) return
    const add = (id: string, href: string) => {
      let el = doc.getElementById(id) as HTMLLinkElement | null
      if (!el) {
        el = doc.createElement('link')
        el.id = id
        el.rel = 'stylesheet'
        doc.head.appendChild(el)
      }
      if (el.href !== href) el.href = href
    }
    add('lo-site-css', new URL(SITE_CSS, window.location.origin).toString())
    add('lo-site-fonts', `https://fonts.googleapis.com/css2?family=${families}&display=swap`)
    doc.body.style.margin = '0'
  }, [doc, families])
  return <>{children}</>
}

export function SiteEditorPage() {
  const { siteId = '' } = useParams()
  const { app, can } = useWorkspace()
  const appId = app!.id
  const write = can('settings.write')
  const site = useSite(appId, siteId)
  const embeds = useSiteEmbeds(appId)
  const [params, setParams] = useSearchParams()
  const pages = site.data?.pages ?? []
  const pageId = params.get('page') || pages[0]?.id
  const page = useSitePage(appId, siteId, pageId)

  // Full screen above the app's layout: a portal, since the page area is a containing block for fixed elements.
  if (site.isLoading)
    return createPortal(
      <div className="fixed inset-0 z-50 bg-background">
        <LoadingRows rows={6} />
      </div>,
      document.body,
    )
  if (site.isError || !site.data)
    return createPortal(
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-background">
        <ErrorState error={site.error} onRetry={() => site.refetch()} />
      </div>,
      document.body,
    )
  return createPortal(
    <Editor
      key={pageId}
      appId={appId}
      site={site.data}
      pageId={pageId}
      data={page.data?.data}
      loadingPage={page.isLoading}
      embedsReady={!embeds.isLoading}
      config={embeds.data}
      write={write}
      openPage={(id) => setParams({ page: id })}
    />,
    document.body,
  )
}

function Editor({
  appId,
  site,
  pageId,
  data,
  loadingPage,
  embedsReady,
  config: embeds,
  write,
  openPage,
}: {
  appId: string
  site: Site
  pageId: string | undefined
  data: Data | undefined
  loadingPage: boolean
  embedsReady: boolean
  config: Parameters<typeof siteConfig>[0]
  write: boolean
  openPage: (id: string) => void
}) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const api = sitesApi(appId)
  const config = useMemo(() => siteConfig(embeds), [embeds])
  const [save, setSave] = useState<SaveState>('saved')
  const [settings, setSettings] = useState<SettingsTab | null>(null)
  const [adding, setAdding] = useState(false)
  const [publishing, setPublishing] = useState(false)
  const [published, setPublished] = useState<Site | null>(null)
  const latest = useRef<Data | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const pages = useMemo(() => site.pages ?? [], [site.pages])
  const current = pages.find((p) => p.id === pageId)
  const { families } = themeStyle(site.theme)
  const metadata: SiteMetadata = useMemo(() => ({ site, pages, slug: current?.slug ?? '' }), [site, pages, current?.slug])

  const flush = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current)
    timer.current = null
    if (!latest.current || !pageId) return true
    const body = latest.current
    latest.current = null
    setSave('saving')
    try {
      await api.updatePage(site.id, pageId, { data: body })
      setSave((s) => (s === 'saving' ? 'saved' : s))
      qc.invalidateQueries({ queryKey: sqk.one(appId, site.id) })
      return true
    } catch (e) {
      latest.current = latest.current ?? body
      setSave('error')
      toast.error(errorMessage(e))
      return false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [appId, pageId, site.id])

  const onChange = (d: Data) => {
    if (!write) return
    latest.current = d
    setSave('pending')
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => void flush(), 1200)
  }

  // Save before leaving; warn if the browser closes with changes not saved yet.
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (latest.current) e.preventDefault()
    }
    window.addEventListener('beforeunload', warn)
    return () => {
      window.removeEventListener('beforeunload', warn)
      void flush()
    }
  }, [flush])

  const publish = async () => {
    setPublishing(true)
    if (!(await flush())) return setPublishing(false)
    try {
      const s = await api.publish(site.id)
      qc.setQueryData(sqk.one(appId, site.id), s)
      qc.invalidateQueries({ queryKey: sqk.list(appId) })
      setPublished(s)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setPublishing(false)
    }
  }

  const goTo = async (id: string) => {
    await flush()
    openPage(id)
  }

  const live = siteLink(site)
  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-background" data-testid="site-editor">
      {/* Top bar */}
      <div className="flex h-14 shrink-0 items-center gap-2 border-b bg-card px-3">
        <Button variant="ghost" size="icon" aria-label="Back to websites" onClick={() => flush().then(() => navigate(`/apps/${appId}/sites`))}>
          <ArrowLeft className="size-4" />
        </Button>
        <div className="mr-2 hidden min-w-0 sm:block">
          <div className="truncate text-sm font-semibold leading-tight">{site.name}</div>
          <div className="truncate text-xs text-muted-foreground">{site.custom_domain && site.domain_status === 'active' ? site.custom_domain : site.address}</div>
        </div>
        <PageMenu pages={pages} currentId={pageId} onOpen={goTo} onAdd={write ? () => setAdding(true) : undefined} />
        <div className="ml-1 hidden md:block">
          <SiteStatus s={site} />
        </div>
        <div className="flex-1" />
        <SaveBadge state={save} write={write} />
        <Button variant="outline" size="sm" onClick={() => setSettings('pages')} data-testid="site-settings">
          <Settings2 className="size-4" /> <span className="hidden sm:inline">Site settings</span>
        </Button>
        {live && (
          <Button asChild variant="outline" size="sm">
            <a href={live} target="_blank" rel="noreferrer">
              <ExternalLink className="size-4" /> <span className="hidden sm:inline">View site</span>
            </a>
          </Button>
        )}
        {write && (
          <Button size="sm" onClick={publish} loading={publishing} data-testid="publish-site">
            <Rocket className="size-4" /> {site.status === 'published' ? 'Publish changes' : 'Publish'}
          </Button>
        )}
      </div>

      {/* Puck */}
      <div className="min-h-0 flex-1">
        {loadingPage || !embedsReady || !data ? (
          <div className="flex h-full items-center justify-center text-muted-foreground">
            <Loader2 className="size-6 animate-spin" />
          </div>
        ) : (
          <Puck
            config={config}
            data={data}
            onChange={onChange}
            metadata={metadata}
            height="100%"
            iframe={{ enabled: true, waitForStyles: true }}
            permissions={write ? undefined : { drag: false, duplicate: false, delete: false, edit: false, insert: false }}
            viewports={[
              { width: 390, label: 'Phone', icon: 'Smartphone' },
              { width: 820, label: 'Tablet', icon: 'Tablet' },
              { width: '100%', label: 'Desktop', icon: 'Monitor' },
            ]}
            overrides={{
              header: () => <></>,
              iframe: ({ children, document }) => (
                <CanvasStyles document={document} families={families}>
                  {children}
                </CanvasStyles>
              ),
            }}
          />
        )}
      </div>

      {adding && (
        <AddPageDialog
          onClose={() => setAdding(false)}
          onAdd={async (title) => {
            const p = await api.addPage(site.id, { title })
            await qc.invalidateQueries({ queryKey: sqk.one(appId, site.id) })
            setAdding(false)
            await goTo(p.id)
          }}
        />
      )}
      {settings && (
        <SiteSettingsDialog
          appId={appId}
          site={site}
          tab={settings}
          onTab={setSettings}
          write={write}
          currentPageId={pageId}
          onOpenPage={(id) => {
            setSettings(null)
            void goTo(id)
          }}
          onClose={() => setSettings(null)}
        />
      )}
      {published && <PublishedDialog appId={appId} site={published} onClose={() => setPublished(null)} onDomain={() => { setPublished(null); setSettings('domain') }} />}
    </div>
  )
}

function SaveBadge({ state, write }: { state: SaveState; write: boolean }) {
  if (!write) return <span className="mr-2 text-xs text-muted-foreground">View only</span>
  const map = {
    saved: { icon: <Check className="size-3.5" />, text: 'Saved', cls: 'text-muted-foreground' },
    pending: { icon: <Loader2 className="size-3.5 animate-spin" />, text: 'Saving…', cls: 'text-muted-foreground' },
    saving: { icon: <Loader2 className="size-3.5 animate-spin" />, text: 'Saving…', cls: 'text-muted-foreground' },
    error: { icon: <CloudOff className="size-3.5" />, text: 'Not saved', cls: 'text-destructive' },
  }[state]
  return (
    <span className={cn('mr-2 hidden items-center gap-1 text-xs sm:flex', map.cls)} data-testid="save-state">
      {map.icon}
      {map.text}
    </span>
  )
}

function PageMenu({
  pages,
  currentId,
  onOpen,
  onAdd,
}: {
  pages: NonNullable<Site['pages']>
  currentId?: string
  onOpen: (id: string) => void
  onAdd?: () => void
}) {
  const [open, setOpen] = useState(false)
  const current = pages.find((p) => p.id === currentId)
  return (
    <div className="relative">
      <Button variant="outline" size="sm" onClick={() => setOpen((o) => !o)} aria-expanded={open} data-testid="page-menu">
        <FileText className="size-4" />
        <span className="max-w-[10rem] truncate">{current?.title ?? 'Page'}</span>
        <ChevronDown className="size-3.5" />
      </Button>
      {open && (
        <>
          <button type="button" className="fixed inset-0 z-10 cursor-default" aria-label="Close" onClick={() => setOpen(false)} />
          <div className="absolute left-0 top-10 z-20 w-64 rounded-lg border bg-popover p-1 shadow-lg">
            {pages.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => {
                  setOpen(false)
                  onOpen(p.id)
                }}
                className={cn('flex w-full items-center justify-between rounded-md px-2.5 py-2 text-left text-sm hover:bg-muted', p.id === currentId && 'bg-muted font-medium')}
              >
                <span className="truncate">{p.title}</span>
                <span className="ml-2 shrink-0 text-xs text-muted-foreground">/{p.slug}</span>
              </button>
            ))}
            {onAdd && (
              <button
                type="button"
                onClick={() => {
                  setOpen(false)
                  onAdd()
                }}
                className="mt-1 flex w-full items-center gap-2 rounded-md border-t px-2.5 py-2 text-left text-sm text-primary hover:bg-muted"
                data-testid="add-page"
              >
                <Plus className="size-4" /> Add a page
              </button>
            )}
          </div>
        </>
      )}
    </div>
  )
}

function AddPageDialog({ onClose, onAdd }: { onClose: () => void; onAdd: (title: string) => Promise<void> }) {
  const [title, setTitle] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-w-md">
        <form
          onSubmit={async (e) => {
            e.preventDefault()
            if (!title.trim()) return
            setBusy(true)
            setError(null)
            try {
              await onAdd(title.trim())
            } catch (err) {
              setError(errorMessage(err))
              setBusy(false)
            }
          }}
        >
          <DialogHeader>
            <DialogTitle>Add a page</DialogTitle>
            <DialogDescription>It's added to the menu at the top of your site. You can hide it there in Site settings.</DialogDescription>
          </DialogHeader>
          <div className="py-4">
            <Field htmlFor="new-page" label="Page name" error={error ?? undefined}>
              <Input id="new-page" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Our work" autoFocus maxLength={120} />
            </Field>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={!title.trim()} loading={busy}>
              Add page
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function PublishedDialog({ appId, site, onClose, onDomain }: { appId: string; site: Site; onClose: () => void; onDomain: () => void }) {
  const live = siteLink(site)
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md text-center" data-testid="site-published">
        <div className="mx-auto mt-2 flex size-14 items-center justify-center rounded-full bg-emerald-100 text-emerald-600 dark:bg-emerald-500/15">
          <Rocket className="size-7" />
        </div>
        <DialogHeader className="items-center text-center sm:text-center">
          <DialogTitle className="text-xl">Your website is live</DialogTitle>
          <DialogDescription>Anyone can visit it now. Forms on it send leads straight into your CRM.</DialogDescription>
        </DialogHeader>
        <div className="rounded-lg border bg-muted/40 px-3 py-2 text-sm font-medium">{site.custom_domain && site.domain_status === 'active' ? site.custom_domain : site.address}</div>
        <div className="flex flex-col gap-2 pt-2">
          {live && (
            <Button asChild>
              <a href={live} target="_blank" rel="noreferrer">
                <ExternalLink className="size-4" /> Visit your website
              </a>
            </Button>
          )}
          {!site.custom_domain && (
            <Button variant="outline" onClick={onDomain}>
              Connect your own domain
            </Button>
          )}
          <Button variant="ghost" onClick={onClose}>
            Keep editing
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          Need a domain? <Link to={`/apps/${appId}/domains`} className="text-primary hover:underline">Find one in Domains</Link>
        </p>
      </DialogContent>
    </Dialog>
  )
}
