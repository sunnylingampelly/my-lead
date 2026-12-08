/** A small drawing of a form: its layout in its accent colour. Used by the template picker and the Design tab. */
import { cn } from '@/lib/utils'
import type { FormLayout } from '@/types/forms'

export function FormThumb({
  layout = 'card',
  accent = '#4f46e5',
  dark = false,
  className,
}: {
  layout?: FormLayout
  accent?: string
  dark?: boolean
  className?: string
}) {
  const page = dark ? '#0b1120' : '#f1f3f8'
  const card = dark ? '#111827' : '#ffffff'
  const line = dark ? 'rgba(255,255,255,.14)' : 'rgba(15,23,42,.10)'
  const field = <span className="block h-2.5 rounded-[3px]" style={{ background: line }} />
  const fields = (
    <span className="flex flex-col gap-1.5">
      <span className="grid grid-cols-2 gap-1.5">
        {field}
        {field}
      </span>
      {field}
      {field}
      <span className="mt-0.5 block h-3 rounded-[3px]" style={{ background: accent }} />
    </span>
  )
  const heading = (light: boolean) => (
    <span className="mb-2 flex flex-col gap-1">
      <span className="block h-2 w-3/5 rounded-full" style={{ background: light ? 'rgba(255,255,255,.9)' : dark ? 'rgba(255,255,255,.75)' : '#0f172a' }} />
      <span className="block h-1.5 w-4/5 rounded-full" style={{ background: light ? 'rgba(255,255,255,.5)' : line }} />
    </span>
  )
  return (
    <span
      aria-hidden
      className={cn('relative flex h-24 w-full items-center justify-center overflow-hidden rounded-md', className)}
      style={{ background: layout === 'minimal' ? card : `radial-gradient(120% 70% at 50% 0%, ${accent}26, transparent 70%), ${page}` }}
    >
      {layout === 'split' ? (
        <span className="grid h-[78%] w-[84%] grid-cols-[42%_58%] overflow-hidden rounded-md shadow-sm" style={{ background: card }}>
          <span className="flex flex-col justify-center p-2" style={{ background: `linear-gradient(155deg, ${accent}, ${accent}cc)` }}>
            {heading(true)}
            <span className="flex flex-col gap-1">
              {[0, 1, 2].map((i) => (
                <span key={i} className="flex items-center gap-1">
                  <span className="size-1.5 rounded-full bg-white/80" />
                  <span className="block h-1 flex-1 rounded-full bg-white/40" />
                </span>
              ))}
            </span>
          </span>
          <span className="flex flex-col justify-center p-2">{fields}</span>
        </span>
      ) : layout === 'minimal' ? (
        <span className="w-[58%]">
          {heading(false)}
          {fields}
        </span>
      ) : (
        <span className="relative w-[52%] overflow-hidden rounded-md p-2 pt-2.5 shadow-sm" style={{ background: card }}>
          <span className="absolute inset-x-0 top-0 h-[3px]" style={{ background: accent }} />
          {heading(false)}
          {fields}
        </span>
      )}
    </span>
  )
}
