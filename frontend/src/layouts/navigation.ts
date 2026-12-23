import {
  Radar,
  BarChart3,
  Building2,
  CalendarCheck,
  ClipboardList,
  CreditCard,
  Handshake,
  Briefcase,
  Palette,
  LayoutDashboard,
  LayoutGrid,
  type LucideIcon,
  Mail,
  MessagesSquare,
  PhoneCall,
  ScrollText,
  Settings,
  Sparkles,
  Sun,
  Users,
  UsersRound,
  Webhook,
  Workflow,
} from 'lucide-react'
import { FacebookIcon } from '@/components/icons/FacebookIcon'
import { MessengerIcon } from '@/components/icons/MessengerIcon'
import { WhatsAppIcon } from '@/components/icons/WhatsAppIcon'
import type { Application, GoalKey, Organization } from '@/types/api'

export interface NavChild {
  label: string
  to: string
  end?: boolean
  shortcut?: string
  /** Rendered as a button that runs this action instead of a link (e.g. opening the AI Assistant panel). */
  action?: 'assistant'
  /** A live count shown after the label. */
  badgeKey?: 'approvals'
}

export interface NavItem {
  label: string
  icon: LucideIcon
  to?: string
  soon?: string
  /** Small tag after the label, e.g. "Soon" for a module that only shows a coming-soon page. */
  badge?: string
  end?: boolean
  shortcut?: string
  children?: NavChild[]
  /** The sidebar section this item starts or belongs to (e.g. "Get leads"); none = the top group. */
  section?: string
  /** The goals this module serves (chosen at setup). When the application has goals and none of these is among
   * them, the sidebar moves the module under "More". Untagged modules suit every business. */
  goals?: GoalKey[]
}

/** Splits the application's modules into those for its goals and the rest ("More"); no goals = everything focused. */
export function byGoals(items: NavItem[], goals: GoalKey[] | null | undefined): { focus: NavItem[]; more: NavItem[] } {
  if (!goals?.length) return { focus: items, more: [] }
  const fits = (i: NavItem) => !i.goals || i.goals.some((g) => goals.includes(g))
  return { focus: items.filter(fits), more: items.filter((i) => !fits(i)) }
}

/** Single source of truth for navigation: the sidebar, command palette and shortcuts all use it.
 * Items are grouped into sections named after what people want to do (the sidebar shows the section titles). */
