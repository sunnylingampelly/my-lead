/** Live preview of a form draft, rendered the way the embed renders it. */
import { useEffect, useMemo, useRef, useState, type CSSProperties, type FormEvent } from 'react'
import { Check, Lock } from 'lucide-react'
import { CountryFlag } from '@/components/CountryFlag'
import { ALL_COUNTRIES } from '@/lib/regions'
import type { FormDefinition, FormField, FormsMeta } from '@/types/forms'
import { cn } from '@/lib/utils'
import { conditionPasses, fontStack, googleFontUrl, sanitizeHtml } from './meta'

type Values = Record<string, unknown>

function useGoogleFont(font: string, enabled: boolean) {
  useEffect(() => {
    if (!enabled || !font || font === 'system') return
    const id = `sc-font-${font.replace(/\s+/g, '-')}`
    if (document.getElementById(id)) return
    const link = document.createElement('link')
    link.id = id
    link.rel = 'stylesheet'
    link.href = googleFontUrl(font)
    document.head.appendChild(link)
  }, [font, enabled])
}

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [w, setW] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(([e]) => setW(e!.contentRect.width))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, w] as const
}

export function FormPreview({
  def,
  meta,
  device = 'desktop',
  showSuccess = false,
  selectedId,
  onSelect,
}: {
  def: FormDefinition
  meta?: FormsMeta
  device?: 'desktop' | 'mobile'
  showSuccess?: boolean
  selectedId?: string | null
  onSelect?: (id: string) => void
}) {
  const d = def.design
  useGoogleFont(d.font, !d.use_site_font)
  const [values, setValues] = useState<Values>({})
  const [stepIdx, setStepIdx] = useState(0)
  const [submitted, setSubmitted] = useState(false)
  const [ref, width] = useWidth<HTMLDivElement>()
  const formRef = useRef<HTMLFormElement>(null)

  const steps = def.steps.length ? def.steps : [{ id: 'step_1', title: '' }]
  const last = steps.length - 1
  const step = Math.min(stepIdx, last)
  const narrow = device === 'mobile' || (width > 0 && width < 480)
  const dark = d.theme === 'dark'

  const valueOf = (f: FormField): unknown => (f.id in values ? values[f.id] : f.type === 'checkboxes' ? (f.default ? f.default.split(',').map((s) => s.trim()) : []) : f.type === 'consent' ? f.default === 'true' : f.default)
  const allValues = useMemo(() => {
    const out: Values = {}
    for (const f of def.fields) out[f.id] = f.id in values ? values[f.id] : f.default
    return out
  }, [def.fields, values])
  const visible = def.fields.filter((f) => f.type !== 'hidden' && Math.min(f.step, last) === step && conditionPasses(f, allValues))
  const set = (id: string, v: unknown) => setValues((s) => ({ ...s, [id]: v }))

  const layout = d.layout ?? 'card'
  const highlights = (d.highlights ?? []).filter((h) => h.trim())
  const hasHeading = d.show_title && !!(def.title || def.description)
  const split = layout === 'split' && (hasHeading || highlights.length > 0)
  const sideBySide = split && !narrow && width >= 640
  const line = dark ? 'rgba(148,163,184,.24)' : `color-mix(in srgb, ${d.text_color} 12%, transparent)`
  const vars = {
    '--sc-primary': d.primary_color,
    '--sc-radius': `${d.radius}px`,
    fontFamily: d.use_site_font ? 'inherit' : fontStack(d.font),
    background: layout === 'minimal' ? 'transparent' : d.background_color,
    color: d.text_color,
    borderRadius: Math.max(Math.min(d.radius + 6, 28), 14),
  } as CSSProperties
  const inputStyle: CSSProperties = {
    borderRadius: Math.round(d.radius * 0.85),
    border: `1.5px solid ${line}`,
    background: d.field_style === 'outline' ? d.background_color : `color-mix(in srgb, ${dark ? '#ffffff' : d.text_color} ${dark ? 5 : 3}%, ${d.background_color})`,
    color: d.text_color,
    width: '100%',
    minWidth: 0,
    minHeight: 44,
    padding: '10px 13px',
    fontSize: 14,
    outlineColor: d.primary_color,
    fontFamily: 'inherit',
  }
  const tick = (onPanel: boolean) => (
    <span className="mt-px flex size-5 shrink-0 items-center justify-center rounded-full" style={onPanel ? { background: 'rgba(255,255,255,.2)', color: '#fff' } : { background: `${d.primary_color}1f`, color: d.primary_color }}>
      <Check className="size-3" strokeWidth={3} />
    </span>
  )
  const highlightList = (onPanel: boolean) =>
    highlights.length > 0 && (
      <ul className="mb-5 mt-1 space-y-2.5">
        {highlights.map((h, i) => (
          <li key={i} className="flex items-start gap-2.5 text-sm" style={onPanel ? { color: '#fff' } : undefined}>
            {tick(onPanel)}
            <span>{h}</span>
          </li>
        ))}
      </ul>
    )
  const heading = (onPanel: boolean) =>
    hasHeading && (
      <div className="mb-4">
        {def.title && <h2 className={onPanel ? 'text-2xl font-bold leading-tight tracking-tight text-white' : 'text-2xl font-bold leading-tight tracking-tight'}>{def.title}</h2>}
        {def.description && (
          <p className="mt-2 whitespace-pre-line text-sm leading-relaxed" style={{ color: onPanel ? 'rgba(255,255,255,.85)' : undefined, opacity: onPanel ? 1 : 0.68 }}>
            {def.description}
          </p>
        )}
      </div>
    )
  const muted: CSSProperties = { opacity: 0.7, fontSize: 12 }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (!formRef.current?.reportValidity()) return
    if (step < last) setStepIdx(step + 1)
    else setSubmitted(true)
  }

  const success = showSuccess || submitted
  const countries = meta?.countries?.length ? meta.countries : ALL_COUNTRIES

  const body = success ? (
    <div className="py-4 text-center">
      <div className="mx-auto mb-4 flex size-14 items-center justify-center rounded-full" style={{ background: `${d.primary_color}1f`, color: d.primary_color, boxShadow: `0 0 0 8px ${d.primary_color}0f` }}>
        <Check className="size-7" strokeWidth={3} />
      </div>
      <div className="sc-preview-success text-[15px] leading-relaxed [&_a]:underline [&_p]:my-2 [&_strong]:block [&_strong]:text-lg [&_strong]:tracking-tight" dangerouslySetInnerHTML={{ __html: sanitizeHtml(def.success.message_html) }} />
      {def.success.mode !== 'message' && def.success.redirect_url && (
        <p style={muted} className="mt-3">
          {def.success.mode === 'redirect' ? 'Visitors go straight to' : `Then redirects after ${def.success.redirect_delay}s to`} <span className="break-all">{def.success.redirect_url}</span>
        </p>
      )}
      {submitted && !showSuccess && (
        <button
          type="button"
          className="mt-4 text-xs underline"
          style={{ color: d.primary_color }}
          onClick={() => {
            setSubmitted(false)
            setStepIdx(0)
            setValues({})
          }}
        >
          Start over
        </button>
      )}
    </div>
  ) : (
    <form ref={formRef} onSubmit={onSubmit} noValidate={false} aria-label="Form preview">
      {!split && heading(false)}
      {!split && highlightList(false)}
      {steps.length > 1 && (
        <div className="mb-4">
          <div className="mb-1.5 flex justify-between gap-2" style={muted}>
            <span className="truncate">{steps[step]?.title || `Step ${step + 1}`}</span>
            <span className="shrink-0">
              {step + 1} / {steps.length}
            </span>
          </div>
          <div className="h-2 overflow-hidden rounded-full" style={{ background: line }}>
            <div className="h-full rounded-full transition-all" style={{ width: `${((step + 1) / steps.length) * 100}%`, background: d.primary_color }} />
          </div>
        </div>
      )}
      <div className={narrow ? 'grid grid-cols-1 gap-3.5' : 'grid grid-cols-2 gap-3.5'}>
        {visible.length === 0 && <p style={muted} className="col-span-full">No fields on this step yet.</p>}
        {visible.map((f) => (
          <div
            key={f.id}
            className={`${narrow || f.width === 'full' || f.type === 'phone' || d.label_position === 'left' ? 'col-span-full' : ''} min-w-0 rounded-md transition ${selectedId === f.id ? 'outline outline-2 outline-offset-4' : ''}`}
            style={selectedId === f.id ? { outlineColor: d.primary_color } : undefined}
            onClickCapture={() => onSelect?.(f.id)}
          >
            <PreviewField key={f.default_country ?? ''} f={f} value={valueOf(f)} onChange={(v) => set(f.id, v)} inputStyle={inputStyle} labelPos={narrow && d.label_position === 'left' ? 'top' : d.label_position} primary={d.primary_color} countries={countries} defaultCountry={meta?.default_country ?? null} />
          </div>
        ))}
      </div>
      {def.settings.subscribe_on_submit.length > 0 && def.settings.consent_text && step === last && (
        <p className="mt-3" style={muted}>
          {def.settings.consent_text}
        </p>
      )}
      <div className="mt-5 flex items-center gap-2">
        {step > 0 && (
          <button type="button" onClick={() => setStepIdx(step - 1)} className="px-4 py-2.5 text-sm font-medium" style={{ ...inputStyle, width: 'auto', padding: '10px 16px' }}>
            Back
          </button>
        )}
        <button
          type="submit"
          className="group flex-1 px-4 py-3 text-sm font-semibold transition hover:-translate-y-px hover:brightness-105"
          style={{
            background: `linear-gradient(180deg, color-mix(in srgb, ${d.button_color} 86%, #fff), ${d.button_color})`,
            color: d.button_text_color,
            borderRadius: Math.round(d.radius * 0.85),
            boxShadow: `0 8px 20px -8px ${d.button_color}b3, inset 0 1px 0 rgba(255,255,255,.22)`,
          }}
        >
          {step < last ? 'Next' : d.button_text || 'Submit'}
          <span aria-hidden className="ml-2 inline-block transition group-hover:translate-x-0.5">→</span>
        </button>
      </div>
      {d.trust_text && step === last && (
        <p className="mt-3 flex items-center justify-center gap-1.5 text-center" style={muted}>
          <Lock className="size-3.5 shrink-0" />
          {d.trust_text}
        </p>
      )}
    </form>
  )

  const brand = (meta?.branding ?? false) && (
    <p className="mt-4 text-center" style={{ ...muted, fontSize: 11 }}>
      Powered by <strong>Lead Orbit</strong>
    </p>
  )
  const maxWidth = device === 'mobile' ? Math.min(d.max_width, 360) : split && sideBySide ? d.max_width + 420 : d.max_width

  return (
    <div ref={ref} className="w-full min-w-0">
      {split ? (
        <div
          className={cn('mx-auto w-full overflow-hidden shadow-card ring-1 ring-black/5 transition-all', sideBySide && 'grid grid-cols-[minmax(0,.92fr)_minmax(0,1.08fr)]')}
          style={{ ...vars, maxWidth }}
          data-testid="form-preview"
          data-layout="split"
        >
          <div
            className="relative flex flex-col justify-center overflow-hidden p-6"
            style={{ background: `radial-gradient(320px 240px at 110% -10%, rgba(255,255,255,.22), transparent 60%), linear-gradient(155deg, color-mix(in srgb, ${d.primary_color} 92%, #fff), ${d.primary_color} 45%, color-mix(in srgb, ${d.primary_color} 62%, #000))` }}
          >
            {heading(true)}
            {highlightList(true)}
          </div>
          <div className="p-5 sm:p-6">
            {body}
            {brand}
          </div>
        </div>
      ) : (
        <div
          className={cn('relative mx-auto w-full overflow-hidden transition-all', layout === 'minimal' ? 'p-1' : 'p-5 shadow-card ring-1 ring-black/5 sm:p-6')}
          style={{ ...vars, maxWidth }}
          data-testid="form-preview"
          data-layout={layout}
        >
          {layout === 'card' && <span aria-hidden className="absolute inset-x-0 top-0 h-1" style={{ background: `linear-gradient(90deg, ${d.primary_color}, color-mix(in srgb, ${d.primary_color} 45%, #fff))` }} />}
          {body}
          {brand}
        </div>
      )}
    </div>
  )
}

