/** Settings → API & webhooks: API keys for the public REST API, outbound webhook endpoints with their delivery log and
 * test events, and short developer docs. Pro-only: on Starter the page shows an upgrade prompt and creating a key or
 * endpoint opens the upgrade dialog (the API answers PLAN_FEATURE). */
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { ChevronDown, KeyRound, MoreHorizontal, Pencil, Plus, RefreshCw, Send, Sparkles, Trash2, Webhook } from 'lucide-react'
import { ApiError, errorMessage } from '@/api/client'
import { developersApi, dvk, useApiKeys, useDevelopersMeta, useWebhookDeliveries, useWebhookEndpoints } from '@/api/developers'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn, formatDateTime, timeAgo } from '@/lib/utils'
import { CheckList, CopyButton, Section, Switch } from '@/modules/forms/ui'
import type { ApiKey, ApiKeyCreated, ApiScope, DevelopersMeta, WebhookDelivery, WebhookEndpoint } from '@/types/developers'

/** Plan errors open the app's upgrade dialog by themselves; anything else is a toast. */
const isPlanError = (e: unknown) => e instanceof ApiError && (e.code === 'PLAN_FEATURE' || e.code === 'PLAN_LIMIT')

export function DevelopersPage() {
  const { app, org } = useWorkspace()
  const appId = app!.id
  const meta = useDevelopersMeta(appId)

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Settings', to: `/apps/${appId}/settings` }, { label: 'API & webhooks' }]}
        title="API & webhooks"
        description="Connect your own systems to this application: read and update contacts and deals with the REST API, and get events as they happen with webhooks."
      />
      {meta.isLoading ? (
        <LoadingRows rows={4} />
      ) : meta.isError || !meta.data ? (
        <ErrorState error={meta.error} onRetry={() => meta.refetch()} />
      ) : (
        <>
          {!meta.data.api_access && <UpgradeBanner orgId={org?.id} />}
          <Tabs defaultValue="keys">
            <TabsList>
              <TabsTrigger value="keys">API keys</TabsTrigger>
              <TabsTrigger value="webhooks">Webhooks</TabsTrigger>
              <TabsTrigger value="docs">Docs</TabsTrigger>
            </TabsList>
            <TabsContent value="keys">
              <KeysTab meta={meta.data} />
            </TabsContent>
            <TabsContent value="webhooks">
              <WebhooksTab meta={meta.data} />
            </TabsContent>
            <TabsContent value="docs">
              <DocsTab meta={meta.data} />
            </TabsContent>
          </Tabs>
        </>
      )}
    </>
  )
}

function UpgradeBanner({ orgId }: { orgId?: string }) {
  return (
    <div className="mb-6 flex flex-wrap items-center gap-3 rounded-lg border border-primary/20 bg-accent/60 px-4 py-3" role="status" data-testid="api-upgrade-banner">
      <Sparkles className="size-4 shrink-0 text-primary" />
      <p className="min-w-0 flex-1 text-sm">
        <span className="font-medium">The API and webhooks are part of Pro.</span> <span className="text-muted-foreground">Upgrade to create API keys and webhook endpoints for this application.</span>
      </p>
      {orgId && (
        <Button size="sm" asChild>
          <a href={`/orgs/${orgId}/billing`}>Upgrade to Pro</a>
        </Button>
      )}
    </div>
  )
}

// ------------------------------------------------------------------ API keys

