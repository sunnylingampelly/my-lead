/** Duplicate contacts: the "Find duplicates" view, the side-by-side merge dialog and "Merge with…". */
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Copy, GitMerge, Search } from 'lucide-react'
import { audienceApi, aqk, useAttributes } from '@/api/audience'
import { errorMessage } from '@/api/client'
import { cqk } from '@/api/crm'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { StatusBadge } from '@/components/audience'
import { cn, formatDate } from '@/lib/utils'
import type { ContactDetail, DuplicateGroup } from '@/types/audience'

const REASON_LABEL: Record<DuplicateGroup['reasons'][number], string> = {
  email: 'Same email',
  phone: 'Same phone',
  name_company: 'Same name and company',
}

type FieldDef = { key: string; label: string; value: (c: ContactDetail) => string | null }

const BASE_FIELDS: FieldDef[] = [
  { key: 'first_name', label: 'First name', value: (c) => c.first_name },
  { key: 'last_name', label: 'Last name', value: (c) => c.last_name },
  { key: 'email', label: 'Email', value: (c) => c.email },
  { key: 'phone', label: 'Phone', value: (c) => c.phone_display || c.phone },
  { key: 'company', label: 'Company', value: (c) => c.company },
  { key: 'city', label: 'City', value: (c) => c.city },
  { key: 'state', label: 'State', value: (c) => c.state },
  { key: 'country', label: 'Country', value: (c) => c.country },
  { key: 'postal_code', label: 'Postal code', value: (c) => c.postal_code },
  { key: 'timezone', label: 'Timezone', value: (c) => c.timezone },
  { key: 'source', label: 'Source', value: (c) => c.source },
  { key: 'owner_id', label: 'Owner', value: (c) => c.owner_name ?? (c.owner_id ? 'Assigned' : null) },
  { key: 'lifecycle_stage', label: 'Lifecycle stage', value: (c) => c.lifecycle_stage ?? null },
]

const empty = (v: string | null | undefined) => v === null || v === undefined || String(v).trim() === ''

function display(v: unknown): string | null {
  if (v === null || v === undefined || v === '') return null
  if (typeof v === 'boolean') return v ? 'Yes' : 'No'
  return String(v)
}

function contactName(c: { full_name: string; email: string | null; phone?: string | null; phone_display?: string | null }) {
  return c.full_name || c.email || c.phone_display || c.phone || 'Unnamed contact'
}

