import type { ComponentType } from 'react'
import type { ProductSlug } from '../products'
import { AiTeamDemo } from './AiTeamDemo'
import { AnalyticsDemo } from './AnalyticsDemo'
import { AutomationDemo } from './AutomationDemo'
import { BookingDemo } from './BookingDemo'
import { ChatDemo } from './ChatDemo'
import { ClaudeDemo } from './ClaudeDemo'
import { CrmDemo } from './CrmDemo'
import { EmailDemo } from './EmailDemo'
import { FormDemo } from './FormDemo'
import { LeadSourcesDemo } from './LeadSourcesDemo'
import { ProspectDemo } from './ProspectDemo'
import { VoiceDemo } from './VoiceDemo'
import { WhatsAppDemo } from './WhatsAppDemo'

export { AiTeamDemo, AnalyticsDemo, AutomationDemo, BookingDemo, ChatDemo, ClaudeDemo, CrmDemo, EmailDemo, FormDemo, LeadSourcesDemo, ProspectDemo, VoiceDemo, WhatsAppDemo }

/** The interactive demo shown on each product page. */
export const DEMOS: Record<ProductSlug, ComponentType<{ className?: string }>> = {
  'lead-forms': FormDemo,
  'lead-sources': LeadSourcesDemo,
  chatbot: ChatDemo,
  email: EmailDemo,
  whatsapp: WhatsAppDemo,
  voice: VoiceDemo,
  crm: CrmDemo,
  'booking-pages': BookingDemo,
  'prospect-finder': ProspectDemo,
  automation: AutomationDemo,
  analytics: AnalyticsDemo,
  'ai-team': AiTeamDemo,
  claude: ClaudeDemo,
}
