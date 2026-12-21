import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { Cookie, X } from 'lucide-react'
import { cn } from '@/lib/utils'
import { getConsent, OPEN_EVENT, saveConsent, type ConsentCategory } from '../consent'

const CATEGORIES: { key: 'necessary' | ConsentCategory; title: string; text: string }[] = [
  {
    key: 'necessary',
    title: 'Strictly necessary',
    text: 'Keep you signed in and remember your page theme and this choice. Always on.',
  },
  {
    key: 'analytics',
    title: 'Analytics',
    text: 'Help us understand which pages are useful so we can improve the site. Counted without identifying you.',
  },
  {
    key: 'marketing',
    title: 'Marketing',
    text: 'Measure our ads and show you relevant Lead Orbit offers on other sites.',
  },
]

function Switch({ on, locked, onChange, label }: { on: boolean; locked?: boolean; onChange?: (v: boolean) => void; label: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      disabled={locked}
      onClick={() => onChange?.(!on)}
      className={cn(
        'relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2',
        on ? 'bg-indigo-600' : 'bg-slate-300 dark:bg-white/20',
        locked && 'cursor-not-allowed opacity-60',
      )}
    >
      <span className={cn('inline-block size-5 rounded-full bg-white shadow transition-transform', on ? 'translate-x-[22px]' : 'translate-x-0.5')} />
    </button>
  )
}

/**
 * The cookie banner: asks once (and again after 12 months), with "Accept all", "Reject all" and per-category
 * preferences given equal weight, as the DPDP Act, GDPR and the ePrivacy rules expect. Non-blocking: the page stays
 * usable. The footer's "Cookie settings" reopens it.
 */
export function CookieConsent() {
  const [open, setOpen] = useState(false)
  const [details, setDetails] = useState(false)
  const [prefs, setPrefs] = useState({ analytics: false, marketing: false })
  const first = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    // Wait a moment after load so the banner doesn't compete with the first paint.
    const t = window.setTimeout(() => {
      if (!getConsent()) setOpen(true)
    }, 900)
    const reopen = () => {
      const c = getConsent()
      setPrefs({ analytics: !!c?.analytics, marketing: !!c?.marketing })
      setDetails(true)
      setOpen(true)
    }
    window.addEventListener(OPEN_EVENT, reopen)
    return () => {
      window.clearTimeout(t)
      window.removeEventListener(OPEN_EVENT, reopen)
    }
  }, [])

  useEffect(() => {
    // Only when the visitor opened the preferences: the first-visit banner shouldn't pull focus from the page.
    if (open && details) first.current?.focus({ preventScroll: true })
  }, [open, details])

  const done = (choice: { analytics: boolean; marketing: boolean }) => {
    saveConsent(choice)
    setOpen(false)
    setDetails(false)
  }

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          role="dialog"
          aria-modal="false"
          aria-labelledby="cookie-title"
          aria-describedby="cookie-text"
          initial={{ opacity: 0, y: 24 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: 16 }}
          transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
          onKeyDown={(e) => {
            if (e.key === 'Escape' && details && getConsent()) setOpen(false)
          }}
          className="fixed inset-x-3 bottom-3 z-[60] max-h-[calc(100vh-24px)] overflow-y-auto rounded-3xl border border-slate-200 dark:border-white/10 bg-white dark:bg-[#15141f] p-5 text-slate-700 dark:text-white/80 shadow-[0_30px_80px_-20px_rgb(15_23_42/0.45)] sm:inset-x-auto sm:bottom-5 sm:left-5 sm:w-[27rem] sm:p-6"
        >
          <div className="flex items-start gap-3">
            <span className="grid size-10 shrink-0 place-items-center rounded-2xl bg-gradient-to-br from-indigo-500 to-violet-600 text-white">
              <Cookie className="size-5" aria-hidden />
            </span>
            <div className="min-w-0 flex-1">
              <h2 id="cookie-title" className="text-base font-semibold text-slate-900 dark:text-white">
                {details ? 'Cookie preferences' : 'We value your privacy'}
              </h2>
              <p id="cookie-text" className="mt-1 text-[13.5px] leading-relaxed text-slate-600 dark:text-white/70">
                {details ? (
                  'Choose which optional cookies we may use. You can change this any time from “Cookie settings” in the footer.'
                ) : (
                  <>
                    We use essential cookies to make this site work. With your OK, we’d also use analytics and marketing cookies to improve it.
                    Read our{' '}
                    <Link to="/privacy-policy" className="font-medium text-indigo-600 dark:text-indigo-300 underline-offset-2 hover:underline">
                      privacy policy
                    </Link>
                    .
                  </>
                )}
              </p>
            </div>
            {details && getConsent() && (
              <button type="button" onClick={() => setOpen(false)} className="-mr-1 -mt-1 rounded-full p-1.5 text-slate-400 dark:text-white/45 hover:bg-slate-100 dark:hover:bg-white/10 hover:text-slate-700 dark:hover:text-white" aria-label="Close">
                <X className="size-4" />
              </button>
            )}
          </div>

          {details && (
            <ul className="mt-5 space-y-2">
              {CATEGORIES.map((c) => {
                const locked = c.key === 'necessary'
                const on = locked || prefs[c.key as ConsentCategory]
                return (
                  <li key={c.key} className="flex items-start gap-4 rounded-2xl bg-slate-50 dark:bg-white/[0.04] p-3.5">
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium text-slate-900 dark:text-white">{c.title}</p>
                      <p className="mt-0.5 text-xs leading-relaxed text-slate-500 dark:text-white/55">{c.text}</p>
                    </div>
                    <Switch
                      on={on}
                      locked={locked}
                      label={c.title}
                      onChange={(v) => setPrefs((p) => ({ ...p, [c.key]: v }))}
                    />
                  </li>
                )
              })}
            </ul>
          )}

          <div className="mt-5 grid grid-cols-2 gap-2">
            {details ? (
              <>
                <button ref={first} type="button" onClick={() => done(prefs)} className="h-10 rounded-full border border-slate-300 dark:border-white/15 bg-white dark:bg-[#15141f] text-sm font-medium text-slate-900 dark:text-white transition hover:bg-slate-50 dark:hover:bg-white/[0.06]">
                  Save choices
                </button>
                <button type="button" onClick={() => done({ analytics: true, marketing: true })} className="h-10 rounded-full bg-indigo-600 text-sm font-medium text-white transition hover:bg-indigo-500">
                  Accept all
                </button>
              </>
            ) : (
              <>
                <button ref={first} type="button" onClick={() => done({ analytics: false, marketing: false })} className="h-10 rounded-full border border-slate-300 dark:border-white/15 bg-white dark:bg-[#15141f] text-sm font-medium text-slate-900 dark:text-white transition hover:bg-slate-50 dark:hover:bg-white/[0.06]">
                  Reject all
                </button>
                <button type="button" onClick={() => done({ analytics: true, marketing: true })} className="h-10 rounded-full bg-indigo-600 text-sm font-medium text-white transition hover:bg-indigo-500">
                  Accept all
                </button>
                <button type="button" onClick={() => setDetails(true)} className="col-span-2 h-9 text-sm font-medium text-indigo-600 dark:text-indigo-300 hover:underline">
                  Manage preferences
                </button>
              </>
            )}
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
