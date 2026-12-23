import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { errorMessage } from '@/api/client'
import { quotesApi, type QuoteSettings } from '@/api/quotes'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, Input, Textarea } from '@/components/ui/form-controls'
import { productName } from '@/lib/brand'

type Form = Record<keyof Omit<QuoteSettings, 'next_number' | 'auto_deal_rules'>, string>

/** CRM settings › Quotes: seller details printed on quotes, numbering, validity, default GST and the UPI ID. */
export function QuoteSettingsTab({ appId, manage }: { appId: string; manage: boolean }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['crm', appId, 'quote-settings'], queryFn: () => quotesApi(appId).settings() })
  const [v, setV] = useState<Form | null>(null)
  const [busy, setBusy] = useState(false)
  const [rules, setRules] = useState(true)
  useEffect(() => {
    if (q.data) {
      const d = q.data
      setV({
        business_name: d.business_name ?? '', address: d.address ?? '', gstin: d.gstin ?? '', email: d.email ?? '', phone: d.phone ?? '',
        prefix: d.prefix, validity_days: String(d.validity_days), default_tax_pct: String(d.default_tax_pct), terms: d.terms ?? '',
        upi_id: d.upi_id ?? '', payee_name: d.payee_name ?? '',
      })
      setRules(d.auto_deal_rules !== false)
    }
  }, [q.data])
  if (q.isLoading || (!v && !q.isError)) return <LoadingRows />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const f = v!
  const set = (k: keyof Form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setV({ ...f, [k]: e.target.value })
  const save = async () => {
    setBusy(true)
    try {
      await quotesApi(appId).updateSettings({
        ...f,
        gstin: f.gstin.toUpperCase(),
        validity_days: Number(f.validity_days) || 15,
        default_tax_pct: Number(f.default_tax_pct) || 0,
        auto_deal_rules: rules,
      })
      await qc.invalidateQueries({ queryKey: ['crm', appId] })
      toast.success('Quote settings saved')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card className="max-w-2xl" data-testid="quote-settings">
      <CardHeader>
        <CardTitle>Quotes and payments</CardTitle>
        <CardDescription>
          Printed on every quote. Payments go straight to your UPI ID: buyers pay by QR or their UPI app and enter the reference, and you confirm it on the deal. {productName()} never holds the money.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 sm:grid-cols-2">
        <Field label="Business name" htmlFor="qs-name"><Input id="qs-name" maxLength={200} value={f.business_name} onChange={set('business_name')} disabled={!manage} /></Field>
        <Field label="GSTIN (optional)" htmlFor="qs-gstin" hint="Shows CGST/SGST or IGST on quotes."><Input id="qs-gstin" maxLength={15} value={f.gstin} onChange={set('gstin')} disabled={!manage} /></Field>
        <Field label="Address" htmlFor="qs-addr" className="sm:col-span-2"><Textarea id="qs-addr" rows={2} maxLength={1000} value={f.address} onChange={set('address')} disabled={!manage} /></Field>
        <Field label="Email" htmlFor="qs-email"><Input id="qs-email" type="email" value={f.email} onChange={set('email')} disabled={!manage} /></Field>
        <Field label="Phone" htmlFor="qs-phone"><Input id="qs-phone" value={f.phone} onChange={set('phone')} disabled={!manage} /></Field>
        <Field label="Number prefix" htmlFor="qs-prefix" hint={`Next: ${f.prefix}${new Date().getFullYear()}-${String(q.data!.next_number).padStart(4, '0')}`}>
          <Input id="qs-prefix" maxLength={12} value={f.prefix} onChange={set('prefix')} disabled={!manage} />
        </Field>
        <Field label="Valid for (days)" htmlFor="qs-valid"><Input id="qs-valid" type="number" min={1} max={365} value={f.validity_days} onChange={set('validity_days')} disabled={!manage} /></Field>
        <Field label="Default GST % on new items" htmlFor="qs-tax"><Input id="qs-tax" type="number" min={0} max={100} step="any" value={f.default_tax_pct} onChange={set('default_tax_pct')} disabled={!manage} /></Field>
        <div />
        <Field label="UPI ID" htmlFor="qs-upi" hint="Like yourbusiness@okhdfcbank"><Input id="qs-upi" maxLength={100} value={f.upi_id} onChange={set('upi_id')} disabled={!manage} /></Field>
        <Field label="Payee name (shown in UPI apps)" htmlFor="qs-payee"><Input id="qs-payee" maxLength={100} value={f.payee_name} onChange={set('payee_name')} disabled={!manage} /></Field>
        <label className="flex items-start gap-2 text-sm sm:col-span-2">
          <input type="checkbox" className="mt-0.5 size-4 accent-primary" checked={rules} onChange={(e) => setRules(e.target.checked)} disabled={!manage} data-testid="quote-auto-deal-rules" />
          <span>
            <span className="font-medium">Move deals automatically</span>
            <span className="block text-muted-foreground">
              When a buyer accepts a quote, the deal moves to its last stage before Won and takes the quote&apos;s total as its amount. When payments for the full amount are confirmed, the deal is marked won.
            </span>
          </span>
        </label>
        <Field label="Default terms and conditions" htmlFor="qs-terms" className="sm:col-span-2"><Textarea id="qs-terms" rows={3} maxLength={5000} value={f.terms} onChange={set('terms')} disabled={!manage} /></Field>
      </CardContent>
      {manage && (
        <CardFooter>
          <Button loading={busy} onClick={save} data-testid="quote-settings-save">Save</Button>
        </CardFooter>
      )}
    </Card>
  )
}
