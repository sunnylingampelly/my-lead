/**
 * Platform admin > Blog (super admins). A list of posts and a full editor: Markdown with a formatting toolbar,
 * image upload, live preview, cover image, category and tags, publish / schedule / unpublish, "feature on the
 * home page", and SEO fields with a search-result preview. The editor is opened with ?tab=blog&post=<id|new>.
 */
import { type ChangeEvent, type ReactNode, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  ArrowLeft, Bold, CalendarClock, Code2, Columns2, ExternalLink, Eye, FileText, Heading2, Heading3, ImagePlus, Italic, Link2, List, ListOrdered, Loader2,
  Minus, Newspaper, PenLine, Plus, Quote, Search, Star, Table2, Trash2, Upload, X,
} from 'lucide-react'
import { blogApi, blogKeys, type BlogAdminPost, type BlogPostInput } from '@/api/blog'
import { errorMessage } from '@/api/client'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Tooltip } from '@/components/ui/tooltip'
import { cn, formatDate } from '@/lib/utils'
import { Markdown } from '@/modules/marketing/blog/Markdown'

const isScheduled = (p: { status: string; published_at: string | null }) => p.status === 'published' && !!p.published_at && new Date(p.published_at) > new Date()

function StatusBadge({ p }: { p: { status: string; published_at: string | null } }) {
  if (isScheduled(p)) return <Badge variant="warning">Scheduled</Badge>
  return p.status === 'published' ? <Badge variant="success">Published</Badge> : <Badge>Draft</Badge>
}

export function BlogAdmin() {
  const [params, setParams] = useSearchParams()
  const open = params.get('post')
  const setOpen = (id: string | null) => {
    const p = new URLSearchParams(params)
    if (id) p.set('post', id)
    else p.delete('post')
    setParams(p)
  }
  return open ? <Editor id={open === 'new' ? null : open} onClose={() => setOpen(null)} onCreated={(id) => setOpen(id)} /> : <PostList onOpen={setOpen} />
}

// ------------------------------------------------------------------ list

