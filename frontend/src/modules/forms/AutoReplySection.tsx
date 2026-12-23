/** Settings → Auto-reply: a thank-you email to the person who submitted the form, sent from the
 * application's own verified sender and charged like any other email, with a live preview. */
import { useRef, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { AlertTriangle, Mail } from 'lucide-react'
import { AiButton, DraftWithAiDialog } from '@/components/AiWriting'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { formatMoney } from '@/lib/money'
import { formsApi } from '@/api/forms'
import { useDebounced } from '../crm/hooks'
import type { FormAutoReply, FormOut, FormSettings, FormsMeta } from '@/types/forms'
import { Section, Switch } from './ui'
import { productName } from '@/lib/brand'

const DEFAULT_AUTOREPLY: FormAutoReply = {
  enabled: false,
  sender_id: null,
  subject: 'Thanks for getting in touch, {{first_name | default: "there"}}',
  body: 'Hi {{first_name | default: "there"}},\n\nThanks for contacting us through {{form_name}}. We\'ve received your details and will get back to you soon.\n\nBest regards',
}

const MERGE_FIELDS = ['first_name', 'last_name', 'full_name', 'email', 'phone', 'company', 'form_name'] as const

export function AutoReplySection({ appId, form, settings, set, meta }: { appId: string; form: FormOut; settings: FormSettings; set: (p: Partial<FormSettings>) => void; meta?: FormsMeta }) {
  const ar = { ...DEFAULT_AUTOREPLY, ...settings.autoreply }
  const setAr = (p: Partial<FormAutoReply>) => set({ autoreply: { ...ar, ...p } })
  const subjectRef = useRef<HTMLInputElement>(null)
  const bodyRef = useRef<HTMLTextAreaElement>(null)
  const lastFocus = useRef<'subject' | 'body'>('body')
  const [drafting, setDrafting] = useState(false)
  const noSender = !!meta && meta.senders.length === 0
  const price = meta?.email_price

  const insert = (name: string) => {
    const token = `{{${name}}}`
    if (lastFocus.current === 'subject') {
      const el = subjectRef.current
      const v = ar.subject
      const at = el?.selectionStart ?? v.length
      setAr({ subject: (v.slice(0, at) + token + v.slice(el?.selectionEnd ?? at)).slice(0, 200) })
    } else {
      const el = bodyRef.current
      const v = ar.body
      const at = el?.selectionStart ?? v.length
      setAr({ body: (v.slice(0, at) + token + v.slice(el?.selectionEnd ?? at)).slice(0, 5000) })
    }
  }

  // A string, so the debounce only restarts when the text actually changes.
  const key = useDebounced(JSON.stringify({ subject: ar.subject, body: ar.body, sender_id: ar.sender_id }), 400)
  const input = JSON.parse(key) as { subject: string; body: string; sender_id: string | null }
  const preview = useQuery({
    queryKey: ['forms', appId, 'form', form.id, 'autoreply-preview', key],
    queryFn: () => formsApi(appId).autoreplyPreview(form.id, input),
    enabled: ar.enabled,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  })
  const p = preview.data

  return (
    <Section
      title="Auto-reply email"
      description={`Thank the person who submitted the form by email, straight away. Sent from your own verified sender, not from ${productName()}.`}
      className="xl:col-span-2"
    >
      <Switch
        id="s-autoreply"
        label="Send an auto-reply"
        hint={`Once per submission, to the email address they entered. Never sent for spam; with double opt-in, sent after they confirm.${price ? ` Charged from your wallet like any email (${formatMoney(price.amount, price.currency)} each).` : ''}`}
        checked={ar.enabled}
        onChange={(enabled) => setAr({ enabled })}
      />
      {ar.enabled && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="min-w-0 space-y-4">
            {noSender && (
              <p className="flex items-start gap-1.5 rounded-md bg-warning-soft px-3 py-2 text-xs text-warning-strong" role="alert">
                <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                <span>
                  No verified sender yet, so auto-replies won’t be sent (submissions are still saved).{' '}
                  <a className="font-medium underline" href={`/apps/${appId}/email/senders`} target="_blank" rel="noreferrer">
                    Add and verify a sender
                  </a>
                </span>
              </p>
            )}
            <Field label="Send from" htmlFor="s-ar-sender">
              <Select id="s-ar-sender" value={ar.sender_id ?? ''} onChange={(e) => setAr({ sender_id: e.target.value || null })}>
                <option value="">Default verified sender</option>
                {meta?.senders.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.from_name} &lt;{x.from_email}&gt;
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Subject" htmlFor="s-ar-subject">
              <Input id="s-ar-subject" ref={subjectRef} value={ar.subject} maxLength={200} onFocus={() => (lastFocus.current = 'subject')} onChange={(e) => setAr({ subject: e.target.value })} />
            </Field>
            <Field
              label="Message"
              htmlFor="s-ar-body"
              hint="Plain text. Leave a blank line between paragraphs."
              action={<AiButton label="Draft with AI" onClick={() => setDrafting(true)} testId="ar-ai-draft" />}
            >
              <Textarea id="s-ar-body" ref={bodyRef} value={ar.body} maxLength={5000} rows={8} onFocus={() => (lastFocus.current = 'body')} onChange={(e) => setAr({ body: e.target.value })} />
            </Field>
            <div className="space-y-1.5">
              <span className="block text-xs font-medium text-muted-foreground">Insert a merge field</span>
              <div className="flex flex-wrap gap-1">
                {MERGE_FIELDS.map((f) => (
                  <button key={f} type="button" className="rounded border px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground hover:bg-muted" onMouseDown={(e) => e.preventDefault()} onClick={() => insert(f)}>
                    {`{{${f}}}`}
                  </button>
                ))}
              </div>
              <p className="text-xs text-muted-foreground">
                Add a fallback for empty answers: <code className="font-mono">{'{{first_name | default: "there"}}'}</code>
              </p>
            </div>
          </div>
          <div className="min-w-0 space-y-2" aria-live="polite">
            <span className="block text-sm font-medium">Preview</span>
            {p?.issues.length ? (
              <p className="flex items-start gap-1.5 rounded-md bg-warning-soft px-3 py-2 text-xs text-warning-strong" role="alert">
                <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                <span>{p.issues.join('. ')}. Fix this before publishing.</span>
              </p>
            ) : null}
            <div className="overflow-hidden rounded-lg border bg-card">
              <dl className="space-y-1 border-b bg-muted/40 px-3 py-2 text-xs">
                <div className="flex gap-2">
                  <dt className="w-14 shrink-0 text-muted-foreground">From</dt>
                  <dd className="min-w-0 truncate">{p?.sender ? `${p.sender.from_name} <${p.sender.from_email}>` : <span className="text-warning-strong">No verified sender</span>}</dd>
                </div>
                <div className="flex gap-2">
                  <dt className="w-14 shrink-0 text-muted-foreground">To</dt>
                  <dd>Asha Rao &lt;asha@example.com&gt; (sample)</dd>
                </div>
                <div className="flex gap-2">
                  <dt className="w-14 shrink-0 text-muted-foreground">Subject</dt>
                  <dd className="min-w-0 truncate font-medium">{p?.subject || <span className="text-muted-foreground">(no subject)</span>}</dd>
                </div>
              </dl>
              {p ? (
                <iframe title="Auto-reply preview" sandbox="" srcDoc={p.html} className="h-[320px] w-full border-0 bg-white" tabIndex={-1} />
              ) : (
                <div className="flex h-[320px] items-center justify-center text-sm text-muted-foreground">
                  <Mail className="mr-2 size-4" /> {preview.isError ? 'Preview unavailable' : 'Loading preview…'}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
      <DraftWithAiDialog
        appId={appId}
        purpose="form_autoreply"
        format="text"
        open={drafting}
        onOpenChange={setDrafting}
        replaces={!!ar.body.trim()}
        onDraft={(d) => {
          if (d.text) setAr({ body: d.text.slice(0, 5000), ...(d.subject ? { subject: d.subject.slice(0, 200) } : {}) })
        }}
      />
    </Section>
  )
}
