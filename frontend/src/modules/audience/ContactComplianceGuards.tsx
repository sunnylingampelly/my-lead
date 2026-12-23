import { useState } from 'react'
import { toast } from 'sonner'
import { Baby, PhoneCall } from 'lucide-react'
import { audienceApi } from '@/api/audience'
import { errorMessage } from '@/api/client'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { formatDateTime } from '@/lib/utils'
import type { ContactDetail } from '@/types/audience'
import { productName } from '@/lib/brand'

/** TRAI 7-day follow-up window and DPDP under-18 status, shown under Reachability on the contact page. */
export function ContactComplianceGuards({ appId, c, write, onChange }: { appId: string; c: ContactDetail; write: boolean; onChange: () => Promise<unknown> | void }) {
  const [open, setOpen] = useState(false)
  const [email, setEmail] = useState(c.guardian_email ?? '')
  const [busy, setBusy] = useState(false)
  const api = audienceApi(appId)

  const save = async (body: { is_minor: boolean; guardian_email?: string | null; send_request?: boolean }, done: string) => {
    setBusy(true)
    try {
      await api.setMinor(c.id, body)
      await onChange()
      toast.success(done)
      setOpen(false)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const until = c.inquiry_window_until ? new Date(c.inquiry_window_until) : null
  const left = until ? until.getTime() - Date.now() : 0
  const daysLeft = Math.ceil(left / 86_400_000)

  return (
    <>
      {until && (
        <div className="flex items-start gap-2 text-xs text-muted-foreground sm:col-span-2" data-testid="inquiry-window">
          <PhoneCall className="mt-0.5 size-3.5 shrink-0" />
          {left > 0 ? (
            <span>
              <Badge variant={daysLeft <= 2 ? 'warning' : 'secondary'} className="mr-1.5">
                {daysLeft <= 1 ? 'Last day' : `${daysLeft} days left`}
              </Badge>
              Follow-up window after their inquiry: you may call about it until {formatDateTime(c.inquiry_window_until!)} without separate call consent (TRAI). After that, call only with consent.
            </span>
          ) : (
            <span>The 7-day follow-up window after their last inquiry has ended. Call only with marketing-call consent.</span>
          )}
        </div>
      )}
      {(c.is_minor || write) && (
        <div className="flex flex-col gap-2 text-xs text-muted-foreground sm:col-span-2 sm:flex-row sm:items-center" data-testid="minor">
          <p className="flex flex-1 items-start gap-2">
            <Baby className="mt-0.5 size-3.5 shrink-0" />
            {!c.is_minor
              ? 'Under 18? Children need a parent’s or guardian’s consent before you market to them (DPDP Act).'
              : c.guardian_consent_at
                ? `Under 18. Parent or guardian (${c.guardian_email}) gave consent on ${formatDateTime(c.guardian_consent_at)}.`
                : c.guardian_requested_at
                  ? `Under 18: no marketing until a parent or guardian agrees. We emailed ${c.guardian_email} on ${formatDateTime(c.guardian_requested_at)}.`
                  : 'Under 18: no marketing until a parent or guardian agrees. Add their email to ask them.'}
          </p>
          {write && (
            <Button variant="outline" size="sm" onClick={() => setOpen(true)} data-testid="minor-edit">
              {c.is_minor ? 'Parent or guardian' : 'Mark as under 18'}
            </Button>
          )}
        </div>
      )}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Under 18</DialogTitle>
            <DialogDescription>
              {productName()} emails the parent or guardian a link to agree or decline. Until they agree, this contact gets no marketing on any channel.
            </DialogDescription>
          </DialogHeader>
          <Field label="Parent or guardian's email" htmlFor="guardian-email">
            <Input id="guardian-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="parent@example.com" data-testid="guardian-email" />
          </Field>
          <DialogFooter className="gap-2">
            {c.is_minor && (
              <Button variant="ghost" loading={busy} onClick={() => save({ is_minor: false }, 'No longer marked as under 18')}>
                Not under 18
              </Button>
            )}
            <Button variant="outline" loading={busy} onClick={() => save({ is_minor: true, guardian_email: email || null }, 'Saved')}>
              Save
            </Button>
            {!c.guardian_consent_at && (
              <Button loading={busy} disabled={!email.trim()} onClick={() => save({ is_minor: true, guardian_email: email, send_request: true }, 'Consent request sent')} data-testid="guardian-send">
                Save and email them
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
