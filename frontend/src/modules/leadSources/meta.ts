import { Building, Building2, Globe, Home, MapPin, Megaphone, Store, Zap, type LucideIcon } from 'lucide-react'
import { FacebookIcon } from '@/components/icons/FacebookIcon'
import type { LeadSourceKind } from '@/types/leadSources'

export interface KindMeta {
  name: string
  blurb: string
  icon: LucideIcon
  /** Short setup steps shown next to the webhook URL. */
  steps: string[]
}

const portal = (name: string): string[] => [
  `Copy the webhook URL below and send it to your ${name} account manager (relationship manager).`,
  `Ask them to push your ${name} leads to this URL. Most portals send name, mobile, email, city and the property or requirement.`,
  'When the first lead arrives it shows under Recent leads. Adjust the field mapping if something lands in the note instead of the right field.',
]

export const KIND_META: Record<LeadSourceKind, KindMeta> = {
  facebook: {
    name: 'Facebook & Instagram lead ads',
    blurb: 'Leads from your Facebook and Instagram lead ad forms, the moment they arrive',
    icon: FacebookIcon,
    steps: [
      'Click “Connect with Facebook” and sign in with an account that manages your Facebook Page.',
      'Choose the Page your lead ads run on. Instagram lead ads come through the Facebook Page they are linked to.',
      'New leads arrive within seconds. Choose which lead forms to accept, and fetch the last 7 days to bring in recent leads.',
    ],
  },
  justdial: { name: 'JustDial', blurb: 'Enquiries from your JustDial listing', icon: MapPin, steps: portal('JustDial') },
  indiamart: {
    name: 'IndiaMART',
    blurb: 'Buy leads and enquiries from IndiaMART',
    icon: Store,
    steps: [
      'Copy the webhook URL below.',
      'In your IndiaMART seller account, open the CRM integration (Push API) settings and paste the URL, or send it to your IndiaMART account manager.',
      'IndiaMART’s format is read automatically: sender name, mobile, email, company, city and the enquiry message.',
      'Can’t set up push? Use “Pull from IndiaMART” below with your Lead Manager CRM key instead.',
    ],
  },
  '99acres': { name: '99acres', blurb: 'Property enquiries from 99acres', icon: Building, steps: portal('99acres') },
  magicbricks: { name: 'MagicBricks', blurb: 'Property enquiries from MagicBricks', icon: Building2, steps: portal('MagicBricks') },
  housing: { name: 'Housing.com', blurb: 'Property enquiries from Housing.com', icon: Home, steps: portal('Housing.com') },
  google_ads: {
    name: 'Google Ads lead form',
    blurb: 'Leads from lead form assets in Google Ads',
    icon: Megaphone,
    steps: [
      'In Google Ads, open the campaign’s lead form asset and go to Lead delivery options (webhook integration).',
      'Paste the webhook URL and the key below into the Webhook URL and Key fields, then save.',
      'Click “Send test data” in Google Ads: the test lead appears under Recent leads within a few seconds.',
    ],
  },
  zapier: {
    name: 'Zapier or Make',
    blurb: 'Typeform, Google Sheets and 5,000+ other apps',
    icon: Zap,
    steps: [
      'Zapier: add a “Webhooks by Zapier” action with the POST event. Make: add an HTTP “Make a request” module with method POST.',
      'Paste the webhook URL, send the data as JSON (or form fields) and map fields such as name, email, phone and message.',
      'Test the step: the lead appears under Recent leads. Field names are matched automatically; map any others below.',
    ],
  },
  generic: {
    name: 'Website or other',
    blurb: 'Your own website forms, a CRM or any app that can call a URL',
    icon: Globe,
    steps: [
      'Point your website form (or your server) at the webhook URL with method POST.',
      'Send JSON or ordinary form fields, for example name, email, phone, city and message. GET with the fields in the query string works too.',
      'Each lead needs an email address or a phone number. Anything else goes to a matching custom field or to a note on the contact.',
    ],
  },
}

export const KIND_ORDER: LeadSourceKind[] = ['facebook', 'justdial', 'indiamart', '99acres', 'magicbricks', 'housing', 'google_ads', 'zapier', 'generic']

export const TARGET_LABEL: Record<string, string> = {
  full_name: 'Full name',
  first_name: 'First name',
  last_name: 'Last name',
  email: 'Email',
  phone: 'Phone',
  company: 'Company',
  city: 'City',
  state: 'State / region',
  country: 'Country',
  postal_code: 'PIN / postal code',
  message: 'Message (added as a note)',
  tag: 'Tag (the value becomes a tag)',
  note: 'Add to the note',
  ignore: 'Ignore',
}

/** Field names compare like the server does: lower case, punctuation and spaces as underscores. */
export function normKey(k: string): string {
  return k
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9.]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 80)
}

/** Field names in a received payload (Google Ads columns, IndiaMART's RESPONSE wrapper, or top-level keys). */
export function payloadKeys(p: unknown): string[] {
  if (!p || typeof p !== 'object' || Array.isArray(p)) return []
  const o = p as Record<string, unknown>
  if (Array.isArray(o.user_column_data)) {
    return o.user_column_data
      .map((c) => (c && typeof c === 'object' ? String((c as Record<string, unknown>).column_id ?? '') : ''))
      .filter(Boolean)
      .map(normKey)
  }
  const inner = o.RESPONSE && typeof o.RESPONSE === 'object' && !Array.isArray(o.RESPONSE) ? (o.RESPONSE as Record<string, unknown>) : o
  return Object.keys(inner)
    .filter((k) => !k.startsWith('_') && (inner[k] === null || typeof inner[k] !== 'object'))
    .map(normKey)
    .filter(Boolean)
}
