/** Booking pages (appointment scheduling) and bookings. */

export type LocationType = 'phone' | 'video' | 'in_person' | 'google_meet' | 'teams' | 'zoom' | 'orbit_meet'
export type BookingStatus = 'confirmed' | 'cancelled' | 'rescheduled' | 'no_show' | 'completed'

export interface TimeRange {
  start: string
  end: string
}

/** Weekday "0" (Monday) … "6" (Sunday) → open ranges, in the application's timezone. */
export type WeeklyHours = Record<string, TimeRange[]>

export interface DateOverride {
  date: string
  host_id: string | null
  ranges: TimeRange[]
  label?: string | null
}

export interface CustomQuestion {
  id?: string | null
  label: string
  type: 'text' | 'textarea' | 'select'
  required: boolean
  options: string[]
}

export interface BookingQuestions {
  email: 'required' | 'optional'
  phone: 'required' | 'optional' | 'hidden'
  custom: CustomQuestion[]
  /** An optional, never pre-ticked checkbox asking for consent to marketing emails (recorded in the consent ledger). */
  marketing_consent?: { enabled: boolean; text: string }
}

export interface BookingEmbed {
  hosted_url: string
  iframe_url: string
  script_url: string
  inline: string
  popup: string
}

export interface BookingPage {
  id: string
  public_id: string
  slug: string
  name: string
  description: string | null
  duration_minutes: number
  slot_interval_minutes: number | null
  location_type: LocationType
  location_value: string | null
  host_ids: string[]
  availability: Record<string, WeeklyHours>
  overrides: DateOverride[]
  buffer_before_minutes: number
  buffer_after_minutes: number
  min_notice_minutes: number
  max_days_ahead: number
  max_per_day: number | null
  questions: BookingQuestions
  confirmation_message: string | null
  color: string
  enabled: boolean
  /** INR, paid by UPI after booking; null = free. */
  price: number | null
  timezone: string
  branding: boolean
  embed: BookingEmbed
  upcoming_count: number
  last_booked_at: string | null
  created_at: string
  updated_at: string
}

export type BookingPageUpdate = Partial<
  Pick<
    BookingPage,
    | 'name'
    | 'slug'
    | 'description'
    | 'duration_minutes'
    | 'slot_interval_minutes'
    | 'location_type'
    | 'location_value'
    | 'host_ids'
    | 'availability'
    | 'overrides'
    | 'buffer_before_minutes'
    | 'buffer_after_minutes'
    | 'min_notice_minutes'
    | 'max_days_ahead'
    | 'max_per_day'
    | 'questions'
    | 'confirmation_message'
    | 'color'
    | 'enabled'
    | 'price'
  >
>

export interface BookingHost {
  id: string
  full_name: string | null
  email: string
  /** The host's Google Calendar; null when calendar sync isn't set up on this server. */
  calendar: 'connected' | 'revoked' | 'not_connected' | null
  /** Which calendar the host connected (Google or Outlook). */
  calendar_provider?: 'google' | 'microsoft' | null
  /** Zoom connected; null when Zoom isn't set up on this server. */
  zoom?: boolean | null
}

export interface BookingMeta {
  hosts: BookingHost[]
  /** Google Calendar sync is available (the server has a Google OAuth client). */
  calendar_sync: boolean
  /** Online meeting locations this server can make links for. */
  meeting_providers?: { google_meet: boolean; teams: boolean; zoom: boolean }
  timezone: string
  usage: { used: number; limit: number | null }
  round_robin: boolean
  branding: boolean
  booking_url_base: string
}

export interface Booking {
  id: string
  page_id: string
  page_name: string | null
  contact_id: string | null
  host_id: string | null
  host_name: string | null
  start_at: string
  end_at: string
  status: BookingStatus
  name: string
  email: string | null
  phone: string | null
  answers: Record<string, { label: string; value: string }>
  visitor_timezone: string | null
  cancel_reason: string | null
  cancelled_by: string | null
  rescheduled_from_id: string | null
  rescheduled_to_id: string | null
  /** The Google Meet link made with the host's calendar event. */
  meeting_url: string | null
  payment: BookingPayment | null
  created_at: string
}

export interface BookingPayment {
  id: string
  amount: number
  status: 'pending' | 'claimed' | 'paid' | 'cancelled'
  reference: string | null
  url: string
  paid_at: string | null
}

export interface BookingFilters {
  when?: 'upcoming' | 'past' | 'all'
  status?: BookingStatus
  page_id?: string
  host_id?: string
  contact_id?: string
}
