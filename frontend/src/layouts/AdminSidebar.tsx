/** The platform admin console's sidebar: same look as the workspace sidebar, admin sections instead of app pages. */
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, Bot, Briefcase, Gift, Building2, Newspaper, ChevronsLeft, ChevronsRight, Inbox, KeyRound, LayoutDashboard, LifeBuoy, MessageSquareQuote, PhoneCall, Receipt, Settings, ShieldCheck, Users, Webhook, type LucideIcon } from 'lucide-react'
import { useAdminOverview } from '@/api/admin'
import { adminSupportApi } from '@/api/support'
import { adminReferralsApi } from '@/api/adminReferrals'
import { Logo } from '@/components/logo'
import { Tooltip } from '@/components/ui/tooltip'
import { useUser } from '@/hooks/useAuth'
import { cn } from '@/lib/utils'

export type AdminTab = 'overview' | 'organizations' | 'agencies' | 'users' | 'transactions' | 'referrals' | 'tickets' | 'testimonials' | 'assistant' | 'blog' | 'support' | 'staff' | 'numbers' | 'webhooks' | 'keys' | 'settings'

export const ADMIN_SECTIONS: { title: string; items: { tab: AdminTab; label: string; icon: LucideIcon; superOnly?: boolean }[] }[] = [
  {
    title: 'Platform',
    items: [
      { tab: 'overview', label: 'Overview', icon: LayoutDashboard },
      { tab: 'organizations', label: 'Organizations', icon: Building2 },
      { tab: 'agencies', label: 'Agencies', icon: Briefcase },
      { tab: 'users', label: 'Users', icon: Users },
      { tab: 'transactions', label: 'Transactions', icon: Receipt, superOnly: true },
      { tab: 'referrals', label: 'Referrals', icon: Gift, superOnly: true },
      { tab: 'tickets', label: 'Support tickets', icon: Inbox },
      { tab: 'testimonials', label: 'Testimonials', icon: MessageSquareQuote },
      { tab: 'assistant', label: 'Website assistant', icon: Bot, superOnly: true },
      { tab: 'blog', label: 'Blog', icon: Newspaper, superOnly: true },
    ],
  },
  {
    title: 'Operations',
    items: [
      { tab: 'numbers', label: 'Phone numbers', icon: PhoneCall },
      { tab: 'webhooks', label: 'Webhooks', icon: Webhook },
    ],
  },
  {
    title: 'Access',
    items: [
      { tab: 'support', label: 'Support access', icon: LifeBuoy },
      { tab: 'staff', label: 'Platform staff', icon: ShieldCheck },
      { tab: 'keys', label: 'Keys', icon: KeyRound, superOnly: true },
      { tab: 'settings', label: 'Settings', icon: Settings },
    ],
  },
]

export const ADMIN_TAB_LABEL: Record<AdminTab, string> = Object.fromEntries(ADMIN_SECTIONS.flatMap((s) => s.items.map((i) => [i.tab, i.label]))) as Record<AdminTab, string>

const rowBase = 'group relative flex h-8 items-center gap-2.5 rounded-md text-[13px] font-medium transition-colors'

export function useAdminTab(): AdminTab {
  const [params] = useSearchParams()
  const t = params.get('tab') as AdminTab | null
  return t && t in ADMIN_TAB_LABEL ? t : 'overview'
}

