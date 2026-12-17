/**
 * /blog/:slug — one article: reading progress, a dark hero, the cover, the body with a sticky table of contents
 * that follows the reader, share buttons, tags, the author and related posts. Adds Article structured data and
 * Open Graph tags so the post previews well in search and when shared.
 */
import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { motion, useScroll, useSpring } from 'framer-motion'
import { ArrowLeft, Check, Link2 } from 'lucide-react'
import { useBlogPost } from '@/api/blog'
import { cn } from '@/lib/utils'
import { Aurora } from '../components/Aurora'
import { CTA } from '../components/CTA'
import { usePageMeta } from '../usePageMeta'
import { headings, Markdown } from './Markdown'
import { Author, CategoryPill, Cover, PostCard, ReadTime } from './parts'

const EASE = [0.22, 1, 0.36, 1] as const

function setMeta(attr: 'name' | 'property', key: string, content: string) {
  let el = document.head.querySelector<HTMLMetaElement>(`meta[${attr}="${key}"]`)
  if (!el) {
    el = document.createElement('meta')
    el.setAttribute(attr, key)
    document.head.appendChild(el)
  }
  el.setAttribute('content', content)
}

const XIcon = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden>
    <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231 5.45-6.231Zm-1.161 17.52h1.833L7.084 4.126H5.117L17.083 19.77Z" />
  </svg>
)
const LinkedInIcon = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden>
    <path d="M20.45 20.45h-3.56v-5.57c0-1.33-.02-3.04-1.85-3.04-1.86 0-2.14 1.45-2.14 2.94v5.67H9.35V9h3.41v1.56h.05c.48-.9 1.64-1.85 3.37-1.85 3.6 0 4.27 2.37 4.27 5.46v6.28ZM5.34 7.43a2.06 2.06 0 1 1 0-4.13 2.06 2.06 0 0 1 0 4.13ZM7.12 20.45H3.56V9h3.56v11.45ZM22.22 0H1.77C.79 0 0 .77 0 1.72v20.56C0 23.23.79 24 1.77 24h20.45c.98 0 1.78-.77 1.78-1.72V1.72C24 .77 23.2 0 22.22 0Z" />
  </svg>
)
const WhatsAppIcon = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden>
    <path d="M17.47 14.38c-.3-.15-1.76-.87-2.03-.97-.27-.1-.47-.15-.67.15-.2.3-.77.97-.94 1.17-.17.2-.35.22-.64.07-.3-.15-1.26-.46-2.4-1.48-.89-.79-1.49-1.77-1.66-2.07-.17-.3-.02-.46.13-.61.13-.13.3-.35.45-.52.15-.17.2-.3.3-.5.1-.2.05-.37-.02-.52-.08-.15-.67-1.62-.92-2.22-.24-.58-.49-.5-.67-.51h-.57c-.2 0-.52.07-.79.37-.27.3-1.04 1.02-1.04 2.48s1.07 2.88 1.21 3.08c.15.2 2.1 3.2 5.08 4.49.71.31 1.26.49 1.69.63.71.23 1.36.2 1.87.12.57-.09 1.76-.72 2.01-1.41.25-.7.25-1.29.17-1.41-.07-.13-.27-.2-.57-.35M12.05 21.79h-.01a9.87 9.87 0 0 1-5.03-1.38l-.36-.21-3.74.98 1-3.65-.24-.37a9.86 9.86 0 0 1-1.51-5.26c0-5.45 4.44-9.88 9.89-9.88 2.64 0 5.12 1.03 6.99 2.9a9.82 9.82 0 0 1 2.89 6.99c0 5.45-4.44 9.88-9.88 9.88m8.41-18.3A11.81 11.81 0 0 0 12.05 0C5.5 0 .16 5.34.16 11.89c0 2.1.55 4.14 1.59 5.94L.06 24l6.3-1.65a11.88 11.88 0 0 0 5.68 1.45h.01c6.55 0 11.89-5.34 11.89-11.89 0-3.18-1.24-6.16-3.48-8.41Z" />
  </svg>
)

function ShareBar({ title, vertical }: { title: string; vertical?: boolean }) {
  const [copied, setCopied] = useState(false)
  const url = typeof window === 'undefined' ? '' : window.location.href.split('#')[0]
  const enc = encodeURIComponent
  const links = [
    { label: 'Share on X', icon: XIcon, href: `https://twitter.com/intent/tweet?text=${enc(title)}&url=${enc(url)}` },
    { label: 'Share on LinkedIn', icon: LinkedInIcon, href: `https://www.linkedin.com/sharing/share-offsite/?url=${enc(url)}` },
    { label: 'Share on WhatsApp', icon: WhatsAppIcon, href: `https://wa.me/?text=${enc(`${title} ${url}`)}` },
  ]
  const btn = 'grid size-10 place-items-center rounded-full bg-white text-slate-500 ring-1 ring-slate-200 transition hover:-translate-y-0.5 hover:text-indigo-600 hover:ring-indigo-200'
  return (
    <div className={cn('flex gap-2', vertical && 'flex-col')}>
      {links.map((l) => (
        <a key={l.label} href={l.href} target="_blank" rel="noopener noreferrer" aria-label={l.label} title={l.label} className={btn}>
          <l.icon className="size-4" />
        </a>
      ))}
      <button
        type="button"
        aria-label="Copy link"
        title="Copy link"
        className={btn}
        onClick={() => {
          void navigator.clipboard?.writeText(url).then(() => {
            setCopied(true)
            setTimeout(() => setCopied(false), 1800)
          })
        }}
      >
        {copied ? <Check className="size-4 text-emerald-600" /> : <Link2 className="size-4" />}
      </button>
    </div>
  )
}

