import { useState, type ComponentType, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, Check, Copy, PlugZap, Terminal } from 'lucide-react'
import { toast } from 'sonner'
import { ClaudeIcon } from '@/components/icons/ClaudeIcon'
import { CursorIcon } from '@/components/icons/CursorIcon'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Accent } from '../components/GradientText'
import { Reveal } from '../components/Reveal'
import { Section, SectionHeading } from '../components/Section'

/** The connector's address: the site's own host, which serves /mcp (production: https://leadorbit.si/mcp). */
const mcpUrl = () => `${window.location.origin}/mcp`

type Step = { title: ReactNode; code?: string; link?: { to: string; label: string } }
type Tool = { key: string; name: string; icon: ComponentType<{ className?: string }>; tag: string; steps: (url: string) => Step[]; after: string }

/** Claude Code: Claude's mark with a small terminal badge. */
function ClaudeCodeIcon({ className }: { className?: string }) {
  return (
    <span className="relative inline-flex">
      <ClaudeIcon className={className} />
      <span className="absolute -bottom-1 -right-1.5 flex size-3.5 items-center justify-center rounded bg-foreground text-background">
        <Terminal className="size-2.5" aria-hidden />
      </span>
    </span>
  )
}

function OtherIcon({ className }: { className?: string }) {
  return <PlugZap className={`${className ?? ''} text-primary`} aria-hidden />
}

const TOOLS: Tool[] = [
  {
    key: 'claude',
    name: 'Claude',
    icon: ClaudeIcon,
    tag: 'Web and desktop app · every plan',
    steps: (url) => [
      { title: <>Copy your Lead Orbit connector link.</>, code: url },
      { title: <>In Claude, open <b>Settings → Connectors</b>, choose <b>Add custom connector</b>, name it Lead Orbit and paste the link.</> },
      { title: <>Click <b>Connect</b>, sign in to Lead Orbit, pick your workspace and choose whether Claude may make changes.</> },
    ],
    after: 'Ask “What’s overdue for me today?” or “Add a follow-up call for Acme tomorrow”.',
  },
  {
    key: 'claude-code',
    name: 'Claude Code',
    icon: ClaudeCodeIcon,
    tag: 'In your terminal · every plan',
    steps: (url) => [
      { title: <>Add Lead Orbit to Claude Code:</>, code: `claude mcp add --transport http lead-orbit ${url}` },
      { title: <>In Claude Code, run <b>/mcp</b>, choose lead-orbit and sign in to Lead Orbit in the browser window that opens.</> },
    ],
    after: 'Ask it to pull this week’s new leads, or log notes and tasks as you work.',
  },
  {
    key: 'cursor',
    name: 'Cursor',
    icon: CursorIcon,
    tag: 'With an API key · Pro',
    steps: (url) => [
      { title: <>In Lead Orbit, open <b>Settings → API & webhooks</b> and create an API key (read, or read and write).</>, link: { to: '/login', label: 'Sign in to Lead Orbit' } },
      {
        title: <>Add this to <b>~/.cursor/mcp.json</b> (or the project’s .cursor/mcp.json), with your key in place of YOUR_API_KEY:</>,
        code: JSON.stringify({ mcpServers: { 'lead-orbit': { url, headers: { Authorization: 'Bearer YOUR_API_KEY' } } } }, null, 2),
      },
      { title: <>Open Cursor’s <b>Settings → MCP</b> and check Lead Orbit is switched on.</> },
    ],
    after: 'Lead Orbit’s tools are then available in Cursor’s chat.',
  },
  {
    key: 'other',
    name: 'Other AI apps',
    icon: OtherIcon,
    tag: 'Any app that supports MCP',
    steps: (url) => [
      { title: <>Add a remote MCP server (Streamable HTTP) with this address:</>, code: url },
      {
        title: <>Sign in with OAuth if the app supports it. If it asks for a header instead, send your Lead Orbit API key (Pro):</>,
        code: 'Authorization: Bearer YOUR_API_KEY',
      },
    ],
    after: 'Apps that can only run local servers can bridge to it with: npx mcp-remote <address>.',
  },
]

