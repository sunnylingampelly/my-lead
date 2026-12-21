import { Link } from 'react-router-dom'
import { FileCheck2, KeyRound, Mail, Moon, PhoneCall, ReceiptIndianRupee, ShieldCheck, Sun, UserRoundCheck } from 'lucide-react'
import { FacebookIcon } from '@/components/icons/FacebookIcon'
import { InstagramIcon } from '@/components/icons/InstagramIcon'
import { Logo } from '@/components/logo'
import { useAuth } from '@/hooks/useAuth'
import { appHref } from '@/lib/hosts'
import { useTheme } from '@/hooks/useTheme'
import { PRODUCTS } from '../products'
import { openCookieSettings } from '../consent'
import { useHomePath } from '../useHomePath'
import { FooterWordmark } from './FooterWordmark'

const CONTACT_EMAILS = [
  { label: 'Support', email: 'support@leadorbit.si' },
  { label: 'Business', email: 'vashynovatechnologies@gmail.com' },
]

const SOCIAL = [
  { label: 'Instagram', handle: '@leadorbit.si', href: 'https://www.instagram.com/leadorbit.si/', icon: InstagramIcon },
  { label: 'Facebook', handle: 'Lead Orbit', href: 'https://www.facebook.com/profile.php?id=61597590461013', icon: FacebookIcon },
]

const LEGAL = [
  { to: '/contact', label: 'Contact us' },
  { to: '/pricing', label: 'Pricing (INR)' },
  { to: '/terms', label: 'Terms & Conditions' },
  { to: '/refund-policy', label: 'Refunds & Cancellations' },
  { to: '/privacy-policy', label: 'Privacy policy' },
]

const BADGES = [
  { icon: ShieldCheck, label: 'DPDP consent records' },
  { icon: PhoneCall, label: 'TCPA windows' },
  { icon: ShieldCheck, label: 'UAE TDRA & PDPL' },
  { icon: FileCheck2, label: 'Consent evidence' },
  { icon: UserRoundCheck, label: 'DPDP & GDPR' },
  { icon: ReceiptIndianRupee, label: 'GST invoices' },
  { icon: KeyRound, label: 'Two-factor sign-in' },
]

function Column({ title, links }: { title: string; links: { to: string; label: string }[] }) {
  return (
    <div>
      <h2 className="text-[13px] font-bold uppercase tracking-[0.12em] text-white">{title}</h2>
      <ul className="mt-4 space-y-2.5">
        {links.map((l) => (
          <li key={l.to}>
            <Link to={l.to} className="text-[15px] text-white/70 transition hover:text-white">
              {l.label}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function Footer() {
  const { status } = useAuth()
  const { resolved, toggle } = useTheme()
  const home = useHomePath()
  const account =
    status === 'authenticated'
      ? [{ to: appHref('/workspace'), label: 'Open workspace' }]
      : [
          { to: appHref('/login'), label: 'Sign in' },
          { to: appHref('/register'), label: 'Create account' },
        ]
  return (
    <footer className="mk-ink relative overflow-hidden px-4 pt-20 sm:px-6">
      <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-indigo-400/40 to-transparent" aria-hidden />
      <div className="pointer-events-none absolute -top-40 left-1/2 h-80 w-[60rem] -translate-x-1/2 rounded-full bg-[radial-gradient(closest-side,rgb(79_70_229/0.18),transparent)]" aria-hidden />
      <div className="relative mx-auto max-w-6xl">
        <div className="grid grid-cols-2 gap-10 md:grid-cols-[1.4fr_1fr_1fr_1fr]">
          <div className="col-span-2 md:col-span-1">
            <Logo inverted />
            <p className="mt-4 max-w-xs text-sm leading-relaxed text-white/55">
              Lead capture, multichannel follow-up and CRM for growing businesses in India, the UAE and the US.
            </p>
            <div className="mt-5">
              <h2 className="text-[13px] font-bold uppercase tracking-[0.12em] text-white">Contact us</h2>
              <ul className="mt-3 space-y-2">
                {CONTACT_EMAILS.map(({ label, email }) => (
                  <li key={email}>
                    <a
                      href={`mailto:${email}`}
                      className="inline-flex items-center gap-2 break-all text-sm text-white/65 transition hover:text-white"
                    >
                      <Mail className="size-3.5 shrink-0 text-indigo-300" aria-hidden />
                      <span className="sr-only">{label}: </span>
                      {email}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
            <div className="mt-5">
              <h2 className="text-[13px] font-bold uppercase tracking-[0.12em] text-white">Follow us</h2>
              <ul className="mt-3 flex gap-2">
                {SOCIAL.map(({ label, handle, href, icon: Icon }) => (
                  <li key={label}>
                    <a
                      href={href}
                      target="_blank"
                      rel="noopener noreferrer"
                      aria-label={`Lead Orbit on ${label} (${handle}), opens in a new tab`}
                      title={`${label}: ${handle}`}
                      className="grid size-9 place-items-center rounded-full border border-white/10 bg-white/[0.04] transition hover:-translate-y-0.5 hover:border-white/25 hover:bg-white/10"
                    >
                      <Icon className="size-4" />
                    </a>
                  </li>
                ))}
              </ul>
            </div>
            <button
              type="button"
              onClick={toggle}
              className="mt-6 inline-flex items-center gap-2 rounded-full border border-white/10 px-3 py-1.5 text-xs text-white/60 transition hover:bg-white/5 hover:text-white"
            >
              {resolved === 'dark' ? <Sun className="size-3.5" aria-hidden /> : <Moon className="size-3.5" aria-hidden />}
              {resolved === 'dark' ? 'Light page theme' : 'Dark page theme'}
            </button>
          </div>
          <Column title="Products" links={PRODUCTS.slice(0, 6).map((p) => ({ to: `/products/${p.slug}`, label: p.name }))} />
          <Column title="More products" links={PRODUCTS.slice(6).map((p) => ({ to: `/products/${p.slug}`, label: p.name }))} />
          <Column
            title="Lead Orbit"
            links={[{ to: '/pricing', label: 'Pricing' }, { to: '/agencies', label: 'For agencies' }, { to: '/blog', label: 'Blog' }, { to: `${home}#flow`, label: 'How a lead flows' }, { to: `${home}#faq`, label: 'FAQ' }, ...account]}
          />
        </div>
        <nav aria-label="Policies" className="mt-12 flex flex-wrap gap-x-6 gap-y-2 text-sm">
          {LEGAL.map((l) => (
            <Link key={l.to} to={l.to} className="text-white/65 transition hover:text-white">
              {l.label}
            </Link>
          ))}
          <button type="button" onClick={openCookieSettings} className="text-white/65 transition hover:text-white">
            Cookie settings
          </button>
        </nav>
        <ul className="mt-8 flex flex-wrap gap-2 border-t border-white/[0.08] pt-8" aria-label="Compliance built in">
          {BADGES.map(({ icon: Icon, label }) => (
            <li key={label} className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1 text-xs text-white/60">
              <Icon className="size-3.5 text-indigo-300" aria-hidden /> {label}
            </li>
          ))}
        </ul>
        <div className="mt-8 flex flex-col gap-2 text-xs text-white/40 sm:flex-row sm:justify-between">
          <span>© {new Date().getFullYear()} Lead Orbit. All rights reserved.</span>
          <span>Built for India, the UAE and the US.</span>
        </div>
        <FooterWordmark />
      </div>
    </footer>
  )
}
