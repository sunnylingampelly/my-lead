import { useEffect, useState } from 'react'
import { ArrowRight, Gift, X } from 'lucide-react'
import { useAuth } from '@/hooks/useAuth'
import { appHref } from '@/lib/hosts'
import { usePublicPricing } from '../pricing'

const HEIGHT = 44 // px, kept in step with the header offset below
const DISMISS_KEY = 'lo-promo-dismissed'

/**
 * The thin bar above the header advertising the welcome credit. The amount is read live from /public/pricing
 * (TRIAL_CREDIT_INR on the server), so the offer always matches what new accounts actually get; with no welcome
 * credit (payments not live, or turned off) there is no bar. Hidden for signed-in visitors and once dismissed
 * (until the amount changes). It scrolls away with the page; the fixed header follows it up via --mk-top.
 */
export function PromoBanner() {
  const { status } = useAuth()
  const q = usePublicPricing('INR')
  const amount = q.data?.welcome_credit
  const [dismissed, setDismissed] = useState(() => {
    try {
      return localStorage.getItem(DISMISS_KEY)
    } catch {
      return null
    }
  })
  const show = !!amount && status !== 'authenticated' && dismissed !== String(amount)
  const label = amount ? `₹${amount.toLocaleString('en-IN', { maximumFractionDigits: 2 })}` : ''

  useEffect(() => {
    const root = document.documentElement
    if (!show) {
      root.style.removeProperty('--mk-top')
      return
    }
    const sync = () => root.style.setProperty('--mk-top', `${Math.max(0, HEIGHT - window.scrollY)}px`)
    sync()
    window.addEventListener('scroll', sync, { passive: true })
    return () => {
      window.removeEventListener('scroll', sync)
      root.style.removeProperty('--mk-top')
    }
  }, [show])

  if (!show) return null

  const dismiss = () => {
    try {
      localStorage.setItem(DISMISS_KEY, String(amount))
    } catch {
      // ignore: it just comes back on the next page view
    }
    setDismissed(String(amount))
  }

  return (
    <aside
      aria-label="Welcome offer"
      className="relative z-[51] flex items-center justify-center gap-3 bg-[linear-gradient(90deg,#4c1d95_0%,#5b21b6_35%,#4338ca_70%,#3730a3_100%)] px-10 text-white"
      style={{ height: HEIGHT }}
    >
      <Gift className="hidden size-4 shrink-0 text-amber-300 sm:block" aria-hidden />
      <p className="truncate text-[13px] sm:text-sm">
        <span className="sm:hidden">Get {label} free in your wallet</span>
        <span className="hidden sm:inline">
          New to Lead Orbit? Get <strong className="font-semibold">{label} free</strong> in your wallet when you sign up and verify your email.
        </span>
      </p>
      <a
        href={appHref('/register')}
        className="group inline-flex h-7 shrink-0 items-center gap-1 rounded-full bg-gradient-to-b from-amber-300 to-amber-400 px-3 text-[13px] font-semibold text-slate-900 shadow-[0_4px_14px_-4px_rgb(251_191_36/0.7)] transition hover:from-amber-200"
      >
        Claim {label}
        <ArrowRight className="size-3.5 transition-transform group-hover:translate-x-0.5" aria-hidden />
      </a>
      <button
        type="button"
        onClick={dismiss}
        className="absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-1.5 text-white/60 transition hover:bg-white/10 hover:text-white"
        aria-label="Dismiss offer"
      >
        <X className="size-4" />
      </button>
    </aside>
  )
}
