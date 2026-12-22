import type { ReactNode } from 'react'
import { ArrowRight, BellRing, CalendarCheck, Check, FileCheck2, Inbox, Languages, PlugZap, Rocket, Search, Smartphone, Sparkles } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Accent } from '../components/GradientText'
import { Stagger, StaggerItem } from '../components/Reveal'
import { Section, SectionHeading } from '../components/Section'

/** What makes Lead Orbit fit Indian sales teams, as a bento grid. Every item here exists in the product today;
 * the small previews use made-up sample content. */

// ------------------------------------------------------------------ previews (decorative)

const SOURCES = ['JustDial', 'IndiaMART', '99acres', 'MagicBricks', 'Housing.com', 'Google Ads']

const portalsVisual = (
  <div className="flex flex-col items-start gap-4 sm:flex-row sm:items-center">
    <ul className="flex flex-wrap gap-1.5 sm:max-w-[16rem]">
      {SOURCES.map((s) => (
        <li key={s} className="rounded-full border bg-background px-2.5 py-1 text-xs font-medium text-muted-foreground">
          {s}
        </li>
      ))}
    </ul>
    <ArrowRight className="hidden size-4 shrink-0 text-primary sm:block" aria-hidden />
    <div className="w-full rounded-2xl border bg-background p-3 shadow-sm sm:w-auto sm:min-w-[11rem]">
      <div className="flex items-center justify-between gap-3 text-xs">
        <span className="font-semibold text-foreground">Ritika Shah</span>
        <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-800">99acres</span>
      </div>
      <div className="mt-1.5 text-[11px] text-muted-foreground">3BHK · Baner · new lead</div>
      <div className="mt-2 flex items-center gap-1 text-[11px] font-medium text-success">
        <Check className="size-3" aria-hidden /> Auto-reply sent
      </div>
    </div>
  </div>
)

const chatVisual = (
  <div className="space-y-2 text-[13px]">
    <div className="ml-auto w-fit max-w-[80%] rounded-2xl rounded-br-md bg-primary px-3 py-1.5 text-primary-foreground">Kal site visit ho sakta hai?</div>
    <div className="w-fit max-w-[85%] rounded-2xl rounded-bl-md border bg-background px-3 py-1.5 text-foreground">Haan ji! Subah 11 baje ya shaam 4 baje?</div>
    <ul className="flex flex-wrap gap-1.5 pt-2">
      {['हिन्दी', 'Hinglish', 'தமிழ்', 'తెలుగు', 'ಕನ್ನಡ', 'मराठी', 'বাংলা', 'العربية'].map((l) => (
        <li key={l} className="rounded-full bg-primary/[0.07] px-2.5 py-0.5 text-xs text-primary">
          {l}
        </li>
      ))}
    </ul>
  </div>
)

const aiVisual = (
  <div className="space-y-2 text-xs">
    {[
      ['A', 'Your Baner shortlist is ready'],
      ['B', 'Ritika, 3 homes match your budget'],
    ].map(([k, t], i) => (
      <div key={k} className={cn('flex items-center gap-2 rounded-xl border bg-background px-3 py-2', i === 1 && 'border-primary/40 ring-2 ring-primary/10')}>
        <span className="grid size-5 shrink-0 place-items-center rounded-md bg-muted text-[10px] font-bold text-muted-foreground">{k}</span>
        <span className="min-w-0 flex-1 truncate text-foreground">{t}</span>
        {i === 1 && <span className="shrink-0 rounded-full bg-primary px-2 py-0.5 text-[10px] font-semibold text-primary-foreground">Winner</span>}
      </div>
    ))}
  </div>
)

const prospectMini = (
  <div className="rounded-xl border bg-background p-3 text-[11.5px]">
    <div className="flex items-center justify-between gap-2">
      <span className="font-semibold text-foreground">Kite Interiors</span>
      <span className="rounded-full bg-success/15 px-2 py-0.5 text-[10px] font-semibold text-success">Good fit</span>
    </div>
    <div className="mt-1 text-muted-foreground">Interior design · Pune</div>
    <div className="mt-1 text-muted-foreground">
      Phone: <span className="italic">Not Found</span>
    </div>
  </div>
)

const setupMini = (
  <ul className="flex flex-wrap gap-1.5">
    {['Real estate', 'Education', 'Clinics', 'Agencies', 'Manufacturing', 'Local services', 'D2C'].map((i) => (
      <li key={i} className="rounded-full border bg-background px-2.5 py-0.5 text-[11.5px] text-muted-foreground">
        {i}
      </li>
    ))}
  </ul>
)

const CONSENT = ['Consent checkbox on every form', 'A record for every opt-in', '“Manage my data” page', 'Download or erase on request']

// ------------------------------------------------------------------ the grid

type Item = { icon: LucideIcon; title: string; text: string; span?: string; visual?: ReactNode; mini?: ReactNode }

