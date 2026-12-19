/** A client's scheduled report (services/agency/reports.py): who gets it, how often, which sections, ad spend for cost
 * per lead, the share link, and a preview of the last full period. */
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Copy, ExternalLink, Link2Off, RefreshCw, Send } from 'lucide-react'
import { agencyApi, aqk, type ReportSection, type ReportSettings, useClientReport } from '@/api/agency'
import { errorMessage } from '@/api/client'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Switch } from '@/modules/forms/ui'
import { formatDate, formatDateTime } from '@/lib/utils'
import { ReportView, periodLabel } from './ReportView'

export function ClientReportDialog({
  orgId,
  client,
  currency,
  onClose,
}: {
  orgId: string
  client: { id: string; name: string } | null
  currency: string
  onClose: () => void
}) {
  const q = useClientReport(orgId, client?.id ?? null)
  return (
    <Dialog open={!!client} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{client?.name}: client report</DialogTitle>
          <DialogDescription>An email with the headline numbers and a link to the full report, weekly or monthly.</DialogDescription>
        </DialogHeader>
        {q.isLoading ? (
          <LoadingRows rows={4} />
        ) : q.isError || !q.data ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : (
          client && <ReportForm key={client.id} orgId={orgId} appId={client.id} s={q.data} currency={currency} onClose={onClose} />
        )}
      </DialogContent>
    </Dialog>
  )
}

const EMAIL = /^\S+@\S+\.\S+$/

