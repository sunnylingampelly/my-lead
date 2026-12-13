/** Custom fields on deals: inputs for the create dialog and the deal page, and their management in CRM settings. */
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Check, Pencil, Plus, SlidersHorizontal, Trash2 } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { cqk, crmApi, useDealFields } from '@/api/crm'
import { EmptyState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { DatePicker } from '@/components/ui/date-picker'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import type { Attribute } from '@/types/audience'
import { shortDate } from './format'

export type FieldValues = Record<string, unknown>

const TYPE_LABEL: Record<Attribute['data_type'], string> = { text: 'Text', number: 'Number', date: 'Date', boolean: 'Yes / No', select: 'Choice from a list' }

/** How a stored value reads on the page. */
function formatFieldValue(f: Attribute, v: unknown): string {
  if (v === null || v === undefined || v === '') return ''
  if (f.data_type === 'boolean') return v ? 'Yes' : 'No'
  if (f.data_type === 'date' && typeof v === 'string') return shortDate(v)
  if (f.data_type === 'number' && typeof v === 'number') return v.toLocaleString()
  return String(v)
}

/** The value as an input's string (empty when unset). */
function asInput(f: Attribute, v: unknown): string {
  if (v === null || v === undefined) return ''
  if (f.data_type === 'boolean') return v ? 'true' : 'false'
  return String(v)
}

/** The input's string as the value to send (null clears it). The API validates and normalises it. */
function fromInput(f: Attribute, s: string): unknown {
  if (s.trim() === '') return null
  if (f.data_type === 'boolean') return s === 'true'
  if (f.data_type === 'number') return Number.isFinite(Number(s)) ? Number(s) : s
  return s
}

export function FieldInput({ f, id, value, onChange, disabled }: { f: Attribute; id: string; value: unknown; onChange: (v: unknown) => void; disabled?: boolean }) {
  const s = asInput(f, value)
  if (f.data_type === 'boolean' || f.data_type === 'select')
    return (
      <Select id={id} value={s} disabled={disabled} onChange={(e) => onChange(fromInput(f, e.target.value))}>
        <option value="">—</option>
        {f.data_type === 'boolean' ? (
          <>
            <option value="true">Yes</option>
            <option value="false">No</option>
          </>
        ) : (
          f.options.map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))
        )}
      </Select>
    )
  if (f.data_type === 'date') return <DatePicker id={id} value={s} disabled={disabled} placeholder="—" onChange={(v) => onChange(fromInput(f, v))} />
  return (
    <Input
      id={id}
      type={f.data_type === 'number' ? 'number' : 'text'}
      step={f.data_type === 'number' ? 'any' : undefined}
      maxLength={f.data_type === 'text' ? 500 : undefined}
      value={s}
      disabled={disabled}
      onChange={(e) => onChange(fromInput(f, e.target.value))}
    />
  )
}

/** Inputs for every deal field, for the create-deal dialog (two columns on wide screens). */
export function DealFieldInputs({ appId, values, onChange, errors }: { appId: string; values: FieldValues; onChange: (v: FieldValues) => void; errors?: Record<string, string> }) {
  const fields = useDealFields(appId)
  if (!fields.data?.length) return null
  return (
    <>
      {fields.data.map((f) => (
        <Field key={f.id} label={f.label} htmlFor={`deal-cf-${f.key}`} error={errors?.[f.key]}>
          <FieldInput f={f} id={`deal-cf-${f.key}`} value={values[f.key]} onChange={(v) => onChange({ ...values, [f.key]: v })} />
        </Field>
      ))}
    </>
  )
}

