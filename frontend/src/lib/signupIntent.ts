/** "I run an agency" from sign-up (or the /agencies page), remembered through email verification and organization
 * setup so the new organization ends on the Agency plan picker instead of the industry setup pack. */
const KEY = 'lo_agency_signup'

export const agencySignup = {
  set: (on: boolean) => {
    try {
      if (on) localStorage.setItem(KEY, '1')
      else localStorage.removeItem(KEY)
    } catch {
      /* storage off: the person picks the Agency plan from Billing themselves */
    }
  },
  get: (): boolean => {
    try {
      return localStorage.getItem(KEY) === '1'
    } catch {
      return false
    }
  },
}
