/** Write with AI: subject line ideas, rewriting a passage and drafting a whole email. Used by the campaign
 * editor, the one-off CRM email and the form auto-reply. Every request is charged from the wallet like the AI
 * Assistant (free and marked "Simulated" when the platform has no AI key). */
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Check, Sparkles, Wand2 } from 'lucide-react'
import { aiWritingApi, type AiRewriteStyle, type AiTone, type AiWritePurpose, type AiWriteRequest, type AiWriteResult } from '@/api/aiWriting'
import { errorMessage } from '@/api/client'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Select, Textarea } from '@/components/ui/form-controls'
import { formatMoney } from '@/lib/money'
import { cn } from '@/lib/utils'

const AI_LANGUAGES: [string, string][] = [
  ['en', 'English'],
  ['hi', 'Hindi'],
  ['hinglish', 'Hinglish'],
  ['ta', 'Tamil'],
  ['te', 'Telugu'],
  ['kn', 'Kannada'],
  ['ml', 'Malayalam'],
  ['mr', 'Marathi'],
  ['bn', 'Bengali'],
  ['gu', 'Gujarati'],
  ['pa', 'Punjabi'],
]

const TONES: [AiTone, string][] = [
  ['friendly', 'Friendly'],
  ['professional', 'Professional'],
  ['persuasive', 'Persuasive'],
  ['casual', 'Casual'],
  ['festive', 'Festive'],
  ['urgent', 'Urgent'],
]

const STYLES: [AiRewriteStyle, string][] = [
  ['shorter', 'Shorter'],
  ['friendlier', 'Friendlier'],
  ['formal', 'More formal'],
  ['grammar', 'Fix grammar'],
  ['hindi', 'Translate to Hindi'],
]

function useAiWrite(appId: string) {
  const [busy, setBusy] = useState(false)
  const run = async (body: AiWriteRequest): Promise<AiWriteResult | null> => {
    setBusy(true)
    try {
      const r = await aiWritingApi(appId).write(body)
      if (r.charge) toast.success(`Done. ${formatMoney(r.charge.amount, r.charge.currency)} charged from your wallet.`, { id: 'ai-write' })
      return r
    } catch (e) {
      toast.error(errorMessage(e))
      return null
    } finally {
      setBusy(false)
    }
  }
  return { busy, run }
}

const SIMULATED_TEXT = 'Simulated: AI isn’t switched on for this platform, so this is sample text and nothing was charged.'

function SimulatedNote({ show }: { show: boolean }) {
  if (!show) return null
  return <p className="rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">{SIMULATED_TEXT}</p>
}

const COST_NOTE = 'Charged from your wallet per request, like the AI Assistant.'

/** A small "Write with AI" style trigger. */
export function AiButton({ label, onClick, disabled, testId }: { label: string; onClick: () => void; disabled?: boolean; testId?: string }) {
  return (
    <Button type="button" variant="outline" size="sm" onClick={onClick} disabled={disabled} data-testid={testId}>
      <Sparkles /> {label}
    </Button>
  )
}