/** The deal page's custom fields: read, then edit all at once. `save` gets the deal's full attributes. */
export function DealFieldsCard({ appId, attributes, writable, save }: { appId: string; attributes: FieldValues; writable: boolean; save: (attrs: FieldValues) => Promise<boolean> }) {
  const fields = useDealFields(appId)
  const [editing, setEditing] = useState<FieldValues | null>(null)
  const [busy, setBusy] = useState(false)
  if (!fields.data?.length) return null
  return (
    <Card data-testid="deal-custom-fields">
      <CardHeader className="flex-row items-center justify-between gap-2 space-y-0">
        <CardTitle>Custom fields</CardTitle>
        {writable && !editing && (
          <Button size="sm" variant="ghost" onClick={() => setEditing({ ...attributes })}>
            <Pencil /> Edit
          </Button>
        )}
      </CardHeader>
      <CardContent>
        {editing ? (
          <form
            className="grid gap-3"
            onSubmit={async (e) => {
              e.preventDefault()
              setBusy(true)
              // Keep values of keys without a definition (set through the API); drop cleared ones.
              const next = Object.fromEntries(Object.entries(editing).filter(([, v]) => v !== null && v !== undefined && v !== ''))
              if (await save(next)) setEditing(null)
              setBusy(false)
            }}
          >
            {fields.data.map((f) => (
              <Field key={f.id} label={f.label} htmlFor={`f-cf-${f.key}`}>
                <FieldInput f={f} id={`f-cf-${f.key}`} value={editing[f.key]} onChange={(v) => setEditing((x) => ({ ...x, [f.key]: v }))} />
              </Field>
            ))}
            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="outline" onClick={() => setEditing(null)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" loading={busy}>
                <Check /> Save
              </Button>
            </div>
          </form>
        ) : (
          <dl className="divide-y">
            {fields.data.map((f) => {
              const shown = formatFieldValue(f, attributes[f.key])
              return (
                <div key={f.id} className="py-2">
                  <dt className="text-xs text-muted-foreground">{f.label}</dt>
                  <dd className="mt-0.5 break-words text-sm">{shown || <span className="text-muted-foreground">—</span>}</dd>
                </div>
              )
            })}
          </dl>
        )}
      </CardContent>
    </Card>
  )
}

// ------------------------------------------------------------------ settings

const toKey = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .replace(/^(\d)/, 'f_$1')
    .slice(0, 60)

export function DealFieldsTab({ appId, manage }: { appId: string; manage: boolean }) {
  const q = useDealFields(appId)
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [edit, setEdit] = useState<Attribute | null>(null)
  const [del, setDel] = useState<Attribute | null>(null)
  const [form, setForm] = useState({ label: '', key: '', data_type: 'text' as Attribute['data_type'], options: '' })
  const [keyEdited, setKeyEdited] = useState(false)
  const [busy, setBusy] = useState(false)
  const refresh = () => qc.invalidateQueries({ queryKey: cqk.all(appId) })
  const opts = (s: string) => s.split('\n').map((o) => o.trim()).filter(Boolean)

  const startNew = () => {
    setEdit(null)
    setForm({ label: '', key: '', data_type: 'text', options: '' })
    setKeyEdited(false)
    setOpen(true)
  }
  const startEdit = (f: Attribute) => {
    setEdit(f)
    setForm({ label: f.label, key: f.key, data_type: f.data_type, options: f.options.join('\n') })
    setOpen(true)
  }
  const submit = async () => {
    setBusy(true)
    try {
      if (edit) {
        await crmApi(appId).updateDealField(edit.id, { label: form.label.trim(), ...(edit.data_type === 'select' ? { options: opts(form.options) } : {}) })
        toast.success('Field updated')
      } else {
        await crmApi(appId).createDealField({ label: form.label.trim(), key: form.key, data_type: form.data_type, options: form.data_type === 'select' ? opts(form.options) : [] })
        toast.success('Field added')
      }
      await refresh()
      setOpen(false)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const action = manage && (
    <Button size="sm" onClick={startNew}>
      <Plus /> New field
    </Button>
  )
  return (
    <Card className="max-w-3xl">
      <CardHeader className="flex-row items-start justify-between gap-4 space-y-0">
        <div>
          <CardTitle>Deal fields</CardTitle>
          <CardDescription>Extra details to track on every deal, such as region, seats or renewal date. Shown on the deal page and when creating a deal.</CardDescription>
        </div>
        {action}
      </CardHeader>
      <CardContent className="p-0">
        {q.isLoading ? (
          <LoadingRows />
        ) : !q.data?.length ? (
          <EmptyState icon={SlidersHorizontal} title="No deal fields yet" description="Built-in fields cover amount, close date, owner, contact, company and source." action={action} />
        ) : (
          <Table>
            <THead>
              <TR>
                <TH>Label</TH>
                <TH>Key</TH>
                <TH>Type</TH>
                <TH>Options</TH>
                <TH className="w-24" />
              </TR>
            </THead>
            <TBody>
              {q.data.map((f) => (
                <TR key={f.id}>
                  <TD className="font-medium">{f.label}</TD>
                  <TD>
                    <code className="rounded bg-muted px-1.5 py-0.5 text-xs">{f.key}</code>
                  </TD>
                  <TD>{TYPE_LABEL[f.data_type]}</TD>
                  <TD className="max-w-xs truncate text-muted-foreground">{f.options.join(', ') || '—'}</TD>
                  <TD className="text-right">
                    {manage && (
                      <>
                        <Button variant="ghost" size="icon" aria-label={`Edit ${f.label}`} onClick={() => startEdit(f)}>
                          <Pencil />
                        </Button>
                        <Button variant="ghost" size="icon" aria-label={`Delete ${f.label}`} onClick={() => setDel(f)}>
                          <Trash2 />
                        </Button>
                      </>
                    )}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </CardContent>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{edit ? `Edit “${edit.label}”` : 'New deal field'}</DialogTitle>
            <DialogDescription>{edit ? 'The key and type are permanent.' : 'The key is permanent and is how the API and imports refer to the field.'}</DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <Field label="Label" htmlFor="df-label">
              <Input
                id="df-label"
                autoFocus
                maxLength={100}
                value={form.label}
                onChange={(e) => setForm((f) => ({ ...f, label: e.target.value, key: edit || keyEdited ? f.key : toKey(e.target.value) }))}
                placeholder="Region"
              />
            </Field>
            {!edit && (
              <>
                <Field label="Key" htmlFor="df-key" hint="Lowercase letters, numbers and underscores.">
                  <Input
                    id="df-key"
                    value={form.key}
                    onChange={(e) => {
                      setKeyEdited(true)
                      setForm((f) => ({ ...f, key: toKey(e.target.value) }))
                    }}
                  />
                </Field>
                <Field label="Type" htmlFor="df-type">
                  <Select id="df-type" value={form.data_type} onChange={(e) => setForm((f) => ({ ...f, data_type: e.target.value as Attribute['data_type'] }))}>
                    {Object.entries(TYPE_LABEL).map(([k, l]) => (
                      <option key={k} value={k}>
                        {l}
                      </option>
                    ))}
                  </Select>
                </Field>
              </>
            )}
            {form.data_type === 'select' && (
              <Field label="Options" htmlFor="df-opts" hint="One per line.">
                <Textarea id="df-opts" rows={4} value={form.options} onChange={(e) => setForm((f) => ({ ...f, options: e.target.value }))} placeholder={'North\nSouth'} />
              </Field>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button loading={busy} disabled={!form.label.trim() || !form.key || (form.data_type === 'select' && !opts(form.options).length)} onClick={() => void submit()}>
              {edit ? 'Save field' : 'Add field'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={!!del}
        onOpenChange={(o) => !o && setDel(null)}
        title={`Delete field “${del?.label ?? ''}”?`}
        description="The field disappears from deals. Values already saved on deals are kept and come back if you add a field with the same key again."
        confirmLabel="Delete field"
        destructive
        onConfirm={async () => {
          try {
            await crmApi(appId).deleteDealField(del!.id)
            await refresh()
            toast.success('Field deleted')
          } catch (e) {
            toast.error(errorMessage(e))
          }
        }}
      />
    </Card>
  )
}
