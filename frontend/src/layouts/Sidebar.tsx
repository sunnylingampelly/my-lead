import { Fragment, useEffect, useRef, useState } from 'react'
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom'
import { Building2, ChevronDown, ChevronsLeft, ChevronsRight, ListChecks, MoreHorizontal, ShieldCheck, SlidersHorizontal } from 'lucide-react'
import { useChecklist, useProvidersStatus } from '@/api/queries'
import { useAiStatus } from '@/api/ai'
import { openAssistant } from '@/modules/ai/lib'
import { CHECKLIST_ANCHOR, useChecklistHidden } from '@/modules/dashboard/checklistState'
import { Logo, LogoMark } from '@/components/logo'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Tooltip } from '@/components/ui/tooltip'
import { useWorkspace } from '@/hooks/useWorkspace'
import { useUser } from '@/hooks/useAuth'
import { cn } from '@/lib/utils'
import { appNav, byGoals, orgNav, sidebarGroups, type NavChild, type NavGroup } from './navigation'

/**
 * The app sidebar: one row per category (Get leads, Contacts, Sales, Email, ...). Opening a category shows its pages
 * and closes the one that was open, so the list stays short enough to fit without scrolling. The category of the
 * page you are on opens by itself. Collapsed to icons, a category opens its pages in a menu beside the rail.
 */

function usePersistedFlag(key: string, initial: boolean): [boolean, (v: boolean) => void] {
  const [v, setV] = useState(() => {
    try {
      const raw = localStorage.getItem(key)
      return raw === null ? initial : raw === '1'
    } catch {
      return initial
    }
  })
  return [
    v,
    (next) => {
      setV(next)
      try {
        localStorage.setItem(key, next ? '1' : '0')
      } catch {
        /* ignore */
      }
    },
  ]
}

// Big, roomy rows (16px text, 44px rows with space between), and a category's pages nearly as large, lined up
// under its name. Short screens (laptops at 768px) get slightly smaller rows; when a long category is open there,
// the list scrolls, and an opened category is scrolled into view.
const rowBase =
  'group relative flex h-11 items-center gap-3 rounded-xl text-[16px] font-medium transition-colors [@media(max-height:820px)]:h-10 [@media(max-height:820px)]:text-[15px]'
const pageBase =
  'flex h-10 w-full items-center gap-2 rounded-xl pl-[46px] pr-3 text-left text-[15.5px] transition-colors [@media(max-height:820px)]:h-9 [@media(max-height:820px)]:text-[15px]'
// The row you are in: a soft pill with a tinted icon.
const activeRow = 'bg-indigo-500/[0.18] text-white [&>svg:first-child]:text-indigo-300'
const idleRow = 'text-sidebar-foreground/85 hover:bg-sidebar-accent/70 hover:text-white'
// The gaps between rows, matching the row heights above.
const rowGaps = 'space-y-1.5 [@media(max-height:820px)]:space-y-1'

/** How well a page's address matches where you are: the length of its address, or -1. */
function score(l: Pick<NavChild, 'to' | 'end'>, path: string) {
  if (l.end) return path === l.to ? l.to.length : -1
  return path === l.to || path.startsWith(`${l.to}/`) ? l.to.length : -1
}

function groupScore(g: NavGroup, path: string) {
  if (g.to) return score({ to: g.to, end: g.end }, path)
  return Math.max(-1, ...g.parts.flat().filter((l) => !l.soon).map((l) => score(l, path)))
}

/** "Soon" tag for something not available yet. */
function SoonTag() {
  return <span className="ml-auto rounded bg-sidebar-accent px-1.5 py-px text-[10px] font-semibold uppercase tracking-wide text-sidebar-muted">Soon</span>
}

/** The row holding the page you are on (the closest match, so /crm/deals/1 is Sales and not Home). */
function activeKey(groups: NavGroup[], path: string): string | null {
  let best: string | null = null
  let top = -1
  for (const g of groups) {
    const s = groupScore(g, path)
    if (s > top) {
      top = s
      best = g.key
    }
  }
  return best
}

