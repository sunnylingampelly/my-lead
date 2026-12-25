/**
 * The Lead Orbit products, as shown on the marketing site: menu entries, home bento cards and the
 * content of each /products/:slug page. Everything described here exists in the product. Prices are
 * never written here; the pricing snippet names the rate and limit keys to read from /public/pricing.
 */
import {
  BarChart3,
  Bot,
  Briefcase,
  Building2,
  CalendarCheck,
  ClipboardList,
  Factory,
  GraduationCap,
  Handshake,
  Mail,
  PhoneCall,
  PlugZap,
  Radar,
  ShoppingBag,
  Sparkles,
  Stethoscope,
  Workflow,
  type LucideIcon,
} from 'lucide-react'
import { WhatsAppIcon } from '@/components/icons/WhatsAppIcon'
import type { FaqItem } from './components/FAQ'
import type { LimitKey, RateKey } from './pricing'

export type ProductSlug =
  | 'lead-forms'
  | 'lead-sources'
  | 'chatbot'
  | 'email'
  | 'whatsapp'
  | 'voice'
  | 'crm'
  | 'booking-pages'
  | 'prospect-finder'
  | 'automation'
  | 'analytics'
  | 'ai-team'
  | 'claude'

export type MiniVisual =
  | { kind: 'chips'; items: string[] }
  | { kind: 'checks'; items: string[] }
  | { kind: 'steps'; items: string[] }
  | { kind: 'bars'; items: { label: string; value: number }[] }
  | { kind: 'code'; lines: string[] }
  | { kind: 'chat'; lines: { who: 'them' | 'us'; text: string }[]; tag?: string }

export interface Feature {
  title: string
  text: string
  bullets: string[]
  visual: MiniVisual
}

export interface UseCase {
  industry: string
  icon: LucideIcon
  text: string
}

export interface Product {
  slug: ProductSlug
  name: string
  /** One line for the menu, footer and cards. */
  line: string
  icon: LucideIcon
  /** Not available yet: shown with a "Coming soon" badge, no live price and no sign-up pitch. */
  soon?: boolean
  meta: { title: string; description: string }
  hero: { eyebrow: string; title: [string, string, string?]; subhead: string }
  features: Feature[]
  related: { slug: ProductSlug; text: string }[]
  useCases: UseCase[]
  compliance: { title: string; text: string }[]
  /** `free`: nothing to pay on any plan, so the page shows the note alone. */
  pricing: { rates?: { key: RateKey; label: string; unit: string }[]; limits?: { key: LimitKey; label: string }[]; note: string; free?: boolean }
  /** `voice`: the answer to show instead while AI calls are switched off (withVoice()). */
  faq: (FaqItem & { voice?: string })[]
}

const RE: Pick<UseCase, 'industry' | 'icon'> = { industry: 'Real estate', icon: Building2 }
const EDU: Pick<UseCase, 'industry' | 'icon'> = { industry: 'Education', icon: GraduationCap }
const D2C: Pick<UseCase, 'industry' | 'icon'> = { industry: 'D2C brands', icon: ShoppingBag }
const CLINIC: Pick<UseCase, 'industry' | 'icon'> = { industry: 'Clinics', icon: Stethoscope }
const AGENCY: Pick<UseCase, 'industry' | 'icon'> = { industry: 'Agencies', icon: Briefcase }
const MFG: Pick<UseCase, 'industry' | 'icon'> = { industry: 'Manufacturers & exporters', icon: Factory }

