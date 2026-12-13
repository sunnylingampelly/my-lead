import * as React from 'react'
import * as LabelPrimitive from '@radix-ui/react-label'
import * as SelectPrimitive from '@radix-ui/react-select'
import { Check, ChevronDown, ChevronUp } from 'lucide-react'
import { cn } from '@/lib/utils'

const fieldBase =
  'flex w-full rounded-md border border-input bg-card px-3 text-sm shadow-sm transition-colors placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/25 focus-visible:ring-offset-0 focus-visible:border-primary disabled:cursor-not-allowed disabled:opacity-50 aria-[invalid=true]:border-destructive aria-[invalid=true]:focus-visible:ring-destructive/30'

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, type, ...props }, ref) => (
    <input type={type} className={cn(fieldBase, 'h-9 py-1', className)} ref={ref} {...props} />
  ),
)
Input.displayName = 'Input'

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(
  ({ className, ...props }, ref) => (
    <textarea className={cn(fieldBase, 'min-h-[80px] py-2', className)} ref={ref} {...props} />
  ),
)
Textarea.displayName = 'Textarea'

/**
 * Lead Orbit's drop-down: a styled list (Radix Select) that keeps the native <select> API, so call sites write
 * `<Select value onChange={(e) => e.target.value}>` with `<option>` / `<optgroup>` children exactly as before.
 * A hidden native select underneath holds the value (form submits, `name`, `required`, the forwarded ref) and
 * is the `target` of onChange. For react-hook-form use `Controller` (not `register`), so the list stays in sync.
 */
type Opt = { value: string; label: React.ReactNode; text: string; disabled?: boolean }
type Group = { label: string | null; options: Opt[] }
const EMPTY = '__lo_empty__' // Radix items can't have an empty value; "" (e.g. "Any") maps to this

function textOf(node: React.ReactNode): string {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(textOf).join('')
  if (React.isValidElement(node)) return textOf((node.props as { children?: React.ReactNode }).children)
  return ''
}

function flatten(children: React.ReactNode): React.ReactElement[] {
  const out: React.ReactElement[] = []
  React.Children.forEach(children, (c) => {
    if (!React.isValidElement(c)) return
    if (c.type === React.Fragment) out.push(...flatten((c.props as { children?: React.ReactNode }).children))
    else out.push(c)
  })
  return out
}

function readOptions(children: React.ReactNode): Group[] {
  const groups: Group[] = [{ label: null, options: [] }]
  const opt = (el: React.ReactElement): Opt => {
    const props = el.props as { value?: string | number; children?: React.ReactNode; disabled?: boolean }
    const text = textOf(props.children)
    return { value: props.value !== undefined ? String(props.value) : text, label: props.children, text, disabled: props.disabled }
  }
  for (const el of flatten(children)) {
    if (el.type === 'option') groups[groups.length - 1].options.push(opt(el))
    else if (el.type === 'optgroup') {
      const props = el.props as { label?: string; children?: React.ReactNode }
      groups.push({ label: props.label ?? '', options: flatten(props.children).filter((o) => o.type === 'option').map(opt) })
      groups.push({ label: null, options: [] })
    }
  }
  return groups.filter((g) => g.options.length)
}

const toItem = (v: string) => (v === '' ? EMPTY : v)
const fromItem = (v: string) => (v === EMPTY ? '' : v)

