import { useState, type ReactNode } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { Check, Clock3, FileCheck2, KeyRound, MailX, ShieldCheck, UserRoundCheck } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Accent } from '../components/GradientText'
import { Reveal, Stagger, StaggerItem } from '../components/Reveal'
import { Section, SectionHeading } from '../components/Section'
import { useVoiceLive } from '../pricing'
import { GlowCard } from './Highlights'

/** `voice`: live once AI calls are switched on (VOICE_ENABLED), "coming soon" until then. */
type Status = 'live' | 'soon' | 'voice'
type Region = {
  key: string
  tab: string
  laws: string
  title: string
  lead: string
  items: [string, Status][]
  proof: () => ReactNode
}

const REGIONS: Region[] = [
  {
    key: 'in',
    tab: 'India',
    laws: 'DPDP · TRAI · GST',
    title: 'Built for India’s rules',
    lead: 'Consent you can show on request, people in control of their own data, and invoices your accountant accepts.',
    items: [
      ['Email, lead forms, portal leads, AI chatbot, CRM and automation', 'live'],
      ['DPDP consent records with the wording, page and time of every opt-in', 'live'],
      ['A “Manage my data” page: people see, download or erase their data and withdraw consent', 'live'],
      ['GST tax invoices with CGST/SGST or IGST', 'live'],
      ['AI calls with TRAI calling hours and 140/160-series rules built in', 'voice'],
    ],
    proof: ConsentProof,
  },
  {
    key: 'ae',
    tab: 'UAE',
    laws: 'TDRA · PDPL',
    title: 'Ready for TDRA and PDPL',
    lead: 'Opt-in before marketing, one click to leave, and data rights under Federal Decree-Law 45/2021.',
    items: [
      ['Email, lead forms, AI chatbot (Arabic replies), CRM and automation', 'live'],
      ['Opt-in consent and one-click unsubscribe (TDRA rules)', 'live'],
      ['PDPL consent, export and erasure', 'live'],
      ['AED wallet; invoices with your TRN under the reverse charge', 'live'],
      ['AI calls with Cabinet Resolution 56/2024 rules built in', 'soon'],
    ],
    proof: UnsubscribeProof,
  },
  {
    key: 'us',
    tab: 'United States',
    laws: 'CAN-SPAM · TCPA',
    title: 'Ready for CAN-SPAM and TCPA',
    lead: 'Every email carries your postal address and a working unsubscribe; calling rules are ready for AI calls.',
    items: [
      ['Email, lead forms, AI chatbot, CRM and automation', 'live'],
      ['CAN-SPAM postal address and unsubscribe in every email', 'live'],
      ['GDPR-style export and erasure', 'live'],
      ['AI calls within TCPA calling windows in the recipient’s time zone', 'voice'],
      ['Caller identification and a press-9 opt-out on marketing calls', 'voice'],
    ],
    proof: FooterProof,
  },
]

const BASICS = [
  { icon: FileCheck2, title: 'Consent you can prove', text: 'Every opt-in stored with its wording, page, source and time.' },
  { icon: UserRoundCheck, title: 'Data rights', text: 'Export everything about a person, or erase them everywhere.' },
  { icon: KeyRound, title: 'Two-factor sign-in', text: 'Protect every account with an authenticator app.' },
  { icon: ShieldCheck, title: 'Audit log', text: 'Sensitive actions recorded with who did what, and when.' },
]

