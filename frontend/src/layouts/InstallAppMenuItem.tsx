import { Download, Smartphone } from 'lucide-react'
import { toast } from 'sonner'
import { DropdownMenuItem } from '@/components/ui/dropdown-menu'
import { useInstallApp } from '@/lib/pwa'
import { whiteLabel } from '@/lib/brand'

/** Profile menu: "Install app" where the browser supports it, the Home Screen steps on iPhone/iPad, else nothing. */
export function InstallAppMenuItem() {
  const { canPrompt, showIosHint, install } = useInstallApp()
  if (whiteLabel()) return null // the install manifest is Lead Orbit's; an agency's address has none
  if (canPrompt) {
    return (
      <DropdownMenuItem
        data-testid="install-app"
        onSelect={() => {
          void install().then((ok) => ok && toast.success('Lead Orbit is installed. Open it from your home screen or apps.'))
        }}
      >
        <Download /> Install app
      </DropdownMenuItem>
    )
  }
  if (showIosHint) {
    return (
      <DropdownMenuItem
        onSelect={() =>
          toast.info('Add Lead Orbit to your Home Screen', {
            description: 'In Safari, tap the Share button, then "Add to Home Screen". Open Lead Orbit from there to get push notifications.',
            duration: 12_000,
          })
        }
      >
        <Smartphone /> Add to Home Screen
      </DropdownMenuItem>
    )
  }
  return null
}
