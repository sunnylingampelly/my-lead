/** WhatsApp > Journeys: automated WhatsApp messages built from simple blocks stacked top to bottom ("Start when…",
 *  "Send a WhatsApp message", "Wait", "Did they…?" with Yes / No columns, "Update the contact", "Tell my team").
 *  A journey is an ordinary automation workflow (same engine, runs and stats) whose graph carries
 *  `journey: "whatsapp"`; positions are laid out automatically so it also opens in the Automation canvas. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  FlaskConical,
  GitBranch,
  Handshake,
  Pause,
  Play,
  Plus,
  Sparkles,
  Trash2,
  UserCog,
  Users,
  Zap,
} from 'lucide-react'
import { WhatsAppIcon } from '@/components/icons/WhatsAppIcon'
import { errorMessage } from '@/api/client'
import {
  automationApi,
  type FlowEdge,
  type FlowNode,
  type NodeType,
  type Workflow,
  type WorkflowGraph,
  type WorkflowIssue,
  wqk as aqk,
} from '@/api/automation'
import { useWhatsAppStatus, useWhatsAppTemplates } from '@/api/whatsapp'
import { EmptyState, ErrorState, FullPageSpinner, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn, timeAgo } from '@/lib/utils'
import type { WaVariables } from '@/types/whatsapp'
import { TestDialog } from '../automation/BuilderDialogs'
import { StepFields } from '../automation/Inspector'
import { DEFAULT_DATA, newId, TRIGGER_LABEL } from '../automation/meta'
import { HeaderMediaBox, NotConnected, WaBubble, WaWallpaper, WhatsAppOff } from './components'
import { fillBody, previewValues } from './format'

// ------------------------------------------------------------------ the block tree

type Data = Record<string, unknown>
interface Block {
  id: string
  type: NodeType
  data: Data
  /** Branch blocks (condition: yes / no; A/B split: a / b). */
  branches?: { key: string; label: string; blocks: Block[] }[]
}
interface Tree {
  trigger: { id: string; data: Data }
  blocks: Block[]
}

const BRANCHING: Partial<Record<NodeType, [string, string][]>> = {
  condition: [
    ['yes', 'Yes'],
    ['no', 'No'],
  ],
  split: [
    ['a', 'Path A'],
    ['b', 'Path B'],
  ],
}

/** Graph → blocks: follow the edges from the trigger. Branching steps end their column; each branch is a column. */
function toTree(g: WorkflowGraph | undefined): Tree {
  const nodes = new Map((g?.nodes ?? []).map((n) => [n.id, n]))
  const out = new Map<string, Map<string | null, string>>()
  for (const e of g?.edges ?? []) {
    if (!out.has(e.source)) out.set(e.source, new Map())
    out.get(e.source)!.set(e.sourceHandle ?? null, e.target)
  }
  const next = (id: string, handle: string | null = null) => {
    const o = out.get(id)
    if (!o) return undefined
    return handle === null ? (o.get(null) ?? [...o.values()][0]) : o.get(handle)
  }
  const seen = new Set<string>()
  const walk = (start: string | undefined): Block[] => {
    const blocks: Block[] = []
    let id = start
    while (id && nodes.has(id) && !seen.has(id)) {
      seen.add(id)
      const n = nodes.get(id)!
      if (n.type === 'end') break
      const handles = BRANCHING[n.type]
      if (handles) {
        blocks.push({ id: n.id, type: n.type, data: n.data, branches: handles.map(([k, label]) => ({ key: k, label, blocks: walk(next(n.id, k)) })) })
        break
      }
      blocks.push({ id: n.id, type: n.type, data: n.data })
      id = next(n.id)
    }
    return blocks
  }
  const trig = (g?.nodes ?? []).find((n) => n.type === 'trigger')
  if (!trig) return { trigger: { id: 'trigger', data: { ...DEFAULT_DATA.trigger } }, blocks: [] }
  seen.add(trig.id)
  return { trigger: { id: trig.id, data: trig.data }, blocks: walk(next(trig.id)) }
}

const COL = 320
const ROW = 150

/** Blocks → graph, with positions laid out top to bottom (branches side by side) for the Automation canvas. */
function toGraph(t: Tree): WorkflowGraph {
  const nodes: FlowNode[] = []
  const edges: FlowEdge[] = []
  const width = (bs: Block[]): number => Math.max(1, ...bs.map((b) => (b.branches ? b.branches.reduce((s, br) => s + width(br.blocks), 0) : 1)))
  const place = (bs: Block[], from: string, handle: string | null, x: number, y: number) => {
    let prev = from
    let h = handle
    let row = y
    for (const b of bs) {
      nodes.push({ id: b.id, type: b.type, position: { x, y: row }, data: b.data })
      edges.push({ id: `${prev}-${b.id}-${h ?? ''}`, source: prev, target: b.id, ...(h ? { sourceHandle: h } : {}) })
      if (b.branches) {
        const total = b.branches.reduce((s, br) => s + width(br.blocks), 0)
        let left = x - ((total - 1) * COL) / 2
        for (const br of b.branches) {
          const w = width(br.blocks)
          place(br.blocks, b.id, br.key, left + ((w - 1) * COL) / 2, row + ROW)
          left += w * COL
        }
        return
      }
      prev = b.id
      h = null
      row += ROW
    }
  }
  nodes.push({ id: t.trigger.id, type: 'trigger', position: { x: 0, y: 0 }, data: t.trigger.data })
  place(t.blocks, t.trigger.id, null, 0, ROW)
  return { journey: 'whatsapp', nodes, edges }
}

