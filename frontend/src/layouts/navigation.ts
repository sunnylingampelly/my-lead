import {
  Radar,
  BarChart3,
  Building2,
  Globe,
  CalendarCheck,
  ClipboardList,
  CreditCard,
  Handshake,
  Briefcase,
  Palette,
  LayoutDashboard,
  LayoutGrid,
  Magnet,
  type LucideIcon,
  Mail,
  Megaphone,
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
  /** Not available yet: shown greyed out with a "Soon" tag and this explanation (no link). */
  soon?: string
  /** The name in the sidebar, where pages of several modules sit together (e.g. "Email templates" in Marketing). */
  sidebarLabel?: string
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
  /** The sidebar category that gathers several modules (Get leads, Sales, Automation & AI). Without one, a module
   * with pages is its own category and a single page is a plain link. */
  category?: CategoryKey
  /** The goals this module serves (chosen at setup). When the application has goals and none of these is among
   * them, the sidebar moves the module under "More". Untagged modules suit every business. */
  goals?: GoalKey[]
}

export type CategoryKey = 'leads' | 'sales' | 'marketing' | 'automation'

const CATEGORIES: Record<CategoryKey, { label: string; icon: LucideIcon }> = {
  leads: { label: 'Get leads', icon: Magnet },
  sales: { label: 'Sales', icon: Handshake },
  marketing: { label: 'Marketing', icon: Megaphone },
  automation: { label: 'Automation & AI', icon: Workflow },
}

/** One sidebar row: a plain link (`to`, no pages) or a category that opens to show its pages, in one part per
 * module (the sidebar draws a thin line between parts). */
export interface NavGroup {
  key: string
  label: string
  icon: LucideIcon
  to?: string
  end?: boolean
  shortcut?: string
  badge?: string
  /** Not available yet: a greyed-out row with this explanation. */
  soon?: string
  parts: (NavChild[] & { single?: boolean })[]
}

/**
 * Turns the module list into sidebar rows, in the modules' order: modules sharing a category become one row
 * holding all their pages, a module with pages is a row of its own, and a single page is a plain link.
 * @example sidebarGroups(appNav(app)).map((g) => g.label) // ['Home', 'Get leads', 'Contacts', 'Sales', 'Appointments', 'Email', ...]
 */
export function sidebarGroups(items: NavItem[]): NavGroup[] {
  const out: NavGroup[] = []
  for (const i of items) {
    if (!i.to && !i.soon) continue
    if (!i.to && !i.category) {
      out.push({ key: `soon:${i.label}`, label: i.label, icon: i.icon, soon: i.soon, parts: [] })
      continue
    }
    const pages: NavChild[] = i.children?.map((c) => (c.sidebarLabel ? { ...c, label: c.sidebarLabel } : c)) ?? [
      { label: i.label, to: i.to ?? '', end: i.end, shortcut: i.shortcut, soon: i.soon },
    ]
    if (i.category) {
      const found = out.find((g) => g.key === i.category)
      const last = found?.parts[found.parts.length - 1]
      // Single-page modules in a row share one part (no line between Lead forms and Lead sources).
      if (last && !i.children && last.single) last.push(...pages)
      else if (found) found.parts.push(Object.assign(pages, { single: !i.children }))
      else out.push({ key: i.category, ...CATEGORIES[i.category], parts: [Object.assign(pages, { single: !i.children })] })
    } else if (i.children?.some((c) => !c.soon)) {
      out.push({ key: i.label, label: i.label, icon: i.icon, shortcut: i.shortcut, badge: i.badge, parts: [i.children] })
    } else {
      out.push({ key: i.label, label: i.label, icon: i.icon, to: i.to!, end: i.end, shortcut: i.shortcut, badge: i.badge, parts: [] })
    }
  }
  // A category left with a single page (the others are under "More" or not allowed) is shown as that page's link.
  return out.map((g) => {
    const only = g.parts.length === 1 && g.parts[0]!.length === 1 && !g.parts[0]![0]!.action && !g.parts[0]![0]!.soon ? g.parts[0]![0]! : null
    if (!only || !(g.key in CATEGORIES)) return g
    const icon = items.find((i) => i.category === g.key && i.to === only.to)?.icon ?? g.icon
    return { ...g, label: only.label, icon, to: only.to, end: only.end, shortcut: only.shortcut, parts: [] }
  })
}

/** Splits the application's modules into those for its goals and the rest ("More"); no goals = everything focused. */
export function byGoals(items: NavItem[], goals: GoalKey[] | null | undefined): { focus: NavItem[]; more: NavItem[] } {
  if (!goals?.length) return { focus: items, more: [] }
  const fits = (i: NavItem) => !i.goals || i.goals.some((g) => goals.includes(g))
  return { focus: items.filter(fits), more: items.filter((i) => !fits(i)) }
}

/** Single source of truth for navigation: the sidebar, command palette and shortcuts all use it.
 * The sidebar groups the modules into categories (sidebarGroups) and opens one at a time. */
