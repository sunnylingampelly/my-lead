import { currencyLocale } from '@/lib/regions'

export function formatMoney(amount: number | string | null | undefined, currency: string | null | undefined) {
  if (amount === null || amount === undefined || !currency) return '—'
  const n = typeof amount === 'string' ? Number(amount) : amount
  return new Intl.NumberFormat(currencyLocale(currency), { style: 'currency', currency, maximumFractionDigits: n < 1 ? 4 : 2 }).format(n)
}
