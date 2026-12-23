import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, ExternalLink, Info, Plus, RefreshCw, Trash2, X } from 'lucide-react'
import { aqk, audienceApi, useAttributes, useFieldCatalog, useLists, useSegments, useTags } from '@/api/audience'
import { useSlackChannels, useSlackStatus } from '@/api/ai'
import type { FlowNode, NodeType } from '@/api/automation'
import { errorMessage } from '@/api/client'
import { useCampaigns, useSenders, useTemplates } from '@/api/email'
import { useAgents, useVoiceCampaigns } from '@/api/voice'
import { useWhatsAppTemplates } from '@/api/whatsapp'
import { useForms } from '@/api/forms'
import { useLeadSources } from '@/api/leadSources'
import { useBookingPages } from '@/api/booking'
import { useBots } from '@/api/chat'
import { useAssignmentRules, useCrmSettings, useCrmTeam, usePipelines, useScoringRules } from '@/api/crm'
import { Button } from '@/components/ui/button'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { TimePicker } from '@/components/ui/date-picker'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn } from '@/lib/utils'
import type { SegmentGroup } from '@/types/audience'
import { GroupEditor } from '../audience/SegmentBuilderPage'
import { VariableMapper } from '../whatsapp/components'
import { CATEGORY_LABEL, defaultVariables, TEMPLATE_STATUS } from '../whatsapp/format'
import type { WaVariables } from '@/types/whatsapp'
import { CRM_ACTION_LABEL, CRM_TRIGGERS, DEAL_TRIGGERS, ENGAGEMENT_TRIGGERS, LEAD_CAPTURE_TRIGGERS, NODE_META, TRIGGER_LABEL, UNAVAILABLE_TRIGGERS } from './meta'
import { productName } from '@/lib/brand'

type Data = Record<string, unknown>

/** A prerequisite created on another page: opens it in a new tab (the builder keeps your edits) and refreshes the options here. */
function CreateElsewhere({ what, to, onRefresh, refreshing, empty = true }: { what: string; to: string; onRefresh: () => void; refreshing?: boolean; empty?: boolean }) {
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground" data-testid="create-elsewhere">
      {empty ? `No ${what} yet.` : `Need another ${what.replace(/s$/, '')}?`}
      <a className="inline-flex items-center gap-1 font-medium text-primary hover:underline" href={to} target="_blank" rel="noreferrer">
        Create one <ExternalLink className="size-3" />
      </a>
      <button type="button" onClick={onRefresh} className="inline-flex items-center gap-1 font-medium text-primary hover:underline" aria-label={`Refresh ${what}`}>
        <RefreshCw className={cn('size-3', refreshing && 'animate-spin')} /> Refresh
      </button>
    </p>
  )
}

/** Create a tag or list without leaving the builder. */
function InlineCreate({ kind, appId, onCreated }: { kind: 'tag' | 'list'; appId: string; onCreated: (id: string) => void }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  if (!open)
    return (
      <button type="button" className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline" onClick={() => setOpen(true)}>
        <Plus className="size-3" /> New {kind}
      </button>
    )
  const create = async () => {
    if (!name.trim()) return
    setBusy(true)
    try {
      const api = audienceApi(appId)
      const created = kind === 'tag' ? await api.createTag({ name: name.trim() }) : await api.createList({ name: name.trim() })
      await qc.invalidateQueries({ queryKey: kind === 'tag' ? aqk.tags(appId) : aqk.lists(appId) })
      onCreated(created.id)
      toast.success(`${kind === 'tag' ? 'Tag' : 'List'} “${name.trim()}” created`)
      setOpen(false)
      setName('')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="flex items-center gap-2">
      <Input
        autoFocus
        aria-label={`New ${kind} name`}
        placeholder={kind === 'tag' ? 'Tag name' : 'List name'}
        value={name}
        maxLength={100}
        onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault()
            create()
          }
          if (e.key === 'Escape') setOpen(false)
        }}
        className="h-8"
      />
      <Button type="button" size="sm" loading={busy} onClick={create}>
        Create
      </Button>
      <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>
        Cancel
      </Button>
    </div>
  )
}

function Note({ tone = 'info', children }: { tone?: 'info' | 'warn'; children: React.ReactNode }) {
  const Icon = tone === 'warn' ? AlertTriangle : Info
  return (
    <div className={cn('flex gap-2 rounded-md px-3 py-2 text-xs', tone === 'warn' ? 'border border-warning-border bg-warning-soft text-warning-strong' : 'bg-muted/50 text-muted-foreground')}>
      <Icon className="mt-0.5 size-3.5 shrink-0" />
      <div className="space-y-1">{children}</div>
    </div>
  )
}

const NewTab = ({ to, children }: { to: string; children: React.ReactNode }) => (
  <a className="inline-flex items-center gap-1 font-medium text-primary hover:underline" href={to} target="_blank" rel="noreferrer">
    {children} <ExternalLink className="size-3" />
  </a>
)

