import { BellRing, CalendarCheck, FileCheck2, Inbox, Languages, PlugZap, Rocket, Search, Sparkles, Smartphone } from 'lucide-react'
import { Accent } from '../components/GradientText'
import { Stagger, StaggerItem } from '../components/Reveal'
import { Section, SectionHeading } from '../components/Section'

/** What makes Lead Orbit fit Indian sales teams. Every item here exists in the product today. */
const ITEMS = [
  {
    icon: PlugZap,
    title: 'Leads from portals and ads',
    text: 'A webhook URL per source for JustDial, 99acres, MagicBricks, Housing.com, Google Ads lead forms, Zapier and Make. IndiaMART by push or automatic pull.',
  },
  {
    icon: Languages,
    title: 'A chatbot that speaks Hinglish',
    text: 'Replies in Hindi, Hinglish, Tamil, Telugu, Kannada, Malayalam, Marathi, Bengali, Gujarati or Punjabi, or in whatever the visitor writes. Cap its AI spend each month.',
  },
  {
    icon: CalendarCheck,
    title: 'Booking pages',
    text: 'Site visits, counselling sessions or appointments: leads pick a slot, get reminders, and cancel or reschedule on their own. Syncs with Google Calendar.',
  },
  {
    icon: Inbox,
    title: 'One inbox, no awkward follow-ups',
    text: 'Website chats and email replies in one unified inbox. Workflows stop following up the moment a lead replies.',
  },
  {
    icon: Sparkles,
    title: 'Write with AI',
    text: 'Subject lines, rewrites and first drafts in English, Hindi or Hinglish. On Pro, A/B test subject lines and send the winner automatically.',
  },
  {
    icon: BellRing,
    title: 'Instant replies and alerts',
    text: 'Every form enquiry can get an automatic reply email, and your team gets email alerts and push notifications for new and hot leads.',
  },
  {
    icon: Smartphone,
    title: 'An app for the field',
    text: 'Install Lead Orbit on your phone like an app, and move deals on a touch-friendly board. Sales reps see only their own leads.',
  },
  {
    icon: Search,
    title: 'Find new customers',
    text: 'On Pro, the Prospect finder searches open business data by industry and city, researches each company’s public website and scores the fit. Anything it can’t find says “Not Found”, never a guess.',
  },
  {
    icon: Rocket,
    title: 'Set up for your industry',
    text: 'Pick real estate, education, clinics, agencies, manufacturing, local services or D2C, and get a ready pipeline, fields, form, chatbot, booking page and workflows in one click.',
  },
  {
    icon: FileCheck2,
    title: 'DPDP-ready consent',
    text: 'Consent checkboxes on forms, a consent record for every opt-in, and a “Manage my data” page where people can see, download or erase their data.',
  },
]

export function Highlights() {
  return (
    <Section id="highlights" labelledBy="highlights-title">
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
      <Stagger className="mt-16 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5" gap={0.05}>
        {ITEMS.map(({ icon: Icon, title, text }) => (
          <StaggerItem key={title} className="rounded-3xl bg-[#f1f0fb] p-6 transition-colors hover:bg-[#ebe9fa] dark:bg-white/[0.04] dark:hover:bg-white/[0.06]">
            <span className="mb-6 flex size-11 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-violet-600 shadow-[0_10px_24px_-10px_rgb(99_102_241/0.8)]">
              <Icon className="size-5 text-white" aria-hidden />
            </span>
            <h3 className="text-[17px] font-medium tracking-[-0.01em]">{title}</h3>
            <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{text}</p>
          </StaggerItem>
        ))}
      </Stagger>
    </Section>
  )
}
