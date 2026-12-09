/** Write one email to one contact, from one of the application's verified senders. Sent through the business's
 *  own email path, charged from the wallet like other email, and recorded on the contact's (and deal's) timeline. */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, Send } from 'lucide-react'
import { ApiError, errorMessage } from '@/api/client'
import { cqk, crmApi } from '@/api/crm'
import { AiButton, DraftWithAiDialog } from '@/components/AiWriting'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { LoadingRows } from '@/components/page'

export function OneOffEmailDialog({
  appId,
  contact,
  dealId,
  open,
  onOpenChange,
  initialSubject = '',
  initialBody = '',
}: {
  appId: string
  contact: { id: string; name: string; email?: string | null }
  dealId?: string
  open: boolean
  onOpenChange: (o: boolean) => void
  /** Prefilled message (for example a quote with its link). */
  initialSubject?: string
  initialBody?: string
}) {
  const qc = useQueryClient()
  const opts = useQuery({ queryKey: [...cqk.all(appId), 'one-off-email', contact.id], queryFn: () => crmApi(appId).oneOffEmailOptions(contact.id), enabled: open })
  const [senderId, setSenderId] = useState('')
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [busy, setBusy] = useState(false)
  const [drafting, setDrafting] = useState(false)
  const [err, setErr] = useState<Record<string, string>>({})

  useEffect(() => {
    if (!open) return
    setSubject(initialSubject)
    setBody(initialBody)
    setErr({})
  }, [open, initialSubject, initialBody])
  const senders = opts.data?.senders ?? []
  const sender = senders.find((s) => s.id === senderId) ?? senders.find((s) => s.is_default) ?? senders[0]
  const blocked = opts.data?.blocked

  const send = async () => {
    const e: Record<string, string> = {}
    if (!subject.trim()) e.subject = 'Add a subject'
    if (!body.trim()) e.body = 'Write a message'
    setErr(e)
    if (Object.keys(e).length || !sender) return
    setBusy(true)
    try {
      await crmApi(appId).sendOneOffEmail(contact.id, { sender_id: sender.id, subject: subject.trim(), body, deal_id: dealId })
      await qc.invalidateQueries({ queryKey: cqk.all(appId) })
      toast.success(`Email sent to ${contact.name || opts.data?.to}`)
      onOpenChange(false)
    } catch (ex) {
      if (ex instanceof ApiError && ex.status === 422 && ex.code && ['UNSUBSCRIBED', 'SUPPRESSED', 'NO_EMAIL'].includes(ex.code)) void opts.refetch()
      toast.error(errorMessage(ex))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Email {contact.name || contact.email}</DialogTitle>
          <DialogDescription>
            A one-to-one email from your own sender, charged from your wallet like other email. It's added to the timeline.
          </DialogDescription>
        </DialogHeader>
        {opts.isLoading ? (
          <LoadingRows />
        ) : opts.isError ? (
          <p className="text-sm text-destructive">{errorMessage(opts.error)}</p>
        ) : blocked ? (
          <div role="alert" className="flex items-start gap-2 rounded-lg border border-danger-border bg-danger-soft p-3 text-sm" data-testid="email-blocked">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" />
            <span>{blocked.message}</span>
          </div>
        ) : !senders.length ? (
          <div role="alert" className="rounded-lg border border-warning-border bg-warning-soft p-3 text-sm">
            Add and verify a sender address first.{' '}
            <Link to={`/apps/${appId}/email/senders`} className="font-medium text-primary hover:underline" onClick={() => onOpenChange(false)}>
              Email senders
            </Link>
          </div>
        ) : (
          <form
            id="one-off-email"
            className="grid gap-3"
            onSubmit={(e) => {
              e.preventDefault()
              void send()
            }}
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="From" htmlFor="oe-from">
                <Select id="oe-from" value={sender?.id ?? ''} onChange={(e) => setSenderId(e.target.value)}>
                  {senders.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.from_name} &lt;{s.from_email}&gt;
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="To" htmlFor="oe-to">
                <Input id="oe-to" value={opts.data?.to ?? ''} readOnly disabled />
              </Field>
            </div>
            <Field label="Subject" htmlFor="oe-subject" error={err.subject}>
              <Input id="oe-subject" autoFocus maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} />
            </Field>
            <Field
              label="Message"
              htmlFor="oe-body"
              error={err.body}
              hint="Plain text. Leave a blank line between paragraphs; links become clickable. Merge fields like {{first_name}} work."
              action={<AiButton label="Draft with AI" onClick={() => setDrafting(true)} testId="oe-ai-draft" />}
            >
              <Textarea id="oe-body" rows={9} maxLength={20000} value={body} onChange={(e) => setBody(e.target.value)} placeholder={'Hi {{first_name}},\n\n…'} />
            </Field>
          </form>
        )}
        <DraftWithAiDialog
          appId={appId}
          purpose="one_off"
          format="text"
          open={drafting}
          onOpenChange={setDrafting}
          replaces={!!body.trim()}
          onDraft={(d) => {
            if (d.text) setBody(d.text)
            if (d.subject && !subject.trim()) setSubject(d.subject)
          }}
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          {!blocked && senders.length > 0 && (
            <Button type="submit" form="one-off-email" loading={busy}>
              <Send /> Send email
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
