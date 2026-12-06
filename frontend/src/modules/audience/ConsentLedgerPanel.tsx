/** Contact profile → Consent history: the append-only DPDP consent ledger (every purpose, with the notice version and
 * exact wording shown). */
import { useQuery } from '@tanstack/react-query'
import { dpdpApi, type ConsentEvent } from '@/api/dpdp'
import { ErrorState, LoadingRows } from '@/components/page'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/misc'
import { formatDateTime, timeAgo } from '@/lib/utils'

const SOURCE_LABEL: Record<string, string> = {
  form: 'Form', form_double_opt_in: 'Form (confirmed by email)', booking: 'Booking page', chat: 'Website chat',
  import: 'Import', manual: 'Team member', api: 'API', unsubscribe_link: 'Unsubscribe link', complaint: 'Spam complaint',
  keyword: 'Reply keyword', carrier: 'Carrier opt-out', suppression: 'Suppression list',
  privacy_portal: 'Manage my data page', erasure: 'Erasure', retention: 'Retention policy',
  identifier_changed: 'Address changed',
}

const ACTION: Record<ConsentEvent['action'], { label: string; variant: 'success' | 'warning' | 'secondary' }> = {
  given: { label: 'Given', variant: 'success' },
  withdrawn: { label: 'Withdrawn', variant: 'warning' },
  updated: { label: 'Updated', variant: 'secondary' },
}

export function ConsentLedgerPanel({ appId, contactId }: { appId: string; contactId: string }) {
  const q = useQuery({ queryKey: ['consent-ledger', appId, contactId], queryFn: () => dpdpApi(appId).ledger(contactId) })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Consent ledger</CardTitle>
        <CardDescription>
          Every consent given, withdrawn or updated, per purpose, with the privacy notice version and the exact wording
          the person saw. Append-only: entries can't be edited, and they are kept (without identifying the person) if
          the contact is erased.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {q.isLoading ? <LoadingRows rows={3} /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> :
          q.data!.length === 0 ? <p className="text-sm text-muted-foreground">No consent events yet.</p> : (
            <ol className="divide-y" data-testid="consent-ledger">
              {q.data!.map((e) => (
                <li key={e.id} className="py-3 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant={ACTION[e.action].variant}>{ACTION[e.action].label}</Badge>
                    <span className="font-medium">{e.purpose_label}</span>
                    <span className="text-muted-foreground">via {SOURCE_LABEL[e.source] ?? e.source}</span>
                    <span className="ml-auto text-xs text-muted-foreground" title={formatDateTime(e.created_at)}>
                      {timeAgo(e.created_at)} · {e.actor_type === 'staff' ? e.actor_name ?? 'A former member' : e.actor_type === 'contact' ? 'The person' : 'System'}
                    </span>
                  </div>
                  {e.consent_text && <p className="mt-1 whitespace-pre-line text-muted-foreground">“{e.consent_text}”</p>}
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    {[e.source_label, e.notice_version && `Notice v${e.notice_version}`, e.user_agent, e.ip_recorded && 'IP recorded (hashed)']
                      .filter(Boolean).join(' · ')}
                  </p>
                </li>
              ))}
            </ol>
          )}
      </CardContent>
    </Card>
  )
}
