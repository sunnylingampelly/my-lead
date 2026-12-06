import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Copy, Target, Upload, UserPlus, Users } from 'lucide-react'
import { PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { useWorkspace } from '@/hooks/useWorkspace'
import { ContactFormDialog } from './ContactFormDialog'
import { ContactsTable } from './ContactsTable'
import { DuplicatesView } from './MergeContacts'

export function ContactsPage() {
  const { app, org, can } = useWorkspace()
  const [open, setOpen] = useState(false)
  const [params, setParams] = useSearchParams()
  useEffect(() => {
    if (params.get('new') === '1') {
      setOpen(true)
      const next = new URLSearchParams(params)
      next.delete('new')
      setParams(next, { replace: true })
    }
  }, [params, setParams])
  const navigate = useNavigate()
  const base = `/apps/${app!.id}/audience`
  const duplicates = params.get('view') === 'duplicates'
  const setView = (dup: boolean) => {
    const next = new URLSearchParams(dup ? {} : params)
    if (dup) next.set('view', 'duplicates')
    else next.delete('view')
    setParams(next)
  }
  const actions = (
    <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
      <Button variant="ghost" onClick={() => setView(!duplicates)} data-testid="toggle-duplicates">
        {duplicates ? (
          <>
            <Users /> All contacts
          </>
        ) : (
          <>
            <Copy /> Find duplicates
          </>
        )}
      </Button>
      {can('crm.read') && (
        <Button variant="ghost" asChild>
          <Link to={`/apps/${app!.id}/crm/leads`} title="Leads are contacts in an open lifecycle stage">
            <Target /> View as leads
          </Link>
        </Button>
      )}
      {can('audience.write') && (
        <>
      <Button variant="outline" asChild>
        <Link to={`${base}/import`}>
          <Upload /> Import
        </Link>
      </Button>
      <Button onClick={() => setOpen(true)}>
        <UserPlus /> Add contact
      </Button>
        </>
      )}
    </div>
  )
  const writeActions = can('audience.write') && (
    <>
      <Button variant="outline" asChild>
        <Link to={`${base}/import`}>
          <Upload /> Import
        </Link>
      </Button>
      <Button onClick={() => setOpen(true)}>
        <UserPlus /> Add contact
      </Button>
    </>
  )
  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${app!.id}` }, { label: 'Audience', to: base }, { label: 'Contacts' }]}
        title={duplicates ? 'Duplicate contacts' : 'All contacts'}
        description={
          duplicates
            ? 'Contacts that share an email address, a phone number, or a name at the same company. Merge them into one.'
            : "Everyone in this application's audience. Click a row to open the profile."
        }
        actions={actions}
      />
      {duplicates ? <DuplicatesView appId={app!.id} canMerge={can('audience.write')} /> : <ContactsTable emptyAction={writeActions} syncUrl />}
      <ContactFormDialog open={open} onOpenChange={setOpen} onSaved={(c) => navigate(`${base}/contacts/${c.id}`)} />
    </>
  )
}