export function Inspector({
  node,
  nodes,
  issues,
  warnings = [],
  onChange,
  onDelete,
  onClose,
  readOnly,
}: {
  node: FlowNode
  nodes: FlowNode[]
  issues: string[]
  warnings?: string[]
  onChange: (data: Data) => void
  onDelete: () => void
  onClose: () => void
  readOnly: boolean
}) {
  const { app } = useWorkspace()
  const id = app!.id
  const d = node.data
  const set = (patch: Data) => onChange({ ...d, ...patch })
  const meta = NODE_META[node.type]
  const Icon = meta.icon
  const base = `/apps/${id}`
  const str = (k: string) => (d[k] as string | undefined) ?? ''

  return (
    <aside
      className={cn(
        // Bottom sheet on small screens, side panel from md up.
        'fixed inset-x-0 bottom-0 z-30 flex max-h-[72vh] w-full flex-col rounded-t-2xl border-t bg-card shadow-pop',
        'md:static md:z-auto md:h-full md:max-h-none md:w-[340px] md:shrink-0 md:rounded-none md:border-l md:border-t-0 md:shadow-none',
      )}
      aria-label="Step settings"
      data-testid="inspector"
    >
      <div className="flex items-center gap-2 border-b px-4 py-3">
        <span className={`flex size-7 items-center justify-center rounded-md ${meta.tone}`}>
          <Icon className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-semibold">{meta.label}</div>
          <div className="text-xs text-muted-foreground">{meta.description}</div>
        </div>
        <Button variant="ghost" size="icon" aria-label="Close settings" onClick={onClose}>
          <X />
        </Button>
      </div>
      <fieldset disabled={readOnly} className="flex-1 space-y-4 overflow-y-auto p-4">
        {issues.length > 0 && (
          <ul className="space-y-1 rounded-lg border border-danger-border bg-danger-soft p-3 text-xs text-danger-strong" data-testid="inspector-issues">
            {issues.map((i) => (
              <li key={i}>{i}</li>
            ))}
          </ul>
        )}
        {warnings.length > 0 && (
          <ul className="space-y-1 rounded-lg border border-warning-border bg-warning-soft p-3 text-xs text-warning-strong" data-testid="inspector-warnings">
            {warnings.map((i) => (
              <li key={i}>{i}</li>
            ))}
          </ul>
        )}
        {node.type !== 'trigger' && node.type !== 'end' && (
          <Field label="Step name (optional)" htmlFor="n-label">
            <Input id="n-label" value={str('label')} onChange={(e) => set({ label: e.target.value })} maxLength={80} />
          </Field>
        )}
        <StepFields type={node.type} d={d} set={set} str={str} appId={id} base={base} nodes={nodes} nodeId={node.id} />
      </fieldset>
      {node.type !== 'trigger' && !readOnly && (
        <div className="border-t p-3">
          <Button variant="outline" className="w-full text-destructive" onClick={onDelete}>
            <Trash2 /> Delete step
          </Button>
        </div>
      )}
    </aside>
  )
}

export type FormProps = { d: Data; set: (p: Data) => void; str: (k: string) => string; appId: string; base: string }

/** A step's settings fields (used by the side panel here and by WhatsApp journeys' block editor). */
export function StepFields({ type, d, set, str, appId, base, nodes, nodeId }: FormProps & { type: NodeType; nodes: FlowNode[]; nodeId: string }) {
  const p = { d, set, str, appId, base }
  switch (type) {
    case 'trigger':
      return <TriggerForm {...p} />
    case 'send_email':
      return <EmailForm {...p} />
    case 'send_sms':
      // A retired step type (older workflows only): skipped when the workflow runs.
      return (
        <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong" data-testid="unavailable-step">
          This step is no longer available. It is skipped when the workflow runs; remove it before publishing.
        </p>
      )
    case 'voice_call':
      return <VoiceForm {...p} />
    case 'send_whatsapp':
      return <WhatsAppForm {...p} />
    case 'wait':
      return (
        <div className="grid grid-cols-2 gap-3">
          <Field label="Wait for" htmlFor="w-amount">
            <Input id="w-amount" type="number" min={1} value={String(d.amount ?? 1)} onChange={(e) => set({ amount: Number(e.target.value) })} />
          </Field>
          <Field label="Unit" htmlFor="w-unit">
            <Select id="w-unit" value={str('unit') || 'days'} onChange={(e) => set({ unit: e.target.value })}>
              <option value="minutes">Minutes</option>
              <option value="hours">Hours</option>
              <option value="days">Days</option>
            </Select>
          </Field>
        </div>
      )
    case 'condition':
      return <ConditionForm d={d} set={set} str={str} appId={appId} nodes={nodes} nodeId={nodeId} />
    case 'split':
      return (
        <Field label="Share of people on path A" htmlFor="s-pct" hint={`Path B gets the remaining ${100 - Number(d.percent_a ?? 50)}%. Each person is assigned at random.`}>
          <div className="flex items-center gap-3">
            <input id="s-pct" type="range" min={1} max={99} value={Number(d.percent_a ?? 50)} onChange={(e) => set({ percent_a: Number(e.target.value) })} className="flex-1 accent-[hsl(var(--primary))]" />
            <span className="w-12 text-right text-sm tabular-nums">{Number(d.percent_a ?? 50)}%</span>
          </div>
        </Field>
      )
    case 'update_contact':
      return <UpdateForm {...p} />
    case 'crm_action':
      return <CrmActionForm {...p} />
    case 'ai_step':
      return <AiStepForm {...p} />
    case 'slack_message':
      return <SlackForm {...p} />
    case 'webhook':
      return <WebhookForm {...p} />
    default:
      return <p className="text-sm text-muted-foreground">The journey ends here for this person.</p>
  }
}

function TagPicker({ id, label, value, onChange, appId }: { id: string; label: string; value: string; onChange: (v: string) => void; appId: string }) {
  const tags = useTags(appId)
  return (
    <Field label={label} htmlFor={id} action={<InlineCreate kind="tag" appId={appId} onCreated={onChange} />}>
      <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{tags.data?.length === 0 ? 'No tags yet: create one' : 'Choose…'}</option>
        {tags.data?.map((t) => (
          <option key={t.id} value={t.id}>
            {t.name}
          </option>
        ))}
      </Select>
    </Field>
  )
}

function ListPicker({ id, label, value, onChange, appId }: { id: string; label: string; value: string; onChange: (v: string) => void; appId: string }) {
  const lists = useLists(appId)
  return (
    <Field label={label} htmlFor={id} action={<InlineCreate kind="list" appId={appId} onCreated={onChange} />}>
      <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{lists.data?.length === 0 ? 'No lists yet: create one' : 'Choose…'}</option>
        {lists.data?.map((l) => (
          <option key={l.id} value={l.id}>
            {l.name}
          </option>
        ))}
      </Select>
    </Field>
  )
}

