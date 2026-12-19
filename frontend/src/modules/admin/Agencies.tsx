import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Ban, Building2, Globe2, RotateCw } from 'lucide-react'
import { adminApi, type AdminAgencyDomain, useAdminAgencies } from '@/api/admin'
import { errorMessage } from '@/api/client'
import { StatCard } from '@/components/audience'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { useUser } from '@/hooks/useAuth'
import { formatMoney } from '@/lib/money'
import { formatDate } from '@/lib/utils'

const DOMAIN_TONE = { active: 'success', pending: 'secondary', failed: 'warning', suspended: 'destructive' } as const

/** Super admin: every agency with its clients, spend and custom domains; suspend a domain used for abuse. */
export function Agencies() {
  const q = useAdminAgencies()
  const user = useUser()
  const qc = useQueryClient()
  const [acting, setActing] = useState<{ d: AdminAgencyDomain; suspend: boolean } | null>(null)
  const d = q.data
  if (q.isLoading) return <LoadingRows rows={5} />
  if (q.isError || !d) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard label="Agencies" value={d.totals.agencies} icon={Building2} />
        <StatCard label="Client workspaces" value={d.totals.clients} icon={Building2} />
        <StatCard label="Live custom domains" value={d.totals.domains_active} icon={Globe2} />
      </div>
      <Card>
        {d.agencies.length === 0 ? (
          <EmptyState icon={Building2} title="No agencies yet" description="Organizations on the Agency plan show up here." />
        ) : (
          <Table>
            <THead>
              <TR>
                <TH>Agency</TH>
                <TH className="text-right">Clients</TH>
                <TH className="text-right">Client logins</TH>
                <TH className="text-right">Spend this month</TH>
                <TH className="text-right">Wallet</TH>
                <TH>Domains</TH>
              </TR>
            </THead>
            <TBody>
              {d.agencies.map((a) => (
                <TR key={a.id}>
                  <TD>
                    <div className="font-medium">{a.name}</div>
                    <div className="text-xs text-muted-foreground">
                      {a.owner_email}
                      {a.brand_name && a.brand_name !== a.name ? ` · brand "${a.brand_name}"` : ''}
                    </div>
                    <div className="mt-1 flex flex-wrap gap-1">
                      {a.status !== 'active' && <Badge variant="destructive">{a.status}</Badge>}
                      <Badge variant={a.subscription_status === 'active' ? 'secondary' : 'warning'}>
                        {a.client_slots ?? '?'} slots · {a.subscription_status}
                        {a.current_period_end ? ` · renews ${formatDate(a.current_period_end)}` : ''}
                      </Badge>
                    </div>
                  </TD>
                  <TD className="text-right tabular-nums">{a.clients}</TD>
                  <TD className="text-right tabular-nums">{a.client_logins}</TD>
                  <TD className="text-right tabular-nums">{a.currency ? formatMoney(a.spend_month, a.currency) : '—'}</TD>
                  <TD className="text-right tabular-nums">{a.currency && a.balance !== null ? formatMoney(a.balance, a.currency) : '—'}</TD>
                  <TD>
                    {a.domains.length === 0 ? (
                      <span className="text-sm text-muted-foreground">None</span>
                    ) : (
                      <ul className="space-y-1.5">
                        {a.domains.map((dm) => (
                          <li key={dm.id} className="flex flex-wrap items-center gap-2 text-sm">
                            <span className="font-mono text-xs">{dm.domain}</span>
                            <Badge variant={DOMAIN_TONE[dm.status]}>{dm.status}</Badge>
                            {user.platform_role === 'super_admin' &&
                              (dm.status === 'suspended' ? (
                                <Button variant="ghost" size="sm" onClick={() => setActing({ d: dm, suspend: false })}>
                                  <RotateCw /> Restore
                                </Button>
                              ) : (
                                <Button variant="ghost" size="sm" className="text-destructive" onClick={() => setActing({ d: dm, suspend: true })}>
                                  <Ban /> Suspend
                                </Button>
                              ))}
                            {dm.error && <span className="w-full text-xs text-muted-foreground">{dm.error}</span>}
                          </li>
                        ))}
                      </ul>
                    )}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </Card>
      {acting && (
        <DomainDialog
          domain={acting.d}
          suspend={acting.suspend}
          onClose={() => setActing(null)}
          onDone={() => void qc.invalidateQueries({ queryKey: ['admin', 'agencies'] })}
        />
      )}
    </div>
  )
}

function DomainDialog({ domain, suspend, onClose, onDone }: { domain: AdminAgencyDomain; suspend: boolean; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    setBusy(true)
    try {
      await adminApi.setAgencyDomain(domain.id, suspend ? 'suspend' : 'restore', reason.trim())
      toast.success(suspend ? `${domain.domain} suspended` : `${domain.domain} restored. It serves again once its DNS checks pass.`)
      onDone()
      onClose()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            {suspend ? 'Suspend' : 'Restore'} {domain.domain}?
          </DialogTitle>
          <DialogDescription>
            {suspend
              ? 'The address stops serving the agency at once and its certificate is not renewed. The agency sees the reason and cannot remove or re-add the domain.'
              : 'The domain goes back to checking: it serves again once its DNS records still point at us.'}
          </DialogDescription>
        </DialogHeader>
        <Field label="Reason (shown to the agency and recorded in the audit log)" htmlFor="domain-reason">
          <Input id="domain-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={200} />
        </Field>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button variant={suspend ? 'destructive' : 'default'} loading={busy} disabled={reason.trim().length < 3} onClick={() => void submit()}>
            {suspend ? 'Suspend domain' : 'Restore domain'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
