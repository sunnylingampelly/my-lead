import { Link } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import { Reveal } from '../components/Reveal'
import { PRODUCT_BY_SLUG, type ProductSlug } from '../products'

/** The main products, each as a large row; the rest are linked underneath. */
const MAIN: ProductSlug[] = ['lead-sources', 'lead-forms', 'chatbot', 'email', 'crm', 'automation', 'ai-team']
const MORE: ProductSlug[] = ['booking-pages', 'prospect-finder', 'analytics', 'voice']

const TILES = [
  'from-indigo-500 to-violet-600',
  'from-sky-500 to-indigo-600',
  'from-violet-500 to-fuchsia-600',
  'from-blue-500 to-cyan-500',
  'from-indigo-500 to-blue-600',
  'from-fuchsia-500 to-violet-600',
  'from-violet-600 to-indigo-500',
]

/** "The products behind Lead Orbit": a dark list of product names in large type, each linking to its page. */
export function ProductList() {
  return (
    <section id="products" aria-labelledby="products-title" className="mk-ink relative scroll-mt-20 overflow-hidden px-4 py-24 sm:px-6 sm:py-32">
      <div className="pointer-events-none absolute left-1/2 top-0 h-[480px] w-[900px] -translate-x-1/2 bg-[radial-gradient(closest-side,rgb(99_102_241/0.28),transparent)]" aria-hidden />
      <div className="relative mx-auto max-w-6xl">
        <Reveal className="mx-auto max-w-3xl text-center">
          <h2 id="products-title" className="text-balance text-4xl font-medium leading-[1.05] tracking-[-0.035em] sm:text-[3.25rem]">
            The products behind every lead you win
          </h2>
          <p className="mx-auto mt-5 max-w-2xl text-pretty text-lg leading-relaxed text-white/60">
            One workspace from “new lead” to “deal won”, sharing one contact record, one wallet and one timeline.
          </p>
        </Reveal>
        <ul className="mt-16 border-t border-white/10 sm:mt-20">
          {MAIN.map((slug, i) => {
            const p = PRODUCT_BY_SLUG[slug]
            return (
              <li key={slug} className="border-b border-white/10">
                <Link
                  to={`/products/${slug}`}
                  className="group grid grid-cols-1 items-center gap-5 px-1 py-9 transition-colors hover:bg-white/[0.025] sm:grid-cols-[1fr_auto] sm:gap-10 sm:px-6 sm:py-12"
                >
                  <div className="min-w-0">
                    <h3 className="text-[2.6rem] font-normal leading-[1] tracking-[-0.045em] text-white transition-colors sm:text-6xl lg:text-7xl">
                      {p.name}
                    </h3>
                    <p className="mt-4 max-w-2xl text-pretty text-base leading-relaxed text-white/55 sm:mt-5 sm:text-lg">{p.line}</p>
                  </div>
                  <span className="flex items-center gap-4">
                    <span className={`flex size-11 items-center justify-center rounded-xl bg-gradient-to-br ${TILES[i % TILES.length]} shadow-[0_10px_30px_-10px_rgb(99_102_241/0.7)]`}>
                      <p.icon className="size-5 text-white" aria-hidden />
                    </span>
                    <span className="inline-flex items-center gap-1.5 text-[15px] font-medium text-white">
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
                {p.soon && <span className="rounded-full bg-amber-300/15 px-1.5 text-[10px] font-semibold uppercase tracking-wider text-amber-200">Soon</span>}
              </Link>
            )
          })}
        </div>
      </div>
    </section>
  )
}