export function AdminSidebar({ collapsed = false, onToggle, onNavigate }: { collapsed?: boolean; onToggle?: () => void; onNavigate?: () => void }) {
  const user = useUser()
  const tab = useAdminTab()
  const { pathname } = useLocation()
  const overview = useAdminOverview()
  const live = overview.data?.communication_mode === 'live'
  const onAdmin = pathname === '/admin'
  // New tickets and customer replies nobody on the team has opened yet.
  const tickets = useQuery({
    queryKey: ['admin', 'support-tickets', 'unread'],
    queryFn: () => adminSupportApi.list({ status: 'active', limit: 1 }),
    refetchInterval: 60_000,
  })
  const unread = tickets.data?.unread ?? 0
  // Referrals that look linked to the referring business and wait for a super admin's decision.
  const referrals = useQuery({
    queryKey: ['admin', 'referrals', 'review-count'],
    queryFn: () => adminReferralsApi.list('review', 1),
    enabled: user?.platform_role === 'super_admin',
    refetchInterval: 300_000,
  })
  const toReview = referrals.data?.total ?? 0

  const item = (i: (typeof ADMIN_SECTIONS)[number]['items'][number]) => {
    const Icon = i.icon
    // The website assistant has its own pages (/admin/assistant/...); the rest are tabs of /admin.
    const active = i.tab === 'assistant' ? pathname.startsWith('/admin/assistant') : onAdmin && tab === i.tab
    const link = (
      <Link
        key={i.tab}
        to={i.tab === 'overview' ? '/admin' : i.tab === 'assistant' ? '/admin/assistant' : `/admin?tab=${i.tab}`}
        onClick={onNavigate}
        aria-current={active ? 'page' : undefined}
        className={cn(
          rowBase,
          collapsed ? 'w-8 justify-center' : 'px-2.5',
          active
            ? cn('bg-sidebar-accent text-white', !collapsed && 'before:absolute before:-left-2.5 before:h-4 before:w-[3px] before:rounded-r before:bg-indigo-400')
            : 'text-sidebar-foreground/75 hover:bg-sidebar-accent/60 hover:text-white',
        )}
      >
        <Icon className="size-4 shrink-0" />
        {!collapsed && <span className="truncate">{i.label}</span>}
        {i.tab === 'referrals' && toReview > 0 && (
          <span className={cn('rounded-full bg-amber-500 px-1.5 text-[10px] font-semibold leading-4 text-white', collapsed ? 'absolute -right-1 -top-1' : 'ml-auto')}>
            {toReview > 99 ? '99+' : toReview}
          </span>
        )}
        {i.tab === 'tickets' && unread > 0 && (
          <span
            className={cn('rounded-full bg-indigo-500 px-1.5 text-[10px] font-semibold leading-4 text-white', collapsed ? 'absolute -right-1 -top-1' : 'ml-auto')}
            data-testid="tickets-unread"
          >
            {unread > 99 ? '99+' : unread}
          </span>
        )}
      </Link>
    )
    return collapsed ? (
      <div key={i.tab} className="flex justify-center">
        <Tooltip content={i.label} side="right">
          <span className="inline-flex">{link}</span>
        </Tooltip>
      </div>
    ) : (
      link
    )
  }

  return (
    <div className="flex h-full flex-col bg-sidebar text-sidebar-foreground" data-testid="admin-sidebar">
      <div className={cn('flex h-14 shrink-0 items-center border-b border-sidebar-border', collapsed ? 'justify-center' : 'px-4')}>
        {collapsed ? (
          <img src="/icons/logo-mark.png" alt="Lead Orbit" width={28} height={28} className="size-7" />
        ) : (
          <Logo inverted />
        )}
      </div>

      {!collapsed && (
        <div className="mx-3 mt-3 flex shrink-0 items-center gap-2.5 rounded-lg bg-sidebar-accent/60 px-2.5 py-2">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-gradient-to-br from-indigo-500 to-violet-600 text-white">
            <ShieldCheck className="size-4" />
          </span>
          <div className="min-w-0">
            <div className="truncate text-[13px] font-semibold text-white">Platform admin</div>
            <div className="truncate text-[11px] text-sidebar-muted">{user.platform_role === 'super_admin' ? 'Super admin · full control' : 'Support · answers tickets'}</div>
          </div>
        </div>
      )}

      <nav className={cn('sidebar-scroll flex-1 overflow-y-auto py-3', collapsed ? 'px-0' : 'px-2.5')} aria-label="Admin">
        {ADMIN_SECTIONS.map((s, idx) => (
          <div key={s.title} className={cn('space-y-0.5', idx > 0 && 'mt-4')}>
            {collapsed ? (
              idx > 0 && <div className="mx-auto mb-2 h-px w-6 bg-sidebar-border" />
            ) : (
              <div className="px-2.5 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-sidebar-muted">{s.title}</div>
            )}
            {s.items.filter((i) => !i.superOnly || user.platform_role === 'super_admin').map(item)}
          </div>
        ))}
        <div className="mt-4 space-y-0.5">
          {collapsed ? <div className="mx-auto mb-2 h-px w-6 bg-sidebar-border" /> : <div className="px-2.5 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-sidebar-muted">Workspace</div>}
          <Link to="/?workspace" onClick={onNavigate} className={cn(rowBase, collapsed ? 'mx-auto w-8 justify-center' : 'px-2.5', 'text-sidebar-foreground/75 hover:bg-sidebar-accent/60 hover:text-white')} data-testid="admin-back-to-workspace">
            <ArrowLeft className="size-4 shrink-0" />
            {!collapsed && <span className="truncate">Back to my workspace</span>}
          </Link>
        </div>
      </nav>

      <div className={cn('flex min-h-11 shrink-0 items-center gap-2 border-t border-sidebar-border py-2', collapsed ? 'flex-col justify-center' : 'px-3')}>
        {!collapsed && overview.data && (
          <Tooltip content={live ? 'Live: real messages and calls are sent.' : 'Simulation: nothing is sent to real people.'} side="top">
            <span className="flex cursor-default items-center gap-1.5 rounded-full bg-sidebar-accent px-2 py-0.5 text-[11px] font-medium text-sidebar-foreground" data-testid="admin-mode">
              <span className={cn('size-1.5 rounded-full', live ? 'bg-emerald-400' : 'animate-pulse bg-amber-400')} /> {live ? 'Live' : 'Simulation'}
            </span>
          </Tooltip>
        )}
        {onToggle && (
          <Tooltip content={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} side="right" shortcut="[">
            <button
              onClick={onToggle}
              className={cn('flex size-7 items-center justify-center rounded-md text-sidebar-muted transition-colors hover:bg-sidebar-accent hover:text-white', !collapsed && 'ml-auto')}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            >
              {collapsed ? <ChevronsRight className="size-4" /> : <ChevronsLeft className="size-4" />}
            </button>
          </Tooltip>
        )}
      </div>
    </div>
  )
}
