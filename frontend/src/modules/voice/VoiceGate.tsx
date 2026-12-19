import type { ReactNode } from 'react'
import { PhoneCall } from 'lucide-react'
import { Card } from '@/components/ui/card'
import { EmptyState } from '@/components/page'
import { useWorkspace } from '@/hooks/useWorkspace'

/** AI calls are "coming soon" while the platform switch (VOICE_ENABLED) is off: every voice page shows this instead. */
export function VoiceGate({ children }: { children: ReactNode }) {
  const { app } = useWorkspace()
  if (app && !app.voice_enabled)
    return (
      <div className="mx-auto max-w-4xl">
        <Card>
          <EmptyState
            icon={PhoneCall}
            title="AI calls are coming soon"
            description="AI calling agents, call campaigns and the AI receptionist are on their way to Lead Orbit. We'll let you know when they're ready."
          />
        </Card>
      </div>
    )
  return <>{children}</>
}
