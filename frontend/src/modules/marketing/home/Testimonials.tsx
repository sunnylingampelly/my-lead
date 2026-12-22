import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, BadgeCheck, Star, X } from 'lucide-react'
import { usePublicTestimonials } from '@/api/testimonials'
import { appHref } from '@/lib/hosts'
import { Reveal } from '../components/Reveal'
import { REASONS, type Reason } from './reasonData'
import { G2_REVIEW_URL, QUOTES, type Quote } from './testimonialData'

/** "What our customers say": rows of review cards drifting sideways, alternating direction (paused on hover, still
 * for reduced motion). Quotes come from customers in the app, approved in Admin > Testimonials
 * (GET /public/testimonials), plus any in home/testimonialData.ts. While there are none it shows "Why teams choose
 * Lead Orbit" in the same cards (home/reasonData.ts): what the product does for each kind of business, never quotes
 * attributed to people. */
type Item = Quote & { verified?: boolean }

const CLAMP = 130 // characters shown on a card before "See Full Review"
const CARD_REM = 26 // card width on wide screens, used to repeat short rows so the loop never shows a gap
const TILES = ['from-indigo-500 to-violet-600', 'from-sky-500 to-blue-600', 'from-emerald-500 to-teal-600', 'from-fuchsia-500 to-pink-600', 'from-amber-500 to-orange-600', 'from-violet-600 to-indigo-700']

function tone(s: string) {
  let h = 0
  for (const c of s) h = (h * 31 + c.charCodeAt(0)) >>> 0
  return TILES[h % TILES.length]
}

function initials(name: string) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('')
}

/** "Founder · Company" → "Company" (the tile shows its first letter); no company → the person's initials. */
function company(role: string) {
  const parts = role.split(' · ')
  return parts.length > 1 ? parts[parts.length - 1] : ''
}

function rowsFor<T>(items: T[]): T[][] {
  const n = items.length >= 9 ? 3 : items.length >= 4 ? 2 : 1
  const rows: T[][] = Array.from({ length: n }, () => [])
  items.forEach((q, i) => rows[i % n].push(q))
  return rows
}

/** Rows of cards drifting sideways in alternating directions; each row is shown twice so the loop is seamless. */
function Rows<T>({ items, render }: { items: T[]; render: (item: T, key: string, hidden: boolean) => ReactNode }) {
  return (
    <div className="relative mt-12 space-y-5 [mask-image:linear-gradient(to_right,transparent,black_6%,black_94%,transparent)]">
      {rowsFor(items).map((row, i) => {
        // Repeat a short row so one copy is wider than the screen.
        const times = Math.max(1, Math.ceil(96 / (row.length * CARD_REM)))
        const all = Array.from({ length: times }, () => row).flat()
        return (
          <div key={i} className="group flex overflow-hidden" style={{ paddingLeft: i % 2 ? '0' : `${CARD_REM / 3}rem` }}>
            {[0, 1].map((copy) => (
              <ul
                key={copy}
                aria-hidden={copy === 1 || undefined}
                className={`flex shrink-0 gap-5 pr-5 motion-safe:animate-[mk-marquee_70s_linear_infinite] group-hover:[animation-play-state:paused] ${i % 2 ? 'motion-safe:[animation-direction:reverse]' : ''}`}
              >
                {all.map((item, k) => render(item, `${copy}-${k}`, copy === 1 || k >= row.length))}
              </ul>
            ))}
          </div>
        )
      })}
    </div>
  )
}