export function appNav(app: Application | null): NavItem[] {
  if (!app) return []
  const base = `/apps/${app.id}`
  const can = (p: string) => app.permissions.includes(p)
  const social = !!app.social_dms_enabled
  if (app.role === 'sales_rep') return salesRepNav(base, can, !!app.whatsapp_enabled, social)
  return [
    { label: 'Home', icon: LayoutDashboard, to: base, end: true, shortcut: 'G D' },
    ...(can('crm.read') ? [{ label: 'My day', icon: Sun, to: `${base}/crm/today`, goals: ['follow_up' as const] }] : []),

    // Get leads: everything that brings new people in.
    ...(can('forms.read') ? [{ label: 'Lead forms', icon: ClipboardList, to: `${base}/forms`, shortcut: 'G F', section: 'Get leads' }] : []),
    ...(can('lead_sources.read') ? [{ label: 'Lead sources', icon: Webhook, to: `${base}/lead-sources`, section: 'Get leads', goals: ['leads' as const] }] : []),
    ...(can('prospects.read') || can('outreach.read') ? [{ label: 'Prospect finder', icon: Radar, to: `${base}/prospects`, section: 'Get leads', goals: ['leads' as const] }] : []),

    // Manage leads: the people, the sales pipeline and appointments with them.
    {
      label: 'Contacts',
      icon: UsersRound,
      to: `${base}/audience`,
      end: true,
      shortcut: 'G A',
      section: 'Manage leads',
      children: [
        { label: 'Overview', to: `${base}/audience`, end: true },
        { label: 'All contacts', to: `${base}/audience/contacts`, shortcut: 'G C' },
        { label: 'Segments', to: `${base}/audience/segments`, shortcut: 'G S' },
        { label: 'Lists', to: `${base}/audience/lists`, shortcut: 'G L' },
        { label: 'Tags', to: `${base}/audience/tags` },
        ...(can('audience.write') ? [{ label: 'Import', to: `${base}/audience/import`, shortcut: 'G I' }] : []),
        { label: 'Custom fields', to: `${base}/audience/fields` },
        { label: 'Do not contact', to: `${base}/audience/suppression` },
      ],
    },
    ...(can('crm.read')
      ? [
          {
            label: 'Sales pipeline',
            icon: Handshake,
            to: `${base}/crm/deals`,
            shortcut: 'G R',
            section: 'Manage leads',
            children: [
              { label: 'Deals', to: `${base}/crm/deals` },
              { label: 'Leads', to: `${base}/crm/leads` },
              { label: 'Companies', to: `${base}/crm/companies` },
              { label: 'Tasks', to: `${base}/crm/tasks` },
              { label: 'Sales reports', to: `${base}/crm/reports` },
              { label: 'Pipeline settings', to: `${base}/crm/settings` },
            ],
          },
        ]
      : []),
    ...(can('bookings.read')
      ? [
          {
            label: 'Appointments',
            icon: CalendarCheck,
            to: `${base}/bookings`,
            section: 'Manage leads',
            goals: ['bookings' as const, 'calls' as const],
            children: [
              { label: 'Bookings', to: `${base}/bookings` },
              { label: 'Video meetings', to: `${base}/meetings` },
            ],
          },
        ]
      : []),

    // Talk to customers: every channel you reach people on.
    ...(can('campaigns.read')
      ? [
          {
            label: 'Email',
            icon: Mail,
            to: `${base}/email`,
            end: true,
            shortcut: 'G M',
            section: 'Talk to customers',
            goals: ['email' as const, 'follow_up' as const],
            children: [
              { label: 'Overview', to: `${base}/email`, end: true },
              { label: 'Campaigns', to: `${base}/email/campaigns` },
              { label: 'Templates', to: `${base}/email/templates` },
              ...(can('settings.read') ? [{ label: 'Sender addresses', to: `${base}/email/senders` }] : []),
            ],
          },
        ]
      : []),
    ...(app.voice_enabled && can('voice.read')
      ? [
          {
            label: 'AI calls',
            icon: PhoneCall,
            to: `${base}/voice`,
            end: true,
            shortcut: 'G V',
            section: 'Talk to customers',
            goals: ['calls' as const],
            children: [
              { label: 'Overview', to: `${base}/voice`, end: true },
              { label: 'Call campaigns', to: `${base}/voice/campaigns` },
              { label: 'Calling agents', to: `${base}/voice/agents` },
              { label: 'Your numbers', to: `${base}/voice/numbers` },
              { label: 'AI receptionist', to: `${base}/voice/receptionist` },
            ],
          },
        ]
      : []),
    ...(can('chat.read') || (social && can('social.read'))
      ? [
          {
            label: 'Website chat',
            icon: MessagesSquare,
            to: can('chat.read') ? `${base}/chat` : `${base}/chat/inbox`,
            end: true,
            shortcut: 'G H',
            section: 'Talk to customers',
            goals: ['chat' as const],
            children: [
              { label: 'Inbox', to: `${base}/chat/inbox` },
              ...(can('chat.read') ? [{ label: 'Chatbots', to: `${base}/chat/bots` }] : []),
              ...(social && can('social.read') ? [{ label: 'Messenger & Instagram', to: `${base}/chat/social` }] : []),
              ...(can('chat.read') ? [{ label: 'Chat reports', to: `${base}/chat`, end: true }] : []),
            ],
          },
        ]
      : []),
    ...(app.whatsapp_enabled && can('whatsapp.read')
      ? [
          {
            label: 'WhatsApp',
            icon: WhatsAppIcon,
            to: `${base}/whatsapp`,
            end: true,
            section: 'Talk to customers',
            goals: ['chat' as const, 'follow_up' as const],
            children: [
              { label: 'Inbox', to: `${base}/whatsapp`, end: true },
              { label: 'Broadcasts', to: `${base}/whatsapp/campaigns` },
              ...(can('automation.read') ? [{ label: 'Journeys', to: `${base}/whatsapp/journeys` }] : []),
              { label: 'Templates', to: `${base}/whatsapp/templates` },
              ...(can('settings.read') ? [{ label: 'Setup', to: `${base}/whatsapp/setup` }] : []),
            ],
          },
        ]
      : []),

    // Not available yet: shown in the sidebar's "Coming soon" group (items without a link).
    ...(!app.whatsapp_enabled && can('whatsapp.read')
      ? [{ label: 'WhatsApp', icon: WhatsAppIcon, soon: 'WhatsApp inbox, broadcasts and journeys are coming soon' }]
      : []),
    ...(!app.voice_enabled && can('voice.read')
      ? [{ label: 'AI calls', icon: PhoneCall, soon: 'AI calling agents and the AI receptionist are coming soon' }]
      : []),
    ...(!app.lead_ads_enabled && can('lead_sources.read')
      ? [{ label: 'Facebook lead ads', icon: FacebookIcon, soon: 'Leads from your Facebook and Instagram lead ads are coming soon' }]
      : []),
    ...(!social && can('social.read')
      ? [{ label: 'Messenger & Instagram', icon: MessengerIcon, soon: 'Messenger and Instagram messages in your inbox are coming soon' }]
      : []),

    // Automate: work that runs by itself.
    { label: 'Workflows', icon: Workflow, to: `${base}/automation`, shortcut: 'G W', section: 'Automate' },
    ...(can('ai.use')
      ? [
          {
            label: 'AI Team',
            icon: Sparkles,
            to: `${base}/ai/agents`,
            section: 'Automate',
            children: [
              { label: 'AI Assistant', to: `${base}/ai/assistant`, action: 'assistant' as const },
              { label: 'AI agents', to: `${base}/ai/agents` },
              ...(can('ai.manage') ? [{ label: 'Approvals', to: `${base}/ai/approvals`, badgeKey: 'approvals' as const }] : []),
              { label: 'Connections', to: `${base}/ai/integrations` },
            ],
          },
        ]
      : []),

    // Reports and settings.
    ...(can('analytics.read')
      ? [{ label: 'Analytics', icon: BarChart3, to: `${base}/analytics`, shortcut: 'G Y', section: 'Reports and settings' }]
      : []),
    ...(can('settings.read')
      ? [
          {
            label: 'Settings',
            icon: Settings,
            to: `${base}/settings`,
            shortcut: 'G E',
            section: 'Reports and settings',
            children: [
              { label: 'General', to: `${base}/settings` },
              { label: 'Integrations', to: `${base}/integrations` },
              { label: 'API & webhooks', to: `${base}/developers` },
            ],
          },
        ]
      : []),
  ]
}

