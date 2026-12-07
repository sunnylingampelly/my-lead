import { motion } from 'framer-motion'
import { Search } from 'lucide-react'
import { cn } from '@/lib/utils'
import { DemoFrame } from './DemoFrame'
import { typed, useDemoClock } from './useDemoClock'

const QUERY = 'Interior designers in Pune'
const ROWS = [
  { at: 2600, name: 'Studio Arc', site: 'studio-arc.in', phone: '+91 20 4000 1234', email: 'hello@studio-arc.in', score: 78 },
  { at: 3300, name: 'Nest Interiors', site: 'nestinteriors.co.in', phone: '+91 98220 55210', email: null, score: 64 },
  { at: 4000, name: 'Urban Form Design', site: null, phone: '+91 20 2553 0090', email: null, score: 41 },
]

function Cell({ v }: { v: string | null }) {
  return v ? <span className="truncate text-white/70">{v}</span> : <span className="truncate italic text-white/30">Not Found</span>
}

/** A prospect search typed in, then researched companies appearing with sources, "Not Found" gaps and fit scores. */
export function ProspectDemo({ className }: { className?: string }) {
  const { ref, t } = useDemoClock(9500, { staticAt: 7000 })
  const q = typed(QUERY, t, 300, 55)
  const searching = t > 1900 && t < 2600
  return (
    <DemoFrame ref={ref} title="Prospect finder · New search" className={className} testId="demo-prospect-finder">
      <div className="min-h-[250px]">
        <div className="flex items-center gap-2 rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-2 text-[12px]">
          <Search className="size-3.5 shrink-0 text-white/45" />
          <span className="min-w-0 flex-1 truncate">{q}<span className={cn('ml-px inline-block h-3 w-px bg-white/70 align-middle', t > 1900 && 'opacity-0')} /></span>
          <span className="shrink-0 rounded-md bg-indigo-500/80 px-2 py-0.5 text-[10.5px] font-medium">{searching ? 'Searching…' : 'Search'}</span>
        </div>
        <div className="mt-2 text-[10.5px] text-white/35">Sources: OpenStreetMap · Wikidata · company websites</div>
        <ul className="mt-3 space-y-1.5">
          {ROWS.filter((r) => t >= r.at).map((r) => (
            <motion.li
              key={r.name}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              className="grid grid-cols-[1fr_auto] gap-x-2 rounded-lg border border-white/[0.07] bg-white/[0.04] px-2.5 py-2 text-[11px]"
            >
              <span className="truncate text-[12px] font-medium">{r.name}</span>
              <span
                className={cn(
                  'row-span-2 self-center rounded-full px-2 py-0.5 text-[10.5px] font-semibold tabular-nums',
                  r.score >= 70 ? 'bg-emerald-400/15 text-emerald-200' : r.score >= 50 ? 'bg-amber-400/15 text-amber-200' : 'bg-white/10 text-white/60',
                )}
              >
                {t >= r.at + 900 ? `Fit ${r.score}` : 'Researching'}
              </span>
              <span className="grid min-w-0 grid-cols-3 gap-2">
                <Cell v={r.site} />
                <Cell v={t >= r.at + 600 ? r.phone : null} />
                <Cell v={t >= r.at + 900 ? r.email : null} />
              </span>
            </motion.li>
          ))}
        </ul>
      </div>
    </DemoFrame>
  )
}
