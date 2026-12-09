/** Sequences list, the "New sequence" dialog and "Add to sequence" (from the prospect results). */
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Plus, Send } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { type AddInput, type AddResult, oqk, outreachApi, type Sequence, SEQUENCE_STATUS, useOutreachMeta, useSequences } from '@/api/outreach'
import { pqk } from '@/api/prospects'
import { Checkbox } from '@/components/audience'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { timeAgo } from '@/lib/utils'
import { useWorkspace } from '@/hooks/useWorkspace'

const pct = (n: number) => `${Math.round(n * 1000) / 10}%`

export function SequencesTab({ appId, write }: { appId: string; write: boolean }) {
  const q = useSequences(appId)
  const meta = useOutreachMeta(appId)
  const lim = meta.data?.plan_limits
  const { org } = useWorkspace()
  const [creating, setCreating] = useState(false)
  return (
    <>
      {lim && (
        <div className="mb-3 rounded-lg border border-primary/20 bg-primary/5 px-3 py-2 text-sm" data-testid="starter-outbound">
          <strong>Trying cold outbound on Starter:</strong> {lim.mailboxes} mailbox, {lim.sequences} active sequence, {lim.emails_per_day} cold emails a day
          ({lim.emails_left_today ?? 0} left today) and {lim.prospects_per_month} new prospects a month ({lim.prospects_left ?? 0} left).{' '}
          {org && <a href={`/orgs/${org.id}/billing`} className="font-medium text-primary underline-offset-4 hover:underline">Upgrade to Pro</a>} for no limits.
        </div>
      )}
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-2xl text-sm text-muted-foreground">
          A sequence is a short series of plain emails (a first email and a few follow-ups) sent from your mailboxes. It stops for anyone who
          replies, unsubscribes or bounces.
        </p>
        {write && (
          <Button onClick={() => setCreating(true)} data-testid="new-sequence">
            <Plus /> New sequence
          </Button>
        )}
      </div>
      {q.isLoading ? (
        <LoadingRows rows={3} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data?.length ? (
        <EmptyState
          icon={Send}
          title="No sequences yet"
          description="Create a sequence, write the emails (or draft them with AI), then add prospects from your results."
          action={write ? <Button onClick={() => setCreating(true)}><Plus /> New sequence</Button> : undefined}
        />
      ) : (
        <Card className="overflow-hidden">
          <Table>
            <THead>
              <TR>
                <TH>Sequence</TH>
                <TH>Status</TH>
                <TH>Prospects</TH>
                <TH className="hidden md:table-cell">Sent</TH>
                <TH>Replies</TH>
                <TH className="hidden md:table-cell">Needs you</TH>
              </TR>
            </THead>
            <TBody>
              {q.data.map((s) => (
                <TR key={s.id} data-testid="sequence-row">
                  <TD>
                    <Link to={`/apps/${appId}/prospects/sequences/${s.id}`} className="font-medium hover:underline">
                      {s.name}
                    </Link>
                    <div className="text-xs text-muted-foreground">
                      {s.steps.length} {s.steps.length === 1 ? 'email' : 'emails'} · {s.window_label} · updated {timeAgo(s.updated_at)}
                    </div>
                  </TD>
                  <TD>
                    <Badge variant={SEQUENCE_STATUS[s.status].variant}>{SEQUENCE_STATUS[s.status].label}</Badge>
                  </TD>
                  <TD>{s.stats.enrolled}</TD>
                  <TD className="hidden md:table-cell">{s.stats.sent}</TD>
                  <TD>
                    {s.stats.replied}
                    {s.stats.contacted > 0 && <span className="ml-1 text-xs text-muted-foreground">({pct(s.stats.reply_rate)})</span>}
                  </TD>
                  <TD className="hidden md:table-cell">
                    {s.stats.pending_approval + s.stats.needs_attention > 0 ? (
                      <Badge variant="warning">{s.stats.pending_approval + s.stats.needs_attention}</Badge>
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </Card>
      )}
      {creating && <NewSequenceDialog appId={appId} onClose={() => setCreating(false)} />}
    </>
  )
}

export function NewSequenceDialog({ appId, onClose, onCreated }: { appId: string; onClose: () => void; onCreated?: (s: Sequence) => void }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const create = async () => {
    setBusy(true)
    try {
      const s = await outreachApi(appId).createSequence({ name: name.trim() })
      await qc.invalidateQueries({ queryKey: oqk.sequences(appId) })
      if (onCreated) onCreated(s)
      else navigate(`/apps/${appId}/prospects/sequences/${s.id}`)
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
          <DialogTitle>New sequence</DialogTitle>
          <DialogDescription>Name it after who it is for, for example “Dental clinics in Pune”.</DialogDescription>
        </DialogHeader>
        <Field label="Name" htmlFor="seq-name">
          <Input id="seq-name" autoFocus maxLength={120} value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && name.trim() && !busy && create()} />
        </Field>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={create} disabled={!name.trim() || busy} loading={busy} data-testid="create-sequence">
            Create
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Add selected prospect companies (or a whole search) to a sequence: first a dry run that explains who is skipped. */
export function AddToSequenceDialog({
  appId,
  companyIds,
  searchId,
  onClose,
}: {
  appId: string
  companyIds: string[]
  searchId?: string
  onClose: (added: boolean) => void
}) {
  const qc = useQueryClient()
  const seqs = useSequences(appId)
  const meta = useOutreachMeta(appId)
  const open = (seqs.data ?? []).filter((s) => s.status !== 'completed')
  const [sequenceId, setSequenceId] = useState('')
  const [allPeople, setAllPeople] = useState(false)
  const [check, setCheck] = useState<AddResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [creating, setCreating] = useState(false)
  const chosen = sequenceId || open[0]?.id || ''
  const seq = open.find((s) => s.id === chosen)
  const body = (dry: boolean): AddInput => ({ ...(companyIds.length ? { company_ids: companyIds } : { search_id: searchId }), all_people: allPeople, dry_run: dry })

  const run = async (dry: boolean) => {
    if (!chosen) return
    setBusy(true)
    try {
      const r = await outreachApi(appId).add(chosen, body(dry))
      if (dry) setCheck(r)
      else {
        toast.success(`${r.added} ${r.added === 1 ? 'prospect' : 'prospects'} added to ${seq?.name ?? 'the sequence'}`)
        await Promise.all([qc.invalidateQueries({ queryKey: oqk.all(appId) }), qc.invalidateQueries({ queryKey: [...pqk.all(appId), 'companies'] })])
        onClose(true)
      }
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const reasons = check ? Object.entries(check.skipped).filter(([, n]) => n > 0) : []

  return (
    <Dialog open onOpenChange={(o) => !o && onClose(false)}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Add to sequence</DialogTitle>
          <DialogDescription>
            {companyIds.length ? `${companyIds.length} selected ${companyIds.length === 1 ? 'company' : 'companies'}.` : 'Every company found by this search.'} Each company’s best
            business email is added unless you include everyone.
          </DialogDescription>
        </DialogHeader>
        {seqs.isLoading ? (
          <LoadingRows rows={2} />
        ) : !open.length ? (
          <div className="space-y-3 text-sm">
            <p className="text-muted-foreground">You have no sequences yet.</p>
            <Button onClick={() => setCreating(true)}>
              <Plus /> New sequence
            </Button>
          </div>
        ) : (
          <div className="space-y-3">
            <Field label="Sequence" htmlFor="add-seq">
              <Select
                id="add-seq"
                value={chosen}
                onChange={(e) => {
                  setSequenceId(e.target.value)
                  setCheck(null)
                }}
              >
                {open.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.status === 'draft' ? 'draft' : s.status === 'active' ? 'sending' : 'paused'})
                  </option>
                ))}
              </Select>
            </Field>
            <label className="flex items-start gap-2 text-sm">
              <Checkbox
                checked={allPeople}
                onChange={(e) => {
                  setAllPeople(e.target.checked)
                  setCheck(null)
                }}
                className="mt-0.5"
              />
              <span>
                Add everyone with an email at each company
                <span className="block text-xs text-muted-foreground">Off: only the best address per company (usually the decision maker).</span>
              </span>
            </label>
            {seq && !seq.include_guessed && <p className="text-xs text-muted-foreground">Guessed addresses are skipped; turn on “Include guessed emails” in the sequence to add them.</p>}
            {check && (
              <div className="rounded-md border bg-muted/40 p-3 text-sm" data-testid="add-check">
                <div className="font-medium">
                  {check.added} can be added{check.skipped_total ? `, ${check.skipped_total} skipped` : ''}
                </div>
                {reasons.length > 0 && (
                  <ul className="mt-1.5 space-y-0.5 text-xs text-muted-foreground">
                    {reasons.map(([k, n]) => (
                      <li key={k}>
                        {n} · {check.reasons[k] ?? meta.data?.skip_reasons[k] ?? k}
                      </li>
                    ))}
                  </ul>
                )}
                {check.needs_attention > 0 && <p className="mt-1.5 text-xs text-warning-strong">{check.needs_attention} are missing a value an email needs (for example a first name) and will wait for you.</p>}
              </div>
            )}
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onClose(false)}>
            Cancel
          </Button>
          {!check ? (
            <Button onClick={() => run(true)} disabled={!chosen || busy} loading={busy} data-testid="check-add">
              Check
            </Button>
          ) : (
            <Button onClick={() => run(false)} disabled={!check.added || busy} loading={busy} data-testid="confirm-add">
              Add {check.added}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
      {creating && (
        <NewSequenceDialog
          appId={appId}
          onClose={() => setCreating(false)}
          onCreated={(s) => {
            setSequenceId(s.id)
            setCheck(null)
          }}
        />
      )}
    </Dialog>
  )
}