/** Merge two or more contacts. The first id is the suggested contact to keep. */
export function MergeContactsDialog({
  appId,
  contactIds,
  open,
  onOpenChange,
  onMerged,
}: {
  appId: string
  contactIds: string[]
  open: boolean
  onOpenChange: (v: boolean) => void
  onMerged?: (primaryId: string) => void
}) {
  const api = audienceApi(appId)
  const qc = useQueryClient()
  const attrs = useAttributes(appId)
  const results = useQueries({
    queries: contactIds.map((id) => ({ queryKey: aqk.contact(appId, id), queryFn: () => api.contact(id), enabled: open })),
  })
  const loading = results.some((r) => r.isLoading)
  const failed = results.find((r) => r.isError)
  const contacts = useMemo(() => results.map((r) => r.data).filter((c): c is ContactDetail => !!c), [results])
  const [primaryId, setPrimaryId] = useState(contactIds[0] ?? '')
  const [choice, setChoice] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (open) {
      setPrimaryId(contactIds[0] ?? '')
      setChoice({})
    }
  }, [open, contactIds])

  const fields: FieldDef[] = useMemo(() => {
    const labels = new Map((attrs.data ?? []).map((a) => [a.key, a.label]))
    const keys = Array.from(new Set(contacts.flatMap((c) => Object.keys(c.attributes ?? {}))))
    return [
      ...BASE_FIELDS,
      ...keys.map((k) => ({ key: `attributes.${k}`, label: labels.get(k) ?? k, value: (c: ContactDetail) => display(c.attributes?.[k]) })),
    ].filter((f) => contacts.some((c) => !empty(f.value(c))))
  }, [contacts, attrs.data])

  // Kept contact first, then the others in their original order.
  const ordered = useMemo(() => {
    const p = contacts.find((c) => c.id === primaryId)
    return p ? [p, ...contacts.filter((c) => c.id !== primaryId)] : contacts
  }, [contacts, primaryId])

  const chosenFor = (f: FieldDef) => choice[f.key] ?? ordered.find((c) => !empty(f.value(c)))?.id ?? primaryId
  const others = ordered.filter((c) => c.id !== primaryId)
  const optedOut = contacts.some((c) => c.email_unsubscribed || c.sms_unsubscribed || c.voice_unsubscribed || c.status !== 'active')

  const submit = async () => {
    setBusy(true)
    try {
      const body = { primary_id: primaryId, duplicate_ids: others.map((c) => c.id), fields: Object.fromEntries(fields.map((f) => [f.key, chosenFor(f)])) }
      const merged = await api.mergeContacts(body)
      onOpenChange(false)
      others.forEach((c) => qc.removeQueries({ queryKey: aqk.contact(appId, c.id) }))
      toast.success(`Merged ${others.length + 1} contacts into ${contactName(merged)}`)
      onMerged?.(merged.id)
      await Promise.all([qc.invalidateQueries({ queryKey: aqk.all(appId) }), qc.invalidateQueries({ queryKey: cqk.all(appId) })])
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-4xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Merge contacts</DialogTitle>
          <DialogDescription>
            Choose the contact to keep and, for each field, the value to keep. Deals, tasks, notes, activity, form submissions, chats, campaign
            history, lists and tags of the others move to the kept contact, and the others are deleted.
          </DialogDescription>
        </DialogHeader>
        {failed ? (
          <ErrorState error={failed.error} />
        ) : loading || contacts.length < 2 ? (
          <LoadingRows rows={5} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="merge-table">
              <thead>
                <tr className="border-b">
                  <th className="w-32 py-2 pr-3 text-left text-xs font-medium text-muted-foreground">Keep</th>
                  {ordered.map((c) => (
                    <th key={c.id} className="min-w-44 py-2 pr-3 text-left align-top">
                      <label className="flex cursor-pointer items-start gap-2">
                        <input
                          type="radio"
                          name="merge-primary"
                          className="mt-1"
                          checked={c.id === primaryId}
                          onChange={() => {
                            setPrimaryId(c.id)
                            setChoice({})
                          }}
                        />
                        <span>
                          <span className="block font-semibold">{contactName(c)}</span>
                          <span className="block text-xs font-normal text-muted-foreground">
                            Added {formatDate(c.created_at)} · {c.id === primaryId ? 'kept' : 'merged in'}
                          </span>
                        </span>
                      </label>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {fields.map((f) => {
                  const values = ordered.map((c) => f.value(c))
                  const same = values.every((v) => (v ?? '') === (values[0] ?? ''))
                  const picked = chosenFor(f)
                  return (
                    <tr key={f.key} className="border-b last:border-0">
                      <td className="py-2 pr-3 text-xs font-medium text-muted-foreground">{f.label}</td>
                      {ordered.map((c, i) => {
                        const v = values[i]
                        return (
                          <td key={c.id} className="py-2 pr-3 align-top">
                            {same ? (
                              <span className={cn(i > 0 && 'text-muted-foreground')}>{v ?? '—'}</span>
                            ) : (
                              <label className={cn('flex cursor-pointer items-start gap-2 rounded-md px-1.5 py-1', picked === c.id && 'bg-accent')}>
                                <input
                                  type="radio"
                                  name={`merge-${f.key}`}
                                  className="mt-0.5"
                                  checked={picked === c.id}
                                  onChange={() => setChoice((s) => ({ ...s, [f.key]: c.id }))}
                                />
                                <span className={cn('break-all', !v && 'italic text-muted-foreground')}>{v ?? 'Empty'}</span>
                              </label>
                            )}
                          </td>
                        )
                      })}
                    </tr>
                  )
                })}
                <tr>
                  <td className="py-2 pr-3 text-xs font-medium text-muted-foreground">Status</td>
                  {ordered.map((c) => (
                    <td key={c.id} className="py-2 pr-3">
                      <StatusBadge status={c.status} />
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
            <ul className="mt-4 list-disc space-y-1 pl-5 text-xs text-muted-foreground">
              <li>Tags, lists and custom fields are combined. The highest lead score is kept.</li>
              <li>
                {optedOut
                  ? 'One of these contacts has unsubscribed, opted out or is not active: the merged contact keeps that.'
                  : 'Unsubscribes and opt-outs on any of these contacts always carry over to the merged contact.'}
              </li>
              <li>This can't be undone.</li>
            </ul>
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={busy || loading || !!failed || contacts.length < 2} data-testid="merge-confirm">
            <GitMerge /> {busy ? 'Merging…' : `Merge ${contacts.length || ''} contacts`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** "Merge with…" from a contact's page: suggested duplicates, or search for any contact. */
export function MergeWithDialog({
  appId,
  contact,
  open,
  onOpenChange,
  onMerged,
}: {
  appId: string
  contact: ContactDetail
  open: boolean
  onOpenChange: (v: boolean) => void
  onMerged?: (primaryId: string) => void
}) {
  const api = audienceApi(appId)
  const [search, setSearch] = useState('')
  const [term, setTerm] = useState('')
  const [picked, setPicked] = useState<string | null>(null)
  useEffect(() => {
    const t = setTimeout(() => setTerm(search.trim()), 300)
    return () => clearTimeout(t)
  }, [search])
  useEffect(() => {
    if (!open) {
      setSearch('')
      setTerm('')
    }
  }, [open])
  const suggested = useQuery({ queryKey: aqk.duplicates(appId, contact.id), queryFn: () => api.duplicates(contact.id), enabled: open })
  const found = useQuery({
    queryKey: aqk.contacts(appId, { search: term, page: 1, page_size: 10, merge: true }),
    queryFn: () => api.contacts({ search: term, page: 1, page_size: 10 }),
    enabled: open && term.length >= 2,
  })
  const suggestions = (suggested.data?.groups[0]?.contacts ?? []).filter((c) => c.id !== contact.id)
  const results = term.length >= 2 ? (found.data?.items ?? []).filter((c) => c.id !== contact.id) : []
  const ids = useMemo(() => (picked ? [contact.id, picked] : []), [contact.id, picked])

  const row = (c: { id: string; full_name: string; email: string | null; phone_display: string | null; company: string | null }) => (
    <li key={c.id}>
      <button
        type="button"
        className="flex w-full items-center justify-between gap-3 rounded-md px-2 py-2 text-left text-sm hover:bg-muted"
        onClick={() => {
          setPicked(c.id)
          onOpenChange(false)
        }}
      >
        <span className="min-w-0">
          <span className="block truncate font-medium">{contactName(c)}</span>
          <span className="block truncate text-xs text-muted-foreground">{[c.email, c.phone_display, c.company].filter(Boolean).join(' · ')}</span>
        </span>
        <GitMerge className="size-4 shrink-0 text-muted-foreground" />
      </button>
    </li>
  )

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Merge with…</DialogTitle>
            <DialogDescription>Pick the duplicate of {contactName(contact)}. You choose which values to keep next.</DialogDescription>
          </DialogHeader>
          {suggestions.length > 0 && (
            <div>
              <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Likely duplicates</div>
              <ul data-testid="merge-suggestions">{suggestions.map(row)}</ul>
            </div>
          )}
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
            <Input className="pl-8" placeholder="Search by name, email or phone" value={search} onChange={(e) => setSearch(e.target.value)} autoFocus />
          </div>
          {term.length >= 2 &&
            (found.isLoading ? (
              <LoadingRows rows={3} />
            ) : results.length === 0 ? (
              <p className="text-sm text-muted-foreground">No other contacts match.</p>
            ) : (
              <ul className="max-h-72 overflow-y-auto">{results.map(row)}</ul>
            ))}
        </DialogContent>
      </Dialog>
      <MergeContactsDialog appId={appId} contactIds={ids} open={!!picked} onOpenChange={(v) => !v && setPicked(null)} onMerged={onMerged} />
    </>
  )
}

/** Groups of likely duplicate contacts, each with a Merge button. */
export function DuplicatesView({ appId, canMerge }: { appId: string; canMerge: boolean }) {
  const api = audienceApi(appId)
  const q = useQuery({ queryKey: aqk.duplicates(appId), queryFn: () => api.duplicates() })
  const [mergeIds, setMergeIds] = useState<string[] | null>(null)
  const base = `/apps/${appId}/audience/contacts`

  if (q.isLoading) return <LoadingRows rows={6} />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const groups = q.data?.groups ?? []
  if (!groups.length)
    return <EmptyState icon={Copy} title="No duplicates found" description="No contacts share an email address, a phone number, or a name at the same company." />

  return (
    <>
      <p className="mb-4 text-sm text-muted-foreground" data-testid="duplicate-count">
        {q.data!.total_groups} group{q.data!.total_groups === 1 ? '' : 's'} of possible duplicates
        {q.data!.total_groups > groups.length && ` (showing the first ${groups.length})`}. The oldest contact is suggested as the one to keep.
      </p>
      <div className="space-y-4" data-testid="duplicate-groups">
        {groups.map((g) => (
          <Card key={g.key}>
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0">
              <CardTitle className="flex flex-wrap items-center gap-2 text-base">
                {g.contacts.length} contacts
                {g.reasons.map((r) => (
                  <Badge key={r} variant="secondary">
                    {REASON_LABEL[r]}
                  </Badge>
                ))}
              </CardTitle>
              {canMerge && (
                <Button size="sm" onClick={() => setMergeIds(g.contacts.slice(0, 11).map((c) => c.id))}>
                  <GitMerge /> Merge
                </Button>
              )}
            </CardHeader>
            <CardContent className="pt-0">
              <ul className="divide-y">
                {g.contacts.map((c) => (
                  <li key={c.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2 text-sm">
                    <span className="min-w-0">
                      <Link to={`${base}/${c.id}`} className="font-medium hover:underline">
                        {contactName(c)}
                      </Link>
                      <span className="block truncate text-xs text-muted-foreground">
                        {[c.email, c.phone_display, c.company, c.source].filter(Boolean).join(' · ')}
                      </span>
                    </span>
                    <span className="flex items-center gap-2 text-xs text-muted-foreground">
                      <StatusBadge status={c.status} />
                      Added {formatDate(c.created_at)}
                    </span>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        ))}
      </div>
      <MergeContactsDialog appId={appId} contactIds={mergeIds ?? []} open={!!mergeIds} onOpenChange={(v) => !v && setMergeIds(null)} />
    </>
  )
}
