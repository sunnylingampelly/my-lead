import { useEffect, useRef } from 'react'

const WORD = 'Lead Orbit'
const R = 150 // radius of the light that follows the pointer, in SVG units

/**
 * The large "Lead Orbit" wordmark at the bottom of the footer: dark letters that fade out towards the bottom, with a
 * small light that catches only the part under the pointer. The SVG is sized to the text once the font has loaded, so it
 * always spans the footer's width. Decorative.
 */
export function FooterWordmark() {
  const svg = useRef<SVGSVGElement>(null)
  const text = useRef<SVGTextElement>(null)
  const edge = useRef<SVGRadialGradientElement>(null)
  const glow = useRef<SVGRadialGradientElement>(null)
  const shine = useRef<SVGGElement>(null)

  useEffect(() => {
    let alive = true
    const fit = () => {
      const t = text.current
      const s = svg.current
      if (!alive || !t || !s) return
      const b = t.getBBox()
      // Crop at the baseline (no descenders in the word), so the letters sit on the very bottom of the page.
      if (b.width > 0) s.setAttribute('viewBox', `${b.x - 4} ${b.y} ${b.width + 8} ${-b.y + 2}`)
    }
    fit()
    document.fonts?.ready.then(fit).catch(() => {})
    return () => {
      alive = false
    }
  }, [])

  const move = (e: React.PointerEvent<SVGSVGElement>) => {
    const s = svg.current
    const m = s?.getScreenCTM()
    if (!s || !m) return
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse())
    for (const g of [edge.current, glow.current]) {
      g?.setAttribute('cx', String(p.x))
      g?.setAttribute('cy', String(p.y))
    }
    shine.current?.setAttribute('opacity', '1')
  }
  const leave = () => shine.current?.setAttribute('opacity', '0')

  const word = (props: React.SVGProps<SVGTextElement>, ref?: React.Ref<SVGTextElement>) => (
    <text ref={ref} x="0" y="0" dominantBaseline="alphabetic" fontWeight={600} letterSpacing="-0.045em" fontSize="300" {...props}>
      {WORD}
    </text>
  )

  return (
    <svg
      ref={svg}
      viewBox="0 -230 1500 300"
      className="mt-12 block h-auto w-full select-none font-sans sm:mt-16"
      aria-hidden
      onPointerMove={move}
      onPointerLeave={leave}
    >
      <defs>
        <linearGradient id="fw-fill" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor="#25233a" />
          <stop offset="0.6" stopColor="#17152a" />
          <stop offset="1" stopColor="#0b0b14" stopOpacity="0.2" />
        </linearGradient>
        <radialGradient ref={edge} id="fw-edge" gradientUnits="userSpaceOnUse" cx="300" cy="-220" r={R}>
          <stop offset="0" stopColor="#ffffff" stopOpacity="1" />
          <stop offset="0.45" stopColor="#c7d2fe" stopOpacity="0.6" />
          <stop offset="1" stopColor="#c7d2fe" stopOpacity="0" />
        </radialGradient>
        <radialGradient ref={glow} id="fw-glow" gradientUnits="userSpaceOnUse" cx="300" cy="-220" r={R * 1.15}>
          <stop offset="0" stopColor="#a5b4fc" stopOpacity="0.45" />
          <stop offset="0.5" stopColor="#818cf8" stopOpacity="0.15" />
          <stop offset="1" stopColor="#818cf8" stopOpacity="0" />
        </radialGradient>
        {/* A thin rim along the letters' outer edges: the shape minus a slightly shrunk copy of itself. Working on the
            rendered shape (not a stroke) avoids outlining the font's overlapping contours. */}
        <filter id="fw-rim" x="-2%" y="-10%" width="104%" height="120%">
          <feMorphology in="SourceAlpha" operator="erode" radius="3.5" result="inner" />
          <feComposite in="SourceGraphic" in2="inner" operator="out" />
        </filter>
      </defs>
      {word({ fill: 'url(#fw-fill)' }, text)}
      <g ref={shine} opacity="0" style={{ transition: 'opacity 400ms ease' }}>
        {word({ fill: 'url(#fw-glow)' })}
        {word({ fill: 'url(#fw-edge)', filter: 'url(#fw-rim)' })}
      </g>
    </svg>
  )
}
