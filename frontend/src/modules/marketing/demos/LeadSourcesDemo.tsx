import { AnimatePresence, motion } from 'framer-motion'
import { BellRing } from 'lucide-react'
import { cn } from '@/lib/utils'
import { DemoFrame } from './DemoFrame'
import { useDemoClock } from './useDemoClock'

const LEADS = [
  { at: 600, source: 'JustDial', tone: 'bg-orange-400/15 text-orange-200', name: 'Kavya Shah', detail: 'Interior design · Andheri' },
  { at: 1900, source: 'IndiaMART', tone: 'bg-sky-400/15 text-sky-200', name: 'Shree Polymers', detail: '500 kg HDPE granules' },
  { at: 3200, source: '99acres', tone: 'bg-emerald-400/15 text-emerald-200', name: 'Rohan Mehta', detail: '2BHK · Baner · ₹85L' },
  { at: 4500, source: 'Google Ads', tone: 'bg-indigo-400/20 text-indigo-200', name: 'Ananya Rao', detail: 'MBA counselling · Pune' },
]

/** Leads from portals arriving in the CRM one by one, each tagged with its source, then an owner alert. */
export function LeadSourcesDemo({ className }: { className?: string }) {
  const { ref, t } = useDemoClock(9000, { staticAt: 6500 })
  const shown = LEADS.filter((l) => t >= l.at).reverse()
  return (
    <DemoFrame ref={ref} title="Lead sources · Incoming leads" className={className} testId="demo-lead-sources">
      <div className="relative min-h-[250px] pb-10">
        <div className="mb-3 flex flex-wrap gap-1.5">
          {LEADS.map((l) => (
            <span key={l.source} className={cn('rounded-full px-2 py-0.5 text-[10.5px] font-medium transition-opacity duration-500', l.tone, t >= l.at ? 'opacity-100' : 'opacity-40')}>
              {l.source}
            </span>
          ))}
        </div>
        <ul className="space-y-1.5">
          <AnimatePresence initial={false}>
            {shown.map((l) => (
              <motion.li
                key={l.name}
                layout
                initial={{ opacity: 0, y: -12, scale: 0.97 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                transition={{ type: 'spring', stiffness: 260, damping: 26 }}
                className="flex items-center gap-2.5 rounded-lg border border-white/[0.07] bg-white/[0.04] px-2.5 py-2"
              >
                <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-white/10 text-[10px] font-semibold text-white/75">
                  {l.name.split(' ').map((w) => w[0]).join('').slice(0, 2)}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[12px] font-medium">{l.name}</span>
                  <span className="block truncate text-[10.5px] text-white/45">{l.detail}</span>
                </span>
                <span className={cn('shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium', l.tone)}>{l.source}</span>
              </motion.li>
            ))}
          </AnimatePresence>
        </ul>
        <AnimatePresence>
          {t > 5300 && t < 8600 && (
            <motion.div
              initial={{ opacity: 0, y: 16 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 8 }}
              className="absolute inset-x-0 bottom-0 mx-auto flex w-fit max-w-full items-center gap-2 rounded-full border border-indigo-400/25 bg-[#1c1c34]/95 px-3 py-1.5 text-[12px] text-indigo-100 shadow-xl"
            >
              <BellRing className="size-3.5 shrink-0 text-indigo-300" />
              <span className="truncate">4 new leads · owners assigned · replies sent</span>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </DemoFrame>
  )
}
