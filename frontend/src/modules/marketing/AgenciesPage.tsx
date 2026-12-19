/**
 * /agencies: Lead Orbit for agencies. Everything described exists in the product (docs/AGENCY_MODEL.md); the price
 * is read live from /public/pricing (its `agency` catalogue). While agencies aren't open, the page asks people to
 * get in touch instead of showing a price.
 */
import { useState } from 'react'
import { motion } from 'framer-motion'
import { BarChart3, Building2, FileText, Globe2, KeyRound, LayoutTemplate, LogOut, Palette, Users, Wallet } from 'lucide-react'
import { appHref } from '@/lib/hosts'
import { Aurora } from './components/Aurora'
import { CtaLink } from './components/Buttons'
import { CurrencyToggle } from './components/CurrencyToggle'
import { FAQ } from './components/FAQ'
import { Accent } from './components/GradientText'
import { AgencyPlanCard, PlanCardSkeleton } from './components/PlanCard'
import { Stagger, StaggerItem } from './components/Reveal'
import { Section, SectionHeading } from './components/Section'
import { guessCurrency, money, usePublicPricing, type Currency } from './pricing'
import { usePageMeta } from './usePageMeta'

const EASE = [0.22, 1, 0.36, 1] as const

const FEATURES = [
  { icon: Building2, title: 'A workspace per client', text: "Each client gets their own forms, chatbot, CRM, campaigns and settings. Nothing of one client is ever visible in another's." },
  { icon: BarChart3, title: 'Every client on one screen', text: 'Leads, replies waiting, bookings, calls, deals won and spend this month for each client, with flags for the ones that need you.' },
  { icon: KeyRound, title: 'Client logins', text: "Invite your client to their own workspace. They see their leads, inbox, bookings and reports, never settings, billing or other clients. Client logins don't use team seats." },
  { icon: Wallet, title: 'One wallet, a budget per client', text: 'Usage is paid from your agency wallet. Give each client a monthly budget that alerts you at 80% or stops spending at 100%.' },
  { icon: LayoutTemplate, title: 'Templates', text: "Save a client's setup (pipelines, forms, chatbot, workflows) and start the next client from it, or from an industry setup pack." },
  { icon: FileText, title: 'Client reports', text: 'Weekly or monthly reports emailed to your client, with a link they can open without logging in.' },
  { icon: Palette, title: 'Your brand', text: 'Your logo, colours and name on the app, sign-in page, emails, forms and booking pages. No "Powered by" anywhere.' },
  { icon: Globe2, title: 'Your own address', text: 'Run the app on your own domain, like crm.youragency.com, with a free certificate. Your team and clients sign in there, with Google too.' },
  { icon: LogOut, title: 'Bill clients, or hand them over', text: "Turn a client's month into a quote with your markup and retainer, paid to your UPI. When a client leaves, hand them their workspace with everything in it." },
]

const FAQ_ITEMS = [
  {
    q: 'Who pays for usage: my agency or my clients?',
    a: 'Your agency. Every client workspace spends from your agency wallet, and the monthly statement shows what each client cost you by channel. Bill your clients yourself: "Bill client" makes a quote with your markup and retainer, paid straight to your UPI ID.',
  },
  {
    q: 'Can my clients see each other, or my agency’s own leads?',
    a: 'No. A client login opens only that client’s workspace, and only their leads, inbox, bookings and reports in it. They never see settings, billing, other clients or your team.',
  },
  {
    q: 'How does white label work?',
    a: 'Add your name, logo, colours and support email, then point a subdomain such as crm.youragency.com at us and add one DNS record to prove it is yours. The app, sign-in page and emails then carry your brand, and your people and clients sign in at your address.',
  },
  {
    q: 'What happens when a client leaves?',
    a: 'Hand the client over: they accept with their own account and the whole workspace moves to them with every contact, deal, conversation and setting. Your team loses access, and your wallet history for that client stays with you.',
  },
  {
    q: 'Can a business that already uses Lead Orbit bring us in?',
    a: 'Yes. The owner invites your agency from their workspace settings. When you accept, the workspace becomes one of your clients, and they keep a client login to it.',
  },
]

