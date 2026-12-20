/**
 * Extra quotes for the home page's "What our customers say" section (home/Testimonials.tsx), on top of the ones
 * customers write in the app and a super admin approves in Admin > Testimonials.
 * Only real, attributable quotes: get the customer's OK before adding one here.
 */
export interface Quote {
  text: string
  name: string
  role: string // "Founder · Company"
  stars: 1 | 2 | 3 | 4 | 5
}

export const QUOTES: Quote[] = []

/** Lead Orbit's "write a review" page on G2. The "Review us on G2" badge is hidden while this is empty. */
export const G2_REVIEW_URL = ''
