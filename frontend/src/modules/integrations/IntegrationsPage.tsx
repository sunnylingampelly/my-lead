/** Integrations of an application: the Claude connector, Google Sheets sync, and how to connect Zapier and Make (REST
 * hooks over the API). */
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Copy, ExternalLink, FileSpreadsheet, Plus, Sparkles, Trash2, Workflow } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { connectorApi, connectorKey, useConnector, type ConnectorConnection } from '@/api/connector'
import { useForms } from '@/api/forms'
import { sheetsApi, sheetsKey, useSheets, type SheetFeed } from '@/api/integrations'
import { ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useAuth } from '@/hooks/useAuth'
import { useWorkspace } from '@/hooks/useWorkspace'
import { timeAgo } from '@/lib/utils'
import { Switch } from '@/modules/forms/ui'
import { productName } from '@/lib/brand'

const RESULTS: Record<string, [boolean, string]> = {
  connected: [true, 'Google Sheets connected'],
  cancelled: [false, 'Google Sheets was not connected'],
  missing_scopes: [false, 'Lead Orbit needs permission to create and edit its own spreadsheets. Connect again and leave the box ticked.'],
  invalid_state: [false, 'That connection link expired or was opened in another browser. Please try again.'],
  error: [false, "Couldn't connect Google Sheets. Please try again."],
}

export function AppIntegrationsPage() {
  const { app, org } = useWorkspace()
  const appId = app!.id
  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Settings', to: `/apps/${appId}/settings` }, { label: 'Integrations' }]}
        title="Integrations"
        description="Send your leads, bookings, deals and payments to the other tools your team uses."
      />
      <div className="grid gap-4">
        <ClaudeCard appId={appId} />
        <SheetsCard appId={appId} />
        <AutomationCard appId={appId} />
      </div>
    </>
  )
}