/**
 * Sales reps work only their own leads (the API scopes every list to records they own or are assigned), so they get
 * a short sidebar: their leads, deals, tasks and chats, without the modules their role can't use.
 */
function salesRepNav(base: string, can: (p: string) => boolean, whatsapp: boolean, social: boolean): NavItem[] {
  return [
    { label: 'Overview', icon: LayoutDashboard, to: base, end: true, shortcut: 'G D' },
    {
      label: 'My leads',
      icon: UsersRound,
      to: `${base}/crm/leads`,
      shortcut: 'G C',
      children: [
        { label: 'My leads', to: `${base}/crm/leads` },
        { label: 'My contacts', to: `${base}/audience/contacts` },
        { label: 'Companies', to: `${base}/crm/companies` },
      ],
    },
    {
      label: 'My deals',
      icon: Handshake,
      to: `${base}/crm/deals`,
      shortcut: 'G R',
      children: [
        { label: 'My day', to: `${base}/crm/today` },
        { label: 'Deals', to: `${base}/crm/deals` },
        { label: 'My tasks', to: `${base}/crm/tasks` },
        { label: 'My numbers', to: `${base}/crm/reports` },
      ],
    },
    ...(can('chat.reply') || (social && can('social.reply')) ? [{ label: 'Inbox', icon: MessagesSquare, to: `${base}/chat/inbox`, shortcut: 'G H' }] : []),
    ...(whatsapp && can('whatsapp.read') ? [{ label: 'WhatsApp', icon: WhatsAppIcon, to: `${base}/whatsapp`, end: true }] : []),
    ...(!whatsapp && can('whatsapp.read') ? [{ label: 'WhatsApp', icon: WhatsAppIcon, soon: 'WhatsApp messaging is coming soon' }] : []),
    ...(can('ai.use') ? [{ label: 'AI Assistant', icon: Sparkles, to: `${base}/ai/assistant` }] : []),
  ]
}

export function orgNav(org: Organization | null): NavItem[] {
  if (!org) return []
  const can = (p: string) => org.permissions.includes(p)
  return [
    // Shown on every plan: without the Agency plan the pages explain it and link to Billing.
    ...(can('agency.read') ? [{ label: 'Clients', icon: Briefcase, to: `/orgs/${org.id}/clients` }] : []),
    ...(can('agency.read') ? [{ label: 'Brand & domain', icon: Palette, to: `/orgs/${org.id}/white-label` }] : []),
    { label: 'Applications', icon: LayoutGrid, to: `/orgs/${org.id}/applications` },
    ...(can('members.read') ? [{ label: 'Team', icon: Users, to: `/orgs/${org.id}/team`, shortcut: 'G T' }] : []),
    { label: 'Organization', icon: Building2, to: `/orgs/${org.id}/settings` },
    ...(can('billing.read') ? [{ label: 'Billing', icon: CreditCard, to: `/orgs/${org.id}/billing` }] : []),
    ...(can('audit.read') ? [{ label: 'Audit log', icon: ScrollText, to: `/orgs/${org.id}/audit-log` }] : []),
  ]
}

/** "G then X" navigation shortcuts. */
export function shortcutTargets(app: Application | null, org: Organization | null): Record<string, string> {
  const map: Record<string, string> = {}
  for (const item of [...appNav(app), ...orgNav(org)]) {
    if (item.shortcut && item.to) map[item.shortcut.split(' ')[1]!.toLowerCase()] = item.to
    for (const c of item.children ?? []) if (c.shortcut) map[c.shortcut.split(' ')[1]!.toLowerCase()] = c.to
  }
  return map
}
