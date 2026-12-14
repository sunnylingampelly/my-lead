/**
 * Lead Orbit's date and time pickers, used everywhere instead of the browser's own (which look different in every
 * browser). Values use the same strings as native inputs, so they drop in where `<input type="date|time|
 * datetime-local">` was:
 *   <DatePicker value="2026-12-13" onChange={(v) => ...} />           // "" when cleared
 *   <DateTimePicker value="2026-12-13T09:30" onChange={...} />          // local time, like datetime-local
 *   <TimePicker value="09:30" onChange={...} />
 * The calendar is react-day-picker (keyboard and screen-reader friendly) styled with the app's colours.
 */
import * as React from 'react'
import * as Popover from '@radix-ui/react-popover'
import { DayPicker, type DayPickerProps } from 'react-day-picker'
import { CalendarDays, ChevronLeft, ChevronRight, Clock, X } from 'lucide-react'
import { cn } from '@/lib/utils'

// ------------------------------------------------------------------ helpers

const pad = (n: number) => String(n).padStart(2, '0')

/** "2026-12-13" -> local Date (no time-zone shift). */
export function parseDay(v: string | null | undefined): Date | undefined {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(v ?? '')
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : undefined
}

/** Local Date -> "2026-12-13". */
export function formatDay(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

const display = (d: Date) => d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })

function timeLabel(hhmm: string) {
  const [h, m] = hhmm.split(':').map(Number)
  const d = new Date(2000, 0, 1, h, m)
  return d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
}

/** Every `step` minutes of the day, plus the current value if it falls between steps. */
function timeOptions(step: number, current?: string) {
  const out: string[] = []
  for (let t = 0; t < 24 * 60; t += step) out.push(`${pad(Math.floor(t / 60))}:${pad(t % 60)}`)
  if (current && /^\d{2}:\d{2}$/.test(current) && !out.includes(current)) out.push(current)
  return out.sort()
}

// ------------------------------------------------------------------ calendar

/** The month calendar on its own (also usable inline). */
export function Calendar({ className, classNames, ...props }: DayPickerProps) {
  return (
    <DayPicker
      showOutsideDays
      weekStartsOn={1}
      className={cn('p-3', className)}
      classNames={{
        months: 'relative flex flex-col gap-4 sm:flex-row',
        month: 'space-y-3',
        month_caption: 'flex h-8 items-center justify-center',
        caption_label: 'text-sm font-semibold',
        nav: 'absolute inset-x-0 top-0 flex h-8 items-center justify-between',
        button_previous:
          'inline-flex size-8 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-30',
        button_next:
          'inline-flex size-8 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-30',
        month_grid: 'w-full border-collapse',
        weekdays: 'flex',
        weekday: 'w-9 text-center text-[11px] font-medium uppercase tracking-wide text-muted-foreground',
        week: 'mt-1 flex w-full',
        day: 'size-9 p-0 text-center text-sm',
        day_button:
          'inline-flex size-9 items-center justify-center rounded-lg font-normal tabular-nums transition hover:bg-accent hover:text-accent-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
        selected:
          '[&>button]:bg-primary [&>button]:font-semibold [&>button]:text-primary-foreground [&>button]:shadow-sm [&>button:hover]:bg-primary',
        today: '[&>button]:font-semibold [&>button]:text-primary [&>button]:ring-1 [&>button]:ring-inset [&>button]:ring-primary/40',
        outside: 'text-muted-foreground/40',
        disabled: 'pointer-events-none opacity-30',
        hidden: 'invisible',
        ...classNames,
      }}
      components={{
        Chevron: ({ orientation }) => (orientation === 'left' ? <ChevronLeft className="size-4" /> : <ChevronRight className="size-4" />),
      }}
      {...props}
    />
  )
}

// ------------------------------------------------------------------ shared trigger

const triggerClass =
  'flex h-9 w-full items-center gap-2 rounded-md border border-input bg-background px-3 text-left text-sm shadow-sm transition-colors hover:border-ring/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50 data-[state=open]:border-ring data-[state=open]:ring-2 data-[state=open]:ring-ring/30'

// The panel is portalled to <body>. Inside a dialog, the dialog's scroll lock (react-remove-scroll) cancels wheel
// and touch scrolling for anything outside the dialog, so the time list would not scroll. Stopping those events
// here keeps them from reaching the lock's document listener.
const keepScroll = (e: React.SyntheticEvent) => e.stopPropagation()

