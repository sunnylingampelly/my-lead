/** Pieces shared by the customer's Help and support pages and the admin console's Support tickets. */
import { useRef, useState } from 'react'
import { BookmarkPlus, Download, FileText, ImageIcon, Lock, MessageSquareText, Paperclip, Send, Settings2, Video, X } from 'lucide-react'
import { toast } from 'sonner'
import { errorMessage } from '@/api/client'
import { PRIORITY_LABEL, type TicketAttachment, type TicketMessage, type TicketPriority, type TicketStatus } from '@/api/support'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Textarea } from '@/components/ui/form-controls'
import { Avatar, Badge } from '@/components/ui/misc'
import { downloadFile } from '@/lib/download'
import { cn, formatDateTime, timeAgo } from '@/lib/utils'

const STATUS_VARIANT: Record<TicketStatus, 'default' | 'secondary' | 'success' | 'warning' | 'outline'> = {
  open: 'default',
  in_progress: 'default',
  waiting: 'warning',
  resolved: 'success',
  closed: 'secondary',
}

export function StatusBadge({ status, label }: { status: TicketStatus; label: string }) {
  return (
    <Badge variant={STATUS_VARIANT[status]} data-testid="ticket-status">
      {label}
    </Badge>
  )
}

export function PriorityBadge({ priority }: { priority: TicketPriority }) {
  if (priority === 'normal' || priority === 'low') return <span className="text-xs text-muted-foreground">{PRIORITY_LABEL[priority]}</span>
  return <Badge variant={priority === 'urgent' ? 'destructive' : 'warning'}>{PRIORITY_LABEL[priority]}</Badge>
}

