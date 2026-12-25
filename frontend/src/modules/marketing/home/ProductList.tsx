import type { CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import { Reveal } from '../components/Reveal'
import { Eyebrow } from '../components/Section'
import { isSoon, PRODUCT_BY_SLUG, type ProductSlug } from '../products'
import { useVoiceLive } from '../pricing'

/** The main products, each as a large row; the rest are linked underneath. */
const MAIN: ProductSlug[] = ['lead-sources', 'lead-forms', 'chatbot', 'email', 'whatsapp', 'crm', 'automation', 'ai-team']
const MORE: ProductSlug[] = ['booking-pages', 'prospect-finder', 'analytics', 'claude', 'voice']

/** Each row's colour as RGB channels: the main tone and a lighter one for the brightest part of the glow. */
const COLORS: [string, string][] = [
  ['249 115 22', '253 186 116'], // orange
  ['99 102 241', '165 180 252'], // indigo
  ['16 185 129', '110 231 183'], // emerald
  ['244 63 94', '253 164 175'], // rose
  ['14 165 233', '125 211 252'], // sky
  ['139 92 246', '196 181 253'], // violet
  ['217 70 239', '240 171 252'], // fuchsia
]

/** Heights (in % of the row) of the glowing columns shown on hover: low on the left, under the text, rising to the right. */
const BARS = [28, 34, 30, 40, 36, 46, 60, 52, 76, 68, 96, 84]

/** The hover visual: a tinted wash and a row of glowing columns that rise from the bottom edge. */
function Glow() {
  return (
    <span
      aria-hidden
      className="pointer-events-none absolute inset-0 opacity-0 transition-opacity duration-500 group-hover:opacity-100 group-focus-visible:opacity-100 motion-reduce:transition-none"
    >
      <span className="absolute inset-0 bg-[linear-gradient(to_right,rgb(var(--c)/0.10),rgb(var(--c)/0.22))]" />
      <span className="absolute inset-0 flex items-end">
        {BARS.map((h, j) => (
          <span
            key={j}
            className="h-full flex-1 origin-bottom scale-y-[0.3] border-l border-white/[0.06] transition-transform duration-700 ease-out first:border-l-0 group-hover:scale-y-100 group-focus-visible:scale-y-100 motion-reduce:transition-none"
            style={{ transitionDelay: `${j * 30}ms` }}
          >
            <span
              className="block h-full w-full"
              style={{
                clipPath: `inset(${100 - h}% 0 0 0)`,
                background: `linear-gradient(to top, rgb(var(--c2)) 0%, rgb(var(--c)) ${h * 0.25}%, rgb(var(--c) / 0.35) ${h * 0.6}%, transparent ${h}%)`,
              }}
            />
          </span>
        ))}
      </span>
    </span>
  )
}

/** "The products behind Lead Orbit": a dark list of product names in large type, each linking to its page. */
export function ProductList() {
  const voiceLive = useVoiceLive()
  return (
    <section id="products" aria-labelledby="products-title" className="mk-ink relative scroll-mt-20 overflow-hidden px-4 py-16 sm:px-6 sm:py-20">
      <div className="pointer-events-none absolute left-1/2 top-0 h-[480px] w-[900px] -translate-x-1/2 bg-[radial-gradient(closest-side,rgb(99_102_241/0.28),transparent)]" aria-hidden />
      <div className="relative mx-auto max-w-6xl">
        <Reveal className="mx-auto max-w-3xl text-center">
          <Eyebrow tone="dark">The platform</Eyebrow>
          <h2 id="products-title" className="text-balance text-4xl font-medium leading-[1.05] tracking-[-0.035em] sm:text-[3.25rem]">
            The products behind every lead you win
          </h2>
          <p className="mx-auto mt-5 max-w-2xl text-pretty text-lg leading-relaxed text-white/60">
            One workspace from “new lead” to “deal won”, sharing one contact record, one wallet and one timeline.
          </p>
        </Reveal>
        <ul className="mt-10 border-t border-white/10 sm:mt-12">
          {MAIN.map((slug, i) => {
            const p = PRODUCT_BY_SLUG[slug]
            return (
              <li key={slug} className="border-b border-white/10">
                <Link
                  to={`/products/${slug}`}
                  style={{ '--c': COLORS[i % COLORS.length][0], '--c2': COLORS[i % COLORS.length][1] } as CSSProperties}
                  className="group relative grid grid-cols-1 items-center gap-5 overflow-hidden px-4 py-9 outline-none sm:grid-cols-[1fr_auto] sm:gap-10 sm:px-8 sm:py-12"
                >
                  <Glow />
                  <div className="relative min-w-0">
                    <h3 className="text-[2.6rem] font-normal leading-[1] tracking-[-0.045em] text-white transition-colors sm:text-6xl lg:text-7xl">
                      {p.name}
                    </h3>
                    <p className="mt-4 max-w-2xl text-pretty text-base leading-relaxed text-white/55 transition-colors group-hover:text-white/90 sm:mt-5 sm:text-lg">{p.line}</p>
                  </div>
                  <span className="relative flex items-center gap-4">
                    <span className="flex size-11 items-center justify-center rounded-xl bg-[linear-gradient(135deg,rgb(var(--c)),rgb(var(--c2)))] shadow-[0_10px_30px_-10px_rgb(var(--c)/0.8)] ring-1 ring-white/10 transition group-hover:bg-white/15 group-hover:bg-none group-hover:backdrop-blur group-hover:ring-white/25">
                      <p.icon className="size-5 text-white" aria-hidden />
                    </span>
                    <span className="inline-flex items-center gap-1.5 border-b border-transparent pb-0.5 text-[15px] font-medium text-white transition-colors group-hover:border-white">
                      Know more
                      <ArrowRight className="size-4 transition-transform group-hover:translate-x-1" aria-hidden />
                    </span>
                  </span>
                </Link>
              </li>
            )
          })}
        </ul>
        <div className="mt-10 flex flex-wrap items-center justify-center gap-3 text-sm">
          <span className="text-white/45">Also in Lead Orbit:</span>
          {MORE.map((slug) => {
            const p = PRODUCT_BY_SLUG[slug]
            return (
              <Link key={slug} to={`/products/${slug}`} className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-4 py-1.5 text-white/75 transition hover:border-white/25 hover:text-white">
                <p.icon className="size-3.5" aria-hidden />
                {p.name}
                {isSoon(p, voiceLive) && <span className="rounded-full bg-amber-300/15 px-1.5 text-[10px] font-semibold uppercase tracking-wider text-amber-200">Soon</span>}
              </Link>
            )
          })}
        </div>
      </div>
    </section>
  )
}
