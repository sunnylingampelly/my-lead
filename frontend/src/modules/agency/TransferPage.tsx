import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AuthLayout } from '@/layouts/AuthLayout'
import { agencyApi } from '@/api/agency'
import { errorMessage } from '@/api/client'
import { qk } from '@/api/queries'
import { Button } from '@/components/ui/button'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { useAuth } from '@/hooks/useAuth'
import { formatDate } from '@/lib/utils'

/** /transfer/:token: a client takes over the workspace their agency handed them, or an agency accepts a business's
 * workspace as a client. Signed in with the address the link went to. */
export function TransferPage() {
  const { token = '' } = useParams()
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['transfer', token], queryFn: () => agencyApi.transfer(token), retry: false })
  const t = q.data
  const [target, setTarget] = useState('')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const choice = target || (t?.can_create_organization ? 'new' : (t?.targets[0]?.id ?? ''))

  const accept = async () => {
    setBusy(true)
    try {
      const r = await agencyApi.acceptTransfer(token, choice === 'new' ? { new_organization_name: name.trim() || undefined } : { organization_id: choice })
      await qc.invalidateQueries({ queryKey: qk.orgs })
      await qc.invalidateQueries({ queryKey: ['apps'] })
      if (t?.direction === 'out') {
        // Their own organization now: the next step is choosing its plan (Starter until they do).
        toast.success('Done. The workspace is yours. Choose a plan for your organization.')
        navigate(`/orgs/${r.organization_id}/billing#plan`, { replace: true })
      } else {
        toast.success('Done. The workspace is one of your clients now.')
        navigate(`/apps/${r.application_id}`, { replace: true })
      }
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const out = t?.direction === 'out'
  return (
    <AuthLayout
      title={out ? 'Take over your workspace' : t ? 'Run a workspace for a client' : 'Workspace transfer'}
      subtitle={t ? `${t.from_organization_name} · ${t.application_name}` : undefined}
    >
      {q.isLoading && <div className="size-6 animate-spin rounded-full border-2 border-primary border-t-transparent" />}
      {q.isError && (
        <div className="space-y-4">
          <p className="text-sm text-destructive">{errorMessage(q.error)}</p>
          <p className="text-sm text-muted-foreground">Signed in as {user?.email}.</p>
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => void logout()}>
              Use another account
            </Button>
            <Button asChild variant="ghost">
              <Link to="/workspace">Go to my workspace</Link>
            </Button>
          </div>
        </div>
      )}
      {t && (
        <form
          className="space-y-5"
          onSubmit={(e) => {
            e.preventDefault()
            void accept()
          }}
        >
          <p className="text-sm text-muted-foreground">
            {out
              ? `${t.from_organization_name} is handing ${t.application_name} over to you. Everything in it moves into your own account, and ${t.from_organization_name} no longer has access.`
              : `${t.from_organization_name} invites your agency to run ${t.application_name}. It becomes one of your clients, they keep a client login, and its usage is paid from your agency's wallet.`}
          </p>
          <ul className="grid grid-cols-2 gap-2 text-sm">
            {(
              [
                ['Contacts', t.counts.contacts],
                ['Deals', t.counts.deals],
                ['Forms', t.counts.forms],
                ['Conversations', t.counts.conversations],
              ] as const
            ).map(([label, n]) => (
              <li key={label} className="rounded-lg border px-3 py-2">
                <span className="block text-lg font-semibold">{n.toLocaleString()}</span>
                <span className="text-muted-foreground">{label}</span>
              </li>
            ))}
          </ul>
          {t.targets.length === 0 && !t.can_create_organization ? (
            <p className="text-sm text-destructive">
              You need to be an owner or admin of an organization on the Agency plan to accept this. Start the Agency plan from Billing, then open this link again.
            </p>
          ) : (
            <>
              <Field label={out ? 'Move it into' : 'Add it to'} htmlFor="transfer-target">
                <Select id="transfer-target" value={choice} onChange={(e) => setTarget(e.target.value)}>
                  {t.can_create_organization && <option value="new">A new organization of my own</option>}
                  {t.targets.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.name}
                    </option>
                  ))}
                </Select>
              </Field>
              {choice === 'new' && (
                <Field label="Organization name" htmlFor="transfer-name" hint="Your business's name. You can change it later.">
                  <Input id="transfer-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder={t.application_name ?? ''} />
                </Field>
              )}
              {out && (
                <p className="text-xs text-muted-foreground">
                  Next you choose a plan for your organization (it stays on Starter, with no monthly fee, until you do) and add credit to its own wallet.
                </p>
              )}
              <Button type="submit" className="w-full" loading={busy}>
                {out ? 'Take over the workspace' : 'Accept as a client'}
              </Button>
              <p className="text-center text-xs text-muted-foreground">This link works until {formatDate(t.expires_at)}.</p>
            </>
          )}
        </form>
      )}
    </AuthLayout>
  )
}
