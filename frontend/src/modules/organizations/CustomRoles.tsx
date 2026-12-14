/** Custom roles (Pro): the organization's own roles, built from the application permissions it wants to give. */
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Plus, Sparkles } from 'lucide-react'
import { errorMessage, http } from '@/api/client'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Switch } from '@/modules/forms/ui'

export interface CustomRole {
  id: string
  name: string
  description: string | null
  permissions: string[]
  own_records: boolean
  members: number
}

interface CustomRolesResponse {
  items: CustomRole[]
  catalog: { group: string; permissions: { key: string; label: string; description?: string; covers?: string[] }[] }[]
  available: boolean
}

// Editing or sending something includes seeing it (the server applies the same rule).
const IMPLIES: Record<string, string> = {
  'audience.write': 'audience.read',
  'audience.export': 'audience.read',
  'crm.write': 'crm.read',
  'crm.manage': 'crm.read',
  'campaigns.write': 'campaigns.read',
  'campaigns.launch': 'campaigns.read',
  'forms.write': 'forms.read',
  'chat.write': 'chat.read',
  'chat.reply': 'chat.read',
  'automation.write': 'automation.read',
  'settings.write': 'settings.read',
}

const data = <T,>(p: Promise<{ data: T }>) => p.then((r) => r.data)
const api = (orgId: string) => {
  const b = `/organizations/${orgId}/custom-roles`
  return {
    list: () => data(http.get<CustomRolesResponse>(b)),
    create: (body: Omit<CustomRole, 'id' | 'members'>) => data(http.post<CustomRole>(b, body)),
    update: (id: string, body: Partial<Omit<CustomRole, 'id' | 'members'>>) => data(http.patch<CustomRole>(`${b}/${id}`, body)),
    remove: (id: string) => data(http.delete(`${b}/${id}`)),
  }
}

export const customRolesKey = (orgId: string) => ['orgs', orgId, 'custom-roles'] as const
export const useCustomRoles = (orgId: string | undefined, enabled = true) =>
  useQuery({ queryKey: customRolesKey(orgId ?? ''), queryFn: () => api(orgId!).list(), enabled: !!orgId && enabled })

