import { AnimatePresence, motion } from 'framer-motion'
import { Check, PlugZap, ShieldCheck } from 'lucide-react'
import { cn } from '@/lib/utils'
import { DemoFrame } from './DemoFrame'
import { progress, streamed, typed, useDemoClock } from './useDemoClock'

const ASK = 'Which deals in Proposal haven’t moved this week?'
const ANSWER = 'Three deals have been in Proposal for more than 7 days:'
const ASK2 = 'Add a follow-up call for Acme tomorrow at 10'
const DEALS = ['Acme renewal · ₹4,80,000 · 12 days', 'Lotus Clinic · ₹1,20,000 · 9 days', 'Nova School · ₹2,40,000 · 8 days']

/** A tool call badge, the way an AI chat shows that it used a connector. */
function ToolCall({ name, shown }: { name: string; shown: number }) {
  return (
    <div className="inline-flex w-fit items-center gap-1.5 rounded-md border border-white/10 bg-white/[0.04] px-2 py-1 text-[10.5px] text-white/65" style={{ opacity: shown }}>
      <PlugZap className="size-3 text-orange-300" /> Lead Orbit · {name}
    </div>
  )
}

/**
 * The Claude connector: someone asks Claude about their pipeline, Claude reads it from Lead Orbit, then asks
 * permission before creating a task. Sample data.
 */
export function ClaudeDemo({ className }: { className?: string }) {
  const { ref, t } = useDemoClock(14000, { staticAt: 13500 })
  const q1 = typed(ASK, t, 300, 35)
  const answering = t > 2600
  const q2 = t > 6200 ? typed(ASK2, t, 6200, 35) : ''
  const confirm = t > 8300
  const pressed = t > 9800
  const done = t > 10400
  return (
    <DemoFrame ref={ref} title="Claude · Lead Orbit connector" className={className} testId="demo-claude" bodyClassName="p-0 sm:p-0">
      <div className="flex min-h-[380px] flex-col justify-end gap-2.5 px-4 py-4 text-[12.5px] leading-snug sm:px-6">
        {q1 && <div className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-white/10 px-3 py-1.5">{q1}</div>}
        {answering && (
          <div className="flex max-w-[95%] flex-col gap-1.5">
            <ToolCall name="list_deals" shown={progress(t, 2600, 3000)} />
            <p className="text-white/85">{streamed(ANSWER, t, 3300, 90)}</p>
            <ul className="space-y-0.5 text-white/75">
              {DEALS.map((d, i) => (
                <li key={d} style={{ opacity: progress(t, 4200 + i * 350, 4600 + i * 350) }}>
                  • {d}
                </li>
              ))}
            </ul>
          </div>
        )}
        {q2 && <div className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-white/10 px-3 py-1.5">{q2}</div>}
        <AnimatePresence>
          {confirm && (
            <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="max-w-[95%] rounded-xl border border-orange-300/30 bg-white/[0.04]">
              <div className="flex items-center gap-2 border-b border-white/[0.07] px-3 py-2">
                <ShieldCheck className="size-3.5 text-orange-300" />
                <span className="font-medium">Lead Orbit wants to create a task</span>
                <span className={cn('ml-auto rounded-full px-1.5 py-0.5 text-[10px]', done ? 'bg-emerald-400/15 text-emerald-300' : 'bg-amber-400/15 text-amber-200')}>
                  {done ? 'Allowed' : 'Needs your OK'}
                </span>
              </div>
              <dl className="grid grid-cols-[64px_1fr] gap-x-2 gap-y-1 px-3 py-2 text-[11.5px]">
                <dt className="text-white/45">Task</dt>
                <dd>Call: follow up on the proposal</dd>
                <dt className="text-white/45">Deal</dt>
                <dd>Acme renewal</dd>
                <dt className="text-white/45">Due</dt>
                <dd>Tomorrow, 10:00</dd>
              </dl>
              {!done ? (
                <div className="flex gap-1.5 border-t border-white/[0.07] px-3 py-2 text-[11px]">
                  <span className={cn('rounded-md px-2 py-1 font-medium transition', pressed ? 'scale-95 bg-orange-200 text-orange-950' : 'bg-orange-500')}>Allow</span>
                  <span className="rounded-md px-2 py-1 text-white/60">Deny</span>
                </div>
              ) : (
                <div className="flex items-center gap-1.5 border-t border-white/[0.07] px-3 py-2 text-[11px] text-emerald-300">
                  <Check className="size-3" /> Task created in Lead Orbit, assigned to you
                </div>
              )}
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </DemoFrame>
  )
}
