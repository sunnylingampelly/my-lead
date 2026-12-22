/** Pieces shared by the WhatsApp pages, the automation step and the contact page: status badges, the variable
 *  mapper ({{1}} → a contact field or fixed text), a WhatsApp-style phone preview and the "send a template" dialog. */
import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Check, CheckCheck, Clock, Download, ExternalLink, FileText, Image as ImageIcon, Link2, MapPin, Paperclip, Phone, Reply, Video, XCircle } from 'lucide-react'
import { WhatsAppIcon } from '@/components/icons/WhatsAppIcon'
import { useApprovedTemplates, whatsappApi } from '@/api/whatsapp'
import { downloadFile } from '@/lib/download'
import { EmptyState } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn } from '@/lib/utils'
import type { WaButton, WaMediaFormat, WaMessage, WaMessageStatus, WaTemplateStatus, WaVariable, WaVariables } from '@/types/whatsapp'
import { avatarColor, CATEGORY_LABEL, clockTime, CONTACT_FIELDS, dayLabel, defaultVariables, fillBody, initials, previewValues, TEMPLATE_STATUS, templatePreviewProps, variablesComplete, WALLPAPER_DARK, WALLPAPER_LIGHT } from './format'

// ------------------------------------------------------------------ labels and badges

export function TemplateStatusBadge({ status }: { status: WaTemplateStatus }) {
  const s = TEMPLATE_STATUS[status] ?? { label: status, variant: 'outline' as const }
  return <Badge variant={s.variant}>{s.label}</Badge>
}

/** Tick marks for a sent message, like WhatsApp: one tick sent, two delivered, blue read. */
export function StatusTicks({ status, error, className }: { status: WaMessageStatus; error?: string | null; className?: string }) {
  const label = { queued: 'Waiting to send', sending: 'Sending', sent: 'Sent', delivered: 'Delivered', read: 'Read', failed: 'Failed', received: 'Received', skipped: 'Skipped' }[status] ?? status
  const cls = cn('inline size-3.5', className)
  return (
    <span title={error ? `${label}: ${error}` : label} aria-label={label} className="inline-flex items-center">
      {status === 'queued' || status === 'sending' ? (
        <Clock className={cls} />
      ) : status === 'sent' ? (
        <Check className={cls} />
      ) : status === 'delivered' ? (
        <CheckCheck className={cls} />
      ) : status === 'read' ? (
        <CheckCheck className={cn(cls, 'text-[#53bdeb]')} />
      ) : status === 'failed' || status === 'skipped' ? (
        <XCircle className={cn(cls, 'text-destructive')} />
      ) : null}
    </span>
  )
}

// ------------------------------------------------------------------ variables