const size = (n: number) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`)

function FileIcon({ type }: { type: string }) {
  if (type.startsWith('image/')) return <ImageIcon className="size-4 shrink-0 text-muted-foreground" />
  if (type.startsWith('video/')) return <Video className="size-4 shrink-0 text-muted-foreground" />
  return <FileText className="size-4 shrink-0 text-muted-foreground" />
}

/** Choose or drop files, checked against the allowed types, the size limit and the count before upload. */
export function FilePicker({
  files,
  onChange,
  maxFiles,
  maxMb,
  types,
}: {
  files: File[]
  onChange: (files: File[]) => void
  maxFiles: number
  maxMb: number
  types: string[]
}) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const add = (list: FileList | null) => {
    if (!list) return
    const next = [...files]
    for (const f of Array.from(list)) {
      const ext = f.name.split('.').pop()?.toLowerCase() ?? ''
      if (!types.includes(ext)) {
        toast.error(`“${f.name}” can't be attached. Use images, PDF, text, CSV, Word, Excel or a short video.`)
        continue
      }
      if (f.size > maxMb * 1024 * 1024) {
        toast.error(`“${f.name}” is larger than ${maxMb} MB`)
        continue
      }
      if (next.length >= maxFiles) {
        toast.error(`Attach up to ${maxFiles} files`)
        break
      }
      next.push(f)
    }
    onChange(next)
  }
  return (
    <div className="space-y-2">
      <div
        role="button"
        tabIndex={0}
        onClick={() => input.current?.click()}
        onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          add(e.dataTransfer.files)
        }}
        className={cn(
          'flex cursor-pointer items-center gap-3 rounded-lg border border-dashed px-4 py-3 text-sm text-muted-foreground transition-colors hover:border-primary/50 hover:bg-muted/40',
          over && 'border-primary bg-accent',
        )}
        data-testid="support-files"
      >
        <Paperclip className="size-4 shrink-0" />
        <span>
          <span className="font-medium text-foreground">Attach files</span> or drop them here · up to {maxFiles}, {maxMb} MB each (screenshots, PDF, documents, a short screen recording)
        </span>
        <input
          ref={input}
          type="file"
          multiple
          className="hidden"
          accept={types.map((t) => `.${t}`).join(',')}
          onChange={(e) => {
            add(e.target.files)
            e.target.value = ''
          }}
        />
      </div>
      {files.length > 0 && (
        <ul className="space-y-1">
          {files.map((f, i) => (
            <li key={`${f.name}-${i}`} className="flex items-center gap-2 rounded-md border px-3 py-1.5 text-sm">
              <FileIcon type={f.type} />
              <span className="min-w-0 flex-1 truncate">{f.name}</span>
              <span className="text-xs text-muted-foreground">{size(f.size)}</span>
              <button type="button" className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground" onClick={() => onChange(files.filter((_, j) => j !== i))} aria-label={`Remove ${f.name}`}>
                <X className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function AttachmentChip({ a }: { a: TicketAttachment }) {
  const [busy, setBusy] = useState(false)
  return (
    <button
      type="button"
      disabled={!a.available || busy}
      onClick={async () => {
        setBusy(true)
        try {
          await downloadFile(`/support/attachments/${a.id}`, a.filename)
        } catch (e) {
          toast.error(errorMessage(e))
        } finally {
          setBusy(false)
        }
      }}
      className="inline-flex max-w-full items-center gap-2 rounded-md border bg-background px-2.5 py-1.5 text-xs transition-colors hover:bg-muted disabled:opacity-60"
    >
      <FileIcon type={a.content_type} />
      <span className="truncate">{a.filename}</span>
      <span className="text-muted-foreground">{size(a.size)}</span>
      <Download className="size-3.5 text-muted-foreground" />
    </button>
  )
}

/** The conversation. `staffSide` is whose messages sit on the right (the reader's own side). */
export function Thread({ messages, staffSide }: { messages: TicketMessage[]; staffSide: boolean }) {
  return (
    <ol className="space-y-4" data-testid="ticket-thread">
      {messages.map((m) => {
        const mine = (m.author_role === 'staff') === staffSide
        return (
          <li key={m.id} className={cn('flex gap-3', mine && 'flex-row-reverse')}>
            <Avatar name={m.author_name} className="size-8 shrink-0" />
            <div className={cn('min-w-0 max-w-[85%] space-y-2', mine && 'items-end text-right')}>
              <div className={cn('flex flex-wrap items-center gap-2 text-xs text-muted-foreground', mine && 'justify-end')}>
                <span className="font-medium text-foreground">{m.author_name}</span>
                <span title={formatDateTime(m.created_at)}>{timeAgo(m.created_at)}</span>
                {m.internal && (
                  <Badge variant="warning">
                    <Lock className="size-3" /> Internal note
                  </Badge>
                )}
              </div>
              <div
                className={cn(
                  'whitespace-pre-wrap break-words rounded-2xl px-4 py-2.5 text-left text-sm leading-relaxed',
                  m.internal ? 'border border-dashed border-warning-border bg-warning-soft text-warning-strong' : mine ? 'bg-primary text-primary-foreground' : 'bg-muted',
                )}
              >
                {m.body}
              </div>
              {m.attachments.length > 0 && (
                <div className={cn('flex flex-wrap gap-2', mine && 'justify-end')}>
                  {m.attachments.map((a) => (
                    <AttachmentChip key={a.id} a={a} />
                  ))}
                </div>
              )}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

/** Write a reply with optional files. `extra` sits beside the send button (e.g. staff's internal-note switch). */
export function ReplyBox({
  onSend,
  placeholder,
  limits,
  extra,
  sendLabel = 'Send reply',
  savedReplies,
  firstName,
  onManageReplies,
  onSaveAsReply,
}: {
  onSend: (body: string, files: File[]) => Promise<unknown>
  placeholder: string
  limits: { maxFiles: number; maxMb: number; types: string[] }
  extra?: React.ReactNode
  sendLabel?: string
  /** Staff: replies to insert; {first_name} becomes `firstName`. */
  savedReplies?: { id: string; title: string; body: string }[]
  firstName?: string
  onManageReplies?: () => void
  onSaveAsReply?: (body: string) => void
}) {
  const [body, setBody] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [busy, setBusy] = useState(false)
  const send = async () => {
    if (!body.trim()) return
    setBusy(true)
    try {
      await onSend(body.trim(), files)
      setBody('')
      setFiles([])
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-3">
      <Textarea
        rows={4}
        value={body}
        onChange={(e) => setBody(e.target.value)}
        placeholder={placeholder}
        maxLength={10000}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void send()
        }}
        data-testid="ticket-reply"
      />
      <FilePicker files={files} onChange={setFiles} maxFiles={limits.maxFiles} maxMb={limits.maxMb} types={limits.types} />
      <div className="flex flex-wrap items-center justify-end gap-3">
        {savedReplies && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button type="button" variant="outline" size="sm" className="mr-auto" data-testid="saved-replies">
                <MessageSquareText /> Saved replies
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="max-h-80 w-72 overflow-y-auto">
              {savedReplies.length > 0 && <DropdownMenuLabel>Insert a reply</DropdownMenuLabel>}
              {savedReplies.map((r) => (
                <DropdownMenuItem
                  key={r.id}
                  onSelect={() => {
                    const text = r.body.replace(/\{first_name\}/g, firstName || 'there')
                    setBody((b) => (b.trim() ? `${b.trimEnd()}\n\n${text}` : text))
                  }}
                >
                  <span className="truncate">{r.title}</span>
                </DropdownMenuItem>
              ))}
              {!savedReplies.length && <p className="px-2 py-2 text-sm text-muted-foreground">No saved replies yet. Write a reply, then save it here to reuse it.</p>}
              <DropdownMenuSeparator />
              {onSaveAsReply && (
                <DropdownMenuItem disabled={!body.trim()} onSelect={() => onSaveAsReply(body.trim())}>
                  <BookmarkPlus /> Save this text as a reply…
                </DropdownMenuItem>
              )}
              {onManageReplies && (
                <DropdownMenuItem onSelect={onManageReplies}>
                  <Settings2 /> Manage saved replies
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
        {extra}
        <Button onClick={() => void send()} loading={busy} disabled={!body.trim()} data-testid="ticket-send">
          <Send /> {sendLabel}
        </Button>
      </div>
    </div>
  )
}
