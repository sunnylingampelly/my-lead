/**
 * The public home page. Everything shown exists in the product; prices are read live from
 * /public/pricing. No stock photos, customer logos or invented numbers; the awards row shows badges Lead Orbit earned.
 */
import { useBlogFeatured } from '@/api/blog'
import { CTA } from './components/CTA'
import { FAQ } from './components/FAQ'
import { Accent } from './components/GradientText'
import { Reveal } from './components/Reveal'
import { Section, SectionHeading } from './components/Section'
import { AiConnect } from './home/AiConnect'
import { Awards } from './home/Awards'
import { FactsBand } from './home/FactsBand'
import { Hero } from './home/Hero'
import { Highlights } from './home/Highlights'
import { LeadFlow } from './home/LeadFlow'
import { Problems } from './home/Problems'
import { ProductList } from './home/ProductList'
import { BlogSlider } from './home/BlogSlider'
import { Compliance } from './home/Compliance'
import { AiSection, PricingTeaser } from './home/Sections'
import { Testimonials } from './home/Testimonials'
import { useVoiceLive } from './pricing'
import { usePageMeta } from './usePageMeta'

const FAQ_ITEMS = [
  {
    q: 'Do I need to connect providers before I can try it?',
    a: 'No. A new workspace runs in simulation mode: forms, chat, emails and calls all work and show up in your reports, without sending anything real. Switch to live sending when you are ready.',
  },
  {
    q: 'Do I need my own phone number for calls?',
    a: 'Yes. Connect your own Exotel, Plivo or Twilio account, and your AI agents call from your numbers and answer calls to them, in English, Hindi, Tamil or Telugu. Your provider bills you for the numbers; Lead Orbit charges per minute for the speech and AI.',
    voice: 'AI calls are coming soon. You will connect your own Exotel, Plivo or Twilio account, and your AI agents will call from your numbers and answer calls to them.',
  },
  {
    q: 'Can I get leads from IndiaMART, JustDial and property portals?',
    a: 'Yes. Each lead source gets its own webhook URL for JustDial, 99acres, MagicBricks, Housing.com, Google Ads lead forms, Zapier or Make, and IndiaMART leads can be pushed or pulled automatically. Leads land in your CRM with their source, can get an instant auto-reply email and start a workflow.',
  },
  {
    q: 'Do I have to set everything up myself?',
    a: 'No. Tell us what you sell when you sign up (real estate, education, clinics, agencies, manufacturing, local services or D2C) and a setup pack creates your pipeline stages, contact fields, a lead form, a chatbot, a booking page and starter workflows, with optional sample data you can remove in one click.',
  },
  {
    q: 'Does the chatbot speak Hindi and other Indian languages?',
    a: 'Yes. On auto it replies in the visitor’s own language, or you can fix one per bot: Hindi, Hinglish, Tamil, Telugu, Kannada, Malayalam, Marathi, Bengali, Gujarati, Punjabi, Arabic and more.',
  },
  {
    q: 'How does the AI learn about my business?',
    a: 'You write instructions in plain words, add FAQs, paste website links or upload documents. The chatbot answers only from what you gave it, and hand over to a person when they are not sure. You can correct any answer in one click.',
  },
  {
    q: 'How does billing work?',
    a: 'You add credit to a prepaid wallet and pay only for what you send, priced per email, call minute and AI reply. Starter has no monthly fee. Pro adds a monthly fee and takes a discount off usage (calls are always at carrier cost plus 10%, so they are not discounted). Indian customers get GST tax invoices for every top-up; UAE customers (VAT-registered, with a TRN) pay in AED and get reverse-charge invoices with no UAE VAT.',
  },
  {
    q: 'Is my customers’ data safe?',
    a: 'Consent is recorded with evidence for every contact, people can be exported or erased on request (DPDP Act, the UAE PDPL and GDPR), sign-in supports two-factor authentication, and every sensitive action is written to an audit log.',
  },
  {
    q: 'Can my team work together?',
    a: 'Yes. Invite teammates with roles, keep separate applications for each brand, and answer chats and email replies together from a unified inbox. Everyone gets email alerts and push notifications from the installable app. The sales rep role shows reps only their own leads, deals and tasks, and on Pro leads are assigned automatically and you can make custom roles with the permissions you choose.',
  },
]

export function HomePage() {
  const voiceLive = useVoiceLive()
  // The calls answer has a "coming soon" version (`voice`) for while AI calls are switched off.
  const faq = FAQ_ITEMS.map(({ voice, ...f }) => (voice && !voiceLive ? { ...f, a: voice } : f))
  usePageMeta(
    'Lead Orbit · Lead forms, portal leads, AI chatbot, email and CRM',
    'Capture every lead and follow up on every channel. Lead forms and leads from IndiaMART, JustDial and property portals, an AI chatbot in Indian languages, email, booking pages, a CRM and automation in one workspace, with compliance for India, the UAE and the US built in.',
  )
  // Sections alternate white and tint. The blog slider (white) shows only when there are posts, so the FAQ and the
  // closing call to action pick their tone from whether it is there.
  const { data: posts } = useBlogFeatured()
  const faqTone = posts?.length ? 'mk-tint' : 'mk-white'
  return (
    <>
      <Hero />
      <Awards />
      <Problems />
      <ProductList />
      <Highlights />
      <FactsBand />
      <LeadFlow />
      <AiSection />
      <AiConnect />
      <Compliance />
      <Testimonials />
      <PricingTeaser />
      <BlogSlider />
      <Section id="faq" labelledBy="faq-title" className={faqTone}>
        <div className="mx-auto max-w-3xl">
          <SectionHeading
            id="faq-title"
            eyebrow="FAQ"
            title={
              <>
                Questions, <Accent>answered.</Accent>
              </>
            }
          />
          <Reveal className="mt-12">
            <FAQ items={faq} />
          </Reveal>
        </div>
      </Section>
      <CTA tone={faqTone === 'mk-tint' ? 'white' : 'tint'} />
    </>
  )
}
