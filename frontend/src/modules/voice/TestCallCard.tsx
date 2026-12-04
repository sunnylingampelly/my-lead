/** Ring your own phone with the campaign's AI agent before launching, and watch the call as it happens. */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { FlaskConical, Loader2, PhoneCall, PhoneOff } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { type TestCallOut, voiceApi } from '@/api/voice'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { PhoneNumberInput } from '@/components/PhoneInput'
import { Field } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { formatMoney } from '@/lib/money'
import { browserCountry } from '@/lib/regions'
import { cn } from '@/lib/utils'

const PHONE_KEY = 'sc-test-call-phone'
const FINAL = ['completed', 'voicemail', 'no_answer', 'busy', 'failed', 'skipped']
const STATUS: Record<string, string> = {
  placing: 'Dialling…', dialing: 'Dialling…', ringing: 'Ringing…', in_progress: 'In conversation…', queued: 'Dialling…',
  completed: 'Call finished', voicemail: 'Went to voicemail: the agent hung up', no_answer: 'No answer', busy: 'Busy',
  failed: 'The call failed', skipped: 'Not called',
}

function readPhone() {
  try {
    return localStorage.getItem(PHONE_KEY) ?? ''
  } catch {
    return ''
  }
}

export function TestCallCard({ appId, campaignId, agentId, agentActive, price, flush }: {
  appId: string
  campaignId: string
  agentId: string | null | undefined
  agentActive: boolean
  price?: { per_minute: number; currency: string }
  flush: () => Promise<boolean>
}) {
  const qc = useQueryClient()
  const [phone, setPhone] = useState(readPhone)
  const [callId, setCallId] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const api = voiceApi(appId)
  const call = useQuery({
    queryKey: ['voice', appId, 'test-call', campaignId, callId],
    queryFn: () => api.getTestCall(campaignId, callId!),
    enabled: !!callId,
    // Poll while the call runs, then until its summary is written (or nothing more will come).
    refetchInterval: (q) => (q.state.data && FINAL.includes(q.state.data.status) && (q.state.data.summary_done || q.state.data.status !== 'completed') ? false : 2000),
  })
  const c: TestCallOut | undefined = call.data
  const done = !!c && FINAL.includes(c.status)
  useEffect(() => {
    if (done) void qc.invalidateQueries({ queryKey: ['billing'] }) // the call was charged to the wallet
  }, [done, qc])

  const start = async () => {
    setStarting(true)
    try {
      if (!(await flush())) return
      try {
        localStorage.setItem(PHONE_KEY, phone.trim())
      } catch {
        /* ignore */
      }
      const out = await api.test(campaignId, [phone.trim()])
      setCallId(out.calls[0]?.id ?? null)
      toast.success(out.calls[0]?.simulated ? 'Simulated test call placed' : 'Calling your phone now')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setStarting(false)
    }
  }

  return (
    <Card data-testid="test-call">
      <CardHeader>
        <CardTitle>Test call</CardTitle>
        <CardDescription>
          The AI agent calls your phone, exactly as your contacts will hear it.
          {price && <> Charged at {formatMoney(price.per_minute, price.currency)} per started minute from your wallet.</>}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {!agentId ? (
          <p className="text-sm text-muted-foreground">Choose an AI agent first.</p>
        ) : !agentActive ? (
          <p className="text-sm text-muted-foreground">
            Activate the agent to call your phone.{' '}
            <Link className="font-medium text-primary hover:underline" to={`/apps/${appId}/voice/agents/${agentId}`}>
              Open the agent
            </Link>
          </p>
        ) : (
          // The phone field gets its own full-width row (the card is narrow); the button sits below it.
          <div className="flex flex-col items-start gap-3">
            <Field label="Your phone number" htmlFor="test-phone" className="w-full">
              <PhoneNumberInput id="test-phone" value={phone} onChange={setPhone} defaultCountry={browserCountry() ?? 'IN'} />
            </Field>
            <Button onClick={start} disabled={!phone.trim() || starting || (!!c && !done)} data-testid="test-call-start">
              {starting ? <Loader2 className="animate-spin" /> : <PhoneCall />} {c ? 'Call again' : 'Call my phone'}
            </Button>
          </div>
        )}
        {c && (
          <div className="space-y-2 rounded-lg border bg-muted/30 p-3 text-sm" data-testid="test-call-status">
            <div className="flex items-center gap-2">
              {done ? (
                c.status === 'completed' ? <PhoneCall className="size-4 text-success-strong" /> : <PhoneOff className="size-4 text-muted-foreground" />
              ) : (
                <Loader2 className="size-4 animate-spin text-primary" />
              )}
              <span className={cn('font-medium', c.status === 'failed' && 'text-danger-strong')}>{STATUS[c.status] ?? c.status}</span>
              {c.simulated && <Badge variant="secondary">Simulated</Badge>}
              {done && c.duration_seconds > 0 && (
                <span className="ml-auto text-xs tabular-nums text-muted-foreground">
                  {Math.floor(c.duration_seconds / 60)}m {c.duration_seconds % 60}s{c.cost != null && price ? ` · ${formatMoney(c.cost, price.currency)}` : ''}
                </span>
              )}
            </div>
            {c.simulated && (
              <p className="text-xs text-warning-strong" data-testid="test-call-simulated-note">
                Simulation mode: your phone didn’t ring. This is a practice run of the conversation; real calls start once live calling is switched on.
              </p>
            )}
            {c.error && <p className="text-xs text-danger-strong">{c.error}</p>}
            {c.summary && <p className="text-xs text-muted-foreground" data-testid="test-call-summary">{c.summary}</p>}
            {done && c.status === 'completed' && !c.summary && !c.summary_done && <p className="text-xs text-muted-foreground">Writing the summary…</p>}
            {c.transcript.length > 0 && (
              <details className="text-xs">
                <summary className="cursor-pointer text-muted-foreground">Conversation ({c.transcript.length} lines)</summary>
                <ul className="mt-2 max-h-48 space-y-1 overflow-y-auto">
                  {c.transcript.map((t, i) => (
                    <li key={i}>
                      <span className="font-medium">{t.role === 'assistant' ? 'Agent' : 'You'}:</span> {t.text}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        )}
        {agentId && (
          <Link to={`/apps/${appId}/voice/agents/${agentId}`} className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline">
            <FlaskConical className="size-3.5" /> Or chat with the agent in your browser (free)
          </Link>
        )}
        <p className="text-[11px] text-muted-foreground">Up to 5 test calls an hour. Only call phones you own.</p>
      </CardContent>
    </Card>
  )
}
