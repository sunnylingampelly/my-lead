/** Lead sources list and the "New lead source" kind picker. */
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Plus, Webhook } from 'lucide-react'
import { ApiError, errorMessage } from '@/api/client'
import { leadSourcesApi, lsk, useLeadSources, useLeadSourcesMeta } from '@/api/leadSources'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { useWorkspace } from '@/hooks/useWorkspace'
import { formatCount } from '@/lib/regions'
import { cn, timeAgo } from '@/lib/utils'
import type { LeadSource, LeadSourceKind } from '@/types/leadSources'
import { KIND_META, KIND_ORDER } from './meta'

export function SourceStatus({ source }: { source: Pick<LeadSource, 'enabled'> }) {
  return (
    <Badge variant={source.enabled ? 'success' : 'secondary'} data-testid="source-status">
      {source.enabled ? 'On' : 'Off'}
    </Badge>
  )
}

export function LeadSourcesPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const navigate = useNavigate()
  const q = useLeadSources(appId)
  const meta = useLeadSourcesMeta(appId)
  const [creating, setCreating] = useState(false)
  const write = can('lead_sources.write')
  const base = `/apps/${appId}/lead-sources`
  const f = (n: number) => formatCount(n, app!.default_country)
  const usage = meta.data?.usage
  const atLimit = !!usage && usage.limit !== null && usage.used >= usage.limit

  const newButton = () =>
    write && (
      <Button onClick={() => setCreating(true)} data-testid="new-lead-source">
        <Plus /> New lead source
      </Button>
    )

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Lead sources' }]}
        title="Lead sources"
        description="Receive leads from JustDial, IndiaMART, 99acres, MagicBricks, Housing.com, Google Ads, Zapier and your website. Each lead lands in Contacts, the CRM and your automations."
        actions={
          <>
            {usage && usage.limit !== null && (
              <span className={cn('hidden text-xs sm:inline', atLimit ? 'font-medium text-warning-strong' : 'text-muted-foreground')} data-testid="lead-sources-usage">
                {usage.used} of {usage.limit} sources
              </span>
            )}
            {newButton()}
          </>
        }
      />
      <Card className="min-w-0">
        {q.isLoading ? (
          <LoadingRows />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : !q.data?.length ? (
          <EmptyState
            icon={Webhook}
            title="No lead sources yet"
            description="Create a source, then give its webhook URL to your portal account manager, Google Ads or Zapier. Leads arrive within seconds."
            action={newButton()}
          />
        ) : (
          <>
            <ul className="divide-y md:hidden">
              {q.data.map((row) => {
                const Icon = KIND_META[row.kind]?.icon ?? Webhook
                return (
                  <li key={row.id}>
                    <button className="flex w-full items-start gap-3 p-4 text-left" onClick={() => navigate(`${base}/${row.id}`)}>
                      <Icon className="mt-0.5 size-4 shrink-0 text-primary" />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate font-medium">{row.name}</span>
                        <span className="mt-1 block text-xs text-muted-foreground">
                          {KIND_META[row.kind]?.name} · {f(row.received_count)} leads · {row.last_received_at ? timeAgo(row.last_received_at) : 'None yet'}
                        </span>
                      </span>
                      <SourceStatus source={row} />
                    </button>
                  </li>
                )
              })}
            </ul>
            <div className="hidden md:block">
              <Table>
                <THead>
                  <TR>
                    <TH>Source</TH>
                    <TH>Status</TH>
                    <TH className="text-right">Leads</TH>
                    <TH className="text-right">Errors</TH>
                    <TH>Last lead</TH>
                  </TR>
                </THead>
                <TBody>
                  {q.data.map((row) => {
                    const Icon = KIND_META[row.kind]?.icon ?? Webhook
                    return (
                      <TR key={row.id} className="cursor-pointer" onClick={() => navigate(`${base}/${row.id}`)} data-testid="lead-source-row">
                        <TD>
                          <div className="flex items-center gap-2.5">
                            <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-accent text-primary">
                              <Icon className="size-3.5" />
                            </span>
                            <span className="min-w-0">
                              <span className="block truncate font-medium">{row.name}</span>
                              <span className="block text-xs text-muted-foreground">{KIND_META[row.kind]?.name}</span>
                            </span>
                          </div>
                        </TD>
                        <TD>
                          <SourceStatus source={row} />
                        </TD>
                        <TD className="text-right tabular-nums">{f(row.received_count)}</TD>
                        <TD className={cn('text-right tabular-nums', row.error_count ? 'text-danger-strong' : 'text-muted-foreground')}>{f(row.error_count)}</TD>
                        <TD className="whitespace-nowrap text-muted-foreground">{row.last_received_at ? timeAgo(row.last_received_at) : 'None yet'}</TD>
                      </TR>
                    )
                  })}
                </TBody>
              </Table>
            </div>
          </>
        )}
      </Card>

      <NewSourceDialog open={creating} onOpenChange={setCreating} atLimit={atLimit} limit={usage?.limit ?? null} />
    </>
  )
}

