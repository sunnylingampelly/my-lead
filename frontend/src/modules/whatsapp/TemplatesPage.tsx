/** WhatsApp > Templates: the messages Meta must approve before they can be sent outside the 24-hour window (and in
 *  broadcasts and workflows). Write one with a live phone preview, save it as a draft or send it to Meta for review,
 *  and pull the latest statuses from Meta. */
import { useEffect, useMemo, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Braces, FileText, Image as ImageIcon, Pencil, Plus, RefreshCw, Send, Trash2, Upload, Video, X } from 'lucide-react'
import { ApiError, errorMessage } from '@/api/client'
import { useWhatsAppStatus, useWhatsAppTemplates, whatsappApi, wqk } from '@/api/whatsapp'
import { EmptyState, ErrorState, FullPageSpinner, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn, timeAgo } from '@/lib/utils'
import type { WaButton, WaCategory, WaMediaFormat, WaTemplate } from '@/types/whatsapp'
import { NotConnected, PhonePreview, TemplateStatusBadge, WhatsAppOff } from './components'
import { CATEGORY_LABEL, variableCount } from './format'

/** Languages Meta accepts here (backend: services/whatsapp/templates.LANGUAGES). */
const LANGUAGES: [string, string][] = [
  ['en', 'English'],
  ['en_US', 'English (US)'],
  ['en_GB', 'English (UK)'],
  ['hi', 'Hindi'],
  ['ta', 'Tamil'],
  ['te', 'Telugu'],
  ['kn', 'Kannada'],
  ['ml', 'Malayalam'],
  ['mr', 'Marathi'],
  ['bn', 'Bengali'],
  ['gu', 'Gujarati'],
  ['pa_IN', 'Punjabi'],
  ['ur', 'Urdu'],
  ['ar', 'Arabic'],
]

const editable = (t: WaTemplate) => t.status === 'draft' || t.status === 'rejected'