function Panel({ children, align = 'start' }: { children: React.ReactNode; align?: 'start' | 'end' | 'center' }) {
  return (
    <Popover.Portal>
      <Popover.Content
        align={align}
        sideOffset={6}
        collisionPadding={12}
        onWheel={keepScroll}
        onTouchMove={keepScroll}
        className="z-50 rounded-xl border bg-popover text-popover-foreground shadow-pop outline-none animate-in fade-in-0 zoom-in-95"
      >
        {children}
      </Popover.Content>
    </Popover.Portal>
  )
}

interface Base {
  id?: string
  disabled?: boolean
  className?: string
  placeholder?: string
  /** Show an × to clear the value (default true). */
  clearable?: boolean
  'aria-label'?: string
  'aria-invalid'?: boolean
  'data-testid'?: string
}

function ClearButton({ onClear, label }: { onClear: () => void; label: string }) {
  return (
    <span
      role="button"
      tabIndex={0}
      aria-label={`Clear ${label}`}
      className="ml-auto rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
      onClick={(e) => {
        e.preventDefault()
        e.stopPropagation()
        onClear()
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          e.stopPropagation()
          onClear()
        }
      }}
    >
      <X className="size-3.5" />
    </span>
  )
}

// ------------------------------------------------------------------ date

export function DatePicker({
  value,
  onChange,
  min,
  max,
  id,
  disabled,
  className,
  placeholder = 'Pick a date',
  clearable = true,
  ...aria
}: Base & { value: string | null | undefined; onChange: (v: string) => void; min?: string; max?: string }) {
  const [open, setOpen] = React.useState(false)
  const selected = parseDay(value)
  const lo = parseDay(min)
  const hi = parseDay(max)
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild disabled={disabled}>
        <button type="button" id={id} className={cn(triggerClass, className)} aria-label={aria['aria-label']} aria-invalid={aria['aria-invalid']} data-testid={aria['data-testid']}>
          <CalendarDays className="size-4 shrink-0 text-muted-foreground" />
          <span className={cn('truncate', !selected && 'text-muted-foreground')}>{selected ? display(selected) : placeholder}</span>
          {clearable && selected && !disabled && <ClearButton onClear={() => onChange('')} label="date" />}
        </button>
      </Popover.Trigger>
      <Panel>
        <Calendar
          mode="single"
          selected={selected}
          defaultMonth={selected ?? lo ?? undefined}
          onSelect={(d) => {
            if (d) onChange(formatDay(d))
            setOpen(false)
          }}
          disabled={[...(lo ? [{ before: lo }] : []), ...(hi ? [{ after: hi }] : [])]}
          startMonth={lo}
          endMonth={hi}
          autoFocus
        />
        <div className="flex items-center justify-between border-t px-3 py-2">
          <button
            type="button"
            className="rounded-md px-2 py-1 text-xs font-medium text-primary hover:bg-primary/10 disabled:opacity-40"
            disabled={(!!lo && new Date() < lo) || (!!hi && new Date() > hi)}
            onClick={() => {
              onChange(formatDay(new Date()))
              setOpen(false)
            }}
          >
            Today
          </button>
          {clearable && selected && (
            <button
              type="button"
              className="rounded-md px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-muted"
              onClick={() => {
                onChange('')
                setOpen(false)
              }}
            >
              Clear
            </button>
          )}
        </div>
      </Panel>
    </Popover.Root>
  )
}

// ------------------------------------------------------------------ time

export function TimePicker({
  value,
  onChange,
  step = 15,
  id,
  disabled,
  className,
  placeholder = 'Pick a time',
  clearable = false,
  ...aria
}: Base & { value: string | null | undefined; onChange: (v: string) => void; step?: number }) {
  const [open, setOpen] = React.useState(false)
  const v = (value ?? '').slice(0, 5)
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild disabled={disabled}>
        <button type="button" id={id} className={cn(triggerClass, className)} aria-label={aria['aria-label']} aria-invalid={aria['aria-invalid']} data-testid={aria['data-testid']}>
          <Clock className="size-4 shrink-0 text-muted-foreground" />
          <span className={cn('truncate', !v && 'text-muted-foreground')}>{v ? timeLabel(v) : placeholder}</span>
          {clearable && v && !disabled && <ClearButton onClear={() => onChange('')} label="time" />}
        </button>
      </Popover.Trigger>
      <Panel>
        <TimeList value={v} step={step} onPick={(t) => { onChange(t); setOpen(false) }} />
      </Panel>
    </Popover.Root>
  )
}