/** For each {{n}}: a contact field (with a fallback when it's empty) or fixed text. */
export function VariableMapper({
  count,
  value,
  onChange,
  idPrefix = 'wv',
  examples,
}: {
  count: number
  value: WaVariables
  onChange: (v: WaVariables) => void
  idPrefix?: string
  examples?: string[]
}) {
  if (!count) return <p className="text-xs text-muted-foreground">This template has no variables.</p>
  const set = (i: number, v: WaVariable) => onChange({ ...value, [String(i)]: v })
  return (
    <div className="space-y-3" data-testid="variable-mapper">
      {Array.from({ length: count }, (_, idx) => {
        const i = idx + 1
        const v = value[String(i)] ?? { text: '' }
        const mode = 'field' in v ? v.field : '__text__'
        return (
          <div key={i} className="grid gap-2 rounded-md border p-2 sm:grid-cols-[64px_1fr_1fr] sm:items-end">
            <span className="font-mono text-xs font-semibold text-primary sm:pb-2.5">{`{{${i}}}`}</span>
            <Field label="Fill with" htmlFor={`${idPrefix}-${i}`}>
              <Select
                id={`${idPrefix}-${i}`}
                value={mode}
                onChange={(e) => set(i, e.target.value === '__text__' ? { text: 'text' in v ? v.text : '' } : { field: e.target.value, fallback: 'field' in v ? v.fallback : '' })}
              >
                <optgroup label="Contact field">
                  {CONTACT_FIELDS.map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="Same for everyone">
                  <option value="__text__">Fixed text</option>
                </optgroup>
              </Select>
            </Field>
            {'field' in v ? (
              <Field label="If empty, use" htmlFor={`${idPrefix}-${i}-fb`}>
                <Input id={`${idPrefix}-${i}-fb`} value={v.fallback ?? ''} maxLength={200} placeholder="there" onChange={(e) => set(i, { field: v.field, fallback: e.target.value })} />
              </Field>
            ) : (
              <Field label="Text" htmlFor={`${idPrefix}-${i}-tx`}>
                <Input id={`${idPrefix}-${i}-tx`} value={v.text} maxLength={200} placeholder={examples?.[idx] ?? ''} onChange={(e) => set(i, { text: e.target.value })} aria-invalid={!v.text.trim()} />
              </Field>
            )}
          </div>
        )
      })}
    </div>
  )
}

// ------------------------------------------------------------------ preview

/** Renders WhatsApp's *bold*, _italic_ and ~strike~ markers. */
function formatted(text: string) {
  const parts = text.split(/(\*[^*\n]+\*|_[^_\n]+_|~[^~\n]+~)/g)
  return parts.map((p, i) =>
    /^\*[^*]+\*$/.test(p) ? <strong key={i}>{p.slice(1, -1)}</strong> : /^_[^_]+_$/.test(p) ? <em key={i}>{p.slice(1, -1)}</em> : /^~[^~]+~$/.test(p) ? <s key={i}>{p.slice(1, -1)}</s> : p,
  )
}

// ------------------------------------------------------------------ WhatsApp look

/** A round avatar with initials, colored from the name (like WhatsApp's default avatars). */
export function WaAvatar({ name, size = 40, className }: { name: string; size?: number; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn('inline-flex shrink-0 select-none items-center justify-center rounded-full font-semibold text-white', className)}
      style={{ width: size, height: size, fontSize: Math.round(size * 0.38), background: avatarColor(name) }}
    >
      {initials(name)}
    </span>
  )
}

/** The chat background: WhatsApp's beige (dark: near-black) with a faint doodle pattern. */
export function WaWallpaper({ children, className, ...rest }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      {...rest}
      className={cn('bg-[#efeae2] [background-image:var(--wa-wp)] dark:bg-[#0b141a] dark:[background-image:var(--wa-wp-dark)]', className)}
      style={{ ['--wa-wp' as string]: WALLPAPER_LIGHT, ['--wa-wp-dark' as string]: WALLPAPER_DARK }}
    >
      {children}
    </div>
  )
}

/** The centered pill between days ("Today", "Yesterday", a date), or a system notice. */
export function WaPill({ children, tone = 'day' }: { children: React.ReactNode; tone?: 'day' | 'notice' }) {
  return (
    <div className="my-2 flex justify-center">
      <span
        className={cn(
          'rounded-lg px-3 py-1.5 text-center text-[12.5px] shadow-sm',
          tone === 'day' ? 'bg-white text-[#54656f] dark:bg-[#182229] dark:text-[#8696a0]' : 'max-w-[85%] bg-[#ffeecd] text-[#54656f] dark:bg-[#1d2a30] dark:text-[#ffd279]',
        )}
      >
        {children}
      </span>
    </div>
  )
}

export function WaDayPill({ iso }: { iso: string }) {
  return <WaPill>{dayLabel(iso)}</WaPill>
}

/** One message bubble as WhatsApp draws it: tail on the first of a group, time and ticks inside, template buttons
 * underneath. `body` uses WhatsApp's *bold* / _italic_ markers (a template's header and footer arrive that way). */
