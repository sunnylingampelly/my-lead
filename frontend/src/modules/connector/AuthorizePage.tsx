import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Check, X } from 'lucide-react'
import { AuthLayout } from '@/layouts/AuthLayout'
import { connectorApi } from '@/api/connector'
import { errorMessage } from '@/api/client'
import { Button } from '@/components/ui/button'
import { Field, Select } from '@/components/ui/form-controls'
import { useAuth } from '@/hooks/useAuth'
import { Switch } from '@/modules/forms/ui'

const CAN = ['Search and read contacts, deals, tasks, pipelines, form submissions, bookings and quotes']
const CAN_WRITE = ['Save contacts, add tags and notes', 'Create and complete tasks', 'Create deals and move them between stages']
const NEVER = ['Send email, WhatsApp messages or calls itself', 'Start campaigns or spend your wallet', 'Delete anything']

/** /oauth/authorize: Claude (or another MCP client) asks to connect to Lead Orbit. The person picks a workspace and
 * whether changes are allowed; approving sends the browser back to the client with a one-time code. */
export function AuthorizePage() {
  const [params] = useSearchParams()
  const { user, logout } = useAuth()
  const clientId = params.get('client_id') ?? ''
  const redirectUri = params.get('redirect_uri') ?? ''
  const responseType = params.get('response_type')
  const q = useQuery({
    queryKey: ['oauth-authorize', clientId, redirectUri],
    queryFn: () => connectorApi.authorizeInfo(clientId, redirectUri),
    enabled: !!clientId && !!redirectUri,
    retry: false,
  })
  const info = q.data
  const [appId, setAppId] = useState('')
  const [allowWrite, setAllowWrite] = useState(false)
  const [busy, setBusy] = useState<null | 'approve' | 'deny'>(null)
  const chosen = info?.workspaces.find((w) => w.id === appId) ?? info?.workspaces[0]
  const write = !!chosen?.can_write && allowWrite
  const off = chosen ? !chosen.connectors_enabled : false

  const submit = async (approve: boolean) => {
    setBusy(approve ? 'approve' : 'deny')
    try {
      const r = await connectorApi.authorize({
        client_id: clientId,
        redirect_uri: redirectUri,
        approve,
        application_id: chosen?.id,
        allow_write: write,
        code_challenge: params.get('code_challenge'),
        code_challenge_method: params.get('code_challenge_method'),
        state: params.get('state'),
        resource: params.get('resource'),
      })
      window.location.assign(r.redirect_to)
    } catch (e) {
      toast.error(errorMessage(e))
      setBusy(null)
    }
  }

  const bad = !clientId || !redirectUri || (responseType !== null && responseType !== 'code')
  const name = info?.client.name ?? 'An app'
  return (
    <AuthLayout title={info ? `Connect ${name} to Lead Orbit` : 'Connect an app'} subtitle={user?.email ? `Signed in as ${user.email}` : undefined}>
      {bad && <p className="text-sm text-destructive">This connection link is incomplete. Start again from the app you're connecting.</p>}
      {!bad && q.isLoading && <div className="size-6 animate-spin rounded-full border-2 border-primary border-t-transparent" />}
      {!bad && q.isError && (
        <div className="space-y-4">
          <p className="text-sm text-destructive">{errorMessage(q.error)}</p>
          <Button asChild variant="outline">
            <Link to="/workspace">Go to my workspace</Link>
          </Button>
        </div>
      )}
      {info && info.workspaces.length === 0 && (
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">You don't have a workspace you can connect yet.</p>
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => void logout()}>
              Use another account
            </Button>
            <Button variant="ghost" onClick={() => void submit(false)} loading={busy === 'deny'}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {info && chosen && (
        <form
          className="space-y-5"
          onSubmit={(e) => {
            e.preventDefault()
            void submit(true)
          }}
        >
          <p className="text-sm text-muted-foreground">
            {name} will work in Lead Orbit as you, with your permissions. You'll go back to{' '}
            <span className="font-medium text-foreground">{info.client.redirect_host}</span> after you choose.
          </p>
          <Field label="Workspace" htmlFor="oauth-workspace">
            <Select id="oauth-workspace" value={chosen.id} onChange={(e) => setAppId(e.target.value)}>
              {info.workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name} · {w.organization.name}
                </option>
              ))}
            </Select>
          </Field>
          {off && (
            <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">
              An admin of this workspace has turned off AI connectors, so it can't be connected. Ask them to turn them on in Settings → Integrations, or
              pick another workspace.
            </p>
          )}
          {chosen.can_write ? (
            <Switch
              id="oauth-write"
              checked={allowWrite}
              onChange={setAllowWrite}
              label="Allow changes"
              hint="Off: it can only read. On: it can update your CRM; changes work like yours, so they can start your automations."
            />
          ) : (
            <p className="text-xs text-muted-foreground">Your role in this workspace is read-only, so {name} can only read.</p>
          )}
          <div className="space-y-2 rounded-lg border p-3 text-sm">
            <p className="font-medium">{name} can</p>
            <ul className="space-y-1">
              {[...CAN, ...(write ? CAN_WRITE : [])].map((t) => (
                <li key={t} className="flex gap-2">
                  <Check className="mt-0.5 size-4 shrink-0 text-green-600" /> {t}
                </li>
              ))}
            </ul>
            <p className="pt-1 font-medium">It never</p>
            <ul className="space-y-1">
              {NEVER.map((t) => (
                <li key={t} className="flex gap-2 text-muted-foreground">
                  <X className="mt-0.5 size-4 shrink-0" /> {t}
                </li>
              ))}
            </ul>
          </div>
          <div className="flex gap-2">
            <Button type="button" variant="outline" className="flex-1" onClick={() => void submit(false)} loading={busy === 'deny'} disabled={!!busy}>
              Cancel
            </Button>
            <Button type="submit" className="flex-1" loading={busy === 'approve'} disabled={!!busy || off} data-testid="oauth-approve">
              Connect
            </Button>
          </div>
          <p className="text-center text-xs text-muted-foreground">You can disconnect it any time in Settings → Integrations.</p>
        </form>
      )}
    </AuthLayout>
  )
}
