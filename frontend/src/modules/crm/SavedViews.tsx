/** "Views" menu for the Leads and Deals lists: apply a saved set of filters, save the current ones (optionally shared
 * with the team), update or delete a view. The page passes its current filters as a query string. */
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Bookmark, Check, ChevronDown, Plus, RefreshCw, Trash2, Users } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { savedViewKeys, savedViewsApi, useSavedViews, type SavedView, type SavedViewPage } from '@/api/savedViews'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Field, Input } from '@/components/ui/form-controls'
import { useWorkspace } from '@/hooks/useWorkspace'

const IGNORED = new Set(['page', 'new', 'deal', 'task', 'contact'])

/** The same filters in a stable order, so a view matches the list however its parameters were ordered. */
function canon(query: string) {
  return [...new URLSearchParams(query).entries()]
    .filter(([k, v]) => !IGNORED.has(k) && v !== '')
    .sort(([a, x], [b, y]) => (a === b ? x.localeCompare(y) : a.localeCompare(b)))
    .map(([k, v]) => `${k}=${v}`)
    .join('&')
}

export function SavedViews({ appId, page, current, onApply }: { appId: string; page: SavedViewPage; current: string; onApply: (query: string) => void }) {
  const { can } = useWorkspace()
  const qc = useQueryClient()
  const views = useSavedViews(appId, page)
  const [saveOpen, setSaveOpen] = useState(false)
  const [remove, setRemove] = useState<SavedView | null>(null)
  const now = canon(current)
  const active = views.data?.find((v) => canon(v.query) === now)
  const hasFilters = now !== ''
  const refresh = () => qc.invalidateQueries({ queryKey: savedViewKeys.list(appId, page) })
  const mine = views.data?.filter((v) => v.mine) ?? []
  const team = views.data?.filter((v) => !v.mine) ?? []
  const lastApplied = views.data?.find((v) => v.mine && v.id === sessionStorage.getItem(`sc-view-${appId}-${page}`))

  const apply = (v: SavedView) => {
    sessionStorage.setItem(`sc-view-${appId}-${page}`, v.id)
    onApply(v.query)
  }
  const item = (v: SavedView) => (
    <DropdownMenuItem key={v.id} onSelect={() => apply(v)} className="group" data-testid="saved-view">
      {active?.id === v.id ? <Check className="text-primary" /> : v.shared ? <Users /> : <Bookmark />}
      <span className="min-w-0 flex-1 truncate">{v.name}</span>
      {!v.mine && v.owner && <span className="max-w-24 truncate text-xs text-muted-foreground">{v.owner}</span>}
      {v.can_delete && (
        <button
          type="button"
          className="rounded p-0.5 text-muted-foreground opacity-0 hover:bg-muted hover:text-destructive group-hover:opacity-100 group-focus:opacity-100"
          aria-label={`Delete ${v.name}`}
          onClick={(e) => {
            e.preventDefault()
            e.stopPropagation()
            setRemove(v)
          }}
        >
          <Trash2 className="size-3.5" />
        </button>
      )}
    </DropdownMenuItem>
  )

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="sm" className="h-9" data-testid="views-menu">
            <Bookmark /> <span className="max-w-40 truncate">{active ? active.name : 'Views'}</span> <ChevronDown className="opacity-60" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-72">
          {mine.length > 0 && <DropdownMenuLabel>My views</DropdownMenuLabel>}
          {mine.map(item)}
          {team.length > 0 && <DropdownMenuLabel>Shared by the team</DropdownMenuLabel>}
          {team.map(item)}
          {!views.data?.length && <p className="px-2 py-2 text-sm text-muted-foreground">No saved views yet. Set some filters, then save them here to come back in one click.</p>}
          <DropdownMenuSeparator />
          <DropdownMenuItem disabled={!hasFilters} onSelect={() => setSaveOpen(true)} data-testid="save-view">
            <Plus /> Save current filters as a view…
          </DropdownMenuItem>
          {lastApplied && !active && hasFilters && (
            <DropdownMenuItem
              onSelect={async () => {
                try {
                  await savedViewsApi(appId).update(lastApplied.id, { query: current })
                  await refresh()
                  toast.success(`“${lastApplied.name}” updated`)
                } catch (e) {
                  toast.error(errorMessage(e))
                }
              }}
            >
              <RefreshCw /> Update “{lastApplied.name}” with these filters
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <SaveDialog
        open={saveOpen}
        onOpenChange={setSaveOpen}
        canShare={can('crm.write')}
        onSave={async (name, shared) => {
          const v = await savedViewsApi(appId).create({ page, name, query: current, shared })
          sessionStorage.setItem(`sc-view-${appId}-${page}`, v.id)
          await refresh()
          toast.success(shared ? `View “${v.name}” saved and shared with your team` : `View “${v.name}” saved`)
        }}
      />
      <Dialog open={!!remove} onOpenChange={(o) => !o && setRemove(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete “{remove?.name}”?</DialogTitle>
            <DialogDescription>{remove?.shared ? 'It disappears for everyone on the team. ' : ''}The leads and deals themselves are not affected.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setRemove(null)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              onClick={async () => {
                try {
                  await savedViewsApi(appId).remove(remove!.id)
                  await refresh()
                  toast.success('View deleted')
                } catch (e) {
                  toast.error(errorMessage(e))
                } finally {
                  setRemove(null)
                }
              }}
            >
              Delete
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

function SaveDialog({ open, onOpenChange, canShare, onSave }: { open: boolean; onOpenChange: (o: boolean) => void; canShare: boolean; onSave: (name: string, shared: boolean) => Promise<void> }) {
  const [name, setName] = useState('')
  const [shared, setShared] = useState(false)
  const [busy, setBusy] = useState(false)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Save view</DialogTitle>
          <DialogDescription>Keep these filters to come back to them in one click.</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault()
            if (!name.trim()) return
            setBusy(true)
            try {
              await onSave(name.trim(), shared)
              setName('')
              setShared(false)
              onOpenChange(false)
            } catch (err) {
              toast.error(errorMessage(err))
            } finally {
              setBusy(false)
            }
          }}
        >
          <Field label="Name" htmlFor="view-name">
            <Input id="view-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder="e.g. Hot leads this week" autoFocus data-testid="view-name" />
          </Field>
          {canShare && (
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-0.5 size-4 accent-primary" checked={shared} onChange={(e) => setShared(e.target.checked)} data-testid="view-shared" />
              <span>
                <span className="font-medium">Share with my team</span>
                <span className="block text-muted-foreground">Everyone in this application sees it in their Views menu. Filters like “My deals” show each person their own.</span>
              </span>
            </label>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={busy} disabled={!name.trim()} data-testid="view-save">
              Save view
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