export function Testimonials() {
  const live = usePublicTestimonials()
  const [open, setOpen] = useState<Item | null>(null)
  const quotes: Item[] = [
    ...(live.data?.items ?? []).map((t) => ({ text: t.text, name: t.name, role: t.role ?? '', stars: t.stars as Quote['stars'], verified: true })),
    ...QUOTES,
  ]
  const still = quotes.length > 0 && quotes.length < 4

  return (
    <section id="testimonials" aria-labelledby="testimonials-title" className="mk-white relative scroll-mt-20 px-4 py-16 sm:px-6 sm:py-20">
      <div className="relative mx-auto max-w-6xl overflow-hidden rounded-[2.5rem] bg-[linear-gradient(135deg,#1e1b4b_0%,#3730a3_40%,#6d28d9_75%,#a855f7_100%)] py-16 text-white shadow-[0_40px_100px_-40px_rgb(67_56_202/0.7)] sm:py-20">
      <div className="pointer-events-none absolute -right-24 -top-32 size-[28rem] rounded-full bg-white/15 blur-3xl" aria-hidden />
      <div className="pointer-events-none absolute -bottom-40 -left-20 size-[26rem] rounded-full bg-fuchsia-400/25 blur-3xl" aria-hidden />
      <div className="mk-grid pointer-events-none absolute inset-0 opacity-60" aria-hidden />
      <Reveal className="relative flex flex-wrap items-end justify-between gap-6 px-6 sm:px-12">
        <div className="max-w-3xl">
          <p className="mb-4 inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.18em] text-indigo-200/90">
            <span className="h-px w-6 bg-indigo-300/60" aria-hidden />
            {quotes.length > 0 ? 'Customer reviews' : 'Built for your business'}
          </p>
          <h2 id="testimonials-title" className="text-balance text-4xl font-medium leading-[1.05] tracking-[-0.035em] sm:text-[3.25rem]">
            {quotes.length > 0 ? (
              <>
                What our <span className="bg-gradient-to-r from-indigo-200 via-violet-200 to-fuchsia-200 bg-clip-text text-transparent">customers say</span>
              </>
            ) : (
              <>
                Why teams choose <span className="bg-gradient-to-r from-indigo-200 via-violet-200 to-fuchsia-200 bg-clip-text text-transparent">Lead Orbit</span>
              </>
            )}
          </h2>
          <p className="mt-5 max-w-xl text-pretty text-lg leading-relaxed text-white/70">
            {quotes.length > 0
              ? 'Reviews from businesses using Lead Orbit every day.'
              : 'Real estate, coaching, clinics, agencies and more: here is what Lead Orbit does for each of them.'}
          </p>
        </div>
        {G2_REVIEW_URL && <G2Badge />}
      </Reveal>

      {quotes.length === 0 && (
        <>
          <Rows items={REASONS} render={(r, key, hidden) => <ReasonCard key={key} r={r} hidden={hidden} />} />
          <p className="relative mt-10 px-6 text-center text-sm text-white/65">
            Using Lead Orbit?{' '}
            <a href={appHref('/account#testimonial')} className="font-medium text-white underline-offset-4 hover:underline">
              Share your review
            </a>{' '}
            and it can appear here.
          </p>
        </>
      )}

      {still && (
        <ul className="relative mx-auto mt-12 flex flex-wrap justify-center gap-5 px-6">
          {quotes.map((q) => (
            <Card key={q.name + q.text.slice(0, 20)} q={q} onOpen={setOpen} />
          ))}
        </ul>
      )}

      {quotes.length >= 4 && (
        <Rows items={quotes} render={(q, key, hidden) => <Card key={key} q={q} onOpen={setOpen} hidden={hidden} />} />
      )}

      </div>
      {open && <FullReview q={open} onClose={() => setOpen(null)} />}
    </section>
  )
}

function Card({ q, onOpen, hidden }: { q: Item; onOpen: (q: Item) => void; hidden?: boolean }) {
  const co = company(q.role)
  const long = q.text.length > CLAMP
  const shown = long ? q.text.slice(0, CLAMP).replace(/\s+\S*$/, '').replace(/[\s.,;:!?-]+$/, '') : q.text
  return (
    <li className="w-[20rem] shrink-0 sm:w-[26rem]">
      <figure className="flex h-full flex-col rounded-3xl bg-white dark:bg-[#15141f] p-6 text-left shadow-[0_20px_50px_-24px_rgb(15_23_42/0.55)]">
        <figcaption className="flex items-start gap-3.5">
          <span className={`grid size-11 shrink-0 place-items-center rounded-full bg-gradient-to-br ${tone(q.name)} text-sm font-semibold text-white`} aria-hidden>
            {initials(q.name)}
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-1 text-[15px] font-medium text-slate-800 dark:text-white">
              <span className="truncate">{q.name}</span>
              {q.verified && <BadgeCheck className="size-4 shrink-0 text-indigo-600 dark:text-indigo-300" aria-label="Verified Lead Orbit customer" />}
            </span>
            {q.role && <span className="mt-0.5 block truncate text-xs text-slate-500 dark:text-white/55">{q.role.replace(' · ', ', ')}</span>}
          </span>
          {co && (
            <span className={`grid size-12 shrink-0 place-items-center rounded-xl bg-gradient-to-br ${tone(co)} text-lg font-bold text-white`} aria-hidden>
              {co[0]!.toUpperCase()}
            </span>
          )}
        </figcaption>
        <blockquote className="mt-5 text-sm leading-6 text-slate-600 dark:text-white/70">
          {shown}
          {long && (
            <>
              …{' '}
              <button
                type="button"
                tabIndex={hidden ? -1 : undefined}
                onClick={() => onOpen(q)}
                className="font-medium text-indigo-600 dark:text-indigo-300 hover:underline"
              >
                See Full Review
              </button>
            </>
          )}
        </blockquote>
      </figure>
    </li>
  )
}