/** Draft a complete email from a short brief, a tone and a language. */
export function DraftWithAiDialog({
  appId,
  purpose,
  format,
  open,
  onOpenChange,
  onDraft,
  replaces,
}: {
  appId: string
  purpose: AiWritePurpose
  format: 'html' | 'text'
  open: boolean
  onOpenChange: (o: boolean) => void
  onDraft: (d: { subject: string | null; html: string | null; text: string | null }) => void
  /** Shown when the draft will replace existing content. */
  replaces?: boolean
}) {
  const { busy, run } = useAiWrite(appId)
  const [brief, setBrief] = useState('')
  const [tone, setTone] = useState<AiTone>('friendly')
  const [language, setLanguage] = useState('en')

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="size-4 text-primary" /> Draft with AI
          </DialogTitle>
          <DialogDescription>Describe the email in a sentence or two. Check the draft before you send it. {COST_NOTE}</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <Field label="What is the email about?" htmlFor="ai-brief" hint="Include the facts to use: offer, dates, prices, links. The AI won't make them up.">
            <Textarea id="ai-brief" rows={4} maxLength={2000} value={brief} onChange={(e) => setBrief(e.target.value)} placeholder="e.g. Diwali sale: 20% off all inverters until 5 November, free installation in Bengaluru" />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Tone" htmlFor="ai-tone">
              <Select id="ai-tone" value={tone} onChange={(e) => setTone(e.target.value as AiTone)}>
                {TONES.map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Language" htmlFor="ai-lang">
              <Select id="ai-lang" value={language} onChange={(e) => setLanguage(e.target.value)}>
                {AI_LANGUAGES.map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          {replaces && <p className="text-xs text-warning-strong">The draft replaces the current content.</p>}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            loading={busy}
            disabled={!brief.trim()}
            data-testid="ai-draft-submit"
            onClick={async () => {
              const r = await run({ purpose, action: 'draft', brief: brief.trim(), tone, language, format })
              if (!r) return
              // The dialog closes on success, so say it here when the draft is only sample text.
              if (r.simulated) toast.info(SIMULATED_TEXT, { id: 'ai-write' })
              onDraft({ subject: r.subject ?? null, html: r.html ?? null, text: r.text ?? null })
              onOpenChange(false)
            }}
          >
            <Wand2 /> Write draft
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Five subject line ideas from a brief and/or the current content. */
export function SubjectIdeasDialog({
  appId,
  purpose,
  open,
  onOpenChange,
  context,
  onPick,
}: {
  appId: string
  purpose: AiWritePurpose
  open: boolean
  onOpenChange: (o: boolean) => void
  /** The current subject and content, as plain text. */
  context: string
  onPick: (subject: string) => void
}) {
  const { busy, run } = useAiWrite(appId)
  const [brief, setBrief] = useState('')
  const [language, setLanguage] = useState('en')
  const [ideas, setIdeas] = useState<string[]>([])
  const [simulated, setSimulated] = useState(false)
  useEffect(() => {
    if (open) setIdeas([])
  }, [open])
  const ctx = context.trim().slice(0, 4000)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="size-4 text-primary" /> Subject line ideas
          </DialogTitle>
          <DialogDescription>
            {ctx ? 'Based on your email content, plus anything you add below.' : 'Describe the email; ideas get better once the content is written.'} {COST_NOTE}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-[1fr_160px]">
            <Field label="About the email (optional)" htmlFor="ai-sub-brief">
              <Textarea id="ai-sub-brief" rows={2} maxLength={2000} value={brief} onChange={(e) => setBrief(e.target.value)} placeholder="e.g. Diwali offer for repeat customers" />
            </Field>
            <Field label="Language" htmlFor="ai-sub-lang">
              <Select id="ai-sub-lang" value={language} onChange={(e) => setLanguage(e.target.value)}>
                {AI_LANGUAGES.map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          {ideas.length > 0 && (
            <ul className="space-y-1.5" aria-label="Subject line ideas">
              {ideas.map((s) => (
                <li key={s}>
                  <button
                    type="button"
                    className="flex w-full items-center justify-between gap-3 rounded-md border px-3 py-2 text-left text-sm hover:bg-muted"
                    onClick={() => {
                      onPick(s)
                      onOpenChange(false)
                    }}
                  >
                    <span className="min-w-0">{s}</span>
                    <span className="shrink-0 text-xs font-medium text-primary">Use</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <SimulatedNote show={simulated && ideas.length > 0} />
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Close
          </Button>
          <Button
            loading={busy}
            disabled={!brief.trim() && !ctx}
            data-testid="ai-subjects-submit"
            onClick={async () => {
              const r = await run({ purpose, action: 'subjects', brief: brief.trim() || undefined, context: ctx || undefined, language })
              if (!r) return
              setSimulated(r.simulated)
              setIdeas(r.subjects ?? [])
            }}
          >
            <Wand2 /> {ideas.length ? 'More ideas' : 'Suggest 5 subjects'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Rewrite a passage: shorter, friendlier, more formal, fix grammar or translate to Hindi. */
export function RewriteDialog({
  appId,
  purpose,
  open,
  onOpenChange,
  initialText,
  onApply,
  applyLabel = 'Replace',
  hint,
}: {
  appId: string
  purpose: AiWritePurpose
  open: boolean
  onOpenChange: (o: boolean) => void
  initialText: string
  /** Omit to offer copying only. */
  onApply?: (text: string) => void
  applyLabel?: string
  hint?: string
}) {
  const { busy, run } = useAiWrite(appId)
  const [source, setSource] = useState(initialText)
  const [style, setStyle] = useState<AiRewriteStyle>('shorter')
  const [result, setResult] = useState('')
  const [simulated, setSimulated] = useState(false)
  useEffect(() => {
    if (open) {
      setSource(initialText)
      setResult('')
    }
  }, [open, initialText])

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="size-4 text-primary" /> Rewrite with AI
          </DialogTitle>
          <DialogDescription>{hint ?? 'Paste or edit the text to rewrite.'} {COST_NOTE}</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <Field label="Text" htmlFor="ai-rw-source">
            <Textarea id="ai-rw-source" rows={5} maxLength={5000} value={source} onChange={(e) => setSource(e.target.value)} />
          </Field>
          <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="How to rewrite">
            {STYLES.map(([v, l]) => (
              <button
                key={v}
                type="button"
                role="radio"
                aria-checked={style === v}
                onClick={() => setStyle(v)}
                className={cn('rounded-full border px-3 py-1 text-xs font-medium transition', style === v ? 'border-primary bg-primary text-primary-foreground' : 'hover:bg-muted')}
              >
                {l}
              </button>
            ))}
          </div>
          {result && (
            <Field label="Rewritten" htmlFor="ai-rw-result">
              <Textarea id="ai-rw-result" rows={5} value={result} onChange={(e) => setResult(e.target.value)} />
            </Field>
          )}
          <SimulatedNote show={simulated && !!result} />
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Close
          </Button>
          <Button
            variant={result ? 'outline' : 'default'}
            loading={busy}
            disabled={!source.trim()}
            data-testid="ai-rewrite-submit"
            onClick={async () => {
              const r = await run({ purpose, action: 'rewrite', text: source.trim(), style })
              if (!r) return
              setSimulated(r.simulated)
              setResult(r.text ?? '')
            }}
          >
            <Wand2 /> {result ? 'Try again' : 'Rewrite'}
          </Button>
          {result &&
            (onApply ? (
              <Button
                onClick={() => {
                  onApply(result)
                  onOpenChange(false)
                }}
              >
                <Check /> {applyLabel}
              </Button>
            ) : (
              <Button
                onClick={async () => {
                  await navigator.clipboard.writeText(result)
                  toast.success('Copied')
                }}
              >
                Copy
              </Button>
            ))}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
