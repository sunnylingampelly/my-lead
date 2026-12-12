/** Platform admin > Website assistant: Lead Orbit's own chatbot on leadorbit.si. /admin/assistant sets it up and opens
 * /admin/assistant/:appId/:botId, which shows its figures and built-in knowledge above the full chatbot editor
 * (training, behaviour, lead capture, widget, test chat). */
import { useEffect, useState } from 'react'
import { Link, Navigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { BookOpen, Bot, CircleHelp, Inbox, MessagesSquare, RefreshCw, Sparkles, Users } from 'lucide-react'
import { chatApi, cqk } from '@/api/chat'
import { errorMessage } from '@/api/client'
import { siteAssistantApi } from '@/api/siteAssistant'
import { ErrorState, FullPageSpinner } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Badge } from '@/components/ui/misc'
import { StatCard } from '@/components/audience'
import { useUser } from '@/hooks/useAuth'
import { timeAgo } from '@/lib/utils'
import { ChatBotEditorPage } from '@/modules/chat/BotsPages'

const KEY = ['admin', 'site-assistant'] as const

function useSiteAssistant() {
  return useQuery({ queryKey: KEY, queryFn: siteAssistantApi.get, staleTime: 60_000 })
}

/** /admin/assistant: set up (first time) and open the assistant. */
export function SiteAssistantEntry() {
  const user = useUser()
  const qc = useQueryClient()
  const q = useSiteAssistant()
  useEffect(() => {
    // The first visit makes this super admin an owner of the internal workspace: reload their organizations.
    if (q.data) void qc.invalidateQueries({ queryKey: ['orgs'] })
  }, [q.data, qc])
  if (user.platform_role !== 'super_admin') return <Navigate to="/admin" replace />
  if (q.isLoading) return <FullPageSpinner />
  if (q.isError || !q.data) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  return <Navigate to={`/admin/assistant/${q.data.application_id}/${q.data.bot_id}`} replace />
}

/** /admin/assistant/:appId/:botId */
export function SiteAssistantPage() {
  const user = useUser()
  const { appId = '', botId = '' } = useParams()
  const qc = useQueryClient()
  const q = useSiteAssistant()
  // The same query as the editor below, so Publish / Unpublish show here at once.
  const bot = useQuery({ queryKey: cqk.bot(appId, botId), queryFn: () => chatApi(appId).bot(botId), enabled: !!appId && !!botId })
  const live = (bot.data?.status ?? q.data?.status) === 'live'
  const [busy, setBusy] = useState(false)
  if (user.platform_role !== 'super_admin') return <Navigate to="/admin" replace />
  const a = q.data
  const resync = async () => {
    setBusy(true)
    try {
      const r = await siteAssistantApi.sync()
      qc.setQueryData(KEY, r)
      const n = r.sync.added + r.sync.updated + r.sync.removed
      toast.success(n ? `Built-in knowledge updated (${n} change${n === 1 ? '' : 's'})` : 'Built-in knowledge is already up to date')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-6">
      <Card className="space-y-5 p-5" data-testid="site-assistant-overview">
        <div className="flex flex-wrap items-start gap-3">
          <span className="flex size-10 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-violet-600 text-white">
            <Bot className="size-5" />
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-lg font-semibold">Website assistant</h1>
              {a && <Badge variant={live ? 'success' : 'secondary'}>{live ? 'Live on leadorbit.si' : 'Draft: not on the website yet'}</Badge>}
            </div>
            <p className="text-sm text-muted-foreground">
              Lead Orbit’s own chatbot for website visitors. It answers from the built-in Lead Orbit knowledge below (products and live prices, updated automatically) plus anything you add under
              Training. Publish it to show it on the marketing site; there is no install code to copy. Its leads go to the internal “Lead Orbit (website)” workspace.
            </p>
          </div>
        </div>
        {a && !a.ai_configured && (
          <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong">
            The server has no OpenRouter key, so replies are simulated (matched from the knowledge, no AI). Add OPENROUTER_API_KEY for real answers.
          </p>
        )}
        {a && (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Conversations, 30 days" value={String(a.last_30_days.conversations)} icon={MessagesSquare} />
            <StatCard label="Leads captured, 30 days" value={String(a.last_30_days.leads)} icon={Users} />
            <StatCard label="Unanswered questions" value={String(a.unanswered)} icon={CircleHelp} hint={a.unanswered ? 'Teach it the answers' : 'None waiting'} />
            <StatCard label="AI cost, 30 days" value={`$${a.last_30_days.ai_cost_usd.toFixed(2)}`} icon={Sparkles} hint="Model cost, not charged to any wallet" />
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" asChild>
            <Link to={`/apps/${appId}/chat/inbox`}>
              <Inbox /> Conversations
            </Link>
          </Button>
          <Button variant="outline" size="sm" asChild>
            <Link to={`/apps/${appId}/crm/leads`}>
              <Users /> Leads
            </Link>
          </Button>
          <Button variant="outline" size="sm" asChild>
            <Link to={`/apps/${appId}/chat`}>
              <CircleHelp /> Unanswered questions and analytics
            </Link>
          </Button>
        </div>
        {a && (
          <div className="rounded-lg border bg-muted/30 p-3">
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <BookOpen className="size-4 text-muted-foreground" />
              <span className="text-sm font-medium">Built-in Lead Orbit knowledge</span>
              <span className="text-xs text-muted-foreground">{a.builtin_knowledge.length} sources, kept up to date automatically</span>
              <Button variant="ghost" size="sm" className="ml-auto" loading={busy} onClick={() => void resync()} data-testid="site-assistant-sync">
                <RefreshCw /> Refresh now
              </Button>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {a.builtin_knowledge.map((k) => (
                <span key={k.title} className="rounded-full border bg-background px-2.5 py-1 text-xs" title={k.synced_at ? `Updated ${timeAgo(k.synced_at)}` : undefined}>
                  {k.title.replace('Lead Orbit · ', '')}
                </span>
              ))}
            </div>
          </div>
        )}
      </Card>
      <ChatBotEditorPage />
    </div>
  )
}
