import { useEffect, useState } from 'react'
import { ArrowRight, BadgeCheck, MessageSquareQuote, Star, X } from 'lucide-react'
import { usePublicTestimonials } from '@/api/testimonials'
import { appHref } from '@/lib/hosts'
import { Reveal } from '../components/Reveal'
import { G2_REVIEW_URL, QUOTES, type Quote } from './testimonialData'

/** "What our customers say": rows of review cards drifting sideways, alternating direction (paused on hover, still
 * for reduced motion). Quotes come from customers in the app, approved in Admin > Testimonials
 * (GET /public/testimonials), plus any in home/testimonialData.ts. While there are none it invites customers to rate
 * Lead Orbit; quotes are never invented. */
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

function rowsFor(quotes: Item[]): Item[][] {
  const n = quotes.length >= 9 ? 3 : quotes.length >= 4 ? 2 : 1
  const rows: Item[][] = Array.from({ length: n }, () => [])
  quotes.forEach((q, i) => rows[i % n].push(q))
  return rows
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
    <section id="testimonials" aria-labelledby="testimonials-title" className="relative scroll-mt-20 overflow-hidden py-24 sm:py-32">
      <div
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(hsl(var(--border))_1.2px,transparent_1.2px)] [background-size:18px_18px] [mask-image:linear-gradient(to_bottom,transparent,black_15%,black_85%,transparent)]"
        aria-hidden
      />
      <Reveal className="relative mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-6 px-4 sm:px-6">
        <h2 id="testimonials-title" className="text-4xl font-semibold tracking-[-0.03em] text-foreground sm:text-5xl">
          What our customers say
        </h2>
        {G2_REVIEW_URL && <G2Badge />}
      </Reveal>

      {quotes.length === 0 && <Invite />}

      {still && (
        <ul className="relative mx-auto mt-12 flex max-w-6xl flex-wrap justify-center gap-5 px-4 sm:px-6">
          {quotes.map((q) => (
            <Card key={q.name + q.text.slice(0, 20)} q={q} onOpen={setOpen} />
          ))}
        </ul>
      )}

      {quotes.length >= 4 && (
        <div className="relative mt-12 space-y-5">
          {rowsFor(quotes).map((row, i) => {
            // Repeat a short row so one copy is wider than the screen and the loop is seamless.
            const times = Math.max(1, Math.ceil(96 / (row.length * CARD_REM)))
            const items = Array.from({ length: times }, () => row).flat()
            return (
              <div key={i} className="group flex overflow-hidden" style={{ paddingLeft: i % 2 ? '0' : `${CARD_REM / 3}rem` }}>
                {[0, 1].map((copy) => (
                  <ul
                    key={copy}
                    aria-hidden={copy === 1 || undefined}
                    className={`flex shrink-0 gap-5 pr-5 motion-safe:animate-[mk-marquee_70s_linear_infinite] group-hover:[animation-play-state:paused] ${i % 2 ? 'motion-safe:[animation-direction:reverse]' : ''}`}
                  >
                    {items.map((q, k) => (
                      <Card key={`${k}-${q.name}`} q={q} onOpen={setOpen} hidden={copy === 1 || k >= row.length} />
                    ))}
                  </ul>
                ))}
              </div>
            )
          })}
        </div>
      )}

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
      <figure className="flex h-full flex-col rounded-lg border border-slate-200 bg-white p-6 text-left shadow-[0_1px_2px_rgb(15_23_42/0.04)] dark:border-white/10">
        <figcaption className="flex items-start gap-3.5">
          <span className={`grid size-11 shrink-0 place-items-center rounded-full bg-gradient-to-br ${tone(q.name)} text-sm font-semibold text-white`} aria-hidden>
            {initials(q.name)}
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-1 text-[15px] font-medium text-slate-800">
              <span className="truncate">{q.name}</span>
              {q.verified && <BadgeCheck className="size-4 shrink-0 text-indigo-600" aria-label="Verified Lead Orbit customer" />}
            </span>
            {q.role && <span className="mt-0.5 block truncate text-xs text-slate-500">{q.role.replace(' · ', ', ')}</span>}
          </span>
          {co && (
            <span className={`grid size-12 shrink-0 place-items-center rounded-xl bg-gradient-to-br ${tone(co)} text-lg font-bold text-white`} aria-hidden>
              {co[0]!.toUpperCase()}
            </span>
          )}
        </figcaption>
        <blockquote className="mt-5 text-sm leading-6 text-slate-600">
          {shown}
          {long && (
            <>
              …{' '}
              <button
                type="button"
                tabIndex={hidden ? -1 : undefined}
                onClick={() => onOpen(q)}
                className="font-medium text-indigo-600 hover:underline"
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
        className="relative w-full max-w-lg rounded-2xl bg-white p-7 text-left shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <button type="button" onClick={onClose} autoFocus className="absolute right-4 top-4 rounded-full p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700" aria-label="Close">
          <X className="size-4" />
        </button>
        <div className="flex gap-0.5" role="img" aria-label={`${q.stars} out of 5 stars`}>
          {Array.from({ length: q.stars }, (_, k) => <Star key={k} className="size-4 fill-amber-400 text-amber-400" aria-hidden />)}
        </div>
        <p className="mt-4 whitespace-pre-line text-[15px] leading-7 text-slate-700">“{q.text}”</p>
        <p className="mt-5 text-sm font-medium text-slate-900">{q.name}</p>
        {q.role && <p className="text-xs text-slate-500">{q.role.replace(' · ', ', ')}</p>}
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
      className="flex h-16 items-stretch overflow-hidden border border-slate-200 bg-white shadow-sm transition hover:shadow-md"
      aria-label="Review Lead Orbit on G2"
    >
      <span className="flex flex-col justify-center px-3">
        <span className="flex gap-px" aria-hidden>
          {Array.from({ length: 5 }, (_, k) => <Star key={k} className="size-2.5 fill-[#ff492c] text-[#ff492c]" />)}
        </span>
        <span className="mt-1 text-[11px] text-slate-700">Review us on</span>
      </span>
      <span className="grid w-16 place-items-center bg-[#ff492c] text-xl font-extrabold text-white">G2</span>
    </a>
  )
}

/** Shown until the first review is approved. */
function Invite() {
  return (
    <Reveal className="relative mx-auto mt-12 max-w-6xl px-4 sm:px-6">
      <div className="flex flex-col items-start gap-6 rounded-lg border border-slate-200 bg-white p-7 sm:flex-row sm:items-center sm:p-8">
        <span className="grid size-12 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-indigo-500 to-violet-600 text-white">
          <MessageSquareQuote className="size-6" aria-hidden />
        </span>
        <div className="flex-1">
          <p className="text-lg font-medium text-slate-900">Using Lead Orbit? Tell other businesses how it’s going.</p>
          <p className="mt-1 text-sm leading-relaxed text-slate-500">
            Rate us from your account in under a minute. With your permission, your review will appear here with your name and company.
          </p>
        </div>
        <a
          href={appHref('/account#testimonial')}
          className="group inline-flex h-11 shrink-0 items-center gap-2 rounded-full bg-gradient-to-b from-indigo-500 to-indigo-600 px-5 text-sm font-medium text-white shadow-[0_8px_24px_-8px_rgb(79_70_229/0.7)] transition hover:from-indigo-400"
        >
          Rate Lead Orbit
          <ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5" aria-hidden />
        </a>
      </div>
    </Reveal>
  )
}