function TimeList({ value, step, onPick, className }: { value: string; step: number; onPick: (t: string) => void; className?: string }) {
  const ref = React.useRef<HTMLDivElement>(null)
  React.useEffect(() => {
    // Open scrolled to the chosen time (or the morning). Only the list scrolls: scrollIntoView would also scroll
    // the page or dialog behind the panel.
    const list = ref.current
    const el = list?.querySelector<HTMLElement>('[data-active="true"]') ?? list?.querySelector<HTMLElement>('[data-time="09:00"]')
    if (list && el) list.scrollTop = Math.max(0, el.offsetTop - list.clientHeight / 2 + el.offsetHeight / 2)
  }, [])
  return (
    <div ref={ref} role="listbox" aria-label="Times" className={cn('relative max-h-64 w-32 overflow-y-auto overscroll-contain p-1', className)}>
      {timeOptions(step, value).map((t) => (
        <button
          key={t}
          type="button"
          role="option"
          aria-selected={t === value}
          data-time={t}
          data-active={t === value}
          onClick={() => onPick(t)}
          className={cn(
            'block w-full rounded-md px-3 py-1.5 text-left text-sm tabular-nums transition hover:bg-accent',
            t === value && 'bg-primary font-semibold text-primary-foreground hover:bg-primary',
          )}
        >
          {timeLabel(t)}
        </button>
      ))}
    </div>
  )
}

// ------------------------------------------------------------------ date and time

export function DateTimePicker({
  value,
  onChange,
  min,
  max,
  step = 15,
  id,
  disabled,
  className,
  placeholder = 'Pick a date and time',
  clearable = true,
  ...aria
}: Base & { value: string | null | undefined; onChange: (v: string) => void; min?: string; max?: string; step?: number }) {
  const [open, setOpen] = React.useState(false)
  const day = parseDay(value)
  const time = /T(\d{2}:\d{2})/.exec(value ?? '')?.[1] ?? ''
  const lo = parseDay(min)
  const hi = parseDay(max)
  const emit = (d: Date | undefined, t: string) => {
    if (!d) return
    onChange(`${formatDay(d)}T${t || '09:00'}`)
  }
  const label = day ? `${display(day)}${time ? `, ${timeLabel(time)}` : ''}` : placeholder
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild disabled={disabled}>
        <button type="button" id={id} className={cn(triggerClass, className)} aria-label={aria['aria-label']} aria-invalid={aria['aria-invalid']} data-testid={aria['data-testid']}>
          <CalendarDays className="size-4 shrink-0 text-muted-foreground" />
          <span className={cn('truncate', !day && 'text-muted-foreground')}>{label}</span>
          {clearable && day && !disabled && <ClearButton onClear={() => onChange('')} label="date and time" />}
        </button>
      </Popover.Trigger>
      <Panel>
        <div className="flex">
          <Calendar
            mode="single"
            selected={day}
            defaultMonth={day ?? lo ?? undefined}
            onSelect={(d) => emit(d, time)}
            disabled={[...(lo ? [{ before: lo }] : []), ...(hi ? [{ after: hi }] : [])]}
            startMonth={lo}
            endMonth={hi}
            autoFocus
          />
          <div className="border-l">
            <div className="border-b px-3 py-2 text-xs font-medium text-muted-foreground">Time</div>
            <TimeList className="max-h-[17rem]" value={time} step={step} onPick={(t) => emit(day ?? new Date(), t)} />
          </div>
        </div>
        <div className="flex items-center justify-between border-t px-3 py-2">
          {clearable && day ? (
            <button type="button" className="rounded-md px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-muted" onClick={() => { onChange(''); setOpen(false) }}>
              Clear
            </button>
          ) : (
            <span />
          )}
          <button type="button" className="rounded-md bg-primary px-3 py-1 text-xs font-semibold text-primary-foreground hover:bg-primary/90" onClick={() => setOpen(false)}>
            Done
          </button>
        </div>
      </Panel>
    </Popover.Root>
  )
}