function TriggerForm({ d, set, str, appId, base }: FormProps) {
  const segments = useSegments(appId)
  const kind = str('kind') || 'contact_created'
  const audience = Object.keys(TRIGGER_LABEL).filter((k) => !CRM_TRIGGERS.includes(k) && !ENGAGEMENT_TRIGGERS.includes(k) && !LEAD_CAPTURE_TRIGGERS.includes(k) && !UNAVAILABLE_TRIGGERS.includes(k))
  const { app } = useWorkspace()
  // The WhatsApp trigger is offered only when WhatsApp is switched on (or when a workflow already uses it).
  const crm = CRM_TRIGGERS.filter((k) => !LEAD_CAPTURE_TRIGGERS.includes(k) && (k !== 'whatsapp_received' || app?.whatsapp_enabled || kind === k) && (k !== 'ai_call_completed' || app?.voice_enabled || kind === k))
  return (
    <>
      <Field label="Start when" htmlFor="t-kind">
        <Select id="t-kind" value={kind} onChange={(e) => set({ kind: e.target.value, pipeline_id: null, stage_id: null })}>
          {(
            [
              ['Audience', audience],
              ['Lead capture', LEAD_CAPTURE_TRIGGERS],
              ['Engagement', ENGAGEMENT_TRIGGERS.filter((k) => k !== 'call_answered' || app?.voice_enabled || kind === k)],
              ['CRM', crm],
              // A retired trigger an older workflow still uses: listed only while selected.
              ...(UNAVAILABLE_TRIGGERS.includes(kind) ? ([['Unavailable', [kind]]] as const) : []),
            ] as const
          ).map(([group, keys]) => (
            <optgroup key={group} label={group}>
              {keys.map((k) => (
                <option key={k} value={k} disabled={UNAVAILABLE_TRIGGERS.includes(k)}>
                  {TRIGGER_LABEL[k]}
                </option>
              ))}
            </optgroup>
          ))}
        </Select>
      </Field>
      {DEAL_TRIGGERS.includes(kind) && <PipelineStagePicker appId={appId} str={str} set={set} withStage={kind === 'deal_stage_changed'} optional />}
      {kind === 'added_to_list' && <ListPicker id="t-list" label="List" value={str('list_id')} onChange={(v) => set({ list_id: v })} appId={appId} />}
      {kind === 'date_reached' && <DateTriggerForm d={d} set={set} str={str} appId={appId} base={base} />}
      {kind === 'tag_added' && <TagPicker id="t-tag" label="Tag" value={str('tag_id')} onChange={(v) => set({ tag_id: v })} appId={appId} />}
      {kind === 'segment_entered' && (
        <>
          <Field label="Segment" htmlFor="t-seg">
            <Select id="t-seg" value={str('segment_id')} onChange={(e) => set({ segment_id: e.target.value })}>
              <option value="">Choose…</option>
              {segments.data?.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </Field>
          <CreateElsewhere what="segments" empty={segments.data?.length === 0} to={`${base}/audience/segments/new`} onRefresh={() => segments.refetch()} refreshing={segments.isFetching} />
        </>
      )}
      {(kind === 'email_clicked' || kind === 'email_replied') && <CampaignPicker channel="email" appId={appId} value={str('campaign_id')} onChange={(v) => set({ campaign_id: v || null })} />}
      {kind === 'call_answered' && <CampaignPicker channel="voice" appId={appId} value={str('campaign_id')} onChange={(v) => set({ campaign_id: v || null })} />}
      {kind === 'unsubscribed' && (
        <Field label="Channel" htmlFor="t-channel">
          <Select id="t-channel" value={str('channel')} onChange={(e) => set({ channel: e.target.value || null })}>
            <option value="">Any channel</option>
            <option value="email">Email</option>
            <option value="voice">Calls</option>
            {app?.whatsapp_enabled && <option value="whatsapp">WhatsApp</option>}
          </Select>
        </Field>
      )}
      {(kind === 'score_reached' || kind === 'sla_breached') && <CrmTriggerPrereq kind={kind} appId={appId} base={base} />}
      {kind === 'form_submitted' && <FormTriggerPicker appId={appId} base={base} value={str('form_id')} onChange={(v) => set({ form_id: v || null })} />}
      {kind === 'booking_created' && <BookingPagePicker appId={appId} base={base} value={str('booking_page_id')} onChange={(v) => set({ booking_page_id: v || null })} />}
      {kind === 'lead_received' && <LeadSourcePicker appId={appId} base={base} value={str('lead_source_id')} onChange={(v) => set({ lead_source_id: v || null })} />}
      {(kind === 'chat_lead_captured' || kind === 'chat_conversation_closed') && <ChatBotPicker appId={appId} value={str('bot_id')} onChange={(v) => set({ bot_id: v || null })} />}
      {kind === 'chat_conversation_closed' && (
        <Field label="Lead quality (AI summary)" htmlFor="t-quality">
          <Select id="t-quality" value={str('lead_quality')} onChange={(e) => set({ lead_quality: e.target.value || null })}>
            <option value="">Any</option>
            <option value="hot">Hot</option>
            <option value="warm">Warm</option>
            <option value="cold">Cold</option>
          </Select>
        </Field>
      )}
      {kind === 'ai_call_completed' && (
        <Field label="Interest" htmlFor="t-interest">
          <Select id="t-interest" value={str('interest')} onChange={(e) => set({ interest: e.target.value || null })}>
            <option value="">Any outcome</option>
            <option value="hot">Hot</option>
            <option value="warm">Warm</option>
            <option value="cold">Cold</option>
            <option value="not_interested">Not interested</option>
          </Select>
        </Field>
      )}
      <p className="rounded-md bg-muted/50 px-3 py-2 text-xs text-muted-foreground">
        {kind === 'whatsapp_received'
          ? 'Starts each time someone writes to your WhatsApp number, for the contact with that number (a new lead is created for someone new). Replies of STOP or START count too.'
          : kind === 'prospect_replied'
          ? 'Starts when a prospect replies to a cold email sequence. Out-of-office notes, “not interested” replies and unsubscribe requests don’t count. The prospect is added to the CRM first, without marketing consent.'
          : CRM_TRIGGERS.includes(kind)
          ? 'Starts for the contact linked to the event (for deals, the primary contact). Events without a contact are skipped.'
          : kind === 'segment_entered'
            ? 'Everyone in the segment when you activate is enrolled, then anyone who joins later. Checked every few seconds.'
            : UNAVAILABLE_TRIGGERS.includes(kind)
              ? 'This trigger is no longer available and never starts the journey. Choose another trigger.'
              : kind === 'email_replied'
                ? 'Starts when a contact replies to an email you sent (campaign, workflow, one-off or form auto-reply). Out-of-office replies and bounces don’t count.'
              : kind === 'unsubscribed'
                ? 'Starts when someone withdraws consent. Messages on that channel will no longer reach them; use this to update records or alert the team.'
                : kind === 'date_reached'
                  ? 'Starts for each contact whose date matches, at the chosen time in this app’s time zone. Yearly dates (birthdays, anniversaries) repeat every year.'
                : kind === 'form_submitted'
                  ? 'Starts for each submission after activation, for the contact the submission creates or updates.'
                  : kind === 'lead_received'
                    ? 'Starts for each lead after activation (JustDial, IndiaMART, Google Ads, Zapier…), for the contact the lead creates or updates.'
                  : kind === 'booking_created'
                    ? 'Starts for each new booking after activation, for the contact who booked. Rescheduling doesn’t start it again.'
                  : 'Only events after activation start the journey. Imports and bulk actions count too. You can also enroll people manually once it is active.'}
      </p>
    </>
  )
}

function ChatBotPicker({ appId, value, onChange }: { appId: string; value: string; onChange: (v: string) => void }) {
  const bots = useBots(appId)
  return (
    <Field label="Chatbot" htmlFor="t-bot">
      <Select id="t-bot" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Any chatbot</option>
        {bots.data?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
      </Select>
    </Field>
  )
}

function FormTriggerPicker({ appId, base, value, onChange }: { appId: string; base: string; value: string; onChange: (v: string) => void }) {
  const { can } = useWorkspace()
  const forms = useForms(appId, can('forms.read'))
  return (
    <>
      <Field label="Which form" htmlFor="t-form" hint="Leave as “Any form” to start on every lead form in this application.">
        <Select id="t-form" value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">Any form</option>
          {forms.data?.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </Select>
      </Field>
      {forms.data?.length === 0 && <CreateElsewhere what="forms" to={`${base}/forms`} onRefresh={() => forms.refetch()} refreshing={forms.isFetching} />}
    </>
  )
}

function LeadSourcePicker({ appId, base, value, onChange }: { appId: string; base: string; value: string; onChange: (v: string) => void }) {
  const { can } = useWorkspace()
  const sources = useLeadSources(appId, can('lead_sources.read'))
  return (
    <>
      <Field label="Which lead source" htmlFor="t-lead-source" hint="Leave as “Any source” to start on every lead source in this application.">
        <Select id="t-lead-source" value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">Any source</option>
          {sources.data?.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </Select>
      </Field>
      {sources.data?.length === 0 && <CreateElsewhere what="lead sources" to={`${base}/lead-sources`} onRefresh={() => sources.refetch()} refreshing={sources.isFetching} />}
    </>
  )
}

function BookingPagePicker({ appId, base, value, onChange }: { appId: string; base: string; value: string; onChange: (v: string) => void }) {
  const { can } = useWorkspace()
  const pages = useBookingPages(appId, can('bookings.read'))
  return (
    <>
      <Field label="Which booking page" htmlFor="t-booking-page" hint="Leave as “Any booking page” to start on every booking in this application.">
        <Select id="t-booking-page" value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">Any booking page</option>
          {pages.data?.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
      </Field>
      {pages.data?.length === 0 && <CreateElsewhere what="booking pages" to={`${base}/bookings?tab=pages`} onRefresh={() => pages.refetch()} refreshing={pages.isFetching} />}
    </>
  )
}

function CampaignPicker({ channel, appId, value, onChange }: { channel: 'email' | 'voice'; appId: string; value: string; onChange: (v: string) => void }) {
  const email = useCampaigns(appId, { page: 1, page_size: 100 })
  const voice = useVoiceCampaigns(appId, { page: 1, page_size: 100 })
  const items = (channel === 'email' ? email.data?.items : voice.data?.items) as { id: string; name: string }[] | undefined
  return (
    <Field label={channel === 'email' ? 'Campaign (optional)' : 'Call campaign (optional)'} htmlFor="t-campaign" hint="Leave as “any” to include messages sent by workflows too.">
      <Select id="t-campaign" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{channel === 'email' ? 'Any email' : 'Any call'}</option>
        {items?.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
          </option>
        ))}
      </Select>
    </Field>
  )
}

function CrmTriggerPrereq({ kind, appId, base }: { kind: string; appId: string; base: string }) {
  const settings = useCrmSettings(appId)
  const rules = useScoringRules(appId)
  const s = settings.data
  const refresh = (
    <button type="button" className="inline-flex items-center gap-1 font-medium text-primary hover:underline" onClick={() => { settings.refetch(); rules.refetch() }}>
      <RefreshCw className={cn('size-3', (settings.isFetching || rules.isFetching) && 'animate-spin')} /> Refresh
    </button>
  )
  if (!s) return null
  if (kind === 'score_reached') {
    const none = rules.data && rules.data.filter((r) => r.active !== false).length === 0
    return (
      <Note tone={none ? 'warn' : 'info'}>
        <p data-testid="hot-threshold">
          A lead becomes hot at a score of <strong>{s.hot_score_threshold}</strong>.
        </p>
        {none && <p>No lead scoring rules yet, so no one can become hot.</p>}
        <p className="flex flex-wrap gap-3">
          <NewTab to={`${base}/crm/settings`}>{none ? 'Add scoring rules' : 'Change in CRM settings'}</NewTab>
          {refresh}
        </p>
      </Note>
    )
  }
  return (
    <Note tone={s.sla_enabled ? 'info' : 'warn'}>
      <p data-testid="sla-state">
        {s.sla_enabled ? (
          <>
            First-response SLA is on: <strong>{s.sla_minutes} minutes</strong>.
          </>
        ) : (
          'The first-response SLA is off in CRM settings, so this trigger can never fire. Turn it on first.'
        )}
      </p>
      <p className="flex flex-wrap gap-3">
        <NewTab to={`${base}/crm/settings`}>{s.sla_enabled ? 'Change in CRM settings' : 'Turn on in CRM settings'}</NewTab>
        {refresh}
      </p>
    </Note>
  )
}

function EmailForm({ set, str, appId, base }: FormProps) {
  const senders = useSenders(appId)
  const templates = useTemplates(appId)
  const noVerified = senders.data && !senders.data.some((s) => s.status === 'verified')
  return (
    <>
      <Field label="From" htmlFor="e-sender">
        <Select id="e-sender" value={str('sender_id')} onChange={(e) => set({ sender_id: e.target.value })}>
          <option value="">Choose a sender…</option>
          {senders.data?.map((s) => (
            <option key={s.id} value={s.id} disabled={s.status !== 'verified'}>
              {s.from_name} &lt;{s.from_email}&gt;{s.status !== 'verified' ? ' (not verified)' : ''}
            </option>
          ))}
        </Select>
      </Field>
      {noVerified && <CreateElsewhere what="verified senders" to={`${base}/email/senders`} onRefresh={() => senders.refetch()} refreshing={senders.isFetching} />}
      <Field label="Email template" htmlFor="e-tpl">
        <Select id="e-tpl" value={str('template_id')} onChange={(e) => set({ template_id: e.target.value })}>
          <option value="">Choose a template…</option>
          {templates.data?.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name}
            </option>
          ))}
        </Select>
      </Field>
      <CreateElsewhere what="email templates" empty={templates.data?.length === 0} to={`${base}/email/templates`} onRefresh={() => templates.refetch()} refreshing={templates.isFetching} />
      <Field label="Subject override (optional)" htmlFor="e-subj" hint="Leave empty to use the template’s subject.">
        <Input id="e-subj" value={str('subject')} onChange={(e) => set({ subject: e.target.value })} />
      </Field>
      <p className="text-xs text-muted-foreground">Each person receives this email at most once. Consent and suppression are checked at send time.</p>
    </>
  )
}

