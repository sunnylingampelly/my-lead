/** Design tab: layout, ready-made themes, colours, selling points, font, corners, fields and the button. */
import { Check, Plus, X } from 'lucide-react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { cn } from '@/lib/utils'
import { FONTS, type FormDesign, type FormLayout } from '@/types/forms'
import { type TabProps } from './meta'
import { PreviewPane } from './PreviewPane'
import { FormThumb } from './Thumb'
import { ColorField, RequiredText, Segmented, Switch } from './ui'

const THEMES: Record<'light' | 'dark', Partial<FormDesign>> = {
  light: { theme: 'light', background_color: '#ffffff', text_color: '#0f172a' },
  dark: { theme: 'dark', background_color: '#0f172a', text_color: '#f8fafc' },
}

type Preset = { name: string; accent: string; button?: string; dark?: boolean }

/** One click sets the accent, the button and the light or dark surface together. */
const PRESETS: Preset[] = [
  { name: 'Indigo', accent: '#4f46e5' },
  { name: 'Ocean', accent: '#0284c7' },
  { name: 'Emerald', accent: '#059669' },
  { name: 'Sunset', accent: '#ea580c' },
  { name: 'Rose', accent: '#e11d48' },
  { name: 'Violet', accent: '#7c3aed' },
  { name: 'Graphite', accent: '#334155', button: '#0f172a' },
  { name: 'Midnight', accent: '#818cf8', button: '#6366f1', dark: true },
]

const LAYOUTS: { key: FormLayout; label: string; hint: string }[] = [
  { key: 'card', label: 'Card', hint: 'A clean card with an accent edge' },
  { key: 'split', label: 'Split', hint: 'Your pitch in a colour panel beside the form' },
  { key: 'minimal', label: 'Minimal', hint: 'No card: sits straight on your page' },
]

const presetOf = (p: Preset): Partial<FormDesign> => ({
  ...THEMES[p.dark ? 'dark' : 'light'],
  primary_color: p.accent,
  button_color: p.button ?? p.accent,
  button_text_color: '#ffffff',
})

