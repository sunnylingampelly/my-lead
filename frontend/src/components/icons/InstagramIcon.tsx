import { forwardRef } from 'react'
import type { LucideIcon, LucideProps } from 'lucide-react'
import { cn } from '@/lib/utils'

/** A simple Instagram camera glyph in Instagram pink. Usable wherever a `LucideIcon` is expected. */
const InstagramIconBase = forwardRef<SVGSVGElement, LucideProps>(({ className, color, size, ...rest }, ref) => {
  const props: Record<string, unknown> = { ...rest }
  delete props.strokeWidth
  delete props.absoluteStrokeWidth
  return (
    <svg ref={ref} viewBox="0 0 24 24" width={size ?? 24} height={size ?? 24} fill="none" stroke={color ?? '#E4405F'} strokeWidth={2} strokeLinecap="round" aria-hidden="true" className={cn('lucide', className)} {...props}>
      <rect x="2.5" y="2.5" width="19" height="19" rx="5.5" />
      <circle cx="12" cy="12" r="4.2" />
      <circle cx="17.4" cy="6.6" r="0.6" fill={color ?? '#E4405F'} />
    </svg>
  )
})
InstagramIconBase.displayName = 'InstagramIcon'

export const InstagramIcon = InstagramIconBase as unknown as LucideIcon