/** Pending AI agent approvals for the current application. */
function ApprovalsBadge() {
  const { app } = useWorkspace()
  const q = useAiStatus(app?.id, !!app?.permissions.includes('ai.manage'))
  const n = q.data?.pending_approvals ?? 0
  if (!n) return null
  return (
    <span className="ml-auto rounded-full bg-amber-400 px-1.5 text-[10px] font-bold tabular-nums text-slate-900" aria-label={`${n} waiting`} data-testid="approvals-badge">
      {n > 99 ? '99+' : n}
    </span>
  )
}

function PageLink({ page, onNavigate }: { page: NavChild; onNavigate?: () => void }) {
  if (page.soon)
    return (
      <Tooltip content={page.soon} side="right">
        <div className={cn(pageBase, 'cursor-default text-sidebar-muted/60')} aria-disabled="true">
          <span className="truncate">{page.label}</span>
          <SoonTag />
        </div>
      </Tooltip>
    )
  if (page.action === 'assistant')
    return (
      <button
        type="button"
        onClick={() => {
          onNavigate?.()
          openAssistant()
        }}
        className={cn(pageBase, 'text-sidebar-foreground/70 hover:bg-sidebar-accent/70 hover:text-white')}
        data-testid="nav-ai-assistant"
      >
        {page.label}
      </button>
    )
  return (
    <NavLink
      to={page.to}
      end={page.end}
      onClick={onNavigate}
      className={({ isActive }) =>
        cn(pageBase, isActive ? 'bg-indigo-500/[0.18] font-semibold text-white' : 'text-sidebar-foreground/70 hover:bg-sidebar-accent/70 hover:text-white')
      }
    >
      <span className="truncate">{page.label}</span>
      {page.badgeKey === 'approvals' && <ApprovalsBadge />}
    </NavLink>
  )
}

/** A plain link row (Home, Analytics, a single page). */
function LinkRow({ g, active, collapsed, onNavigate }: { g: NavGroup; active: boolean; collapsed: boolean; onNavigate?: () => void }) {
  const Icon = g.icon
  const link = (
    <NavLink
      to={g.to!}
      end={g.end}
      onClick={onNavigate}
      className={cn(
        rowBase,
        collapsed ? 'w-11 justify-center' : 'px-3',
        active ? activeRow : idleRow,
      )}
    >
      <Icon className="size-[22px] shrink-0" />
      {!collapsed && <span className="truncate">{g.label}</span>}
      {!collapsed && g.badge && (
        <span className="ml-auto rounded bg-sidebar-accent px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-sidebar-muted" data-testid={`nav-badge-${g.label}`}>
          {g.badge}
        </span>
      )}
    </NavLink>
  )
  if (!collapsed) return link
  return (
    <div className="flex justify-center">
      {/* NavLink's className cannot pass through Radix's Slot, so the tooltip wraps a span. */}
      <Tooltip content={g.label} side="right" shortcut={g.shortcut}>
        <span className="inline-flex">{link}</span>
      </Tooltip>
    </div>
  )
}

/** A module that isn't available yet, where it will live: greyed out, with why on hover. */
function SoonRow({ g, collapsed }: { g: NavGroup; collapsed: boolean }) {
  const Icon = g.icon
  return (
    <div className={cn(collapsed && 'flex justify-center')}>
      <Tooltip content={g.soon} side="right">
        <div className={cn(rowBase, 'cursor-default text-sidebar-muted/60', collapsed ? 'w-11 justify-center' : 'px-3')} aria-disabled="true" aria-label={collapsed ? `${g.label} (coming soon)` : undefined}>
          <Icon className="size-[22px] shrink-0 opacity-70" />
          {!collapsed && <span className="truncate">{g.label}</span>}
          {!collapsed && <SoonTag />}
        </div>
      </Tooltip>
    </div>
  )
}

