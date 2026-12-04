import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/**
 * Small inline flag. Emoji flags render as plain letters on Windows, so every country offered in the pickers
 * (lib/regions) is drawn as a simplified SVG; any other code gets a neutral code label.
 */
const BOX = 'h-3 w-[18px] shrink-0 rounded-[2px] ring-1 ring-border'

/** A five-pointed star centred on (cx, cy). */
const star = (cx: number, cy: number, r: number) =>
  Array.from({ length: 10 }, (_, i) => {
    const a = (Math.PI / 5) * i - Math.PI / 2
    const rr = i % 2 ? r * 0.4 : r
    return `${(cx + rr * Math.cos(a)).toFixed(2)},${(cy + rr * Math.sin(a)).toFixed(2)}`
  }).join(' ')

/** The Union Jack, drawn in a 30x20 box (Great Britain, and Australia's canton). */
const unionJack = (
  <>
    <rect width="30" height="20" fill="#012169" />
    <path d="M0 0L30 20M30 0L0 20" stroke="#fff" strokeWidth="4" />
    <path d="M0 0L30 20M30 0L0 20" stroke="#C8102E" strokeWidth="1.5" />
    <path d="M15 0V20M0 10H30" stroke="#fff" strokeWidth="6" />
    <path d="M15 0V20M0 10H30" stroke="#C8102E" strokeWidth="3.4" />
  </>
)

