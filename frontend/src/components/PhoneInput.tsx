/** Phone number fields: a country code picker (flag + dial code) beside the number. India, the UAE and the US first. */
import * as React from 'react'
import { Check, ChevronDown } from 'lucide-react'
import { CountryFlag } from '@/components/CountryFlag'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/form-controls'
import { ALL_COUNTRIES, type Country, OTHER_COUNTRIES, PRIMARY_COUNTRIES } from '@/lib/regions'
import { cn } from '@/lib/utils'

const PLACEHOLDER: Record<string, string> = { IN: '98765 43210', AE: '50 123 4567', US: '(415) 555-2671' }
const dialOf = (code: string) => ALL_COUNTRIES.find((c) => c.code === code)?.dial ?? ''

/** The flag + dial code button and its country list. */
export function CountryCodePicker({
  country,
  onCountry,
  disabled,
  className,
}: {
  country: string
  onCountry: (code: string) => void
  disabled?: boolean
  className?: string
}) {
  const item = (c: Country) => (
    <DropdownMenuItem key={c.code} onSelect={() => onCountry(c.code)} className="gap-2.5" data-testid={`phone-country-${c.code}`}>
      <span aria-hidden className="flex">
        <CountryFlag code={c.code} decorative />
      </span>
      <span className="flex-1 truncate">{c.name}</span>
      <span className="tabular-nums text-muted-foreground">{c.dial}</span>
      <Check className={cn('size-3.5', c.code === country ? 'opacity-100' : 'opacity-0')} />
    </DropdownMenuItem>
  )
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        type="button"
        disabled={disabled}
        aria-label={`Country code ${dialOf(country)}`}
        title={ALL_COUNTRIES.find((c) => c.code === country)?.name ?? country}
        data-testid="phone-country"
        className={cn(
          'flex h-9 shrink-0 items-center gap-1.5 rounded-md border border-input bg-card px-2.5 text-sm shadow-sm transition-colors',
          'hover:bg-muted/50 focus-visible:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/25',
          'disabled:cursor-not-allowed disabled:opacity-50 data-[state=open]:border-primary',
          className,
        )}
      >
        <span aria-hidden className="flex">
          <CountryFlag code={country} decorative />
        </span>
        <span className="tabular-nums">{dialOf(country)}</span>
        <ChevronDown className="size-3.5 text-muted-foreground" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-80 w-64 overflow-y-auto">
        <div className="px-2 pb-1 pt-1.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Main markets</div>
        {PRIMARY_COUNTRIES.map(item)}
        <div className="mx-1 my-1 h-px bg-border" />
        <div className="px-2 pb-1 pt-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Other countries</div>
        {OTHER_COUNTRIES.map(item)}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** Country chosen separately; the input holds the national number (the server parses it for that country). */
export function PhoneInput({
  country,
  onCountry,
  id,
  className,
  disabled,
  ...props
}: { country: string; onCountry: (c: string) => void } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div className={cn('flex gap-2', className)}>
      <CountryCodePicker country={country} onCountry={onCountry} disabled={disabled} />
      <Input id={id} type="tel" inputMode="tel" autoComplete="tel-national" placeholder={PLACEHOLDER[country] ?? 'Phone number'} disabled={disabled} {...props} />
    </div>
  )
}

/** Split "+919876543210" into a country and its national number (the preferred country wins a shared code like +1). */
export function splitPhone(value: string | null | undefined, preferred: string): { country: string; national: string } {
  const v = (value ?? '').trim()
  if (!v.startsWith('+')) return { country: preferred, national: v }
  const digits = '+' + v.slice(1).replace(/\D/g, '')
  const pref = ALL_COUNTRIES.find((c) => c.code === preferred)
  if (pref && digits.startsWith(pref.dial)) return { country: pref.code, national: digits.slice(pref.dial.length) }
  const match = [...ALL_COUNTRIES].sort((a, b) => b.dial.length - a.dial.length).find((c) => digits.startsWith(c.dial))
  return match ? { country: match.code, national: digits.slice(match.dial.length) } : { country: preferred, national: v }
}

/** "+<dial><digits>", or '' when no number was typed. A leading trunk 0 (098765…) is dropped. */
export function joinPhone(country: string, national: string): string {
  const digits = national.replace(/\D/g, '').replace(/^0+/, '')
  return digits ? `${dialOf(country)}${digits}` : ''
}

/** A phone field whose value is one international number ("+919876543210"), with the country code picked separately. */
export function PhoneNumberInput({
  value,
  onChange,
  defaultCountry = 'IN',
  id,
  disabled,
  className,
  placeholder,
}: {
  value: string | null | undefined
  onChange: (value: string) => void
  defaultCountry?: string | null
  id?: string
  disabled?: boolean
  className?: string
  placeholder?: string
}) {
  const fallback = defaultCountry && ALL_COUNTRIES.some((c) => c.code === defaultCountry) ? defaultCountry : 'IN'
  const [state, setState] = React.useState(() => splitPhone(value, fallback))
  // Follow outside changes (a reset or a loaded record), but not our own echo while typing.
  React.useEffect(() => {
    if ((value ?? '') !== joinPhone(state.country, state.national)) setState(splitPhone(value, state.country || fallback))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value])
  const update = (next: { country: string; national: string }) => {
    setState(next)
    onChange(joinPhone(next.country, next.national))
  }
  return (
    <div className={cn('flex gap-2', className)}>
      <CountryCodePicker country={state.country} onCountry={(c) => update({ ...state, country: c })} disabled={disabled} />
      <Input
        id={id}
        type="tel"
        inputMode="tel"
        autoComplete="tel-national"
        disabled={disabled}
        placeholder={placeholder ?? PLACEHOLDER[state.country] ?? 'Phone number'}
        value={state.national}
        // A pasted international number ("+971 50…") switches the country code to match.
        onChange={(e) => update(e.target.value.trim().startsWith('+') ? splitPhone(e.target.value, state.country) : { ...state, national: e.target.value })}
      />
    </div>
  )
}