export const Select = React.forwardRef<HTMLSelectElement, React.SelectHTMLAttributes<HTMLSelectElement> & { placeholder?: string }>(
  ({ className, children, value, defaultValue, onChange, onBlur, disabled, id, name, required, placeholder, style, ...rest }, ref) => {
    const native = React.useRef<HTMLSelectElement | null>(null)
    const groups = React.useMemo(() => readOptions(children), [children])
    const all = groups.flatMap((g) => g.options)
    const controlled = value !== undefined
    const [inner, setInner] = React.useState<string>(() => (defaultValue !== undefined ? String(defaultValue) : (all[0]?.value ?? '')))
    const current = controlled ? String(value ?? '') : inner
    // Like a native select: a value that isn't in the list shows the first option.
    const shown = all.some((o) => o.value === current) ? current : (all[0]?.value ?? '')
    const setRefs = (el: HTMLSelectElement | null) => {
      native.current = el
      if (typeof ref === 'function') ref(el)
      else if (ref) (ref as React.MutableRefObject<HTMLSelectElement | null>).current = el
    }
    const pick = (v: string) => {
      const el = native.current
      if (!controlled) setInner(v)
      if (el) {
        el.value = v
        onChange?.({ target: el, currentTarget: el, type: 'change' } as unknown as React.ChangeEvent<HTMLSelectElement>)
      }
    }
    const aria = rest as Record<string, unknown>
    return (
      <div className="relative">
        {/* The real value, for forms, `required`, refs and tools that set a select directly. */}
        <select
          ref={setRefs}
          name={name}
          required={required}
          disabled={disabled}
          tabIndex={-1}
          aria-hidden="true"
          value={current}
          onChange={(e) => {
            if (!controlled) setInner(e.target.value)
            onChange?.(e)
          }}
          className="pointer-events-none absolute inset-0 h-full w-full opacity-0"
        >
          {children}
        </select>
        <SelectPrimitive.Root value={toItem(shown)} onValueChange={(v) => pick(fromItem(v))} disabled={disabled} onOpenChange={(o) => !o && onBlur?.({ target: native.current } as unknown as React.FocusEvent<HTMLSelectElement>)}>
          <SelectPrimitive.Trigger
            id={id}
            style={style}
            aria-label={aria['aria-label'] as string | undefined}
            aria-labelledby={aria['aria-labelledby'] as string | undefined}
            aria-describedby={aria['aria-describedby'] as string | undefined}
            aria-invalid={aria['aria-invalid'] as boolean | undefined}
            data-testid={aria['data-testid'] as string | undefined}
            title={aria.title as string | undefined}
            className={cn(fieldBase, 'h-9 items-center justify-between gap-2 py-1 pr-2.5 text-left data-[placeholder]:text-muted-foreground data-[state=open]:border-primary data-[state=open]:ring-2 data-[state=open]:ring-ring/25', className)}
          >
            <span className="min-w-0 flex-1 truncate">
              <SelectPrimitive.Value placeholder={placeholder}>{all.find((o) => o.value === shown)?.label ?? placeholder}</SelectPrimitive.Value>
            </span>
            <SelectPrimitive.Icon asChild>
              <ChevronDown className="size-4 shrink-0 text-muted-foreground" />
            </SelectPrimitive.Icon>
          </SelectPrimitive.Trigger>
          <SelectPrimitive.Portal>
            <SelectPrimitive.Content
              position="popper"
              sideOffset={4}
              collisionPadding={12}
              className="relative z-[60] max-h-[min(22rem,var(--radix-select-content-available-height))] min-w-[var(--radix-select-trigger-width)] overflow-hidden rounded-lg border bg-popover text-popover-foreground shadow-pop animate-in fade-in-0 zoom-in-95"
            >
              <SelectPrimitive.ScrollUpButton className="flex h-6 items-center justify-center text-muted-foreground">
                <ChevronUp className="size-4" />
              </SelectPrimitive.ScrollUpButton>
              <SelectPrimitive.Viewport className="p-1">
                {groups.map((g, gi) => (
                  <SelectPrimitive.Group key={gi}>
                    {g.label !== null && <SelectPrimitive.Label className="px-2.5 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{g.label}</SelectPrimitive.Label>}
                    {g.options.map((o) => (
                      <SelectPrimitive.Item
                        key={o.value}
                        value={toItem(o.value)}
                        disabled={o.disabled}
                        data-value={o.value}
                        className="relative flex cursor-pointer select-none items-center rounded-md py-1.5 pl-8 pr-3 text-sm outline-none focus:outline-none focus-visible:shadow-none focus-visible:outline-none focus-visible:ring-0 data-[disabled]:pointer-events-none data-[highlighted]:bg-accent data-[state=checked]:font-medium data-[disabled]:opacity-40"
                      >
                        <SelectPrimitive.ItemIndicator className="absolute left-2.5 inline-flex">
                          <Check className="size-4 text-primary" />
                        </SelectPrimitive.ItemIndicator>
                        <SelectPrimitive.ItemText>{o.label}</SelectPrimitive.ItemText>
                      </SelectPrimitive.Item>
                    ))}
                  </SelectPrimitive.Group>
                ))}
              </SelectPrimitive.Viewport>
              <SelectPrimitive.ScrollDownButton className="flex h-6 items-center justify-center text-muted-foreground">
                <ChevronDown className="size-4" />
              </SelectPrimitive.ScrollDownButton>
            </SelectPrimitive.Content>
          </SelectPrimitive.Portal>
        </SelectPrimitive.Root>
      </div>
    )
  },
)
Select.displayName = 'Select'

export const Label = React.forwardRef<
  React.ElementRef<typeof LabelPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof LabelPrimitive.Root>
>(({ className, ...props }, ref) => (
  <LabelPrimitive.Root ref={ref} className={cn('text-sm font-medium leading-none', className)} {...props} />
))
Label.displayName = 'Label'

interface FieldProps {
  label: string
  htmlFor: string
  error?: string
  hint?: React.ReactNode
  children: React.ReactNode
  className?: string
  action?: React.ReactNode
}

export function Field({ label, htmlFor, error, hint, children, className, action }: FieldProps) {
  return (
    <div className={cn('space-y-1.5', className)}>
      <div className="flex items-center justify-between">
        <Label htmlFor={htmlFor}>{label}</Label>
        {action}
      </div>
      {children}
      {error ? (
        <p role="alert" className="text-xs font-medium text-destructive">
          {error}
        </p>
      ) : hint ? (
        <p className="text-xs text-muted-foreground">{hint}</p>
      ) : null}
    </div>
  )
}