export const PRODUCTS: Product[] = [
  {
    slug: 'lead-forms',
    name: 'Lead forms',
    line: 'Forms, plus leads from JustDial, IndiaMART, property portals and Google Ads, in your CRM.',
    icon: ClipboardList,
    meta: {
      title: 'Lead forms · Lead Orbit',
      description: 'Build inline, popup, slide-in and hosted lead forms with UTM capture, an instant auto-reply and DPDP consent records, and pull in leads from JustDial, IndiaMART, 99acres, MagicBricks, Housing.com and Google Ads. Every lead lands in your CRM.',
    },
    hero: {
      eyebrow: 'Lead forms',
      title: ['Forms that turn visitors into ', 'leads you can call', ' in minutes.'],
      subhead:
        'Design a form, paste one line of code, and every submission arrives in your contacts with its source page, UTM tags and consent. Leads from JustDial, IndiaMART, property portals and Google Ads land in the same place, ready for a follow-up workflow.',
    },
    features: [
      {
        title: 'Four ways to show up',
        text: 'Embed a form in a page, open it as a popup on scroll, delay or exit intent, slide it in from the corner, or share a hosted link in ads and bios.',
        bullets: ['Shown once per visitor, never on every page view', 'Matches your brand colours and fonts', 'One snippet for every form on the site'],
        visual: { kind: 'chips', items: ['Inline', 'Popup', 'Slide-in', 'Hosted link', 'Exit intent', 'Scroll 50%'] },
      },
      {
        title: 'Know where every lead came from',
        text: 'Hidden fields capture UTM tags and the page a visitor was on, so your reports show which campaign, ad or post brought each lead in.',
        bullets: ['UTM source, medium and campaign', 'Landing page and referrer', 'Works with any ad platform link'],
        visual: { kind: 'code', lines: ['utm_source   = instagram', 'utm_campaign = diwali_offer', 'page         = /menu/catering', 'consent      = ✓ recorded 21:02'] },
      },
      {
        title: 'Leads from portals and ads, too',
        text: 'Each lead source gets its own webhook URL for JustDial, 99acres, MagicBricks, Housing.com, Google Ads lead forms, or anything you connect through Zapier or Make. IndiaMART leads can be pushed to you or pulled automatically with your CRM key.',
        bullets: ['A webhook URL per source, with field mapping', 'IndiaMART push, or automatic pull every few minutes', 'A lead-source report shows which source wins deals'],
        visual: { kind: 'chips', items: ['JustDial', 'IndiaMART', '99acres', 'MagicBricks', 'Housing.com', 'Google Ads', 'Zapier / Make'] },
      },
      {
        title: 'Clean data, no bots',
        text: 'Spam protection, allowed domains and double opt-in keep junk out of your list, and every submission is checked before it becomes a contact.',
        bullets: ['Spam and bot filtering', 'Only runs on the domains you allow', 'Double opt-in when you need proof'],
        visual: { kind: 'checks', items: ['Spam check passed', 'Domain allowed', 'Email confirmed (double opt-in)', 'Consent stored with wording'] },
      },
      {
        title: 'Straight into a follow-up',
        text: 'A submission can email the person an instant auto-reply, create a contact, open a deal, assign an owner and start a workflow, so nobody has to copy leads out of an inbox. Your team gets an email alert and a push notification.',
        bullets: ['Instant auto-reply email to the enquirer', 'Round-robin owner assignment', 'Email alerts and push notifications for your team'],
        visual: { kind: 'steps', items: ['Form submitted', 'Auto-reply sent', 'Owner alerted', 'Call task'] },
      },
    ],
    related: [
      { slug: 'crm', text: 'Each submission becomes a contact and, if you like, a deal with an owner.' },
      { slug: 'automation', text: 'Start a journey the moment a form is submitted.' },
      { slug: 'lead-sources', text: 'Bring in JustDial, IndiaMART, property portal and Google Ads leads next to your form leads.' },
    ],
    useCases: [
      { ...RE, text: 'A site-visit form on each project page, with the project captured in a hidden field and the lead routed to that site’s sales team.' },
      { ...EDU, text: 'An admissions enquiry form with course and city fields, feeding a counsellor pipeline and a brochure email.' },
      { ...D2C, text: 'An exit-intent popup that trades a first-order discount for an email address, with double opt-in for marketing.' },
      { ...CLINIC, text: 'A hosted appointment-request link for Instagram and Google profiles, with a confirmation email sent straight away.' },
      { ...AGENCY, text: 'Separate forms and branding for every client, each in its own application, with reports per campaign.' },
    ],
    compliance: [
      { title: 'Consent with evidence', text: 'Consent checkboxes per channel, and each opt-in stored as a DPDP consent record with the exact wording, page, time and source, so you can prove it later.' },
      { title: 'Double opt-in', text: 'Ask people to confirm their email before they receive marketing, where your market expects it.' },
      { title: '“Manage my data” page', text: 'Leads can verify their email, see and download their data, withdraw consent and ask for correction or erasure, under the DPDP Act, the UAE PDPL and GDPR.' },
    ],
    pricing: {
      limits: [{ key: 'lead_forms', label: 'Lead forms' }, { key: 'lead_sources', label: 'Lead sources (portals and ads)' }, { key: 'contacts', label: 'Contacts' }],
      note: 'Lead forms and lead sources are free to use. There is no charge per lead; auto-reply emails are charged like any email.',
    },
    faq: [
      { q: 'Do I need a developer to add a form?', a: 'No. Copy one line of code into your site (or your website builder’s custom code box) and every form you publish appears where you choose. Hosted forms need no code at all.' },
      { q: 'Can a form create a deal in the CRM?', a: 'Yes. A submission can create or update the contact, open a deal in a pipeline, assign an owner round-robin and start a workflow.' },
      { q: 'How do you stop spam submissions?', a: 'Forms run only on the domains you allow, submissions are checked for bots and spam, and you can require double opt-in for email marketing.' },
      { q: 'Can leads from JustDial, IndiaMART or 99acres come in automatically?', a: 'Yes. Add a lead source and paste its webhook URL into JustDial, 99acres, MagicBricks, Housing.com, Google Ads lead forms, Zapier or Make. For IndiaMART you can use push, or add your CRM key and Lead Orbit pulls new leads automatically.' },
      { q: 'Is there a limit on submissions?', a: 'No. Starter includes a set number of forms and Pro has unlimited forms; submissions themselves are not charged.' },
    ],
  },
  {
    slug: 'lead-sources',
    name: 'Lead sources',
    line: 'JustDial, IndiaMART, 99acres, MagicBricks, Housing.com and Google Ads leads, straight into your CRM.',
    icon: PlugZap,
    meta: {
      title: 'Lead sources: JustDial, IndiaMART, 99acres and Google Ads leads in your CRM · Lead Orbit',
      description: 'Connect JustDial, IndiaMART, 99acres, MagicBricks, Housing.com, Google Ads lead forms, Zapier and Make to Lead Orbit. Every portal lead lands in your CRM within seconds, without duplicates, with an instant reply and an owner.',
    },
    hero: {
      eyebrow: 'Lead sources',
      title: ['Every portal lead in ', 'one CRM', ', within seconds.'],
      subhead:
        'Stop copying leads out of JustDial, IndiaMART and property portal emails. Give each source its own link and Lead Orbit turns every enquiry into a contact with its source, sends a reply and alerts the right person.',
    },
    features: [
      {
        title: 'A link for every portal',
        text: 'Add a lead source, pick the portal and paste its webhook URL where the portal asks for one. Names, phones, emails, cities and messages are matched to your fields automatically, whatever the portal calls them.',
        bullets: ['JustDial, 99acres, MagicBricks, Housing.com and IndiaMART', 'Google Ads lead forms, with their key checked', 'Anything else through Zapier, Make or a plain webhook'],
        visual: { kind: 'chips', items: ['JustDial', 'IndiaMART', '99acres', 'MagicBricks', 'Housing.com', 'Google Ads', 'Zapier / Make'] },
      },
      {
        title: 'IndiaMART, pushed or pulled',
        text: 'Use IndiaMART’s push API, or add your IndiaMART CRM key and Lead Orbit pulls new enquiries for you every few minutes. Leads IndiaMART sends twice are only added once.',
        bullets: ['Automatic pull every few minutes', '“Pull now” when you can’t wait', 'Duplicates skipped by IndiaMART’s own enquiry id'],
        visual: { kind: 'steps', items: ['Buyer enquires', 'Pulled from IndiaMART', 'Contact created', 'Owner alerted'] },
      },
      {
        title: 'Clean contacts, not a messy inbox',
        text: 'Indian mobile numbers are cleaned into one format whatever way they were typed, existing contacts are updated instead of duplicated, and anything that doesn’t fit a field is kept in a note so no detail is lost.',
        bullets: ['+91 numbers in one format', 'Existing contacts updated, never duplicated', 'Every lead tagged with its source'],
        visual: { kind: 'code', lines: ['source  = 99acres', 'name    = Rohan Mehta', 'phone   = +91 98200 12345', 'note    = 2BHK, Baner, ₹85L budget'] },
      },
      {
        title: 'See it work before you go live',
        text: 'Send a test lead from the lead source page, and check the delivery log to see every lead that arrived, what it became, and why any were turned away.',
        bullets: ['One-click test lead', 'Delivery log for every source', 'A lead-source report showing which source wins deals'],
        visual: { kind: 'checks', items: ['Test lead received', 'JustDial · 12 leads today', 'IndiaMART · last pull 2 min ago', '99acres → 3 deals won this month'] },
      },
    ],
    related: [
      { slug: 'automation', text: 'Start a workflow when a lead arrives from a particular source.' },
      { slug: 'crm', text: 'Assign portal leads round-robin and track them through your pipeline.' },
      { slug: 'lead-forms', text: 'Your own website forms land in the same place, with the same follow-up.' },
    ],
    useCases: [
      { ...RE, text: '99acres, MagicBricks and Housing.com enquiries for each project, routed to that site’s sales team within seconds.' },
      { ...MFG, text: 'IndiaMART buy leads pulled automatically, with a quotation follow-up task for the right salesperson.' },
      { ...EDU, text: 'Google Ads lead form enquiries for each course, with a brochure email sent straight away.' },
      { ...CLINIC, text: 'JustDial enquiries for treatments, answered with an appointment booking link.' },
      { ...AGENCY, text: 'Separate lead sources for every client’s campaigns, each in its own application.' },
    ],
    compliance: [
      { title: 'Source on every contact', text: 'Each contact records which source it came from and when, so you can show where you got someone’s details.' },
      { title: 'Protected links', text: 'Every source has its own secret link that you can pause or change at any time. Google Ads deliveries must carry your key.' },
      { title: 'Consent and erasure', text: 'Portal leads get the same DPDP consent records, export and erasure as every other contact.' },
    ],
    pricing: {
      limits: [{ key: 'lead_sources', label: 'Lead sources' }, { key: 'contacts', label: 'Contacts' }],
      note: 'Lead sources are free to use: there is no charge per lead. Auto-reply emails are charged like any email.',
    },
    faq: [
      { q: 'Which portals can I connect?', a: 'JustDial, IndiaMART, 99acres, MagicBricks, Housing.com and Google Ads lead forms have ready presets. Anything that can send a webhook, or that Zapier or Make support, can be connected too.' },
      { q: 'Do I need a developer?', a: 'No. Copy the source’s link into the portal’s lead settings, or ask your portal account manager to add it. For IndiaMART pull, paste your CRM key.' },
      { q: 'What if the same lead arrives twice?', a: 'The contact is matched by email or phone and updated, not duplicated. IndiaMART leads are also matched by IndiaMART’s own enquiry id.' },
      { q: 'Can different sources go to different people?', a: 'Yes. Start a workflow from a specific lead source to assign an owner, create a deal or send a reply. On Pro, round-robin assignment spreads leads across your team.' },
    ],
  },
  {
    slug: 'chatbot',
    name: 'AI chatbot & live chat',
    line: 'An AI assistant trained on your business, with a shared live inbox.',
    icon: Bot,
    meta: {
      title: 'AI chatbot & live chat · Lead Orbit',
      description: 'A website chatbot trained on your pages, FAQs and documents. It replies in Hindi, Hinglish and eight more Indian languages, captures leads and hands over to your team in a unified inbox.',
    },
    hero: {
      eyebrow: 'AI chatbot & live chat',
      title: ['An assistant that knows your business ', 'and never sleeps.', ''],
      subhead:
        'Teach it with your website, FAQs and documents. It answers visitors day and night, captures their details, and hands over to your team the moment a person is needed.',
    },
    features: [
      {
        title: 'Trained in plain words',
        text: 'Write instructions the way you would brief a new hire, then add FAQs, website links and documents. The assistant answers only from what you gave it.',
        bullets: ['Website pages, FAQs and uploaded documents', 'Tone and rules in plain language', 'Correct any answer in one click'],
        visual: { kind: 'chips', items: ['menu.pdf', 'Delivery FAQ', '/catering', 'Price list', 'Return policy', 'Tone: warm'] },
      },
      {
        title: 'Captures the lead, not just the question',
        text: 'Ask for a name, email or phone number at the right moment. Captured details create a contact, tag the conversation and can start a workflow.',
        bullets: ['Collects the fields you choose', 'Creates or updates the contact', 'Summary and mood saved to the timeline'],
        visual: { kind: 'chat', lines: [{ who: 'them', text: 'Can you cater for 40 people on Friday?' }, { who: 'us', text: 'Yes! May I have your name and number so our team can confirm the menu?' }], tag: 'Lead captured' },
      },
      {
        title: 'One inbox for chats and email replies',
        text: 'Live chats and replies to your emails land in one unified inbox. Teammates can watch, take over any AI conversation instantly, answer email replies and assign conversations to each other.',
        bullets: ['Hand-over when the AI is unsure', 'Chats and email replies in one list', 'Assign conversations to teammates'],
        visual: { kind: 'checks', items: ['Priya · waiting 12s → assigned to Arjun', 'Rahul · AI answering', 'Meera · resolved, summary saved'] },
      },
      {
        title: 'Speaks your visitors’ language',
        text: 'Let the bot reply in whatever language the visitor writes in, or pick one: Hindi, Hinglish, Tamil, Telugu, Kannada, Malayalam, Marathi, Bengali, Gujarati, Punjabi, Arabic (shown right to left) and more. Your knowledge stays in one language.',
        bullets: ['Auto: replies in the visitor’s language', 'Hinglish, the way people actually type', 'Same answers, any language'],
        visual: { kind: 'chat', lines: [{ who: 'them', text: 'क्या आप पुणे में डिलीवरी करते हैं?' }, { who: 'us', text: 'हाँ, पुणे में 2 दिनों में डिलीवरी होती है।' }] },
      },
    ],
    related: [
      { slug: 'crm', text: 'Chats are saved to the contact timeline, with a summary of what was asked.' },
      { slug: 'automation', text: 'Start a workflow when the bot captures a lead or a chat closes.' },
      { slug: 'voice', text: 'The same knowledge powers an AI agent that calls leads back and answers your phone.' },
    ],
    useCases: [
      { ...RE, text: 'Answer questions on price, possession dates and amenities at midnight, and book site visits for the sales team.' },
      { ...EDU, text: 'Explain courses, fees and eligibility, then capture the student’s details for a counsellor.' },
      { ...D2C, text: 'Handle delivery, returns and sizing questions, and pass order problems to a person.' },
      { ...CLINIC, text: 'Share timings, doctors and services, and collect appointment requests without giving medical advice.' },
      { ...AGENCY, text: 'Run a separate, branded assistant for each client from one account.' },
    ],
    compliance: [
      { title: 'Answers only from your sources', text: 'The assistant is told to stay within what you taught it and to hand over when unsure.' },
      { title: 'Consent when capturing details', text: 'Details collected in chat are stored with their source and time, like any other opt-in.' },
      { title: 'Transcripts you control', text: 'Conversations can be exported or erased with the contact on request.' },
      { title: 'A monthly AI spend cap', text: 'Set a monthly cap per chatbot. Once it is reached, visitors are offered the contact form and live chat instead of AI answers until next month, and owners are told.' },
    ],
    pricing: {
      rates: [{ key: 'chat_reply', label: 'AI reply', unit: 'per AI reply, from' }],
      limits: [{ key: 'chatbots', label: 'Website chatbots' }, { key: 'chat_seats', label: 'Live-chat agents' }],
      note: 'Live chat between your team and visitors is free. You pay only for replies the AI writes, and you can cap that spend each month.',
    },
    faq: [
      { q: 'Will the bot make things up?', a: 'It is instructed to answer only from the instructions, FAQs, pages and documents you provide, and to hand over to a person when it is not sure. You can correct any answer and the correction is used from then on.' },
      { q: 'Can my team take over a conversation?', a: 'Yes. Agents see live conversations in a shared inbox and can take over from the AI at any moment.' },
      { q: 'What does it cost?', a: 'Each reply the AI writes is charged from your wallet at the AI reply rate. Messages your team sends in live chat are free.' },
      { q: 'Which languages can it reply in?', a: 'Any language the visitor writes in, on auto. You can also fix a reply language per bot, including Hindi, Hinglish (Hindi in Latin letters), Tamil, Telugu, Kannada, Malayalam, Marathi, Bengali, Gujarati, Punjabi and Arabic.' },
      { q: 'How do I add it to my site?', a: 'Paste one line of code. The chat widget then appears on every page that has the code.' },
    ],
  },
  {
    slug: 'email',
    name: 'Email campaigns',
    line: 'A visual editor, readiness checks and authenticated sending.',
    icon: Mail,
    meta: {
      title: 'Email campaigns · Lead Orbit',
      description: 'Design emails in a visual editor, write subjects and drafts with AI, A/B test subject lines and send to segments. Replies land in a unified inbox. Readiness checks, domain authentication and suppression are built in.',
    },
    hero: {
      eyebrow: 'Email campaigns',
      title: ['Emails that ', 'reach the inbox', ' and get opened.'],
      subhead:
        'Design in a drag-and-drop editor, let AI suggest the subject line or draft the copy, send to the right segment, and see who opened, clicked and replied. Readiness checks catch problems before a single email goes out.',
    },
    features: [
      {
        title: 'A visual editor with templates',
        text: 'Drag in sections, images and buttons, save your brand as a template, and preview on desktop and mobile before you send.',
        bullets: ['Drag-and-drop blocks', 'Reusable templates', 'Personalisation with contact fields'],
        visual: { kind: 'chips', items: ['Header', 'Hero image', 'Text', 'Button', 'Products', 'Footer'] },
      },
      {
        title: 'Write with AI, then test it',
        text: 'Ask AI for subject lines, a rewrite in a different tone or length, or a first draft, in English, Hindi, Hinglish and other languages. On Pro, A/B test up to three subject lines on part of the list and the winner goes to the rest automatically.',
        bullets: ['AI subject lines, rewrites and drafts', 'Subject A/B tests that pick a winner (Pro)', 'One-off emails to a single contact from the CRM'],
        visual: { kind: 'chips', items: ['Write with AI', 'Shorter', 'Friendlier', 'Subject A', 'Subject B', 'Winner sent'] },
      },
      {
        title: 'Replies reach your team, follow-ups stop',
        text: 'Replies to your emails arrive in the unified inbox next to website chats, so your team can answer from one place. Workflows can stop following up the moment a lead replies.',
        bullets: ['Email replies in the unified inbox', 'Stop follow-ups on reply', 'Answer from the inbox or the contact'],
        visual: { kind: 'checks', items: ['Priya replied: “Can we talk Thursday?”', 'Follow-up sequence stopped', 'Assigned to Arjun in the inbox'] },
      },
      {
        title: 'Readiness checks before you send',
        text: 'Lead Orbit checks your sender, domain, links, unsubscribe footer and audience before launch, and shows the cost up front.',
        bullets: ['Sender and domain verified', 'Unsubscribe link present', 'Cost shown before launch'],
        visual: { kind: 'checks', items: ['Sending domain authenticated', 'Unsubscribe footer present', 'All links valid', 'Suppressed contacts excluded'] },
      },
      {
        title: 'Authenticated sending',
        text: 'Verify your domain with SPF, DKIM and DMARC so mailbox providers know the email is really from you. Bounces and complaints are suppressed automatically.',
        bullets: ['SPF, DKIM and DMARC guidance', 'Automatic bounce suppression', 'One-click unsubscribe'],
        visual: { kind: 'code', lines: ['SPF    ✓  include:leadorbit', 'DKIM   ✓  sc1._domainkey', 'DMARC  ✓  p=quarantine', 'Status    Ready to send'] },
      },
      {
        title: 'Reports that lead to action',
        text: 'See deliveries, opens, clicks and unsubscribes for every campaign, and turn clickers into a segment for the next step.',
        bullets: ['Opens, clicks and bounces', 'Clicks for each link', 'Start a workflow on a click'],
        visual: { kind: 'bars', items: [{ label: 'Delivered', value: 0.98 }, { label: 'Opened', value: 0.46 }, { label: 'Clicked', value: 0.12 }] },
      },
    ],
    related: [
      { slug: 'automation', text: 'Send emails as steps in a journey, triggered by forms, chats or deals.' },
      { slug: 'crm', text: 'Opens and clicks appear on the contact timeline and can raise a lead score.' },
      { slug: 'analytics', text: 'Compare email with voice in one report, with spend.' },
    ],
    useCases: [
      { ...RE, text: 'Send new-launch announcements to past enquirers, segmented by budget and city.' },
      { ...EDU, text: 'Nurture applicants with deadlines, scholarship news and campus-visit invitations.' },
      { ...D2C, text: 'Festive offers, back-in-stock alerts and win-back emails to lapsed buyers.' },
      { ...CLINIC, text: 'Monthly health tips and check-up reminders to patients who opted in.' },
      { ...AGENCY, text: 'Run each client’s newsletter from their own application and sending domain.' },
    ],
    compliance: [
      { title: 'Unsubscribe on every email', text: 'Marketing emails carry an unsubscribe link, and opt-outs are honoured across every campaign.' },
      { title: 'Suppression list', text: 'Bounced, complained and unsubscribed addresses are excluded automatically.' },
      { title: 'Consent-aware sending', text: 'Campaigns go only to contacts with a valid email consent.' },
    ],
    pricing: {
      rates: [{ key: 'email', label: 'Email', unit: 'per email' }],
      note: 'Pay per email sent, from your prepaid wallet. Templates, the editor and reports are included.',
    },
    faq: [
      { q: 'Do I need my own domain?', a: 'To send at volume you should verify a domain you own. Lead Orbit shows the SPF, DKIM and DMARC records to add, and checks them for you.' },
      { q: 'What happens to bounces and unsubscribes?', a: 'They are added to your suppression list automatically and excluded from future sends.' },
      { q: 'Can AI write my emails?', a: 'Yes. Write with AI suggests subject lines, rewrites a paragraph or drafts a whole email for you to edit. Each request is charged at a small metered AI rate from your wallet, and nothing is sent until you send it.' },
      { q: 'Can I test before sending?', a: 'Yes. Send a test to yourself, preview on mobile, and run the readiness checks. New workspaces also run in simulation mode, so nothing real is sent until you go live.' },
    ],
  },
  {
    slug: 'whatsapp',
    name: 'WhatsApp',
    line: 'Your WhatsApp Business number, with a shared inbox, broadcasts and automatic follow-ups.',
    icon: WhatsAppIcon,
    meta: {
      title: 'WhatsApp Business inbox, broadcasts and automation · Lead Orbit',
      description: 'Connect your WhatsApp Business number in minutes. Reply from a shared inbox linked to your CRM, send Meta-approved templates and broadcasts, and follow up automatically, with opt-outs handled for you.',
    },
    hero: {
      eyebrow: 'WhatsApp',
      title: ['Meet your customers ', 'where they already reply.', ''],
      subhead:
        'Connect your own WhatsApp Business number, answer every chat from one shared inbox next to the lead’s history, and send updates, offers and reminders that people actually read.',
    },
    features: [
      {
        title: 'Your number, connected in minutes',
        text: 'Connect your WhatsApp Business number with Meta’s own sign-up flow, right from Lead Orbit. No developer, no extra app, and you keep your number and your account with Meta.',
        bullets: ['Meta’s official WhatsApp Cloud API', 'Your own WhatsApp Business account', 'Quality rating and sending limit at a glance'],
        visual: { kind: 'steps', items: ['Connect with Meta', 'Pick your number', 'Verify', 'Start chatting'] },
      },
      {
        title: 'A shared inbox that feels like WhatsApp',
        text: 'Every chat lands in a team inbox that looks and works like WhatsApp Web, linked to the contact and the deal. New numbers become leads automatically, and the 24-hour reply window is shown on every chat.',
        bullets: ['Photos, documents, video and voice notes', 'Chats linked to contacts and deals', 'Sent, delivered and read ticks'],
        visual: { kind: 'chat', lines: [{ who: 'them', text: 'Is the 2BHK in Baner still available?' }, { who: 'us', text: 'Yes! Shall I book a site visit for Saturday at 11?' }], tag: 'New lead · Baner 2BHK' },
      },
      {
        title: 'Templates and broadcasts',
        text: 'Write a template with your own fields, send it to Meta for approval from Lead Orbit, then use it for one person or a whole segment. Broadcasts respect opt-ins and send at a safe pace.',
        bullets: ['Templates approved by Meta, with live preview', 'Personalised with contact fields', 'Broadcasts to any segment (Pro)'],
        visual: { kind: 'chips', items: ['Site visit reminder', 'Diwali offer', 'Payment received', 'Order shipped', 'Webinar link', 'Fee due'] },
      },
      {
        title: 'Journeys that follow up for you',
        text: 'Build automatic WhatsApp follow-ups with simple blocks: send, wait, and branch on whether they got it, read it or replied. Start from a ready-made journey or add WhatsApp steps to any workflow.',
        bullets: ['Read, replied and delivered paths', 'Update the contact or tell your team', 'Ready-made starters (Pro)'],
        visual: { kind: 'steps', items: ['Form submitted', 'Send welcome', 'Wait 1 day', 'Replied? Tell sales'] },
      },
    ],
    related: [
      { slug: 'crm', text: 'Every WhatsApp chat is on the contact timeline, next to emails, calls and deals.' },
      { slug: 'automation', text: 'Send a WhatsApp template as a workflow step and branch on delivered, read or replied.' },
      { slug: 'lead-forms', text: 'Greet new form leads on WhatsApp within seconds of them submitting.' },
    ],
    useCases: [
      { ...RE, text: 'Send brochures and site-visit reminders on WhatsApp, and let the sales team reply from one inbox.' },
      { ...EDU, text: 'Share course details, fee reminders and admission updates where students and parents actually reply.' },
      { ...D2C, text: 'Order updates, back-in-stock alerts and festive offers, to customers who opted in.' },
      { ...CLINIC, text: 'Appointment confirmations and reminders that cut no-shows, with replies going to the front desk.' },
      { ...AGENCY, text: 'Connect each client’s own number in its own workspace and run their WhatsApp follow-ups.' },
    ],
    compliance: [
      { title: 'Official Meta API', text: 'Messages go through Meta’s WhatsApp Cloud API on your own business account, never an unofficial workaround that risks a ban.' },
      { title: 'Opt-in for marketing', text: 'Marketing templates go only to people who opted in. STOP and START replies switch them off and on automatically.' },
      { title: 'The 24-hour rule built in', text: 'Free-form replies are allowed inside the customer-service window; outside it, only templates Meta approved can be sent.' },
      { title: 'Your data, your call', text: 'WhatsApp chats are included when you export or erase a contact’s data.' },
    ],
    pricing: {
      rates: [
        { key: 'whatsapp_marketing', label: 'Marketing message', unit: 'Lead Orbit fee per message, plus Meta’s charge' },
        { key: 'whatsapp_utility', label: 'Utility message', unit: 'Lead Orbit fee per message, plus Meta’s charge' },
      ],
      note: 'You pay Meta directly for each template message, at Meta’s own rates. Lead Orbit adds a small fee per template message from your wallet, refunded if the message fails. Replies within the 24-hour window carry no Lead Orbit fee. The inbox and 1:1 messages are on both plans; broadcasts and automatic journeys are on Pro.',
    },
    faq: [
      { q: 'Do I need a WhatsApp Business account?', a: 'You connect your own number through Meta’s sign-up inside Lead Orbit, which creates or links your WhatsApp Business account. It takes a few minutes and needs no developer.' },
      { q: 'What does it cost?', a: 'Meta charges your business directly for template messages at its published rates. Lead Orbit adds a small fee per template message from your wallet, shown above, and refunds it when a message fails. Replying to a customer within 24 hours of their last message carries no Lead Orbit fee.' },
      { q: 'Can I send bulk messages?', a: 'Yes, on Pro: broadcasts send a Meta-approved template to a segment of contacts who opted in, at a pace that protects your number’s quality rating.' },
      { q: 'What happens when someone replies STOP?', a: 'They are opted out of WhatsApp marketing straight away and won’t get marketing templates again unless they reply START.' },
      { q: 'Can my whole team use one number?', a: 'Yes. Everyone with access works from the same shared inbox, and each chat is linked to the contact so the history is never lost.' },
    ],
  },
  {
    slug: 'voice',
    name: 'Voice & AI calls',
    soon: true,
    line: 'AI calling agents that hold a real conversation.',
    icon: PhoneCall,
    meta: {
      title: 'Voice & AI calling agents · Lead Orbit',
      description: 'Call leads and answer your phone with a trained AI agent that speaks English, Hindi, Tamil or Telugu, holds a real conversation and logs the outcome to your CRM, from your own Exotel, Plivo or Twilio numbers.',
    },
    hero: {
      eyebrow: 'Voice & AI calls',
      title: ['AI agents that ', 'call, qualify', ' and book the next step.'],
      subhead:
        'Every call is handled by an AI agent you train: it holds a real conversation in English, Hindi, Tamil or Telugu, qualifies the lead and logs the outcome. Agents call from your own numbers and answer calls to them, through your Exotel, Plivo or Twilio account.',
    },
    features: [
      {
        title: 'A conversation, not a broadcast',
        text: 'The AI agent introduces itself, listens and replies in real time, answers questions from what you taught it and ends politely when asked.',
        bullets: ['Listens and replies in real time', 'English, Hindi, Tamil and Telugu, with Indian voices', 'Press 9 or ask to stop, any time'],
        visual: { kind: 'chips', items: ['AI agent', 'English (India)', 'Hindi', 'Tamil', 'Telugu', 'Press 9 to opt out'] },
      },
      {
        title: 'An agent you train like a teammate',
        text: 'Give it a goal, instructions, FAQs and the details to collect. It qualifies the lead, books a callback and knows when to stop.',
        bullets: ['Goal and questions in plain words', 'Collects interest, budget, callback time', 'Ends politely on request'],
        visual: { kind: 'chat', lines: [{ who: 'us', text: 'Hi Priya, this is Maya from Chai & Co. Is this a good time?' }, { who: 'them', text: 'Yes, I asked about catering for our office.' }], tag: 'Live transcript' },
      },
      {
        title: 'Every call becomes data',
        text: 'Each call is recorded and summarised, with the outcome, mood and next step written to the contact. Callbacks become CRM tasks.',
        bullets: ['Recording and transcript', 'Summary, interest and sentiment', 'Callback tasks created automatically'],
        visual: { kind: 'checks', items: ['Outcome: Interested', 'Callback: Thu 11:00', 'Task created for Arjun', 'Summary saved'] },
      },
      {
        title: 'Your own numbers',
        text: 'Connect your Exotel, Plivo or Twilio account and your AI agents call from your numbers and answer calls to them. Lead Orbit checks the calling rules before every call.',
        bullets: ['Exotel, Plivo and Twilio', 'Outbound campaigns and an AI receptionist for incoming calls', 'Calling-window and do-not-call checks'],
        visual: { kind: 'steps', items: ['Your number', 'Rules check', 'AI agent', 'Call placed'] },
      },
    ],
    related: [
      { slug: 'lead-forms', text: 'Call new form leads within minutes, while they still remember you.' },
      { slug: 'crm', text: 'Outcomes, summaries and callbacks land on the deal and contact.' },
      { slug: 'automation', text: 'Branch a journey on whether the call was answered or went to voicemail.' },
    ],
    useCases: [
      { ...RE, text: 'Call every new property enquiry within minutes to confirm budget and book a site visit.' },
      { ...EDU, text: 'Reach applicants who started but did not finish, and book a counsellor call, in Hindi or English.' },
      { ...D2C, text: 'Call customers who asked for a callback, and log what they wanted.' },
      { ...CLINIC, text: 'Answer calls after hours, book appointments and send reminders with an easy way to reschedule.' },
      { ...AGENCY, text: 'Run qualification calls for clients’ ad campaigns, with outcomes in their CRM.' },
    ],
    compliance: [
      { title: 'TRAI rules in India', text: 'Promotional calls only from 140-series numbers, service calls from 160-series or regular numbers, and only within legal calling hours.' },
      { title: 'TCPA calling windows', text: 'US calls are held to TCPA windows in the recipient’s time zone, with caller identification on every call.' },
      { title: 'UAE: coming soon', text: 'UAE rules (Cabinet Resolution 56/2024) require calls from your own licensed UAE number, which isn’t supported yet. The rules are built in: weekdays 09:00 to 18:00, a recording notice, no calls after a refusal or to DNCR numbers.' },
      { title: 'Opt-out on every call', text: 'Press 9 to opt out, or ask the AI agent to stop calling; both are honoured everywhere.' },
      { title: 'Do-not-call checks', text: 'Opted-out and do-not-call contacts are skipped before a campaign starts.' },
    ],
    pricing: {
      rates: [
        { key: 'voice_ai_minute', label: 'AI agent call', unit: 'per started minute' },
      ],
      limits: [{ key: 'voice_agents', label: 'AI calling agents' }],
      note: 'Pay per started minute of connected call time for the speech and AI; transcripts and summaries are included. Your phone provider bills you for your numbers and the line.',
    },
    faq: [
      { q: 'Which countries can I call?', a: 'India and the US, with each country’s calling rules built in: TRAI in India, TCPA in the US. UAE calls are coming soon, because they need a licensed UAE number.' },
      { q: 'Do I need my own phone number?', a: 'Yes. Buy numbers from Exotel, Plivo or Twilio and connect your account in Lead Orbit. Your AI agents then call from those numbers and answer calls to them. Your provider bills you for the numbers and the line; Lead Orbit charges per minute for the speech and AI. Buying a number inside Lead Orbit is coming soon.' },
      { q: 'What languages can the AI agent speak?', a: 'English, Hindi, Tamil and Telugu, with natural Indian voices; US calls are in English. Each agent speaks the language you set for it. Spanish and Arabic agents can be tried in simulation, but can’t take live calls yet.' },
      { q: 'What happens after a call?', a: 'The recording, transcript, summary, interest level and any callback time are saved to the contact, and a callback becomes a CRM task.' },
      { q: 'Can people opt out?', a: 'Yes. They can press 9, or simply tell the AI agent to stop calling. Either way they are added to your do-not-call list.' },
    ],
  },
  {
    slug: 'crm',
    name: 'CRM',
    line: 'Pipelines, deals, tasks, booking pages and an app for your phone.',
    icon: Handshake,
    meta: {
      title: 'CRM · Lead Orbit',
      description: 'Pipelines, deals with custom fields, companies, tasks, booking pages with Google Calendar sync, a prospect finder and reports, with lead scoring, round-robin assignment, contact merge, a sales rep role and an installable app with push notifications.',
    },
    hero: {
      eyebrow: 'CRM',
      title: ['A CRM that ', 'already knows', ' what happened.'],
      subhead:
        'Every form, chat, email click and call outcome is on the contact’s timeline. Leads are scored, routed to an owner and turned into deals your team can close.',
    },
    features: [
      {
        title: 'Drag-and-drop pipelines',
        text: 'Move deals through your stages, on a desktop or with a finger on your phone, see the value in each, add your own deal fields and record why deals are won or lost.',
        bullets: ['Touch-friendly deals board', 'Custom deal fields', 'Win and loss reasons, and alerts on deals that go quiet'],
        visual: { kind: 'steps', items: ['New', 'Qualified', 'Proposal', 'Won'] },
      },
      {
        title: 'Leads scored and routed',
        text: 'Score leads on what they do, assign them round-robin to the right owners, and get alerted when a lead waits too long.',
        bullets: ['Lead scoring rules', 'Round-robin assignment', 'Response-time alerts'],
        visual: { kind: 'bars', items: [{ label: 'Priya · 82', value: 0.82 }, { label: 'Rahul · 64', value: 0.64 }, { label: 'Meera · 31', value: 0.31 }] },
      },
      {
        title: 'One timeline per person',
        text: 'Forms, chats, emails and calls appear on one timeline, alongside notes and logged activity from your team.',
        bullets: ['Every channel in one place', 'Merge duplicate contacts in one click', 'Send a one-off email from the contact'],
        visual: { kind: 'checks', items: ['21:02 Submitted “Request a demo”', '21:04 Chatted with the assistant', '21:10 Booked a call for Thursday', '09:00 Task: send proposal'] },
      },
      {
        title: 'Booking pages that fill your calendar',
        text: 'Share a booking page for site visits, counselling sessions or appointments. Leads pick a free slot, get a confirmation with a calendar invite, reminders a day and an hour before, and a link to cancel or reschedule. Connect Google or Outlook Calendar so busy times are never offered and every booking lands in your calendar, with a Google Meet, Teams or Zoom link for each booking.',
        bullets: ['Google Calendar sync for busy times and bookings', 'Reminders 24 hours and 1 hour before', 'Cancel or reschedule without calling you', 'Round-robin across several hosts (Pro)'],
        visual: { kind: 'chips', items: ['Thu 10:00', 'Thu 11:30', 'Fri 15:00', 'Reminder sent', 'Rescheduled', 'Added to calendar'] },
      },
      {
        title: 'Find new customers with the Prospect finder',
        text: 'On Pro, search for companies by industry, city and size. Lead Orbit finds them in open business data, reads their public websites for contact details and the people named on their team pages, checks emails, scores each company and adds the ones you pick to your CRM. Every value shows where it came from, and anything it can’t find says “Not Found”.',
        bullets: ['Built on open data and public websites only', 'Fit score with the reasons behind it', 'Export to CSV or Excel, or add to your CRM'],
        visual: { kind: 'checks', items: ['Interior designers · Pune', 'Website found · contact page read', 'info@… verified domain', 'Fit score 78 · Add to CRM'] },
      },
      {
        title: 'Never miss a lead, even away from your desk',
        text: 'Install Lead Orbit on your phone or desktop like an app. New leads, hot leads, chats handed to a person and tasks due reach you as push notifications and email alerts.',
        bullets: ['Installable app for phone and desktop', 'Push notifications and email alerts', 'Sales rep role: reps see only their own leads, deals and tasks'],
        visual: { kind: 'checks', items: ['New lead assigned to you', 'Hot lead: Priya Nair', 'Chat waiting for a person', 'Task due at 11:00'] },
      },
    ],
    related: [
      { slug: 'lead-forms', text: 'Forms create contacts and deals with their source attached.' },
      { slug: 'automation', text: 'Trigger journeys when a deal is created, moves stage, is won or goes quiet.' },
      { slug: 'analytics', text: 'Pipeline and conversion reports next to channel performance.' },
    ],
    useCases: [
      { ...RE, text: 'A pipeline from enquiry to site visit to booking, with owners per project.' },
      { ...EDU, text: 'Counsellor pipelines from enquiry to application to enrolment.' },
      { ...D2C, text: 'Track bulk and corporate orders alongside your retail customers.' },
      { ...CLINIC, text: 'Follow up treatment enquiries and package sales with tasks and reminders.' },
      { ...AGENCY, text: 'Run each client’s pipeline separately, and your own new-business pipeline too.' },
    ],
    compliance: [
      { title: 'Roles and permissions', text: 'Control who can see and change contacts and deals in each application. The sales rep role limits reps to their own records, and on Pro you can make custom roles with exactly the permissions you choose.' },
      { title: 'Audit log', text: 'Sensitive actions such as exports and deletions are recorded with who did them.' },
      { title: 'Export and erase', text: 'Export everything about a person or erase them everywhere, as the DPDP Act, the UAE PDPL and GDPR require.' },
    ],
    pricing: {
      limits: [{ key: 'contacts', label: 'Contacts' }, { key: 'members', label: 'Team members' }, { key: 'pipelines', label: 'Deal pipelines' }, { key: 'booking_pages', label: 'Booking pages' }],
      note: 'The CRM, booking pages and the app are included on every plan. There is no per-seat charge.',
    },
    faq: [
      { q: 'Can I import my existing contacts?', a: 'Yes. Import from a spreadsheet, map the columns to fields, and Lead Orbit merges duplicates.' },
      { q: 'Is the CRM a separate product?', a: 'No. It shares one contact record with forms, chat, email and voice, so every interaction is already there.' },
      { q: 'Can I have more than one pipeline?', a: 'Starter has one pipeline whose stages you can rename to fit your business. Pro has up to 20, each with its own stages, for example one for new business and one for renewals.' },
      { q: 'Can Lead Orbit find new leads for me?', a: 'Yes. Starter includes 100 new prospects a month to try it; Pro is unlimited. The Prospect finder searches open business data and public company websites for businesses that match your industry, city and size, and scores them. Each new company found is charged a small amount from your wallet. Nothing is made up: anything it can’t find is shown as “Not Found”.' },
      { q: 'Is there a mobile app?', a: 'Lead Orbit installs from your browser onto your phone or desktop like an app, with push notifications for new leads, chats and tasks. The deals board works with touch.' },
      { q: 'Can I connect my own tools?', a: 'On Pro, yes: a REST API and webhooks let developers read and write contacts and deals and receive events in their own systems.' },
    ],
  },
  {
    slug: 'booking-pages',
    name: 'Booking pages',
    line: 'Site visits, demos and appointments booked online, with reminders and Google Calendar sync.',
    icon: CalendarCheck,
    meta: {
      title: 'Booking pages for site visits, demos and appointments · Lead Orbit',
      description: 'Share a booking page where leads pick a free slot. Confirmation with a calendar invite, reminders a day and an hour before, self-service cancel and reschedule, Google Calendar sync and round-robin hosts. Every booking lands in your CRM.',
    },
    hero: {
      eyebrow: 'Booking pages',
      title: ['Let leads ', 'book themselves', ' in, without the back-and-forth.'],
      subhead:
        'Share a link for site visits, counselling sessions, demos or appointments. Leads pick a free slot, get reminders, and reschedule on their own, while every booking lands on their contact in your CRM.',
    },
    features: [
      {
        title: 'Only the times you’re really free',
        text: 'Set your working hours, holidays and the gaps you need between meetings. Connect Google or Outlook Calendar and anything already in it is never offered, and each booking is added to your calendar.',
        bullets: ['Google Calendar sync for busy times and bookings', 'Buffers, minimum notice and a daily limit', 'Shown in the visitor’s own time zone'],
        visual: { kind: 'chips', items: ['Mon–Sat 10:00–19:00', '15 min buffer', '4 h notice', 'Max 6 a day', 'Google Calendar', 'Holiday: Diwali'] },
      },
      {
        title: 'Reminders that cut no-shows',
        text: 'Every booking gets a confirmation with a calendar invite, then reminders a day before and an hour before. Leads can cancel or reschedule from a link, so you hear about changes instead of waiting for someone who won’t come.',
        bullets: ['Confirmation with a calendar invite', 'Reminders 24 hours and 1 hour before', 'Cancel and reschedule without calling you'],
        visual: { kind: 'steps', items: ['Slot booked', 'Invite sent', 'Reminder · 1 day', 'Reminder · 1 hour'] },
      },
      {
        title: 'The right person for every meeting',
        text: 'Choose a phone call, a video link or an address for in-person visits, ask your own questions on the booking form, and on Pro share one page across several hosts so bookings are spread round-robin.',
        bullets: ['Phone, video or in-person', 'Your own questions on the booking form', 'Round-robin across several hosts (Pro)'],
        visual: { kind: 'checks', items: ['Site visit · Baner project', 'Host: Arjun (round-robin)', 'Budget: ₹80L–1Cr', 'Preferred: weekend'] },
      },
      {
        title: 'Every booking in your CRM',
        text: 'The booking creates or updates the contact, appears on their timeline with a task for the host, and can start a workflow. Mark it completed or a no-show afterwards to keep your pipeline honest.',
        bullets: ['Contact, timeline and a task for the host', '“Booking created” workflow trigger', 'Completed and no-show tracking'],
        visual: { kind: 'checks', items: ['Contact updated: Priya Nair', 'Task for Arjun: site visit Sat 11:00', 'Workflow: send directions', 'Marked completed'] },
      },
    ],
    related: [
      { slug: 'lead-forms', text: 'Send form leads a booking link in their instant auto-reply.' },
      { slug: 'automation', text: 'Start a workflow when a booking is made, and follow up after the visit.' },
      { slug: 'crm', text: 'Bookings appear on the contact and the deal, with tasks for the host.' },
    ],
    useCases: [
      { ...RE, text: 'Weekend site visits for each project, spread across the sales team, with directions sent the day before.' },
      { ...EDU, text: 'Counselling sessions booked from the admissions enquiry email, with a reminder an hour before.' },
      { ...CLINIC, text: 'Consultation slots that respect each doctor’s hours and holidays, with patients rescheduling online.' },
      { ...AGENCY, text: 'Discovery calls booked straight from your website, with your Google Calendar kept in sync.' },
      { ...D2C, text: 'Bulk and corporate order calls, booked from the chatbot when a big order comes in.' },
    ],
    compliance: [
      { title: 'Consent on the booking form', text: 'Each booking records the privacy notice shown, and an optional marketing checkbox is stored as a DPDP consent record with its exact wording.' },
      { title: 'Only what you ask', text: 'The booking form asks for a name, contact details and only the questions you add.' },
      { title: 'Calendar access you control', text: 'Google Calendar is connected per person and can be disconnected at any time. Only free and busy times are read.' },
    ],
    pricing: {
      limits: [{ key: 'booking_pages', label: 'Booking pages' }, { key: 'members', label: 'Team members' }],
      note: 'Booking pages, reminders and calendar sync are included on every plan. There is no charge per booking.',
    },
    faq: [
      { q: 'Do I need Google Calendar?', a: 'No. Lead Orbit keeps track of its own bookings either way. Connecting Google Calendar adds your other meetings, so they are never double-booked, and puts each booking in your calendar.' },
      { q: 'Can leads reschedule on their own?', a: 'Yes. The confirmation and reminder emails have a link to cancel or pick a new time, and the host is told.' },
      { q: 'Can one page book several people?', a: 'On Pro, yes: add several hosts and bookings are spread round-robin among those who are free. Starter pages have one host.' },
      { q: 'Can I put the booking page on my website?', a: 'Yes. Share the hosted link anywhere, including ads, WhatsApp messages, your Google profile and auto-reply emails.' },
    ],
  },
  {
    slug: 'prospect-finder',
    name: 'Prospect finder',
    line: 'Find businesses to sell to, researched from open data and their own websites.',
    icon: Radar,
    meta: {
      title: 'Prospect finder: B2B leads from open data · Lead Orbit',
      description: 'Find businesses by industry, city and size from open data, research their public websites for contact details and people, check emails for free and score the fit. Every value shows its source; nothing is made up.',
    },
    hero: {
      eyebrow: 'Prospect finder · Try it on Starter',
      title: ['Find your next customers, ', 'with nothing made up', '.'],
      subhead:
        'Describe who you sell to. Lead Orbit finds matching businesses in open data, reads their public websites for phones, emails and the people on their team, and scores each one, showing exactly where every detail came from.',
    },
    features: [
      {
        title: 'Search like you’d describe your customer',
        text: 'Pick industries or keywords, cities and company size. Lead Orbit searches open business data such as OpenStreetMap and Wikidata and skips businesses it has already found or you have excluded.',
        bullets: ['Industry, keyword, city and size', 'Saved searches that run daily or weekly', 'Your do-not-contact list is always respected'],
        visual: { kind: 'chips', items: ['Interior designers', 'Pune', 'Mumbai', '10–50 people', 'Excluded: 3 domains', 'Weekly'] },
      },
      {
        title: 'Researched from their own website',
        text: 'For each business it finds the official website and politely reads its contact, about and team pages for phone numbers, email addresses, social profiles and the people named there.',
        bullets: ['Phones, emails and social profiles', 'People named on team and about pages', 'Signals such as hiring and online booking'],
        visual: { kind: 'checks', items: ['Website found: studio-arc.in', 'Contact page read', 'Phone +91 20 4000 1234', 'Hiring: 2 open roles'] },
      },
      {
        title: 'Facts with a source, or “Not Found”',
        text: 'Every value shows the page it came from and when. Anything Lead Orbit can’t find is shown as “Not Found”, never guessed. Emails are checked for a working mail domain, and a pattern guess is always labelled as one.',
        bullets: ['Source link on every field', 'Free email checks', 'Guesses clearly labelled'],
        visual: { kind: 'code', lines: ['phone   = +91 20 4000 1234   (contact page)', 'email   = hello@studio-arc.in (verified domain)', 'founder = Not Found', 'score   = 78 · hiring, has website'] },
      },
      {
        title: 'Scored, exported, or straight into your CRM',
        text: 'Each company gets a fit score with the reasons behind it. Export your list to CSV or Excel, or add the best ones to your CRM as companies and contacts in one click.',
        bullets: ['Fit score with reasons', 'CSV and Excel export', 'Add to CRM in one click'],
        visual: { kind: 'bars', items: [{ label: 'Studio Arc · 78', value: 0.78 }, { label: 'Nest Interiors · 64', value: 0.64 }, { label: 'Urban Form · 41', value: 0.41 }] },
      },
      {
        title: 'Cold email sequences from your own mailbox',
        text: 'Write a short first email and a few follow-ups, or draft them with AI, then add prospects to the sequence. Sign in with Microsoft or Google, or any mailbox with an app password: emails go out from your own Outlook, Microsoft 365, Gmail, Google Workspace, Zoho or other mailbox, a few at a time, inside the hours you choose, and stop as soon as someone replies.',
        bullets: [
          'Daily limits, warm-up and random gaps between emails',
          'Review first emails before they go, with an optional AI personal line',
          'Replies land in your inbox; interested prospects are added to your CRM',
        ],
        visual: { kind: 'steps', items: ['Day 1 · First email', 'Day 4 · Follow-up', 'Day 9 · Last follow-up', 'Reply → stops, added to CRM'] },
      },
    ],
    related: [
      { slug: 'crm', text: 'Add prospects to your CRM as companies and contacts, with owners and deals.' },
      { slug: 'email', text: 'Send campaigns to prospects who have opted in, with consent records.' },
      { slug: 'ai-team', text: 'Let an AI agent research new companies and post the best ones to Slack.' },
    ],
    useCases: [
      { ...MFG, text: 'Distributors and dealers in new cities, with their phone numbers and buyers’ names from their websites.' },
      { ...AGENCY, text: 'Local businesses with an outdated website or no online booking, scored as likely clients.' },
      { ...D2C, text: 'Cafés, salons and boutiques to stock your products, city by city.' },
      { ...EDU, text: 'Schools and colleges for partnerships, with the right office’s contact details.' },
      { ...RE, text: 'Companies setting up new offices in your city, for commercial leasing.' },
    ],
    compliance: [
      { title: 'Public business data only', text: 'Lead Orbit uses open data and the business’s own public website. It respects robots.txt, crawls politely and never logs in or bypasses a block.' },
      { title: 'Do-not-contact list', text: 'Exclude a domain or an address once and it is never found again in any search.' },
      { title: 'Consent before marketing', text: 'Prospects are not opted in. Contact them as your local law allows, and record consent before adding them to marketing campaigns.' },
      { title: 'Unsubscribe and bounces respected', text: 'Every cold email carries your postal address and a one-click unsubscribe link. Unsubscribes and bounces go on your do-not-contact list and are checked before every send.' },
    ],
    pricing: {
      note: 'Starter includes 100 new prospects a month, 1 mailbox, 1 active sequence and 50 cold emails a day to try it; Pro is unlimited. Each new company found and researched is charged a small amount from your wallet; email checks are free, and so are sample searches before you go live. Cold emails sent from your own mailboxes are not charged per email; AI drafts and personal lines are charged from your wallet.',
    },
    faq: [
      { q: 'Where does the data come from?', a: 'From open data such as OpenStreetMap and Wikidata, and from each business’s own public website. No paid data providers are used.' },
      { q: 'Will it make up contact details?', a: 'No. Every value comes from a page you can open. Anything not found is shown as “Not Found”. The only inferred values are email pattern guesses, which are always labelled.' },
      { q: 'How much does it cost?', a: 'It is included in Pro. Each new company found and researched has a small wallet charge; you never pay twice for the same company, and email checks are free.' },
      { q: 'Can I email prospects from Lead Orbit?', a: 'Yes, with cold email sequences sent from your own mailbox. Sign in with Microsoft or Google, or any mailbox with an app password. Lead Orbit keeps to daily limits and your sending hours, adds your postal address and an unsubscribe link, and stops for anyone who replies, unsubscribes or bounces. You confirm once that your outreach follows the law that applies to you, such as India’s DPDP Act.' },
    ],
  },
  {
    slug: 'automation',
    name: 'Automation',
    line: 'Journeys that react to forms, chats, calls, clicks and deals.',
    icon: Workflow,
    meta: {
      title: 'Automation · Lead Orbit',
      description: 'Build visual journeys that react to forms, chats, calls, email clicks and deal changes, then send, wait, branch and assign across every channel.',
    },
    hero: {
      eyebrow: 'Automation',
      title: ['Follow-ups that ', 'run themselves.', ''],
      subhead:
        'Draw a journey once: when a form is submitted, wait, send an email, call if it was not opened, and assign the lead. Lead Orbit runs it for every contact.',
    },
    features: [
      {
        title: 'Triggers from every channel',
        text: 'Start a journey when a form is submitted, a chat captures a lead, a call is answered, an email is clicked, or a deal changes.',
        bullets: ['Forms, chats and calls', 'Email clicks', 'Deal created, moved, won, lost or quiet'],
        visual: { kind: 'chips', items: ['Form submitted', 'Chat lead captured', 'Call answered', 'Email clicked', 'Deal won', 'Tag added'] },
      },
      {
        title: 'Branch on what people do',
        text: 'Wait for a time or an event, then branch: opened or not, answered or voicemail, tagged or not. Each path can use a different channel, and a workflow can stop the moment the lead replies to your email.',
        bullets: ['Waits and delays', 'If/else branches', 'Stop follow-ups when the lead replies'],
        visual: { kind: 'steps', items: ['Wait 1 day', 'Opened?', 'Yes → AI call', 'No → Reminder email'] },
      },
      {
        title: 'Actions across the platform',
        text: 'Send an email or place a call, add or remove tags and lists, update contact fields, and create deals and tasks for your team.',
        bullets: ['Send on any channel', 'Create deals and tasks', 'Update fields, tags and lists'],
        visual: { kind: 'checks', items: ['Send email “Welcome”', 'Add tag “hot lead”', 'Create task for owner', 'Add to list “Q4 nurture”'] },
      },
    ],
    related: [
      { slug: 'lead-forms', text: 'The most common trigger: a new form submission.' },
      { slug: 'voice', text: 'Use an AI call as a step, and branch on the outcome.' },
      { slug: 'crm', text: 'Create deals, move stages and assign owners from a journey.' },
    ],
    useCases: [
      { ...RE, text: 'New portal enquiry → instant email → site-visit task for the owner → follow-ups stop when the buyer replies.' },
      { ...EDU, text: 'Abandoned application → reminder email → counsellor call if not completed in 2 days.' },
      { ...D2C, text: 'First order → thank-you email → review request a week after delivery.' },
      { ...CLINIC, text: 'Appointment booked → follow-up task for the front desk → feedback email after the visit.' },
      { ...AGENCY, text: 'Reusable journeys copied into each client’s application.' },
    ],
    compliance: [
      { title: 'Every step checks consent', text: 'Sends inside a journey follow the same consent, opt-out and quiet-hour rules as campaigns.' },
      { title: 'Quiet hours respected', text: 'Steps that fall outside legal hours wait until the window opens.' },
      { title: 'Visible history', text: 'Each contact’s path through a journey is recorded, so you can see what happened and why.' },
    ],
    pricing: {
      note: 'Journeys are included on every plan. Messages and calls they send are charged at the normal channel rates.',
    },
    faq: [
      { q: 'Do workflows cost extra?', a: 'No. Building and running journeys is included. Emails, calls and AI replies they send are charged at the usual rates from your wallet.' },
      { q: 'Can a journey call someone with the AI agent?', a: 'Yes. Add a call step that uses one of your AI agents, then branch on whether the call was answered or went to voicemail.', voice: 'AI calls are coming soon. When they open, you will add a call step that uses one of your AI agents, then branch on whether the call was answered or went to voicemail.' },
      { q: 'Will a lead keep getting follow-ups after they reply?', a: 'Not if you switch on “stop on reply”: when a lead answers one of your emails, they leave the workflow and the reply lands in your unified inbox.' },
      { q: 'Can other tools start or receive workflow events?', a: 'Yes. Leads from JustDial, IndiaMART, property portals, Google Ads, Zapier or Make can start a workflow like a form does, and on Pro the REST API and webhooks connect your own systems.' },
      { q: 'Can one journey use several channels?', a: 'Yes. A single journey can send an email, wait and place a call, choosing the next step from what the contact did.' },
    ],
  },
  {
    slug: 'analytics',
    name: 'Analytics',
    line: 'Every channel in one report, with spend and conversion.',
    icon: BarChart3,
    meta: {
      title: 'Analytics · Lead Orbit',
      description: 'See leads, conversations, campaigns, calls, deals and spend across every channel in one report, so you know what is working.',
    },
    hero: {
      eyebrow: 'Analytics',
      title: ['See what ', 'actually works', ', in one place.'],
      subhead: 'Leads, conversations, campaigns, calls, deals and spend from every channel in one report, so you can put your budget where it converts.',
    },
    features: [
      {
        title: 'All channels, one view',
        text: 'Compare forms, chat, email and voice side by side, with the volume, engagement and cost of each.',
        bullets: ['Per-channel performance', 'Spend from your wallet', 'Any date range'],
        visual: { kind: 'bars', items: [{ label: 'Forms', value: 0.72 }, { label: 'Chat', value: 0.56 }, { label: 'Email', value: 0.88 }, { label: 'Voice', value: 0.41 }] },
      },
      {
        title: 'From lead to revenue',
        text: 'Follow leads from their source to won deals, and see which forms, campaigns and calls brought in the business.',
        bullets: ['Lead-source attribution: leads and won deals per source', 'UTM campaigns, pipeline and win rate', 'Revenue from won deals'],
        visual: { kind: 'steps', items: ['Visitors', 'Leads', 'Qualified', 'Won'] },
      },
      {
        title: 'Reports for every module',
        text: 'Dig into a campaign’s clicks, a bot’s conversations, a call campaign’s outcomes or a pipeline’s velocity.',
        bullets: ['Campaign and call reports', 'Chat analytics', 'CRM reports'],
        visual: { kind: 'chips', items: ['Campaign report', 'Call outcomes', 'Chat analytics', 'Pipeline', 'Form conversion', 'Spend'] },
      },
    ],
    related: [
      { slug: 'email', text: 'Campaign reports with opens, clicks and bounces.' },
      { slug: 'crm', text: 'Pipeline, win rate and revenue reports.' },
      { slug: 'voice', text: 'Answer rates, outcomes and AI call summaries.' },
    ],
    useCases: [
      { ...RE, text: 'See whether 99acres, MagicBricks, Housing.com or your own ads bring in the buyers who actually book.' },
      { ...EDU, text: 'Track enquiries to enrolments by course and campaign.' },
      { ...D2C, text: 'Compare the cost and return of email and calls for each offer.' },
      { ...CLINIC, text: 'Measure how many enquiries turn into appointments.' },
      { ...AGENCY, text: 'Share clear, per-client results across every channel.' },
    ],
    compliance: [
      { title: 'Per-application data', text: 'Reports are scoped to each application, so brands and clients stay separate.' },
      { title: 'Role-based access', text: 'Only people with permission can see reports and spend.' },
      { title: 'GST-ready spend', text: 'Spend ties back to wallet top-ups with GST tax invoices in India.' },
    ],
    pricing: {
      limits: [{ key: 'applications', label: 'Applications' }],
      note: 'Analytics are included on every plan, for every application.',
    },
    faq: [
      { q: 'Does analytics cost extra?', a: 'No. Reports for every channel are included on every plan.' },
      { q: 'Can I see spend per channel?', a: 'Yes. Spend from your wallet is broken down by channel, so you can compare cost against results.' },
      { q: 'Can I report on each brand separately?', a: 'Yes. Each application has its own reports, and the organisation sees billing across all of them.' },
    ],
  },
  {
    slug: 'ai-team',
    name: 'AI Team',
    line: 'An AI assistant and AI agents that work across every module, and in Slack.',
    icon: Sparkles,
    meta: {
      title: 'AI Team · Lead Orbit',
      description: 'An in-app AI assistant that answers questions about your data and prepares changes for you to confirm, plus AI agents that qualify leads, watch deals and post reports to Slack.',
    },
    hero: {
      eyebrow: 'AI Team',
      title: ['A team that ', 'never sleeps', ', and always asks first.'],
      subhead:
        'Ask the assistant about your pipeline, campaigns and chats, and let it prepare tasks, segments and drafts for you to confirm. AI agents watch for new leads and cold deals and report to your team in the app, by email or in Slack.',
    },
    features: [
      {
        title: 'An assistant on every page',
        text: 'Press Ctrl+J anywhere. It knows the page you are on, looks things up with the same permissions you have, and answers with links straight to the right record.',
        bullets: ['Stale deals, tasks due, campaign results', 'Cross-channel KPIs for any date range', 'How-to answers about the product'],
        visual: { kind: 'chat', lines: [{ who: 'them', text: 'Which deals are stale?' }, { who: 'us', text: '3 deals have had no activity past their stage limit. Open Acme renewal →' }], tag: 'Answered from your CRM' },
      },
      {
        title: 'Nothing happens until you confirm',
        text: 'When you ask for a change, the assistant shows a card with exactly what will happen. Confirm, edit or cancel. It never sends campaigns, deletes data, spends credit or changes roles.',
        bullets: ['Confirm, edit or cancel every change', 'Draft emails stay drafts', 'Every action is in the audit log'],
        visual: { kind: 'checks', items: ['Create task: Call Priya tomorrow', 'Create segment: Leads in Mumbai', 'Draft email: Diwali offer', 'Draft workflow: Follow up form leads'] },
      },
      {
        title: 'AI agents from ready templates',
        text: 'Switch on a lead qualifier, a hot-lead alert, a stale-deal watchdog or a daily report, or describe what you want. Each run is logged step by step, and you can test it first with a dry run.',
        bullets: ['Triggered by forms, chats, calls and deals, or on a schedule', 'Ask-for-approval or act-on-its-own modes', 'Run log for every run'],
        visual: { kind: 'steps', items: ['New lead', 'Research & score', 'Note + owner', 'Post to Slack'] },
      },
      {
        title: 'Approve from Slack',
        text: 'Add Lead Orbit to Slack and agents post reports and approval requests to the channel you pick, with Approve, Reject and Open in Lead Orbit buttons. Clicks are matched to your teammates by email.',
        bullets: ['“Add to Slack” in one click', 'Channel picker', 'Only teammates with permission can approve'],
        visual: { kind: 'chips', items: ['#sales', 'Approve', 'Reject', 'Open in Lead Orbit', 'Daily report', 'Hot lead'] },
      },
    ],
    related: [
      { slug: 'automation', text: 'Add an AI step to classify or write, and a Send to Slack step, inside any journey.' },
      { slug: 'crm', text: 'Agents qualify leads, assign owners and flag deals going cold.' },
      { slug: 'analytics', text: 'Daily and weekly reports across every channel, posted where your team works.' },
    ],
    useCases: [
      { ...RE, text: 'Every portal enquiry is researched and scored, and the hot ones become a call task within minutes.' },
      { ...EDU, text: 'A morning report of new enquiries and counsellor tasks, posted to the admissions channel.' },
      { ...D2C, text: 'Chat leads get a personal follow-up email drafted for the team to approve.' },
      { ...CLINIC, text: 'Questions the chatbot couldn’t answer, collected each evening so the team can teach it.' },
      { ...AGENCY, text: 'A weekly campaign report per client application, with the best and worst performers.' },
    ],
    compliance: [
      { title: 'Your permissions, never more', text: 'The assistant and agents act as a person in your team, with that person’s role. A viewer can ask questions but can’t change anything.' },
      { title: 'Data is never instructions', text: 'Text inside contacts, notes, chats and websites is treated as data. Changes still need a person to confirm or approve.' },
      { title: 'Every action is logged', text: 'Everything done through the AI is recorded in the audit log as done via the AI Assistant or a named agent.' },
    ],
    pricing: {
      rates: [
        { key: 'ai_assistant_message_typical', label: 'AI Assistant', unit: 'typical simple question (metered)' },
        { key: 'ai_agent_run_typical', label: 'AI agent run', unit: 'typical run (metered)' },
      ],
      limits: [
        { key: 'ai_assistant_messages_per_day', label: 'Fair-use limit: assistant messages a day' },
        { key: 'ai_agent_runs_per_day', label: 'Fair-use limit: agent runs a day' },
      ],
      note: 'Pay per use from your wallet on both plans: metered at about 3× the AI model’s cost, with a small minimum per reply or run, and the charge is shown on every reply. Test runs are free. Emails and calls the AI prepares are charged at the normal rates when you send them.',
    },
    faq: [
      { q: 'Does the AI send emails or launch campaigns on its own?', a: 'No. It can draft an email campaign, but sending, launching and scheduling are always done by you.' },
      { q: 'Which AI does the AI Team use?', a: 'The AI Team runs on leading AI models through OpenRouter, called without asking the model provider to store your data between requests.' },
      { q: 'Do I need Slack?', a: 'No. Agents can report in the app and by email. Slack adds channel posts and Approve / Reject buttons.' },
      { q: 'What does it cost?', a: 'It is pay per use from your wallet on Starter and Pro: each assistant reply and agent run is metered at about 3× the AI model’s cost, with a small minimum, and the charge is shown on the reply or run. Pro’s discount applies. Test runs are free, and anything the AI prepares that costs money, like sending an email, is charged as usual when it is sent.' },
    ],
  },
  {
    slug: 'claude',
    name: 'Claude connector',
    line: 'Ask Claude about your leads and pipeline, and let it update your CRM, with your OK.',
    icon: PlugZap,
    meta: {
      title: 'Lead Orbit for Claude: a CRM connector · Lead Orbit',
      description: 'Connect Lead Orbit to Claude in a minute. Ask about leads, deals and tasks in plain language, and let Claude add notes, create tasks and move deals, with your permission for every change. Free on every plan.',
    },
    hero: {
      eyebrow: 'Claude connector',
      title: ['Your CRM, ', 'one question away', ' in Claude.'],
      subhead:
        'Add Lead Orbit to Claude and ask about your pipeline the way you would ask a colleague. Claude reads your contacts, deals and tasks, and adds notes, tasks and deals for you, asking first.',
    },
    features: [
      {
        title: 'Connected in a minute',
        text: 'In Claude, add Lead Orbit as a custom connector with one link, sign in, pick a workspace and choose whether Claude may make changes. Nothing to install, no API key to copy.',
        bullets: ['Works in Claude on the web, desktop and Claude Code', 'Secure sign-in (OAuth), no password shared', 'Disconnect any time from Settings'],
        visual: { kind: 'steps', items: ['Add connector', 'Sign in', 'Pick workspace', 'Ask away'] },
      },
      {
        title: 'Ask about your pipeline',
        text: 'Claude looks things up in Lead Orbit as you ask: find a lead, summarise a contact’s history, list deals stuck in a stage, or see what’s due today.',
        bullets: ['Contacts, deals, tasks and notes', 'Pipeline totals by stage', 'Quotes and who has paid', 'Form submissions and bookings'],
        visual: { kind: 'chat', lines: [{ who: 'them', text: 'What’s overdue for me today?' }, { who: 'us', text: '2 calls and 1 email. The oldest is the Lotus Clinic follow-up, due Monday.' }], tag: 'From your Lead Orbit tasks' },
      },
      {
        title: 'Updates, with your OK',
        text: 'Ask Claude to save a lead from an email, add a note after a call, set a follow-up or move a deal to Won. You choose whether Claude may make changes at all, and Claude asks before each one.',
        bullets: ['Save contacts without duplicates', 'Notes, tags and follow-up tasks', 'Create deals and move stages'],
        visual: { kind: 'checks', items: ['Save contact: Priya Nair', 'Add note: wants a demo next week', 'Create task: call tomorrow, 10:00', 'Move deal: Acme renewal → Won'] },
      },
      {
        title: 'Never more than you can do',
        text: 'Claude works as you, with your role. A viewer can only read, a sales rep sees only their own leads, and Claude never sends messages, deletes records or spends your wallet.',
        bullets: ['Your permissions, never more', 'Read-only connections on request', 'Signed out when your password changes'],
        visual: { kind: 'chips', items: ['Read', 'Read and changes', 'Own records only', 'No sending', 'No deleting', 'No spending'] },
      },
    ],
    related: [
      { slug: 'crm', text: 'Everything Claude reads and updates is your Lead Orbit CRM: contacts, deals, tasks and notes.' },
      { slug: 'ai-team', text: 'Prefer it inside Lead Orbit? The AI Team assistant and agents work in the app and in Slack.' },
      { slug: 'automation', text: 'Changes Claude makes start your workflows, just like changes you make.' },
    ],
    useCases: [
      { ...RE, text: 'Paste a portal enquiry into Claude and it saves the buyer, adds the property as a note and books the follow-up.' },
      { ...EDU, text: 'Counsellors ask which applicants haven’t been called back and get a list with their numbers.' },
      { ...D2C, text: 'Ask for this month’s won deals by source and get a summary you can drop into a report.' },
      { ...CLINIC, text: 'The front desk checks tomorrow’s bookings and adds a reminder task for each new patient.' },
      { ...AGENCY, text: 'Connect each client workspace and ask Claude for a pipeline update before the weekly call.' },
    ],
    compliance: [
      { title: 'Secure sign-in', text: 'Claude connects with OAuth: you sign in to Lead Orbit yourself, and Claude never sees your password. Only Claude’s own apps can be connected.' },
      { title: 'Your permissions, never more', text: 'Claude acts as you in the workspace you picked, and a sales rep still sees only their own records.' },
      { title: 'No sending, no deleting, no spending', text: 'Claude can’t send email, WhatsApp messages or calls, start campaigns, delete records or use your wallet.' },
      { title: 'You stay in control', text: 'See who has connected Claude in Settings → Integrations and disconnect it at once. Changing your password disconnects it too.' },
    ],
    pricing: {
      free: true,
      note: 'Free on every plan. Connecting Lead Orbit to Claude costs nothing extra in Lead Orbit; you need your own Claude account. Pro teams can also connect with an API key.',
    },
    faq: [
      { q: 'How do I connect it?', a: 'In Lead Orbit, open Settings → Integrations and copy the connector link. In Claude, open Settings → Connectors, choose Add custom connector, paste the link, then click Connect and sign in to Lead Orbit.' },
      { q: 'Which Claude apps does it work with?', a: 'Claude on the web, the Claude desktop app and Claude Code. In Claude Code, run claude mcp add with the connector link, then sign in.' },
      { q: 'Can Claude change or delete my data?', a: 'Only if you turn on “Allow changes” when you connect, and then only to save contacts, add tags, notes and tasks, and create or move deals. It can’t delete anything, send messages or spend from your wallet.' },
      { q: 'Does it cost anything?', a: 'No. The connector is free on Starter and Pro. Your Claude plan is separate, with Anthropic.' },
      { q: 'Where does my data go?', a: 'When you ask Claude a question, the records it needs to answer are sent to Claude, with Anthropic. Only you, signed in, can connect a workspace, and you can disconnect it at any time.' },
    ],
  },
]