/** Every Send WhatsApp block before `id` on its path (for "Did they…?"). */
function sendsBefore(t: Tree, id: string): Block[] {
  const found: Block[] = []
  const search = (bs: Block[], acc: Block[]): boolean => {
    const path = [...acc]
    for (const b of bs) {
      if (b.id === id) {
        found.push(...path.filter((x) => x.type === 'send_whatsapp'))
        return true
      }
      path.push(b)
      for (const br of b.branches ?? []) if (search(br.blocks, path)) return true
    }
    return false
  }
  search(t.blocks, [])
  return found
}

function mapBlocks(bs: Block[], f: (b: Block) => Block | null): Block[] {
  const out: Block[] = []
  for (const b of bs) {
    const r = f(b)
    if (!r) continue
    out.push(r.branches ? { ...r, branches: r.branches.map((br) => ({ ...br, blocks: mapBlocks(br.blocks, f) })) } : r)
  }
  return out
}

/** Insert `block` at `index` in the column identified by `path` ("" = main; "<blockId>:<branchKey>" = a branch). */
function insertAt(t: Tree, column: string, index: number, block: Block): Tree {
  if (!column) {
    const blocks = [...t.blocks]
    if (blocks.slice(index).length && block.branches) return t // a branch must be the last step of its column
    blocks.splice(index, 0, block)
    return { ...t, blocks }
  }
  const [bid, key] = column.split(':')
  return {
    ...t,
    blocks: mapBlocks(t.blocks, (b) =>
      b.id === bid
        ? {
            ...b,
            branches: b.branches!.map((br) => {
              if (br.key !== key) return br
              const blocks = [...br.blocks]
              if (blocks.slice(index).length && block.branches) return br
              blocks.splice(index, 0, block)
              return { ...br, blocks }
            }),
          }
        : b,
    ),
  }
}

function moveIn(bs: Block[], id: string, dir: -1 | 1): Block[] {
  const i = bs.findIndex((b) => b.id === id)
  if (i >= 0) {
    const j = i + dir
    if (j < 0 || j >= bs.length || bs[i]!.branches || bs[j]!.branches) return bs
    const copy = [...bs]
    ;[copy[i], copy[j]] = [copy[j]!, copy[i]!]
    return copy
  }
  return bs.map((b) => (b.branches ? { ...b, branches: b.branches.map((br) => ({ ...br, blocks: moveIn(br.blocks, id, dir) })) } : b))
}

// ------------------------------------------------------------------ block catalogue

interface Kind {
  type: NodeType
  title: string
  hint: string
  icon: React.ComponentType<{ className?: string }>
  accent: string
  chip: string
}