function PreviewField({
  f,
  value,
  onChange,
  inputStyle,
  labelPos,
  primary,
  countries,
  defaultCountry,
}: {
  f: FormField
  value: unknown
  onChange: (v: unknown) => void
  inputStyle: CSSProperties
  labelPos: 'top' | 'left' | 'hidden'
  primary: string
  countries: { code: string; name: string; dial: string }[]
  defaultCountry: string | null
}) {
  const id = `pv_${f.id}`
  const label = f.label || '(no label)'
  const req = f.required ? <span aria-hidden style={{ color: '#dc2626' }}> *</span> : null
  const placeholder = f.placeholder || (labelPos === 'hidden' ? f.label : '')
  const str = typeof value === 'string' ? value : value == null ? '' : String(value)
  const [country, setCountry] = useState(f.default_country || defaultCountry || 'IN')
  const help = f.help ? (
    <p className="mt-1" style={{ opacity: 0.65, fontSize: 12 }}>
      {f.help}
    </p>
  ) : null

  if (f.type === 'consent') {
    return (
      <div>
        <label htmlFor={id} className="flex items-start gap-2 text-sm">
          <input id={id} type="checkbox" required={f.required} checked={!!value} onChange={(e) => onChange(e.target.checked)} className="mt-0.5 size-4 shrink-0" style={{ accentColor: primary }} />
          <span>
            {label}
            {req}
            {f.privacy_url && (
              <>
                {' '}
                <a href={f.privacy_url} target="_blank" rel="noopener noreferrer" className="underline" style={{ color: primary }}>
                  Privacy notice
                </a>
              </>
            )}
          </span>
        </label>
        {help}
      </div>
    )
  }

  let control
  switch (f.type) {
    case 'textarea':
      control = <textarea id={id} required={f.required} placeholder={placeholder} value={str} onChange={(e) => onChange(e.target.value)} rows={4} style={{ ...inputStyle, resize: 'vertical' }} maxLength={f.max_length ?? undefined} />
      break
    case 'select':
      control = (
        <select id={id} required={f.required} value={str} onChange={(e) => onChange(e.target.value)} style={inputStyle}>
          <option value="">{f.placeholder || 'Choose…'}</option>
          {f.options.map((o, i) => (
            <option key={`${o.value}-${i}`} value={o.value || o.label}>
              {o.label}
            </option>
          ))}
        </select>
      )
      break
    case 'radio':
    case 'checkboxes': {
      const arr = Array.isArray(value) ? (value as string[]) : []
      control = (
        <div role={f.type === 'radio' ? 'radiogroup' : 'group'} aria-labelledby={`${id}_l`} className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-2">
          {f.options.map((o, i) => {
            const v = o.value || o.label
            const oid = `${id}_${i}`
            return (
              <label
                key={oid}
                htmlFor={oid}
                className="flex cursor-pointer items-center gap-2.5 text-sm font-medium transition"
                style={{
                  ...inputStyle,
                  minHeight: 0,
                  ...((f.type === 'radio' ? str === v : arr.includes(v)) ? { borderColor: primary, background: `color-mix(in srgb, ${primary} 8%, transparent)` } : {}),
                }}
              >
                <input
                  id={oid}
                  type={f.type === 'radio' ? 'radio' : 'checkbox'}
                  name={id}
                  required={f.type === 'radio' && f.required}
                  checked={f.type === 'radio' ? str === v : arr.includes(v)}
                  onChange={(e) => onChange(f.type === 'radio' ? v : e.target.checked ? [...arr, v] : arr.filter((x) => x !== v))}
                  className="size-4 shrink-0"
                  style={{ accentColor: primary }}
                />
                {o.label}
              </label>
            )
          })}
        </div>
      )
      break
    }
    case 'phone':
      control = (
        <div className="flex gap-2">
          {/* The flag is drawn beside the native list (option text can't hold an image, and emoji flags don't show on Windows). */}
          <div style={{ position: 'relative', flex: 'none', width: 132 }}>
            <span aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 flex -translate-y-1/2">
              <CountryFlag code={country} decorative />
            </span>
            <select aria-label="Country code" value={country} onChange={(e) => setCountry(e.target.value)} style={{ ...inputStyle, width: '100%', paddingLeft: 34 }}>
              {countries.map((c) => (
                <option key={c.code} value={c.code}>
                  {c.dial} {c.code}
                </option>
              ))}
            </select>
          </div>
          <input id={id} type="tel" inputMode="tel" required={f.required} placeholder={placeholder} value={str} onChange={(e) => onChange(e.target.value)} style={inputStyle} />
        </div>
      )
      break
    case 'file':
      control = <input id={id} type="file" disabled style={{ ...inputStyle, cursor: 'not-allowed' }} />
      break
    case 'signature':
      control = (
        <div id={id} style={{ ...inputStyle, height: 110, borderStyle: 'dashed', display: 'flex', alignItems: 'center', justifyContent: 'center', opacity: 0.7 }}>
          Draw your signature here
        </div>
      )
      break
    case 'age_check':
      control = (
        <div id={id} style={{ display: 'grid', gap: 6, fontSize: 14 }}>
          <label style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input type="radio" name={id} disabled /> I&apos;m 18 or older
          </label>
          <label style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input type="radio" name={id} disabled /> I&apos;m under 18 (we&apos;ll ask a parent or guardian to confirm)
          </label>
        </div>
      )
      break
    case 'payment':
      control = (
        <div id={id} style={{ ...inputStyle, display: 'grid', gap: 6, fontSize: 13 }}>
          <span>
            Pay {f.amount ? <strong>₹{f.amount}</strong> : 'any amount'} to {f.payee_name || f.upi_id || 'your UPI ID'} by UPI (QR code and UPI apps)
          </span>
          <span style={{ opacity: 0.7 }}>Then enter the UPI transaction reference (UTR)</span>
        </div>
      )
      break
    default: {
      const type = f.type === 'email' ? 'email' : f.type === 'number' ? 'number' : f.type === 'date' ? 'date' : 'text'
      control = (
        <input
          id={id}
          type={type}
          required={f.required}
          placeholder={placeholder}
          value={str}
          min={f.type === 'number' ? (f.min ?? undefined) : undefined}
          max={f.type === 'number' ? (f.max ?? undefined) : undefined}
          maxLength={f.max_length ?? undefined}
          onChange={(e) => onChange(e.target.value)}
          style={inputStyle}
        />
      )
    }
  }

  const labelEl = (
    <label id={`${id}_l`} htmlFor={f.type === 'radio' || f.type === 'checkboxes' ? undefined : id} className={labelPos === 'hidden' ? 'sr-only' : 'mb-1.5 block text-[13px] font-semibold'}>
      {label}
      {req}
    </label>
  )
  if (labelPos === 'left')
    return (
      <div className="grid grid-cols-[minmax(0,35%)_minmax(0,1fr)] items-start gap-3">
        <div className="pt-2">{labelEl}</div>
        <div className="min-w-0">
          {control}
          {help}
        </div>
      </div>
    )
  return (
    <div>
      {labelEl}
      {control}
      {help}
    </div>
  )
}
