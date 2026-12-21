/** Shared pieces of the public blog: cover art, meta line and the post card. */
import { Link } from 'react-router-dom'
import { ArrowUpRight, Clock } from 'lucide-react'
import type { BlogCard } from '@/api/blog'
import { cn } from '@/lib/utils'

const GRADIENTS = [
  'from-indigo-600 via-violet-600 to-fuchsia-500',
  'from-sky-600 via-indigo-600 to-violet-600',
  'from-emerald-500 via-teal-600 to-sky-700',
  'from-amber-500 via-orange-500 to-rose-500',
  'from-rose-500 via-fuchsia-600 to-indigo-600',
]

export const formatPostDate = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : ''

const initials = (name: string | null) =>
  (name || 'Lead Orbit')
    .split(/\s+/)
    .map((w) => w[0])
    .slice(0, 2)
    .join('')
    .toUpperCase()

/** The cover image, or a branded gradient with the title when a post has none. */
export function Cover({ post, className, eager, large }: { post: BlogCard; className?: string; eager?: boolean; large?: boolean }) {
  if (post.cover_url)
    return <img src={post.cover_url} alt={post.cover_alt} loading={eager ? 'eager' : 'lazy'} className={cn('h-full w-full object-cover', className)} />
  const g = GRADIENTS[[...post.slug].reduce((a, c) => a + c.charCodeAt(0), 0) % GRADIENTS.length]
  return (
    <div className={cn('relative flex h-full w-full items-end overflow-hidden bg-gradient-to-br p-6', g, className)} role="img" aria-label={post.title}>
      <div className="absolute -right-10 -top-10 size-48 rounded-full bg-white/15 blur-2xl" aria-hidden />
      <div className="absolute bottom-0 left-1/3 size-40 rounded-full bg-black/10 blur-2xl" aria-hidden />
      <span className={cn('relative line-clamp-3 font-semibold leading-tight tracking-tight text-white/95', large ? 'text-3xl sm:text-4xl' : 'text-xl')}>{post.title}</span>
    </div>
  )
}

/** light: for white cards; dark: for dark or image backgrounds; auto: light that switches to dark with the site theme. */
type Tone = 'light' | 'dark' | 'auto'

export function Author({ post, tone = 'light', size = 'sm' }: { post: BlogCard; tone?: Tone; size?: 'sm' | 'md' }) {
  return (
    <div className="flex items-center gap-3">
      <span
        className={cn(
          'grid shrink-0 place-items-center rounded-full bg-gradient-to-br from-indigo-500 to-violet-600 font-semibold text-white',
          size === 'md' ? 'size-11 text-sm' : 'size-8 text-[11px]',
        )}
        aria-hidden
      >
        {initials(post.author_name)}
      </span>
      <div className="min-w-0 leading-tight">
        <div className={cn('truncate font-medium', tone === 'dark' ? 'text-white' : 'text-slate-900', tone === 'auto' && 'dark:text-white', size === 'md' ? 'text-[15px]' : 'text-sm')}>{post.author_name || 'Lead Orbit team'}</div>
        <div className={cn('flex items-center gap-1.5 text-xs', tone === 'dark' ? 'text-white/60' : 'text-slate-500', tone === 'auto' && 'dark:text-white/55')}>
          {post.author_role && <span className="truncate">{post.author_role} ·</span>}
          <span>{formatPostDate(post.published_at)}</span>
        </div>
      </div>
    </div>
  )
}

export function CategoryPill({ children, tone = 'light' }: { children: string; tone?: Tone }) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-full px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wider',
        tone === 'dark' ? 'bg-white/10 text-white ring-1 ring-white/20 backdrop-blur' : 'bg-indigo-50 text-indigo-700 ring-1 ring-indigo-100',
        tone === 'auto' && 'dark:bg-indigo-400/10 dark:text-indigo-200 dark:ring-indigo-300/20',
      )}
    >
      {children}
    </span>
  )
}

export function ReadTime({ minutes, tone = 'light' }: { minutes: number; tone?: Tone }) {
  return (
    <span className={cn('inline-flex items-center gap-1 text-xs', tone === 'dark' ? 'text-white/60' : 'text-slate-500', tone === 'auto' && 'dark:text-white/55')}>
      <Clock className="size-3.5" aria-hidden /> {minutes} min read
    </span>
  )
}

/** A post in a grid: cover, category, title, excerpt, author. The whole card is one link. */
export function PostCard({ post, className }: { post: BlogCard; className?: string }) {
  return (
    <article className={cn('group relative flex flex-col overflow-hidden rounded-3xl border border-slate-200/80 bg-white shadow-[0_1px_2px_rgb(15_23_42/0.04)] transition duration-300 hover:-translate-y-1 hover:shadow-[0_24px_48px_-24px_rgb(30_27_75/0.35)]', className)}>
      <div className="aspect-[16/10] overflow-hidden bg-slate-100">
        <Cover post={post} className="transition duration-500 group-hover:scale-[1.04]" />
      </div>
      <div className="flex flex-1 flex-col p-6">
        <div className="flex items-center justify-between gap-3">
          {post.category ? <CategoryPill>{post.category}</CategoryPill> : <span />}
          <ReadTime minutes={post.reading_minutes} />
        </div>
        <h3 className="mt-4 text-lg font-semibold leading-snug tracking-tight text-slate-950">
          <Link to={`/blog/${post.slug}`} className="after:absolute after:inset-0 focus:outline-none">
            {post.title}
          </Link>
        </h3>
        <p className="mt-2 line-clamp-3 text-[15px] leading-relaxed text-slate-600">{post.excerpt}</p>
        <div className="mt-auto flex items-center justify-between pt-6">
          <Author post={post} />
          <ArrowUpRight className="size-5 text-slate-300 transition group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-indigo-600" aria-hidden />
        </div>
      </div>
    </article>
  )
}

export function CardSkeleton() {
  return (
    <div className="overflow-hidden rounded-3xl border border-slate-200/80 bg-white">
      <div className="aspect-[16/10] animate-pulse bg-slate-100" />
      <div className="space-y-3 p-6">
        <div className="h-4 w-20 animate-pulse rounded-full bg-slate-100" />
        <div className="h-5 w-full animate-pulse rounded bg-slate-100" />
        <div className="h-5 w-2/3 animate-pulse rounded bg-slate-100" />
        <div className="h-4 w-full animate-pulse rounded bg-slate-100" />
      </div>
    </div>
  )
}