export const PRODUCT_BY_SLUG = Object.fromEntries(PRODUCTS.map((p) => [p.slug, p])) as Record<ProductSlug, Product>

export function findProduct(slug: string | undefined): Product | undefined {
  return PRODUCTS.find((p) => p.slug === slug)
}

/** Whether a product is "coming soon": AI calls follow the server switch (useVoiceLive), the rest their `soon` flag. */
export function isSoon(p: Product, voiceLive: boolean) {
  return p.slug === 'voice' ? !voiceLive : !!p.soon
}

/**
 * The product as the site should show it right now. While AI calls are off, the voice page is "coming soon"
 * and other pages' AI-call links and answers say so; once on, the copy is shown as written.
 * @example withVoice(PRODUCT_BY_SLUG.automation, false).related // the voice card reads "Coming soon: Use an AI call…"
 */
export function withVoice(p: Product, voiceLive: boolean): Product {
  if (voiceLive) return p.slug === 'voice' ? { ...p, soon: false } : p
  return {
    ...p,
    soon: isSoon(p, false),
    related: p.related.map((r) => (r.slug === 'voice' ? { ...r, text: `Coming soon: ${r.text.charAt(0).toLowerCase()}${r.text.slice(1)}` } : r)),
    faq: p.faq.map((f) => (f.voice ? { ...f, a: f.voice } : f)),
  }
}
