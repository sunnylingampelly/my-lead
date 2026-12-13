/** Pieces shared by the WhatsApp pages, the automation step and the contact page: status badges, the variable
 *  mapper ({{1}} → a contact field or fixed text), a WhatsApp-style phone preview and the "send a template" dialog. */
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Check, CheckCheck, Clock, ExternalLink, Link2, Phone, Reply, XCircle } from 'lucide-react'
import { WhatsAppIcon } from '@/components/icons/WhatsAppIcon'
import { useApprovedTemplates } from '@/api/whatsapp'
import { EmptyState } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn } from '@/lib/utils'
import type { WaButton, WaMessageStatus, WaTemplateStatus, WaVariable, WaVariables } from '@/types/whatsapp'
import { CATEGORY_LABEL, CONTACT_FIELDS, defaultVariables, fillBody, previewValues, TEMPLATE_STATUS, templatePreviewProps, variablesComplete } from './format'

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
        <CheckCheck className={cn(cls, 'text-sky-500')} />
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

/** A WhatsApp-style phone screen with the message bubble. */
export function PhonePreview({ header, body, footer, buttons = [], values = [], businessName }: { header?: string | null; body: string; footer?: string | null; buttons?: WaButton[]; values?: string[]; businessName?: string }) {
  const text = fillBody(body, values)
  return (
    <div className="mx-auto w-full max-w-[300px] overflow-hidden rounded-[28px] border-[6px] border-zinc-800 bg-zinc-800 shadow-pop" aria-label="WhatsApp preview" data-testid="wa-preview">
      <div className="flex items-center gap-2 bg-[#075e54] px-3 py-2 text-white">
        <span className="flex size-7 items-center justify-center rounded-full bg-white/20 text-xs font-semibold">{(businessName ?? 'B').slice(0, 1).toUpperCase()}</span>
        <span className="truncate text-sm font-medium">{businessName || 'Your business'}</span>
      </div>
      <div className="min-h-[260px] bg-[#e5ddd5] p-3 dark:bg-[#0b141a]">
        <div className="max-w-[92%] rounded-lg rounded-tl-none bg-white text-[13px] leading-snug text-zinc-900 shadow-sm dark:bg-[#202c33] dark:text-zinc-100">
          <div className="space-y-1 px-2.5 pb-1 pt-2">
            {header && <p className="font-semibold">{header}</p>}
            <p className="whitespace-pre-wrap break-words" dir="auto">
              {text ? formatted(text) : <span className="text-zinc-400">Your message appears here</span>}
            </p>
            {footer && <p className="text-[11px] text-zinc-500 dark:text-zinc-400">{footer}</p>}
            <p className="text-right text-[10px] text-zinc-500 dark:text-zinc-400">12:00</p>
          </div>
          {buttons.length > 0 && (
            <div className="divide-y border-t dark:divide-zinc-700 dark:border-zinc-700">
              {buttons.map((b, i) => (
                <div key={i} className="flex items-center justify-center gap-1.5 py-1.5 text-[13px] font-medium text-sky-600 dark:text-sky-400">
                  {b.type === 'URL' ? <Link2 className="size-3.5" /> : b.type === 'PHONE_NUMBER' ? <Phone className="size-3.5" /> : <Reply className="size-3.5" />}
                  {b.text || 'Button'}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ gates

/** WhatsApp switched off on this server: a short note instead of the page. */
export function WhatsAppOff() {
  return <EmptyState icon={WhatsAppIcon} title="WhatsApp isn't switched on yet" description="WhatsApp messaging isn't available on Lead Orbit yet. Check back soon." />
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
