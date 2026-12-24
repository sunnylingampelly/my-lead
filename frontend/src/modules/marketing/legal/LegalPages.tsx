/**
 * Public policy pages: Contact us, Terms & Conditions, Refunds & Cancellations and Privacy policy. Payment gateways
 * (Cashfree) require them. The business's legal name, address, GSTIN and phone come from GET /public/company (the
 * same SELLER_* settings the invoices use), so the pages never show details the server doesn't have.
 */
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Building2, ChevronRight, Mail, Phone } from 'lucide-react'
import { http } from '@/api/client'
import { Aurora } from '../components/Aurora'
import { PRODUCTS } from '../products'
import { usePageMeta } from '../usePageMeta'

const UPDATED = '22 December 2026'
const BUSINESS_EMAIL = 'vashynovatechnologies@gmail.com'
const SUPPORT_EMAIL = 'support@leadorbit.si'

interface Company {
  legal_name: string
  address: string | null
  gstin: string | null
  phone: string | null
}

function useCompany() {
  return useQuery({
    queryKey: ['public-company'],
    queryFn: async () => (await http.get<Company>('/public/company')).data,
    staleTime: 5 * 60_000,
  })
}

/** "Lead Orbit" alone, or "Lead Orbit, operated by <legal name>" when the legal name differs. */
function useOperator() {
  const c = useCompany().data
  const name = c?.legal_name && c.legal_name !== 'Lead Orbit' ? c.legal_name : null
  return { company: c, operator: name ? `${name} (“we”, “us”), which operates Lead Orbit` : 'Lead Orbit (“we”, “us”)' }
}

function LegalShell({ title, lead, children, meta }: { title: string; lead: string; children: ReactNode; meta: string }) {
  usePageMeta(`${title} · Lead Orbit`, meta)
  return (
    <>
      <section className="mk-ink relative overflow-hidden px-4 pb-16 pt-[6.5rem] sm:px-6 sm:pb-20 sm:pt-[7.5rem]" aria-labelledby="legal-title">
        <Aurora />
        <div className="relative mx-auto max-w-3xl">
          <nav aria-label="Breadcrumb" className="mb-8 flex items-center gap-1.5 text-sm text-white/45">
            <Link to="/" className="hover:text-white">Home</Link>
            <ChevronRight className="size-3.5" aria-hidden />
            <span className="text-white/80" aria-current="page">{title}</span>
          </nav>
          <h1 id="legal-title" className="text-balance text-4xl font-semibold tracking-[-0.03em] sm:text-5xl">{title}</h1>
          <p className="mt-5 max-w-2xl text-lg leading-relaxed text-white/65">{lead}</p>
          <p className="mt-6 text-sm text-white/40">Last updated: {UPDATED}</p>
        </div>
      </section>
      <div className="px-4 py-14 sm:px-6 sm:py-20">
        <article className="mx-auto max-w-3xl space-y-10 text-[15.5px] leading-relaxed text-muted-foreground">{children}</article>
      </div>
    </>
  )
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <h2 className="text-xl font-semibold tracking-tight text-foreground">{title}</h2>
      {children}
    </section>
  )
}

function List({ items }: { items: ReactNode[] }) {
  return (
    <ul className="list-disc space-y-1.5 pl-5 marker:text-primary/60">
      {items.map((it, i) => (
        <li key={i}>{it}</li>
      ))}
    </ul>
  )
}

const A = ({ to, children }: { to: string; children: ReactNode }) =>
  to.startsWith('mailto:') || to.startsWith('tel:') ? (
    <a href={to} className="font-medium text-primary underline-offset-4 hover:underline">{children}</a>
  ) : (
    <Link to={to} className="font-medium text-primary underline-offset-4 hover:underline">{children}</Link>
  )

function SupportLine() {
  const c = useCompany().data
  const email = SUPPORT_EMAIL
  return (
    <p>
      Write to <A to={`mailto:${email}`}>{email}</A>
      {c?.phone && (
        <>
          {' '}or call <A to={`tel:${c.phone.replace(/\s+/g, '')}`}>{c.phone}</A>
        </>
      )}
      . You can also reach us through the <A to="/contact">Contact us</A> page.
    </p>
  )
}

/* ------------------------------------------------------------------ Contact us */