function Toc({ items }: { items: { id: string; text: string; level: number }[] }) {
  const [active, setActive] = useState<string | null>(items[0]?.id ?? null)
  useEffect(() => {
    const els = items.map((h) => document.getElementById(h.id)).filter(Boolean) as HTMLElement[]
    if (!els.length) return
    const io = new IntersectionObserver(
      (entries) => {
        const seen = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
        if (seen[0]) setActive(seen[0].target.id)
      },
      { rootMargin: '-96px 0px -65% 0px' },
    )
    els.forEach((el) => io.observe(el))
    return () => io.disconnect()
  }, [items])
  return (
    <nav aria-label="On this page">
      <p className="mb-3 text-xs font-semibold uppercase tracking-[0.16em] text-slate-400">On this page</p>
      <ul className="space-y-1 border-l border-slate-200">
        {items.map((h) => (
          <li key={h.id}>
            <a
              href={`#${h.id}`}
              className={cn(
                '-ml-px block border-l-2 py-1.5 text-[13px] leading-snug transition',
                h.level === 3 ? 'pl-7' : 'pl-4',
                active === h.id ? 'border-indigo-600 font-medium text-indigo-700' : 'border-transparent text-slate-500 hover:text-slate-900',
              )}
            >
              {h.text}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  )
}

export function BlogPostPage() {
  const { slug = '' } = useParams()
  const q = useBlogPost(slug)
  const post = q.data
  const toc = useMemo(() => headings(post?.content ?? ''), [post?.content])
  const { scrollYProgress } = useScroll()
  const progress = useSpring(scrollYProgress, { stiffness: 140, damping: 30, mass: 0.3 })

  usePageMeta(
    post ? post.seo_title || `${post.title} · Lead Orbit blog` : 'Blog · Lead Orbit',
    post ? post.seo_description || post.excerpt : 'The Lead Orbit blog.',
  )
  useEffect(() => {
    if (!post) return
    setMeta('property', 'og:type', 'article')
    if (post.cover_url) setMeta('property', 'og:image', new URL(post.cover_url, window.location.origin).href)
    const ld = document.createElement('script')
    ld.type = 'application/ld+json'
    ld.id = 'blog-ld'
    ld.textContent = JSON.stringify({
      '@context': 'https://schema.org',
      '@type': 'BlogPosting',
      headline: post.title,
      description: post.seo_description || post.excerpt,
      image: post.cover_url ? [new URL(post.cover_url, window.location.origin).href] : undefined,
      datePublished: post.published_at,
      dateModified: post.updated_at ?? post.published_at,
      author: { '@type': 'Person', name: post.author_name || 'Lead Orbit team' },
      publisher: { '@type': 'Organization', name: 'Lead Orbit' },
      mainEntityOfPage: window.location.href.split('#')[0],
    })
    document.getElementById('blog-ld')?.remove()
    document.head.appendChild(ld)
    return () => ld.remove()
  }, [post])

  if (q.isLoading)
    return (
      <section className="mk-ink relative min-h-[70vh] overflow-hidden px-4 pt-36 sm:px-6">
        <Aurora intensity={0.7} />
        <div className="relative mx-auto max-w-3xl space-y-4">
          <div className="h-5 w-24 animate-pulse rounded-full bg-white/10" />
          <div className="h-12 w-full animate-pulse rounded-xl bg-white/10" />
          <div className="h-12 w-2/3 animate-pulse rounded-xl bg-white/10" />
        </div>
      </section>
    )

  if (!post)
    return (
      <section className="mk-ink relative overflow-hidden px-4 pb-32 pt-40 text-center sm:px-6">
        <Aurora intensity={0.6} />
        <div className="relative mx-auto max-w-xl">
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">This article is not available</h1>
          <p className="mt-4 text-white/70">It may have been moved or unpublished.</p>
          <Link to="/blog" className="mt-8 inline-flex items-center gap-2 rounded-full bg-white px-5 py-2.5 text-sm font-semibold text-[#0b0b14]">
            <ArrowLeft className="size-4" /> All articles
          </Link>
        </div>
      </section>
    )

  return (
    <>
      <motion.div className="fixed inset-x-0 top-0 z-[60] h-[3px] origin-left bg-gradient-to-r from-indigo-500 via-violet-500 to-fuchsia-500" style={{ scaleX: progress }} aria-hidden />

      <header className={cn('mk-ink relative overflow-hidden px-4 pt-28 sm:px-6 sm:pt-36', post.cover_url ? 'pb-40 sm:pb-48' : 'pb-20 sm:pb-24')}>
        <Aurora intensity={0.75} />
        <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.8, ease: EASE }} className="relative mx-auto max-w-3xl text-center">
          <Link to="/blog" className="inline-flex items-center gap-1.5 text-sm text-white/60 transition hover:text-white">
            <ArrowLeft className="size-4" /> All articles
          </Link>
          <div className="mt-6 flex items-center justify-center gap-3">
            {post.category && (
              <Link to={`/blog?category=${encodeURIComponent(post.category)}`}>
                <CategoryPill tone="dark">{post.category}</CategoryPill>
              </Link>
            )}
            <ReadTime minutes={post.reading_minutes} tone="dark" />
          </div>
          <h1 className="mt-6 text-balance text-4xl font-semibold leading-[1.1] tracking-tight sm:text-5xl lg:text-[3.4rem]">{post.title}</h1>
          {post.excerpt && <p className="mx-auto mt-6 max-w-2xl text-balance text-lg leading-relaxed text-white/70">{post.excerpt}</p>}
          <div className="mt-9 flex justify-center">
            <Author post={post} tone="dark" size="md" />
          </div>
        </motion.div>
      </header>

      <div className="relative bg-white px-4 sm:px-6">
        {post.cover_url && (
        <motion.div
          initial={{ opacity: 0, y: 30 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.9, delay: 0.1, ease: EASE }}
          className="mx-auto -mt-32 aspect-[16/8] max-w-5xl overflow-hidden rounded-[2rem] border border-white/10 bg-slate-100 shadow-[0_40px_80px_-30px_rgb(15_23_42/0.55)] sm:-mt-40"
        >
          <Cover post={post} eager large />
        </motion.div>
        )}

        <div className="mx-auto grid max-w-6xl gap-12 pb-20 pt-14 lg:grid-cols-[64px_minmax(0,1fr)_220px] lg:pt-16">
          <aside className="hidden lg:block">
            <div className="sticky top-28">
              <ShareBar title={post.title} vertical />
            </div>
          </aside>

          <article className="mx-auto w-full max-w-[720px]" data-testid="blog-article">
            {toc.length > 2 && (
              <details className="mb-8 rounded-2xl border border-slate-200 bg-slate-50 p-5 lg:hidden">
                <summary className="cursor-pointer text-sm font-semibold text-slate-900">On this page</summary>
                <ul className="mt-3 space-y-2">
                  {toc.map((h) => (
                    <li key={h.id} className={h.level === 3 ? 'pl-4' : ''}>
                      <a href={`#${h.id}`} className="text-sm text-slate-600 hover:text-indigo-700">
                        {h.text}
                      </a>
                    </li>
                  ))}
                </ul>
              </details>
            )}
            <Markdown source={post.content} />

            {post.tags.length > 0 && (
              <div className="mt-12 flex flex-wrap gap-2">
                {post.tags.map((t) => (
                  <Link key={t} to={`/blog?tag=${encodeURIComponent(t)}`} className="rounded-full bg-slate-100 px-3 py-1.5 text-sm text-slate-600 transition hover:bg-indigo-50 hover:text-indigo-700">
                    #{t}
                  </Link>
                ))}
              </div>
            )}

            <div className="mt-12 flex flex-col gap-6 rounded-3xl border border-slate-200 bg-gradient-to-br from-slate-50 to-indigo-50/40 p-6 sm:flex-row sm:items-center sm:justify-between sm:p-8">
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.16em] text-slate-400">Written by</p>
                <div className="mt-3">
                  <Author post={post} size="md" />
                </div>
              </div>
              <div>
                <p className="mb-3 text-xs font-semibold uppercase tracking-[0.16em] text-slate-400 sm:text-right">Share this article</p>
                <ShareBar title={post.title} />
              </div>
            </div>
          </article>

          <aside className="hidden lg:block">
            <div className="sticky top-28">{toc.length > 1 && <Toc items={toc} />}</div>
          </aside>
        </div>
      </div>

      {(post.related?.length ?? 0) > 0 && (
        <section className="bg-slate-50/70 px-4 py-20 sm:px-6" aria-labelledby="related-title">
          <div className="mx-auto max-w-6xl">
            <div className="flex items-end justify-between gap-4">
              <h2 id="related-title" className="text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">
                Keep reading
              </h2>
              <Link to="/blog" className="text-sm font-semibold text-indigo-600 hover:text-indigo-700">
                All articles →
              </Link>
            </div>
            <div className="mt-8 grid gap-7 sm:grid-cols-2 lg:grid-cols-3">
              {post.related!.map((p) => (
                <PostCard key={p.id} post={p} />
              ))}
            </div>
          </div>
        </section>
      )}
      <CTA />
    </>
  )
}
