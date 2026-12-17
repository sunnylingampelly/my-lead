/**
 * /blog — the Lead Orbit blog: a hero with search, the latest post as a large feature, category filters and
 * a paged grid. Filters live in the URL (?category=, ?q=, ?page=) so every view can be shared.
 */
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { motion } from 'framer-motion'
import { ArrowRight, ChevronLeft, ChevronRight, Search, X } from 'lucide-react'
import { useBlogList } from '@/api/blog'
import { cn } from '@/lib/utils'
import { Aurora } from '../components/Aurora'
import { CTA } from '../components/CTA'
import { Accent } from '../components/GradientText'
import { usePageMeta } from '../usePageMeta'
import { Author, CardSkeleton, CategoryPill, Cover, PostCard, ReadTime } from './parts'

const EASE = [0.22, 1, 0.36, 1] as const

export function BlogPage() {
  usePageMeta(
    'Blog · Lead Orbit',
    'Practical guides on capturing leads, following up faster, email, AI chatbots, AI calls and CRM for growing businesses in India, the UAE and the US.',
  )
  const [params, setParams] = useSearchParams()
  const category = params.get('category') ?? undefined
  const q = params.get('q') ?? undefined
  const tag = params.get('tag') ?? undefined
  const page = Math.max(1, Number(params.get('page')) || 1)
  const [search, setSearch] = useState(q ?? '')
  useEffect(() => setSearch(q ?? ''), [q])

  const list = useBlogList({ page, category, q, tag })
  const filtered = !!(category || q || tag)
  const items = list.data?.items ?? []
  const lead = !filtered && page === 1 ? items[0] : undefined
  const rest = lead ? items.slice(1) : items

  const set = (next: Record<string, string | undefined>) => {
    const p = new URLSearchParams(params)
    for (const [k, v] of Object.entries(next)) {
      if (v) p.set(k, v)
      else p.delete(k)
    }
    if (!('page' in next)) p.delete('page')
    setParams(p)
  }

  return (
    <>
      <section className="mk-ink relative overflow-hidden px-4 pb-16 pt-28 sm:px-6 sm:pb-20 sm:pt-36" aria-labelledby="blog-title">
        <Aurora intensity={0.8} />
        <div className="relative mx-auto max-w-6xl">
          <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.8, ease: EASE }} className="mx-auto max-w-3xl text-center">
            <p className="mb-4 inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.18em] text-indigo-200/90">
              <span className="h-px w-6 bg-indigo-300/60" aria-hidden /> The Lead Orbit blog
            </p>
            <h1 id="blog-title" className="text-4xl font-semibold tracking-tight sm:text-6xl">
              Ideas that turn leads <Accent tone="dark">into customers.</Accent>
            </h1>
            <p className="mx-auto mt-5 max-w-2xl text-lg leading-relaxed text-white/70">
              Playbooks, product updates and honest advice on getting leads, following up faster and selling more, from the team building Lead Orbit.
            </p>
            <form
              className="mx-auto mt-9 flex max-w-xl items-center gap-2 rounded-full border border-white/15 bg-white/[0.06] p-1.5 pl-5 backdrop-blur focus-within:border-white/30"
              role="search"
              onSubmit={(e) => {
                e.preventDefault()
                set({ q: search.trim() || undefined })
              }}
            >
              <Search className="size-4 shrink-0 text-white/50" aria-hidden />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search articles"
                aria-label="Search articles"
                maxLength={80}
                className="min-w-0 flex-1 bg-transparent py-2 text-[15px] text-white placeholder:text-white/40 focus:outline-none"
                data-testid="blog-search"
              />
              <button type="submit" className="rounded-full bg-white px-5 py-2 text-sm font-semibold text-[#0b0b14] transition hover:bg-white/90">
                Search
              </button>
            </form>
          </motion.div>
        </div>
      </section>

      <section className="bg-slate-50/60 px-4 pb-24 pt-10 sm:px-6">
        <div className="mx-auto max-w-6xl">
          {(list.data?.categories.length ?? 0) > 0 && (
            <nav className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-2 sm:mx-0 sm:flex-wrap sm:px-0" aria-label="Categories">
              {[undefined, ...(list.data?.categories ?? [])].map((c) => (
                <button
                  key={c ?? 'all'}
                  onClick={() => set({ category: c })}
                  aria-pressed={category === c}
                  className={cn(
                    'shrink-0 rounded-full px-4 py-2 text-sm font-medium transition',
                    category === c ? 'bg-slate-900 text-white shadow' : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:text-slate-900 hover:ring-slate-300',
                  )}
                >
                  {c ?? 'All posts'}
                </button>
              ))}
            </nav>
          )}

          {filtered && (
            <div className="mt-6 flex flex-wrap items-center gap-3 text-sm text-slate-600">
              <span>
                {list.data?.total ?? 0} {list.data?.total === 1 ? 'article' : 'articles'}
                {q && (
                  <>
                    {' '}
                    for <strong className="text-slate-900">“{q}”</strong>
                  </>
                )}
                {tag && (
                  <>
                    {' '}
                    tagged <strong className="text-slate-900">#{tag}</strong>
                  </>
                )}
              </span>
              <button onClick={() => setParams(new URLSearchParams())} className="inline-flex items-center gap-1 rounded-full bg-white px-3 py-1 text-slate-700 ring-1 ring-slate-200 hover:ring-slate-300">
                <X className="size-3.5" /> Clear
              </button>
            </div>
          )}

          {list.isLoading ? (
            <div className="mt-10 grid gap-7 sm:grid-cols-2 lg:grid-cols-3">
              {Array.from({ length: 6 }, (_, n) => (
                <CardSkeleton key={n} />
              ))}
            </div>
          ) : list.isError ? (
            <p className="mt-16 text-center text-slate-600">The blog could not be loaded. Please try again in a moment.</p>
          ) : items.length === 0 ? (
            <div className="mx-auto mt-16 max-w-md text-center">
              <h2 className="text-xl font-semibold text-slate-900">{filtered ? 'No articles match' : 'Our first articles are on the way'}</h2>
              <p className="mt-2 text-slate-600">{filtered ? 'Try another word or category.' : 'Check back soon for guides on getting and converting more leads.'}</p>
            </div>
          ) : (
            <>
              {lead && (
                <motion.article
                  initial={{ opacity: 0, y: 18 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.7, ease: EASE }}
                  className="group relative mt-8 grid overflow-hidden rounded-[2rem] border border-slate-200/80 bg-white shadow-[0_30px_60px_-30px_rgb(30_27_75/0.35)] lg:grid-cols-[1.25fr_1fr]"
                  data-testid="blog-lead"
                >
                  <div className="aspect-[16/10] overflow-hidden bg-slate-100 lg:aspect-auto lg:min-h-[420px]">
                    <Cover post={lead} eager large className="transition duration-700 group-hover:scale-[1.03]" />
                  </div>
                  <div className="flex flex-col justify-center p-7 sm:p-10">
                    <div className="flex items-center gap-3">
                      <span className="rounded-full bg-gradient-to-r from-indigo-600 to-violet-600 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wider text-white">Latest</span>
                      {lead.category && <CategoryPill>{lead.category}</CategoryPill>}
                    </div>
                    <h2 className="mt-5 text-2xl font-semibold leading-tight tracking-tight text-slate-950 sm:text-[2rem]">
                      <Link to={`/blog/${lead.slug}`} className="after:absolute after:inset-0 focus:outline-none">
                        {lead.title}
                      </Link>
                    </h2>
                    <p className="mt-4 line-clamp-4 text-[16px] leading-relaxed text-slate-600">{lead.excerpt}</p>
                    <div className="mt-8 flex items-center justify-between gap-4">
                      <Author post={lead} size="md" />
                      <ReadTime minutes={lead.reading_minutes} />
                    </div>
                    <span className="mt-8 inline-flex items-center gap-2 text-sm font-semibold text-indigo-600">
                      Read the article <ArrowRight className="size-4 transition group-hover:translate-x-1" />
                    </span>
                  </div>
                </motion.article>
              )}
              <div className="mt-10 grid gap-7 sm:grid-cols-2 lg:grid-cols-3" data-testid="blog-grid">
                {rest.map((p, n) => (
                  <motion.div key={p.id} initial={{ opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, delay: Math.min(n, 6) * 0.05, ease: EASE }} className="flex">
                    <PostCard post={p} className="w-full" />
                  </motion.div>
                ))}
              </div>
              {(list.data?.pages ?? 1) > 1 && (
                <nav className="mt-14 flex items-center justify-center gap-2" aria-label="Pages">
                  <button
                    disabled={page <= 1}
                    onClick={() => set({ page: String(page - 1) })}
                    className="inline-flex items-center gap-1 rounded-full bg-white px-4 py-2 text-sm font-medium text-slate-700 ring-1 ring-slate-200 transition hover:ring-slate-300 disabled:opacity-40"
                  >
                    <ChevronLeft className="size-4" /> Newer
                  </button>
                  <span className="px-3 text-sm text-slate-500">
                    Page {page} of {list.data?.pages}
                  </span>
                  <button
                    disabled={page >= (list.data?.pages ?? 1)}
                    onClick={() => set({ page: String(page + 1) })}
                    className="inline-flex items-center gap-1 rounded-full bg-white px-4 py-2 text-sm font-medium text-slate-700 ring-1 ring-slate-200 transition hover:ring-slate-300 disabled:opacity-40"
                  >
                    Older <ChevronRight className="size-4" />
                  </button>
                </nav>
              )}
            </>
          )}
        </div>
      </section>
      <CTA />
    </>
  )
}