/** Collapsed rail: the category's icon opens its pages in a menu beside the sidebar. */
function RailMenu({ g, active, onNavigate }: { g: NavGroup; active: boolean; onNavigate?: () => void }) {
  const Icon = g.icon
  const navigate = useNavigate()
  return (
    <div className="flex justify-center">
      <DropdownMenu>
        <Tooltip content={g.label} side="right">
          <DropdownMenuTrigger
            className={cn(rowBase, 'w-11 justify-center', active ? activeRow : idleRow)}
            aria-label={g.label}
          >
            <Icon className="size-[22px]" />
          </DropdownMenuTrigger>
        </Tooltip>
        <DropdownMenuContent side="right" align="start" sideOffset={10} className="min-w-52 [&_[role=menuitem]]:text-[14.5px]">
          <DropdownMenuLabel>{g.label}</DropdownMenuLabel>
          {g.parts.map((part, i) => (
            <Fragment key={i}>
              {i > 0 && <DropdownMenuSeparator />}
              {part.map((p) => (
                <DropdownMenuItem
                  key={p.to || p.label}
                  disabled={!!p.soon}
                  onSelect={() => {
                    onNavigate?.()
                    if (p.action === 'assistant') openAssistant()
                    else navigate(p.to)
                  }}
                >
                  {p.label}
                  {p.soon && <span className="ml-auto text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Soon</span>}
                  {p.badgeKey === 'approvals' && <ApprovalsBadge />}
                </DropdownMenuItem>
              ))}
            </Fragment>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  )
}

/** A category: its row opens or closes it; open, it lists its pages (a thin line between modules). */
function Category({ g, open, active, onToggle, onNavigate }: {
  g: NavGroup
  open: boolean
  active: boolean
  onToggle: () => void
  onNavigate?: () => void
}) {
  const Icon = g.icon
  const id = `nav-cat-${g.key.replace(/[^a-z0-9]+/gi, '-')}`
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    // On short screens a long category can reach below the fold: bring all of it into view.
    if (open) box.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [open])
  const hasApprovals = g.parts.some((p) => p.some((l) => l.badgeKey === 'approvals'))
  return (
    <div ref={box}>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        aria-controls={id}
        className={cn(
          rowBase,
          'w-full px-3 text-left',
          active && !open ? activeRow : open ? 'text-white hover:bg-sidebar-accent/70' : idleRow,
        )}
      >
        <Icon className="size-[22px] shrink-0" />
        <span className="flex-1 truncate">{g.label}</span>
        {hasApprovals && !open && <ApprovalsBadge />}
        {/* Like a plain list: the arrow shows on hover, on focus and while open. */}
        <ChevronDown
          className={cn(
            'size-4 shrink-0 text-sidebar-muted transition duration-200',
            open ? 'rotate-180 text-white opacity-100' : 'opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100',
          )}
        />
      </button>
      {open && (
        <div id={id} className="mb-2 mt-1.5 space-y-1 animate-in fade-in-0 slide-in-from-top-1">
          {g.parts.map((part, i) => (
            <Fragment key={i}>
              {i > 0 && <div className="my-1.5 ml-[46px] mr-3 h-px bg-sidebar-border" aria-hidden />}
              {part.map((p) => (
                <PageLink key={p.to || p.label} page={p} onNavigate={onNavigate} />
              ))}
            </Fragment>
          ))}
        </div>
      )}
    </div>
  )
}

function Row({ g, collapsed, openKey, current, setOpenKey, onNavigate }: {
  g: NavGroup
  collapsed: boolean
  openKey: string | null
  current: string | null
  setOpenKey: (k: string | null) => void
  onNavigate?: () => void
}) {
  const active = current === g.key
  if (g.soon) return <SoonRow g={g} collapsed={collapsed} />
  if (g.to) return <LinkRow g={g} active={active} collapsed={collapsed} onNavigate={onNavigate} />
  if (collapsed) return <RailMenu g={g} active={active} onNavigate={onNavigate} />
  const open = openKey === g.key
  return <Category g={g} open={open} active={active} onToggle={() => setOpenKey(open ? null : g.key)} onNavigate={onNavigate} />
}

/** Modules outside the application's goals, folded into one row (opened while you're on one of them). */
function MoreRow({ groups, collapsed, rowProps, inside, setupHref, canSetUp, onNavigate }: {
  groups: NavGroup[]
  collapsed: boolean
  rowProps: Omit<Parameters<typeof Row>[0], 'g'>
  inside: boolean
  setupHref: string | null
  canSetUp: boolean
  onNavigate?: () => void
}) {
  const [pinned, setPinned] = usePersistedFlag('sc-nav-more-open', false)
  const [closedAt, setClosedAt] = useState<string | null>(null)
  const { pathname } = useLocation()
  if (!groups.length) return null
  const open = closedAt !== pathname && (pinned || inside)
  if (collapsed)
    return (
      <div className={rowGaps}>
        <div className="mx-auto my-2 h-px w-6 bg-sidebar-border" />
        {groups.map((g) => (
          <Row key={g.key} g={g} {...rowProps} />
        ))}
      </div>
    )
  return (
    <div data-testid="nav-more">
      <button
        type="button"
        onClick={() => {
          if (open) {
            setPinned(false)
            if (inside) setClosedAt(pathname)
          } else {
            setClosedAt(null)
            setPinned(true)
          }
        }}
        className={cn(rowBase, 'w-full px-3 text-sidebar-muted hover:bg-sidebar-accent/70 hover:text-white')}
        aria-expanded={open}
      >
        <MoreHorizontal className="size-[22px] shrink-0" />
        <span className="flex-1 text-left">More</span>
        <span className="rounded bg-sidebar-accent px-1.5 text-[11px] font-semibold tabular-nums">{groups.length}</span>
        <ChevronDown className={cn('size-4 transition-transform duration-200', open && 'rotate-180')} />
      </button>
      {open && (
        <div className={cn('mt-1 animate-in fade-in-0 slide-in-from-top-1', rowGaps)}>
          {groups.map((g) => (
            <Row key={g.key} g={g} {...rowProps} />
          ))}
          {canSetUp && setupHref && (
            <Link to={setupHref} onClick={onNavigate} className={cn(pageBase, 'text-sidebar-muted hover:bg-sidebar-accent/60 hover:text-white')} data-testid="nav-change-goals">
              <SlidersHorizontal className="size-3.5" /> Change what's shown
            </Link>
          )}
        </div>
      )}
    </div>
  )
}

/** "Setup x/y" progress pill linking to the dashboard checklist; hidden when complete or dismissed. */
function SetupPill({ appId, collapsed, onNavigate }: { appId: string; collapsed: boolean; onNavigate?: () => void }) {
  const hidden = useChecklistHidden(appId)
  const q = useChecklist(appId, !hidden)
  if (hidden || !q.data?.length) return null
  const done = q.data.filter((c) => c.done).length
  if (done === q.data.length) return null
  const to = `/apps/${appId}#${CHECKLIST_ANCHOR}`
  const label = `Setup ${done}/${q.data.length}`
  if (collapsed)
    return (
      <Tooltip content={label} side="right">
        <Link to={to} onClick={onNavigate} aria-label={label} className="flex size-7 items-center justify-center rounded-md text-indigo-300 hover:bg-sidebar-accent hover:text-white">
          <ListChecks className="size-4" />
        </Link>
      </Tooltip>
    )
  return (
    <Link
      to={to}
      onClick={onNavigate}
      data-testid="setup-pill"
      className="flex items-center gap-1.5 rounded-full bg-indigo-500/20 px-2 py-0.5 text-[12px] font-medium text-indigo-200 transition hover:bg-indigo-500/30 hover:text-white"
    >
      <ListChecks className="size-3.5" /> {label}
    </Link>
  )
}

export function Sidebar({ collapsed = false, onToggle, onNavigate }: { collapsed?: boolean; onToggle?: () => void; onNavigate?: () => void }) {
  const { app, org } = useWorkspace()
  const { pathname } = useLocation()
  const user = useUser()
  const all = appNav(app)
  // Modules for the application's goals first; the rest wait under "More".
  const { focus, more } = byGoals(all, app?.goals)
  const groups = sidebarGroups(focus)
  const moreGroups = sidebarGroups(more).map((g) => ({ ...g, key: `more:${g.key}` }))
  const orgItems = orgNav(org)
  const tail: NavGroup[] = [
    ...(orgItems.length
      ? [{
          key: 'org',
          label: 'Organization',
          icon: Building2,
          parts: [
            orgItems.map((i) => ({ label: i.label === 'Organization' ? 'Organization settings' : i.label, to: i.to!, shortcut: i.shortcut })),
            // Lead Orbit staff: the platform console sits here rather than taking a row of its own.
            ...(user.platform_role ? [[{ label: 'Platform admin', to: '/admin' }]] : []),
          ],
        }]
      : user.platform_role
        ? [{ key: 'admin', label: 'Platform admin', icon: ShieldCheck, to: '/admin', parts: [] }]
        : []),
  ]
  const current = activeKey([...groups, ...moreGroups, ...tail], pathname)
  const top = groups.filter((g) => g.key !== 'Settings')
  const bottom = [...groups.filter((g) => g.key === 'Settings'), ...tail]
  // The category of the page you are on opens by itself (and the one you had open closes).
  const [openKey, setOpenKey] = useState<string | null>(current)
  useEffect(() => {
    setOpenKey(current)
  }, [current])

  const providers = useProvidersStatus(app?.id, !!app?.permissions.includes('settings.read'))
  // Without app context (org pages) or status, assume simulation: it is the safe default.
  const simulation = providers.data?.simulation ?? true
  const rowProps = { collapsed, openKey, current, setOpenKey, onNavigate }

  return (
    <div className="flex h-full flex-col bg-sidebar text-sidebar-foreground">
      <div className={cn('flex h-14 shrink-0 items-center border-b border-sidebar-border', collapsed ? 'justify-center' : 'px-4')}>
        {collapsed ? <LogoMark /> : <Logo inverted />}
      </div>

      {/* One category is open at a time, so the list fits; it scrolls only on very short screens. Settings and the
          organization sit at the bottom. The application's name is in the top bar (its switcher). */}
      <nav className="flex min-h-0 flex-1 flex-col" aria-label="Main">
        <div className={cn('sidebar-scroll min-h-0 flex-1 overflow-y-auto py-3 [@media(max-height:820px)]:py-2', rowGaps, collapsed ? 'px-0' : 'px-2.5')} data-testid="nav-scroll">
          {top.map((g) => (
            <Row key={g.key} g={g} {...rowProps} />
          ))}
          <MoreRow
            groups={moreGroups}
            collapsed={collapsed}
            rowProps={rowProps}
            inside={!!current?.startsWith('more:')}
            setupHref={app ? `/apps/${app.id}/onboarding` : null}
            canSetUp={!!app?.permissions.includes('settings.write')}
            onNavigate={onNavigate}
          />
        </div>
        {bottom.length > 0 && (
          <div className={cn('shrink-0 border-t border-sidebar-border py-2', rowGaps, collapsed ? 'px-0' : 'px-2.5')}>
            {bottom.map((g) => (
              <Row key={g.key} g={g} {...rowProps} />
            ))}
          </div>
        )}
      </nav>

      <div className={cn('flex min-h-11 shrink-0 items-center gap-2 border-t border-sidebar-border py-2', collapsed ? 'flex-col justify-center' : 'px-3')}>
        {app && <SetupPill appId={app.id} collapsed={collapsed} onNavigate={onNavigate} />}
        {!collapsed && org && simulation && (
          <Tooltip content="Simulation mode: messages are never sent to real people until a provider is connected." side="top">
            <span className="flex cursor-default items-center gap-1.5 rounded-full bg-sidebar-accent px-2 py-0.5 text-[12px] font-medium text-sidebar-foreground">
              <span className="size-1.5 animate-pulse rounded-full bg-amber-400" /> Simulation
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