function FullReview({ q, onClose }: { q: Item; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-slate-950/50 p-4 backdrop-blur-sm" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`Review by ${q.name}`}
        className="relative w-full max-w-lg rounded-2xl bg-white dark:bg-[#15141f] p-7 text-left shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <button type="button" onClick={onClose} autoFocus className="absolute right-4 top-4 rounded-full p-1.5 text-slate-400 dark:text-white/45 hover:bg-slate-100 dark:hover:bg-white/10 hover:text-slate-700 dark:hover:text-white" aria-label="Close">
          <X className="size-4" />
        </button>
        <div className="flex gap-0.5" role="img" aria-label={`${q.stars} out of 5 stars`}>
          {Array.from({ length: q.stars }, (_, k) => <Star key={k} className="size-4 fill-amber-400 text-amber-400" aria-hidden />)}
        </div>
        <p className="mt-4 whitespace-pre-line text-[15px] leading-7 text-slate-700 dark:text-white/80">“{q.text}”</p>
        <p className="mt-5 text-sm font-medium text-slate-900 dark:text-white">{q.name}</p>
        {q.role && <p className="text-xs text-slate-500 dark:text-white/55">{q.role.replace(' · ', ', ')}</p>}
      </div>
    </div>
  )
}

function G2Badge() {
  return (
    <a
      href={G2_REVIEW_URL}
      target="_blank"
      rel="noopener noreferrer"
      className="flex h-16 items-stretch overflow-hidden border border-slate-200 dark:border-white/10 bg-white dark:bg-[#15141f] shadow-sm transition hover:shadow-md"
      aria-label="Review Lead Orbit on G2"
    >
      <span className="flex flex-col justify-center px-3">
        <span className="flex gap-px" aria-hidden>
          {Array.from({ length: 5 }, (_, k) => <Star key={k} className="size-2.5 fill-[#ff492c] text-[#ff492c]" />)}
        </span>
        <span className="mt-1 text-[11px] text-slate-700 dark:text-white/80">Review us on</span>
      </span>
      <span className="grid w-16 place-items-center bg-[#ff492c] text-xl font-extrabold text-white">G2</span>
    </a>
  )
}

function ReasonCard({ r, hidden }: { r: Reason; hidden?: boolean }) {
  return (
    <li className="w-[20rem] shrink-0 sm:w-[26rem]">
      <article className="flex h-full flex-col rounded-3xl bg-white dark:bg-[#15141f] p-6 text-left shadow-[0_20px_50px_-24px_rgb(15_23_42/0.55)]">
        <header className="flex items-start gap-3.5">
          <span className={`grid size-11 shrink-0 place-items-center rounded-full bg-gradient-to-br ${tone(r.who)} text-white`} aria-hidden>
            <r.icon className="size-5" />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[15px] font-medium text-slate-800 dark:text-white">{r.who}</span>
            <span className="mt-0.5 block truncate text-xs text-slate-500 dark:text-white/55">{r.what}</span>
          </span>
        </header>
        <p className="mt-5 flex-1 text-sm leading-6 text-slate-600 dark:text-white/70">{r.text}</p>
        <Link
          to={r.href}
          tabIndex={hidden ? -1 : undefined}
          className="group mt-4 inline-flex items-center gap-1 text-sm font-medium text-indigo-600 dark:text-indigo-300 hover:underline"
        >
          See how it works
          <ArrowRight className="size-3.5 transition-transform group-hover:translate-x-0.5" aria-hidden />
        </Link>
      </article>
    </li>
  )
}