export function WaBubble({
  direction,
  body,
  time,
  status,
  error,
  first = true,
  label,
  buttons,
  placeholder,
  attachment,
}: {
  direction: 'in' | 'out'
  body: string | null
  time: string
  status?: WaMessageStatus
  error?: string | null
  first?: boolean
  label?: React.ReactNode
  buttons?: WaButton[]
  placeholder?: string
  /** A photo, video, audio player or file card shown above the text. */
  attachment?: React.ReactNode
}) {
  const out = direction === 'out'
  const bg = out ? 'bg-[#d9fdd3] dark:bg-[#005c4b]' : 'bg-white dark:bg-[#202c33]'
  const tailColor = out ? 'text-[#d9fdd3] dark:text-[#005c4b]' : 'text-white dark:text-[#202c33]'
  return (
    <div className={cn('flex', out ? 'justify-end' : 'justify-start', first ? 'mt-2' : 'mt-0.5')} data-testid="wa-message">
      <div className={cn('relative max-w-[min(65%,560px)]', out ? 'mr-2' : 'ml-2')}>
        {first && (
          <svg viewBox="0 0 8 13" width="8" height="13" aria-hidden="true" className={cn('absolute top-0', tailColor, out ? '-right-2' : '-left-2 -scale-x-100')}>
            <path fill="currentColor" d="M5.188 1H0v11.193l6.467-8.625C7.526 2.156 6.958 1 5.188 1z" />
          </svg>
        )}
        <div
          className={cn(
            'rounded-lg px-2 pb-1.5 pt-1.5 text-[14.2px] leading-[19px] text-[#111b21] shadow-[0_1px_0.5px_rgba(11,20,26,.13)] dark:text-[#e9edef]',
            bg,
            first && (out ? 'rounded-tr-none' : 'rounded-tl-none'),
            status === 'failed' && 'ring-1 ring-destructive',
          )}
        >
          {label && <div className="mb-0.5 flex items-center gap-1 text-[11.5px] font-medium text-[#667781] dark:text-[#8696a0]">{label}</div>}
          {attachment && <div className="-mx-1 mb-1">{attachment}</div>}
          <span className="whitespace-pre-wrap break-words" dir="auto">
            {body ? formatted(body) : attachment ? null : <span className="italic text-[#667781] dark:text-[#8696a0]">{placeholder ?? 'Message'}</span>}
          </span>
          {/* Reserve room so the time never overlaps the last line, as WhatsApp does. */}
          <span className="inline-block w-[68px]" aria-hidden="true" />
          <span className="float-right -mb-1 ml-2 mt-1.5 flex items-center gap-1 text-[11px] leading-none text-[#667781] dark:text-[#8696a0]">
            {time}
            {out && status && <StatusTicks status={status} error={error} className="size-[15px]" />}
          </span>
        </div>
        {!!buttons?.length && (
          <div className="mt-0.5 space-y-0.5">
            {buttons.map((b, i) => (
              <div key={i} className={cn('flex items-center justify-center gap-1.5 rounded-lg py-2 text-[14px] font-medium text-[#027eb5] shadow-[0_1px_0.5px_rgba(11,20,26,.13)] dark:text-[#53bdeb]', bg)}>
                {b.type === 'URL' ? <Link2 className="size-4" /> : b.type === 'PHONE_NUMBER' ? <Phone className="size-4" /> : <Reply className="size-4" />}
                {b.text || 'Button'}
              </div>
            ))}
          </div>
        )}
        {status === 'failed' && error && <p className="mt-0.5 text-right text-[11px] text-destructive">{error}</p>}
      </div>
    </div>
  )
}

const MEDIA_KINDS = ['image', 'sticker', 'video', 'audio', 'document']

