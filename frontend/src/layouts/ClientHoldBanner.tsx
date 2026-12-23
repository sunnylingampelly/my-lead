import { Link } from 'react-router-dom'
import { Archive, CirclePause } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useWorkspace } from '@/hooks/useWorkspace'

/** Shown inside an agency's client workspace while it is paused (nothing is sent) or archived (read only). */
export function ClientHoldBanner() {
  const { org, app, canOrg } = useWorkspace()
  const status = app?.client_status
  if (!app || (status !== 'paused' && status !== 'archived')) return null
  const archived = status === 'archived'
  const Icon = archived ? Archive : CirclePause
  return (
    <div
      className="flex flex-wrap items-center gap-3 border-b border-warning-border bg-warning-soft px-4 py-2 text-sm text-warning-strong sm:px-8"
      role="status"
      data-testid="client-hold-banner"
    >
      <Icon className="size-4 shrink-0" />
      <span className="flex-1">
        {archived ? (
          <>
            <strong>This client is archived.</strong> Everything can be seen and exported, but nothing can be changed, and its forms, chat and booking
            pages are closed.
          </>
        ) : (
          <>
            <strong>This client is paused.</strong> Campaigns, sequences and workflows are on hold. Forms, chat and booking pages still collect leads.
          </>
        )}
      </span>
      {org && canOrg('agency.manage') && (
        <Button asChild size="sm" variant="outline">
          <Link to={`/orgs/${org.id}/clients`}>{archived ? 'Restore on the Clients page' : 'Resume on the Clients page'}</Link>
        </Button>
      )}
    </div>
  )
}