function SheetsCard({ appId }: { appId: string }) {
  const { can } = useWorkspace()
  const qc = useQueryClient()
  const q = useSheets(appId)
  const [params, setParams] = useSearchParams()
  const [busy, setBusy] = useState(false)
  const [adding, setAdding] = useState(false)
  const [confirm, setConfirm] = useState<null | 'disconnect' | SheetFeed>(null)
  const write = can('settings.write')
  const s = q.data

  const result = params.get('sheets')
  useEffect(() => {
    if (!result) return
    const r = RESULTS[result] ?? RESULTS.error
    if (r[0]) toast.success(r[1])
    else toast.error(r[1])
    const next = new URLSearchParams(params)
    next.delete('sheets')
    setParams(next, { replace: true })
    void qc.invalidateQueries({ queryKey: sheetsKey(appId) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result])

  if (q.isLoading) return <LoadingRows rows={2} />
  if (q.isError || !s) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (!s.configured) return null

  const refresh = () => qc.invalidateQueries({ queryKey: sheetsKey(appId) })
  const connect = async () => {
    setBusy(true)
    try {
      window.location.assign((await sheetsApi(appId).connect()).url)
    } catch (e) {
      toast.error(errorMessage(e))
      setBusy(false)
    }
  }
  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true)
    try {
      await fn()
      await refresh()
      toast.success(done)
      setConfirm(null)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card data-testid="sheets-card">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          <FileSpreadsheet className="size-5 text-success-strong" /> Google Sheets
          <Badge variant="secondary">Pro</Badge>
          {s.connected ? <Badge variant="success">Connected</Badge> : s.status === 'revoked' ? <Badge variant="warning">Needs reconnecting</Badge> : null}
        </CardTitle>
        <CardDescription>
          Add a row to a spreadsheet every time something happens: a form is submitted, a lead arrives, someone books, a deal is won or a payment comes in. {productName()} can
          only open the spreadsheets it creates, nothing else in your Google Drive.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {s.connected ? (
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <span className="min-w-0 flex-1 truncate text-muted-foreground">
              {s.account_email}
              {s.connected_by ? ` · connected by ${s.connected_by}` : ''}
            </span>
            {write && (
              <>
                <Button size="sm" onClick={() => setAdding(true)} data-testid="sheets-add-feed">
                  <Plus /> New sheet
                </Button>
                <Button size="sm" variant="outline" onClick={() => setConfirm('disconnect')} disabled={busy}>
                  Disconnect
                </Button>
              </>
            )}
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            {s.status === 'revoked' && <p className="flex-1 text-sm text-warning-strong">Lead Orbit can no longer reach your Google account. Reconnect it to keep the sheets up to date.</p>}
            {write ? (
              <Button size="sm" loading={busy} onClick={() => void connect()} data-testid="sheets-connect">
                {s.status === 'revoked' ? 'Reconnect Google Sheets' : 'Connect Google Sheets'}
              </Button>
            ) : (
              <p className="text-sm text-muted-foreground">An admin can connect Google Sheets.</p>
            )}
          </div>
        )}
        {s.feeds.length > 0 && (
          <ul className="divide-y rounded-md border" data-testid="sheets-feeds">
            {s.feeds.map((f) => (
              <li key={f.id} className="flex flex-wrap items-center gap-3 px-3 py-2.5 text-sm">
                <div className="min-w-0 flex-1">
                  <a href={f.spreadsheet_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-medium hover:underline">
                    {f.name} <ExternalLink className="size-3.5" />
                  </a>
                  <div className="text-xs text-muted-foreground">
                    {f.event_label} · {f.rows_sent} {f.rows_sent === 1 ? 'row' : 'rows'}
                    {f.last_row_at ? ` · last ${timeAgo(f.last_row_at)}` : ''}
                  </div>
                  {f.last_error && <div className="text-xs text-warning-strong">{f.last_error}</div>}
                </div>
                {write && (
                  <>
                    <Switch
                      id={`feed-${f.id}`}
                      label="On"
                      checked={f.enabled}
                      disabled={busy || !s.connected}
                      onChange={(enabled) => void act(() => sheetsApi(appId).updateFeed(f.id, { enabled }), enabled ? 'Sheet turned on' : 'Sheet paused')}
                    />
                    <Button size="icon" variant="ghost" aria-label={`Remove ${f.name}`} onClick={() => setConfirm(f)}>
                      <Trash2 />
                    </Button>
                  </>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
      {adding && <NewFeedDialog appId={appId} events={s.events} onClose={() => setAdding(false)} onDone={refresh} />}
      <ConfirmDialog
        open={!!confirm}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={confirm === 'disconnect' ? 'Disconnect Google Sheets?' : 'Stop this sheet?'}
        description={
          confirm === 'disconnect'
            ? 'No more rows are added to any sheet. The spreadsheets stay in your Google Drive.'
            : 'No more rows are added to it. The spreadsheet stays in your Google Drive.'
        }
        confirmLabel={confirm === 'disconnect' ? 'Disconnect' : 'Stop'}
        destructive
        loading={busy}
        onConfirm={() =>
          void (confirm === 'disconnect'
            ? act(() => sheetsApi(appId).disconnect(), 'Google Sheets disconnected')
            : confirm && act(() => sheetsApi(appId).deleteFeed(confirm.id), 'Sheet stopped'))
        }
      />
    </Card>
  )
}

function NewFeedDialog({ appId, events, onClose, onDone }: { appId: string; events: { key: string; label: string }[]; onClose: () => void; onDone: () => void }) {
  const forms = useForms(appId)
  const [event, setEvent] = useState(events[0]?.key ?? 'form.submitted')
  const [formId, setFormId] = useState('')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    try {
      const f = await sheetsApi(appId).createFeed({ name: name.trim() || undefined, event, form_id: event === 'form.submitted' && formId ? formId : null })
      toast.success('Spreadsheet created in your Google Drive')
      onDone()
      onClose()
      window.open(f.spreadsheet_url, '_blank', 'noopener')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>New sheet</DialogTitle>
          <DialogDescription>{productName()} creates a spreadsheet with a header row and adds a row for each new one from now on.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4">
          <Field label="Add a row for" htmlFor="feed-event">
            <Select id="feed-event" value={event} onChange={(e) => setEvent(e.target.value)}>
              {events.map((e) => (
                <option key={e.key} value={e.key}>
                  {e.label}
                </option>
              ))}
            </Select>
          </Field>
          {event === 'form.submitted' && (
            <Field label="Form" htmlFor="feed-form" hint="Pick one form to get a column for each of its questions.">
              <Select id="feed-form" value={formId} onChange={(e) => setFormId(e.target.value)}>
                <option value="">All forms</option>
                {(forms.data ?? []).map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label="Spreadsheet name" htmlFor="feed-name" hint="Optional.">
            <Input id="feed-name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => void save()} loading={busy} data-testid="sheets-feed-save">
            Create spreadsheet
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function AutomationCard({ appId }: { appId: string }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Workflow className="size-5 text-primary" /> Zapier and Make
        </CardTitle>
        <CardDescription>
          Connect Lead Orbit to thousands of apps. Start a Zap or scenario when a lead, form submission, booking, deal, accepted quote or payment comes in, and create or
          update contacts, deals, tasks and list members from other apps.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2 text-sm">
        <ol className="list-decimal space-y-1 pl-5">
          <li>
            Create an API key with read and write access in{' '}
            <Link to={`/apps/${appId}/developers`} className="text-primary underline underline-offset-2">
              API & webhooks
            </Link>{' '}
            (Pro plan).
          </li>
          <li>In Zapier or Make, add the Lead Orbit app and paste the key when it asks for your account.</li>
          <li>Pick a trigger or action. Zaps and scenarios you switch on show up in your webhooks list as “[hook] Zapier” or “[hook] Make”.</li>
        </ol>
      </CardContent>
    </Card>
  )
}

function ClaudeCard({ appId }: { appId: string }) {
  const { user } = useAuth()
  const qc = useQueryClient()
  const q = useConnector(appId)
  const [confirm, setConfirm] = useState<ConnectorConnection | null>(null)
  const [busy, setBusy] = useState(false)
  const [switching, setSwitching] = useState(false)
  const info = q.data
  const setEnabled = async (enabled: boolean) => {
    setSwitching(true)
    try {
      await connectorApi.setEnabled(appId, enabled)
      toast.success(enabled ? 'AI connectors turned on' : 'AI connectors turned off')
      void qc.invalidateQueries({ queryKey: connectorKey(appId) })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setSwitching(false)
    }
  }
  const copy = () => info && navigator.clipboard?.writeText(info.mcp_url).then(() => toast.success('Connector URL copied'))
  const disconnect = async () => {
    if (!confirm) return
    setBusy(true)
    try {
      await connectorApi.disconnect(appId, confirm.id)
      toast.success(`${confirm.client_name} disconnected`)
      setConfirm(null)
      void qc.invalidateQueries({ queryKey: connectorKey(appId) })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Sparkles className="size-5 text-primary" /> Claude
        </CardTitle>
        <CardDescription>
          Ask Claude about your leads, pipeline and quotes, and let it update your CRM: look up contacts, deals and unpaid quotes, add notes and tasks, move deals. It never sends
          messages, deletes anything or spends your wallet itself. Changes it makes can start your automations, like changes you make.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        {q.isLoading && <LoadingRows rows={2} />}
        {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
        {info && (
          <>
            {info.can_manage && (
              <Switch
                id="ai-connectors-enabled"
                checked={info.enabled}
                onChange={(v) => void setEnabled(v)}
                disabled={switching}
                label="Allow AI connectors in this workspace"
                hint="Off: nobody can connect Claude or another AI app here, and connected ones stop working until you turn it back on. Each change Claude makes is in the audit log."
              />
            )}
            {!info.enabled && (
              <p className="rounded-lg border bg-muted/50 p-3 text-muted-foreground">
                AI connectors are turned off for this workspace{info.can_manage ? '' : ' by an admin'}. Connected apps can't read or change anything here.
              </p>
            )}
            <div className="flex items-center gap-2">
              <Input readOnly value={info.mcp_url} aria-label="Connector URL" className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
              <Button type="button" variant="outline" size="sm" onClick={() => void copy()}>
                <Copy className="size-4" /> Copy
              </Button>
            </div>
            <ol className="list-decimal space-y-1 pl-5">
              <li>
                In Claude, open <span className="font-medium">Settings → Connectors</span> and choose <span className="font-medium">Add custom connector</span>.
              </li>
              <li>Name it Lead Orbit, paste the URL above and add it.</li>
              <li>Click Connect, sign in to Lead Orbit, pick this workspace and choose whether Claude may make changes.</li>
            </ol>
            <p className="text-xs text-muted-foreground">
              Claude Code: <code className="rounded bg-muted px-1">claude mcp add --transport http lead-orbit {info.mcp_url}</code>, then run /mcp to sign in. Works on every plan.
            </p>
            <div className="grid gap-2">
              <p className="font-medium">Connected</p>
              {info.connections.length === 0 && <p className="text-muted-foreground">Nothing is connected to this workspace yet.</p>}
              {info.connections.map((c) => (
                <div key={c.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2">
                  <div className="min-w-0">
                    <p className="font-medium">
                      {c.client_name}{' '}
                      <Badge variant="secondary">{c.scopes.includes('write') ? 'Read and changes' : 'Read only'}</Badge>
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {c.user && c.user.id !== user?.id ? `${c.user.name} · ` : ''}Connected {timeAgo(c.created_at)}
                      {c.last_used_at ? ` · last used ${timeAgo(c.last_used_at)}` : ''}
                    </p>
                  </div>
                  <Button type="button" variant="ghost" size="sm" onClick={() => setConfirm(c)}>
                    <Trash2 className="size-4" /> Disconnect
                  </Button>
                </div>
              ))}
            </div>
          </>
        )}
      </CardContent>
      <ConfirmDialog
        open={!!confirm}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={`Disconnect ${confirm?.client_name ?? ''}?`}
        description="It stops working in this workspace at once. You can connect it again from Claude."
        confirmLabel="Disconnect"
        destructive
        loading={busy}
        onConfirm={() => void disconnect()}
      />
    </Card>
  )
}
