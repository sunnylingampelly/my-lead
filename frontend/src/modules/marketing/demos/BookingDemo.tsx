import { AnimatePresence, motion } from 'framer-motion'
import { CalendarCheck, MousePointer2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { DemoFrame } from './DemoFrame'
import { useDemoClock } from './useDemoClock'

const DAYS = ['Thu 12', 'Fri 13', 'Sat 14']
const SLOTS: Record<string, { time: string; busy?: boolean }[]> = {
  'Thu 12': [{ time: '10:00', busy: true }, { time: '11:30' }, { time: '15:00' }],
  'Fri 13': [{ time: '10:00' }, { time: '12:00', busy: true }, { time: '16:30' }],
  'Sat 14': [{ time: '10:30' }, { time: '11:00' }, { time: '13:00', busy: true }],
}
const PICK = { day: 'Sat 14', time: '11:00' }

/** A visitor picks a free slot (Google Calendar busy times are greyed out), then confirmation and reminders. */
export function BookingDemo({ className }: { className?: string }) {
  const { ref, t } = useDemoClock(9000, { staticAt: 6800 })
  const day = t > 1400 ? 'Sat 14' : 'Thu 12'
  const hover = t > 2400 && t <= 3300
  const booked = t > 3300
  return (
    <DemoFrame ref={ref} title="Booking page · Site visit, Baner project" className={className} testId="demo-booking-pages">
      <div className="relative min-h-[250px]">
        <div className="grid grid-cols-3 gap-1.5">
          {DAYS.map((d) => (
            <div key={d} className={cn('rounded-lg border px-2 py-1.5 text-center text-[11px] font-medium transition-colors duration-300', d === day ? 'border-indigo-400/50 bg-indigo-500/15 text-white' : 'border-white/[0.07] text-white/50')}>
              {d}
            </div>
          ))}
        </div>
        <div className="mt-3 grid grid-cols-3 gap-1.5">
          {SLOTS[day].map((s) => {
            const picked = day === PICK.day && s.time === PICK.time
            return (
              <div
                key={day + s.time}
                className={cn(
                  'relative rounded-lg border px-2 py-2 text-center text-[12px] tabular-nums transition-colors duration-300',
                  s.busy ? 'border-white/[0.04] text-white/25 line-through' : 'border-white/[0.09] bg-white/[0.04]',
                  picked && (hover || booked) && 'border-emerald-400/50 bg-emerald-400/15 text-emerald-100',
                )}
              >
                {s.time}
                {picked && hover && (
                  <motion.span initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="absolute -bottom-3 right-3 text-white">
                    <MousePointer2 className="size-4 fill-white" />
                  </motion.span>
                )}
              </div>
            )
          })}
        </div>
        <p className="mt-2 text-[10.5px] text-white/35">Greyed-out times are busy in Google Calendar.</p>
        <ul className="mt-3 space-y-1.5">
          {[
            { at: 3600, text: 'Confirmed · Sat 14, 11:00 · invite sent' },
            { at: 4600, text: 'Host: Arjun (round-robin) · task created' },
            { at: 5600, text: 'Reminders queued · 1 day and 1 hour before' },
          ].map((r) => (
            <AnimatePresence key={r.text}>
              {booked && t >= r.at && (
                <motion.li initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} className="flex items-center gap-2 text-[11.5px] text-white/70">
                  <CalendarCheck className="size-3.5 shrink-0 text-emerald-300" />
                  <span className="truncate">{r.text}</span>
                </motion.li>
              )}
            </AnimatePresence>
          ))}
        </ul>
      </div>
    </DemoFrame>
  )
}
