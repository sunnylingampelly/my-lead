import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AnimatePresence, motion, useInView, useReducedMotion } from 'framer-motion'
import { ArrowRight } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Reveal } from '../components/Reveal'
import { Eyebrow } from '../components/Section'
import { AnalyticsDemo, AutomationDemo, BookingDemo, ChatDemo, CrmDemo, LeadSourcesDemo } from '../demos'
import type { ProductSlug } from '../products'

const EASE = [0.22, 1, 0.36, 1] as const
const STEP_SECONDS = 8

/** Everyday sales problems and the part of Lead Orbit that solves each one. Every answer exists in the product today. */
const PROBLEMS: { title: string; text: string; slug: ProductSlug; demo: typeof ChatDemo }[] = [
  {
    title: 'Leads scattered across portals and ads',
    text: 'JustDial, IndiaMART, 99acres, MagicBricks and Google Ads leads land in one CRM with their source, and get an instant reply.',
    slug: 'lead-sources',
    demo: LeadSourcesDemo,
  },
  {
    title: 'Visitors who leave without asking',
    text: 'An AI chatbot trained on your business answers in the visitor’s language, captures their details and hands over to your team.',
    slug: 'chatbot',
    demo: ChatDemo,
  },
  {
    title: 'Follow-ups that slip through the cracks',
    text: 'Journeys send the next email, create the task and alert the owner on time, and stop the moment a lead replies.',
    slug: 'automation',
    demo: AutomationDemo,
  },
  {
    title: 'Deals tracked in spreadsheets',
    text: 'Pipelines, owners, tasks and every touchpoint on one timeline, with a board your reps can use on their phone.',
    slug: 'crm',
    demo: CrmDemo,
  },
  {
    title: 'Demos and site visits that never get booked',
    text: 'Booking pages let leads pick a slot, get reminders, and reschedule on their own, synced with Google Calendar.',
    slug: 'booking-pages',
    demo: BookingDemo,
  },
  {
    title: 'Not knowing which channel pays off',
    text: 'Forms, chat and email in one report, with spend and conversion side by side.',
    slug: 'analytics',
    demo: AnalyticsDemo,
  },
]

/** "The problems Lead Orbit solves": a vertical tab list on the left and the matching product demo on the right. */
export function Problems() {
  const [active, setActive] = useState(0)
  const [hover, setHover] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const inView = useInView(ref, { amount: 0.35 })
  const reduce = useReducedMotion()
  const auto = inView && !reduce && !hover
  const Demo = PROBLEMS[active].demo

  return (
    <section id="solves" aria-labelledby="solves-title" className="mk-tint relative scroll-mt-20 px-4 py-16 sm:px-6 sm:py-20">
      <div className="mx-auto max-w-6xl">
        <Reveal>
          <Eyebrow>What Lead Orbit solves</Eyebrow>
          <h2 id="solves-title" className="max-w-3xl text-balance text-4xl font-medium leading-[1.05] tracking-[-0.035em] text-foreground sm:text-[3.25rem]">
            The problems sales teams trust Lead Orbit to solve
          </h2>
        </Reveal>
        <div ref={ref} className="mt-10 grid grid-cols-1 gap-8 lg:mt-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)] lg:gap-14" onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
          <div role="tablist" aria-label="Problems Lead Orbit solves" aria-orientation="vertical" className="border-b">
            {PROBLEMS.map((p, i) => {
              const on = i === active
              return (
                <div key={p.slug} className={cn('relative border-t transition-colors duration-300', on && 'bg-card shadow-[0_24px_60px_-40px_rgb(79_70_229/0.45)]')}>
                  {on && (
                    <span className="absolute inset-x-0 -top-px h-0.5 overflow-hidden bg-border" aria-hidden>
                      {auto ? (
                        <motion.span
                          key={`${active}-run`}
                          className="block h-full origin-left bg-gradient-to-r from-indigo-500 to-violet-500"
                          initial={{ scaleX: 0 }}
                          animate={{ scaleX: 1 }}
                          transition={{ duration: STEP_SECONDS, ease: 'linear' }}
                          onAnimationComplete={() => setActive((a) => (a + 1) % PROBLEMS.length)}
                        />
                      ) : (
                        <span className="block h-full w-1/4 bg-gradient-to-r from-indigo-500 to-violet-500" />
                      )}
                    </span>
                  )}
                  <button
                    id={`solves-tab-${p.slug}`}
                    role="tab"
                    type="button"
                    aria-selected={on}
                    aria-controls="solves-panel"
                    onClick={() => setActive(i)}
                    className={cn(
                      'block w-full px-5 text-left text-lg leading-snug transition-colors sm:px-6 sm:text-xl',
                      on ? 'pt-6 font-medium text-foreground' : 'py-6 text-muted-foreground hover:text-foreground',
                    )}
                  >
                    {p.title}
                  </button>
                  <AnimatePresence initial={false}>
                    {on && (
                      <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: 'auto', opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.35, ease: EASE }}
                        className="overflow-hidden"
                      >
                        <div className="px-5 pb-6 pt-2 sm:px-6">
                          <p className="max-w-md text-[15px] leading-relaxed text-muted-foreground">{p.text}</p>
                          <Link to={`/products/${p.slug}`} className="group mt-4 inline-flex items-center gap-1.5 text-[15px] font-medium text-primary">
                            See how it works
                            <ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5" aria-hidden />
                          </Link>
                          {/* Phones and tablets: the demo opens inside the tab, next to its text. */}
                          <div className="mt-6 overflow-hidden rounded-2xl bg-[linear-gradient(140deg,#1e1b4b_0%,#3730a3_45%,#6366f1_100%)] p-3 sm:p-6 lg:hidden">
                            <Demo />
                          </div>
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>
              )
            })}
          </div>
          <div
            id="solves-panel"
            role="tabpanel"
            aria-labelledby={`solves-tab-${PROBLEMS[active].slug}`}
            className="relative hidden min-h-[420px] items-center overflow-hidden rounded-[1.75rem] lg:flex bg-[linear-gradient(140deg,#1e1b4b_0%,#3730a3_45%,#6366f1_80%,#a5b4fc_100%)] p-5 sm:p-10 lg:sticky lg:top-28 lg:self-start lg:min-h-[540px]"
          >
            <div className="pointer-events-none absolute -right-24 -top-24 size-80 rounded-full bg-white/20 blur-3xl" aria-hidden />
            <div className="pointer-events-none absolute -bottom-32 -left-16 size-80 rounded-full bg-violet-400/30 blur-3xl" aria-hidden />
            <div className="relative w-full">
              <AnimatePresence mode="wait" initial={false}>
                <motion.div key={active} initial={{ opacity: 0, y: 14, scale: 0.985 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -10, scale: 0.985 }} transition={{ duration: 0.35, ease: EASE }}>
                  <Demo />
                </motion.div>
              </AnimatePresence>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}