function ReportForm({ orgId, appId, s, currency, onClose }: { orgId: string; appId: string; s: ReportSettings; currency: string; onClose: () => void }) {
  const qc = useQueryClient()
  const [enabled, setEnabled] = useState(s.exists ? s.enabled : true)
  const [frequency, setFrequency] = useState(s.frequency)
  const [recipients, setRecipients] = useState<string[]>(s.recipient_user_ids)
  const [extra, setExtra] = useState(s.extra_emails.join('\n'))
  const [sections, setSections] = useState<ReportSection[]>(s.sections)
  const [adSpend, setAdSpend] = useState(s.ad_spend !== null ? String(s.ad_spend) : '')
  const [busy, setBusy] = useState<string | null>(null)
  const [tried, setTried] = useState(false)

  const emails = extra
    .split(/[\s,;]+/)
    .map((e) => e.trim())
    .filter(Boolean)
  const badEmail = emails.find((e) => !EMAIL.test(e))
  const spend = adSpend.trim().replace(/,/g, '')
  const spendNum = spend ? Number(spend) : null
  const errors = {
    extra: badEmail ? `${badEmail} isn't an email address.` : emails.length > 10 ? 'Up to 10 extra addresses.' : undefined,
    sections: sections.length === 0 ? 'Choose at least one section.' : undefined,
    recipients: enabled && recipients.length === 0 && emails.length === 0 ? 'Choose who gets the report, or add an email address.' : undefined,
    spend: spendNum !== null && (!Number.isFinite(spendNum) || spendNum < 0) ? 'Enter an amount, or leave it blank.' : undefined,
  }
  const invalid = Object.values(errors).some(Boolean)

  const set = (d: ReportSettings) => qc.setQueryData(aqk.report(orgId, appId), (old: ReportSettings | undefined) => ({ ...old, ...d }))

  const run = async (key: string, fn: () => Promise<ReportSettings & { sent_to?: number }>, done: (d: ReportSettings & { sent_to?: number }) => string) => {
    setBusy(key)
    try {
      const d = await fn()
      set(d)
      toast.success(done(d))
      return d
    } catch (e) {
      toast.error(errorMessage(e))
      return null
    } finally {
      setBusy(null)
    }
  }

  const save = async () => {
    setTried(true)
    if (invalid) return false
    const d = await run(
      'save',
      () =>
        agencyApi.updateReport(orgId, appId, {
          enabled,
          frequency,
          recipient_user_ids: recipients,
          extra_emails: emails,
          sections,
          ad_spend: spendNum !== null && Number.isFinite(spendNum) ? Math.round(spendNum * 100) / 100 : null,
        }),
      (r) => (r.enabled ? `Report saved. Next one goes out ${formatDateTime(r.next_run_at!)}.` : 'Report saved. Scheduled sending is off.'),
    )
    if (d) void qc.invalidateQueries({ queryKey: aqk.report(orgId, appId) })
    return !!d
  }

  const sendNow = async () => {
    if (!(await save())) return
    await run('send', () => agencyApi.sendReport(orgId, appId), (r) => `Report sent to ${r.sent_to} ${r.sent_to === 1 ? 'person' : 'people'}`)
  }

  const copy = async (url: string) => {
    await navigator.clipboard.writeText(url)
    toast.success('Link copied')
  }

  const toggle = <T,>(list: T[], v: T, on: boolean) => (on ? [...list, v] : list.filter((x) => x !== v))
  const clients = s.people.filter((p) => p.client)
  const team = s.people.filter((p) => !p.client)

  return (
    <form
      className="space-y-6"
      onSubmit={(e) => {
        e.preventDefault()
        void save()
      }}
    >
      <Switch
        id="report-enabled"
        checked={enabled}
        onChange={setEnabled}
        label="Send this report on a schedule"
        hint={frequency === 'weekly' ? 'Every Monday at 9:00 in the workspace\'s time zone, for the week before.' : 'On the 1st of each month at 9:00 in the workspace\'s time zone, for the month before.'}
      />

      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="How often" htmlFor="report-frequency">
          <Select id="report-frequency" value={frequency} onChange={(e) => setFrequency(e.target.value as 'weekly' | 'monthly')}>
            <option value="weekly">Weekly</option>
            <option value="monthly">Monthly</option>
          </Select>
        </Field>
        <Field label={`Ad spend this period (${s.ad_spend_currency ?? currency})`} htmlFor="report-spend" error={tried ? errors.spend : undefined} hint="Optional. Used to show cost per lead.">
          <Input id="report-spend" inputMode="decimal" placeholder="Not tracked" value={adSpend} onChange={(e) => setAdSpend(e.target.value)} />
        </Field>
      </div>

      <fieldset className="space-y-2">
        <legend className="mb-1 text-sm font-medium">Who gets it</legend>
        {s.people.length === 0 && <p className="text-sm text-muted-foreground">Nobody has a login to this workspace yet. Add email addresses below.</p>}
        {[...clients, ...team].map((p) => (
          <label key={p.id} className="flex items-center gap-2.5 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-primary"
              checked={recipients.includes(p.id)}
              onChange={(e) => setRecipients(toggle(recipients, p.id, e.target.checked))}
            />
            <span>
              {p.name} <span className="text-muted-foreground">({p.email})</span>
            </span>
            {p.client && <Badge variant="secondary">Client</Badge>}
          </label>
        ))}
        {tried && errors.recipients && <p className="text-xs text-danger-strong">{errors.recipients}</p>}
      </fieldset>

      <Field label="Also send to (optional)" htmlFor="report-extra" error={tried ? errors.extra : undefined} hint="One address per line, up to 10. For people without a login.">
        <Textarea id="report-extra" rows={2} placeholder="owner@client.com" value={extra} onChange={(e) => setExtra(e.target.value)} />
      </Field>

      <fieldset>
        <legend className="mb-2 text-sm font-medium">What's in it</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {s.all_sections.map((sec) => (
            <label key={sec.key} className="flex items-center gap-2.5 text-sm">
              <input
                type="checkbox"
                className="size-4 accent-primary"
                checked={sections.includes(sec.key)}
                onChange={(e) => setSections(toggle(sections, sec.key, e.target.checked))}
              />
              {sec.label}
            </label>
          ))}
        </div>
        {tried && errors.sections && <p className="mt-1 text-xs text-danger-strong">{errors.sections}</p>}
      </fieldset>

      <div className="rounded-lg border p-4">
        <div className="text-sm font-medium">Share link</div>
        <p className="mt-0.5 text-xs text-muted-foreground">
          Anyone with the link can see this report without logging in. Links last 90 days; a new link stops the old one. Each report email carries a working link.
        </p>
        {s.share_url ? (
          <div className="mt-3 space-y-2">
            <div className="flex gap-2">
              <Input readOnly value={s.share_url} aria-label="Share link" onFocus={(e) => e.target.select()} />
              <Button type="button" variant="outline" size="icon" onClick={() => void copy(s.share_url!)} aria-label="Copy link" title="Copy link">
                <Copy />
              </Button>
              <Button asChild variant="outline" size="icon" aria-label="Open report" title="Open report">
                <a href={s.share_url} target="_blank" rel="noreferrer">
                  <ExternalLink />
                </a>
              </Button>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <span>Works until {formatDate(s.share_expires_at!)}.</span>
              <Button type="button" variant="ghost" size="sm" loading={busy === 'share'} onClick={() => void run('share', () => agencyApi.shareReport(orgId, appId), () => 'New link made; the old one no longer works')}>
                <RefreshCw /> New link
              </Button>
              <Button type="button" variant="ghost" size="sm" loading={busy === 'unshare'} onClick={() => void run('unshare', () => agencyApi.unshareReport(orgId, appId), () => 'Link turned off')}>
                <Link2Off /> Turn off
              </Button>
            </div>
          </div>
        ) : (
          <Button type="button" variant="outline" size="sm" className="mt-3" loading={busy === 'share'} onClick={() => void run('share', () => agencyApi.shareReport(orgId, appId), () => 'Share link made')}>
            Make a share link
          </Button>
        )}
      </div>

      {s.preview && (
        <div className="space-y-2">
          <div className="text-sm font-medium">
            Preview: {periodLabel(s.preview)}
            <span className="ml-2 font-normal text-muted-foreground">(saved sections and ad spend)</span>
          </div>
          <ReportView data={s.preview} />
        </div>
      )}

      <DialogFooter className="items-center gap-2 sm:justify-between">
        <span className="text-xs text-muted-foreground">
          {s.last_sent_at ? `Last sent ${formatDateTime(s.last_sent_at)}` : 'Not sent yet'}
          {s.next_run_at && ` · next ${formatDateTime(s.next_run_at)}`}
        </span>
        <div className="flex gap-2">
          <Button type="button" variant="outline" onClick={onClose}>
            Close
          </Button>
          <Button type="button" variant="outline" loading={busy === 'send'} disabled={!!busy} onClick={() => void sendNow()}>
            <Send /> Save and send now
          </Button>
          <Button type="submit" loading={busy === 'save'} disabled={!!busy}>
            Save
          </Button>
        </div>
      </DialogFooter>
    </form>
  )
}