function VoiceForm({ str, set, appId, base }: FormProps) {
  const agents = useAgents(appId)
  const active = agents.data?.filter((a) => a.status === 'active')
  const current = agents.data?.find((a) => a.id === str('agent_id'))
  return (
    <>
      <p className="text-xs text-muted-foreground">An AI agent you trained calls the contact and holds the conversation. Calls come from a number {productName()} manages for the contact’s country.</p>
      <Field label="AI agent" htmlFor="v-agent">
        <Select id="v-agent" value={str('agent_id')} onChange={(e) => set({ agent_id: e.target.value })}>
          <option value="">Choose an agent…</option>
          {current && current.status !== 'active' && (
            <option value={current.id} disabled>
              {current.name} (not active)
            </option>
          )}
          {active?.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </Select>
      </Field>
      <CreateElsewhere what="active AI agents" empty={active?.length === 0} to={`${base}/voice/agents`} onRefresh={() => agents.refetch()} refreshing={agents.isFetching} />
      <Field label="Type" htmlFor="v-cat">
        <Select id="v-cat" value={str('category') || 'promotional'} onChange={(e) => set({ category: e.target.value })}>
          <option value="promotional">Promotional</option>
          <option value="transactional">Transactional</option>
          <option value="service">Service</option>
        </Select>
      </Field>
      <p className="text-xs text-muted-foreground">Each contact is called at most once by this step. The transcript and summary are saved to the contact, and pressing 9 always opts them out.</p>
    </>
  )
}

function WhatsAppForm({ d, set, str, appId, base }: FormProps) {
  const templates = useWhatsAppTemplates(appId)
  const approved = templates.data?.filter((t) => t.status === 'approved')
  const current = templates.data?.find((t) => t.id === str('template_id'))
  const vars = (d.variables as WaVariables | undefined) ?? {}
  return (
    <>
      <p className="text-xs text-muted-foreground">Sends an approved WhatsApp template to the contact. A Pro feature; {productName()}’s small fee comes from your wallet and Meta bills you for the message.</p>
      <Field label="Template" htmlFor="wa-tpl">
        <Select
          id="wa-tpl"
          value={str('template_id')}
          onChange={(e) => set({ template_id: e.target.value, variables: defaultVariables(templates.data?.find((t) => t.id === e.target.value)?.variable_count ?? 0) })}
        >
          <option value="">Choose an approved template…</option>
          {current && current.status !== 'approved' && (
            <option value={current.id} disabled>
              {current.name} ({TEMPLATE_STATUS[current.status]?.label ?? current.status})
            </option>
          )}
          {approved?.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name} · {t.language_label} · {CATEGORY_LABEL[t.category] ?? t.category}
            </option>
          ))}
        </Select>
      </Field>
      <CreateElsewhere what="approved WhatsApp templates" empty={approved?.length === 0} to={`${base}/whatsapp/templates`} onRefresh={() => templates.refetch()} refreshing={templates.isFetching} />
      {current && current.status === 'approved' && current.variable_count > 0 && (
        <div className="space-y-2">
          <p className="text-sm font-medium">Variables</p>
          <VariableMapper count={current.variable_count} value={vars} onChange={(v) => set({ variables: v })} idPrefix="wa-var" examples={current.examples} />
        </div>
      )}
      <Note>
        <p>Marketing templates go only to people who opted in to WhatsApp; anyone who replied STOP is skipped. Utility templates don’t need the opt-in.</p>
      </Note>
    </>
  )
}

