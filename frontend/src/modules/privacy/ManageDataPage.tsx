/** Public "Manage my data" page (/privacy/:key), no login: a person verifies their email with a one-time code and can
 * see what a business holds about them, download a copy, withdraw consent per purpose and make requests
 * (DPDP Act 2023 sections 11 to 14; DPDP Rules 2025, rule 14). */
import { useEffect, useRef, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { CheckCircle2, Download, ShieldCheck } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { portalApi, type PortalInfo, type PortalSummary } from '@/api/dpdp'
import { Button } from '@/components/ui/button'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { formatDate } from '@/lib/utils'
import { whiteLabel } from '@/lib/brand'

const STORE = 'lo-privacy-session'

export function ManageDataPage() {
  const { key = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const api = portalApi(key)
  const [info, setInfo] = useState<PortalInfo | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [session, setSession] = useState<string | null>(() => sessionStorage.getItem(`${STORE}:${key}`))
  const [identifier, setIdentifier] = useState('')
  const [verification, setVerification] = useState<string | null>(params.get('v'))
  const [code, setCode] = useState(params.get('code') ?? '')
  const [message, setMessage] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const autoRan = useRef(false)

  useEffect(() => {
    portalApi(key).info().then(setInfo).catch((e) => setError(errorMessage(e)))
  }, [key])

  const saveSession = (s: string | null) => {
    if (s) sessionStorage.setItem(`${STORE}:${key}`, s)
    else sessionStorage.removeItem(`${STORE}:${key}`)
    setSession(s)
  }

  const verify = async (vid: string, c: string) => {
    setBusy(true)
    setMessage(null)
    try {
      const r = await api.verify(vid, c)
      saveSession(r.session)
      setParams({}, { replace: true })
    } catch (e) {
      setMessage(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    // The link in the email carries the code: verify straight away.
    const v = params.get('v'), c = params.get('code')
    if (!autoRan.current && v && c && !session) {
      autoRan.current = true
      void verify(v, c)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const start = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setMessage(null)
    try {
      const r = await api.start(identifier)
      setVerification(r.verification_id)
      setMessage(r.message)
    } catch (err) {
      setMessage(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  if (error) return <Shell><p className="text-sm text-muted-foreground">{error}</p></Shell>
  if (!info) return <Shell><div className="mx-auto size-6 animate-spin rounded-full border-2 border-primary border-t-transparent" /></Shell>

  return (
    <Shell>
      <div className="flex items-center gap-2 text-sm font-medium text-primary"><ShieldCheck className="size-4" /> Manage my data</div>
      <h1 className="mt-2 text-2xl font-semibold tracking-tight">{info.business}</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        See the personal data {info.business} holds about you, download a copy, withdraw consent, or ask for a
        correction or erasure.
        {info.notice_url && <> Read the <a className="text-primary underline" href={info.notice_url} target="_blank" rel="noopener noreferrer">privacy notice</a>.</>}
      </p>
      {info.notice_text && <p className="mt-2 text-sm text-muted-foreground">{info.notice_text}</p>}

      {session ? (
        <Dashboard api={api} info={info} session={session} onExpired={() => saveSession(null)} />
      ) : (
        <div className="mt-6 space-y-4">
          <form onSubmit={start} className="space-y-3">
            <Field label="Your email address or phone number" htmlFor="pm-id">
              <Input id="pm-id" required maxLength={320} value={identifier} onChange={(e) => setIdentifier(e.target.value)} autoComplete="email" />
            </Field>
            <Button type="submit" disabled={busy || identifier.trim().length < 3}>Email me a code</Button>
          </form>
          {verification && (
            <form onSubmit={(e) => { e.preventDefault(); void verify(verification, code) }} className="space-y-3 border-t pt-4">
              <Field label="6-digit code" htmlFor="pm-code">
                <Input id="pm-code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.trim())} />
              </Field>
              <Button type="submit" disabled={busy || code.length !== 6}>Verify</Button>
            </form>
          )}
          {message && <p className="text-sm text-muted-foreground" role="status">{message}</p>}
          <p className="text-xs text-muted-foreground">
            We send codes by email only. If you gave {info.business} just a phone number,
            {info.contact_email ? <> write to <a className="text-primary underline" href={`mailto:${info.contact_email}`}>{info.contact_email}</a>.</> : ' contact them directly.'}
          </p>
        </div>
      )}
      <Footer info={info} />
    </Shell>
  )
}

function Dashboard({ api, info, session, onExpired }: { api: ReturnType<typeof portalApi>; info: PortalInfo; session: string; onExpired: () => void }) {
  const [data, setData] = useState<PortalSummary | null>(null)
  const [busy, setBusy] = useState(false)
  const [kind, setKind] = useState<string>(info.request_kinds[0]?.key ?? 'correction')
  const [text, setText] = useState('')
  const [notice, setNotice] = useState<string | null>(null)

  const fail = (e: unknown) => {
    const m = errorMessage(e)
    if (/session/i.test(m)) onExpired()
    setNotice(m)
  }
  const load = () => api.me(session).then(setData).catch(fail)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void load() }, [session])

  const download = async () => {
    try {
      const blob = await api.exportBlob(session)
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = 'my-data.json'
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
      void load()
    } catch (e) {
      fail(e)
    }
  }
  const withdraw = async (purpose: PortalSummary['consents'][number]['purpose']) => {
    setBusy(true)
    try {
      await api.withdraw(session, purpose)
      setNotice('Done. Your consent has been withdrawn.')
      await load()
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }
  const send = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const r = await api.request(session, kind, text)
      setText('')
      setNotice(`Request received. ${info.business} will respond by ${formatDate(r.due_at)}.`)
      await load()
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }
  if (!data) return <div className="mt-6"><div className="mx-auto size-6 animate-spin rounded-full border-2 border-primary border-t-transparent" />{notice && <p className="mt-3 text-sm">{notice}</p>}</div>

  return (
    <div className="mt-6 space-y-6 text-sm">
      {notice && <p className="flex items-center gap-2 rounded-md border bg-muted/40 p-3" role="status"><CheckCircle2 className="size-4 text-success-strong" /> {notice}</p>}
      <section>
        <h2 className="mb-2 font-semibold">Your details</h2>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
          {[...data.profile, ...data.custom_fields.map((f) => ({ label: f.label, value: String(f.value) }))].map((p) => (
            <div key={p.label} className="contents"><dt className="text-muted-foreground">{p.label}</dt><dd className="break-all">{p.value}</dd></div>
          ))}
        </dl>
        <ul className="mt-3 flex flex-wrap gap-2">
          {data.held.filter((h) => h.count > 0).map((h) => <li key={h.label}><Badge variant="secondary">{h.label}: {h.count}</Badge></li>)}
        </ul>
        <Button className="mt-3" variant="outline" size="sm" onClick={download} data-testid="download-my-data"><Download /> Download a copy (JSON)</Button>
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Your consent</h2>
        <ul className="divide-y rounded-md border">
          {data.consents.map((c) => (
            <li key={c.purpose} className="flex flex-wrap items-center gap-2 p-3">
              <span className="flex-1">{c.label}</span>
              <Badge variant={c.state === 'given' ? 'success' : 'secondary'}>{c.state === 'given' ? 'Given' : c.state === 'withdrawn' ? 'Withdrawn' : 'Not given'}</Badge>
              {c.state === 'given' && <Button size="sm" variant="outline" disabled={busy} onClick={() => withdraw(c.purpose)}>Withdraw</Button>}
            </li>
          ))}
        </ul>
        <p className="mt-1 text-xs text-muted-foreground">Withdrawing takes effect immediately.</p>
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Make a request</h2>
        <form onSubmit={send} className="space-y-3">
          <Field label="What would you like?" htmlFor="pm-kind">
            <Select id="pm-kind" value={kind} onChange={(e) => setKind(e.target.value)}>
              {info.request_kinds.map((k) => <option key={k.key} value={k.key}>{k.key === 'nomination' ? 'Nominate someone to act for me' : k.key === 'grievance' ? 'Raise a grievance' : k.key === 'erasure' ? 'Erase my data' : 'Correct or update my data'}</option>)}
            </Select>
          </Field>
          <Field label="Details" htmlFor="pm-text" hint={kind === 'erasure' ? 'Optional.' : 'Tell them what to change, who you nominate, or what went wrong.'}>
            <Textarea id="pm-text" rows={3} maxLength={5000} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
          <Button type="submit" disabled={busy || (kind !== 'erasure' && !text.trim())}>Send request</Button>
        </form>
        {data.requests.length > 0 && (
          <ul className="mt-3 space-y-1 text-muted-foreground">
            {data.requests.map((r) => <li key={r.id}>{r.kind_label} · {r.status.replace('_', ' ')} · {formatDate(r.created_at)}</li>)}
          </ul>
        )}
      </section>
    </div>
  )
}

function Footer({ info }: { info: PortalInfo }) {
  return (
    <p className="mt-8 border-t pt-4 text-xs text-muted-foreground">
      {info.contact_email && <>Questions about your data: {info.contact_name ? `${info.contact_name}, ` : ''}<a className="text-primary underline" href={`mailto:${info.contact_email}`}>{info.contact_email}</a>. </>}
      Requests are answered within {info.request_due_days} days. If you're not satisfied, you can complain to the Data Protection Board of India.
      {!whiteLabel() && <>{' '}Powered by Lead Orbit.</>}
    </p>
  )
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-full justify-center bg-background p-4 sm:p-8">
      <main className="w-full max-w-xl rounded-2xl border bg-card p-6 shadow-pop sm:p-8">{children}</main>
    </div>
  )
}
