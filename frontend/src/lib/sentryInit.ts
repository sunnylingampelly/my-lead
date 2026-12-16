/** Loaded lazily by errorTracking.ts only when VITE_SENTRY_DSN is set. Named imports keep the chunk small. */
import { browserTracingIntegration, init, setTag } from '@sentry/react'

export { browserTracingIntegration, init, setTag }
