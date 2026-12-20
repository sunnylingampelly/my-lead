import { ArrowRight, BadgeCheck, MessageSquareQuote, Star } from 'lucide-react'
import { appHref } from '@/lib/hosts'
import { usePublicTestimonials } from '@/api/testimonials'
import { Reveal } from '../components/Reveal'
import { HEADLINE, QUOTES, RATINGS, STATS, type Quote } from './testimonialData'

/** Customers in their own words: a headline, optional stats, the review cards and the review-site ratings.
 * Quotes come from customers in the app, approved in Admin > Testimonials (GET /public/testimonials), plus any in
 * home/testimonialData.ts. While there are none it invites customers to rate Lead Orbit (never invented quotes). A few sit in a still grid; from MARQUEE_FROM on, they drift
 * in two rows in opposite directions (paused on hover, still for reduced motion). */
const MARQUEE_FROM = 4

export function Testimonials() {
  const live = usePublicTestimonials()
  const quotes: Quote[] = [
    ...(live.data?.items ?? []).map((t) => ({ text: t.text, name: t.name, role: t.role ?? '', stars: t.stars as Quote['stars'], verified: true })),
    ...QUOTES,
  ]
  const half = Math.ceil(quotes.length / 2)
  const rows = quotes.length >= 6 ? [quotes.slice(0, half), quotes.slice(half)] : [quotes]
  return (
    <section id="testimonials" aria-labelledby="testimonials-title" className="scroll-mt-20 px-4 py-24 sm:px-6 sm:py-32">
      <div className="relative mx-auto max-w-6xl overflow-hidden rounded-[2.5rem] bg-[linear-gradient(135deg,#1e1b4b_0%,#4338ca_45%,#7c3aed_80%,#a855f7_100%)] py-16 text-white shadow-[0_40px_100px_-40px_rgb(67_56_202/0.7)] sm:py-20">
        <div className="pointer-events-none absolute -right-24 -top-32 size-[28rem] rounded-full bg-white/15 blur-3xl" aria-hidden />
        <div className="pointer-events-none absolute -bottom-40 -left-20 size-[26rem] rounded-full bg-fuchsia-400/20 blur-3xl" aria-hidden />
        <Reveal className="relative">
          <h2 id="testimonials-title" className="mx-auto max-w-4xl text-balance px-6 text-center text-4xl font-medium leading-[1.05] tracking-[-0.035em] sm:text-[3.25rem]">
            {quotes.length > 0 ? (
              <>
                {HEADLINE.lead} {HEADLINE.strong} {HEADLINE.rest}
              </>
            ) : (
              'What customers say about Lead Orbit'
            )}
          </h2>
        </Reveal>
        {quotes.length === 0 && (
          <Reveal className="relative mx-auto mt-12 max-w-2xl px-6">
            <div className="rounded-3xl bg-white p-8 text-center text-slate-700 shadow-2xl sm:p-10">
              <span className="mx-auto flex size-12 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-violet-600 shadow-[0_10px_24px_-10px_rgb(99_102_241/0.8)]">
                <MessageSquareQuote className="size-6 text-white" aria-hidden />
              </span>
              <div className="mt-5 flex justify-center gap-1" aria-hidden>
                {Array.from({ length: 5 }, (_, k) => <Star key={k} className="size-5 fill-amber-400 text-amber-400" />)}
              </div>
              <p className="mt-4 text-xl font-medium tracking-[-0.01em] text-slate-900">Using Lead Orbit? Tell other businesses how it’s going.</p>
              <p className="mx-auto mt-3 max-w-md text-[15px] leading-relaxed text-slate-500">
                Rate us from your account in under a minute. With your permission, your words will appear right here, with your name and company.
              </p>
              <a
                href={appHref('/account#testimonial')}
                className="group mt-7 inline-flex h-12 items-center justify-center gap-2 rounded-full bg-gradient-to-b from-indigo-500 to-indigo-600 px-6 text-[15px] font-medium text-white shadow-[0_8px_24px_-8px_rgb(79_70_229/0.7)] transition hover:from-indigo-400"
              >
                Rate Lead Orbit
                <ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5" aria-hidden />
              </a>
            </div>
          </Reveal>
        )}
        {STATS.length > 0 && (
          <Reveal>
            <dl className="mx-auto mt-10 grid max-w-3xl divide-y divide-white/15 rounded-2xl border border-white/15 bg-white/10 px-4 backdrop-blur sm:grid-cols-3 sm:divide-x sm:divide-y-0">
              {STATS.map((s) => (
                <div key={s.label} className="px-4 py-6 text-center">
                  <dt className="sr-only">{s.label}</dt>
                  <dd className="text-4xl font-extrabold tracking-tight sm:text-5xl">{s.value}</dd>
                  <dd className="mt-2 text-sm font-semibold">{s.label}</dd>
                  {s.hint && <dd className="text-xs text-white/70">{s.hint}</dd>}
                </div>
              ))}
            </dl>
          </Reveal>
        )}
        {quotes.length === 0 ? null : quotes.length < MARQUEE_FROM ? (
          <ul className="relative mx-auto mt-12 flex max-w-6xl flex-wrap justify-center gap-5 px-6">
            {quotes.map((q) => <Card key={q.name + q.text.slice(0, 20)} q={q} still />)}
          </ul>
        ) : (
        <div className="relative mt-12 space-y-5 [mask-image:linear-gradient(to_right,transparent,black_8%,black_92%,transparent)]">
          {rows.map((row, i) => (
            <div key={i} className="group flex overflow-hidden">
              {/* The row twice, so the loop is seamless; the copy is hidden from screen readers. */}
              {[0, 1].map((copy) => (
                <ul
                  key={copy}
                  aria-hidden={copy === 1 || undefined}
                  className={`flex shrink-0 gap-5 pr-5 motion-safe:animate-[mk-marquee_60s_linear_infinite] group-hover:[animation-play-state:paused] ${i % 2 ? 'motion-safe:[animation-direction:reverse]' : ''}`}
                >
                  {row.map((q) => <Card key={q.name + q.text.slice(0, 20)} q={q} />)}
                </ul>
              ))}
            </div>
          ))}
        </div>
        )}
        {RATINGS.length > 0 && (
          <div className="mt-12 flex flex-col items-center gap-3 px-6">
            <ul className="flex flex-wrap items-center justify-center gap-x-6 gap-y-2 rounded-full bg-white px-6 py-3 text-sm text-slate-800 shadow-lg">
              {RATINGS.map((r) => (
                <li key={r.site} className="flex items-center gap-1.5">
                  <Star className="size-4 fill-amber-400 text-amber-400" aria-hidden />
                  {r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer" className="hover:underline">{r.site}</a> : r.site}
                  <strong>{r.score}/5</strong>
                  <span className="text-slate-500">({r.count.toLocaleString('en-IN')})</span>
                </li>
              ))}
            </ul>
            <p className="text-xs text-white/75">
              {RATINGS.reduce((n, r) => n + r.count, 0).toLocaleString('en-IN')} verified reviews across platforms
            </p>
          </div>
        )}
      </div>
    </section>
  )
}

function Card({ q, still }: { q: Quote & { verified?: boolean }; still?: boolean }) {
  return (
    <li className={still ? 'w-full sm:w-[20rem]' : 'w-[19rem] shrink-0 sm:w-[22rem]'}>
      <figure className="flex h-full flex-col rounded-3xl bg-white p-6 text-left text-slate-700 shadow-md">
      <div className="flex gap-0.5" role="img" aria-label={`${q.stars} out of 5 stars`}>
        {Array.from({ length: q.stars }, (_, k) => <Star key={k} className="size-3.5 fill-amber-400 text-amber-400" aria-hidden />)}
      </div>
      <blockquote className="mt-3 line-clamp-4 text-sm leading-6">“{q.text}”</blockquote>
      <figcaption className="mt-auto flex items-center gap-3 pt-4">
        {q.avatar ? (
          <img src={q.avatar} alt="" width={32} height={32} loading="lazy" className="size-8 rounded-full object-cover" />
        ) : (
          <span className="grid size-8 place-items-center rounded-full bg-indigo-100 text-xs font-bold text-indigo-700" aria-hidden>
            {q.name.slice(0, 1)}
          </span>
        )}
        <span>
          <span className="flex items-center gap-1 text-sm font-semibold text-slate-900">
            {q.name}
            {q.verified && <BadgeCheck className="size-3.5 text-indigo-600" aria-label="Verified Lead Orbit customer" />}
          </span>
          {q.role && <span className="block text-xs text-slate-500">{q.role}</span>}
        </span>
      </figcaption>
      </figure>
    </li>
  )
}
