/** India's TRAI DLT registration for business calls (Voice → DLT registration). */
import { useEffect, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { CheckCircle2, TriangleAlert } from 'lucide-react'
import { useDltRegistration, voiceApi, vqk } from '@/api/voice'
import { errorMessage } from '@/api/client'
import { ErrorState, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Skeleton } from '@/components/ui/misc'
import { Checkbox } from '@/components/audience'
import { useWorkspace } from '@/hooks/useWorkspace'
import { formatDateTime } from '@/lib/utils'
import { BackToCampaignBanner, WhatIsThis } from '../email/campaignKit'

export function DltRegistrationPage() {
  const { app, can, org } = useWorkspace()
  const q = useDltRegistration(app!.id)
  const qc = useQueryClient()
  const write = can('settings.write')
  const [form, setForm] = useState({ principal_entity_id: '', entity_name: '', dlt_platform: '' })
  const [attest, setAttest] = useState(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (q.data)
      setForm({
        principal_entity_id: q.data.principal_entity_id ?? '',
        entity_name: q.data.entity_name ?? '',
        dlt_platform: q.data.dlt_platform ?? '',
      })
  }, [q.data])
  const dirty = useMemo(() => q.data && Object.entries(form).some(([k, v]) => (q.data![k as keyof typeof form] ?? '') !== v), [form, q.data])
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value })
  const save = async () => {
    setBusy(true)
    try {
      // Other stored registration IDs are sent back unchanged.
      const out = await voiceApi(app!.id).updateRegistration({
        ...form,
        us_brand_id: q.data?.us_brand_id ?? '',
        us_campaign_id: q.data?.us_campaign_id ?? '',
        attest,
      })
      qc.setQueryData(vqk.registration(app!.id), out)
      await qc.invalidateQueries({ queryKey: vqk.all(app!.id) })
      setAttest(false)
      toast.success(attest ? 'Registration saved and confirmed' : 'Registration saved')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <BackToCampaignBanner />
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${app!.id}` }, { label: 'Voice', to: `/apps/${app!.id}/voice` }, { label: 'DLT registration' }]}
        title="DLT registration"
        description="Indian operators block business calls from entities not registered on a DLT portal."
      />
      {q.isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
          <div className="space-y-6">
            <Card>
              <CardHeader>
                <CardTitle>🇮🇳 India: TRAI DLT</CardTitle>
                <CardDescription>Your Principal Entity registration on an operator DLT portal.</CardDescription>
              </CardHeader>
              <CardContent className="grid gap-4 sm:grid-cols-2">
                <Field label="Principal Entity ID" htmlFor="r-pe" hint="Digits only, usually 19" action={<WhatIsThis term="pe_id" />}>
                  <Input id="r-pe" inputMode="numeric" value={form.principal_entity_id} onChange={set('principal_entity_id')} disabled={!write} className="font-mono" />
                </Field>
                <Field label="Registered entity name" htmlFor="r-name">
                  <Input id="r-name" value={form.entity_name} onChange={set('entity_name')} disabled={!write} />
                </Field>
                <Field label="DLT portal" htmlFor="r-platform">
                  <Select id="r-platform" value={form.dlt_platform} onChange={set('dlt_platform')} disabled={!write}>
                    <option value="">Choose…</option>
                    {['Jio', 'Airtel', 'Vodafone Idea', 'BSNL', 'MTNL', 'Tata', 'Other'].map((p) => (
                      <option key={p}>{p}</option>
                    ))}
                  </Select>
                </Field>
              </CardContent>
            </Card>
            {write && (
              <Card>
                <CardContent className="space-y-4 pt-6">
                  <label className="flex items-start gap-3 text-sm">
                    <Checkbox checked={attest} onChange={(e) => setAttest(e.target.checked)} aria-label="Confirm registration" />
                    <span>
                      I confirm this registration is approved and belongs to this business.
                      <span className="block text-xs text-muted-foreground">Your name and the time are recorded. Changing any ID later clears the confirmation.</span>
                    </span>
                  </label>
                  <div className="flex justify-end">
                    <Button loading={busy} disabled={!dirty && !attest} onClick={save}>
                      Save registration
                    </Button>
                  </div>
                </CardContent>
              </Card>
            )}
          </div>
          <Card className="h-fit">
            <CardHeader>
              <CardTitle>Status</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              {q.data?.attested_at ? (
                <div className="flex items-start gap-2 text-success-strong" data-testid="registration-confirmed">
                  <CheckCircle2 className="mt-0.5 size-4" />
                  <span>
                    Confirmed by {q.data.attested_by_name ?? 'a team member'} on {formatDateTime(q.data.attested_at)}
                  </span>
                </div>
              ) : (
                <div className="flex items-start gap-2 text-warning-strong">
                  <TriangleAlert className="mt-0.5 size-4" /> Not confirmed. Campaigns to India cannot be sent until it is.
                </div>
              )}
              <p className="text-xs text-muted-foreground">Approval itself happens with the regulator and your provider.</p>
            </CardContent>
          </Card>
        </div>
      )}
    </>
  )
}
