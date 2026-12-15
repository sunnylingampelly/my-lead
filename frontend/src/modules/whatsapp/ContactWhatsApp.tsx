/** WhatsApp on a contact's page: the opt-in card (with record / withdraw) and the "Send WhatsApp" action.
 *  Both render nothing unless WhatsApp is switched on. */
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { CheckCircle2, XCircle } from 'lucide-react'
import { WhatsAppIcon } from '@/components/icons/WhatsAppIcon'
import { errorMessage } from '@/api/client'
import { whatsappApi } from '@/api/whatsapp'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { formatDate } from '@/lib/utils'
import type { ContactDetail } from '@/types/audience'
import { SendTemplateDialog } from './components'

/** Granted / opted out via STOP / not given, with the same record / withdraw action as the other channels. */
export function WhatsAppConsentCard({ contact: c, canWrite, onChange }: { contact: ContactDetail; canWrite: boolean; onChange: () => void }) {
  const { app } = useWorkspace()
  if (!app?.whatsapp_enabled) return null
  const optedOut = !!c.whatsapp_unsubscribed || !!c.whatsapp_unsubscribed_at
  const granted = !!c.whatsapp_consent && !optedOut
  const e = c.eligibility.whatsapp
  return (
    <div className="flex flex-col rounded-lg border p-4" data-testid="reach-whatsapp">
      <div className="flex items-center gap-2">
        <WhatsAppIcon className="size-4 text-muted-foreground" />
        <span className="text-sm font-medium">WhatsApp</span>
        {granted ? <CheckCircle2 className="ml-auto size-4 text-success-strong" /> : <XCircle className="ml-auto size-4 text-muted-foreground/60" />}
      </div>
      <div className="mt-2">
        {optedOut ? (
          <Badge variant="warning">Opted out{c.whatsapp_unsubscribed_at ? ` ${formatDate(c.whatsapp_unsubscribed_at)}` : ''} (STOP)</Badge>
        ) : granted ? (
          <Badge variant="success">Opt-in given</Badge>
        ) : (
          <Badge variant="secondary">Opt-in not given</Badge>
        )}
      </div>
      <ul className="mt-1 flex-1 space-y-0.5 text-xs text-muted-foreground">
        {(e?.reasons ?? []).map((r) => (
          <li key={r}>{r}</li>
        ))}
        {!granted && !optedOut && <li>Replies and utility templates still work; marketing needs the opt-in.</li>}
      </ul>
      {canWrite && !!c.phone && (
        <Button variant="outline" size="sm" className="mt-3" onClick={onChange}>
          {granted ? 'Withdraw opt-in' : 'Record opt-in'}
        </Button>
      )}
    </div>
  )
}

/** "Send WhatsApp": an approved template to this contact, then open the conversation. */
export function SendWhatsAppButton({ contact: c }: { contact: ContactDetail }) {
  const { app, can } = useWorkspace()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  if (!app?.whatsapp_enabled || !can('whatsapp.reply') || !c.phone) return null
  const optedOut = !!c.whatsapp_unsubscribed || !!c.whatsapp_unsubscribed_at
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)} data-testid="send-whatsapp">
        <WhatsAppIcon /> Send WhatsApp
      </Button>
      <SendTemplateDialog
        open={open}
        onClose={() => setOpen(false)}
        title={`Send WhatsApp to ${c.full_name || c.phone_display || c.phone}`}
        marketingBlocked={!c.whatsapp_consent || optedOut}
        onSend={async (templateId, variables) => {
          try {
            const m = await whatsappApi(app.id).sendToContact(c.id, templateId, variables)
            setOpen(false)
            if (m.status === 'failed') toast.error(m.error ? `WhatsApp didn’t accept it: ${m.error}` : 'WhatsApp didn’t accept the message')
            else
              toast.success('WhatsApp sent', {
                action: { label: 'Open conversation', onClick: () => navigate(`/apps/${app.id}/whatsapp?c=${m.conversation_id}`) },
              })
          } catch (e) {
            toast.error(errorMessage(e))
          }
        }}
      />
    </>
  )
}