export function ContactPage() {
  const { data: c, isLoading } = useCompany()
  const email = SUPPORT_EMAIL
  const cards = [
    { icon: Mail, title: 'Customer support', body: <A to={`mailto:${email}`}>{email}</A>, note: 'Questions about your account, billing, refunds or the product.' },
    { icon: Mail, title: 'Business enquiries', body: <A to={`mailto:${BUSINESS_EMAIL}`}>{BUSINESS_EMAIL}</A>, note: 'Partnerships, agencies and larger teams.' },
    ...(c?.phone ? [{ icon: Phone, title: 'Phone', body: <A to={`tel:${c.phone.replace(/\s+/g, '')}`}>{c.phone}</A>, note: 'Monday to Saturday, during Indian business hours.' }] : []),
  ]
  return (
    <LegalShell
      title="Contact us"
      lead="We’re happy to help with sign-up, billing, refunds or anything about Lead Orbit. We aim to reply within one business day."
      meta="Contact Lead Orbit: customer support, business enquiries and our registered business details."
    >
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2" data-testid="contact-cards">
        {cards.map(({ icon: Icon, title, body, note }) => (
          <div key={title} className="rounded-2xl border bg-card p-5 shadow-card">
            <Icon className="mb-3 size-5 text-primary" aria-hidden />
            <h2 className="font-semibold text-foreground">{title}</h2>
            <p className="mt-1.5 break-all">{body}</p>
            <p className="mt-1.5 text-sm">{note}</p>
          </div>
        ))}
        <div className="rounded-2xl border bg-card p-5 shadow-card sm:col-span-2">
          <Building2 className="mb-3 size-5 text-primary" aria-hidden />
          <h2 className="font-semibold text-foreground">Business details</h2>
          {isLoading ? (
            <p className="mt-1.5">Loading…</p>
          ) : (
            <dl className="mt-2 grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-[10rem_1fr]">
              <dt className="text-sm font-medium text-foreground">Business name</dt>
              <dd>{c?.legal_name ?? 'Lead Orbit'}</dd>
              {c?.address && (
                <>
                  <dt className="text-sm font-medium text-foreground">Registered address</dt>
                  <dd className="whitespace-pre-line">{c.address}</dd>
                </>
              )}
              {c?.gstin && (
                <>
                  <dt className="text-sm font-medium text-foreground">GSTIN</dt>
                  <dd>{c.gstin}</dd>
                </>
              )}
              <dt className="text-sm font-medium text-foreground">Website</dt>
              <dd>{window.location.host}</dd>
            </dl>
          )}
        </div>
      </div>
      <Part title="Payments and refunds">
        <p>
          For a payment that was debited but not added to your wallet, or for a refund, write to us with your registered email address and the
          payment’s order ID (shown in Billing → Payment history). Read our <A to="/refund-policy">Refunds &amp; Cancellations</A> policy for
          timelines.
        </p>
      </Part>
      <Part title="Privacy requests and grievances">
        <p>
          To see, correct or erase your personal data, or to raise a grievance under the Digital Personal Data Protection Act, 2023, write to{' '}
          <A to={`mailto:${email}`}>{email}</A> with the subject “Privacy request”. See our <A to="/privacy-policy">Privacy policy</A>.
        </p>
      </Part>
    </LegalShell>
  )
}

/* ------------------------------------------------------------------ Terms & Conditions */

