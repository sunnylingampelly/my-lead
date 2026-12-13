import { Ban, Bot, ClipboardCheck, Clock, Flag, Flame, GitBranch, Handshake, Mail, MessagesSquare, PhoneCall, Sparkles, Split, UserCog, Webhook, Zap } from 'lucide-react'
import type { ComponentType } from 'react'
import { SlackLogo } from '@/components/SlackLogo'
import { WhatsAppIcon } from '@/components/icons/WhatsAppIcon'
import type { FlowEdge, FlowNode, NodeType, WorkflowGraph } from '@/api/automation'

export interface NodeMeta {
  label: string
  description: string
  icon: ComponentType<{ className?: string }>
  /** Tailwind classes for the node's icon chip. */
  tone: string
  group: 'Trigger' | 'Messages' | 'Flow' | 'Contact' | 'CRM' | 'AI'
  outputs: (string | null)[]
}

export const NODE_META: Record<NodeType, NodeMeta> = {
  trigger: { label: 'Trigger', description: 'What starts the journey', icon: Zap, tone: 'bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300', group: 'Trigger', outputs: [null] },
  send_email: { label: 'Send email', description: 'Email from a template', icon: Mail, tone: 'bg-blue-100 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300', group: 'Messages', outputs: [null] },
  // A retired step type that older workflows may still contain: shown only so it can be removed.
  send_sms: { label: 'Unavailable step', description: 'No longer offered', icon: Ban, tone: 'bg-zinc-200 text-zinc-700 dark:bg-zinc-500/20 dark:text-zinc-300', group: 'Messages', outputs: [null] },
  send_whatsapp: { label: 'Send WhatsApp', description: 'Send an approved WhatsApp template (Pro)', icon: WhatsAppIcon, tone: 'bg-green-100 text-green-700 dark:bg-green-500/15 dark:text-green-300', group: 'Messages', outputs: [null] },
  voice_call: { label: 'AI call', description: 'An AI agent calls the contact', icon: PhoneCall, tone: 'bg-violet-100 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300', group: 'Messages', outputs: [null] },
  wait: { label: 'Wait', description: 'Pause before the next step', icon: Clock, tone: 'bg-slate-100 text-slate-700 dark:bg-slate-500/20 dark:text-slate-300', group: 'Flow', outputs: [null] },
  condition: { label: 'Condition', description: 'Yes / no branch', icon: GitBranch, tone: 'bg-orange-100 text-orange-700 dark:bg-orange-500/15 dark:text-orange-300', group: 'Flow', outputs: ['yes', 'no'] },
  split: { label: 'A/B split', description: 'Random split by percentage', icon: Split, tone: 'bg-pink-100 text-pink-700 dark:bg-pink-500/15 dark:text-pink-300', group: 'Flow', outputs: ['a', 'b'] },
  update_contact: { label: 'Update contact', description: 'Tags and lists', icon: UserCog, tone: 'bg-cyan-100 text-cyan-700 dark:bg-cyan-500/15 dark:text-cyan-300', group: 'Contact', outputs: [null] },
  crm_action: { label: 'CRM action', description: 'Deals, tasks, owner, lifecycle', icon: Handshake, tone: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300', group: 'CRM', outputs: [null] },
  ai_step: { label: 'AI step', description: 'Classify, extract or write with AI', icon: Sparkles, tone: 'bg-fuchsia-100 text-fuchsia-700 dark:bg-fuchsia-500/15 dark:text-fuchsia-300', group: 'AI', outputs: [null] },
  slack_message: { label: 'Send to Slack', description: 'Post to a Slack channel', icon: SlackLogo, tone: 'bg-purple-100 text-purple-800 dark:bg-purple-500/15 dark:text-purple-300', group: 'AI', outputs: [null] },
  webhook: { label: 'Send to a webhook', description: 'Post the contact to another app (Pro)', icon: Webhook, tone: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300', group: 'CRM', outputs: [null] },
  end: { label: 'End', description: 'Finish the journey', icon: Flag, tone: 'bg-zinc-200 text-zinc-700 dark:bg-zinc-500/20 dark:text-zinc-300', group: 'Flow', outputs: [] },
}

/** Retired steps and triggers: never offered; older workflows may still contain them (skipped when run). */
export const UNAVAILABLE_STEPS: NodeType[] = ['send_sms']
export const UNAVAILABLE_TRIGGERS = ['sms_replied']

export const TRIGGER_LABEL: Record<string, string> = {
  contact_created: 'Contact is created',
  added_to_list: 'Added to a list',
  tag_added: 'Tag is added',
  segment_entered: 'Enters a segment',
  date_reached: 'A date is reached',
  form_submitted: 'Form is submitted',
  lead_received: 'Lead arrives from a lead source',
  booking_created: 'Appointment is booked',
  prospect_replied: 'Prospect replies to outreach',
  sms_replied: 'Unavailable trigger',
  email_clicked: 'Email link clicked',
  email_replied: 'Email reply received',
  call_answered: 'Call answered',
  unsubscribed: 'Unsubscribed or opted out',
  deal_created: 'Deal is created',
  deal_stage_changed: 'Deal changes stage',
  deal_won: 'Deal is won',
  deal_lost: 'Deal is lost',
  deal_rotting: 'Deal is going cold',
  score_reached: 'Lead becomes hot',
  sla_breached: 'First-response SLA is missed',
  owner_assigned: 'Owner is assigned',
  ai_call_completed: 'AI call completed',
  chat_lead_captured: 'Chatbot captures a lead',
  chat_conversation_closed: 'Chat conversation ends',
  quote_sent: 'Quote is sent',
  quote_accepted: 'Quote is accepted',
  quote_declined: 'Quote is declined',
  payment_received: 'Payment is confirmed',
  booking_no_show: "Booked person doesn't show up",
  meeting_held: 'Video meeting is held',
  meeting_notes_ready: 'Meeting notes are ready',
  whatsapp_received: 'WhatsApp message received',
}

/** Triggers fired from CRM events. Deal triggers can be narrowed to a pipeline (and stage). */
export const CRM_TRIGGERS = ['deal_created', 'deal_stage_changed', 'deal_won', 'deal_lost', 'deal_rotting', 'score_reached', 'sla_breached', 'owner_assigned', 'ai_call_completed', 'chat_lead_captured', 'chat_conversation_closed', 'lead_received', 'booking_created', 'prospect_replied', 'quote_sent', 'quote_accepted', 'quote_declined', 'payment_received', 'booking_no_show', 'meeting_held', 'meeting_notes_ready', 'whatsapp_received']
/**
 * "Chatbot & forms" blocks in the step palette. `trigger` blocks switch the workflow's trigger (a workflow has one);
 * `condition` blocks add a Yes/No step whose rule is already filled in (forms and chats are rule fields).
 */
export interface LeadPreset {
  key: string
  label: string
  description: string
  icon: ComponentType<{ className?: string }>
  tone: string
  trigger?: string
  condition?: { field: 'form' | 'chat_bot' | 'chat_lead_quality'; value: string }
}
const FORM_TONE = 'bg-teal-100 text-teal-700 dark:bg-teal-500/15 dark:text-teal-300'
const CHAT_TONE = 'bg-sky-100 text-sky-700 dark:bg-sky-500/15 dark:text-sky-300'
export const LEAD_PRESETS: LeadPreset[] = [
  { key: 'start-form', label: 'Form is submitted', description: 'Start when a lead form is sent', icon: ClipboardCheck, tone: FORM_TONE, trigger: 'form_submitted' },
  { key: 'start-chat-lead', label: 'Chatbot captures a lead', description: 'Start when the bot gets their details', icon: Bot, tone: CHAT_TONE, trigger: 'chat_lead_captured' },
  { key: 'start-chat-end', label: 'Chat conversation ends', description: 'Start when a chat is closed', icon: MessagesSquare, tone: CHAT_TONE, trigger: 'chat_conversation_closed' },
  { key: 'if-form', label: 'Submitted a form?', description: 'Yes / no: any form or one form', icon: ClipboardCheck, tone: FORM_TONE, condition: { field: 'form', value: 'any' } },
  { key: 'if-chat', label: 'Chatted with the bot?', description: 'Yes / no: any chatbot or one bot', icon: Bot, tone: CHAT_TONE, condition: { field: 'chat_bot', value: 'any' } },
  { key: 'if-hot-chat', label: 'Hot chat lead?', description: 'Yes / no: the AI rated a chat hot', icon: Flame, tone: CHAT_TONE, condition: { field: 'chat_lead_quality', value: 'hot' } },
]

/** The Condition step's data for a preset. */
export function presetConditionData(p: LeadPreset): Record<string, unknown> {
  return {
    kind: 'rules',
    label: p.label,
    rules: { type: 'group', match: 'all', conditions: [{ type: 'condition', field: p.condition!.field, operator: 'is', value: p.condition!.value }] },
  }
}

/** Triggers from lead forms, lead sources and website chatbots (shown as their own group; each can be narrowed to one form / bot). */
export const LEAD_CAPTURE_TRIGGERS = ['form_submitted', 'lead_received', 'booking_created', 'chat_lead_captured', 'chat_conversation_closed']
/** Triggers fired by how contacts respond on a channel. */
export const ENGAGEMENT_TRIGGERS = ['email_clicked', 'email_replied', 'call_answered', 'unsubscribed']
export const DEAL_TRIGGERS =['deal_created', 'deal_stage_changed', 'deal_won', 'deal_lost', 'deal_rotting']

export const CRM_ACTION_LABEL: Record<string, string> = {
  create_deal: 'Create a deal',
  create_task: 'Create a task',
  assign_owner: 'Assign an owner',
  move_deal: 'Move their deal',
  set_lifecycle: 'Set lifecycle stage',
}

export const HANDLE_LABEL: Record<string, string> = { yes: 'Yes', no: 'No', a: 'A', b: 'B' }

export const DEFAULT_DATA: Record<NodeType, Record<string, unknown>> = {
  trigger: { kind: 'contact_created' },
  send_email: {},
  send_sms: { category: 'promotional', append_opt_out: true },
  voice_call: { category: 'promotional', agent_id: '' },
  wait: { amount: 1, unit: 'days' },
  condition: { kind: 'engagement', event: 'opened' },
  split: { percent_a: 50 },
  update_contact: { action: 'add_tag' },
  crm_action: { action: 'create_task', title: 'Follow up with {{name}}', task_type: 'follow_up', priority: 'normal', due_in_hours: 24 },
  ai_step: { mode: 'classify', prompt: '', categories: ['pricing', 'support', 'other'], output_field: '' },
  slack_message: { message: 'New lead: {{contact.first_name}} {{contact.last_name}} ({{contact.email}})' },
  webhook: { url: '' },
  send_whatsapp: { template_id: '', variables: {} },
  end: {},
}

let seq = 0
export const newId = (type: string) => `${type}_${Date.now().toString(36)}${(seq++).toString(36)}`

const n = (id: string, type: NodeType, x: number, y: number, data: Record<string, unknown> = {}): FlowNode => ({ id, type, position: { x, y }, data: { ...DEFAULT_DATA[type], ...data } })
const e = (source: string, target: string, sourceHandle?: string): FlowEdge => ({ id: `${source}-${target}-${sourceHandle ?? ''}`, source, target, sourceHandle })

export interface Starter {
  key: string
  name: string
  description: string
  group?: 'CRM' | 'Forms & chat'
  graph: WorkflowGraph
}

/** Starting points. Senders, templates and lists are left for the user to choose. */
export const STARTERS: Starter[] = [
  {
    key: 'blank',
    name: 'Start from scratch',
    description: 'Just a trigger. Add the steps you need.',
    graph: { nodes: [n('trigger', 'trigger', 0, 0)], edges: [] },
  },
  {
    key: 'welcome',
    name: 'Welcome series',
    description: 'When a contact is created: welcome email, wait two days, then a follow-up email to anyone who didn’t open it.',
    graph: {
      nodes: [
        n('trigger', 'trigger', 0, 0, { kind: 'contact_created' }),
        n('email', 'send_email', 0, 140, { label: 'Welcome email' }),
        n('wait', 'wait', 0, 280, { amount: 2, unit: 'days' }),
        n('opened', 'condition', 0, 420, { kind: 'engagement', node_id: 'email', event: 'opened' }),
        n('tag', 'update_contact', -180, 580, { action: 'add_tag', label: 'Tag as engaged' }),
        n('nudge', 'send_email', 180, 580, { label: 'Follow-up email' }),
      ],
      edges: [e('trigger', 'email'), e('email', 'wait'), e('wait', 'opened'), e('opened', 'tag', 'yes'), e('opened', 'nudge', 'no')],
    },
  },
  {
    key: 'reengage',
    name: 'Win back',
    description: 'When someone is tagged inactive, email them and have an AI agent call the ones who still don’t click.',
    graph: {
      nodes: [
        n('trigger', 'trigger', 0, 0, { kind: 'tag_added' }),
        n('email', 'send_email', 0, 140, { label: 'We miss you' }),
        n('wait', 'wait', 0, 280, { amount: 3, unit: 'days' }),
        n('clicked', 'condition', 0, 420, { kind: 'engagement', node_id: 'email', event: 'clicked' }),
        n('done', 'end', -180, 580),
        n('call', 'voice_call', 180, 580, { label: 'AI follow-up call' }),
      ],
      edges: [e('trigger', 'email'), e('email', 'wait'), e('wait', 'clicked'), e('clicked', 'done', 'yes'), e('clicked', 'call', 'no')],
    },
  },
  {
    key: 'ab',
    name: 'A/B test a message',
    description: 'Split new segment members between two emails and compare results.',
    graph: {
      nodes: [
        n('trigger', 'trigger', 0, 0, { kind: 'segment_entered' }),
        n('split', 'split', 0, 140, { percent_a: 50 }),
        n('email', 'send_email', -180, 300, { label: 'Version A' }),
        n('email_b', 'send_email', 180, 300, { label: 'Version B' }),
      ],
      edges: [e('trigger', 'split'), e('split', 'email', 'a'), e('split', 'email_b', 'b')],
    },
  },
  {
    key: 'form_lead',
    name: 'Form submitted → thank-you and follow-up',
    description: 'When someone submits a lead form: a thank-you email, an owner, and a follow-up task due within 4 hours.',
    group: 'Forms & chat',
    graph: {
      nodes: [
        n('trigger', 'trigger', 0, 0, { kind: 'form_submitted' }),
        n('email', 'send_email', 0, 140, { label: 'Thank-you email' }),
        n('assign', 'crm_action', 0, 280, { action: 'assign_owner', user_id: '', label: 'Assign an owner' }),
        n('task', 'crm_action', 0, 420, { action: 'create_task', title: 'Follow up with {{name}} (form lead)', task_type: 'call', priority: 'high', due_in_hours: 4, label: 'Follow-up task' }),
      ],
      edges: [e('trigger', 'email'), e('email', 'assign'), e('assign', 'task')],
    },
  },
  {
    key: 'chat_lead',
    name: 'Chatbot lead → email, then an AI call',
    description: 'When the chatbot captures a lead: an email right away, and an AI call two days later if they didn’t open it.',
    group: 'Forms & chat',
    graph: {
      nodes: [
        n('trigger', 'trigger', 0, 0, { kind: 'chat_lead_captured' }),
        n('email', 'send_email', 0, 140, { label: 'Thanks for chatting' }),
        n('wait', 'wait', 0, 280, { amount: 2, unit: 'days' }),
        n('opened', 'condition', 0, 420, { kind: 'engagement', node_id: 'email', event: 'opened' }),
        n('done', 'end', -180, 580),
        n('call', 'voice_call', 180, 580, { label: 'AI follow-up call' }),
      ],
      edges: [e('trigger', 'email'), e('email', 'wait'), e('wait', 'opened'), e('opened', 'done', 'yes'), e('opened', 'call', 'no')],
    },
  },
  {
    key: 'chat_hot',
    name: 'Hot chat → urgent task',
    description: 'When a chat the AI rates hot ends: mark them a lead and give the owner an urgent call task.',
    group: 'Forms & chat',
    graph: {
      nodes: [
        n('trigger', 'trigger', 0, 0, { kind: 'chat_conversation_closed', lead_quality: 'hot' }),
        n('lead', 'crm_action', 0, 140, { action: 'set_lifecycle', lifecycle_stage: 'lead', label: 'Mark as lead' }),
        n('task', 'crm_action', 0, 280, { action: 'create_task', title: 'Call {{name}} now (hot chat)', task_type: 'call', priority: 'high', due_in_hours: 1, label: 'Urgent call task' }),
      ],
      edges: [e('trigger', 'lead'), e('lead', 'task')],
    },
  },
  {
    key: 'deal_won',
    name: 'Deal won → onboarding',
    description: 'When a deal is won: an onboarding task for the owner and the contact becomes a customer.',
    group: 'CRM',
    graph: {
      nodes: [
        n('trigger', 'trigger', 0, 0, { kind: 'deal_won' }),
        n('task', 'crm_action', 0, 140, { action: 'create_task', title: 'Onboard {{name}}', task_type: 'call', priority: 'high', due_in_hours: 24, label: 'Onboarding task' }),
        n('customer', 'crm_action', 0, 280, { action: 'set_lifecycle', lifecycle_stage: 'customer', label: 'Mark as customer' }),
      ],
      edges: [e('trigger', 'task'), e('task', 'customer')],
    },
  },
  {
    key: 'hot_lead',
    name: 'Hot lead → owner and follow-up',
    description: 'When a lead becomes hot: assign an owner, then a follow-up task due within 4 hours.',
    group: 'CRM',
    graph: {
      nodes: [
        n('trigger', 'trigger', 0, 0, { kind: 'score_reached' }),
        n('assign', 'crm_action', 0, 140, { action: 'assign_owner', user_id: '', label: 'Assign an owner' }),
        n('task', 'crm_action', 0, 280, { action: 'create_task', title: 'Call {{name}} (hot lead)', task_type: 'call', priority: 'high', due_in_hours: 4, label: 'Follow-up task' }),
      ],
      edges: [e('trigger', 'assign'), e('assign', 'task')],
    },
  },
  {
    key: 'deal_cold',
    name: 'Deal going cold → nudge the owner',
    description: 'When a deal has had no activity for too long: a task for its owner to re-engage.',
    group: 'CRM',
    graph: {
      nodes: [
        n('trigger', 'trigger', 0, 0, { kind: 'deal_rotting' }),
        n('task', 'crm_action', 0, 140, { action: 'create_task', title: 'Re-engage {{name}}: deal going cold', task_type: 'follow_up', priority: 'high', due_in_hours: 24 }),
      ],
      edges: [e('trigger', 'task')],
    },
  },
  {
    key: 'sla_missed',
    name: 'SLA missed → reassign',
    description: 'When a new lead waits past the first-response SLA: reassign by rotation and create an urgent task.',
    group: 'CRM',
    graph: {
      nodes: [
        n('trigger', 'trigger', 0, 0, { kind: 'sla_breached' }),
        n('assign', 'crm_action', 0, 140, { action: 'assign_owner', rule_id: '', user_id: null, label: 'Reassign by rotation' }),
        n('task', 'crm_action', 0, 280, { action: 'create_task', title: 'Respond to {{name}} now (SLA missed)', task_type: 'call', priority: 'high', due_in_hours: 1 }),
      ],
      edges: [e('trigger', 'assign'), e('assign', 'task')],
    },
  },
]
