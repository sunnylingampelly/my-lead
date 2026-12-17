/**
 * A small, safe Markdown renderer for blog posts. It builds React elements directly: raw HTML in the text is
 * shown as text, never rendered, and links and images only accept safe URLs. Supports headings (with ids for
 * the table of contents), paragraphs, bold, italic, strikethrough, inline code, links, images with captions,
 * bullet and numbered lists, task lists, quotes and callouts ("> **Tip:** ..."), code blocks, tables and
 * horizontal rules.
 */
import { Fragment, type ReactNode } from 'react'
import { cn } from '@/lib/utils'

export interface Heading {
  id: string
  text: string
  level: number
}

const safeHref = (url: string) => (/^(https?:\/\/|mailto:|\/(?!\/)|#)/i.test(url.trim()) ? url.trim() : null)
const safeSrc = (url: string) => (/^(https:\/\/|\/api\/v1\/public\/blog\/images\/)/i.test(url.trim()) ? url.trim() : null)

export const slugifyHeading = (s: string) =>
  s
    .toLowerCase()
    .replace(/[*_`~[\]()]/g, '')
    .replace(/[^\p{L}\p{N}]+/gu, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 80) || 'section'

const plain = (s: string) => s.replace(/!\[[^\]]*\]\([^)]*\)/g, '').replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/[*_`~]/g, '').trim()

/** The h2 and h3 headings, for a table of contents. Ids match the rendered headings. */
export function headings(md: string): Heading[] {
  const out: Heading[] = []
  const seen = new Map<string, number>()
  let fence = false
  for (const line of md.split('\n')) {
    if (/^\s*```/.test(line)) fence = !fence
    const m = !fence && /^(#{2,3})\s+(.+?)\s*#*\s*$/.exec(line)
    if (m) {
      const text = plain(m[2])
      let id = slugifyHeading(text)
      const n = seen.get(id) ?? 0
      seen.set(id, n + 1)
      if (n) id = `${id}-${n + 1}`
      out.push({ id, text, level: m[1].length })
    }
  }
  return out
}

// ------------------------------------------------------------------ inline

const INLINE = /(!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\))|(\[([^\]]+)\]\(([^)\s]+)\))|(`([^`]+)`)|(\*\*([^*]+)\*\*)|(__([^_]+)__)|(~~([^~]+)~~)|(\*([^*\s][^*]*)\*)|(_([^_\s][^_]*)_)|(https?:\/\/[^\s<)]+[^\s<).,;:!?'"])/

function inline(text: string, key = 'i'): ReactNode[] {
  const out: ReactNode[] = []
  let rest = text
  let k = 0
  while (rest) {
    const m = INLINE.exec(rest)
    if (!m) {
      out.push(rest)
      break
    }
    if (m.index) out.push(rest.slice(0, m.index))
    const id = `${key}-${k++}`
    if (m[1]) {
      const src = safeSrc(m[3])
      out.push(src ? <img key={id} src={src} alt={m[2]} title={m[4]} loading="lazy" className="inline-block max-h-[1.4em] align-middle" /> : m[2])
    } else if (m[5]) {
      const href = safeHref(m[7])
      const external = !!href && /^https?:/i.test(href)
      out.push(
        href ? (
          <a key={id} href={href} {...(external ? { target: '_blank', rel: 'noopener noreferrer' } : {})} className="font-medium text-primary underline decoration-primary/30 underline-offset-4 transition hover:decoration-primary">
            {inline(m[6], id)}
          </a>
        ) : (
          m[6]
        ),
      )
    } else if (m[8]) {
      out.push(<code key={id} className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[0.88em] text-slate-800">{m[9]}</code>)
    } else if (m[10] || m[12]) {
      out.push(<strong key={id} className="font-semibold text-slate-900">{inline(m[11] ?? m[13], id)}</strong>)
    } else if (m[14]) {
      out.push(<del key={id}>{inline(m[15], id)}</del>)
    } else if (m[16] || m[18]) {
      out.push(<em key={id}>{inline(m[17] ?? m[19], id)}</em>)
    } else if (m[20]) {
      out.push(
        <a key={id} href={m[20]} target="_blank" rel="noopener noreferrer" className="font-medium text-primary underline decoration-primary/30 underline-offset-4 hover:decoration-primary">
          {m[20]}
        </a>,
      )
    }
    rest = rest.slice(m.index + m[0].length)
  }
  return out
}

// ------------------------------------------------------------------ blocks

const CALLOUT: Record<string, string> = {
  tip: 'border-emerald-300 bg-emerald-50 text-emerald-950',
  note: 'border-sky-300 bg-sky-50 text-sky-950',
  info: 'border-sky-300 bg-sky-50 text-sky-950',
  warning: 'border-amber-300 bg-amber-50 text-amber-950',
  important: 'border-rose-300 bg-rose-50 text-rose-950',
}

const isBlockStart = (l: string) => /^(#{1,6}\s|```|>|\s*([-*+]|\d+[.)])\s|\|.*\||(-{3,}|\*{3,}|_{3,})\s*$|!\[)/.test(l)

export function Markdown({ source, className }: { source: string; className?: string }) {
  const lines = (source || '').replace(/\r\n?/g, '\n').split('\n')
  const blocks: ReactNode[] = []
  const ids = new Map<string, number>()
  let i = 0
  let b = 0
  const headingId = (text: string) => {
    let id = slugifyHeading(plain(text))
    const n = ids.get(id) ?? 0
    ids.set(id, n + 1)
    if (n) id = `${id}-${n + 1}`
    return id
  }

  while (i < lines.length) {
    const line = lines[i]
    const key = `b${b++}`
    if (!line.trim()) {
      i++
      continue
    }
    // Code block
    const fence = /^\s*```\s*([\w+-]*)/.exec(line)
    if (fence) {
      const code: string[] = []
      i++
      while (i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i++])
      i++
      blocks.push(
        <figure key={key} className="not-prose my-7 overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 shadow-lg">
          {fence[1] && <figcaption className="border-b border-white/10 px-4 py-2 font-mono text-[11px] uppercase tracking-wider text-slate-400">{fence[1]}</figcaption>}
          <pre className="overflow-x-auto p-4 text-[13px] leading-relaxed text-slate-100">
            <code>{code.join('\n')}</code>
          </pre>
        </figure>,
      )
      continue
    }
    // Heading
    const h = /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(line)
    if (h) {
      const level = Math.min(Math.max(h[1].length, 2), 4)
      const id = headingId(h[2])
      const cls = {
        2: 'mt-14 mb-4 scroll-mt-28 text-2xl font-semibold tracking-tight text-slate-950 sm:text-[1.75rem]',
        3: 'mt-10 mb-3 scroll-mt-28 text-xl font-semibold tracking-tight text-slate-950',
        4: 'mt-8 mb-2 scroll-mt-28 text-lg font-semibold text-slate-900',
      }[level]
      const Tag = `h${level}` as 'h2' | 'h3' | 'h4'
      blocks.push(
        <Tag key={key} id={id} className={cn('group', cls)}>
          {inline(h[2], key)}
          <a href={`#${id}`} aria-label="Link to this section" className="ml-2 text-slate-300 opacity-0 transition group-hover:opacity-100 hover:text-primary">
            #
          </a>
        </Tag>,
      )
      i++
      continue
    }
    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      blocks.push(<hr key={key} className="my-12 border-slate-200" />)
      i++
      continue
    }
    // Image on its own line: a figure with caption
    const img = /^!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)\s*$/.exec(line)
    if (img) {
      const src = safeSrc(img[2])
      if (src)
        blocks.push(
          <figure key={key} className="my-9">
            <img src={src} alt={img[1]} loading="lazy" className="w-full rounded-2xl border border-slate-200 object-cover shadow-sm" />
            {(img[3] || img[1]) && <figcaption className="mt-3 text-center text-sm text-slate-500">{img[3] || img[1]}</figcaption>}
          </figure>,
        )
      i++
      continue
    }
    // Quote / callout
    if (/^>/.test(line)) {
      const q: string[] = []
      while (i < lines.length && /^>/.test(lines[i])) q.push(lines[i++].replace(/^>\s?/, ''))
      const first = /^\s*\*\*(tip|note|info|warning|important)[:!]?\*\*:?\s*/i.exec(q[0] ?? '') ?? /^\s*\[!(tip|note|info|warning|important)\]\s*/i.exec(q[0] ?? '')
      if (first) {
        const kind = first[1].toLowerCase()
        q[0] = q[0].slice(first[0].length)
        blocks.push(
          <aside key={key} className={cn('my-8 rounded-2xl border-l-4 px-5 py-4 text-[15px] leading-relaxed', CALLOUT[kind])}>
            <p className="mb-1 text-xs font-bold uppercase tracking-wider opacity-70">{kind}</p>
            {q.filter((x) => x.trim()).map((x, n) => (
              <p key={n} className="mt-1">
                {inline(x, `${key}-${n}`)}
              </p>
            ))}
          </aside>,
        )
      } else {
        blocks.push(
          <blockquote key={key} className="my-9 border-l-4 border-primary/60 pl-6 text-xl font-medium italic leading-relaxed text-slate-700">
            {q.filter((x) => x.trim()).map((x, n) => (
              <p key={n} className="mt-2 first:mt-0">
                {inline(x, `${key}-${n}`)}
              </p>
            ))}
          </blockquote>,
        )
      }
      continue
    }
    // Table
    if (/^\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const cells = (l: string) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim())
      const head = cells(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && /^\|.*\|\s*$/.test(lines[i])) rows.push(cells(lines[i++]))
      blocks.push(
        <div key={key} className="my-8 overflow-x-auto rounded-2xl border border-slate-200">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-slate-900">
              <tr>
                {head.map((c, n) => (
                  <th key={n} className="px-4 py-3 font-semibold">
                    {inline(c, `${key}-h${n}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((r, rn) => (
                <tr key={rn}>
                  {r.map((c, n) => (
                    <td key={n} className="px-4 py-3 align-top text-slate-700">
                      {inline(c, `${key}-${rn}-${n}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      )
      continue
    }
    // Lists
    const li = /^\s*([-*+]|\d+[.)])\s+/.exec(line)
    if (li) {
      const ordered = /\d/.test(li[1])
      const items: string[] = []
      while (i < lines.length && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) {
        let item = lines[i++].replace(/^\s*([-*+]|\d+[.)])\s+/, '')
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) item += ' ' + lines[i++].trim()
        items.push(item)
      }
      const List = ordered ? 'ol' : 'ul'
      blocks.push(
        <List key={key} className={cn('my-6 space-y-2.5 pl-6 text-[17px] leading-relaxed text-slate-700', ordered ? 'list-decimal marker:font-semibold marker:text-primary' : 'list-disc marker:text-primary')}>
          {items.map((it, n) => {
            const task = /^\[( |x)\]\s+/i.exec(it)
            return (
              <li key={n} className={cn('pl-1.5', task && 'list-none -ml-6 flex items-start gap-2.5')}>
                {task && (
                  <span className={cn('mt-1 grid size-[18px] shrink-0 place-items-center rounded border text-[11px]', task[1].trim() ? 'border-primary bg-primary text-white' : 'border-slate-300')} aria-hidden>
                    {task[1].trim() ? '✓' : ''}
                  </span>
                )}
                <span>{inline(task ? it.slice(task[0].length) : it, `${key}-${n}`)}</span>
              </li>
            )
          })}
        </List>,
      )
      continue
    }
    // Paragraph: consecutive lines until a blank line or another block
    const para: string[] = [line]
    i++
    while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i])) para.push(lines[i++])
    blocks.push(
      <p key={key} className="my-5 text-[17px] leading-[1.8] text-slate-700">
        {para.map((p, n) => (
          <Fragment key={n}>
            {n > 0 && (para[n - 1].endsWith('  ') ? <br /> : ' ')}
            {inline(p.trimEnd(), `${key}-${n}`)}
          </Fragment>
        ))}
      </p>,
    )
  }
  return <div className={cn('blog-body', className)}>{blocks}</div>
}
