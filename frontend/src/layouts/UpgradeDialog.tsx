import { useEffect, useState } from 'react'
import { Check, Sparkles } from 'lucide-react'
import { setPlanPromptListener, type PlanPrompt } from '@/api/client'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'

/** What Pro adds, in the words of the pricing page (the backend's Pro feature list). */
const PRO_HIGHLIGHTS = [
  'Unlimited automation workflows',
  'Lead scoring and automatic lead assignment',
  'Up to 20 deal pipelines',
  'Prospect finder, AI agents and Slack',
  'Multi-step forms and unlimited chatbot knowledge',
  'Email subject A/B tests that send the winner',
  'No Lead Orbit branding on forms and chat',
  'REST API and webhooks',
  'Sales rep role: reps see only their own leads',
  '20% off usage, including AI',
]

/**
 * Shown whenever the API refuses an action because of the plan: a Pro-only feature (PLAN_FEATURE) or a Starter
 * limit reached (PLAN_LIMIT). Features stay visible on Starter; trying one opens this instead of an error toast.
 */
export function UpgradeDialog({ onUpgrade }: { onUpgrade: (() => void) | null }) {
  const [prompt, setPrompt] = useState<PlanPrompt | null>(null)

  useEffect(() => {
    setPlanPromptListener((p) => setPrompt(p))
    return () => setPlanPromptListener(null)
  }, [])

  const feature = prompt?.code === 'PLAN_FEATURE'
  const title = feature
    ? `${prompt?.label ?? 'This feature'} is a Pro feature`
    : `You've reached your plan's limit${prompt?.label ? ` for ${prompt.label.toLowerCase()}` : ''}`

  return (
    <Dialog open={prompt !== null} onOpenChange={(o) => !o && setPrompt(null)}>
      <DialogContent className="max-w-md overflow-hidden p-0">
        <div className="bg-gradient-to-br from-indigo-600 to-violet-700 px-6 pb-5 pt-6 text-white">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-white/15 px-2.5 py-1 text-xs font-semibold">
            <Sparkles className="size-3.5" /> Lead Orbit Pro
          </span>
          <DialogHeader className="mt-3 text-left">
            <DialogTitle className="text-lg font-semibold leading-snug text-white">{title}</DialogTitle>
            <DialogDescription className="text-sm text-white/80">{prompt?.message}</DialogDescription>
          </DialogHeader>
        </div>
        <div className="px-6 pt-1">
          <p className="text-sm font-medium">Upgrade to Pro to unlock:</p>
          <ul className="mt-3 space-y-2">
            {PRO_HIGHLIGHTS.map((h) => (
              <li key={h} className="flex items-start gap-2 text-sm text-muted-foreground">
                <Check className="mt-0.5 size-4 shrink-0 text-emerald-600" />
                {h}
              </li>
            ))}
          </ul>
        </div>
        <DialogFooter className="border-t bg-muted/40 px-6 py-4">
          <Button variant="ghost" onClick={() => setPrompt(null)}>
            Not now
          </Button>
          {onUpgrade && (
            <Button
              onClick={() => {
                setPrompt(null)
                onUpgrade()
              }}
            >
              <Sparkles className="size-4" /> See Pro plan
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
