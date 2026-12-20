import { CalendarCheck, Factory, GraduationCap, Mail, PlugZap, ShieldCheck, Sparkles, Users, Wallet, Workflow, Briefcase } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

/**
 * "Why teams choose Lead Orbit" (home/Testimonials.tsx), shown while there are no approved customer reviews.
 * These are not quotes: each card says what Lead Orbit does for a kind of business, and every claim is true of the
 * product today. Never attribute these to people.
 */
export interface Reason {
  who: string // the kind of business it helps
  what: string // the part of Lead Orbit
  text: string
  icon: LucideIcon
  href: string // where "See how it works" goes
}

export const REASONS: Reason[] = [
  {
    who: 'Real estate teams',
    what: 'Lead sources',
    text: 'Leads from 99acres, MagicBricks, Housing.com and JustDial land in one CRM with their source, and get an instant reply email.',
    icon: PlugZap,
    href: '/products/lead-sources',
  },
  {
    who: 'Coaching institutes',
    what: 'AI chatbot',
    text: 'The chatbot answers course and fee questions in Hindi, Hinglish, Tamil and more, late at night too, and captures the student’s details.',
    icon: GraduationCap,
    href: '/products/chatbot',
  },
  {
    who: 'Clinics',
    what: 'Booking pages',
    text: 'Patients pick a slot online, get reminders, and reschedule on their own, all synced with Google Calendar.',
    icon: CalendarCheck,
    href: '/products/booking-pages',
  },
  {
    who: 'Manufacturers & exporters',
    what: 'IndiaMART leads',
    text: 'IndiaMART enquiries come in automatically, so no buyer waits while someone copies leads out of a dashboard.',
    icon: Factory,
    href: '/products/lead-sources',
  },
  {
    who: 'Marketing agencies',
    what: 'Agency accounts',
    text: 'Run every client in its own workspace from one agency login, with a wallet budget for each client.',
    icon: Briefcase,
    href: '/agencies',
  },
  {
    who: 'D2C brands',
    what: 'Email campaigns',
    text: 'Build campaigns in a visual editor, A/B test subject lines on Pro, and see every open and click on the contact’s timeline.',
    icon: Mail,
    href: '/products/email',
  },
  {
    who: 'Sales teams',
    what: 'CRM',
    text: 'Reps see only their own leads and deals, and move them on a board that works on their phone.',
    icon: Users,
    href: '/products/crm',
  },
  {
    who: 'Local service businesses',
    what: 'Automation',
    text: 'Follow-ups go out on time and stop the moment a lead replies, so nobody gets an awkward reminder.',
    icon: Workflow,
    href: '/products/automation',
  },
  {
    who: 'Founders',
    what: 'Wallet pricing',
    text: 'No monthly fee on Starter: top up a wallet and pay only for the emails and AI replies you actually send.',
    icon: Wallet,
    href: '/pricing',
  },
  {
    who: 'Teams handling personal data',
    what: 'Compliance',
    text: 'Consent is recorded for every contact, and people can download or erase their own data. Ready for the DPDP Act.',
    icon: ShieldCheck,
    href: '/products/lead-forms',
  },
  {
    who: 'Busy owners',
    what: 'AI Team',
    text: 'Ask the AI assistant to create a task or prepare a report. It changes nothing until you confirm.',
    icon: Sparkles,
    href: '/products/ai-team',
  },
]
