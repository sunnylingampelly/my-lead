/**
 * What real Lead Orbit customers said, for the home page's testimonial section (home/Testimonials.tsx).
 * Only real, attributable quotes and real figures from our own data: the section stays hidden while QUOTES is empty,
 * and the stats and rating rows are hidden while theirs are empty. Get the customer's OK before adding a quote.
 */
export interface Quote {
  text: string
  name: string
  role: string // "Founder · Company"
  stars: 1 | 2 | 3 | 4 | 5
  avatar?: string // a path under /public, e.g. /testimonials/name.jpg
}

export interface Stat {
  value: string // "12,000+"
  label: string // "Leads captured"
  hint?: string // "every month"
}

export interface Rating {
  site: 'G2' | 'Trustpilot' | 'Google' | 'Capterra'
  score: string // "4.8"
  count: number
  url?: string
}

export const HEADLINE = { lead: 'Trusted by', strong: 'growing businesses and agencies', rest: 'across India and beyond' }
export const STATS: Stat[] = []
export const QUOTES: Quote[] = []
export const RATINGS: Rating[] = []