export function DesignTab({ def, patch, meta, write }: TabProps) {
  const d = def.design
  const set = (p: Partial<FormDesign>) => patch({ design: { ...d, ...p } })
  const fonts = meta?.fonts?.length ? meta.fonts : [...FONTS]
  const layout = d.layout ?? 'card'
  const highlights = d.highlights ?? []
  const activePreset = PRESETS.find(
    (p) => p.accent.toLowerCase() === d.primary_color.toLowerCase() && (p.button ?? p.accent).toLowerCase() === d.button_color.toLowerCase() && !!p.dark === (d.theme === 'dark'),
  )
  const setHighlight = (i: number, v: string) => set({ highlights: highlights.map((h, j) => (j === i ? v : h)) })

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,400px)]">
      <fieldset disabled={!write} className="min-w-0 space-y-4">
        <legend className="sr-only">Design</legend>

        <Card>
          <CardHeader>
            <CardTitle>Layout</CardTitle>
            <CardDescription>How the form sits on its page.</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3" role="radiogroup" aria-label="Layout">
              {LAYOUTS.map((l) => {
                const on = layout === l.key
                return (
                  <button
                    key={l.key}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    data-testid={`layout-${l.key}`}
                    onClick={() => set({ layout: l.key })}
                    className={cn('overflow-hidden rounded-xl border text-left transition hover:border-primary/50', on && 'border-primary ring-2 ring-primary/30')}
                  >
                    <FormThumb layout={l.key} accent={d.primary_color} dark={d.theme === 'dark'} className="rounded-none" />
                    <span className="block p-2.5">
                      <span className="flex items-center gap-1.5 text-sm font-medium">
                        {l.label}
                        {on && <Check className="size-3.5 text-primary" />}
                      </span>
                      <span className="block text-xs text-muted-foreground">{l.hint}</span>
                    </span>
                  </button>
                )
              })}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Theme & colours</CardTitle>
            <CardDescription>Pick a theme, then fine-tune any colour.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            <div className="grid grid-cols-4 gap-2 sm:grid-cols-8" role="radiogroup" aria-label="Theme">
              {PRESETS.map((p) => {
                const on = activePreset?.name === p.name
                return (
                  <button
                    key={p.name}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    aria-label={`${p.name} theme`}
                    title={p.name}
                    onClick={() => set(presetOf(p))}
                    className={cn('group flex flex-col items-center gap-1.5 rounded-lg border p-2 transition hover:border-primary/50', on && 'border-primary ring-2 ring-primary/30')}
                  >
                    <span
                      className="relative flex size-9 items-center justify-center rounded-full shadow-sm ring-1 ring-black/5"
                      style={{ background: p.dark ? `linear-gradient(135deg, #0f172a 50%, ${p.accent} 50%)` : `linear-gradient(135deg, ${p.accent}, ${p.accent}b3)` }}
                    >
                      {on && <Check className="size-4 text-white drop-shadow" />}
                    </span>
                    <span className="text-[11px] font-medium text-muted-foreground group-hover:text-foreground">{p.name}</span>
                  </button>
                )
              })}
            </div>
            <div className="space-y-1.5">
              <span className="block text-sm font-medium">Surface</span>
              <Segmented
                label="Surface"
                value={d.theme}
                onChange={(v) => set(THEMES[v])}
                options={[
                  ['light', 'Light'],
                  ['dark', 'Dark'],
                ]}
              />
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <ColorField id="d-primary" label="Accent" value={d.primary_color} onChange={(v) => set({ primary_color: v })} />
              <ColorField id="d-bg" label="Background" value={d.background_color} onChange={(v) => set({ background_color: v })} />
              <ColorField id="d-text" label="Text" value={d.text_color} onChange={(v) => set({ text_color: v })} />
            </div>
            <div className="space-y-1.5">
              <span className="block text-sm font-medium">Page backdrop</span>
              <Segmented
                label="Page backdrop"
                value={d.page_background ?? 'glow'}
                onChange={(v) => set({ page_background: v })}
                options={[
                  ['glow', 'Glow'],
                  ['mesh', 'Colour mesh'],
                  ['plain', 'Plain'],
                ]}
              />
              <p className="text-xs text-muted-foreground">Behind the form on its hosted page. Embedded forms take your website’s background.</p>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Why fill it in?</CardTitle>
            <CardDescription>Short selling points with ticks, under the description (or in the Split panel). Forms that say what happens next get more replies.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {highlights.map((h, i) => (
              <div key={i} className="flex items-center gap-2">
                <span className="flex size-6 shrink-0 items-center justify-center rounded-full" style={{ background: `${d.primary_color}1f`, color: d.primary_color }}>
                  <Check className="size-3.5" />
                </span>
                <Input aria-label={`Selling point ${i + 1}`} value={h} maxLength={100} onChange={(e) => setHighlight(i, e.target.value)} placeholder="e.g. A reply within one working day" />
                <button type="button" aria-label={`Remove selling point ${i + 1}`} className="rounded p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground" onClick={() => set({ highlights: highlights.filter((_, j) => j !== i) })}>
                  <X className="size-4" />
                </button>
              </div>
            ))}
            {highlights.length < 4 && (
              <button type="button" className="inline-flex items-center gap-1.5 text-sm font-medium text-primary hover:underline" onClick={() => set({ highlights: [...highlights, ''] })} data-testid="add-highlight">
                <Plus className="size-4" /> Add a selling point
              </button>
            )}
            <Field label="Reassurance under the button" htmlFor="d-trust" hint="Shown with a small lock. Leave empty to hide it.">
              <Input id="d-trust" value={d.trust_text ?? ''} maxLength={140} placeholder="e.g. We reply within one working day." onChange={(e) => set({ trust_text: e.target.value })} />
            </Field>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Typography & fields</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <Switch id="d-sitefont" label="Use my website’s font" hint="The form inherits the font of the page it is embedded on (inline and pop-up embeds)." checked={d.use_site_font} onChange={(v) => set({ use_site_font: v })} />
            <Field label="Font" htmlFor="d-font">
              <Select id="d-font" value={d.font} disabled={d.use_site_font || !write} onChange={(e) => set({ font: e.target.value })}>
                {fonts.filter((f) => f !== 'Inter' || d.font === 'Inter').map((f) => (
                  <option key={f} value={f}>
                    {f === 'system' ? 'Inter (default)' : f}
                  </option>
                ))}
              </Select>
            </Field>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <span className="block text-sm font-medium">Field style</span>
                <Segmented
                  label="Field style"
                  value={d.field_style ?? 'soft'}
                  onChange={(v) => set({ field_style: v })}
                  options={[
                    ['soft', 'Soft'],
                    ['outline', 'Outline'],
                  ]}
                />
              </div>
              <div className="space-y-1.5">
                <span className="block text-sm font-medium">Labels</span>
                <Segmented
                  label="Label position"
                  value={d.label_position}
                  onChange={(v) => set({ label_position: v })}
                  options={[
                    ['top', 'Above'],
                    ['left', 'Beside'],
                    ['hidden', 'Hidden'],
                  ]}
                />
              </div>
            </div>
            <p className="text-xs text-muted-foreground">Hidden labels become placeholders and stay available to screen readers. “Beside” stacks on phones.</p>
            <Field label={`Corner radius: ${d.radius}px`} htmlFor="d-radius">
              <input id="d-radius" type="range" min={0} max={24} value={d.radius} onChange={(e) => set({ radius: Number(e.target.value) })} className="w-full accent-[hsl(var(--primary))]" />
            </Field>
            <Field label={`Maximum width: ${d.max_width}px`} htmlFor="d-width" hint={layout === 'split' ? 'The form side; the Split panel adds room beside it on wide screens.' : undefined}>
              <input id="d-width" type="range" min={280} max={1000} step={10} value={d.max_width} onChange={(e) => set({ max_width: Number(e.target.value) })} className="w-full accent-[hsl(var(--primary))]" />
            </Field>
            <Switch id="d-title" label="Show title and description" checked={d.show_title} onChange={(v) => set({ show_title: v })} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Submit button</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <Field label="Button text" htmlFor="d-btn" hint="Say what they get: “Get my quote” beats “Submit”.">
              <RequiredText id="d-btn" value={d.button_text} maxLength={60} onChange={(v) => set({ button_text: v })} />
            </Field>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <ColorField id="d-btn-bg" label="Button colour" value={d.button_color} onChange={(v) => set({ button_color: v })} />
              <ColorField id="d-btn-fg" label="Button text colour" value={d.button_text_color} onChange={(v) => set({ button_text_color: v })} />
            </div>
          </CardContent>
        </Card>
      </fieldset>
      <PreviewPane def={def} meta={meta} />
    </div>
  )
}