function NewSourceDialog({ open, onOpenChange, atLimit, limit }: { open: boolean; onOpenChange: (o: boolean) => void; atLimit: boolean; limit: number | null }) {
  const { app, org } = useWorkspace()
  const appId = app!.id
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [kind, setKind] = useState<LeadSourceKind>('justdial')
  const [name, setName] = useState('')
  const [touched, setTouched] = useState(false)
  const [busy, setBusy] = useState(false)
  const finalName = touched ? name : KIND_META[kind].name
  const picked = KIND_META[kind]

  const create = async () => {
    if (!finalName.trim()) return
    setBusy(true)
    try {
      const s = await leadSourcesApi(appId).create({ name: finalName.trim(), kind })
      await qc.invalidateQueries({ queryKey: lsk.all(appId) })
      onOpenChange(false)
      setTouched(false)
      setName('')
      navigate(`/apps/${appId}/lead-sources/${s.id}`)
    } catch (e) {
      // The app's upgrade dialog explains the limit; close this one so they don't stack.
      if (e instanceof ApiError && e.code === 'PLAN_LIMIT') onOpenChange(false)
      else toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>New lead source</DialogTitle>
          <DialogDescription>Where do these leads come from? You get a private webhook URL and the steps to connect it.</DialogDescription>
        </DialogHeader>
        {atLimit && (
          <div className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong" role="alert">
            Your plan includes {limit} lead sources.{' '}
            {org && (
              <a className="font-medium underline" href={`/orgs/${org.id}/billing`}>
                Upgrade to Pro
              </a>
            )}{' '}
            for unlimited sources, or delete one you no longer use.
          </div>
        )}
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2" role="radiogroup" aria-label="Source">
          {KIND_ORDER.map((k) => {
            const m = KIND_META[k]
            const Icon = m.icon
            const soon = k === 'facebook' && !app?.lead_ads_enabled
            return (
              <button
                key={k}
                type="button"
                role="radio"
                aria-checked={kind === k}
                aria-disabled={soon || undefined}
                disabled={soon}
                onClick={() => setKind(k)}
                data-testid={`kind-${k}`}
                className={cn(
                  'flex items-start gap-3 rounded-lg border p-3 text-left transition',
                  soon ? 'cursor-not-allowed opacity-60' : 'hover:border-primary/50',
                  kind === k && 'border-primary bg-accent/50 ring-1 ring-primary',
                )}
              >
                <span className="flex size-8 shrink-0 items-center justify-center rounded-md bg-accent text-primary">
                  <Icon className="size-4" />
                </span>
                <span className="min-w-0">
                  <span className="flex items-center gap-1.5 text-sm font-medium">
                    {m.name}
                    {soon && <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Coming soon</span>}
                  </span>
                  <span className="block text-xs text-muted-foreground">{m.blurb}</span>
                </span>
              </button>
            )
          })}
        </div>
        <div className="rounded-md bg-muted/50 px-3 py-2 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">How it connects: </span>
          {picked.steps[0]}
        </div>
        <Field label="Name" htmlFor="ls-name" hint="Only your team sees this. It is also saved as the contact’s source.">
          <Input
            id="ls-name"
            value={finalName}
            maxLength={120}
            onChange={(e) => {
              setTouched(true)
              setName(e.target.value)
            }}
            onKeyDown={(e) => e.key === 'Enter' && void create()}
          />
        </Field>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={create} loading={busy} disabled={!finalName.trim()} data-testid="create-lead-source">
            Create source
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
