/**
 * Home page: "From the blog" slider. Shows the featured posts (or the latest ones), one large slide at a time,
 * advancing every few seconds; pauses on hover or focus, supports arrows, dots, keyboard and swipe, and
 * respects reduced motion. Hidden entirely when nothing is published.
 */
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { ArrowRight, ChevronLeft, ChevronRight } from 'lucide-react'
import { useBlogFeatured } from '@/api/blog'
import { cn } from '@/lib/utils'
import { Accent } from '../components/GradientText'
import { Section, SectionHeading } from '../components/Section'
import { Author, CategoryPill, Cover, ReadTime } from '../blog/parts'

const INTERVAL = 6500
const EASE = [0.22, 1, 0.36, 1] as const

export function BlogSlider() {
  const { data } = useBlogFeatured()
  const posts = data ?? []
  const [[index, dir], setState] = useState<[number, number]>([0, 1])
  const [paused, setPaused] = useState(false)
  const reduce = useReducedMotion()
  const n = posts.length

  const go = useCallback((to: number, d: number) => n && setState([((to % n) + n) % n, d]), [n])
  const next = useCallback(() => go(index + 1, 1), [go, index])
  const prev = useCallback(() => go(index - 1, -1), [go, index])

  useEffect(() => {
    if (n < 2 || paused || reduce) return
    const t = setTimeout(next, INTERVAL)
    return () => clearTimeout(t)
  }, [n, paused, reduce, next, index])

  if (!n) return null
  const post = posts[Math.min(index, n - 1)]

  return (
    <Section id="blog" labelledBy="blog-slider-title" className="bg-gradient-to-b from-white to-slate-50/80 dark:from-transparent dark:to-white/[0.02]">
      <div className="flex flex-col items-start justify-between gap-6 sm:flex-row sm:items-end">
        <SectionHeading
          id="blog-slider-title"
          align="left"
          eyebrow="From the blog"
          title={
            <>
              Ideas to grow <Accent>faster.</Accent>
            </>
          }
          lead="Playbooks and product news for teams that want more leads and quicker follow-up."
          className="max-w-2xl"
        />
        <Link to="/blog" className="group inline-flex shrink-0 items-center gap-2 rounded-full bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 dark:bg-white dark:text-slate-900 dark:hover:bg-white/90">
          Visit the blog <ArrowRight className="size-4 transition group-hover:translate-x-0.5" />
        </Link>
      </div>

      <div
        className="relative mt-12"
        role="region"
        aria-roledescription="carousel"
        aria-label="Featured articles"
        onMouseEnter={() => setPaused(true)}
        onMouseLeave={() => setPaused(false)}
        onFocus={() => setPaused(true)}
        onBlur={() => setPaused(false)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowRight') next()
          if (e.key === 'ArrowLeft') prev()
        }}
        data-testid="blog-slider"
      >
        <div className="relative overflow-hidden rounded-[2rem] border border-slate-200/80 bg-white shadow-[0_40px_80px_-40px_rgb(30_27_75/0.45)] dark:border-white/10 dark:bg-[#15141f] dark:shadow-[0_40px_80px_-40px_rgb(0_0_0/0.8)]">
          <AnimatePresence initial={false} custom={dir} mode="popLayout">
            <motion.article
              key={post.id}
              custom={dir}
              initial={reduce ? { opacity: 0 } : { opacity: 0, x: dir * 60 }}
              animate={{ opacity: 1, x: 0 }}
              exit={reduce ? { opacity: 0 } : { opacity: 0, x: dir * -60 }}
              transition={{ duration: 0.6, ease: EASE }}
              drag={n > 1 && !reduce ? 'x' : false}
              dragConstraints={{ left: 0, right: 0 }}
              dragElastic={0.18}
              onDragEnd={(_, info) => {
                if (info.offset.x < -70) next()
                else if (info.offset.x > 70) prev()
              }}
              aria-roledescription="slide"
              aria-label={`${index + 1} of ${n}`}
              className="group relative grid cursor-grab active:cursor-grabbing md:grid-cols-[1.15fr_1fr]"
            >
              <div className="aspect-[16/10] overflow-hidden bg-slate-100 dark:bg-white/5 md:aspect-auto md:min-h-[400px]">
                <Cover post={post} large className="pointer-events-none select-none transition duration-700 group-hover:scale-[1.03]" />
              </div>
              <div className="flex flex-col justify-center p-7 sm:p-10 lg:p-12">
                <div className="flex flex-wrap items-center gap-3">
                  {post.category && <CategoryPill tone="auto">{post.category}</CategoryPill>}
                  <ReadTime minutes={post.reading_minutes} tone="auto" />
                </div>
                <h3 className="mt-5 text-2xl font-semibold leading-tight tracking-tight text-slate-950 dark:text-white sm:text-3xl">
                  <Link to={`/blog/${post.slug}`} className="after:absolute after:inset-0 focus:outline-none" draggable={false}>
                    {post.title}
                  </Link>
                </h3>
                <p className="mt-4 line-clamp-3 text-[16px] leading-relaxed text-slate-600 dark:text-white/65">{post.excerpt}</p>
                <div className="mt-8 flex items-center justify-between gap-4">
                  <Author post={post} size="md" tone="auto" />
                  <span className="hidden items-center gap-1.5 text-sm font-semibold text-indigo-600 dark:text-indigo-300 sm:inline-flex">
                    Read <ArrowRight className="size-4 transition group-hover:translate-x-1" />
                  </span>
                </div>
              </div>
            </motion.article>
          </AnimatePresence>
        </div>

        {n > 1 && (
          <div className="mt-6 flex items-center justify-between gap-4">
            <div className="flex items-center gap-2" role="tablist" aria-label="Choose an article">
              {posts.map((p, i) => (
                <button
                  key={p.id}
                  role="tab"
                  aria-selected={i === index}
                  aria-label={`Show “${p.title}”`}
                  onClick={() => go(i, i > index ? 1 : -1)}
                  className={cn('relative h-2 overflow-hidden rounded-full transition-all duration-500', i === index ? 'w-10 bg-slate-200 dark:bg-white/15' : 'w-2 bg-slate-300 hover:bg-slate-400 dark:bg-white/25 dark:hover:bg-white/40')}
                >
                  {i === index && (
                    <motion.span
                      key={`${index}-${paused}`}
                      className="absolute inset-y-0 left-0 bg-indigo-600 dark:bg-indigo-400"
                      initial={{ width: paused || reduce ? '100%' : '0%' }}
                      animate={{ width: '100%' }}
                      transition={{ duration: paused || reduce ? 0 : INTERVAL / 1000, ease: 'linear' }}
                    />
                  )}
                </button>
              ))}
            </div>
            <div className="flex gap-2">
              <button onClick={prev} aria-label="Previous article" className="grid size-11 place-items-center rounded-full bg-white text-slate-700 ring-1 ring-slate-200 transition hover:-translate-x-0.5 hover:ring-slate-300 dark:bg-white/5 dark:text-white dark:ring-white/15 dark:hover:ring-white/30">
                <ChevronLeft className="size-5" />
              </button>
              <button onClick={next} aria-label="Next article" className="grid size-11 place-items-center rounded-full bg-slate-900 text-white transition hover:translate-x-0.5 hover:bg-slate-800 dark:bg-white dark:text-slate-900 dark:hover:bg-white/90">
                <ChevronRight className="size-5" />
              </button>
            </div>
          </div>
        )}
      </div>
    </Section>
  )
}