function sizeText(n?: number | null) {
  if (!n) return ''
  return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`
}

/** A message's photo, video, audio or file, fetched with the signed-in session. */
function WaMedia({ m }: { m: WaMessage }) {
  const { app } = useWorkspace()
  const appId = app!.id
  // A template message with a photo, video or PDF header carries the header's kind.
  const kind = m.kind === 'template' ? (m.media?.kind ?? 'document') : m.kind
  const inline = ['image', 'sticker', 'video', 'audio'].includes(kind)
  const blob = useQuery({
    queryKey: ['whatsapp', appId, 'media', m.id],
    queryFn: () => whatsappApi(appId).mediaBlob(m.id),
    enabled: inline && !!m.media?.available,
    staleTime: Infinity,
    retry: false,
  })
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!blob.data) return
    const u = URL.createObjectURL(blob.data)
    setUrl(u)
    return () => URL.revokeObjectURL(u)
  }, [blob.data])
  const name = m.media?.filename || `WhatsApp ${m.kind}`
  if (kind === 'document' || !m.media?.available || blob.isError) {
    return (
      <div className="flex items-center gap-3 rounded-md bg-black/5 px-3 py-2.5 dark:bg-white/5">
        <FileText className="size-8 shrink-0 text-[#667781]" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-[13.5px]">{name}</p>
          <p className="text-[11.5px] text-[#667781] dark:text-[#8696a0]">{blob.isError || !m.media?.available ? 'Not available' : [m.media?.mime_type?.split('/')[1]?.toUpperCase(), sizeText(m.media?.size)].filter(Boolean).join(' · ')}</p>
        </div>
        {m.media?.available && !blob.isError && (
          <button
            type="button"
            className="rounded-full p-1.5 text-[#54656f] hover:bg-black/10 dark:text-[#aebac1] dark:hover:bg-white/10"
            aria-label={`Download ${name}`}
            title="Download"
            onClick={() => void downloadFile(`/apps/${appId}/whatsapp/messages/${m.id}/media?download=true`, name)}
          >
            <Download className="size-4" />
          </button>
        )}
      </div>
    )
  }
  if (!url) return <div className="flex h-40 w-56 animate-pulse items-center justify-center rounded-md bg-black/5 text-xs text-[#667781] dark:bg-white/5">Loading…</div>
  if (kind === 'video') return <video src={url} controls className="max-h-72 max-w-full rounded-md" />
  if (kind === 'audio') return <audio src={url} controls className="w-64 max-w-full" />
  return (
    <button type="button" onClick={() => window.open(url, '_blank', 'noopener')} className="block" aria-label="Open photo">
      <img src={url} alt={m.body || 'Photo'} className={cn('max-h-72 max-w-full rounded-md object-cover', m.kind === 'sticker' && 'max-h-36 bg-transparent')} />
    </button>
  )
}

/** A message from the API as a bubble. */
export function WaMessageBubble({ m, first }: { m: WaMessage; first: boolean }) {
  const out = m.direction === 'out'
  const isMedia = MEDIA_KINDS.includes(m.kind) || (m.kind === 'template' && !!m.media?.kind)
  const label =
    m.kind === 'template' ? (
      <>
        <FileText className="size-3" /> {m.campaign_id ? 'Broadcast' : 'Template'}
        {out && m.author ? ` · ${m.author.name}` : ''}
      </>
    ) : out && m.author ? (
      m.author.name
    ) : m.kind === 'location' ? (
      <>
        <MapPin className="size-3" /> Location
      </>
    ) : !isMedia && !['text', 'button', 'interactive', 'reaction'].includes(m.kind) ? (
      <>
        <Paperclip className="size-3" /> {m.kind}
      </>
    ) : null
  // Files someone sends without a caption arrive as "[image]": show the file, not the placeholder.
  const body = isMedia && m.body && /^\[\w+\]$/.test(m.body) ? null : m.body
  return (
    <WaBubble
      direction={m.direction}
      body={body}
      time={clockTime(m.created_at)}
      status={out ? m.status : undefined}
      error={m.error}
      first={first}
      label={label}
      attachment={isMedia ? <WaMedia m={m} /> : undefined}
      placeholder={`[${m.kind}]`}
    />
  )
}

/** A template's photo, video or PDF header for previews: a local file (url), a saved template's file (templateId), or
 *  just the kind while no file is chosen yet. */
export interface HeaderMedia {
  type: WaMediaFormat
  filename?: string | null
  url?: string | null
  templateId?: string
  /** Changes when the saved file changes, so the preview isn't stale. */
  version?: string | number
}

export function HeaderMediaBox({ media }: { media: HeaderMedia }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const fetchSaved = !media.url && !!media.templateId && media.type !== 'DOCUMENT'
  const blob = useQuery({
    queryKey: ['whatsapp', appId, 'template-header', media.templateId, media.version],
    queryFn: () => whatsappApi(appId).headerMediaBlob(media.templateId!),
    enabled: fetchSaved,
    staleTime: Infinity,
    retry: false,
  })
  const [saved, setSaved] = useState<string | null>(null)
  useEffect(() => {
    if (!blob.data) return
    const u = URL.createObjectURL(blob.data)
    setSaved(u)
    return () => URL.revokeObjectURL(u)
  }, [blob.data])
  const url = media.url ?? saved
  if (media.type === 'DOCUMENT')
    return (
      <div className="flex items-center gap-3 rounded-md bg-black/5 px-3 py-2.5 dark:bg-white/5">
        <FileText className="size-8 shrink-0 text-[#667781]" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-[13.5px]">{media.filename || 'Document'}</p>
          <p className="text-[11.5px] text-[#667781] dark:text-[#8696a0]">PDF</p>
        </div>
      </div>
    )
  if (!url) {
    const Icon = media.type === 'VIDEO' ? Video : ImageIcon
    return (
      <div className="flex h-36 w-full min-w-[200px] items-center justify-center rounded-md bg-black/5 text-[#667781] dark:bg-white/5" data-testid="wa-header-placeholder">
        <Icon className="size-10" aria-hidden />
        <span className="sr-only">{media.type === 'VIDEO' ? 'Video' : 'Photo'}</span>
      </div>
    )
  }
  if (media.type === 'VIDEO') return <video src={url} controls muted className="max-h-56 w-full rounded-md" />
  return <img src={url} alt={media.filename || 'Header photo'} className="max-h-56 w-full rounded-md object-cover" />
}

/** A WhatsApp-style phone screen with the message bubble. */
export function PhonePreview({ header, media, body, footer, buttons = [], values = [], businessName }: { header?: string | null; media?: HeaderMedia | null; body: string; footer?: string | null; buttons?: WaButton[]; values?: string[]; businessName?: string }) {
  const text = fillBody(body, values)
  return (
    <div className="mx-auto w-full max-w-[300px] overflow-hidden rounded-[28px] border-[6px] border-zinc-800 bg-zinc-800 shadow-pop" aria-label="WhatsApp preview" data-testid="wa-preview">
      <div className="flex items-center gap-2 bg-[#008069] px-3 py-2 text-white dark:bg-[#202c33]">
        <WaAvatar name={businessName || 'Business'} size={28} />
        <span className="truncate text-sm font-medium">{businessName || 'Your business'}</span>
      </div>
      <WaWallpaper className="min-h-[260px] py-2 pr-1">
        <WaBubble
          direction="in"
          body={[header ? `*${header}*` : null, text || null, footer ? `_${footer}_` : null].filter(Boolean).join('\n\n') || null}
          placeholder="Your message appears here"
          time="12:00"
          buttons={buttons}
          attachment={media ? <HeaderMediaBox media={media} /> : undefined}
        />
      </WaWallpaper>
    </div>
  )
}

// ------------------------------------------------------------------ gates

/** WhatsApp switched off on this server: a short note instead of the page. */
export function WhatsAppOff() {
  return <EmptyState icon={WhatsAppIcon} title="WhatsApp is coming soon" description="WhatsApp inbox, broadcasts and journeys are on their way to Lead Orbit. We'll let you know when they're ready." />
}

/** No number connected yet: points to Setup. */
export function NotConnected({ what = 'this' }: { what?: string }) {
  const { app, can } = useWorkspace()
  return (
    <EmptyState
      icon={WhatsAppIcon}
      title="Connect your WhatsApp number"
      description={`Connect your WhatsApp Business number to use ${what}. You can try everything with a test number first.`}
      action={
        can('settings.read') ? (
          <Button asChild>
            <Link to={`/apps/${app!.id}/whatsapp/setup`}>Go to WhatsApp setup</Link>
          </Button>
        ) : (
          <p className="text-sm text-muted-foreground">Ask an admin to connect it.</p>
        )
      }
    />
  )
}

// ------------------------------------------------------------------ send a template

/** Pick an approved template and fill its variables, then `onSend`. Used by the inbox and the contact page. */
export function SendTemplateDialog({
  open,
  onClose,
  title = 'Send a WhatsApp template',
  description,
  onSend,
  marketingBlocked,
}: {
  open: boolean
  onClose: () => void
  title?: string
  description?: React.ReactNode
  onSend: (templateId: string, variables: WaVariables) => Promise<void>
  /** The person hasn't opted in: marketing templates can't be sent to them. */
  marketingBlocked?: boolean
}) {
  const { app } = useWorkspace()
  const appId = app!.id
  const templates = useApprovedTemplates(appId, open)
  const [templateId, setTemplateId] = useState('')
  const [vars, setVars] = useState<WaVariables>({})
  const [busy, setBusy] = useState(false)
  const t = useMemo(() => templates.data?.find((x) => x.id === templateId), [templates.data, templateId])
  useEffect(() => {
    if (!open) {
      setTemplateId('')
      setVars({})
    }
  }, [open])
  const blocked = !!t && t.category === 'MARKETING' && !!marketingBlocked
  const ok = !!t && variablesComplete(t.variable_count, vars) && !blocked
  const send = async () => {
    if (!t) return
    setBusy(true)
    try {
      await onSend(t.id, vars)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-3xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description ?? 'Only templates Meta has approved can be sent. Lead Orbit adds a small fee from your wallet; Meta bills you for the message.'}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-5 md:grid-cols-[minmax(0,1fr)_300px]">
          <div className="space-y-4">
            <Field label="Template" htmlFor="st-template">
              <Select
                id="st-template"
                value={templateId}
                onChange={(e) => {
                  setTemplateId(e.target.value)
                  setVars(defaultVariables(templates.data?.find((x) => x.id === e.target.value)?.variable_count ?? 0))
                }}
                data-testid="send-template-select"
              >
                <option value="">{templates.isLoading ? 'Loading…' : templates.data?.length ? 'Choose a template…' : 'No approved templates yet'}</option>
                {templates.data?.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name} · {x.language_label} · {CATEGORY_LABEL[x.category] ?? x.category}
                  </option>
                ))}
              </Select>
            </Field>
            {templates.data?.length === 0 && (
              <p className="text-xs text-muted-foreground">
                <Link className="inline-flex items-center gap-1 font-medium text-primary hover:underline" to={`/apps/${appId}/whatsapp/templates`}>
                  Create a template <ExternalLink className="size-3" />
                </Link>{' '}
                and wait for Meta to approve it (usually minutes).
              </p>
            )}
            {blocked && (
              <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-xs text-warning-strong">
                This is a marketing template and this person hasn't opted in to WhatsApp. Choose a utility template, or record their opt-in first.
              </p>
            )}
            {t && <VariableMapper count={t.variable_count} value={vars} onChange={setVars} idPrefix="st" examples={t.examples} />}
          </div>
          <PhonePreview {...(t ? templatePreviewProps(t) : { body: '' })} values={t ? previewValues(t.variable_count, vars, t.examples) : []} businessName={app?.name} />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={send} loading={busy} disabled={!ok} data-testid="send-template">
            Send
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
