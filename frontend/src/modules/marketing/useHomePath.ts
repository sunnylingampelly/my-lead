import { useAuth } from '@/hooks/useAuth'
import { onSite } from '@/lib/hosts'

/**
 * "/" is the workspace for signed-in people, so links to home-page sections use /welcome for them; on the
 * website host of a split setup (lib/hosts.ts) "/" is always the home page.
 */
export function useHomePath() {
  const { status } = useAuth()
  return status === 'authenticated' && !onSite() ? '/welcome' : '/'
}
