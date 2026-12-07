import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import { CalendarCheck, CalendarX } from 'lucide-react'
import { calendarApi, calendarKeys, useCalendarChoices, useCalendarStatus, type CalendarStatus } from '@/api/calendar'
import { errorMessage } from '@/api/client'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Field, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Switch } from '@/modules/forms/ui'

const RESULTS: Record<string, [ok: boolean, message: string]> = {
  connected: [true, 'Google Calendar connected'],
  cancelled: [false, 'Google Calendar was not connected'],
  missing_scopes: [false, 'Lead Orbit needs permission to see when you are busy and to add events. Connect again and leave both boxes ticked.'],
  invalid_state: [false, 'That connection link expired or was opened in another browser. Please try again.'],
  error: [false, "Couldn't connect Google Calendar. Please try again."],
}

/** Account → Calendar: connect your own Google Calendar so booking pages skip times you're busy and new bookings
 * appear in your calendar. Hidden when the server has no Google OAuth client set up. */
export function CalendarCard() {
  const qc = useQueryClient()
  const status = useCalendarStatus()
  const [params, setParams] = useSearchParams()
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const s = status.data
  const choices = useCalendarChoices(!!s?.connected && s.can_list_calendars)

  // Back from Google's consent screen: /account?calendar=<result>#calendar
  const result = params.get('calendar')
  useEffect(() => {
    if (!result) return
    const r = RESULTS[result] ?? RESULTS.error
    if (r[0]) toast.success(r[1])
    else toast.error(r[1])
    const next = new URLSearchParams(params)
    next.delete('calendar')
    setParams(next, { replace: true })
    void qc.invalidateQueries({ queryKey: calendarKeys.status })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result])

  const loaded = !!s?.configured
  useEffect(() => {
    if (loaded && window.location.hash === '#calendar') document.getElementById('calendar')?.scrollIntoView({ behavior: 'smooth' })
  }, [loaded])

  if (status.isLoading) return null
  if (status.isError) {
    return (
      <Card id="calendar">
        <CardHeader>
          <CardTitle>Calendar</CardTitle>
        </CardHeader>
        <ErrorState error={status.error} onRetry={() => status.refetch()} />
      </Card>
    )
  }
  if (!s?.configured) return null

  const connect = async () => {
    setBusy(true)
    try {
      const { url } = await calendarApi.connect()
      window.location.assign(url)
    } catch (e) {
      toast.error(errorMessage(e))
      setBusy(false)
    }
  }

  const save = async (body: { calendar_id?: string; check_conflicts?: boolean }) => {
    setBusy(true)
    try {
      qc.setQueryData<CalendarStatus>(calendarKeys.status, await calendarApi.update(body))
      toast.success('Calendar settings saved')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const disconnect = async () => {
    setBusy(true)
    try {
      await calendarApi.disconnect()
      await qc.invalidateQueries({ queryKey: calendarKeys.status })
      qc.removeQueries({ queryKey: calendarKeys.calendars })
      setConfirm(false)
      toast.success('Google Calendar disconnected')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card id="calendar" data-testid="calendar-card">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Calendar
          {s.connected ? (
            <Badge variant="success">Connected</Badge>
          ) : s.status === 'revoked' ? (
            <Badge variant="warning">Needs reconnecting</Badge>
          ) : (
            <Badge variant="secondary">Not connected</Badge>
          )}
        </CardTitle>
        <CardDescription>
          Connect your Google Calendar so your booking pages only offer times you&apos;re free, and every booking with you is
          added to your calendar. Google doesn&apos;t email the visitor: Lead Orbit already sends their confirmation.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {s.status === 'revoked' && (
          <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong" data-testid="calendar-revoked">
            Lead Orbit can no longer reach your Google Calendar (access was removed or expired). Reconnect it to keep bookings in sync.
          </p>
        )}
        {s.connected ? (
          <>
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex size-8 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                <CalendarCheck className="size-4" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-sm font-medium">Google Calendar</div>
                <div className="truncate text-xs text-muted-foreground">{s.account_email ?? 'Connected'}</div>
              </div>
              <Button size="sm" variant="outline" onClick={() => setConfirm(true)} disabled={busy} data-testid="calendar-disconnect">
                Disconnect
              </Button>
            </div>
            <Field label="Add new bookings to" htmlFor="cal-target" hint={s.can_list_calendars ? undefined : 'Reconnect to choose another calendar.'}>
              {choices.isLoading ? (
                <LoadingRows rows={1} />
              ) : (
                <Select
                  id="cal-target"
                  value={s.calendar_id ?? 'primary'}
                  disabled={busy || !s.can_list_calendars || choices.isError}
                  onChange={(e) => void save({ calendar_id: e.target.value })}
                >
                  {(choices.data ?? [{ id: s.calendar_id ?? 'primary', name: s.calendar_name ?? 'Primary calendar', primary: true }]).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Switch
              id="cal-conflicts"
              checked={s.check_conflicts}
              disabled={busy}
              onChange={(v) => void save({ check_conflicts: v })}
              label="Check for conflicts"
              hint="Times you're busy in Google Calendar aren't offered on your booking pages."
            />
            {s.last_error && <p className="text-xs text-muted-foreground">Last problem talking to Google: {s.last_error}</p>}
          </>
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex size-8 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
              <CalendarX className="size-4" />
            </div>
            <div className="min-w-0 flex-1 text-sm text-muted-foreground">
              You&apos;ll be asked to let Lead Orbit see when you&apos;re busy and add booking events. It never reads your event details.
            </div>
            <Button size="sm" loading={busy} onClick={() => void connect()} data-testid="calendar-connect">
              {s.status === 'revoked' ? 'Reconnect Google Calendar' : 'Connect Google Calendar'}
            </Button>
          </div>
        )}
      </CardContent>
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title="Disconnect Google Calendar?"
        description="Booking pages will stop checking your Google Calendar and new bookings won't be added to it. Events already added stay in your calendar."
        confirmLabel="Disconnect"
        destructive
        loading={busy}
        onConfirm={() => void disconnect()}
      />
    </Card>
  )
}