const ITEMS: Item[] = [
  {
    icon: PlugZap,
    title: 'Leads from portals and ads',
    text: 'A webhook per source for JustDial, property portals, Google Ads, Zapier and Make. IndiaMART by push or automatic pull.',
    span: 'lg:col-span-2',
    visual: portalsVisual,
  },
  {
    icon: Languages,
    title: 'A chatbot that speaks Hinglish',
    text: 'Replies in Hindi, Hinglish and eight more Indian languages, or whatever the visitor writes. Cap its AI spend each month.',
    span: 'lg:col-span-2',
    visual: chatVisual,
  },
  { icon: CalendarCheck, title: 'Booking pages', text: 'Leads pick a slot for a site visit or demo, get reminders and reschedule on their own. Google Calendar sync.' },
  { icon: Inbox, title: 'One inbox', text: 'Website chats and email replies together. Follow-ups stop the moment a lead replies.' },
  { icon: BellRing, title: 'Instant replies and alerts', text: 'An automatic reply to every enquiry, and email and push alerts for new and hot leads.' },
  { icon: Smartphone, title: 'An app for the field', text: 'Install it on your phone. Reps move deals on a touch board and see only their own leads.' },
  { icon: Search, title: 'Find new customers', text: 'On Pro, find businesses by industry and city, researched from their own websites. No guesses.', mini: prospectMini },
  { icon: Rocket, title: 'Set up for your industry', text: 'Pick one of seven industries and get a pipeline, form, chatbot, booking page and workflows in one click.', mini: setupMini },
  {
    icon: Sparkles,
    title: 'Write with AI',
    text: 'Subject lines, rewrites and first drafts in English, Hindi or Hinglish. On Pro, A/B test subjects and send the winner.',
    span: 'lg:col-span-2',
    visual: aiVisual,
  },
]

/** A card with a soft light that follows the pointer, on the fill and on the border. */
export function GlowCard({ className, children }: { className?: string; children: ReactNode }) {
  const track = (e: React.PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    e.currentTarget.style.setProperty('--x', `${e.clientX - r.left}px`)
    e.currentTarget.style.setProperty('--y', `${e.clientY - r.top}px`)
  }
  return (
    <div
      onPointerMove={track}
      className={cn(
        'group relative h-full rounded-3xl bg-border p-px transition-shadow duration-300 hover:shadow-[0_24px_60px_-30px_rgb(79_70_229/0.45)]',
        '[background-image:radial-gradient(320px_circle_at_var(--x,50%)_var(--y,0%),rgb(129_140_248/0.9),transparent_45%)]',
        className,
      )}
    >
      <div className="relative h-full overflow-hidden rounded-[calc(1.5rem-1px)] bg-card">
        <div
          className="pointer-events-none absolute inset-0 opacity-0 transition-opacity duration-300 [background:radial-gradient(420px_circle_at_var(--x,50%)_var(--y,0%),rgb(99_102_241/0.08),transparent_45%)] group-hover:opacity-100"
          aria-hidden
        />
        <div className="relative flex h-full flex-col p-6 sm:p-7">{children}</div>
      </div>
    </div>
  )
}

function Head({ icon: Icon, title, text }: Pick<Item, 'icon' | 'title' | 'text'>) {
  return (
    <>
      <span className="flex size-10 items-center justify-center rounded-xl bg-primary/[0.08] text-primary ring-1 ring-inset ring-primary/15">
        <Icon className="size-[18px]" aria-hidden />
      </span>
      <h3 className="mt-5 text-[17px] font-semibold tracking-[-0.01em] text-foreground">{title}</h3>
      <p className="mt-2 text-[14.5px] leading-relaxed text-muted-foreground">{text}</p>
    </>
  )
}

export function Highlights() {
  return (
    <Section id="highlights" labelledBy="highlights-title" className="mk-white pb-10 sm:pb-12">
      <SectionHeading
        id="highlights-title"
        eyebrow="Built for how India sells"
        title={
          <>
            Every enquiry, <Accent>wherever it comes from.</Accent>
          </>
        }
        lead="Portals, ads and your website: Lead Orbit brings the leads in, answers in your customers’ language and keeps your team on top of every follow-up."
      />
      <Stagger className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4" gap={0.05}>
        {ITEMS.map((item) => (
          <StaggerItem key={item.title} className={cn(item.visual && 'sm:col-span-2', item.span)}>
            <GlowCard>
              <Head {...item} />
              {item.visual && <div className="mt-6 flex flex-1 items-end rounded-2xl bg-muted/50 p-4 sm:p-5">
                <div className="w-full">{item.visual}</div>
              </div>}
              {item.mini && <div className="mt-auto pt-6">{item.mini}</div>}
            </GlowCard>
          </StaggerItem>
        ))}
        <StaggerItem className="sm:col-span-2 lg:col-span-4">
          <GlowCard>
            <div className="flex h-full flex-col gap-6 sm:flex-row sm:items-center">
              <div className="sm:max-w-[20rem]">
                <Head icon={FileCheck2} title="DPDP-ready consent" text="Prove every opt-in and honour every data request, without a spreadsheet." />
              </div>
              <ul className="grid flex-1 gap-2 md:grid-cols-2">
                {CONSENT.map((c) => (
                  <li key={c} className="flex items-center gap-2.5 rounded-xl bg-muted/50 px-3 py-2 text-[13.5px] text-foreground">
                    <span className="grid size-5 shrink-0 place-items-center rounded-full bg-success/15 text-success">
                      <Check className="size-3" aria-hidden />
                    </span>
                    {c}
                  </li>
                ))}
              </ul>
            </div>
          </GlowCard>
        </StaggerItem>
      </Stagger>
    </Section>
  )
}