export function TermsPage() {
  const { operator } = useOperator()
  return (
    <LegalShell
      title="Terms & Conditions"
      lead="These terms apply when you create a Lead Orbit account or use our website, apps and services. Please read them carefully."
      meta="The terms and conditions for using Lead Orbit: accounts, plans and pricing in INR, the prepaid wallet, acceptable use and liability."
    >
      <Part title="1. Who we are">
        <p>
          Lead Orbit is a software service for capturing, following up and managing sales leads. It is provided by {operator}. By creating an
          account or using the service you (“you”, the “customer”) agree to these terms on behalf of yourself and the business you represent.
        </p>
      </Part>
      <Part title="2. Our services">
        <p>Lead Orbit is sold as an online subscription service (software as a service). It includes:</p>
        <List items={PRODUCTS.map((p) => <><Link to={`/products/${p.slug}`} className="font-medium text-foreground hover:text-primary">{p.name}</Link>: {p.line}</>)} />
        <p>
          Features marked “coming soon” are not yet available and are not charged. Plans, what each includes and all prices are listed on our{' '}
          <A to="/pricing">Pricing</A> page.
        </p>
      </Part>
      <Part title="3. Accounts">
        <List
          items={[
            'You must be at least 18 years old and use Lead Orbit for business purposes.',
            'Give accurate details when you sign up, keep your password safe, and turn on two-factor sign-in where you can. You are responsible for everything done through your account and by the team members you invite.',
            'Tell us straight away at the support email below if you think your account has been misused.',
          ]}
        />
      </Part>
      <Part title="4. Plans, prices and payment">
        <List
          items={[
            <>All prices for customers in India are in Indian Rupees (INR). Taxes such as GST are added where applicable and shown before you pay. Customers in other countries are shown prices in their own currency.</>,
            <>The <strong className="text-foreground">Starter</strong> plan has no monthly fee. The <strong className="text-foreground">Pro</strong> plan has a monthly fee shown on the Pricing page.</>,
            <>Usage, such as emails sent, AI replies and call minutes, is paid from a <strong className="text-foreground">prepaid wallet</strong> at the rates shown on the Pricing page and in your account. You add credit to the wallet with an online payment through our payment partner (Cashfree Payments). We do not store your card or bank details.</>,
            'The Pro fee is taken from your wallet at the start of each monthly period. If the wallet cannot cover it, your account is notified and, after a short grace period, moves to Starter.',
            'We may change prices with at least 30 days’ notice by email or in the app. Changes never affect credit you have already paid for or a period you have already paid.',
          ]}
        />
      </Part>
      <Part title="5. Cancellation and refunds">
        <p>
          You can cancel Pro or close your account at any time. How cancellations and refunds of wallet credit work is explained in our{' '}
          <A to="/refund-policy">Refunds &amp; Cancellations</A> policy, which forms part of these terms.
        </p>
      </Part>
      <Part title="6. Acceptable use">
        <p>You agree not to use Lead Orbit to:</p>
        <List
          items={[
            'send spam or messages to people who have not agreed to hear from you, where the law requires that agreement;',
            'break any law that applies to your messages and calls, including the Digital Personal Data Protection Act, 2023, the Information Technology Act, 2000, TRAI’s rules on commercial communication, and the anti-spam and telemarketing laws of the countries you contact;',
            'send content that is unlawful, misleading, harassing, or that infringes anyone’s rights;',
            'attack, overload, reverse engineer or try to get around the limits or security of the service, or resell it without our written permission.',
          ]}
        />
        <p>We may suspend sending, or your account, to stop a breach of these rules, to protect our infrastructure or to comply with the law. We will tell you why unless the law prevents us.</p>
      </Part>
      <Part title="7. Your data">
        <List
          items={[
            'The contacts, messages and other data you put into Lead Orbit belong to you. We process them only to provide the service to you, as described in our Privacy policy, and you can export or delete them at any time.',
            'You are responsible for having a lawful basis, such as consent, for the personal data you collect and the messages you send. Lead Orbit records consent evidence to help you show this.',
            'Prospect finder results come from open data and public websites. You are responsible for contacting prospects only as the law allows.',
          ]}
        />
      </Part>
      <Part title="8. AI features">
        <p>
          AI replies, drafts and summaries are generated automatically and can be wrong. Check important information before relying on it. AI agents
          only act within the permissions you give them, and changes prepared by the AI assistant need your confirmation.
        </p>
      </Part>
      <Part title="9. Third-party services">
        <p>
          Some features depend on other providers, such as payment, email, calling, Google Calendar and Slack. Their own terms apply to them, and we
          are not responsible for their availability.
        </p>
      </Part>
      <Part title="10. Availability and changes">
        <p>
          We work to keep Lead Orbit available and secure, but we do not promise it will be uninterrupted or error-free. We may improve, change or
          remove features. If we remove a paid feature you rely on, you may cancel and ask for a refund of unused wallet credit.
        </p>
      </Part>
      <Part title="11. Intellectual property">
        <p>
          Lead Orbit, its software, design and brand belong to us or our licensors. You get a limited, non-transferable right to use the service
          while your account is active and you follow these terms.
        </p>
      </Part>
      <Part title="12. Limitation of liability">
        <p>
          To the extent the law allows, we are not liable for indirect or consequential losses, such as lost profits, revenue or data, and our total
          liability for any claim is limited to the amount you paid us in the three months before the claim arose.
        </p>
      </Part>
      <Part title="13. Ending the agreement">
        <p>
          You can stop using Lead Orbit and close your account at any time. We may end or suspend your account for a serious or repeated breach of
          these terms, with notice where reasonable. After an account is closed we delete its data within a reasonable time, unless the law
          requires us to keep it.
        </p>
      </Part>
      <Part title="14. Governing law">
        <p>
          These terms are governed by the laws of India. Any dispute will be subject to the jurisdiction of the courts in India that have
          jurisdiction over our registered office. We will always try to resolve a complaint with you directly first.
        </p>
      </Part>
      <Part title="15. Changes to these terms">
        <p>We may update these terms. We will tell you about important changes by email or in the app before they take effect.</p>
      </Part>
      <Part title="16. Contact">
        <SupportLine />
      </Part>
    </LegalShell>
  )
}