export function WhatsAppTemplatesPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const enabled = !!app?.whatsapp_enabled
  const status = useWhatsAppStatus(appId, enabled)
  const templates = useWhatsAppTemplates(appId, enabled)
  const qc = useQueryClient()
  const [editing, setEditing] = useState<WaTemplate | 'new' | null>(null)
  const [del, setDel] = useState<WaTemplate | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const write = can('whatsapp.write')

  if (!enabled) return <WhatsAppOff />
  if (status.isLoading) return <FullPageSpinner />
  if (status.isError) return <ErrorState error={status.error} onRetry={() => status.refetch()} />
  const connected = !!status.data?.connected
  const refresh = () => qc.invalidateQueries({ queryKey: wqk.templates(appId) })

  const run = async (key: string, fn: () => Promise<unknown>, ok?: string) => {
    setBusy(key)
    try {
      await fn()
      if (ok) toast.success(ok)
      refresh()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div>
      <PageHeader
        title="WhatsApp templates"
        description="Messages Meta approves for sending after the 24-hour window, in broadcasts and in workflows. Approval usually takes minutes."
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'WhatsApp', to: `/apps/${appId}/whatsapp` }, { label: 'Templates' }]}
        actions={
          connected && (
            <>
              <Button
                variant="outline"
                loading={busy === 'sync'}
                onClick={() =>
                  run('sync', async () => {
                    const r = await whatsappApi(appId).syncTemplates()
                    toast.success(r.updated ? `${r.updated} template${r.updated === 1 ? '' : 's'} updated` : 'Everything is up to date')
                  })
                }
                data-testid="wa-sync"
              >
                <RefreshCw /> Sync from Meta
              </Button>
              {write && (
                <Button onClick={() => setEditing('new')} data-testid="wa-new-template">
                  <Plus /> New template
                </Button>
              )}
            </>
          )
        }
      />
      <Card>
        {!connected ? (
          <NotConnected what="templates" />
        ) : templates.isLoading ? (
          <LoadingRows />
        ) : templates.isError ? (
          <ErrorState error={templates.error} onRetry={() => templates.refetch()} />
        ) : !templates.data?.length ? (
          <EmptyState
            icon={FileText}
            title="No templates yet"
            description="Write your first template, for example a welcome message or an appointment reminder."
            action={
              write && (
                <Button onClick={() => setEditing('new')}>
                  <Plus /> New template
                </Button>
              )
            }
          />
        ) : (
          <Table>
            <THead>
              <TR>
                <TH>Name</TH>
                <TH>Category</TH>
                <TH>Language</TH>
                <TH>Status</TH>
                <TH>Updated</TH>
                <TH className="text-right">
                  <span className="sr-only">Actions</span>
                </TH>
              </TR>
            </THead>
            <TBody>
              {templates.data.map((t) => (
                <TR key={t.id} data-testid="wa-template-row">
                  <TD>
                    <button type="button" className="text-left font-medium hover:underline" onClick={() => setEditing(t)}>
                      {t.name}
                    </button>
                    <p className="max-w-md truncate text-xs text-muted-foreground">{t.body}</p>
                  </TD>
                  <TD>{CATEGORY_LABEL[t.category] ?? t.category}</TD>
                  <TD>{t.language_label}</TD>
                  <TD>
                    <TemplateStatusBadge status={t.status} />
                    {t.status === 'rejected' && t.rejected_reason && <p className="mt-1 max-w-xs text-xs text-destructive">{t.rejected_reason}</p>}
                  </TD>
                  <TD className="text-xs text-muted-foreground">{timeAgo(t.updated_at)}</TD>
                  <TD className="text-right">
                    <div className="flex justify-end gap-1">
                      {write && editable(t) && (
                        <>
                          <Button size="sm" variant="outline" loading={busy === `submit:${t.id}`} onClick={() => run(`submit:${t.id}`, () => whatsappApi(appId).submitTemplate(t.id), 'Sent to Meta for review')}>
                            <Send /> Send for review
                          </Button>
                          <Button size="icon" variant="ghost" aria-label={`Edit ${t.name}`} onClick={() => setEditing(t)}>
                            <Pencil />
                          </Button>
                        </>
                      )}
                      {write && (
                        <Button size="icon" variant="ghost" className="text-destructive" aria-label={`Delete ${t.name}`} onClick={() => setDel(t)}>
                          <Trash2 />
                        </Button>
                      )}
                    </div>
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </Card>
      {editing && <TemplateEditor template={editing === 'new' ? null : editing} readOnly={!write || (editing !== 'new' && !editable(editing))} onClose={() => setEditing(null)} onSaved={refresh} />}
      <ConfirmDialog
        open={!!del}
        onOpenChange={(o) => !o && setDel(null)}
        title={`Delete “${del?.name ?? ''}”?`}
        description="It's also removed from Meta. Broadcasts and workflows that use it will stop sending it."
        confirmLabel="Delete"
        destructive
        loading={busy === 'delete'}
        onConfirm={() =>
          run('delete', async () => {
            await whatsappApi(appId).deleteTemplate(del!.id)
            setDel(null)
          }, 'Template deleted')
        }
      />
    </div>
  )
}

// ------------------------------------------------------------------ editor

type HeaderKind = 'NONE' | 'TEXT' | WaMediaFormat

/** The header file: the saved one (no token) or a new upload (token, plus a local preview url). */
interface HeaderFile {
  type: WaMediaFormat
  filename: string
  size: number
  token?: string
  url?: string
}

const HEADER_KINDS: { key: HeaderKind; label: string }[] = [
  { key: 'NONE', label: 'None' },
  { key: 'TEXT', label: 'Text' },
  { key: 'IMAGE', label: 'Photo' },
  { key: 'VIDEO', label: 'Video' },
  { key: 'DOCUMENT', label: 'PDF' },
]
const ACCEPT: Record<WaMediaFormat, string> = { IMAGE: 'image/jpeg,image/png,.jpg,.jpeg,.png', VIDEO: 'video/mp4,.mp4', DOCUMENT: 'application/pdf,.pdf' }
const FILE_HINT: Record<WaMediaFormat, string> = { IMAGE: 'JPG or PNG, up to 5 MB', VIDEO: 'MP4, up to 16 MB', DOCUMENT: 'PDF, up to 16 MB' }

interface Form {
  name: string
  language: string
  category: WaCategory
  headerKind: HeaderKind
  header: string
  headerFile: HeaderFile | null
  body: string
  footer: string
  buttons: WaButton[]
  examples: string[]
}

const fromTemplate = (t: WaTemplate | null): Form => {
  if (!t) return { name: '', language: 'en', category: 'MARKETING', headerKind: 'NONE', header: '', headerFile: null, body: '', footer: '', buttons: [], examples: [] }
  const h = t.header
  return {
    name: t.name,
    language: t.language,
    category: t.category,
    headerKind: h ? h.type : 'NONE',
    header: h?.type === 'TEXT' ? h.text : '',
    headerFile: h && h.type !== 'TEXT' ? { type: h.type, filename: h.filename, size: h.size } : null,
    body: t.body,
    footer: t.footer ?? '',
    buttons: t.buttons,
    examples: t.examples,
  }
}

function TemplateEditor({ template, readOnly, onClose, onSaved }: { template: WaTemplate | null; readOnly: boolean; onClose: () => void; onSaved: () => void }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const api = whatsappApi(appId)
  const [f, setF] = useState<Form>(() => fromTemplate(template))
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState<'draft' | 'submit' | null>(null)
  const [uploading, setUploading] = useState(false)
  const bodyRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  // Free the local preview of an uploaded file when it's replaced or the editor closes.
  const previewUrl = f.headerFile?.url
  useEffect(() => () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl)
  }, [previewUrl])
  const mediaKind = f.headerKind !== 'NONE' && f.headerKind !== 'TEXT' ? f.headerKind : null
  const file = mediaKind && f.headerFile?.type === mediaKind ? f.headerFile : null

  const pickFile = async (picked: File | undefined) => {
    if (!picked || !mediaKind) return
    setUploading(true)
    setErrors((e) => ({ ...e, header: '' }))
    try {
      const up = await api.uploadHeaderMedia(picked)
      if (up.type !== mediaKind) throw new Error(`That file is a ${up.type === 'DOCUMENT' ? 'PDF' : up.type.toLowerCase()}, not a ${mediaKind === 'DOCUMENT' ? 'PDF' : mediaKind === 'IMAGE' ? 'photo' : 'video'}.`)
      set({ headerFile: { type: up.type, filename: up.filename, size: up.size, token: up.token, url: URL.createObjectURL(picked) } })
    } catch (e) {
      setErrors((cur) => ({ ...cur, header: errorMessage(e) }))
    } finally {
      setUploading(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }
  const count = useMemo(() => variableCount(f.body), [f.body])
  const set = (patch: Partial<Form>) => setF((cur) => ({ ...cur, ...patch }))

  const insertVariable = () => {
    const next = `{{${count + 1}}}`
    const el = bodyRef.current
    const pos = el ? el.selectionStart : f.body.length
    const end = el ? el.selectionEnd : f.body.length
    set({ body: f.body.slice(0, pos) + next + f.body.slice(end) })
    requestAnimationFrame(() => {
      el?.focus()
      el?.setSelectionRange(pos + next.length, pos + next.length)
    })
  }
  const setButton = (i: number, b: WaButton) => set({ buttons: f.buttons.map((x, j) => (j === i ? b : x)) })

  const localCheck = (): Record<string, string> => {
    const e: Record<string, string> = {}
    if (!/^[a-z0-9_]{1,120}$/.test(f.name)) e.name = 'Use lowercase letters, numbers and underscores (e.g. diwali_offer).'
    if (!f.body.trim()) e.body = 'Write the message.'
    if (f.headerKind === 'TEXT' && !f.header.trim()) e.header = 'Write the header, or choose None.'
    if (mediaKind && !file) e.header = `Choose a ${mediaKind === 'DOCUMENT' ? 'PDF' : mediaKind === 'IMAGE' ? 'photo' : 'video'} for the header.`
    if (count && f.examples.slice(0, count).filter((x) => x?.trim()).length < count) e.examples = 'Give an example for each variable; Meta uses them to review the template.'
    for (const b of f.buttons) {
      if (!b.text.trim()) e.buttons = 'Each button needs a label.'
      else if (b.type === 'URL' && !b.url.startsWith('https://')) e.buttons = 'A link button needs an https:// address.'
      else if (b.type === 'PHONE_NUMBER' && !/^\+\d{7,15}$/.test(b.phone)) e.buttons = 'A call button needs a number with its country code, e.g. +919876543210.'
    }
    return e
  }

  const save = async (submit: boolean) => {
    const local = localCheck()
    setErrors(local)
    if (Object.keys(local).length) return
    setBusy(submit ? 'submit' : 'draft')
    // A new file goes as its upload token; an unchanged saved file is left out (the server keeps it); "" removes.
    const header = f.headerKind === 'TEXT' ? f.header.trim() : mediaKind ? null : ''
    const fields = {
      category: f.category,
      ...(header !== null ? { header } : {}),
      ...(file?.token ? { header_media: file.token } : {}),
      body: f.body.trim(),
      footer: f.footer.trim() || null,
      buttons: f.buttons,
      examples: f.examples.slice(0, count).map((x) => x.trim()),
    }
    try {
      let t: WaTemplate
      if (template) {
        t = await api.updateTemplate(template.id, fields)
        if (submit) t = await api.submitTemplate(template.id)
      } else {
        t = await api.createTemplate({ name: f.name, language: f.language, header: null, ...fields, submit })
      }
      onSaved()
      if (t.status === 'rejected') toast.error(t.rejected_reason ? `Meta rejected it: ${t.rejected_reason}` : 'Meta rejected the template')
      else toast.success(submit ? (t.status === 'approved' ? 'Template approved' : 'Sent to Meta for review') : 'Draft saved')
      onClose()
    } catch (e) {
      const field = e instanceof ApiError ? ((e.details as { field?: string } | null)?.field ?? null) : null
      if (field) setErrors({ [field]: errorMessage(e) })
      else if (e instanceof ApiError && Object.keys(e.fieldErrors()).length) setErrors(e.fieldErrors())
      else toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92vh] max-w-5xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{template ? (readOnly ? template.name : `Edit ${template.name}`) : 'New WhatsApp template'}</DialogTitle>
          <DialogDescription>
            {readOnly && template && !editable(template)
              ? 'Meta doesn’t allow changing a template once it’s in review or approved. Make a new one instead.'
              : 'Keep it short and clear. Meta reviews every template before it can be sent.'}
          </DialogDescription>
        </DialogHeader>
        <fieldset disabled={readOnly} className="grid gap-6 md:grid-cols-[minmax(0,1fr)_300px]">
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Name" htmlFor="wt-name" error={errors.name} hint="Lowercase letters, numbers and underscores. People don’t see it.">
                <Input
                  id="wt-name"
                  value={f.name}
                  disabled={!!template}
                  maxLength={120}
                  placeholder="diwali_offer"
                  onChange={(e) => set({ name: e.target.value.toLowerCase().replace(/\s+/g, '_') })}
                  aria-invalid={!!errors.name}
                  data-testid="wt-name"
                />
              </Field>
              <Field label="Language" htmlFor="wt-lang" error={errors.language}>
                <Select id="wt-lang" value={f.language} disabled={!!template} onChange={(e) => set({ language: e.target.value })}>
                  {LANGUAGES.map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
            <div className="space-y-1.5">
              <span className="text-sm font-medium">Category</span>
              <div className="grid gap-2 sm:grid-cols-2" role="radiogroup" aria-label="Category">
                {(
                  [
                    ['MARKETING', 'Marketing', 'Offers, news and reminders to come back. Only goes to people who opted in.'],
                    ['UTILITY', 'Utility', 'Updates about something they asked for: bookings, orders, payments.'],
                  ] as const
                ).map(([k, label, help]) => (
                  <label key={k} className={cn('flex cursor-pointer items-start gap-2 rounded-lg border p-3 text-sm', f.category === k && 'border-primary bg-accent/40')}>
                    <input type="radio" name="wt-cat" className="mt-1 accent-[hsl(var(--primary))]" checked={f.category === k} onChange={() => set({ category: k })} />
                    <span>
                      <span className="font-medium">{label}</span>
                      <span className="block text-xs text-muted-foreground">{help}</span>
                    </span>
                  </label>
                ))}
              </div>
              {errors.category && <p className="text-xs font-medium text-destructive">{errors.category}</p>}
            </div>
            <div className="space-y-2">
              <span className="text-sm font-medium" id="wt-header-kind">
                Header (optional)
              </span>
              <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-labelledby="wt-header-kind">
                {HEADER_KINDS.map(({ key, label }) => (
                  <button
                    key={key}
                    type="button"
                    role="radio"
                    aria-checked={f.headerKind === key}
                    onClick={() => set({ headerKind: key })}
                    className={cn('rounded-full border px-3 py-1 text-xs font-medium', f.headerKind === key ? 'border-primary bg-accent text-accent-foreground' : 'text-muted-foreground hover:bg-muted')}
                    data-testid={`wt-header-${key.toLowerCase()}`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {f.headerKind === 'TEXT' && (
                <Field label="Header text" htmlFor="wt-header" error={errors.header} hint={`${f.header.length}/60 · plain text, shown in bold`}>
                  <Input id="wt-header" value={f.header} maxLength={60} onChange={(e) => set({ header: e.target.value })} />
                </Field>
              )}
              {mediaKind && (
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-3 rounded-lg border border-dashed p-3">
                    {mediaKind === 'IMAGE' ? <ImageIcon className="size-5 text-muted-foreground" /> : mediaKind === 'VIDEO' ? <Video className="size-5 text-muted-foreground" /> : <FileText className="size-5 text-muted-foreground" />}
                    <div className="min-w-0 flex-1 text-sm">
                      {file ? <p className="truncate font-medium">{file.filename}</p> : <p className="text-muted-foreground">No file chosen</p>}
                      <p className="text-xs text-muted-foreground">{FILE_HINT[mediaKind]}. Meta reviews it with the template; it's sent with every message.</p>
                    </div>
                    {!readOnly && (
                      <>
                        <input ref={fileRef} type="file" accept={ACCEPT[mediaKind]} className="sr-only" id="wt-header-file" onChange={(e) => void pickFile(e.target.files?.[0])} data-testid="wt-header-file" />
                        <Button type="button" size="sm" variant="outline" loading={uploading} onClick={() => fileRef.current?.click()}>
                          <Upload /> {file ? 'Replace' : 'Choose file'}
                        </Button>
                      </>
                    )}
                  </div>
                  {errors.header && <p className="text-xs font-medium text-destructive">{errors.header}</p>}
                </div>
              )}
            </div>
            <Field
              label="Message"
              htmlFor="wt-body"
              error={errors.body}
              hint={`${f.body.length}/1024 · use *bold* and _italic_. Variables like {{1}} are filled per person when sending.`}
              action={
                !readOnly && (
                  <button type="button" className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline" onClick={insertVariable} data-testid="wt-insert-var">
                    <Braces className="size-3" /> Insert variable
                  </button>
                )
              }
            >
              <Textarea id="wt-body" ref={bodyRef} rows={6} maxLength={1024} value={f.body} onChange={(e) => set({ body: e.target.value })} aria-invalid={!!errors.body} placeholder="Hi {{1}}, our Diwali sale is on! Get 20% off until Sunday." data-testid="wt-body" />
            </Field>
            {count > 0 && (
              <div className="space-y-2 rounded-lg border p-3">
                <p className="text-sm font-medium">Example for each variable</p>
                <p className="text-xs text-muted-foreground">Meta uses these to review the template. They’re not sent to anyone.</p>
                <div className="grid gap-2 sm:grid-cols-2">
                  {Array.from({ length: count }, (_, i) => (
                    <Field key={i} label={`{{${i + 1}}}`} htmlFor={`wt-ex-${i}`}>
                      <Input
                        id={`wt-ex-${i}`}
                        value={f.examples[i] ?? ''}
                        maxLength={200}
                        placeholder={i === 0 ? 'Priya' : ''}
                        onChange={(e) => {
                          const ex = [...f.examples]
                          while (ex.length < count) ex.push('')
                          ex[i] = e.target.value
                          set({ examples: ex })
                        }}
                        aria-invalid={!!errors.examples && !f.examples[i]?.trim()}
                      />
                    </Field>
                  ))}
                </div>
                {errors.examples && <p className="text-xs font-medium text-destructive">{errors.examples}</p>}
              </div>
            )}
            <Field label="Footer (optional)" htmlFor="wt-footer" error={errors.footer} hint={`${f.footer.length}/60 · small grey text, e.g. “Reply STOP to opt out”`}>
              <Input id="wt-footer" value={f.footer} maxLength={60} onChange={(e) => set({ footer: e.target.value })} />
            </Field>
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-sm font-medium">Buttons (optional, up to 3)</span>
                {!readOnly && f.buttons.length < 3 && (
                  <button type="button" className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline" onClick={() => set({ buttons: [...f.buttons, { type: 'QUICK_REPLY', text: '' }] })} data-testid="wt-add-button">
                    <Plus className="size-3" /> Add button
                  </button>
                )}
              </div>
              {f.buttons.map((b, i) => (
                <div key={i} className="grid gap-2 rounded-md border p-2 sm:grid-cols-[150px_1fr_1fr_auto] sm:items-end">
                  <Field label="Type" htmlFor={`wt-bt-${i}`}>
                    <Select
                      id={`wt-bt-${i}`}
                      value={b.type}
                      onChange={(e) => {
                        const type = e.target.value as WaButton['type']
                        setButton(i, type === 'URL' ? { type, text: b.text, url: 'https://' } : type === 'PHONE_NUMBER' ? { type, text: b.text, phone: '+91' } : { type, text: b.text })
                      }}
                    >
                      <option value="QUICK_REPLY">Quick reply</option>
                      <option value="URL">Visit website</option>
                      <option value="PHONE_NUMBER">Call phone</option>
                    </Select>
                  </Field>
                  <Field label="Label" htmlFor={`wt-bl-${i}`}>
                    <Input id={`wt-bl-${i}`} value={b.text} maxLength={25} placeholder="Yes, interested" onChange={(e) => setButton(i, { ...b, text: e.target.value })} />
                  </Field>
                  {b.type === 'URL' ? (
                    <Field label="Website address" htmlFor={`wt-bu-${i}`}>
                      <Input id={`wt-bu-${i}`} type="url" value={b.url} maxLength={2000} onChange={(e) => setButton(i, { ...b, url: e.target.value })} />
                    </Field>
                  ) : b.type === 'PHONE_NUMBER' ? (
                    <Field label="Phone (with country code)" htmlFor={`wt-bp-${i}`}>
                      <Input id={`wt-bp-${i}`} value={b.phone} maxLength={16} placeholder="+919876543210" onChange={(e) => setButton(i, { ...b, phone: e.target.value.replace(/[^\d+]/g, '') })} />
                    </Field>
                  ) : (
                    <span className="hidden sm:block" />
                  )}
                  {!readOnly && (
                    <Button type="button" size="icon" variant="ghost" aria-label="Remove button" onClick={() => set({ buttons: f.buttons.filter((_, j) => j !== i) })}>
                      <X />
                    </Button>
                  )}
                </div>
              ))}
              {errors.buttons && <p className="text-xs font-medium text-destructive">{errors.buttons}</p>}
            </div>
            {template?.status === 'rejected' && template.rejected_reason && (
              <p className="rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-xs text-danger-strong">Meta’s reason: {template.rejected_reason}</p>
            )}
          </div>
          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground">Preview</p>
            <PhonePreview
              header={f.headerKind === 'TEXT' ? f.header : null}
              media={mediaKind ? { type: mediaKind, filename: file?.filename, url: file?.url ?? null, templateId: file && !file.token ? template?.id : undefined, version: file ? `${file.filename}:${file.size}` : undefined } : null}
              body={f.body} footer={f.footer} buttons={f.buttons} values={f.examples} businessName={app?.name} />
          </div>
        </fieldset>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {readOnly ? 'Close' : 'Cancel'}
          </Button>
          {!readOnly && (
            <>
              <Button variant="outline" onClick={() => save(false)} loading={busy === 'draft'} disabled={!!busy || uploading} data-testid="wt-save-draft">
                Save draft
              </Button>
              <Button onClick={() => save(true)} loading={busy === 'submit'} disabled={!!busy || uploading} data-testid="wt-submit">
                <Send /> Save and send to Meta for review
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