function PostList({ onOpen }: { onOpen: (id: string) => void }) {
  const [status, setStatus] = useState('')
  const [q, setQ] = useState('')
  const qc = useQueryClient()
  const list = useQuery({ queryKey: blogKeys.admin({ status, q }), queryFn: () => blogApi.admin.list({ status: status || undefined, q: q || undefined }) })
  const rows = list.data ?? []
  const toggleFeatured = async (id: string, featured: boolean) => {
    try {
      await blogApi.admin.update(id, { featured })
      await qc.invalidateQueries({ queryKey: ['blog'] })
      toast.success(featured ? 'Shown in the home page slider' : 'Removed from the home page slider')
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }
  return (
    <div className="space-y-4" data-testid="blog-admin">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[220px] flex-1 sm:max-w-xs">
          <Search className="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search posts" className="pl-8" aria-label="Search posts" />
        </div>
        <Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status" className="w-40">
          <option value="">All posts</option>
          <option value="published">Published</option>
          <option value="draft">Drafts</option>
        </Select>
        <div className="ml-auto flex gap-2">
          <Button variant="outline" asChild>
            <a href="/blog" target="_blank" rel="noreferrer">
              <ExternalLink /> View blog
            </a>
          </Button>
          <Button onClick={() => onOpen('new')} data-testid="blog-new">
            <Plus /> New post
          </Button>
        </div>
      </div>
      <Card>
        <CardContent className="p-0">
          {list.isLoading ? (
            <LoadingRows rows={4} />
          ) : list.isError ? (
            <ErrorState error={list.error} onRetry={() => list.refetch()} />
          ) : rows.length === 0 ? (
            <EmptyState
              icon={Newspaper}
              title={q || status ? 'No posts match' : 'Write your first post'}
              description="Published posts appear on /blog. Star a post to show it in the home page slider."
              action={!q && !status ? <Button onClick={() => onOpen('new')}><Plus /> New post</Button> : undefined}
            />
          ) : (
            <Table>
              <THead>
                <TR>
                  <TH className="w-10" />
                  <TH>Post</TH>
                  <TH>Status</TH>
                  <TH className="hidden md:table-cell">Category</TH>
                  <TH className="hidden text-right sm:table-cell">Views</TH>
                  <TH className="hidden lg:table-cell">Updated</TH>
                </TR>
              </THead>
              <TBody>
                {rows.map((p) => (
                  <TR key={p.id} className="cursor-pointer" onClick={() => onOpen(p.id)} data-testid="blog-row">
                    <TD onClick={(e) => e.stopPropagation()}>
                      <Tooltip content={p.featured ? 'In the home page slider. Click to remove.' : 'Show in the home page slider'}>
                        <button onClick={() => toggleFeatured(p.id, !p.featured)} aria-label={p.featured ? 'Remove from home slider' : 'Feature on home slider'} aria-pressed={p.featured} className="grid size-8 place-items-center rounded-md hover:bg-muted">
                          <Star className={cn('size-4', p.featured ? 'fill-amber-400 text-amber-400' : 'text-muted-foreground')} />
                        </button>
                      </Tooltip>
                    </TD>
                    <TD>
                      <div className="flex items-center gap-3">
                        <div className="hidden h-10 w-16 shrink-0 overflow-hidden rounded-md bg-muted sm:block">
                          {p.cover_url ? <img src={p.cover_url} alt="" className="h-full w-full object-cover" /> : <div className="h-full w-full bg-gradient-to-br from-indigo-500 to-violet-600" />}
                        </div>
                        <div className="min-w-0">
                          <div className="truncate font-medium">{p.title}</div>
                          <div className="truncate text-xs text-muted-foreground">/blog/{p.slug}</div>
                        </div>
                      </div>
                    </TD>
                    <TD>
                      <StatusBadge p={p} />
                    </TD>
                    <TD className="hidden text-muted-foreground md:table-cell">{p.category || '—'}</TD>
                    <TD className="hidden text-right tabular-nums sm:table-cell">{p.views.toLocaleString('en-IN')}</TD>
                    <TD className="hidden text-muted-foreground lg:table-cell">{p.updated_at ? formatDate(p.updated_at) : '—'}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  )
}

// ------------------------------------------------------------------ editor

type Form = {
  title: string
  slug: string
  excerpt: string
  content: string
  cover_url: string | null
  cover_alt: string
  category: string
  tags: string
  author_name: string
  author_role: string
  featured: boolean
  seo_title: string
  seo_description: string
}

const EMPTY: Form = { title: '', slug: '', excerpt: '', content: '', cover_url: null, cover_alt: '', category: '', tags: '', author_name: '', author_role: '', featured: false, seo_title: '', seo_description: '' }

const fromPost = (p: BlogAdminPost): Form => ({
  title: p.title,
  slug: p.slug,
  excerpt: p.excerpt_raw ?? '',
  content: p.content,
  cover_url: p.cover_url,
  cover_alt: p.cover_alt === p.title ? '' : p.cover_alt,
  category: p.category ?? '',
  tags: p.tags.join(', '),
  author_name: p.author_name ?? '',
  author_role: p.author_role ?? '',
  featured: p.featured,
  seo_title: p.seo_title ?? '',
  seo_description: p.seo_description ?? '',
})

const toInput = (f: Form): BlogPostInput => ({
  title: f.title.trim(),
  ...(f.slug.trim() ? { slug: f.slug.trim() } : {}),
  excerpt: f.excerpt.trim() || null,
  content: f.content,
  cover_url: f.cover_url,
  cover_alt: f.cover_alt.trim() || null,
  category: f.category.trim() || null,
  tags: f.tags.split(',').map((t) => t.trim()).filter(Boolean),
  author_name: f.author_name.trim() || null,
  author_role: f.author_role.trim() || null,
  featured: f.featured,
  seo_title: f.seo_title.trim() || null,
  seo_description: f.seo_description.trim() || null,
})

const toLocalInput = (iso: string | null) => {
  if (!iso) return ''
  const d = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function Counter({ value, max }: { value: string; max: number }) {
  return <span className={cn('tabular-nums', value.length > max ? 'text-destructive' : 'text-muted-foreground')}>{value.length}/{max}</span>
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card>
      <CardContent className="space-y-4 p-4">
        <h3 className="text-sm font-semibold">{title}</h3>
        {children}
      </CardContent>
    </Card>
  )
}

function Editor({ id, onClose, onCreated }: { id: string | null; onClose: () => void; onCreated: (id: string) => void }) {
  const qc = useQueryClient()
  const post = useQuery({ queryKey: blogKeys.adminPost(id ?? 'new'), queryFn: () => blogApi.admin.get(id!), enabled: !!id })
  const [form, setForm] = useState<Form>(EMPTY)
  const [saved, setSaved] = useState<Form>(EMPTY)
  const [mode, setMode] = useState<'write' | 'split' | 'preview'>('split')
  const [busy, setBusy] = useState<string | null>(null)
  const [uploading, setUploading] = useState<'cover' | 'inline' | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [schedule, setSchedule] = useState('')
  const area = useRef<HTMLTextAreaElement>(null)
  const inlineFile = useRef<HTMLInputElement>(null)
  const coverFile = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (post.data) {
      const f = fromPost(post.data)
      setForm(f)
      setSaved(f)
      setSchedule(isScheduled(post.data) ? toLocalInput(post.data.published_at) : '')
    }
  }, [post.data])

  const dirty = useMemo(() => JSON.stringify(form) !== JSON.stringify(saved), [form, saved])
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => ({ ...f, [k]: v }))
  const words = useMemo(() => (form.content.match(/\w+/g) ?? []).length, [form.content])
  const p = post.data
  const live = p?.status === 'published'

  const save = async (extra: BlogPostInput, label: string) => {
    if (!form.title.trim()) {
      toast.error('Give the post a title')
      return
    }
    setBusy(label)
    try {
      const body = { ...toInput(form), ...extra }
      const out = id ? await blogApi.admin.update(id, body) : await blogApi.admin.create(body)
      const f = fromPost(out)
      setForm(f)
      setSaved(f)
      qc.setQueryData(blogKeys.adminPost(out.id), out)
      await qc.invalidateQueries({ queryKey: ['blog'] })
      toast.success(label)
      if (!id) onCreated(out.id)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  // Toolbar: wrap the selection or insert at the cursor.
  const apply = (before: string, after = '', placeholder = '', block = false) => {
    const el = area.current
    if (!el) return
    const { selectionStart: s, selectionEnd: e, value } = el
    const sel = value.slice(s, e) || placeholder
    const lead = block && s > 0 && value[s - 1] !== '\n' ? '\n\n' : ''
    const next = value.slice(0, s) + lead + before + sel + after + value.slice(e)
    set('content', next)
    requestAnimationFrame(() => {
      el.focus()
      const start = s + lead.length + before.length
      el.setSelectionRange(start, start + sel.length)
    })
  }
  const linePrefix = (prefix: string, placeholder: string) => {
    const el = area.current
    if (!el) return
    const { selectionStart: s, selectionEnd: e, value } = el
    const sel = value.slice(s, e) || placeholder
    const lines = sel.split('\n').map((l, n) => (prefix === '1. ' ? `${n + 1}. ` : prefix) + l).join('\n')
    const lead = s > 0 && value[s - 1] !== '\n' ? '\n\n' : ''
    set('content', value.slice(0, s) + lead + lines + '\n' + value.slice(e))
    requestAnimationFrame(() => el.focus())
  }

  const upload = async (file: File, kind: 'cover' | 'inline') => {
    setUploading(kind)
    try {
      const { url } = await blogApi.admin.upload(file)
      if (kind === 'cover') set('cover_url', url)
      else apply(`\n![${file.name.replace(/\.[^.]+$/, '').replace(/[-_]+/g, ' ')}](${url})\n`, '', '', true)
      toast.success(kind === 'cover' ? 'Cover uploaded' : 'Image added')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setUploading(null)
    }
  }
  const onPick = (kind: 'cover' | 'inline') => (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    e.target.value = ''
    if (f) void upload(f, kind)
  }

  if (id && post.isLoading) return <LoadingRows rows={6} />
  if (id && post.isError) return <ErrorState error={post.error} onRetry={() => post.refetch()} />

  const tools: { icon: typeof Bold; label: string; run: () => void }[] = [
    { icon: Heading2, label: 'Heading', run: () => linePrefix('## ', 'Section heading') },
    { icon: Heading3, label: 'Subheading', run: () => linePrefix('### ', 'Subheading') },
    { icon: Bold, label: 'Bold', run: () => apply('**', '**', 'bold text') },
    { icon: Italic, label: 'Italic', run: () => apply('*', '*', 'italic text') },
    { icon: Link2, label: 'Link', run: () => apply('[', '](https://)', 'link text') },
    { icon: List, label: 'Bullet list', run: () => linePrefix('- ', 'List item') },
    { icon: ListOrdered, label: 'Numbered list', run: () => linePrefix('1. ', 'Step') },
    { icon: Quote, label: 'Quote', run: () => linePrefix('> ', 'A quote worth remembering') },
    { icon: FileText, label: 'Tip box', run: () => linePrefix('> **Tip:** ', 'A practical tip') },
    { icon: Code2, label: 'Code block', run: () => apply('```\n', '\n```\n', 'code', true) },
    { icon: Table2, label: 'Table', run: () => apply('| Column | Column |\n| --- | --- |\n| ', ' | Value |\n', 'Value', true) },
    { icon: Minus, label: 'Divider', run: () => apply('\n---\n', '', '', true) },
  ]

  const seoTitle = form.seo_title || form.title || 'Post title'
  const seoDesc = form.seo_description || form.excerpt || 'A short summary of the post appears here in search results.'

  return (
    <div className="space-y-4" data-testid="blog-editor">
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="ghost" onClick={() => (!dirty || window.confirm('Leave without saving your changes?')) && onClose()}>
          <ArrowLeft /> All posts
        </Button>
        {p && <StatusBadge p={p} />}
        {dirty && <span className="text-xs text-muted-foreground">Unsaved changes</span>}
        <div className="ml-auto flex flex-wrap gap-2">
          {live && !isScheduled(p!) && (
            <Button variant="outline" asChild>
              <a href={`/blog/${p!.slug}`} target="_blank" rel="noreferrer">
                <ExternalLink /> View
              </a>
            </Button>
          )}
          <Button variant="outline" loading={busy === 'Draft saved' || busy === 'Saved'} onClick={() => save(live ? {} : { status: 'draft' }, live ? 'Saved' : 'Draft saved')}>
            {live ? 'Save changes' : 'Save draft'}
          </Button>
          {!live && (
            <Button loading={busy === 'Published'} onClick={() => save({ status: 'published', published_at: schedule ? new Date(schedule).toISOString() : new Date().toISOString() }, 'Published')} data-testid="blog-publish">
              {schedule ? <><CalendarClock /> Schedule</> : 'Publish'}
            </Button>
          )}
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-4">
          <Card>
            <CardContent className="space-y-3 p-4 sm:p-6">
              <input
                value={form.title}
                onChange={(e) => set('title', e.target.value)}
                placeholder="Post title"
                maxLength={200}
                aria-label="Title"
                className="w-full bg-transparent text-2xl font-semibold tracking-tight placeholder:text-muted-foreground/60 focus:outline-none sm:text-3xl"
                data-testid="blog-title"
              />
              <Textarea value={form.excerpt} onChange={(e) => set('excerpt', e.target.value)} placeholder="Summary: one or two sentences shown on cards and under the title (optional)" rows={2} maxLength={400} aria-label="Summary" className="resize-none" />
            </CardContent>
          </Card>

          <Card className="overflow-hidden">
            <div className="flex flex-wrap items-center gap-0.5 border-b bg-muted/40 px-2 py-1.5">
              {tools.map((t) => (
                <Tooltip key={t.label} content={t.label}>
                  <button type="button" onClick={t.run} aria-label={t.label} className="grid size-8 place-items-center rounded-md text-muted-foreground hover:bg-background hover:text-foreground">
                    <t.icon className="size-4" />
                  </button>
                </Tooltip>
              ))}
              <Tooltip content="Upload an image into the post">
                <button type="button" onClick={() => inlineFile.current?.click()} aria-label="Insert image" className="grid size-8 place-items-center rounded-md text-muted-foreground hover:bg-background hover:text-foreground">
                  {uploading === 'inline' ? <Loader2 className="size-4 animate-spin" /> : <ImagePlus className="size-4" />}
                </button>
              </Tooltip>
              <input ref={inlineFile} type="file" accept="image/png,image/jpeg,image/webp,image/gif" hidden onChange={onPick('inline')} />
              <div className="ml-auto flex rounded-md border bg-background p-0.5">
                {([['write', PenLine, 'Write'], ['split', Columns2, 'Split'], ['preview', Eye, 'Preview']] as const).map(([m, Icon, label]) => (
                  <button key={m} type="button" onClick={() => setMode(m)} aria-pressed={mode === m} className={cn('inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium', mode === m ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground')}>
                    <Icon className="size-3.5" /> <span className="hidden sm:inline">{label}</span>
                  </button>
                ))}
              </div>
            </div>
            <div className={cn('grid', mode === 'split' && 'lg:grid-cols-2')}>
              {mode !== 'preview' && (
                <textarea
                  ref={area}
                  value={form.content}
                  onChange={(e) => set('content', e.target.value)}
                  onPaste={(e) => {
                    const f = Array.from(e.clipboardData.files).find((x) => x.type.startsWith('image/'))
                    if (f) {
                      e.preventDefault()
                      void upload(f, 'inline')
                    }
                  }}
                  onDrop={(e) => {
                    const f = Array.from(e.dataTransfer.files).find((x) => x.type.startsWith('image/'))
                    if (f) {
                      e.preventDefault()
                      void upload(f, 'inline')
                    }
                  }}
                  placeholder={'Write in Markdown.\n\n## A section heading\n\nA paragraph with **bold**, *italic* and a [link](https://leadorbit.si).\n\n- A bullet point\n\n> **Tip:** paste or drop an image to upload it.'}
                  spellCheck
                  aria-label="Post content"
                  className={cn('min-h-[560px] w-full resize-y bg-background p-5 font-mono text-[13.5px] leading-relaxed focus:outline-none', mode === 'split' && 'lg:border-r')}
                  data-testid="blog-content"
                />
              )}
              {mode !== 'write' && (
                <div className="max-h-[760px] min-h-[560px] overflow-y-auto bg-white p-6 text-slate-900 sm:p-8" aria-label="Preview">
                  {form.content.trim() ? <Markdown source={form.content} /> : <p className="text-sm text-slate-400">The preview appears here as you write.</p>}
                </div>
              )}
            </div>
            <div className="flex justify-between border-t px-4 py-2 text-xs text-muted-foreground">
              <span>Markdown. Paste or drop images to upload them.</span>
              <span className="tabular-nums">
                {words.toLocaleString('en-IN')} words · {Math.max(1, Math.ceil(words / 220))} min read
              </span>
            </div>
          </Card>
        </div>

        <div className="space-y-4">
          <Panel title="Publishing">
            {live ? (
              <div className="space-y-3 text-sm">
                <p className="text-muted-foreground">
                  {isScheduled(p!) ? 'Goes live on ' : 'Published on '}
                  <strong className="text-foreground">{p!.published_at ? new Date(p!.published_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : ''}</strong>
                  {' · '}
                  {p!.views.toLocaleString('en-IN')} views
                </p>
                <Button variant="outline" size="sm" loading={busy === 'Moved to drafts'} onClick={() => save({ status: 'draft' }, 'Moved to drafts')}>
                  Unpublish
                </Button>
              </div>
            ) : (
              <Field label="Schedule (optional)" htmlFor="blog-schedule" hint="Leave empty to publish now.">
                <div className="flex gap-2">
                  <Input id="blog-schedule" type="datetime-local" value={schedule} onChange={(e) => setSchedule(e.target.value)} />
                  {schedule && (
                    <Button variant="ghost" size="icon" onClick={() => setSchedule('')} aria-label="Clear schedule">
                      <X />
                    </Button>
                  )}
                </div>
              </Field>
            )}
            <label className="flex cursor-pointer items-start gap-3 rounded-lg border p-3">
              <input type="checkbox" checked={form.featured} onChange={(e) => set('featured', e.target.checked)} className="mt-0.5 size-4 accent-[hsl(var(--primary))]" data-testid="blog-featured" />
              <span className="text-sm">
                <span className="font-medium">Feature on the home page</span>
                <span className="block text-xs text-muted-foreground">Shows in the “From the blog” slider once published.</span>
              </span>
            </label>
          </Panel>

          <Panel title="Cover image">
            <div className="relative aspect-[16/9] overflow-hidden rounded-lg border bg-muted">
              {form.cover_url ? (
                <>
                  <img src={form.cover_url} alt="" className="h-full w-full object-cover" />
                  <button onClick={() => set('cover_url', null)} aria-label="Remove cover" className="absolute right-2 top-2 grid size-7 place-items-center rounded-full bg-black/60 text-white hover:bg-black/80">
                    <X className="size-4" />
                  </button>
                </>
              ) : (
                <button onClick={() => coverFile.current?.click()} className="flex h-full w-full flex-col items-center justify-center gap-2 text-sm text-muted-foreground hover:text-foreground">
                  {uploading === 'cover' ? <Loader2 className="size-5 animate-spin" /> : <Upload className="size-5" />}
                  Upload a cover (16:9, up to 5 MB)
                </button>
              )}
            </div>
            <input ref={coverFile} type="file" accept="image/png,image/jpeg,image/webp,image/gif" hidden onChange={onPick('cover')} />
            {form.cover_url && (
              <Button variant="outline" size="sm" onClick={() => coverFile.current?.click()} loading={uploading === 'cover'}>
                Replace
              </Button>
            )}
            <Field label="Alt text" htmlFor="blog-alt" hint="Describes the image for screen readers and search.">
              <Input id="blog-alt" value={form.cover_alt} onChange={(e) => set('cover_alt', e.target.value)} maxLength={200} />
            </Field>
          </Panel>

          <Panel title="Details">
            <Field label="Category" htmlFor="blog-category">
              <Input id="blog-category" value={form.category} onChange={(e) => set('category', e.target.value)} maxLength={60} placeholder="e.g. Sales, Email, AI, Product updates" list="blog-categories" />
              <datalist id="blog-categories">
                {['Sales', 'Lead generation', 'Email marketing', 'AI', 'CRM', 'Automation', 'Product updates', 'Guides'].map((c) => (
                  <option key={c} value={c} />
                ))}
              </datalist>
            </Field>
            <Field label="Tags" htmlFor="blog-tags" hint="Comma separated, up to 10.">
              <Input id="blog-tags" value={form.tags} onChange={(e) => set('tags', e.target.value)} placeholder="leads, follow-up, whatsapp" />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Author" htmlFor="blog-author">
                <Input id="blog-author" value={form.author_name} onChange={(e) => set('author_name', e.target.value)} maxLength={120} placeholder="Your name" />
              </Field>
              <Field label="Role" htmlFor="blog-role">
                <Input id="blog-role" value={form.author_role} onChange={(e) => set('author_role', e.target.value)} maxLength={120} placeholder="Founder" />
              </Field>
            </div>
            <Field label="Link" htmlFor="blog-slug" hint={`leadorbit.si/blog/${form.slug || 'made-from-the-title'}`}>
              <Input id="blog-slug" value={form.slug} onChange={(e) => set('slug', e.target.value.toLowerCase().replace(/[^a-z0-9-]+/g, '-'))} maxLength={160} placeholder="made-from-the-title" />
            </Field>
          </Panel>

          <Panel title="Search & sharing">
            <div className="rounded-lg border bg-white p-3 text-left">
              <div className="truncate text-[11px] text-slate-500">leadorbit.si › blog › {form.slug || 'post'}</div>
              <div className="mt-0.5 line-clamp-1 text-[15px] text-[#1a0dab]">{seoTitle}</div>
              <div className="mt-0.5 line-clamp-2 text-xs leading-snug text-slate-600">{seoDesc}</div>
            </div>
            <Field label="SEO title" htmlFor="blog-seo-title" action={<Counter value={form.seo_title} max={60} />}>
              <Input id="blog-seo-title" value={form.seo_title} onChange={(e) => set('seo_title', e.target.value)} maxLength={200} placeholder={form.title || 'Defaults to the title'} />
            </Field>
            <Field label="Meta description" htmlFor="blog-seo-desc" action={<Counter value={form.seo_description} max={160} />}>
              <Textarea id="blog-seo-desc" value={form.seo_description} onChange={(e) => set('seo_description', e.target.value)} maxLength={300} rows={3} placeholder="Defaults to the summary" />
            </Field>
          </Panel>

          {id && (
            <Button variant="ghost" className="w-full text-destructive hover:text-destructive" onClick={() => setConfirmDelete(true)}>
              <Trash2 /> Delete post
            </Button>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title="Delete this post?"
        description="It is removed from the blog and the home page straight away. This cannot be undone."
        confirmLabel="Delete"
        destructive
        loading={busy === 'delete'}
        onConfirm={async () => {
          setBusy('delete')
          try {
            await blogApi.admin.remove(id!)
            await qc.invalidateQueries({ queryKey: ['blog'] })
            toast.success('Post deleted')
            onClose()
          } catch (e) {
            toast.error(errorMessage(e))
          } finally {
            setBusy(null)
            setConfirmDelete(false)
          }
        }}
      />
    </div>
  )
}