function CodeBox({ code }: { code: string }) {
  const [copied, setCopied] = useState(false)
  const copy = () =>
    navigator.clipboard?.writeText(code).then(() => {
      setCopied(true)
      toast.success('Copied')
      setTimeout(() => setCopied(false), 1500)
    })
  return (
    <div className="relative mt-2 rounded-lg border bg-muted/50">
      <pre className="overflow-x-auto whitespace-pre-wrap break-all p-3 pr-12 font-mono text-[12.5px] leading-relaxed">{code}</pre>
      <button
        type="button"
        onClick={() => void copy()}
        aria-label="Copy"
        className="absolute right-2 top-2 inline-flex size-8 items-center justify-center rounded-md bg-foreground text-background transition hover:opacity-90"
      >
        {copied ? <Check className="size-4" /> : <Copy className="size-4" />}
      </button>
    </div>
  )
}

function ToolDialog({ tool, onClose }: { tool: Tool; onClose: () => void }) {
  const Icon = tool.icon
  const steps = tool.steps(mcpUrl())
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-lg overflow-y-auto" data-testid={`connect-${tool.key}`}>
        <DialogHeader>
          <span className="mb-2 flex size-11 items-center justify-center rounded-xl border bg-white text-[#0b0b14] dark:bg-white/[0.06] dark:text-white">
            <Icon className="size-6" />
          </span>
          <DialogTitle>Connect to {tool.name}</DialogTitle>
          <DialogDescription>{tool.tag}</DialogDescription>
        </DialogHeader>
        <ol className="divide-y">
          {steps.map((s, i) => (
            <li key={i} className="py-4 text-sm leading-relaxed first:pt-0">
              <span className="font-semibold">Step {i + 1}</span> <span className="text-foreground/90">{s.title}</span>
              {s.code && <CodeBox code={s.code} />}
              {s.link && (
                <Link to={s.link.to} className="mt-2 flex w-fit rounded-md border px-3 py-1.5 text-sm font-medium hover:bg-muted">
                  {s.link.label}
                </Link>
              )}
            </li>
          ))}
          <li className="py-4 text-sm leading-relaxed">
            <span className="font-semibold">Step {steps.length + 1}</span> <span className="text-foreground/90">{tool.after}</span>
          </li>
        </ol>
      </DialogContent>
    </Dialog>
  )
}

/** Home page: connect Lead Orbit to an AI assistant (the MCP connector), with setup steps for each app. */
export function AiConnect() {
  const [open, setOpen] = useState<Tool | null>(null)
  return (
    <Section id="connect-ai" labelledBy="connect-ai-title" className="mk-white">
      <SectionHeading
        id="connect-ai-title"
        eyebrow="Built for AI"
        title={
          <>
            Run your CRM <Accent>from your AI assistant.</Accent>
          </>
        }
        lead="Connect Lead Orbit to Claude and other AI apps, then find leads, check your pipeline and log notes, tasks and deals by typing what you want."
      />
      <Reveal className="mx-auto mt-10 max-w-5xl">
        <div className="rounded-[1.75rem] border bg-card p-6 shadow-card sm:p-10">
          <h3 className="text-center text-lg font-semibold tracking-tight">Use Lead Orbit with these tools</h3>
          <div className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {TOOLS.map((t) => (
              <button
                key={t.key}
                type="button"
                onClick={() => setOpen(t)}
                data-testid={`connect-tool-${t.key}`}
                className="group flex items-center gap-3 rounded-xl border bg-background px-4 py-4 text-left transition hover:border-primary/50 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              >
                <span className="flex size-10 shrink-0 items-center justify-center rounded-lg border bg-white text-[#0b0b14] dark:bg-white/[0.06] dark:text-white">
                  <t.icon className="size-5" />
                </span>
                <span className="min-w-0">
                  <span className="block font-medium">{t.name}</span>
                  <span className="block text-xs leading-snug text-muted-foreground">{t.tag}</span>
                </span>
              </button>
            ))}
          </div>
          <p className="mt-6 text-center text-sm text-muted-foreground">
            Read contacts, deals, tasks and bookings, and save contacts, notes, tasks and deals, with your permissions. It never sends messages or spends your
            wallet.{' '}
            <Link to="/products/claude" className="group inline-flex items-center gap-1 font-medium text-primary">
              How it works <ArrowRight className="size-3.5 transition-transform group-hover:translate-x-0.5" aria-hidden />
            </Link>
          </p>
        </div>
      </Reveal>
      {open && <ToolDialog tool={open} onClose={() => setOpen(null)} />}
    </Section>
  )
}
