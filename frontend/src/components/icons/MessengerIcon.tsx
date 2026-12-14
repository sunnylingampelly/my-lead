import { forwardRef } from 'react'
import type { LucideIcon, LucideProps } from 'lucide-react'
import { cn } from '@/lib/utils'

/** The Messenger chat bubble with its lightning bolt, in Messenger blue-violet. Usable wherever a `LucideIcon` is
 *  expected. */
const MessengerIconBase = forwardRef<SVGSVGElement, LucideProps>(({ className, color, size, ...rest }, ref) => {
  const props: Record<string, unknown> = { ...rest }
  delete props.strokeWidth
  delete props.absoluteStrokeWidth
  const id = 'lo-messenger-grad'
  return (
    <svg ref={ref} viewBox="0 0 24 24" width={size ?? 24} height={size ?? 24} aria-hidden="true" className={cn('lucide', className)} {...props}>
      {!color && (
        <defs>
          <linearGradient id={id} x1="12" y1="22" x2="12" y2="2" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#0866FF" />
            <stop offset="0.6" stopColor="#A033FF" />
            <stop offset="1" stopColor="#FF5C87" />
          </linearGradient>
        </defs>
      )}
      <path
        fill={color ?? `url(#${id})`}
        d="M12 2C6.36 2 2 6.13 2 11.7c0 2.91 1.19 5.43 3.14 7.17.16.15.26.35.27.57l.05 1.78a.8.8 0 0 0 1.12.71l1.98-.87a.8.8 0 0 1 .53-.04c.91.25 1.88.38 2.91.38 5.64 0 10-4.13 10-9.7S17.64 2 12 2Z"
      />
      <path fill="#fff" d="m5.99 14.54 2.94-4.66a1.5 1.5 0 0 1 2.17-.4l2.34 1.75a.6.6 0 0 0 .72 0l3.16-2.4c.42-.32.97.18.69.63l-2.94 4.66a1.5 1.5 0 0 1-2.17.4l-2.34-1.75a.6.6 0 0 0-.72 0l-3.16 2.4c-.42.32-.97-.18-.69-.63Z" />
    </svg>
  )
})
MessengerIconBase.displayName = 'MessengerIcon'

export const MessengerIcon = MessengerIconBase as unknown as LucideIcon
