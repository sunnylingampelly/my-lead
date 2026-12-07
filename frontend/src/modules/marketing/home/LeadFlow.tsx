import { useRef, type ReactNode } from 'react'
import { motion, useScroll, useSpring } from 'framer-motion'
import { Bell, Bot, CalendarCheck, CalendarClock, Check, ClipboardList, Handshake, Workflow } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Accent } from '../components/GradientText'
import { Section, SectionHeading } from '../components/Section'

const EASE = [0.22, 1, 0.36, 1] as const

function Card({ children }: { children: ReactNode }) {
  return <div className="rounded-2xl border bg-card p-4 text-[13px] shadow-card">{children}</div>
}

const STEPS = [
  {
    time: '21:02',
    icon: ClipboardList,
    product: 'Lead form',
    title: 'Priya fills in your form',
    text: 'She clicks an Instagram ad and requests a demo. A contact is created with the campaign, page and consent attached.',
    visual: (
      <Card>
        <div className="flex items-center justify-between gap-2">
          <span className="font-semibold">Priya Nair</span>
          <span className="rounded-full bg-success-soft px-2 py-0.5 text-[11px] font-medium text-success-strong">New lead</span>
        </div>
        <div className="mt-2 grid grid-cols-2 gap-1.5 text-[11.5px] text-muted-foreground">
          <span>utm: instagram</span>
          <span>page: /catering</span>
          <span>consent: recorded</span>
          <span>owner: Arjun</span>
        </div>
      </Card>
    ),
  },
  {
    time: '21:04',
    icon: Bot,
    product: 'AI chatbot',
    title: 'The assistant answers her question',
    text: 'She asks about delivery to Pune. The AI answers from your FAQ, offers your booking page, and saves a summary to her timeline.',
    visual: (
      <Card>
        <div className="space-y-1.5">
          <div className="ml-auto w-fit rounded-2xl rounded-br-sm bg-primary px-3 py-1.5 text-primary-foreground">Do you deliver to Pune?</div>
          <div className="w-fit max-w-[90%] rounded-2xl rounded-bl-sm bg-muted px-3 py-1.5">Yes, in 2 days. Want to pick a time for a tasting call?</div>
        </div>
      </Card>
    ),
  },
  {
    time: '21:06',
    icon: CalendarCheck,
    product: 'Booking page',
    title: 'She books the call herself',
    text: 'Priya picks Thursday 11:00 on your booking page. She gets a confirmation with a calendar invite, reminders a day and an hour before, and a link to reschedule.',
    visual: (
      <Card>
        <div className="flex items-center gap-2">
          <span className="flex size-7 items-center justify-center rounded-full bg-accent text-accent-foreground">
            <CalendarCheck className="size-3.5" aria-hidden />
          </span>
          <span className="font-medium">Tasting call · Thu 11:00</span>
          <span className="ml-auto rounded-full bg-success-soft px-2 py-0.5 text-[11px] font-medium text-success-strong">Confirmed</span>
        </div>
        <p className="mt-2 text-muted-foreground">Reminders 24 h and 1 h before · cancel or reschedule any time</p>
      </Card>
    ),
  },
  {
    time: '21:07',
    icon: Handshake,
    product: 'CRM',
    title: 'A deal opens in your pipeline',
    text: 'The booking opens a deal for Arjun, with the chat summary on the timeline. He gets a push notification on his phone.',
    visual: (
      <Card>
        <div className="flex items-end justify-between gap-2">
          <div className="min-w-0">
            <div className="truncate font-semibold">Chai & Co · office catering</div>
            <div className="text-[11.5px] text-muted-foreground">Proposal · Owner: Arjun</div>
          </div>
          <span className="flex items-center gap-1 text-[11.5px] text-muted-foreground">
            <Bell className="size-3.5" aria-hidden /> <CalendarClock className="size-3.5" aria-hidden /> Thu 11:00
          </span>
        </div>
        <div className="mt-2.5 h-1.5 overflow-hidden rounded-full bg-muted">
          <motion.div className="h-full origin-left rounded-full bg-primary" initial={{ scaleX: 0 }} whileInView={{ scaleX: 0.6 }} viewport={{ once: true }} transition={{ duration: 1.2, ease: EASE, delay: 0.3 }} />
        </div>
      </Card>
    ),
  },
  {
    time: 'Thu',
    icon: Workflow,
    product: 'Automation',
    title: 'Follow-ups run themselves',
    text: 'A workflow emails the menu, gives Arjun a task before the call, and stops following up the moment Priya replies. Her reply lands in the unified inbox.',
    visual: (
      <Card>
        <ul className="space-y-1.5">
          {['Email “Catering menu” sent', 'Task for Arjun at 10:45', 'Priya replied · follow-ups stopped'].map((s) => (
            <li key={s} className="flex items-center gap-2">
              <span className="flex size-4 items-center justify-center rounded-full bg-success-soft text-success-strong">
                <Check className="size-3" strokeWidth={3} aria-hidden />
              </span>
              {s}
            </li>
          ))}
        </ul>
      </Card>
    ),
  },
]