export function AgenciesPage() {
  usePageMeta(
    'Lead Orbit for agencies · Run every client’s leads under your own brand',
    'A workspace per client, client logins, budgets from one wallet, templates, scheduled client reports and white label with your own domain. Bill clients through UPI quotes and hand them over when they leave.',
  )
  const [currency, setCurrency] = useState<Currency>(guessCurrency)
  const q = usePublicPricing(currency)
  const d = q.data
  const agency = d?.agency
  const gst = currency === 'INR' && !!d?.gst_rate

  return (
    <>
      <section className="mk-ink relative overflow-hidden px-4 pb-20 pt-[7rem] text-center sm:px-6 sm:pb-28 sm:pt-[8.5rem]" aria-labelledby="agencies-title">
        <Aurora />
        <div className="relative mx-auto max-w-4xl">
          <motion.p initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="mb-6 inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1 text-[13px] font-medium text-white/75">
            <Users className="size-3.5" aria-hidden /> For marketing and lead-generation agencies
          </motion.p>
          <motion.h1
            id="agencies-title"
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.8, ease: EASE }}
            className="text-balance text-[2.5rem] font-semibold leading-[1.04] tracking-[-0.04em] text-white sm:text-[3.6rem]"
          >
            Run every client’s leads, <Accent tone="dark">under your own brand.</Accent>
          </motion.h1>
          <motion.p initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.8, delay: 0.1, ease: EASE }} className="mx-auto mt-6 max-w-2xl text-pretty text-lg text-white/65">
            One account for all your clients: a workspace for each, logins for them, a budget per client from one wallet, reports they actually read, and your logo
            and domain on all of it.
          </motion.p>
          <div className="mt-10 flex flex-col items-center justify-center gap-3 sm:flex-row">
            <CtaLink to={agency ? appHref('/register?agency=1') : '/contact'} variant="white" arrow>
              {agency ? 'Start as an agency' : 'Talk to us'}
            </CtaLink>
            <CtaLink to="#agency-pricing" variant="ghost-dark">
              See agency pricing
            </CtaLink>
          </div>
          {agency && (
            <p className="mt-6 text-sm text-white/55">
              {money(agency.base_price, currency)}/month with {agency.included_clients} clients, then {money(agency.extra_client_price, currency)} per client.
            </p>
          )}
        </div>
      </section>

      <Section id="features" labelledBy="agency-features-title">
        <SectionHeading
          id="agency-features-title"
          eyebrow="What you get"
          title={
            <>
              Built for running <Accent>many businesses at once.</Accent>
            </>
          }
        />
        <Stagger className="mt-14 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((f) => (
            <StaggerItem key={f.title}>
              <div className="h-full rounded-3xl border bg-card p-6 shadow-card">
                <span className="flex size-10 items-center justify-center rounded-2xl bg-primary/10 text-primary">
                  <f.icon className="size-5" aria-hidden />
                </span>
                <h3 className="mt-4 font-semibold">{f.title}</h3>
                <p className="mt-2 text-sm leading-6 text-muted-foreground">{f.text}</p>
              </div>
            </StaggerItem>
          ))}
        </Stagger>
      </Section>

      <Section id="agency-pricing" labelledBy="agency-pricing-title" className="bg-muted/40">
        <SectionHeading
          id="agency-pricing-title"
          eyebrow="Pricing"
          title={
            <>
              One plan, <Accent>priced per client.</Accent>
            </>
          }
          lead="Everything in Pro for every client, and usage from one wallet at Pro's discounted rates."
        />
        <div className="mt-8 flex justify-center">
          <CurrencyToggle value={currency} onChange={setCurrency} />
        </div>
        {agency ? (
          <AgencyPlanCard agency={agency} currency={currency} gst={gst} more={false} />
        ) : q.isLoading ? (
          <div className="mx-auto mt-6 max-w-6xl">
            <PlanCardSkeleton />
          </div>
        ) : (
          <p className="mx-auto mt-8 max-w-xl text-center text-muted-foreground">
            We are onboarding agencies one by one right now.{' '}
            <a href="/contact" className="font-medium text-primary hover:underline">
              Get in touch
            </a>{' '}
            and we’ll set you up.
          </p>
        )}
      </Section>

      <Section id="agency-faq" labelledBy="agency-faq-title">
        <div className="mx-auto max-w-3xl">
          <SectionHeading id="agency-faq-title" eyebrow="FAQ" title={<>Agencies ask, <Accent>we answer.</Accent></>} />
          <FAQ items={FAQ_ITEMS} className="mt-10" />
        </div>
      </Section>
    </>
  )
}