export function CustomRolesCard({ orgId, canManage }: { orgId: string; canManage: boolean }) {
  const q = useCustomRoles(orgId)
  const qc = useQueryClient()
  const [editing, setEditing] = useState<CustomRole | 'new' | null>(null)
  const [deleting, setDeleting] = useState<CustomRole | null>(null)
  const [busy, setBusy] = useState(false)
  if (!q.data) return null
  const { items, available } = q.data
  return (
    <Card data-testid="custom-roles">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Custom roles
          {!available && (
            <Badge>
              <Sparkles className="size-3" /> Pro
            </Badge>
          )}
        </CardTitle>
        <CardDescription>
          Make roles with exactly the permissions you want, for example a telecaller lead who works deals and forms but can&apos;t run campaigns. Give them to people
          below.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {items.length > 0 && (
          <ul className="divide-y rounded-md border">
            {items.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-3 px-3 py-2.5 text-sm">
                <div className="min-w-0 flex-1">
                  <div className="font-medium">
                    {r.name} {r.own_records && <Badge variant="secondary">Own records only</Badge>}
                  </div>
                  <div className="text-xs text-muted-foreground">
                    {r.permissions.length} permissions · {r.members} {r.members === 1 ? 'person' : 'people'}
                  </div>
                </div>
                {canManage && (
                  <>
                    <Button size="sm" variant="outline" onClick={() => setEditing(r)} disabled={!available}>
                      Edit
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setDeleting(r)}>
                      Delete
                    </Button>
                  </>
                )}
              </li>
            ))}
          </ul>
        )}
        {canManage && (
          <div>
            <Button size="sm" onClick={() => setEditing('new')} disabled={!available} data-testid="custom-role-new">
              <Plus /> New role
            </Button>
            {!available && <span className="ml-2 text-xs text-muted-foreground">Custom roles are part of Pro.</span>}
          </div>
        )}
      </CardContent>
      {editing && <RoleDialog orgId={orgId} role={editing === 'new' ? null : editing} catalog={q.data.catalog} onClose={() => setEditing(null)} />}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete ${deleting?.name}?`}
        description={deleting?.members ? `${deleting.members} people have this role. They go back to ${deleting.own_records ? 'Sales rep' : 'Viewer'}.` : 'Nobody has this role.'}
        confirmLabel="Delete"
        destructive
        loading={busy}
        onConfirm={async () => {
          if (!deleting) return
          setBusy(true)
          try {
            await api(orgId).remove(deleting.id)
            await qc.invalidateQueries({ queryKey: ['orgs', orgId] })
            toast.success('Role deleted')
            setDeleting(null)
          } catch (e) {
            toast.error(errorMessage(e))
          } finally {
            setBusy(false)
          }
        }}
      />
    </Card>
  )
}

function RoleDialog({ orgId, role, catalog, onClose }: { orgId: string; role: CustomRole | null; catalog: CustomRolesResponse['catalog']; onClose: () => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState(role?.name ?? '')
  const [description, setDescription] = useState(role?.description ?? '')
  const [perms, setPerms] = useState<string[]>(role?.permissions ?? ['crm.read'])
  const [ownRecords, setOwnRecords] = useState(role?.own_records ?? false)
  const [busy, setBusy] = useState(false)
  const toggle = (k: string, on: boolean) =>
    setPerms((p) => {
      if (on) return [...new Set([...p, k, ...(IMPLIES[k] ? [IMPLIES[k]] : [])])]
      // Unticking "view" also unticks what depends on it.
      return p.filter((x) => x !== k && IMPLIES[x] !== k)
    })
  const modules = [...new Set(catalog.flatMap((g) => g.permissions.filter((p) => perms.includes(p.key)).flatMap((p) => p.covers ?? [])))]
  const save = async () => {
    setBusy(true)
    try {
      const body = { name: name.trim(), description: description.trim() || null, permissions: perms, own_records: ownRecords }
      if (role) await api(orgId).update(role.id, body)
      else await api(orgId).create(body)
      await qc.invalidateQueries({ queryKey: ['orgs', orgId] })
      toast.success(role ? 'Role saved' : 'Role created')
      onClose()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{role ? `Edit ${role.name}` : 'New role'}</DialogTitle>
          <DialogDescription>People with this role can open the applications you give them access to and do only what is ticked.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" htmlFor="cr-name">
              <Input id="cr-name" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} placeholder="Telecaller lead" />
            </Field>
            <Field label="Description" htmlFor="cr-desc" hint="Optional.">
              <Input id="cr-desc" value={description} maxLength={300} onChange={(e) => setDescription(e.target.value)} />
            </Field>
          </div>
          <Switch
            id="cr-own"
            checked={ownRecords}
            onChange={setOwnRecords}
            label="Only their own records"
            hint="Like sales reps: they see only the contacts and deals they own and the tasks and conversations (chat, WhatsApp, Messenger, Instagram) assigned to them."
          />
          <div className="grid gap-4 sm:grid-cols-2">
            {catalog.map((g) => (
              <fieldset key={g.group} className="space-y-1.5">
                <legend className="text-sm font-medium">{g.group}</legend>
                {g.permissions.map((p) => (
                  <label key={p.key} className="flex items-start gap-2 text-sm" title={p.description}>
                    <input type="checkbox" className="mt-0.5 size-4 shrink-0 accent-primary" checked={perms.includes(p.key)} onChange={(e) => toggle(p.key, e.target.checked)} />
                    <span>
                      {p.label}
                      {!!p.covers?.length && <span className="block text-xs text-muted-foreground">{p.covers.join(' · ')}</span>}
                    </span>
                  </label>
                ))}
              </fieldset>
            ))}
          </div>
          <div className="rounded-md border bg-muted/40 p-3 text-sm" data-testid="custom-role-modules">
            <div className="font-medium">What this role can open</div>
            {modules.length ? (
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {modules.map((m) => (
                  <Badge key={m} variant="secondary">
                    {m}
                  </Badge>
                ))}
              </div>
            ) : (
              <p className="mt-1 text-xs text-muted-foreground">Tick at least one permission.</p>
            )}
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => void save()} loading={busy} disabled={!name.trim() || !perms.length} data-testid="custom-role-save">
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