/** "The rules are built in": a tab per region (what is live and what is coming) beside a sample proof card. */
export function Compliance() {
  const [active, setActive] = useState(0)
  const reduce = useReducedMotion()
  const voiceLive = useVoiceLive()
  const r = REGIONS[active]!
  const Proof = r.proof
  return (
    <Section id="trust" labelledBy="trust-title" className="mk-tint">
      <SectionHeading
        id="trust-title"
        eyebrow="Compliance and security"
        title={
          <>
            The rules are <Accent>built in</Accent>, not bolted on.
          </>
        }
        lead="Lead Orbit checks consent, quiet hours and registrations before anything is sent, so your team can focus on the message."
      />

      <Reveal className="mt-10 flex justify-center">
        <div role="tablist" aria-label="Choose a region" className="inline-flex flex-wrap justify-center gap-1 rounded-full border bg-card p-1.5 shadow-card">
          {REGIONS.map((x, i) => (
            <button
              key={x.key}
              role="tab"
              id={`trust-tab-${x.key}`}
              aria-selected={i === active}
              aria-controls="trust-panel"
              onClick={() => setActive(i)}
              className={cn(
                'relative rounded-full px-4 py-2 text-sm font-medium transition-colors sm:px-5',
                i === active ? 'text-white' : 'text-muted-foreground hover:text-foreground',
              )}
            >
              {i === active && (
                <motion.span
                  layoutId="trust-pill"
                  className="absolute inset-0 rounded-full bg-gradient-to-r from-indigo-600 to-violet-600 shadow-[0_8px_24px_-8px_rgb(99_102_241/0.7)]"
                  transition={reduce ? { duration: 0 } : { type: 'spring', stiffness: 400, damping: 34 }}
                />
              )}
              <span className="relative">{x.tab}</span>
              <span className={cn('relative ml-2 hidden text-xs sm:inline', i === active ? 'text-white/70' : 'text-muted-foreground/70')}>{x.laws}</span>
            </button>
          ))}
        </div>
      </Reveal>

      <Reveal className="mt-8">
        <div
          id="trust-panel"
          role="tabpanel"
          aria-labelledby={`trust-tab-${r.key}`}
          className="grid overflow-hidden rounded-[2rem] border bg-card shadow-card lg:min-h-[470px] lg:grid-cols-[1.05fr_1fr]"
        >
          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={r.key}
              initial={reduce ? { opacity: 0 } : { opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={reduce ? { opacity: 0 } : { opacity: 0, y: -8 }}
              transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
              className="p-7 sm:p-10"
            >
              <h3 className="text-2xl font-medium tracking-[-0.02em] text-foreground sm:text-[1.75rem]">{r.title}</h3>
              <p className="mt-3 max-w-md text-[15px] leading-relaxed text-muted-foreground">{r.lead}</p>
              <ul className="mt-7 space-y-3.5">
                {r.items.map(([text, s]) => ({ text, status: s === 'voice' ? (voiceLive ? 'live' : 'soon') : s })).map(({ text, status }) => (
                  <li key={text} className="flex items-start gap-3 text-[15px] leading-snug text-foreground">
                    {status === 'live' ? (
                      <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-emerald-500/15 text-emerald-600 dark:text-emerald-400">
                        <Check className="size-3.5" strokeWidth={3} aria-hidden />
                      </span>
                    ) : (
                      <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-amber-500/15 text-amber-600 dark:text-amber-400">
                        <Clock3 className="size-3.5" aria-hidden />
                      </span>
                    )}
                    <span className={cn(status === 'soon' && 'text-muted-foreground')}>
                      {text}
                      {status === 'soon' && (
                        <span className="ml-2 inline-block rounded-full bg-amber-500/10 px-2 py-0.5 align-middle text-[10px] font-semibold uppercase tracking-wider text-amber-700 dark:text-amber-300">
                          Coming soon
                        </span>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </motion.div>
          </AnimatePresence>
          <div className="relative flex min-h-[320px] items-center justify-center overflow-hidden bg-[linear-gradient(135deg,#312e81,#4f46e5_45%,#7c3aed_75%,#a855f7)] p-6 sm:p-10">
            <div className="pointer-events-none absolute -right-24 -top-24 size-72 rounded-full bg-white/15 blur-3xl" aria-hidden />
            <div className="pointer-events-none absolute -bottom-28 -left-16 size-72 rounded-full bg-fuchsia-400/25 blur-3xl" aria-hidden />
            <AnimatePresence mode="wait" initial={false}>
              <motion.div
                key={r.key}
                initial={reduce ? { opacity: 0 } : { opacity: 0, y: 16, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={reduce ? { opacity: 0 } : { opacity: 0, y: -10, scale: 0.98 }}
                transition={{ duration: 0.4, ease: [0.22, 1, 0.36, 1] }}
                className="relative w-full max-w-sm"
                aria-hidden
              >
                <Proof />
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
      </Reveal>

      <Stagger className="mt-5 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
        {BASICS.map(({ icon: Icon, title, text }) => (
          <StaggerItem key={title}>
            <GlowCard>
              <span className="flex size-10 items-center justify-center rounded-xl bg-primary/[0.08] text-primary ring-1 ring-inset ring-primary/15">
                <Icon className="size-[18px]" aria-hidden />
              </span>
              <h3 className="mt-5 text-[16px] font-semibold tracking-[-0.01em] text-foreground">{title}</h3>
              <p className="mt-1.5 text-[14px] leading-relaxed text-muted-foreground">{text}</p>
            </GlowCard>
          </StaggerItem>
        ))}
      </Stagger>
    </Section>
  )
}

// ------------------------------------------------------------------ sample proof cards (illustrations)

function ProofCard({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="rounded-2xl bg-white p-5 text-left text-slate-900 shadow-[0_30px_60px_-20px_rgb(15_23_42/0.6)] dark:bg-[#15141f] dark:text-white">
      <div className="flex items-center justify-between">
        <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500 dark:text-white/50">{label}</span>
        <span className="rounded-full border border-slate-200 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:border-white/15 dark:text-white/40">Sample</span>
      </div>
      {children}
    </div>
  )
}

function Row({ k, v }: { k: string; v: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-t border-slate-100 py-2 text-[13px] first:border-t-0 dark:border-white/[0.06]">
      <span className="shrink-0 text-slate-500 dark:text-white/50">{k}</span>
      <span className="text-right font-medium">{v}</span>
    </div>
  )
}

function Badge({ children, tone = 'green' }: { children: ReactNode; tone?: 'green' | 'indigo' }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold',
        tone === 'green' ? 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300' : 'bg-indigo-500/12 text-indigo-700 dark:text-indigo-300',
      )}
    >
      {children}
    </span>
  )
}

function ConsentProof() {
  return (
    <ProofCard label="DPDP consent record">
      <div className="mt-4 rounded-xl bg-slate-50 p-3 text-[13px] italic leading-relaxed text-slate-600 dark:bg-white/[0.04] dark:text-white/70">
        “I agree to receive emails about courses and offers. I can withdraw this any time.”
      </div>
      <div className="mt-3">
        <Row k="Contact" v="Priya S." />
        <Row k="Purpose" v="Course updates by email" />
        <Row k="Captured on" v="/contact · lead form" />
        <Row k="Time" v="21 Dec 2026, 10:42 IST" />
        <Row k="Status" v={<Badge><Check className="size-3" strokeWidth={3} /> Consent active</Badge>} />
      </div>
      <div className="mt-3 flex items-center justify-between rounded-xl border border-dashed border-slate-200 px-3 py-2 text-[12px] text-slate-500 dark:border-white/15 dark:text-white/55">
        Manage my data <span className="font-semibold text-indigo-600 dark:text-indigo-300">View · Download · Erase</span>
      </div>
    </ProofCard>
  )
}

function UnsubscribeProof() {
  return (
    <ProofCard label="One-click unsubscribe">
      <div className="mt-4 flex items-center gap-3 rounded-xl bg-slate-50 p-3 dark:bg-white/[0.04]">
        <span className="flex size-9 items-center justify-center rounded-full bg-rose-500/12 text-rose-600 dark:text-rose-300">
          <MailX className="size-4" />
        </span>
        <div className="text-[13px] leading-snug">
          <div className="font-medium">Ahmed K. left your list</div>
          <div className="text-slate-500 dark:text-white/50">From the email’s unsubscribe button</div>
        </div>
      </div>
      <div className="mt-3">
        <Row k="Header" v={<code className="text-[11.5px]">List-Unsubscribe-Post</code>} />
        <Row k="Applied" v="Instantly, every list" />
        <Row k="Campaigns" v="Skipped from now on" />
        <Row k="Status" v={<Badge><Check className="size-3" strokeWidth={3} /> Suppressed</Badge>} />
      </div>
    </ProofCard>
  )
}

function FooterProof() {
  const voiceLive = useVoiceLive()
  return (
    <ProofCard label="Email footer">
      <div className="mt-4 space-y-2 rounded-xl bg-slate-50 p-4 dark:bg-white/[0.04]">
        <div className="h-2 w-11/12 rounded-full bg-slate-200 dark:bg-white/10" />
        <div className="h-2 w-4/5 rounded-full bg-slate-200 dark:bg-white/10" />
        <div className="h-2 w-2/3 rounded-full bg-slate-200 dark:bg-white/10" />
        <div className="mt-4 border-t border-slate-200 pt-3 text-center text-[11.5px] leading-relaxed text-slate-500 dark:border-white/10 dark:text-white/50">
          Brightline Dental · 120 Market St, Austin, TX 78701
          <br />
          <span className="font-medium text-indigo-600 underline dark:text-indigo-300">Unsubscribe</span> · Manage preferences
        </div>
      </div>
      <div className="mt-3">
        <Row k="Postal address" v={<Badge><Check className="size-3" strokeWidth={3} /> Included</Badge>} />
        <Row k="Unsubscribe" v={<Badge><Check className="size-3" strokeWidth={3} /> In every email</Badge>} />
        <Row k="Calling window" v={voiceLive ? <Badge><Check className="size-3" strokeWidth={3} /> On every AI call</Badge> : <Badge tone="indigo">With AI calls, soon</Badge>} />
      </div>
    </ProofCard>
  )
}
