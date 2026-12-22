import { AnimatePresence, motion } from 'framer-motion'
import { Check, CheckCheck, UserRoundCheck, Workflow } from 'lucide-react'
import { WhatsAppIcon } from '@/components/icons/WhatsAppIcon'
import { cn } from '@/lib/utils'
import { DemoFrame } from './DemoFrame'
import { streamed, useDemoClock } from './useDemoClock'

type Msg = { id: string; who: 'them' | 'us'; text: string; at: number; stream?: boolean; template?: string; readAt?: number }

const SCRIPT: Msg[] = [
  {
    id: 't1',
    who: 'us',
    template: 'Site visit reminder',
    text: 'Hi Priya, your site visit at Green Meadows, Baner is tomorrow at 11 am. Reply YES to confirm or RESCHEDULE to pick another time.',
    at: 400,
    readAt: 2200,
  },
  { id: 'r1', who: 'them', text: 'YES. Can I bring my parents too?', at: 3300 },
  { id: 'a1', who: 'us', text: 'Of course! I’ve added two guests. See you at 11, and here’s the location pin 📍', at: 5200, stream: true, readAt: 7600 },
  { id: 'r2', who: 'them', text: 'Thank you 🙏', at: 8000 },
]

function Ticks({ read }: { read: boolean }) {
  return read ? <CheckCheck className="inline size-3.5 text-sky-400" aria-label="Read" /> : <Check className="inline size-3.5 text-white/50" aria-label="Sent" />
}

/** A WhatsApp chat in the shared inbox: a template reminder is read, the lead replies, the team answers and a journey reacts. */
export function WhatsAppDemo({ className }: { className?: string }) {
  const { ref, t } = useDemoClock(12000, { staticAt: 10000 })
  const visible = SCRIPT.filter((m) => t >= m.at)
  return (
    <DemoFrame ref={ref} title="Lead Orbit · WhatsApp inbox" className={className} testId="demo-whatsapp" bodyClassName="p-0 sm:p-0">
      <div className="flex items-center gap-3 border-b border-white/[0.07] bg-[#0f1f1a] px-4 py-3">
        <span className="flex size-8 items-center justify-center rounded-full bg-emerald-500/20 text-[12px] font-semibold text-emerald-200">PS</span>
        <div className="min-w-0 flex-1">
          <div className="text-[13px] font-semibold">Priya Sharma</div>
          <div className="truncate text-[11px] text-white/45">Lead · Baner 2BHK · Owner: Arjun</div>
        </div>
        <WhatsAppIcon className="size-5" aria-hidden />
      </div>
      <div className="flex h-[300px] flex-col justify-end gap-2 overflow-hidden bg-[#0b1411] px-4 py-3 text-[13px] leading-snug">
        <AnimatePresence initial={false}>
          {visible.map((m) => {
            const text = m.stream ? streamed(m.text, t, m.at, 60) : m.text
            return (
              <motion.div
                key={m.id}
                layout="position"
                initial={{ opacity: 0, y: 10, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0 }}
                transition={{ type: 'spring', stiffness: 380, damping: 30 }}
                className={cn(
                  'w-fit max-w-[85%] rounded-xl px-3 py-2',
                  m.who === 'us' ? 'ml-auto rounded-tr-sm bg-[#005c4b] text-white' : 'rounded-tl-sm bg-white/[0.08] text-white/90',
                )}
              >
                {m.template && <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-emerald-200/80">Template · {m.template}</div>}
                {text}
                {m.who === 'us' && (
                  <span className="ml-2 inline-flex translate-y-0.5 items-center">
                    <Ticks read={m.readAt !== undefined && t >= m.readAt} />
                  </span>
                )}
              </motion.div>
            )
          })}
          {t > 9000 && (
            <motion.div
              key="journey"
              layout="position"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px]"
            >
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-400/15 px-2 py-1 font-medium text-emerald-300">
                <Workflow className="size-3" /> Journey · Replied → visit confirmed
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-white/[0.07] px-2 py-1 text-white/70">
                <UserRoundCheck className="size-3" /> Deal moved to Site visit
              </span>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
      <div className="border-t border-white/[0.07] bg-[#0f1f1a] px-4 py-3">
        <div className="flex h-9 items-center justify-between rounded-full border border-white/10 bg-black/20 px-3 text-[12px] text-white/35">
          <span>Type a message…</span>
          <span className="text-[10px] text-emerald-300/70">Reply window open · 23 h</span>
        </div>
      </div>
    </DemoFrame>
  )
}