/* ------------------------------------------------------------------ Refunds & Cancellations */

export function RefundPolicyPage() {
  const { operator } = useOperator()
  return (
    <LegalShell
      title="Refunds & Cancellations"
      lead="How cancelling a plan works, which payments can be refunded, and how long a refund takes."
      meta="Lead Orbit refund and cancellation policy: Pro plan cancellation, refunds of unused prepaid wallet credit in INR, and refund timelines."
    >
      <p>
        This policy is part of the <A to="/terms">Terms &amp; Conditions</A> of Lead Orbit, provided by {operator}. All amounts for customers in
        India are in Indian Rupees (INR).
      </p>
      <Part title="1. Cancelling the Pro plan">
        <List
          items={[
            'You can cancel Pro at any time from Billing in your account. There is no cancellation fee.',
            'Pro stays active until the end of the monthly period you have already paid for, and then your account moves to the free Starter plan. Nothing is charged after that.',
            'You can undo the cancellation at any time before the period ends.',
            'The Pro fee for a period that has already started is not refunded, including for the part of the month after you cancel.',
          ]}
        />
      </Part>
      <Part title="2. Refunds of prepaid wallet credit">
        <List
          items={[
            'You can ask for a refund of wallet credit you have paid for and not yet used, for example when you stop using Lead Orbit.',
            'Refunds are made for payments made in the last 180 days, back to the original payment method (card, UPI, net banking or wallet) through our payment partner, Cashfree Payments. We do not refund in cash or to a different account.',
            'The amount refunded is what you paid for the unused credit, including the GST charged on it. A credit note or refund receipt is emailed to you.',
            'Free credit, such as welcome or promotional credit, has no cash value and is not refundable.',
          ]}
        />
      </Part>
      <Part title="3. Usage that is not refundable">
        <p>
          Charges for services already delivered, such as emails sent, AI replies generated, call minutes and prospects researched, are not
          refundable. If you were charged because of a fault on our side, for example a duplicate charge or a message that was charged but never
          sent, we will credit it back to your wallet or refund it.
        </p>
      </Part>
      <Part title="4. Failed or duplicate payments">
        <p>
          If money was debited from your account but the payment failed or your wallet was not credited, it is usually reversed by your bank or
          payment provider automatically within 5–7 working days. If it is not, write to us with the order ID and we will either credit your wallet
          or refund the payment.
        </p>
      </Part>
      <Part title="5. How to ask for a refund">
        <List
          items={[
            'Email us from the address registered on your account, with your organization name, the payment’s order ID (Billing → Payment history) and the reason for the refund.',
            'We review requests within 3 working days and tell you the outcome by email.',
            'Once approved, the refund is started the same day. It normally reaches your original payment method within 5–7 working days, depending on your bank.',
          ]}
        />
      </Part>
      <Part title="6. Closing your account">
        <p>
          You can close your account at any time. If you close it with unused paid credit, ask for a refund as described above before closing, or
          within 30 days after. Data in a closed account is deleted as described in our <A to="/privacy-policy">Privacy policy</A>.
        </p>
      </Part>
      <Part title="7. Contact">
        <SupportLine />
      </Part>
    </LegalShell>
  )
}

/* ------------------------------------------------------------------ Privacy policy */

