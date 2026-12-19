import { whiteLabel } from '@/lib/brand'
import { cn } from '@/lib/utils'

/** The square mark alone (collapsed sidebar): the agency's favicon or initials on its address, else Lead Orbit's. */
export function LogoMark({ className }: { className?: string }) {
  const b = whiteLabel()
  if (b) {
    if (b.favicon_url) return <img src={b.favicon_url} alt={b.name} className={cn('size-7 rounded-md object-contain', className)} />
    const initials = b.name.split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase()
    return (
      <span className={cn('flex size-7 items-center justify-center rounded-lg text-xs font-semibold', className)} style={{ background: b.primary_color, color: '#fff' }} aria-label={b.name}>
        {initials}
      </span>
    )
  }
  return <img src="/icons/logo-mark.png" alt="Lead Orbit" width={28} height={28} className={cn('size-7 shrink-0', className)} />
}

export function Logo({ className, inverted }: { className?: string; inverted?: boolean }) {
  const b = whiteLabel()
  // An agency's logo image replaces mark and name; on dark backgrounds the dark-background version when there is one.
  const img = b && (inverted ? b.logo_dark_url ?? b.logo_url : b.logo_url)
  if (b && img) {
    return (
      <div className={cn('flex items-center', className)}>
        <img src={img} alt={b.name} className={cn('h-7 max-w-[180px] object-contain', inverted && !b.logo_dark_url && 'rounded bg-white px-1.5 py-0.5')} />
      </div>
    )
  }
  return (
    <div className={cn('flex items-center gap-2', className)}>
      <LogoMark />
      <span className={cn('truncate text-[15px] font-semibold tracking-tight', inverted ? 'text-white' : 'text-foreground')}>{b ? b.name : 'Lead Orbit'}</span>
    </div>
  )
}
