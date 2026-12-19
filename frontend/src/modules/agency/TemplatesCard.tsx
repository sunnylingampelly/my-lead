/** Client templates (services/agency/templates.py): a workspace's setup saved once and applied to new or existing
 * clients. Only setup is copied, never contacts, conversations, secrets or connected accounts. */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { CheckCircle2, CircleDashed, LayoutTemplate, Pencil, Trash2, Wand2 } from 'lucide-react'
import { agencyApi, aqk, type AppTemplate, type ClientRow, type SetupResult, useTemplates } from '@/api/agency'
import { errorMessage } from '@/api/client'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { formatDate } from '@/lib/utils'

const summaryText = (s: Record<string, number>) =>
  Object.entries(s)
    .map(([k, n]) => `${n} ${k.toLowerCase()}`)
    .join(' · ') || 'Nothing to copy'

export function TemplatesCard({ orgId, canManage, workspaces }: { orgId: string; canManage: boolean; workspaces: ClientRow[] }) {
  const q = useTemplates(orgId)
  const qc = useQueryClient()
  const [editing, setEditing] = useState<AppTemplate | null>(null)
  const [applying, setApplying] = useState<AppTemplate | null>(null)

  const remove = async (t: AppTemplate) => {
    if (!window.confirm(`Delete the template "${t.name}"? Workspaces already set up from it keep their setup.`)) return
    try {
      await agencyApi.deleteTemplate(orgId, t.id)
      await qc.invalidateQueries({ queryKey: aqk.templates(orgId) })
      toast.success('Template deleted')
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }

  const list = q.data?.templates ?? []
  return (
    <Card>
      <CardHeader>
        <CardTitle>Client templates</CardTitle>
        <CardDescription>
          Save a client's setup (pipeline, fields, forms, emails, workflows, chatbot, booking pages, AI agents) and use it for the next client. Contacts, conversations and
          connected accounts are never copied.
        </CardDescription>
      </CardHeader>
      {q.isLoading ? (
        <LoadingRows rows={2} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : list.length === 0 ? (
        <EmptyState
          icon={LayoutTemplate}
          title="No templates yet"
          description="Set up one client the way you like it, then choose Save as template from its row above."
        />
      ) : (
        <ul className="divide-y border-t">
          {list.map((t) => (
            <li key={t.id} className="flex flex-col gap-2 px-6 py-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <div className="font-medium">{t.name}</div>
                {t.description && <div className="text-sm text-muted-foreground">{t.description}</div>}
                <div className="text-xs text-muted-foreground">
                  {summaryText(t.summary)} · saved {formatDate(t.created_at)}
                </div>
              </div>
              {canManage && (
                <div className="flex shrink-0 items-center gap-1">
                  <Button variant="outline" size="sm" onClick={() => setApplying(t)} disabled={workspaces.length === 0}>
                    <Wand2 /> Apply
                  </Button>
                  <Button variant="ghost" size="icon" onClick={() => setEditing(t)} aria-label={`Rename ${t.name}`} title="Rename">
                    <Pencil />
                  </Button>
                  <Button variant="ghost" size="icon" onClick={() => void remove(t)} aria-label={`Delete ${t.name}`} title="Delete">
                    <Trash2 />
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <RenameTemplateDialog orgId={orgId} template={editing} onClose={() => setEditing(null)} />
      <ApplyTemplateDialog orgId={orgId} template={applying} workspaces={workspaces} onClose={() => setApplying(null)} />
    </Card>
  )
}

export function SaveTemplateDialog({ orgId, source, onClose }: { orgId: string; source: ClientRow | null; onClose: () => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [busy, setBusy] = useState(false)

  const close = () => {
    setName('')
    setDescription('')
    onClose()
  }

  const save = async () => {
    if (!source || name.trim().length < 2) return
    setBusy(true)
    try {
      const t = await agencyApi.saveTemplate(orgId, { application_id: source.id, name: name.trim(), description: description.trim() || null })
      await qc.invalidateQueries({ queryKey: aqk.templates(orgId) })
      toast.success(`Saved "${t.name}": ${summaryText(t.summary)}`)
      close()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={!!source} onOpenChange={(o) => !o && close()}>
      <DialogContent className="sm:max-w-md">
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault()
            void save()
          }}
        >
          <DialogHeader>
            <DialogTitle>Save {source?.name} as a template</DialogTitle>
            <DialogDescription>
              Copies the setup only. Contacts, deals, conversations, UPI IDs, phone numbers, sending domains and connected accounts stay with {source?.name}.
            </DialogDescription>
          </DialogHeader>
          <Field label="Template name" htmlFor="tpl-name">
            <Input id="tpl-name" autoFocus placeholder="e.g. Dental clinic starter" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
          </Field>
          <Field label="Description (optional)" htmlFor="tpl-desc">
            <Textarea id="tpl-desc" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={500} />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={close}>
              Cancel
            </Button>
            <Button type="submit" loading={busy} disabled={name.trim().length < 2}>
              Save template
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function RenameTemplateDialog({ orgId, template, onClose }: { orgId: string; template: AppTemplate | null; onClose: () => void }) {
  return (
    <Dialog open={!!template} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-md">{template && <RenameForm key={template.id} orgId={orgId} t={template} onClose={onClose} />}</DialogContent>
    </Dialog>
  )
}

function RenameForm({ orgId, t, onClose }: { orgId: string; t: AppTemplate; onClose: () => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState(t.name)
  const [description, setDescription] = useState(t.description ?? '')
  const [busy, setBusy] = useState(false)
  const save = async () => {
    if (name.trim().length < 2) return
    setBusy(true)
    try {
      await agencyApi.renameTemplate(orgId, t.id, { name: name.trim(), description: description.trim() || null })
      await qc.invalidateQueries({ queryKey: aqk.templates(orgId) })
      onClose()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault()
        void save()
      }}
    >
      <DialogHeader>
        <DialogTitle>Rename template</DialogTitle>
      </DialogHeader>
      <Field label="Name" htmlFor="tpl-rename">
        <Input id="tpl-rename" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
      </Field>
      <Field label="Description" htmlFor="tpl-redesc">
        <Textarea id="tpl-redesc" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={500} />
      </Field>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" loading={busy} disabled={name.trim().length < 2}>
          Save
        </Button>
      </DialogFooter>
    </form>
  )
}

function ApplyTemplateDialog({ orgId, template, workspaces, onClose }: { orgId: string; template: AppTemplate | null; workspaces: ClientRow[]; onClose: () => void }) {
  const [target, setTarget] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<SetupResult | null>(null)
  const close = () => {
    setTarget('')
    setResult(null)
    onClose()
  }
  const apply = async () => {
    if (!template || !target) return
    setBusy(true)
    try {
      setResult(await agencyApi.applyTemplate(orgId, template.id, target))
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open={!!template} onOpenChange={(o) => !o && close()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{result ? 'Template applied' : `Apply "${template?.name}"`}</DialogTitle>
          {!result && (
            <DialogDescription>
              Adds the template's items to the workspace. Nothing already there is removed. Workflows are added switched off, so you can check them first.
            </DialogDescription>
          )}
        </DialogHeader>
        {result ? (
          <SetupSummary result={result} onNavigate={close} />
        ) : (
          <Field label="Workspace" htmlFor="tpl-target">
            <Select id="tpl-target" value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">Choose a workspace</option>
              {workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </Select>
          </Field>
        )}
        <DialogFooter>
          {result ? (
            <Button onClick={close}>Done</Button>
          ) : (
            <>
              <Button type="button" variant="outline" onClick={close}>
                Cancel
              </Button>
              <Button onClick={() => void apply()} loading={busy} disabled={!target}>
                Apply
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** What a template or setup pack added, and the checklist of things to connect by hand. */
export function SetupSummary({ result, onNavigate }: { result: SetupResult; onNavigate?: () => void }) {
  const added = Object.entries(result.added)
  return (
    <div className="space-y-4 text-sm">
      {added.length > 0 ? (
        <div>
          <div className="mb-1.5 font-medium">Added</div>
          <div className="flex flex-wrap gap-1.5">
            {added.map(([k, n]) => (
              <Badge key={k} variant="success">
                <CheckCircle2 className="mr-1 size-3" />
                {n} {k.toLowerCase()}
              </Badge>
            ))}
          </div>
        </div>
      ) : (
        <p className="text-muted-foreground">Nothing new to add: the workspace already had all of it.</p>
      )}
      {result.todo.length > 0 && (
        <div>
          <div className="mb-1.5 font-medium">Still to do</div>
          <ul className="space-y-1.5">
            {result.todo.map((t) => (
              <li key={t.link + t.label} className="flex items-start gap-2">
                <CircleDashed className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                <Link to={t.link} className="text-primary hover:underline" onClick={onNavigate}>
                  {t.label}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