export function appNav(app: Application | null): NavItem[] {
  if (!app) return []
  const base = `/apps/${app.id}`
  const can = (p: string) => app.permissions.includes(p)
  const social = !!app.social_dms_enabled
  if (app.role === 'sales_rep') return salesRepNav(base, can, !!app.whatsapp_enabled, social)
  return [
    { label: 'Home', icon: LayoutDashboard, to: base, end: true, shortcut: 'G D' },

    // Get leads: everything that brings new people in.
    ...(can('forms.read') ? [{ label: 'Lead forms', icon: ClipboardList, to: `${base}/forms`, shortcut: 'G F', category: 'leads' as const }] : []),
    ...(can('lead_sources.read') ? [{ label: 'Lead sources', icon: Webhook, to: `${base}/lead-sources`, category: 'leads' as const, goals: ['leads' as const] }] : []),
    ...(can('prospects.read') || can('outreach.read') ? [{ label: 'Prospect finder', icon: Radar, to: `${base}/prospects`, category: 'leads' as const, goals: ['leads' as const] }] : []),
    ...(!app.lead_ads_enabled && can('lead_sources.read')
      ? [{ label: 'Facebook lead ads', icon: FacebookIcon, category: 'leads' as const, soon: 'Leads from your Facebook and Instagram lead ads are coming soon' }]
      : []),

    // Manage leads: the people, the sales pipeline and appointments with them.
    {
      label: 'Contacts',
      icon: UsersRound,
      to: `${base}/audience`,
      end: true,
      shortcut: 'G A',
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
    // Sales: My day, then the pipeline's pages (one category).
    ...(can('crm.read') ? [{ label: 'My day', icon: Sun, to: `${base}/crm/today`, category: 'sales' as const, goals: ['follow_up' as const] }] : []),
    ...(can('crm.read')
      ? [
          {
            label: 'Sales pipeline',
            icon: Handshake,
            to: `${base}/crm/deals`,
            shortcut: 'G R',
            category: 'sales' as const,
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
            category: 'sales' as const,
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
            category: 'marketing' as const,
            shortcut: 'G M',
            goals: ['email' as const, 'follow_up' as const],
            children: [
              { label: 'Overview', to: `${base}/email`, end: true, sidebarLabel: 'Email overview' },
              { label: 'Campaigns', to: `${base}/email/campaigns`, sidebarLabel: 'Email campaigns' },
              { label: 'Templates', to: `${base}/email/templates`, sidebarLabel: 'Email templates' },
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
    // Not available yet: shown where they will live, greyed out with a "Soon" tag.
    ...(!app.voice_enabled && can('voice.read')
      ? [{ label: 'AI calls', icon: PhoneCall, soon: 'AI calling agents and the AI receptionist are coming soon' }]
      : []),
    ...(can('chat.read') || (social && can('social.read'))
      ? [
          {
            label: 'Website chat',
            icon: MessagesSquare,
            to: can('chat.read') ? `${base}/chat` : `${base}/chat/inbox`,
            end: true,
            shortcut: 'G H',
            goals: ['chat' as const],
            children: [
              { label: 'Inbox', to: `${base}/chat/inbox` },
              ...(can('chat.read') ? [{ label: 'Chatbots', to: `${base}/chat/bots` }] : []),
              ...(social && can('social.read') ? [{ label: 'Messenger & Instagram', to: `${base}/chat/social` }] : []),
              ...(!social && can('social.read') ? [{ label: 'Messenger & Instagram', to: '', soon: 'Messenger and Instagram messages in your inbox are coming soon' }] : []),
              ...(can('chat.read') ? [{ label: 'Chat reports', to: `${base}/chat`, end: true }] : []),
            ],
          },
        ]
      : []),
    // Your web presence: domains bought in Lead Orbit and, next to them, websites built in Lead Orbit.
    ...(can('settings.read')
      ? [
          {
            label: 'Websites & domains',
            icon: Globe,
            to: `${base}/sites`,
            children: [
              { label: 'Websites', to: `${base}/sites` },
              { label: 'Domains', to: `${base}/domains` },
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
            category: 'marketing' as const,
            goals: ['chat' as const, 'follow_up' as const],
            children: [
              { label: 'Inbox', to: `${base}/whatsapp`, end: true, sidebarLabel: 'WhatsApp inbox' },
              { label: 'Broadcasts', to: `${base}/whatsapp/campaigns` },
              ...(can('automation.read') ? [{ label: 'Journeys', to: `${base}/whatsapp/journeys` }] : []),
              { label: 'Templates', to: `${base}/whatsapp/templates`, sidebarLabel: 'WhatsApp templates' },
              ...(can('settings.read') ? [{ label: 'Setup', to: `${base}/whatsapp/setup`, sidebarLabel: 'WhatsApp setup' }] : []),
            ],
          },
        ]
      : []),
    ...(!app.whatsapp_enabled && can('whatsapp.read')
      ? [{ label: 'WhatsApp', icon: WhatsAppIcon, category: 'marketing' as const, soon: 'WhatsApp inbox, broadcasts and journeys are coming soon' }]
      : []),

    // Automate: work that runs by itself.
    { label: 'Workflows', icon: Workflow, to: `${base}/automation`, shortcut: 'G W', category: 'automation' as const },
    ...(can('ai.use')
      ? [
          {
            label: 'AI Team',
            icon: Sparkles,
            to: `${base}/ai/agents`,
            category: 'automation' as const,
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
      ? [{ label: 'Analytics', icon: BarChart3, to: `${base}/analytics`, shortcut: 'G Y'}]
      : []),
    ...(can('settings.read')
      ? [
          {
            label: 'Settings',
            icon: Settings,
            to: `${base}/settings`,
            shortcut: 'G E',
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
    for (const c of item.children ?? []) if (c.shortcut && !c.soon) map[c.shortcut.split(' ')[1]!.toLowerCase()] = c.to
  }
  return map
}