const FLAGS: Record<string, { label: string; view?: string; body: ReactNode }> = {
  IN: {
    label: 'India',
    body: (
      <>
        <rect width="30" height="20" fill="#fff" />
        <rect width="30" height="6.67" fill="#FF9933" />
        <rect y="13.33" width="30" height="6.67" fill="#138808" />
        <circle cx="15" cy="10" r="2.6" fill="none" stroke="#000080" strokeWidth="0.8" />
      </>
    ),
  },
  AE: {
    label: 'United Arab Emirates',
    view: '0 0 30 15',
    body: (
      <>
        <rect width="30" height="5" fill="#00732F" />
        <rect y="5" width="30" height="5" fill="#fff" />
        <rect y="10" width="30" height="5" fill="#000" />
        <rect width="7.5" height="15" fill="#FF0000" />
      </>
    ),
  },
  US: {
    label: 'United States',
    view: '0 0 38 20',
    body: (
      <>
        <rect width="38" height="20" fill="#fff" />
        {[0, 2, 4, 6, 8, 10, 12].map((i) => (
          <rect key={i} y={(i * 20) / 13} width="38" height={20 / 13} fill="#B22234" />
        ))}
        <rect width="15.2" height={(20 * 7) / 13} fill="#3C3B6E" />
      </>
    ),
  },
  GB: { label: 'United Kingdom', body: unionJack },
  AU: {
    label: 'Australia',
    body: (
      <>
        <rect width="30" height="20" fill="#012169" />
        <svg width="15" height="10" viewBox="0 0 30 20">{unionJack}</svg>
        <polygon points={star(7.5, 15, 2.6)} fill="#fff" />
        {[[22.5, 4, 1.3], [26, 9, 1.3], [19.5, 10, 1.3], [22.5, 16.5, 1.4], [24.5, 12.5, 0.8]].map(([x, y, r]) => (
          <polygon key={`${x}-${y}`} points={star(x, y, r)} fill="#fff" />
        ))}
      </>
    ),
  },
  BD: {
    label: 'Bangladesh',
    body: (
      <>
        <rect width="30" height="20" fill="#006A4E" />
        <circle cx="13.5" cy="10" r="5.5" fill="#F42A41" />
      </>
    ),
  },
  CA: {
    label: 'Canada',
    body: (
      <>
        <rect width="30" height="20" fill="#fff" />
        <rect width="7.5" height="20" fill="#D52B1E" />
        <rect x="22.5" width="7.5" height="20" fill="#D52B1E" />
        <path d="M15 4.2l1.1 2.1 1.4-.6-.5 3 1.7-1.6.4 1.2 1.6-.3-.6 1.9.8.4-3 2.4.4 1.2-2.6-.4V16h-1.4v-2.5l-2.6.4.4-1.2-3-2.4.8-.4-.6-1.9 1.6.3.4-1.2 1.7 1.6-.5-3 1.4.6z" fill="#D52B1E" />
      </>
    ),
  },
  DE: {
    label: 'Germany',
    body: (
      <>
        <rect width="30" height="6.67" fill="#000" />
        <rect y="6.67" width="30" height="6.67" fill="#DD0000" />
        <rect y="13.33" width="30" height="6.67" fill="#FFCE00" />
      </>
    ),
  },
  LK: {
    label: 'Sri Lanka',
    body: (
      <>
        <rect width="30" height="20" fill="#FFBE29" />
        <rect x="1.2" y="1.2" width="4" height="17.6" fill="#00534E" />
        <rect x="5.2" y="1.2" width="4" height="17.6" fill="#EB7400" />
        <rect x="10.4" y="1.2" width="18.4" height="17.6" fill="#8D153A" />
        <ellipse cx="19.6" cy="10" rx="4" ry="4.6" fill="#FFBE29" />
      </>
    ),
  },
  NP: {
    label: 'Nepal',
    body: (
      <>
        <path d="M9 1.5L21 10.5H13L21 18.5H9Z" fill="#DC143C" stroke="#003893" strokeWidth="1.2" strokeLinejoin="round" />
        <circle cx="12.6" cy="8" r="1.5" fill="#fff" />
        <circle cx="12.6" cy="14.6" r="1.8" fill="#fff" />
      </>
    ),
  },
  QA: {
    label: 'Qatar',
    body: (
      <>
        <rect width="30" height="20" fill="#8A1538" />
        <path
          d={`M0 0H8${Array.from({ length: 9 }, (_, i) => `L11 ${(i * 2 + 1) * (20 / 18)}L8 ${(i + 1) * 2 * (20 / 18)}`).join('')}H0Z`}
          fill="#fff"
        />
      </>
    ),
  },
  SA: {
    label: 'Saudi Arabia',
    body: (
      <>
        <rect width="30" height="20" fill="#006C35" />
        <rect x="8" y="6" width="14" height="3" rx="1" fill="#fff" opacity="0.9" />
        <path d="M8.5 13.2H21.5" stroke="#fff" strokeWidth="1" strokeLinecap="round" />
      </>
    ),
  },
  SG: {
    label: 'Singapore',
    body: (
      <>
        <rect width="30" height="10" fill="#EF3340" />
        <rect y="10" width="30" height="10" fill="#fff" />
        <circle cx="6.5" cy="5" r="3.3" fill="#fff" />
        <circle cx="7.8" cy="5" r="3.1" fill="#EF3340" />
        {[[10.2, 2.9], [12.2, 4.3], [11.4, 6.8], [9, 6.8], [8.3, 4.3]].map(([x, y]) => (
          <polygon key={`${x}-${y}`} points={star(x, y, 0.75)} fill="#fff" />
        ))}
      </>
    ),
  },
}

/** `decorative`: the flag sits beside text that already names the country (no label of its own). */
export function CountryFlag({ code, className, decorative }: { code?: string | null; className?: string; decorative?: boolean }) {
  const c = (code ?? '').toUpperCase()
  const f = FLAGS[c]
  if (f)
    return (
      <svg viewBox={f.view ?? '0 0 30 20'} preserveAspectRatio="none" className={cn(BOX, className)} {...(decorative ? { 'aria-hidden': true } : { role: 'img', 'aria-label': f.label })}>
        {f.body}
      </svg>
    )
  if (!c) return null
  return (
    <span className={cn('inline-flex h-3.5 shrink-0 items-center rounded-[3px] bg-muted px-1 font-mono text-[9px] font-semibold leading-none text-muted-foreground ring-1 ring-border', className)} {...(decorative ? { 'aria-hidden': true } : { 'aria-label': c })}>
      {c}
    </span>
  )
}