function KeysTab({ meta }: { meta: DevelopersMeta }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const qc = useQueryClient()
  const q = useApiKeys(appId)
  const [creating, setCreating] = useState(false)
  const [created, setCreated] = useState<ApiKeyCreated | null>(null)
  const [revoking, setRevoking] = useState<ApiKey | null>(null)
  const [busy, setBusy] = useState(false)

  const newButton = meta.can_manage && (
    <Button onClick={() => setCreating(true)} data-testid="new-api-key">
      <Plus /> New API key
    </Button>
  )

  return (
    <Section
      title="API keys"
      description={
        <>
          Each key works for this application only. Send it as <code className="font-mono text-xs">Authorization: Bearer &lt;key&gt;</code>. Keep keys secret, and revoke any key that leaks.
        </>
      }
    >
      <div className="flex justify-end">{newButton}</div>
      {q.isLoading ? (
        <LoadingRows rows={2} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data?.length ? (
        <EmptyState
          icon={KeyRound}
          title="No API keys yet"
          description="Create a key for each integration (Zapier, your website, an agency) so you can revoke one without breaking the others."
          className="py-8"
        />
      ) : (
        <div className="-mx-6 overflow-x-auto">
          <Table>
            <THead>
              <TR>
                <TH>Name</TH>
                <TH>Key</TH>
                <TH>Access</TH>
                <TH>Last used</TH>
                <TH>Created</TH>
                <TH className="w-10" />
              </TR>
            </THead>
            <TBody>
              {q.data.map((k) => (
                <TR key={k.id} className={cn(k.revoked_at && 'opacity-60')} data-testid="api-key-row">
                  <TD className="font-medium">{k.name}</TD>
                  <TD className="font-mono text-xs">{k.key_prefix}…</TD>
                  <TD>
                    {k.revoked_at ? (
                      <Badge variant="secondary">Revoked</Badge>
                    ) : (
                      <Badge variant={k.scopes.includes('write') ? 'default' : 'outline'}>{k.scopes.includes('write') ? 'Read and write' : 'Read only'}</Badge>
                    )}
                  </TD>
                  <TD className="whitespace-nowrap text-muted-foreground">{k.last_used_at ? timeAgo(k.last_used_at) : 'Never'}</TD>
                  <TD className="whitespace-nowrap text-muted-foreground" title={formatDateTime(k.created_at)}>
                    {timeAgo(k.created_at)}
                    {k.created_by ? ` by ${k.created_by}` : ''}
                  </TD>
                  <TD>
                    {meta.can_manage && !k.revoked_at && (
                      <Button variant="ghost" size="sm" onClick={() => setRevoking(k)} data-testid="revoke-api-key">
                        Revoke
                      </Button>
                    )}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </div>
      )}

      <NewKeyDialog
        open={creating}
        onOpenChange={setCreating}
        onCreated={(k) => {
          setCreating(false)
          setCreated(k)
          void qc.invalidateQueries({ queryKey: dvk.keys(appId) })
        }}
      />
      <Dialog open={created !== null} onOpenChange={(o) => !o && setCreated(null)}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Copy your API key now</DialogTitle>
            <DialogDescription>This is the only time Lead Orbit shows the full key. Store it somewhere safe, such as your password manager or your server’s environment variables.</DialogDescription>
          </DialogHeader>
          {created && (
            <div className="flex gap-2">
              <Input readOnly value={created.key} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} data-testid="new-api-key-value" />
              <CopyButton text={created.key} label="Copy key" testId="copy-api-key" />
            </div>
          )}
          <DialogFooter>
            <Button onClick={() => setCreated(null)}>I’ve copied it</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={revoking !== null}
        onOpenChange={(o) => !o && setRevoking(null)}
        title={`Revoke “${revoking?.name ?? ''}”?`}
        description="Requests with this key are refused from now on. This can’t be undone; create a new key if you need one again."
        confirmLabel="Revoke key"
        destructive
        loading={busy}
        onConfirm={async () => {
          if (!revoking) return
          setBusy(true)
          try {
            await developersApi(appId).revokeKey(revoking.id)
            await qc.invalidateQueries({ queryKey: dvk.keys(appId) })
            toast.success('API key revoked')
          } catch (e) {
            toast.error(errorMessage(e))
          } finally {
            setBusy(false)
            setRevoking(null)
          }
        }}
      />
    </Section>
  )
}

function NewKeyDialog({ open, onOpenChange, onCreated }: { open: boolean; onOpenChange: (o: boolean) => void; onCreated: (k: ApiKeyCreated) => void }) {
  const { app } = useWorkspace()
  const [name, setName] = useState('')
  const [scopes, setScopes] = useState<ApiScope[]>(['read'])
  const [busy, setBusy] = useState(false)

  const create = async () => {
    if (!name.trim()) return
    setBusy(true)
    try {
      const k = await developersApi(app!.id).createKey({
        name: name.trim(),
        scopes,
      })
      setName('')
      setScopes(['read'])
      onCreated(k)
    } catch (e) {
      if (isPlanError(e)) onOpenChange(false)
      else toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const options: { value: ApiScope[]; label: string; hint: string }[] = [
    {
      value: ['read'],
      label: 'Read only',
      hint: 'List and read contacts, deals and pipelines.',
    },
    {
      value: ['read', 'write'],
      label: 'Read and write',
      hint: 'Also create and update contacts, deals, tasks, notes and tags.',
    },
  ]
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>New API key</DialogTitle>
          <DialogDescription>Name it after the integration that will use it.</DialogDescription>
        </DialogHeader>
        <Field label="Name" htmlFor="key-name">
          <Input id="key-name" value={name} maxLength={120} placeholder="e.g. Website sign-ups" onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && void create()} />
        </Field>
        <div className="space-y-2" role="radiogroup" aria-label="Access">
          {options.map((o) => {
            const on = o.value.length === scopes.length
            return (
              <button
                key={o.label}
                type="button"
                role="radio"
                aria-checked={on}
                onClick={() => setScopes(o.value)}
                className={cn('w-full rounded-lg border p-3 text-left transition hover:border-primary/50', on && 'border-primary bg-accent/50 ring-1 ring-primary')}
              >
                <span className="block text-sm font-medium">{o.label}</span>
                <span className="block text-xs text-muted-foreground">{o.hint}</span>
              </button>
            )
          })}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={create} loading={busy} disabled={!name.trim()} data-testid="create-api-key">
            Create key
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// ------------------------------------------------------------------ webhooks

function WebhooksTab({ meta }: { meta: DevelopersMeta }) {
  const { app } = useWorkspace()
  const q = useWebhookEndpoints(app!.id)
  const [editing, setEditing] = useState<WebhookEndpoint | 'new' | null>(null)

  return (
    <div className="space-y-6">
      <Section
        title="Webhook endpoints"
        description={
          <>
            Lead Orbit sends a signed JSON POST to each endpoint when a chosen event happens, and retries for about 9 hours if your server doesn’t answer with a 2xx. HTTPS only. Check the{' '}
            <code className="font-mono text-xs">{meta.signature_header}</code> header to make sure a request came from Lead Orbit (see Docs).
          </>
        }
      >
        {meta.can_manage && (
          <div className="flex justify-end">
            <Button onClick={() => setEditing('new')} data-testid="new-webhook">
              <Plus /> Add endpoint
            </Button>
          </div>
        )}
        {q.isLoading ? (
          <LoadingRows rows={2} />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : !q.data?.length ? (
          <EmptyState icon={Webhook} title="No webhook endpoints yet" description="Add your server’s URL and choose events such as Contact created, Deal won or Booking created." className="py-8" />
        ) : null}
      </Section>
      {q.data?.map((e) => (
        <EndpointCard key={e.id} endpoint={e} meta={meta} onEdit={() => setEditing(e)} />
      ))}
      <EndpointDialog key={editing === null ? 'closed' : editing === 'new' ? 'new' : editing.id} endpoint={editing} meta={meta} onClose={() => setEditing(null)} />
    </div>
  )
}

function EndpointStatus({ e }: { e: WebhookEndpoint }) {
  if (e.enabled) return <Badge variant="success">On</Badge>
  return <Badge variant={e.disabled_reason ? 'warning' : 'secondary'}>{e.disabled_reason ? 'Turned off automatically' : 'Off'}</Badge>
}

function EndpointCard({ endpoint: e, meta, onEdit }: { endpoint: WebhookEndpoint; meta: DevelopersMeta; onEdit: () => void }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const qc = useQueryClient()
  const api = developersApi(appId)
  const [showSecret, setShowSecret] = useState(false)
  const [testEvent, setTestEvent] = useState(e.events[0] ?? meta.events[0]?.key ?? '')
  const [busy, setBusy] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<'delete' | 'rotate' | null>(null)
  const label = (k: string) => meta.events.find((x) => x.key === k)?.label ?? k

  const refresh = () => qc.invalidateQueries({ queryKey: dvk.endpoints(appId) })
  const run = async (what: string, fn: () => Promise<unknown>, done?: string) => {
    setBusy(what)
    try {
      await fn()
      await refresh()
      if (done) toast.success(done)
    } catch (err) {
      if (!isPlanError(err)) toast.error(errorMessage(err))
    } finally {
      setBusy(null)
      setConfirm(null)
    }
  }
  const sendTest = () =>
    run('test', async () => {
      const d = await api.sendTest(e.id, testEvent)
      await qc.invalidateQueries({ queryKey: dvk.deliveries(appId, e.id) })
      if (d.status === 'succeeded') toast.success(`Test event delivered (HTTP ${d.response_status})`)
      else toast.error(d.error ?? 'The test event was not accepted')
    })

  return (
    <Section
      title={e.description || 'Webhook endpoint'}
      description={
        <span className="inline-flex flex-wrap items-center gap-2">
          <EndpointStatus e={e} />
          <span className="break-all font-mono text-xs">{e.url}</span>
        </span>
      }
    >
      {e.disabled_reason && !e.enabled && (
        <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong" role="alert">
          {e.disabled_reason}. Fix your server, send a test event, then turn the endpoint back on.
        </p>
      )}
      {meta.can_manage && (
        <div className="flex flex-wrap items-center gap-2">
          <Switch
            id={`wh-enabled-${e.id}`}
            checked={e.enabled}
            onChange={(v) => void run('toggle', () => api.updateEndpoint(e.id, { enabled: v }), v ? 'Endpoint turned on' : 'Endpoint turned off')}
            label="Send events"
          />
          <span className="flex-1" />
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="More actions">
                <MoreHorizontal />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={onEdit}>
                <Pencil /> Edit URL and events
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setConfirm('rotate')}>
                <RefreshCw /> New signing secret
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem destructive onSelect={() => setConfirm('delete')}>
                <Trash2 /> Delete endpoint
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      )}
      <div>
        <p className="mb-1.5 text-xs font-medium text-muted-foreground">Events</p>
        <div className="flex flex-wrap gap-1.5">
          {e.events.map((k) => (
            <Badge key={k} variant="outline" title={k}>
              {label(k)}
            </Badge>
          ))}
        </div>
      </div>
      {e.secret && (
        <Field label="Signing secret" htmlFor={`wh-secret-${e.id}`} hint="Use it to check the signature of every request.">
          <div className="flex gap-2">
            <Input id={`wh-secret-${e.id}`} readOnly type={showSecret ? 'text' : 'password'} value={e.secret} className="font-mono text-xs" onFocus={(ev) => ev.currentTarget.select()} />
            <Button variant="outline" size="sm" onClick={() => setShowSecret(!showSecret)}>
              {showSecret ? 'Hide' : 'Show'}
            </Button>
            <CopyButton text={e.secret} label="Copy" />
          </div>
        </Field>
      )}
      {meta.can_manage && (
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Send a test event" htmlFor={`wh-test-${e.id}`} className="min-w-56 flex-1">
            <Select id={`wh-test-${e.id}`} value={testEvent} onChange={(ev) => setTestEvent(ev.target.value)}>
              {meta.events.map((x) => (
                <option key={x.key} value={x.key}>
                  {x.label}
                </option>
              ))}
            </Select>
          </Field>
          <Button variant="outline" onClick={sendTest} loading={busy === 'test'} data-testid="send-test-webhook">
            <Send /> Send test
          </Button>
        </div>
      )}
      <Deliveries appId={appId} endpointId={e.id} />

      <ConfirmDialog
        open={confirm === 'delete'}
        onOpenChange={(o) => !o && setConfirm(null)}
        title="Delete this endpoint?"
        description="Events stop being sent to it at once, and its delivery log is removed."
        confirmLabel="Delete endpoint"
        destructive
        loading={busy === 'delete'}
        onConfirm={() => void run('delete', () => api.removeEndpoint(e.id), 'Endpoint deleted')}
      />
      <ConfirmDialog
        open={confirm === 'rotate'}
        onOpenChange={(o) => !o && setConfirm(null)}
        title="Create a new signing secret?"
        description="Requests are signed with the new secret from now on. Update your server first, or it will reject them."
        confirmLabel="New secret"
        loading={busy === 'rotate'}
        onConfirm={() => void run('rotate', () => api.rotateSecret(e.id), 'New signing secret ready')}
      />
    </Section>
  )
}

function EndpointDialog({ endpoint, meta, onClose }: { endpoint: WebhookEndpoint | 'new' | null; meta: DevelopersMeta; onClose: () => void }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const qc = useQueryClient()
  const existing = endpoint && endpoint !== 'new' ? endpoint : null
  const [url, setUrl] = useState(existing?.url ?? '')
  const [description, setDescription] = useState(existing?.description ?? '')
  const [events, setEvents] = useState<string[]>(existing?.events ?? ['contact.created'])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const save = async () => {
    setBusy(true)
    setError(null)
    try {
      const api = developersApi(appId)
      const body = {
        url: url.trim(),
        events,
        description: description.trim() || null,
      }
      if (existing) await api.updateEndpoint(existing.id, body)
      else await api.createEndpoint(body)
      await qc.invalidateQueries({ queryKey: dvk.endpoints(appId) })
      toast.success(existing ? 'Endpoint saved' : 'Endpoint added. Send a test event to check it.')
      onClose()
    } catch (e) {
      if (isPlanError(e)) onClose()
      else if (e instanceof ApiError && e.code === 'INVALID_WEBHOOK_URL') setError(e.message)
      else toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={endpoint !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{existing ? 'Edit endpoint' : 'Add webhook endpoint'}</DialogTitle>
          <DialogDescription>Lead Orbit posts events to this URL. It must be public and use HTTPS.</DialogDescription>
        </DialogHeader>
        <Field label="Endpoint URL" htmlFor="wh-url" error={error ?? undefined}>
          <Input id="wh-url" value={url} maxLength={2000} placeholder="https://example.com/webhooks/lead-orbit" className="font-mono text-xs" onChange={(e) => setUrl(e.target.value)} />
        </Field>
        <Field label="Description" htmlFor="wh-desc" hint="Optional. Helps your team tell endpoints apart.">
          <Input id="wh-desc" value={description} maxLength={200} placeholder="e.g. Sync to our ERP" onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <Field label="Events" htmlFor="wh-events">
          <CheckList idPrefix="wh-event" items={meta.events.map((x) => ({ id: x.key, label: x.label }))} value={events} onChange={setEvents} empty="No events available." />
        </Field>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} loading={busy} disabled={!url.trim() || !events.length} data-testid="save-webhook">
            {existing ? 'Save' : 'Add endpoint'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

const DELIVERY_BADGE: Record<
  WebhookDelivery['status'],
  {
    label: string
    variant: 'success' | 'destructive' | 'warning' | 'secondary'
  }
> = {
  succeeded: { label: 'Delivered', variant: 'success' },
  failed: { label: 'Failed', variant: 'destructive' },
  retrying: { label: 'Retrying', variant: 'warning' },
  pending: { label: 'Sending', variant: 'secondary' },
}

function Deliveries({ appId, endpointId }: { appId: string; endpointId: string }) {
  const [show, setShow] = useState(false)
  const q = useWebhookDeliveries(appId, endpointId, show)
  const [open, setOpen] = useState<string | null>(null)
  return (
    <div>
      <button
        type="button"
        className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline"
        onClick={() => setShow(!show)}
        aria-expanded={show}
        data-testid="toggle-deliveries"
      >
        <ChevronDown className={cn('size-4 transition-transform', show && 'rotate-180')} /> Recent deliveries
      </button>
      {show &&
        (q.isLoading ? (
          <LoadingRows rows={2} />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : !q.data?.length ? (
          <p className="mt-2 text-sm text-muted-foreground">Nothing sent yet. The last 50 deliveries show here.</p>
        ) : (
          <ul className="-mx-2 mt-2 divide-y" data-testid="webhook-deliveries">
            {q.data.map((d) => {
              const b = DELIVERY_BADGE[d.status]
              const expanded = open === d.id
              return (
                <li key={d.id} className="px-2 py-2.5">
                  <button type="button" className="flex w-full items-start gap-3 text-left" onClick={() => setOpen(expanded ? null : d.id)} aria-expanded={expanded}>
                    <span className="min-w-0 flex-1">
                      <span className="flex flex-wrap items-center gap-1.5">
                        <Badge variant={b.variant}>{b.label}</Badge>
                        {d.is_test && <Badge variant="outline">Test</Badge>}
                        <span className="font-mono text-xs">{d.event_type}</span>
                      </span>
                      <span className="mt-0.5 block text-xs text-muted-foreground" title={formatDateTime(d.created_at)}>
                        {timeAgo(d.created_at)}
                        {d.response_status ? ` · HTTP ${d.response_status}` : ''}
                        {d.duration_ms !== null ? ` · ${d.duration_ms} ms` : ''}
                        {` · ${d.attempts} ${d.attempts === 1 ? 'attempt' : 'attempts'}`}
                        {d.status === 'retrying' && d.next_attempt_at ? ` · next ${timeAgo(d.next_attempt_at)}` : ''}
                      </span>
                      {d.error && <span className="mt-0.5 block text-xs text-danger-strong">{d.error}</span>}
                    </span>
                    <ChevronDown className={cn('mt-1 size-4 shrink-0 text-muted-foreground transition-transform', expanded && 'rotate-180')} />
                  </button>
                  {expanded && (
                    <div className="mt-2 space-y-2">
                      <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-md border bg-muted/50 p-3 font-mono text-xs leading-relaxed">
                        {JSON.stringify(d.payload, null, 2)}
                      </pre>
                      {d.response_body && <pre className="max-h-32 overflow-auto whitespace-pre-wrap break-all rounded-md border p-3 font-mono text-xs">{d.response_body}</pre>}
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        ))}
    </div>
  )
}

// ------------------------------------------------------------------ docs

function Code({ children }: { children: string }) {
  return (
    <div className="relative">
      <pre className="overflow-x-auto rounded-md border bg-muted/50 p-3 pr-20 font-mono text-xs leading-relaxed">{children}</pre>
      <div className="absolute right-2 top-2">
        <CopyButton text={children} label="Copy" />
      </div>
    </div>
  )
}

function DocsTab({ meta }: { meta: DevelopersMeta }) {
  const base = meta.base_url
  const h = meta.signature_header
  const endpoints: [string, string][] = [
    ['GET /contacts', 'List contacts. Filters: updated_since, email, phone. Paged with page and page_size (up to 100).'],
    ['POST /contacts', 'Create a contact, or update the one with the same email or phone (201 created, 200 updated). Optional tags (names).'],
    ['GET /contacts/{id} · PATCH /contacts/{id}', 'Read or update one contact.'],
    ['POST /contacts/{id}/tags', 'Add tags by name: {"tags": ["vip"]}.'],
    ['POST /contacts/{id}/notes', 'Add a note: {"body": "..."}.'],
    ['GET /pipelines', 'Pipelines with their stages, and the lost reasons.'],
    ['GET /deals · POST /deals', 'List deals (updated_since, pipeline_id, stage_id, status, contact_id) or create one.'],
    ['GET /deals/{id} · PATCH /deals/{id}', 'Read or update a deal. Send stage_id to move it; a Won or Lost stage closes it (Lost needs lost_reason_id).'],
    ['POST /tasks', 'Create a task, optionally for a contact or deal.'],
    ['GET /lists · POST /lists/{id}/contacts', 'Static lists, and add contacts to one: {"contact_ids": ["..."]}.'],
    ['GET /forms · GET /forms/{id}/submissions', 'Lead forms with their fields, and their submissions (created_since; answers keyed by field label too).'],
    ['GET /booking-pages · GET /bookings', 'Booking pages, and bookings (updated_since, status, booking_page_id, start_from, start_to).'],
    ['GET /bookings/{id} · POST /bookings/{id}/cancel', 'Read a booking, or cancel it: {"reason": "...", "notify_visitor": true}.'],
    ['GET /campaigns · GET /campaigns/{id}', 'Email campaigns with their numbers (sent, delivered, opens, clicks, unsubscribes). Read-only.'],
    ['POST /hooks · DELETE /hooks/{id}', 'REST hooks for Zapier and Make: subscribe a URL to one event ({"target_url", "event"}), unsubscribe with the id.'],
    ['GET /hooks/samples/{event}', 'Recent example payloads of an event, for setting up a Zap.'],
  ]
  return (
    <div className="space-y-6">
      <Section title="REST API" description="JSON over HTTPS. Requests are limited per key (120 a minute); a 429 means wait and retry.">
        <Field label="Base URL" htmlFor="api-base">
          <div className="flex gap-2">
            <Input id="api-base" readOnly value={base} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
            <CopyButton text={base} label="Copy" />
          </div>
        </Field>
        <Code>{`curl ${base}/contacts?updated_since=2026-12-01T00:00:00Z \\\n  -H "Authorization: Bearer lo_live_..."`}</Code>
        <Code>{`curl -X POST ${base}/contacts \\\n  -H "Authorization: Bearer lo_live_..." \\\n  -H "Content-Type: application/json" \\\n  -d '{"first_name": "Priya", "email": "priya@example.com", "phone": "+919876543210", "tags": ["website"]}'`}</Code>
        <Code>{`curl -X PATCH ${base}/deals/DEAL_ID \\\n  -H "Authorization: Bearer lo_live_..." \\\n  -H "Content-Type: application/json" \\\n  -d '{"stage_id": "STAGE_ID"}'`}</Code>
        <ul className="divide-y rounded-md border text-sm">
          {endpoints.map(([path, what]) => (
            <li key={path} className="px-3 py-2">
              <span className="font-mono text-xs font-medium">{path}</span>
              <span className="mt-0.5 block text-xs text-muted-foreground">{what}</span>
            </li>
          ))}
        </ul>
        <p className="text-xs text-muted-foreground">
          Errors look like <code className="font-mono">{'{"error": {"code": "...", "message": "...", "details": ..., "request_id": "..."}}'}</code>. Read-only keys get 403 INSUFFICIENT_SCOPE on
          writes.
        </p>
      </Section>
      <Section
        title="Verifying webhooks"
        description={`Every request has a ${h} header: t is the Unix time it was signed, v1 the HMAC-SHA256 of "t.body" with your endpoint's signing secret. Compare it, and refuse requests older than five minutes.`}
      >
        <Code>{`${h}: t=1764950400,v1=5f2c…`}</Code>
        <Code>{`// Node.js (Express): use the raw request body, not re-serialised JSON
const crypto = require('crypto')

function verify(rawBody, header, secret) {
  const parts = Object.fromEntries(header.split(',').map((p) => p.split('=')))
  if (Math.abs(Date.now() / 1000 - Number(parts.t)) > 300) return false
  const expected = crypto.createHmac('sha256', secret).update(\`\${parts.t}.\${rawBody}\`).digest('hex')
  return crypto.timingSafeEqual(Buffer.from(expected), Buffer.from(parts.v1 || ''))
}`}</Code>
        <Code>{`# Python
import hashlib, hmac, time

def verify(raw_body: bytes, header: str, secret: str) -> bool:
    parts = dict(p.split("=", 1) for p in header.split(","))
    if abs(time.time() - int(parts["t"])) > 300:
        return False
    expected = hmac.new(secret.encode(), f"{parts['t']}.".encode() + raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, parts.get("v1", ""))`}</Code>
        <p className="text-xs text-muted-foreground">
          Answer with any 2xx within 10 seconds. Other answers are retried after 1 minute, 5 minutes, 30 minutes, 2 hours and 6 hours; an endpoint that keeps failing is turned off and your team is
          told. The same event can arrive twice: use its <code className="font-mono">id</code> to ignore repeats.
        </p>
      </Section>
    </div>
  )
}
