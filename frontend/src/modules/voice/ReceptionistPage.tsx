/** Voice → AI receptionist: a dedicated US number the business's AI agent answers, booking meetings on a booking page. */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { PhoneIncoming, Plus } from 'lucide-react'
import { useBookingPages } from '@/api/booking'
import { errorMessage } from '@/api/client'
import { receptionistApi, receptionistKey, useReceptionists, type Receptionist } from '@/api/receptionist'
import { useAgents } from '@/api/voice'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { formatDateTime } from '@/lib/utils'

const fmtNumber = (n: string) => (n.startsWith('+1') && n.length === 12 ? `+1 (${n.slice(2, 5)}) ${n.slice(5, 8)}-${n.slice(8)}` : n)

export function ReceptionistPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const q = useReceptionists(appId)
  const [editing, setEditing] = useState<Receptionist | 'new' | null>(null)
  const write = can('campaigns.write')
  const meta = q.data?.meta

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Voice', to: `/apps/${appId}/voice` }, { label: 'AI receptionist' }]}
        title="AI receptionist"
        description="Get a US phone number your AI agent answers, day and night. It answers questions from its training and books meetings on your booking page."
        actions={
          write && (
            <Button onClick={() => setEditing('new')} data-testid="receptionist-new">
              <Plus /> Get a number
            </Button>
          )
        }
      />
      {q.isLoading ? (
        <LoadingRows rows={3} />
      ) : q.isError || !q.data ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <div className="grid gap-4">
          {meta && (
            <p className="text-sm text-muted-foreground">
              Each number costs ${meta.monthly_price_usd.toFixed(2)} a month from your wallet{meta.included_available ? ' (your Pro plan includes one, so your first number is free)' : ''}, plus AI call minutes. US numbers only.
              {!meta.live && ' Calls are simulated until live calling is switched on.'}
            </p>
          )}
          {q.data.items.length === 0 ? (
            <EmptyState
              icon={PhoneIncoming}
              title="No receptionist yet"
              description="Pick one of your AI agents and, if you like, a booking page. You get a number to put on your website and ads."
            />
          ) : (
            q.data.items.map((r) => <ReceptionistCard key={r.id} r={r} write={write} onEdit={() => setEditing(r)} />)
          )}
        </div>
      )}
      {editing && <ReceptionistDialog appId={appId} r={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
    </>
  )
}

function ReceptionistCard({ r, write, onEdit }: { r: Receptionist; write: boolean; onEdit: () => void }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [releasing, setReleasing] = useState(false)
  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true)
    try {
      await fn()
      await qc.invalidateQueries({ queryKey: receptionistKey(appId) })
      toast.success(done)
      setReleasing(false)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card data-testid="receptionist-card">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          <span className="font-mono">{fmtNumber(r.number)}</span>
          {r.status === 'active' ? <Badge variant="success">Answering</Badge> : <Badge variant="warning">Paused</Badge>}
          {r.included && <Badge variant="secondary">Included in Pro</Badge>}
        </CardTitle>
        <CardDescription>{r.name}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {r.renewal_failed_at && (
          <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-warning-strong">
            The monthly fee couldn&apos;t be paid from your wallet, so calls aren&apos;t answered. Top up your wallet to keep this number.
          </p>
        )}
        <dl className="grid grid-cols-[9rem_1fr] gap-y-1.5">
          <dt className="text-muted-foreground">AI agent</dt>
          <dd>{r.agent ? <Link to={`/apps/${appId}/voice/agents/${r.agent.id}`} className="hover:underline">{r.agent.name}</Link> : '—'}</dd>
          <dt className="text-muted-foreground">Books on</dt>
          <dd>{r.booking_page?.name ?? 'No booking (answers questions only)'}</dd>
          <dt className="text-muted-foreground">{r.included ? 'Renews' : 'Next charge'}</dt>
          <dd>
            {r.paid_until ? formatDateTime(r.paid_until) : '—'}
            {!r.included && ` · $${r.monthly_price.toFixed(2)}`}
          </dd>
        </dl>
        <div className="flex flex-wrap gap-2">
          {r.campaign_id && r.has_calls && (
            <Button asChild size="sm" variant="outline">
              <Link to={`/apps/${appId}/voice/campaigns/${r.campaign_id}`}>Calls and transcripts</Link>
            </Button>
          )}
          {write && (
            <>
              <Button size="sm" variant="outline" onClick={onEdit}>
                Edit
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() =>
                  void act(() => receptionistApi(appId).update(r.id, { status: r.status === 'active' ? 'paused' : 'active' }), r.status === 'active' ? 'Paused' : 'Answering calls again')
                }
              >
                {r.status === 'active' ? 'Pause' : 'Resume'}
              </Button>
              <Button size="sm" variant="ghost" className="text-danger-strong" onClick={() => setReleasing(true)}>
                Release number
              </Button>
            </>
          )}
        </div>
      </CardContent>
      <ConfirmDialog
        open={releasing}
        onOpenChange={setReleasing}
        title={`Release ${fmtNumber(r.number)}?`}
        description="Calls to this number stop being answered and the monthly fee stops. You may not get the same number back."
        confirmLabel="Release"
        destructive
        loading={busy}
        onConfirm={() => void act(() => receptionistApi(appId).release(r.id), 'Number released')}
      />
    </Card>
  )
}

function ReceptionistDialog({ appId, r, onClose }: { appId: string; r: Receptionist | null; onClose: () => void }) {
  const qc = useQueryClient()
  const agents = useAgents(appId)
  const pages = useBookingPages(appId)
  const active = (agents.data ?? []).filter((a) => a.status === 'active')
  const [name, setName] = useState(r?.name ?? 'Front desk')
  const [agentId, setAgentId] = useState(r?.agent?.id ?? '')
  const [pageId, setPageId] = useState(r?.booking_page?.id ?? '')
  const [busy, setBusy] = useState(false)
  const chosenAgent = agentId || active[0]?.id || ''
  const save = async () => {
    setBusy(true)
    try {
      const body = { name, agent_id: chosenAgent, booking_page_id: pageId || null }
      const out = r ? await receptionistApi(appId).update(r.id, body) : await receptionistApi(appId).create(body)
      await qc.invalidateQueries({ queryKey: receptionistKey(appId) })
      toast.success(r ? 'Saved' : `Your number is ${fmtNumber(out.number)}`)
      onClose()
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
          <DialogTitle>{r ? 'Edit receptionist' : 'Get a number'}</DialogTitle>
          <DialogDescription>{r ? fmtNumber(r.number) : 'You get a US number right away. Your AI agent answers every call to it.'}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4">
          <Field label="Name" htmlFor="rc-name">
            <Input id="rc-name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field
            label="AI agent"
            htmlFor="rc-agent"
            hint={
              active.length ? (
                'It answers with this agent’s greeting, instructions and training.'
              ) : (
                <>
                  Activate an AI agent first in <Link to={`/apps/${appId}/voice/agents`} className="underline">AI agents</Link>.
                </>
              )
            }
          >
            <Select id="rc-agent" value={chosenAgent} onChange={(e) => setAgentId(e.target.value)} disabled={!active.length}>
              {active.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Book meetings on" htmlFor="rc-page" hint="The agent offers this page's free times and books the caller in. Leave empty to only answer questions.">
            <Select id="rc-page" value={pageId} onChange={(e) => setPageId(e.target.value)}>
              <option value="">Don&apos;t book</option>
              {(pages.data ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => void save()} loading={busy} disabled={!chosenAgent} data-testid="receptionist-save">
            {r ? 'Save' : 'Get the number'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