const KINDS: Kind[] = [
  { type: 'send_whatsapp', title: 'Send a WhatsApp message', hint: 'An approved template, filled in for each person', icon: WhatsAppIcon, accent: 'border-l-[#25D366]', chip: 'bg-[#d9fdd3] dark:bg-[#0a332c]' },
  { type: 'wait', title: 'Wait', hint: 'Give them time before the next step', icon: Clock, accent: 'border-l-slate-400', chip: 'bg-slate-100 text-slate-700 dark:bg-slate-500/20 dark:text-slate-300' },
  { type: 'condition', title: 'Did they…?', hint: 'Go one way if they got, read or replied to a message, another if not', icon: GitBranch, accent: 'border-l-orange-400', chip: 'bg-orange-100 text-orange-700 dark:bg-orange-500/15 dark:text-orange-300' },
  { type: 'update_contact', title: 'Update the contact', hint: 'Add or remove a tag, add to a list', icon: UserCog, accent: 'border-l-cyan-500', chip: 'bg-cyan-100 text-cyan-700 dark:bg-cyan-500/15 dark:text-cyan-300' },
  { type: 'crm_action', title: 'Tell my team', hint: 'Create a follow-up task, assign an owner or move a deal', icon: Handshake, accent: 'border-l-indigo-500', chip: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300' },
]
const KIND = Object.fromEntries(KINDS.map((k) => [k.type, k])) as Partial<Record<NodeType, Kind>>
const OTHER: Kind = { type: 'end', title: 'Other step', hint: 'Edit this step in Automation', icon: Sparkles, accent: 'border-l-zinc-400', chip: 'bg-zinc-100 text-zinc-700 dark:bg-zinc-500/20 dark:text-zinc-300' }

/** The common ways to start, shown as cards above the full trigger list. */
const QUICK_STARTS: [string, string][] = [
  ['contact_created', 'Someone new is added'],
  ['form_submitted', 'A form is submitted'],
  ['lead_received', 'A lead arrives from a lead source'],
  ['whatsapp_received', 'They message you on WhatsApp'],
  ['tag_added', 'A tag is added'],
  ['added_to_list', 'Added to a list'],
  ['booking_created', 'Appointment is booked'],
  ['deal_stage_changed', 'Deal changes stage'],
]

const EVENTS: [string, string][] = [
  ['replied', 'replied'],
  ['read', 'read it'],
  ['delivered', 'got it (delivered)'],
]
/** "Did they …?" wording for the block summary. */
const ASK: Record<string, string> = { replied: 'reply', read: 'read it', delivered: 'get it' }

function newBlock(type: NodeType, t?: Tree, column?: string, index?: number): Block {
  const id = newId(type)
  const data: Data = { ...DEFAULT_DATA[type] }
  if (type === 'condition') {
    data.kind = 'engagement'
    data.event = 'replied'
    // Default to the nearest Send WhatsApp before this spot.
    if (t) {
      const probe: Block = { id: '__probe__', type: 'end', data: {} }
      const sends = sendsBefore(insertAt(t, column ?? '', index ?? t.blocks.length, probe), '__probe__')
      if (sends.length) data.node_id = sends[sends.length - 1]!.id
    }
    return { id, type, data, branches: BRANCHING.condition!.map(([k, label]) => ({ key: k, label, blocks: [] })) }
  }
  return { id, type, data }
}

// ------------------------------------------------------------------ starters

type Starter = { key: string; title: string; description: string; build: () => Tree }

const STARTERS: Starter[] = [
  {
    key: 'welcome',
    title: 'Welcome new leads',
    description: 'Say hello on WhatsApp, wait a day, and send a reminder to anyone who hasn’t replied.',
    build: () => {
      const send = newBlock('send_whatsapp')
      const cond = newBlock('condition')
      cond.data.node_id = send.id
      cond.branches![1]!.blocks = [newBlock('send_whatsapp')]
      return { trigger: { id: 'trigger', data: { kind: 'contact_created' } }, blocks: [send, { ...newBlock('wait'), data: { amount: 1, unit: 'days' } }, cond] }
    },
  },
  {
    key: 'reply',
    title: 'Answer WhatsApp messages',
    description: 'When someone writes to you, send an instant reply and create a follow-up task for your team.',
    build: () => ({ trigger: { id: 'trigger', data: { kind: 'whatsapp_received' } }, blocks: [newBlock('send_whatsapp'), newBlock('crm_action')] }),
  },
  {
    key: 'booking',
    title: 'Appointment confirmation',
    description: 'When someone books, confirm the appointment on WhatsApp.',
    build: () => ({ trigger: { id: 'trigger', data: { kind: 'booking_created' } }, blocks: [newBlock('send_whatsapp')] }),
  },
  { key: 'blank', title: 'Start from scratch', description: 'An empty journey: choose how it starts and add blocks.', build: () => ({ trigger: { id: 'trigger', data: { kind: 'contact_created' } }, blocks: [] }) },
]

// ------------------------------------------------------------------ list page

const STATUS: Record<string, { label: string; variant: 'success' | 'secondary' | 'warning' | 'outline' }> = {
  active: { label: 'Live', variant: 'success' },
  draft: { label: 'Draft', variant: 'secondary' },
  paused: { label: 'Paused', variant: 'warning' },
  archived: { label: 'Archived', variant: 'outline' },
}

export function WhatsAppJourneysPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const enabled = !!app?.whatsapp_enabled
  const [creating, setCreating] = useState(false)
  const list = useQuery({
    queryKey: [...aqk.all(appId), 'journeys'],
    queryFn: () => automationApi(appId).list({ page: 1, page_size: 100 }),
    enabled: enabled && can('automation.read'),
  })
  if (!enabled) return <WhatsAppOff />
  const journeys = (list.data?.items ?? []).filter((w) => w.journey === 'whatsapp')
  const crumbs = [{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'WhatsApp', to: `/apps/${appId}/whatsapp` }, { label: 'Journeys' }]
  return (
    <div>
      <PageHeader
        title="WhatsApp journeys"
        description="Automatic WhatsApp messages that go out when something happens, built from simple blocks."
        breadcrumbs={crumbs}
        actions={
          can('automation.write') && (
            <Button onClick={() => setCreating(true)} data-testid="new-journey">
              <Plus /> New journey
            </Button>
          )
        }
      />
      {list.isLoading ? (
        <LoadingRows />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => list.refetch()} />
      ) : !journeys.length ? (
        <Card>
          <EmptyState
            icon={WhatsAppIcon}
            title="No journeys yet"
            description="Welcome new leads, answer messages instantly or confirm appointments, all on WhatsApp and without lifting a finger."
            action={
              can('automation.write') ? (
                <Button onClick={() => setCreating(true)}>
                  <Plus /> Create your first journey
                </Button>
              ) : undefined
            }
          />
        </Card>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {journeys.map((w) => {
            const s = STATUS[w.status] ?? STATUS.draft!
            const inProgress = (w.runs.waiting ?? 0) + (w.runs.running ?? 0)
            const done = (w.runs.completed ?? 0) + (w.runs.exited ?? 0)
            return (
              <Link key={w.id} to={`/apps/${appId}/whatsapp/journeys/${w.id}`} className="group" data-testid="journey-card">
                <Card className="h-full space-y-3 p-4 transition-shadow group-hover:shadow-pop">
                  <div className="flex items-start gap-3">
                    <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-[#d9fdd3] dark:bg-[#0a332c]">
                      <WhatsAppIcon className="size-5" />
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-semibold">{w.name}</p>
                      <p className="truncate text-xs text-muted-foreground">
                        <Zap className="mr-1 inline size-3" />
                        {TRIGGER_LABEL[w.trigger ?? ''] ?? 'Choose how it starts'}
                      </p>
                    </div>
                    <Badge variant={s.variant}>{s.label}</Badge>
                  </div>
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                    <span>{w.steps} block{w.steps === 1 ? '' : 's'}</span>
                    <span>
                      <Users className="mr-1 inline size-3" />
                      {inProgress} in progress · {done} finished
                    </span>
                    <span>Edited {timeAgo(w.updated_at)}</span>
                  </div>
                </Card>
              </Link>
            )
          })}
        </div>
      )}
      <NewJourneyDialog open={creating} onClose={() => setCreating(false)} />
    </div>
  )
}

function NewJourneyDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { app } = useWorkspace()
  const appId = app!.id
  const nav = useNavigate()
  const qc = useQueryClient()
  const [busy, setBusy] = useState<string | null>(null)
  const create = async (s: Starter) => {
    setBusy(s.key)
    try {
      const w = await automationApi(appId).create({ name: s.key === 'blank' ? 'New WhatsApp journey' : s.title, graph: toGraph(s.build()) })
      qc.invalidateQueries({ queryKey: aqk.all(appId) })
      nav(`/apps/${appId}/whatsapp/journeys/${w.id}`)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>New WhatsApp journey</DialogTitle>
          <DialogDescription>Start from a ready-made journey and adjust it, or build your own.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 sm:grid-cols-2">
          {STARTERS.map((s) => (
            <button
              key={s.key}
              type="button"
              disabled={!!busy}
              onClick={() => create(s)}
              className="flex flex-col items-start gap-1 rounded-xl border p-4 text-left transition-colors hover:border-[#25D366] hover:bg-[#d9fdd3]/40 disabled:opacity-60 dark:hover:bg-[#0a332c]/40"
              data-testid={`starter-${s.key}`}
            >
              <span className="flex items-center gap-2 font-semibold">
                {s.key === 'blank' ? <Plus className="size-4" /> : <WhatsAppIcon className="size-4" />} {s.title}
              </span>
              <span className="text-xs text-muted-foreground">{s.description}</span>
              {busy === s.key && <span className="text-xs text-[#008069]">Creating…</span>}
            </button>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}

// ------------------------------------------------------------------ editor

export function WhatsAppJourneyPage() {
  const { app } = useWorkspace()
  const { workflowId = '' } = useParams()
  const appId = app!.id
  const w = useQuery({ queryKey: aqk.one(appId, workflowId), queryFn: () => automationApi(appId).get(workflowId) })
  if (!app?.whatsapp_enabled) return <WhatsAppOff />
  if (w.isLoading) return <FullPageSpinner />
  if (w.isError || !w.data) return <ErrorState error={w.error} onRetry={() => w.refetch()} />
  return <JourneyEditor key={w.data.id} initial={w.data} />
}

function JourneyEditor({ initial }: { initial: Workflow }) {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const api = automationApi(appId)
  const qc = useQueryClient()
  const status = useWhatsAppStatus(appId, true)
  const [wf, setWf] = useState<Workflow>(initial)
  const [tree, setTree] = useState<Tree>(() => toTree(initial.graph))
  const [name, setName] = useState(initial.name)
  const [open, setOpen] = useState<string | null>(null)
  const [issues, setIssues] = useState<WorkflowIssue[]>([])
  const [saving, setSaving] = useState<'idle' | 'saving' | 'saved'>('idle')
  const [busy, setBusy] = useState(false)
  const [testing, setTesting] = useState(false)
  const readOnly = !can('automation.write') || wf.status === 'archived'
  const graph = useMemo(() => toGraph(tree), [tree])
  const first = useRef(true)

  const save = useCallback(async () => {
    setSaving('saving')
    try {
      const saved = await api.update(wf.id, { graph, name: name.trim() || 'WhatsApp journey' })
      setWf(saved)
      const v = await api.validate(wf.id)
      setIssues(v.issues)
      setSaving('saved')
      qc.invalidateQueries({ queryKey: aqk.all(appId) })
    } catch (e) {
      setSaving('idle')
      toast.error(errorMessage(e))
    }
  }, [api, wf.id, graph, name, qc, appId])

  // Autosave shortly after each change.
  useEffect(() => {
    if (readOnly) return
    if (first.current) {
      first.current = false
      api.validate(wf.id).then((v) => setIssues(v.issues)).catch(() => undefined)
      return
    }
    const t = setTimeout(save, 700)
    return () => clearTimeout(t)
  }, [graph, name]) // eslint-disable-line react-hooks/exhaustive-deps

  const issuesFor = (id: string) => issues.filter((i) => i.node_id === id).map((i) => i.message)
  const general = issues.filter((i) => !i.node_id || ![tree.trigger.id, ...flatIds(tree.blocks)].includes(i.node_id))

  const update = (id: string, data: Data) => {
    if (id === tree.trigger.id) setTree((t) => ({ ...t, trigger: { ...t.trigger, data } }))
    else setTree((t) => ({ ...t, blocks: mapBlocks(t.blocks, (b) => (b.id === id ? { ...b, data } : b)) }))
  }
  const remove = (id: string) => setTree((t) => ({ ...t, blocks: mapBlocks(t.blocks, (b) => (b.id === id ? null : b)) }))
  const move = (id: string, dir: -1 | 1) => setTree((t) => ({ ...t, blocks: moveIn(t.blocks, id, dir) }))
  const add = (column: string, index: number, type: NodeType) => {
    const b = newBlock(type, tree, column, index)
    setTree((t) => insertAt(t, column, index, b))
    setOpen(b.id)
  }

  async function lifecycle(action: 'publish' | 'pause' | 'resume') {
    setBusy(true)
    try {
      if (action === 'publish') await save()
      const r = action === 'publish' ? await api.publish(wf.id, true) : action === 'pause' ? await api.pause(wf.id) : await api.resume(wf.id)
      setWf(r)
      toast.success(action === 'pause' ? 'Journey paused' : 'Journey is live')
      qc.invalidateQueries({ queryKey: aqk.all(appId) })
    } catch (e) {
      const details = (e as { response?: { data?: { error?: { details?: WorkflowIssue[] } } } }).response?.data?.error?.details
      if (Array.isArray(details)) setIssues(details)
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const s = STATUS[wf.status] ?? STATUS.draft!
  const crumbs = [{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Journeys', to: `/apps/${appId}/whatsapp/journeys` }, { label: name }]
  const ctx: EditorCtx = { tree, open, setOpen, update, remove, move, add, issuesFor, readOnly, appId }

  return (
    <div>
      <PageHeader
        title={name.trim() || 'WhatsApp journey'}
        description={
          <span className="text-xs text-muted-foreground">
            <Badge variant={s.variant}>{s.label}</Badge>{' '}
            {saving === 'saving' ? 'Saving…' : saving === 'saved' ? 'All changes saved' : 'Changes save automatically'}
            {wf.status === 'active' && wf.has_unpublished_changes && ' · You have changes that aren’t live yet: press “Update live journey”.'}
          </span>
        }
        breadcrumbs={crumbs}
        actions={
          <>
            <Button variant="outline" onClick={() => setTesting(true)} data-testid="journey-test">
              <FlaskConical /> Test with a contact
            </Button>
            {!readOnly &&
              (wf.status === 'active' ? (
                <>
                  {wf.has_unpublished_changes && (
                    <Button onClick={() => lifecycle('publish')} loading={busy}>
                      <CheckCircle2 /> Update live journey
                    </Button>
                  )}
                  <Button variant="outline" onClick={() => lifecycle('pause')} loading={busy}>
                    <Pause /> Pause
                  </Button>
                </>
              ) : wf.status === 'paused' ? (
                <Button onClick={() => lifecycle(wf.has_unpublished_changes ? 'publish' : 'resume')} loading={busy}>
                  <Play /> Resume
                </Button>
              ) : (
                <Button onClick={() => lifecycle('publish')} loading={busy} className="bg-[#00a884] text-white hover:bg-[#008f72]" data-testid="journey-publish">
                  <Play /> Turn on
                </Button>
              ))}
          </>
        }
      />
      {status.data && !status.data.connected && (
        <Card className="mb-4">
          <NotConnected what="journeys" />
        </Card>
      )}
      {general.length > 0 && (
        <ul className="mb-4 space-y-1 rounded-lg border border-danger-border bg-danger-soft p-3 text-sm text-danger-strong">
          {general.map((i) => (
            <li key={i.message}>{i.message}</li>
          ))}
        </ul>
      )}
      <div className="mb-4 flex flex-wrap items-center gap-4 text-sm">
        <Link to={`/apps/${appId}/whatsapp/journeys`} className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-4" /> All journeys
        </Link>
        <label className="flex items-center gap-2">
          <span className="text-muted-foreground">Name</span>
          <input
            aria-label="Journey name"
            value={name}
            disabled={readOnly}
            maxLength={160}
            onChange={(e) => setName(e.target.value)}
            className="h-8 w-64 rounded-md border bg-background px-2 outline-none focus:ring-1 focus:ring-[#00a884]"
          />
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            className="size-4 accent-[#00a884]"
            checked={wf.allow_reentry}
            disabled={readOnly}
            onChange={async (e) => {
              try {
                setWf(await api.update(wf.id, { allow_reentry: e.target.checked }))
              } catch (err) {
                toast.error(errorMessage(err))
              }
            }}
          />
          Let people go through this journey again
        </label>
        <Link to={`/apps/${appId}/automation/${wf.id}`} className="text-xs text-muted-foreground hover:text-foreground hover:underline">
          Open in the Automation builder
        </Link>
      </div>
      <WaWallpaper className="overflow-x-auto rounded-2xl border px-4 py-8">
        <div className="mx-auto flex w-max min-w-full flex-col items-center">
          <TriggerBlock ctx={ctx} />
          <Column ctx={ctx} column="" blocks={tree.blocks} />
        </div>
      </WaWallpaper>
      {testing && (
        <TestDialog
          open
          onOpenChange={(o) => !o && setTesting(false)}
          workflow={wf}
          appId={appId}
          beforeRun={async () => {
            if (!readOnly) await save()
          }}
          onSelectStep={(id) => setOpen(id)}
        />
      )}
    </div>
  )
}

function waitText(n: number, unit: string): string {
  const one = { minutes: 'minute', hours: 'hour', days: 'day' }[unit] ?? unit
  return `Wait ${n} ${n === 1 ? one : `${one}s`}`
}

function flatIds(bs: Block[]): string[] {
  return bs.flatMap((b) => [b.id, ...(b.branches ?? []).flatMap((br) => flatIds(br.blocks))])
}

interface EditorCtx {
  tree: Tree
  open: string | null
  setOpen: (id: string | null) => void
  update: (id: string, data: Data) => void
  remove: (id: string) => void
  move: (id: string, dir: -1 | 1) => void
  add: (column: string, index: number, type: NodeType) => void
  issuesFor: (id: string) => string[]
  readOnly: boolean
  appId: string
}

const Line = ({ className }: { className?: string }) => <div className={cn('h-6 w-0.5 bg-[#8696a0]/50', className)} aria-hidden="true" />

function Column({ ctx, column, blocks }: { ctx: EditorCtx; column: string; blocks: Block[] }) {
  const last = blocks[blocks.length - 1]
  return (
    <div className="flex flex-col items-center">
      {blocks.map((b, i) => (
        <div key={b.id} className="flex flex-col items-center">
          <Line />
          <AddButton ctx={ctx} column={column} index={i} allowBranch={false} />
          <Line />
          {b.branches ? <BranchBlock ctx={ctx} b={b} /> : <StepBlock ctx={ctx} b={b} index={i} count={blocks.length} />}
        </div>
      ))}
      {!last?.branches && (
        <>
          <Line />
          <AddButton ctx={ctx} column={column} index={blocks.length} allowBranch />
          <Line className="h-4" />
          <span className="rounded-full bg-white px-3 py-1 text-[11px] text-[#667781] shadow-sm dark:bg-[#202c33] dark:text-[#8696a0]">Journey ends</span>
        </>
      )}
    </div>
  )
}

function AddButton({ ctx, column, index, allowBranch }: { ctx: EditorCtx; column: string; index: number; allowBranch: boolean }) {
  const [menu, setMenu] = useState(false)
  if (ctx.readOnly) return null
  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setMenu((m) => !m)}
        aria-label="Add a block here"
        title="Add a block here"
        className="flex size-8 items-center justify-center rounded-full border-2 border-dashed border-[#8696a0] bg-white text-[#54656f] transition-colors hover:border-[#00a884] hover:text-[#00a884] dark:bg-[#202c33] dark:text-[#aebac1]"
        data-testid="journey-add"
      >
        <Plus className="size-4" />
      </button>
      {menu && (
        <>
          <button type="button" aria-label="Close" className="fixed inset-0 z-10 cursor-default" onClick={() => setMenu(false)} />
          <div className="absolute left-1/2 top-10 z-20 w-72 -translate-x-1/2 rounded-xl border bg-popover p-1.5 shadow-pop">
            {KINDS.filter((k) => allowBranch || k.type !== 'condition').map((k) => {
              const Icon = k.icon
              return (
                <button
                  key={k.type}
                  type="button"
                  className="flex w-full items-start gap-3 rounded-lg px-2.5 py-2 text-left hover:bg-muted"
                  onClick={() => {
                    setMenu(false)
                    ctx.add(column, index, k.type)
                  }}
                  data-testid={`add-${k.type}`}
                >
                  <span className={cn('flex size-8 shrink-0 items-center justify-center rounded-full', k.chip)}>
                    <Icon className="size-4" />
                  </span>
                  <span>
                    <span className="block text-sm font-medium">{k.title}</span>
                    <span className="block text-xs text-muted-foreground">{k.hint}</span>
                  </span>
                </button>
              )
            })}
            {!allowBranch && <p className="px-2.5 pb-1 pt-1 text-[11px] text-muted-foreground">“Did they…?” can only be added at the end of a path.</p>}
          </div>
        </>
      )}
    </div>
  )
}

function Shell({
  kind,
  title,
  summary,
  issues,
  open,
  onToggle,
  actions,
  children,
  preview,
  testid,
}: {
  kind: Kind
  title: string
  summary: React.ReactNode
  issues: string[]
  open: boolean
  onToggle: () => void
  actions?: React.ReactNode
  children?: React.ReactNode
  preview?: React.ReactNode
  testid?: string
}) {
  const Icon = kind.icon
  return (
    <div className={cn('w-[360px] max-w-[86vw] rounded-xl border border-l-4 bg-card shadow-sm', kind.accent, issues.length && 'ring-2 ring-destructive/60')} data-testid={testid}>
      <div className="flex items-start gap-3 p-3">
        <span className={cn('flex size-9 shrink-0 items-center justify-center rounded-full', kind.chip)}>
          <Icon className="size-[18px]" />
        </span>
        <button type="button" className="min-w-0 flex-1 text-left" onClick={onToggle} aria-expanded={open}>
          <span className="block text-sm font-semibold">{title}</span>
          <span className="block truncate text-xs text-muted-foreground">{summary}</span>
        </button>
        <div className="flex items-center">
          {actions}
          <button type="button" onClick={onToggle} className="rounded-md p-1 text-muted-foreground hover:bg-muted" aria-label={open ? 'Collapse' : 'Edit'}>
            {open ? <ChevronUp className="size-4" /> : <ChevronDown className="size-4" />}
          </button>
        </div>
      </div>
      {issues.length > 0 && (
        <ul className="mx-3 mb-2 space-y-0.5 rounded-md bg-danger-soft px-2.5 py-1.5 text-xs text-danger-strong">
          {issues.map((i) => (
            <li key={i}>{i}</li>
          ))}
        </ul>
      )}
      {preview && !open && <div className="px-3 pb-3">{preview}</div>}
      {open && <div className="space-y-4 border-t p-3">{children}</div>}
    </div>
  )
}

function TriggerBlock({ ctx }: { ctx: EditorCtx }) {
  const d = ctx.tree.trigger.data
  const kind = (d.kind as string) || 'contact_created'
  const open = ctx.open === ctx.tree.trigger.id
  const str = (k: string) => (d[k] as string | undefined) ?? ''
  const set = (p: Data) => ctx.update(ctx.tree.trigger.id, { ...d, ...p })
  return (
    <Shell
      kind={{ type: 'trigger', title: '', hint: '', icon: Zap, accent: 'border-l-amber-400', chip: 'bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300' }}
      title="Start when…"
      summary={QUICK_STARTS.find(([k]) => k === kind)?.[1] ?? TRIGGER_LABEL[kind] ?? kind}
      issues={ctx.issuesFor(ctx.tree.trigger.id)}
      open={open}
      onToggle={() => ctx.setOpen(open ? null : ctx.tree.trigger.id)}
      testid="journey-trigger"
    >
      <fieldset disabled={ctx.readOnly} className="space-y-4">
        <div className="grid grid-cols-2 gap-2">
          {QUICK_STARTS.map(([k, label]) => (
            <button
              key={k}
              type="button"
              onClick={() => set({ kind: k, pipeline_id: null, stage_id: null })}
              className={cn('rounded-lg border px-2.5 py-2 text-left text-xs transition-colors', kind === k ? 'border-[#00a884] bg-[#d9fdd3]/60 font-medium dark:bg-[#0a332c]' : 'hover:bg-muted')}
            >
              {label}
            </button>
          ))}
        </div>
        <StepFields type="trigger" d={d} set={set} str={str} appId={ctx.appId} base={`/apps/${ctx.appId}`} nodes={[]} nodeId={ctx.tree.trigger.id} />
      </fieldset>
    </Shell>
  )
}

function useSummaryParts(appId: string) {
  return useWhatsAppTemplates(appId)
}

function StepBlock({ ctx, b, index, count }: { ctx: EditorCtx; b: Block; index: number; count: number }) {
  const templates = useSummaryParts(ctx.appId)
  const { app } = useWorkspace()
  const kind = KIND[b.type] ?? OTHER
  const open = ctx.open === b.id
  const d = b.data
  const str = (k: string) => (d[k] as string | undefined) ?? ''
  const set = (p: Data) => ctx.update(b.id, { ...d, ...p })
  const t = b.type === 'send_whatsapp' ? templates.data?.find((x) => x.id === d.template_id) : undefined
  const summary =
    b.type === 'send_whatsapp'
      ? t
        ? `Template “${t.name}”`
        : 'Choose a template'
      : b.type === 'wait'
        ? waitText(Number(d.amount ?? 1), (d.unit as string) || 'days')
        : b.type === 'update_contact'
          ? ({ add_tag: 'Add a tag', remove_tag: 'Remove a tag', add_to_list: 'Add to a list', remove_from_list: 'Remove from a list' } as Record<string, string>)[str('action') || 'add_tag']
          : b.type === 'crm_action'
            ? str('action') === 'create_task' || !str('action')
              ? `Task: ${str('title') || 'Follow up'}`
              : str('action').replace(/_/g, ' ')
            : kind.hint
  const preview =
    b.type === 'send_whatsapp' && t ? (
      <div className="rounded-lg bg-[#efeae2] py-1 pr-1 dark:bg-[#0b141a]">
        <WaBubble
          direction="out"
          body={[t.header?.type === 'TEXT' ? `*${t.header.text}*` : null, fillBody(t.body, previewValues(t.variable_count, (d.variables as WaVariables) ?? {}, t.examples)), t.footer ? `_${t.footer}_` : null].filter(Boolean).join('\n\n')}
          time="now"
          status="read"
          buttons={t.buttons}
          attachment={t.header && t.header.type !== 'TEXT' ? <HeaderMediaBox media={{ type: t.header.type, filename: t.header.filename, templateId: t.id, version: `${t.header.filename}:${t.header.size}` }} /> : undefined}
        />
      </div>
    ) : b.type === 'send_whatsapp' && templates.data && !templates.data.some((x) => x.status === 'approved') ? (
      <p className="text-xs text-muted-foreground">
        No approved templates yet.{' '}
        <Link className="font-medium text-[#008069] hover:underline" to={`/apps/${app!.id}/whatsapp/templates`}>
          Create one
        </Link>{' '}
        and wait for Meta to approve it.
      </p>
    ) : null
  return (
    <Shell
      kind={kind}
      title={kind.title}
      summary={summary}
      issues={ctx.issuesFor(b.id)}
      open={open}
      onToggle={() => ctx.setOpen(open ? null : b.id)}
      preview={preview}
      testid={`journey-block-${b.type}`}
      actions={
        !ctx.readOnly && (
          <>
            <button type="button" className="rounded-md p-1 text-muted-foreground hover:bg-muted disabled:opacity-30" disabled={index === 0} onClick={() => ctx.move(b.id, -1)} aria-label="Move up" title="Move up">
              <ChevronUp className="size-4" />
            </button>
            <button type="button" className="rounded-md p-1 text-muted-foreground hover:bg-muted disabled:opacity-30" disabled={index >= count - 1} onClick={() => ctx.move(b.id, 1)} aria-label="Move down" title="Move down">
              <ChevronDown className="size-4" />
            </button>
            <button type="button" className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-destructive" onClick={() => ctx.remove(b.id)} aria-label="Remove block" title="Remove block">
              <Trash2 className="size-4" />
            </button>
          </>
        )
      }
    >
      <fieldset disabled={ctx.readOnly} className="space-y-4">
        {KIND[b.type] ? (
          <StepFields type={b.type} d={d} set={set} str={str} appId={ctx.appId} base={`/apps/${ctx.appId}`} nodes={[]} nodeId={b.id} />
        ) : (
          <p className="text-sm text-muted-foreground">This step was added in the Automation builder. Open the journey there to change it.</p>
        )}
      </fieldset>
    </Shell>
  )
}

function BranchBlock({ ctx, b }: { ctx: EditorCtx; b: Block }) {
  const templates = useSummaryParts(ctx.appId)
  const open = ctx.open === b.id
  const d = b.data
  const sends = sendsBefore(ctx.tree, b.id)
  const src = sends.find((x) => x.id === d.node_id)
  const srcName = src ? (templates.data?.find((x) => x.id === src.data.template_id)?.name ?? 'the WhatsApp message') : null
  const event = ASK[(d.event as string) || 'replied'] ?? 'reply'
  const isSplit = b.type === 'split'
  const kind = isSplit ? { ...OTHER, title: 'A/B split', icon: GitBranch } : KIND.condition!
  const summary = isSplit
    ? `${d.percent_a ?? 50}% go to A, the rest to B`
    : d.kind === 'rules'
      ? 'Contact matches rules (edit in Automation)'
      : src
        ? `Did they ${event}${srcName ? ` (“${srcName}”)` : ''}?`
        : 'Choose which message to check'
  return (
    <div className="flex flex-col items-center">
      <Shell
        kind={kind}
        title={isSplit ? 'A/B split' : 'Did they…?'}
        summary={summary}
        issues={ctx.issuesFor(b.id)}
        open={open}
        onToggle={() => ctx.setOpen(open ? null : b.id)}
        testid="journey-block-condition"
        actions={
          !ctx.readOnly && (
            <button type="button" className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-destructive" onClick={() => ctx.remove(b.id)} aria-label="Remove block" title="Remove block (and the blocks under it)">
              <Trash2 className="size-4" />
            </button>
          )
        }
      >
        <fieldset disabled={ctx.readOnly} className="space-y-3">
          {isSplit || d.kind === 'rules' ? (
            <p className="text-sm text-muted-foreground">This branch was set up in the Automation builder. Open the journey there to change it.</p>
          ) : sends.length === 0 ? (
            <p className="text-sm text-muted-foreground">Add a “Send a WhatsApp message” block above this one first.</p>
          ) : (
            <>
              <Field label="Check this message" htmlFor={`c-src-${b.id}`}>
                <Select id={`c-src-${b.id}`} value={(d.node_id as string) ?? ''} onChange={(e) => ctx.update(b.id, { ...d, kind: 'engagement', node_id: e.target.value })}>
                  <option value="">Choose…</option>
                  {sends.map((s, i) => (
                    <option key={s.id} value={s.id}>
                      {`Message ${i + 1}`}
                      {templates.data?.find((x) => x.id === s.data.template_id)?.name ? `: ${templates.data.find((x) => x.id === s.data.template_id)!.name}` : ''}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Yes if they…" htmlFor={`c-ev-${b.id}`}>
                <Select id={`c-ev-${b.id}`} value={(d.event as string) || 'replied'} onChange={(e) => ctx.update(b.id, { ...d, kind: 'engagement', event: e.target.value })}>
                  {EVENTS.map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </Select>
              </Field>
              <p className="text-xs text-muted-foreground">Put a “Wait” block before this one so people have time to read and reply.</p>
            </>
          )}
        </fieldset>
      </Shell>
      <div className="flex flex-col items-center">
        <Line />
        <div className="flex items-start">
          {b.branches!.map((br, i) => (
            <div key={br.key} className="relative flex flex-col items-center px-4">
              {/* Half of the bar joining the branch columns: from this column's centre towards its neighbours. */}
              <div
                className={cn('pointer-events-none absolute top-0 h-0.5 bg-[#8696a0]/50', i === 0 ? 'left-1/2 right-0' : i === b.branches!.length - 1 ? 'left-0 right-1/2' : 'inset-x-0')}
                aria-hidden="true"
              />
              <Line className="h-4" />
              <span
                className={cn(
                  'rounded-full px-3 py-0.5 text-xs font-semibold shadow-sm',
                  br.key === 'yes' || br.key === 'a' ? 'bg-[#d9fdd3] text-[#008069] dark:bg-[#0a332c] dark:text-[#00a884]' : 'bg-[#ffeecd] text-[#8a6d1f] dark:bg-[#3b3015] dark:text-[#ffd279]',
                )}
              >
                {br.label}
              </span>
              <Column ctx={ctx} column={`${b.id}:${br.key}`} blocks={br.blocks} />
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

