import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { CheckCircle2, KeyRound, Lock, ShieldAlert, Trash2, XCircle } from 'lucide-react'
import { adminApi, type PlatformKey, useAdminKeys } from '@/api/admin'
import { errorMessage } from '@/api/client'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { formatDateTime } from '@/lib/utils'

const SOURCE = {
  dashboard: { label: 'Set here', variant: 'success' },
  env: { label: 'From server', variant: 'secondary' },
  unset: { label: 'Not set', variant: 'outline' },
} as const

/** Super admin: platform keys set from the console. Values are write-only: the browser never receives one. */
export function PlatformKeys() {
  const q = useAdminKeys()
  const [editing, setEditing] = useState<{ key: PlatformKey; remove: boolean } | null>(null)
  const d = q.data
  if (q.isLoading) return <LoadingRows rows={8} />
  if (q.isError || !d) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />
  const blocked = d.mfa_required && !d.mfa_enabled
  const groups = [...new Set(d.items.map((k) => k.group))]
  return (
    <div className="space-y-6" data-testid="platform-keys">
      {blocked && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-warning-border bg-warning-soft px-4 py-3 text-sm text-warning-strong">
          <ShieldAlert className="size-4" /> Changing platform keys needs two-factor authentication on your account.
          <Link to="/account?setup=1" className="font-medium underline underline-offset-2">Turn it on</Link>
        </div>
      )}
      <Card>
        <CardContent className="flex gap-3 pt-6 text-sm text-muted-foreground">
          <Lock className="mt-0.5 size-4 shrink-0" />
          <p>
            A key set here replaces the server's value from <span className="font-mono text-xs">.env.production</span>;
            removing it goes back to the server's value. Changes are live everywhere within a minute. Values are encrypted,
            never shown again (only their last characters), need your password{d.mfa_enabled ? ' and an authenticator code' : ''},
            are recorded in the audit log and emailed to the alert recipients.
          </p>
        </CardContent>
      </Card>
      {groups.map((g) => (
        <Card key={g}>
          <CardHeader>
            <CardTitle>{g}</CardTitle>
          </CardHeader>
          <Table>
            <THead>
              <TR>
                <TH>Key</TH>
                <TH>In use</TH>
                <TH>Value</TH>
                <TH>Changed</TH>
                <TH className="text-right">Actions</TH>
              </TR>
            </THead>
            <TBody>
              {d.items.filter((k) => k.group === g).map((k) => (
                <TR key={k.name} data-testid={`key-${k.name}`}>
                  <TD>
                    <div className="font-medium">{k.label}</div>
                    <div className="font-mono text-xs text-muted-foreground">{k.name}</div>
                    {k.help && <div className="mt-0.5 text-xs text-muted-foreground">{k.help}</div>}
                    {k.error && <div className="mt-1 text-xs text-destructive">{k.error}</div>}
                  </TD>
                  <TD><Badge variant={SOURCE[k.source].variant}>{SOURCE[k.source].label}</Badge></TD>
                  <TD className="max-w-48 truncate font-mono text-xs">{k.hint ?? '—'}</TD>
                  <TD className="text-xs text-muted-foreground">
                    {k.updated_at ? <>{formatDateTime(k.updated_at)}{k.updated_by && <div>by {k.updated_by}</div>}</> : '—'}
                  </TD>
                  <TD className="text-right">
                    <div className="flex justify-end gap-1">
                      <Button size="sm" variant="outline" disabled={blocked} onClick={() => setEditing({ key: k, remove: false })}>
                        <KeyRound /> {k.source === 'unset' ? 'Set' : 'Replace'}
                      </Button>
                      {k.testable && k.source !== 'unset' && <TestButton k={k} />}
                      {k.source === 'dashboard' && (
                        <Button size="sm" variant="ghost" className="text-destructive" disabled={blocked}
                          aria-label={`Remove ${k.label}`} onClick={() => setEditing({ key: k, remove: true })}>
                          <Trash2 />
                        </Button>
                      )}
                    </div>
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </Card>
      ))}
      <Card>
        <CardHeader>
          <CardTitle>Server only</CardTitle>
          <CardDescription>
            These stay in <span className="font-mono text-xs">.env.production</span> on purpose: the server needs them to start,
            sign sessions, decrypt the keys above or reach its database and backups, so a stolen admin session can't change them.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-1.5">
          {d.server_only.map((n) => <Badge key={n} variant="secondary" className="font-mono">{n}</Badge>)}
        </CardContent>
      </Card>
      {editing && (
        <KeyDialog k={editing.key} remove={editing.remove} mfa={d.mfa_enabled} onClose={() => setEditing(null)} />
      )}
    </div>
  )
}

function TestButton({ k }: { k: PlatformKey }) {
  const [busy, setBusy] = useState(false)
  return (
    <Button size="sm" variant="ghost" disabled={busy} onClick={async () => {
      setBusy(true)
      try {
        const r = await adminApi.testKey(k.name)
        if (r.ok) toast.success(r.message)
        else toast.error(r.message)
      } catch (e) {
        toast.error(errorMessage(e))
      } finally {
        setBusy(false)
      }
    }}>
      Test
    </Button>
  )
}

function KeyDialog({ k, remove, mfa, onClose }: { k: PlatformKey; remove: boolean; mfa: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const [value, setValue] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [check, setCheck] = useState<{ ok: boolean; message: string } | null>(null)
  const ready = password && (!mfa || code.trim().length >= 6) && (remove || value.trim())
  const auth = { password, code: mfa ? code.trim() : undefined }
  const submit = async () => {
    setBusy(true)
    try {
      if (remove) {
        await adminApi.removeKey(k.name, auth)
        toast.success(k.env_set ? `${k.label} removed: the server's value is used again` : `${k.label} removed`)
      } else {
        await adminApi.setKey(k.name, { ...auth, value: value.trim() })
        toast.success(`${k.label} saved. It's live everywhere within a minute.`)
      }
      // Drop the typed values before closing.
      setValue('')
      setPassword('')
      setCode('')
      void qc.invalidateQueries({ queryKey: ['admin', 'keys'] })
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
          <DialogTitle>{remove ? `Remove ${k.label}?` : `${k.source === 'unset' ? 'Set' : 'Replace'} ${k.label}`}</DialogTitle>
          <DialogDescription>
            {remove
              ? k.env_set
                ? "Lead Orbit goes back to the server's value from .env.production."
                : 'The server has no value for it, so features that need it stop working.'
              : 'Paste the new value. It is encrypted when saved and never shown again. The old value stops being used within a minute.'}
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          autoComplete="off"
          onSubmit={(e) => {
            e.preventDefault()
            if (ready && !busy) void submit()
          }}
        >
          {!remove && (
            <Field label={k.label} htmlFor="key-value" hint={<span className="font-mono">{k.name}</span>}>
              <div className="flex gap-2">
                <Input id="key-value" type="password" autoComplete="new-password" spellCheck={false} autoFocus
                  value={value} onChange={(e) => { setValue(e.target.value); setCheck(null) }} />
                {k.testable && (
                  <Button type="button" variant="outline" disabled={!value.trim() || busy} onClick={async () => {
                    try {
                      setCheck(await adminApi.testKey(k.name, value.trim()))
                    } catch (e) {
                      setCheck({ ok: false, message: errorMessage(e) })
                    }
                  }}>
                    Test
                  </Button>
                )}
              </div>
              {check && (
                <p className={`mt-1.5 flex items-center gap-1.5 text-xs ${check.ok ? 'text-success-strong' : 'text-destructive'}`}>
                  {check.ok ? <CheckCircle2 className="size-3.5" /> : <XCircle className="size-3.5" />} {check.message}
                </p>
              )}
            </Field>
          )}
          <Field label="Your password" htmlFor="key-password">
            <Input id="key-password" type="password" autoComplete="current-password" value={password}
              autoFocus={remove} onChange={(e) => setPassword(e.target.value)} />
          </Field>
          {mfa && (
            <Field label="Authenticator code" htmlFor="key-code">
              <Input id="key-code" inputMode="numeric" autoComplete="one-time-code" maxLength={8} value={code}
                onChange={(e) => setCode(e.target.value.replace(/\s/g, ''))} />
            </Field>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" variant={remove ? 'destructive' : 'default'} disabled={!ready || busy}>
              {remove ? 'Remove key' : 'Save key'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