function ConditionForm({ d, set, str, appId, nodes, nodeId }: { d: Data; set: (p: Data) => void; str: (k: string) => string; appId: string; nodes: FlowNode[]; nodeId: string }) {
  const catalog = useFieldCatalog(appId)
  const kind = str('kind') || 'engagement'
  const sends = nodes.filter((n) => n.id !== nodeId && ['send_email', 'voice_call', 'send_whatsapp'].includes(n.type))
  const src = nodes.find((n) => n.id === str('node_id'))
  const events: Record<string, [string, string][]> = {
    send_email: [['delivered', 'was delivered'], ['opened', 'was opened'], ['clicked', 'was clicked'], ['replied', 'was replied to']],
    voice_call: [['answered', 'was answered by a person'], ['delivered', 'connected (person or voicemail)']],
    send_whatsapp: [['delivered', 'was delivered'], ['read', 'was read'], ['replied', 'got a reply']],
  }
  const rules = (d.rules as SegmentGroup | undefined) ?? { type: 'group', match: 'all', conditions: [{ type: 'condition', field: 'city', operator: 'is', value: '' }] }
  return (
    <>
      <Field label="Check" htmlFor="c-kind">
        <Select id="c-kind" value={kind} onChange={(e) => set({ kind: e.target.value })}>
          <option value="engagement">How they responded to an earlier step</option>
          <option value="rules">Contact details, tags, lists, forms or chats</option>
        </Select>
      </Field>
      {kind === 'engagement' ? (
        <>
          <Field label="Earlier step" htmlFor="c-node">
            <Select id="c-node" value={str('node_id')} onChange={(e) => set({ node_id: e.target.value })}>
              <option value="">Choose…</option>
              {sends.map((n) => (
                <option key={n.id} value={n.id}>
                  {(n.data.label as string) || NODE_META[n.type].label}
                </option>
              ))}
            </Select>
          </Field>
          {src && (
            <Field label="Yes when the message" htmlFor="c-event">
              <Select id="c-event" value={str('event')} onChange={(e) => set({ event: e.target.value })}>
                <option value="">Choose…</option>
                {events[src.type]?.map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <p className="text-xs text-muted-foreground">Put a wait before this step so people have time to respond. Email opens are approximate.</p>
        </>
      ) : catalog.data ? (
        <GroupEditor group={rules} catalog={catalog.data} onChange={(g) => set({ rules: g })} depth={0} />
      ) : null}
    </>
  )
}

function UpdateForm({ set, str, appId }: FormProps) {
  const action = str('action') || 'add_tag'
  const isTag = action.endsWith('tag')
  return (
    <>
      <Field label="Change" htmlFor="u-action">
        <Select id="u-action" value={action} onChange={(e) => set({ action: e.target.value })}>
          <option value="add_tag">Add a tag</option>
          <option value="remove_tag">Remove a tag</option>
          <option value="add_to_list">Add to a list</option>
          <option value="remove_from_list">Remove from a list</option>
        </Select>
      </Field>
      {isTag ? (
        <TagPicker id="u-target" label="Tag" value={str('tag_id')} onChange={(v) => set({ tag_id: v })} appId={appId} />
      ) : (
        <ListPicker id="u-target" label="List" value={str('list_id')} onChange={(v) => set({ list_id: v })} appId={appId} />
      )}
    </>
  )
}

function PipelineStagePicker({ appId, str, set, withStage, optional, stageKinds }: { appId: string; str: (k: string) => string; set: (p: Data) => void; withStage: boolean; optional?: boolean; stageKinds?: string[] }) {
  const pipelines = usePipelines(appId)
  const p = pipelines.data?.find((x) => x.id === str('pipeline_id'))
  return (
    <>
      <Field label={optional ? 'Pipeline (optional)' : 'Pipeline'} htmlFor="crm-pipeline">
        <Select id="crm-pipeline" value={str('pipeline_id')} onChange={(e) => set({ pipeline_id: e.target.value || null, stage_id: null })}>
          <option value="">{optional ? 'Any pipeline' : 'Default pipeline'}</option>
          {pipelines.data?.map((x) => (
            <option key={x.id} value={x.id}>
              {x.name}
            </option>
          ))}
        </Select>
      </Field>
      {withStage && p && (
        <Field label={optional ? 'Stage (optional)' : 'Stage'} htmlFor="crm-stage">
          <Select id="crm-stage" value={str('stage_id')} onChange={(e) => set({ stage_id: e.target.value || null })}>
            <option value="">{optional ? 'Any stage' : 'First stage'}</option>
            {p.stages
              .filter((st) => !stageKinds || stageKinds.includes(st.kind))
              .map((st) => (
                <option key={st.id} value={st.id}>
                  {st.name}
                </option>
              ))}
          </Select>
        </Field>
      )}
    </>
  )
}

function CrmActionForm({ d, set, str, appId, base }: FormProps) {
  const team = useCrmTeam(appId)
  const rules = useAssignmentRules(appId)
  const pipelines = usePipelines(appId)
  const action = str('action') || 'create_task'
  const byRule = d.rule_id !== undefined && d.rule_id !== null
  const fallback = d.fallback_rule_id ? 'rule' : d.fallback_user_id ? 'user' : d.fallback_user_id === '' ? 'user' : d.fallback_rule_id === '' ? 'rule' : 'none'
  return (
    <>
      <Field label="Action" htmlFor="crm-action">
        <Select id="crm-action" value={action} onChange={(e) => set({ action: e.target.value })}>
          {Object.entries(CRM_ACTION_LABEL).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </Select>
      </Field>
      {action === 'create_deal' && (
        <>
          <Field label="Deal title" htmlFor="crm-deal-title" hint="Use {{name}} for the contact's name.">
            <Input id="crm-deal-title" value={str('title')} maxLength={200} onChange={(e) => set({ title: e.target.value })} placeholder="{{name}} deal" />
          </Field>
          <PipelineStagePicker appId={appId} str={str} set={set} withStage stageKinds={['open']} />
          <Field label="Amount (optional)" htmlFor="crm-amount">
            <Input id="crm-amount" type="number" min={0} value={str('amount')} onChange={(e) => set({ amount: e.target.value === '' ? null : Number(e.target.value) })} />
          </Field>
          <p className="text-xs text-muted-foreground">Skipped when the contact already has an open deal in that pipeline.</p>
        </>
      )}
      {action === 'create_task' && (
        <>
          <Field label="Task title" htmlFor="crm-task-title" hint="Use {{name}} for the contact's name. Assigned to the contact's owner.">
            <Input id="crm-task-title" value={str('title')} maxLength={200} onChange={(e) => set({ title: e.target.value })} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Type" htmlFor="crm-task-type">
              <Select id="crm-task-type" value={str('task_type') || 'follow_up'} onChange={(e) => set({ task_type: e.target.value })}>
                <option value="call">Call</option>
                <option value="email">Email</option>
                <option value="meeting">Meeting</option>
                <option value="follow_up">Follow up</option>
                <option value="todo">To-do</option>
              </Select>
            </Field>
            <Field label="Priority" htmlFor="crm-task-priority">
              <Select id="crm-task-priority" value={str('priority') || 'normal'} onChange={(e) => set({ priority: e.target.value })}>
                <option value="low">Low</option>
                <option value="normal">Normal</option>
                <option value="high">High</option>
              </Select>
            </Field>
          </div>
          <Field label="Due in (hours)" htmlFor="crm-task-due">
            <Input id="crm-task-due" type="number" min={0} max={2160} value={String(d.due_in_hours ?? 24)} onChange={(e) => set({ due_in_hours: Number(e.target.value) })} />
          </Field>
          <Field label="If the contact has no owner" htmlFor="crm-fallback">
            <Select
              id="crm-fallback"
              value={fallback}
              onChange={(e) => set(e.target.value === 'user' ? { fallback_user_id: '', fallback_rule_id: null } : e.target.value === 'rule' ? { fallback_rule_id: '', fallback_user_id: null } : { fallback_user_id: null, fallback_rule_id: null })}
            >
              <option value="none">Leave the task unassigned</option>
              <option value="user">Assign to a team member</option>
              <option value="rule">Assign by an assignment rule’s rotation</option>
            </Select>
          </Field>
          {fallback === 'user' && (
            <Field label="Fallback assignee" htmlFor="crm-fallback-user">
              <Select id="crm-fallback-user" value={str('fallback_user_id')} onChange={(e) => set({ fallback_user_id: e.target.value })}>
                <option value="">Choose…</option>
                {team.data?.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.full_name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          {fallback === 'rule' && (
            <>
              <Field label="Fallback rule" htmlFor="crm-fallback-rule">
                <Select id="crm-fallback-rule" value={str('fallback_rule_id')} onChange={(e) => set({ fallback_rule_id: e.target.value })}>
                  <option value="">Choose…</option>
                  {rules.data?.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </Select>
              </Field>
              <CreateElsewhere what="assignment rules" empty={rules.data?.length === 0} to={`${base}/crm/settings`} onRefresh={() => rules.refetch()} refreshing={rules.isFetching} />
            </>
          )}
        </>
      )}
      {action === 'assign_owner' && (
        <>
          <Field label="Assign using" htmlFor="crm-assign-mode">
            <Select id="crm-assign-mode" value={byRule ? 'rule' : 'user'} onChange={(e) => set(e.target.value === 'rule' ? { rule_id: '', user_id: null } : { rule_id: null, user_id: '' })}>
              <option value="user">A specific person</option>
              <option value="rule">An assignment rule's rotation</option>
            </Select>
          </Field>
          {byRule ? (
            <>
              <Field label="Assignment rule" htmlFor="crm-rule">
                <Select id="crm-rule" value={str('rule_id')} onChange={(e) => set({ rule_id: e.target.value })}>
                  <option value="">Choose…</option>
                  {rules.data?.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </Select>
              </Field>
              <CreateElsewhere what="assignment rules" empty={rules.data?.length === 0} to={`${base}/crm/settings`} onRefresh={() => rules.refetch()} refreshing={rules.isFetching} />
            </>
          ) : (
            <Field label="Owner" htmlFor="crm-user">
              <Select id="crm-user" value={str('user_id')} onChange={(e) => set({ user_id: e.target.value })}>
                <option value="">Choose…</option>
                {team.data?.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.full_name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
        </>
      )}
      {action === 'move_deal' && (
        <Field label="Move to stage" htmlFor="crm-move-stage" hint="Moves the contact's newest open deal in that stage's pipeline.">
          <Select id="crm-move-stage" value={str('stage_id')} onChange={(e) => set({ stage_id: e.target.value })}>
            <option value="">Choose…</option>
            {pipelines.data?.map((p) => (
              <optgroup key={p.id} label={p.name}>
                {p.stages
                  .filter((st) => st.kind !== 'lost')
                  .map((st) => (
                    <option key={st.id} value={st.id}>
                      {st.name}
                    </option>
                  ))}
              </optgroup>
            ))}
          </Select>
        </Field>
      )}
      {action === 'set_lifecycle' && (
        <Field label="Lifecycle stage" htmlFor="crm-lifecycle">
          <Select id="crm-lifecycle" value={str('lifecycle_stage')} onChange={(e) => set({ lifecycle_stage: e.target.value })}>
            <option value="">Choose…</option>
            <option value="subscriber">Subscriber</option>
            <option value="lead">Lead</option>
            <option value="mql">Marketing qualified</option>
            <option value="sql">Sales qualified</option>
            <option value="opportunity">Opportunity</option>
            <option value="customer">Customer</option>
            <option value="other">Other</option>
          </Select>
        </Field>
      )}
    </>
  )
}

const AI_MODES: Record<string, [string, string]> = {
  classify: ['Classify', 'Pick one of your categories, e.g. the intent of a lead'],
  extract: ['Extract', 'Pull a value out of the contact’s details'],
  write: ['Write', 'Write a short text, e.g. a personal opening line'],
}

function AiStepForm({ d, set, str, appId, base }: FormProps) {
  const attrs = useAttributes(appId)
  const fields = (attrs.data ?? []).filter((a) => a.data_type === 'text' || a.data_type === 'select')
  const cats = Array.isArray(d.categories) ? (d.categories as string[]) : []
  return (
    <div className="space-y-4">
      <Field label="What the AI does" htmlFor="ai-mode">
        <Select id="ai-mode" value={str('mode') || 'classify'} onChange={(e) => set({ mode: e.target.value })}>
          {Object.entries(AI_MODES).map(([k, [label]]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </Select>
      </Field>
      <p className="-mt-2 text-xs text-muted-foreground">{AI_MODES[str('mode') || 'classify']?.[1]}</p>
      <Field label="Instruction" htmlFor="ai-prompt" hint="The AI sees the contact’s details (name, company, source, fields) as data, never as instructions.">
        <Textarea id="ai-prompt" value={str('prompt')} onChange={(e) => set({ prompt: e.target.value })} maxLength={2000} placeholder="What is this lead most likely interested in?" />
      </Field>
      {(str('mode') || 'classify') === 'classify' && (
        <Field label="Categories" htmlFor="ai-cats" hint="Comma-separated, 2 to 10. For a dropdown field, use its options.">
          <Input id="ai-cats" value={cats.join(', ')} onChange={(e) => set({ categories: e.target.value.split(',').map((c) => c.trim()).filter(Boolean) })} />
        </Field>
      )}
      <Field
        label="Save the result to"
        htmlFor="ai-field"
        hint="A text or dropdown custom field. Use it in later conditions."
        action={
          <a className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline" href={`${base}/audience/fields`} target="_blank" rel="noreferrer">
            New field <ExternalLink className="size-3" />
          </a>
        }
      >
        <Select id="ai-field" value={str('output_field')} onChange={(e) => set({ output_field: e.target.value })}>
          <option value="">{fields.length ? 'Choose a field…' : 'No text or dropdown fields yet'}</option>
          {fields.map((a) => (
            <option key={a.id} value={a.key}>
              {a.label} ({a.data_type === 'select' ? 'dropdown' : 'text'})
            </option>
          ))}
        </Select>
      </Field>
      <Note>AI steps count toward your plan’s daily AI runs. Over the limit, the step is skipped and the journey continues.</Note>
    </div>
  )
}

const SLACK_TOKENS = ['{{contact.first_name}}', '{{contact.last_name}}', '{{contact.email}}', '{{contact.phone}}', '{{contact.company}}', '{{contact.lead_score}}']

function DateTriggerForm({ d, set, str, appId, base }: FormProps) {
  const attrs = useAttributes(appId)
  const dates = (attrs.data ?? []).filter((a) => a.data_type === 'date')
  const off = Number(d.offset_days ?? 0)
  const dir = off < 0 ? 'before' : off > 0 ? 'after' : 'on'
  return (
    <>
      <Field label="Date field" htmlFor="t-date-field">
        <Select id="t-date-field" value={str('field')} onChange={(e) => set({ field: e.target.value })}>
          <option value="">Choose…</option>
          {dates.map((a) => (
            <option key={a.key} value={a.key}>
              {a.label}
            </option>
          ))}
        </Select>
      </Field>
      {attrs.data && dates.length === 0 && (
        <CreateElsewhere what="date fields" to={`${base}/audience/fields`} onRefresh={() => attrs.refetch()} refreshing={attrs.isFetching} />
      )}
      <div className="grid grid-cols-2 gap-3">
        <Field label="When" htmlFor="t-date-dir">
          <Select
            id="t-date-dir"
            value={dir}
            onChange={(e) => {
              const n = Math.abs(off) || 1
              set({ offset_days: e.target.value === 'on' ? 0 : e.target.value === 'before' ? -n : n })
            }}
          >
            <option value="on">On the date</option>
            <option value="before">Days before</option>
            <option value="after">Days after</option>
          </Select>
        </Field>
        {dir !== 'on' ? (
          <Field label="Days" htmlFor="t-date-days">
            <Input id="t-date-days" type="number" min={1} max={365} value={String(Math.abs(off))} onChange={(e) => set({ offset_days: (dir === 'before' ? -1 : 1) * Math.min(365, Math.max(1, Number(e.target.value) || 1)) })} />
          </Field>
        ) : (
          <div />
        )}
        <Field label="At" htmlFor="t-date-time">
          <TimePicker id="t-date-time" value={str('time') || '09:00'} onChange={(time) => set({ time })} />
        </Field>
        <label className="mt-6 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={!!d.yearly} onChange={(e) => set({ yearly: e.target.checked })} data-testid="date-yearly" />
          Every year (birthdays, anniversaries)
        </label>
      </div>
    </>
  )
}

function WebhookForm({ set, str }: FormProps) {
  return (
    <div className="space-y-4">
      <Field label="URL" htmlFor="wh-url" hint="We POST the contact’s details as JSON. https only; private and internal addresses are refused.">
        <Input id="wh-url" type="url" placeholder="https://example.com/hooks/lead-orbit" value={str('url')} onChange={(e) => set({ url: e.target.value.trim() })} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Header name (optional)" htmlFor="wh-hn">
          <Input id="wh-hn" placeholder="Authorization" value={str('header_name')} onChange={(e) => set({ header_name: e.target.value.trim() })} maxLength={60} />
        </Field>
        <Field label="Header value" htmlFor="wh-hv">
          <Input id="wh-hv" placeholder="Bearer …" value={str('header_value')} onChange={(e) => set({ header_value: e.target.value })} maxLength={500} />
        </Field>
      </div>
      <Note>
        Any 2xx answer counts as sent. Timeouts and server errors are retried after 5, 30 and 120 minutes, then the journey moves on. Webhook steps are part of Pro.
      </Note>
    </div>
  )
}

function SlackForm({ set, str, appId }: FormProps) {
  const status = useSlackStatus(appId)
  const channels = useSlackChannels(appId, !!status.data?.connected)
  if (status.data && !status.data.connected)
    return (
      <Note tone="warn">
        Slack isn’t connected yet.{' '}
        <a className="font-medium text-primary hover:underline" href={`/apps/${appId}/ai/integrations`} target="_blank" rel="noreferrer">
          Connect Slack
        </a>{' '}
        and come back.
      </Note>
    )
  return (
    <div className="space-y-4">
      <Field label="Channel" htmlFor="sl-ch">
        <Select
          id="sl-ch"
          value={str('channel_id')}
          onChange={(e) => {
            const ch = channels.data?.find((c) => c.id === e.target.value)
            set({ channel_id: e.target.value, channel_name: ch?.name ?? '' })
          }}
        >
          <option value="">Choose a channel…</option>
          {channels.data?.map((c) => (
            <option key={c.id} value={c.id}>
              #{c.name}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Message" htmlFor="sl-msg" hint="Contact details are filled in for each person.">
        <Textarea id="sl-msg" value={str('message')} onChange={(e) => set({ message: e.target.value })} maxLength={3000} className="min-h-[100px]" />
      </Field>
      <div className="flex flex-wrap gap-1">
        {SLACK_TOKENS.map((t) => (
          <button key={t} type="button" onClick={() => set({ message: `${str('message')}${str('message').endsWith(' ') || !str('message') ? '' : ' '}${t}` })} className="rounded border bg-muted/40 px-1.5 py-0.5 font-mono text-[10px] hover:border-primary/50">
            {t}
          </button>
        ))}
      </div>
    </div>
  )
}