/** "How a lead flows": a scroll-driven storyline from form to workflow. */
export function LeadFlow() {
  const ref = useRef<HTMLOListElement>(null)
  const { scrollYProgress } = useScroll({ target: ref, offset: ['start 75%', 'end 55%'] })
  const fill = useSpring(scrollYProgress, { stiffness: 120, damping: 30, mass: 0.3 })
  return (
    <Section id="flow" labelledBy="flow-title" className="bg-muted/40">
      <SectionHeading
        id="flow-title"
        eyebrow="How a lead flows"
        title={
          <>
            From first click to <Accent>closed deal</Accent>, without a hand-off.
          </>
        }
        lead="One evening, one lead, five tools working together. Illustrative example; the names are made up."
      />
      <ol ref={ref} className="relative mx-auto mt-16 max-w-4xl">
        {/* The rail and its scroll-driven fill. */}
        <div className="absolute bottom-2 left-[19px] top-2 w-px bg-border md:left-1/2" aria-hidden />
        <motion.div className="absolute bottom-2 left-[19px] top-2 w-px origin-top bg-gradient-to-b from-indigo-500 via-violet-500 to-fuchsia-500 md:left-1/2" style={{ scaleY: fill }} aria-hidden />
        {STEPS.map((s, i) => {
          const right = i % 2 === 1
          return (
            <li key={s.title} className="relative grid grid-cols-[40px_1fr] gap-x-5 pb-14 last:pb-0 md:grid-cols-[1fr_40px_1fr] md:gap-x-10">
              <motion.span
                initial={{ scale: 0.8, opacity: 0.65 }}
                whileInView={{ scale: 1, opacity: 1 }}
                viewport={{ once: false, margin: '-45% 0px -45% 0px' }}
                transition={{ duration: 0.4, ease: EASE }}
                className="relative z-10 col-start-1 row-span-2 flex size-10 items-center justify-center rounded-full border-4 border-muted bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-lg shadow-indigo-500/30 md:col-start-2 md:row-start-1"
              >
                <s.icon className="size-4" aria-hidden />
              </motion.span>
              <motion.div
                initial={{ opacity: 0, x: right ? 24 : -24 }}
                whileInView={{ opacity: 1, x: 0 }}
                viewport={{ once: true, margin: '-15% 0px' }}
                transition={{ duration: 0.7, ease: EASE }}
                className={cn('col-start-2 min-w-0 md:row-start-1', right ? 'md:col-start-3' : 'md:col-start-1 md:text-right')}
              >
                <div className={cn('flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.14em] text-primary', !right && 'md:justify-end')}>
                  <span className="rounded-full bg-accent px-2 py-0.5 tabular-nums text-accent-foreground">{s.time}</span> {s.product}
                </div>
                <h3 className="mt-2 text-xl font-semibold tracking-tight sm:text-2xl">{s.title}</h3>
                <p className="mt-2 leading-relaxed text-muted-foreground">{s.text}</p>
              </motion.div>
              <motion.div
                initial={{ opacity: 0, y: 16 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, margin: '-15% 0px' }}
                transition={{ duration: 0.7, delay: 0.12, ease: EASE }}
                className={cn('col-start-2 mt-4 min-w-0 md:row-start-1 md:mt-0', right ? 'md:col-start-1' : 'md:col-start-3')}
              >
                {s.visual}
              </motion.div>
            </li>
          )
        })}
      </ol>
    </Section>
  )
}