export function PrivacyPolicyPage() {
  const { operator } = useOperator()
  const email = SUPPORT_EMAIL
  return (
    <LegalShell
      title="Privacy policy"
      lead="What personal data Lead Orbit collects, why, who it is shared with, and the choices and rights you have."
      meta="Lead Orbit privacy policy: the data we collect, how it is used and shared, how long it is kept, and your rights under the DPDP Act."
    >
      <Part title="1. Who is responsible">
        <p>
          This policy explains how {operator} handles personal data. For the account, billing and website data described below, we decide how it is
          used (we are the “data fiduciary”). For the contacts and messages our customers put into Lead Orbit, the customer decides how they are used
          and we process them only on the customer’s instructions (we are a “data processor”).
        </p>
      </Part>
      <Part title="2. Data we collect">
        <List
          items={[
            <><strong className="text-foreground">Account data:</strong> your name, email address, phone number (if given), password (stored only as a secure hash), organization details and team members.</>,
            <><strong className="text-foreground">Billing data:</strong> wallet top-ups, invoices, GSTIN and billing address if you give them. Card, UPI and bank details are handled by our payment partner, Cashfree Payments; we never see or store them.</>,
            <><strong className="text-foreground">Usage data:</strong> sign-in times, IP address, device and browser, and the actions you take in the app, used for security, audit logs and support.</>,
            <><strong className="text-foreground">Customer data:</strong> contacts, form submissions, chats, emails, call transcripts and summaries, bookings and other data you or your website visitors put into Lead Orbit.</>,
          ]}
        />
      </Part>
      <Part title="3. How we use it">
        <List
          items={[
            'to provide, secure and support the service, and to send service emails such as invitations, alerts, receipts and invoices;',
            'to process payments, refunds and taxes, and to meet our legal and accounting duties;',
            'to prevent fraud, spam and abuse;',
            'to improve Lead Orbit, using aggregated information wherever we can.',
          ]}
        />
        <p>We do not sell personal data, and we do not use customer data to advertise to anyone.</p>
      </Part>
      <Part title="4. Who we share it with">
        <p>Only with service providers that help us run Lead Orbit, under contracts that protect the data, and only as needed:</p>
        <List
          items={[
            'Amazon Web Services (hosting);',
            'email delivery providers such as Amazon SES (sending your emails);',
            'Cashfree Payments (payments and refunds);',
            'Sarvam AI (speech recognition and voices for AI phone calls, where you use them);',
            'Vobiz (phone numbers you buy in Lead Orbit, their calls, and the KYC check Indian rules require for them);',
            'OpenRouter and the AI model providers it routes to (AI replies, drafts and summaries), called without asking them to store your data;',
            'Google (Calendar and Gmail), Microsoft (Outlook and Microsoft 365) and Slack, only if you connect them.',
          ]}
        />
        <p>
          <strong className="text-foreground">AI assistants you connect.</strong> If you connect Lead Orbit to Claude (by Anthropic) or another AI
          assistant through our connector, then each time you ask it something, the records it needs to answer (for example contacts, deals, notes,
          tasks, form submissions and bookings) are sent to that assistant. This happens only after you sign in and approve the connection, only
          within your own permissions, and only for the workspace you chose. That data is then handled by the assistant’s provider under your own
          account and agreement with them, for example Anthropic’s terms and privacy policy for Claude. You can see and end these connections at any
          time in Settings → Integrations, and changing your password ends them too.
        </p>
        <p>We may also disclose data when the law requires it, or to protect the rights and safety of our users and the public.</p>
      </Part>
      <Part title="5. Google Calendar data">
        <p>
          Booking page hosts can choose to connect their Google Calendar. When you connect it, Lead Orbit uses Google’s APIs only to:
        </p>
        <List
          items={[
            'read the free and busy times of your calendars, so times you are busy are not offered on your booking pages (we never see event titles, descriptions or guests);',
            'read the names of your calendars, so you can choose which one new bookings are added to;',
            'create, update and delete the calendar events for bookings made through your booking pages;',
            'show which Google account is connected, using its email address.',
          ]}
        />
        <p>
          Google access tokens are stored encrypted and used only for these features. We do not sell this data, share it with others, use it for
          advertising, or use it to train AI models, and no person at Lead Orbit reads it except where you ask us to for support, for security, or
          where the law requires. You can disconnect Google Calendar at any time from Account → Calendar or from your Google account settings;
          we then delete the stored tokens.
        </p>
        <p>
          Lead Orbit’s use and transfer of information received from Google APIs to any other app will adhere to the{' '}
          <a href="https://developers.google.com/terms/api-services-user-data-policy" target="_blank" rel="noreferrer" className="font-medium text-primary underline-offset-4 hover:underline">
            Google API Services User Data Policy
          </a>
          , including the Limited Use requirements.
        </p>
      </Part>
      <Part title="6. Gmail and Microsoft mailboxes (Outreach)">
        <p>
          Customers on the Pro plan can connect their own work mailbox to send their cold email sequences from it, by signing in with Google or
          Microsoft. Connecting a mailbox is always your choice and you can disconnect it at any time.
        </p>
        <p>
          <strong>Gmail.</strong> We ask Google only for permission to send email (the <code>gmail.send</code> scope), plus your email address. Lead
          Orbit uses it only to send the emails of your Outreach sequences, and the replies you write in Lead Orbit’s inbox, from your Gmail
          address: emails you wrote or approved, to the people you chose. We cannot read, search, change or delete anything in your Gmail mailbox.
          So that replies can be tracked, these emails carry a reply-to address at Lead Orbit; replies arrive in your Lead Orbit inbox and, unless
          you turn it off, a copy is forwarded to your Gmail.
        </p>
        <p>
          <strong>Microsoft.</strong> We ask Microsoft for permission to send email as you and to read your mailbox (Mail.Send, Mail.Read), plus your
          basic profile. Lead Orbit uses them only to send your Outreach emails and the replies you write in Lead Orbit, and to find the replies and
          bounces to emails it sent, so sequences stop when someone answers and replies appear in your Lead Orbit inbox. Other messages in your
          mailbox are not copied or kept.
        </p>
        <p>
          Access tokens are stored encrypted and used only for these features. We do not sell this data, share it with others, use it for
          advertising, or use it to train AI models, and no person at Lead Orbit reads it except where you ask us to for support, for security, or
          where the law requires. When you disconnect a mailbox we delete its tokens and, for Google, also revoke our access unless the same Google
          account is still connected to Lead Orbit for something else, such as Calendar; you can also remove
          Lead Orbit’s access from your Google or Microsoft account settings at any time.
        </p>
        <p>
          Lead Orbit’s use and transfer of information received from Google APIs to any other app will adhere to the{' '}
          <a href="https://developers.google.com/terms/api-services-user-data-policy" target="_blank" rel="noreferrer" className="font-medium text-primary underline-offset-4 hover:underline">
            Google API Services User Data Policy
          </a>
          , including the Limited Use requirements.
        </p>
      </Part>
      <Part title="7. Cookies">
        <p>
          We use only essential cookies and browser storage, to keep you signed in, remember your settings and protect against attacks. We do not use
          advertising or third-party tracking cookies.
        </p>
      </Part>
      <Part title="8. How long we keep it">
        <p>
          We keep account data while your account is active. After an account is closed we delete or anonymize its data within 90 days, except
          billing and tax records, which we keep for as long as Indian law requires (usually 8 years). Customers can delete their contacts and data at
          any time.
        </p>
      </Part>
      <Part title="9. Security">
        <p>
          Data is encrypted in transit, access is limited to people who need it, sign-in supports two-factor authentication, and sensitive actions
          are recorded in an audit log. No system is perfectly secure, so we will tell you and the authorities about a breach as the law requires.
        </p>
      </Part>
      <Part title="10. Your rights">
        <p>Under the Digital Personal Data Protection Act, 2023 and other laws that apply to you, you can:</p>
        <List
          items={[
            'ask what personal data we hold about you and get a copy;',
            'ask us to correct, complete or update it;',
            'withdraw consent and ask us to erase it, unless we must keep it by law;',
            'nominate someone to exercise your rights if you cannot;',
            'raise a grievance with us, and then with the Data Protection Board of India if you are not satisfied.',
          ]}
        />
        <p>
          If you are a contact of one of our customers, for example you filled in a form on their website, the business you gave your details to is
          responsible for your data. You can use the “Manage my data” link in their emails, or write to us and we will pass your request on.
        </p>
      </Part>
      <Part title="11. Grievances and contact">
        <p>
          Send privacy requests and grievances to <A to={`mailto:${email}`}>{email}</A> with the subject “Privacy request”. We acknowledge requests
          within 7 days and resolve them within 30 days.
        </p>
      </Part>
      <Part title="12. Changes">
        <p>We may update this policy. We will tell you about important changes by email or in the app before they take effect.</p>
      </Part>
    </LegalShell>
  )
}
