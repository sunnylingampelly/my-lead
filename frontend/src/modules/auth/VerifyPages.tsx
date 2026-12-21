import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import { CheckCircle2, MailCheck, XCircle } from 'lucide-react'
import { AuthLayout } from '@/layouts/AuthLayout'
import { Button } from '@/components/ui/button'
import { authApi, userApi } from '@/api/services'
import { errorMessage } from '@/api/client'
import { useAuth } from '@/hooks/useAuth'
import { DevMailboxHint } from '@/modules/dev/DevMailboxHint'
import { productName } from '@/lib/brand'

const RESEND_WAIT = 60

/** Six boxes for the emailed code: typing moves along, Backspace moves back, pasting fills them all. */
function CodeInput({ value, onChange, disabled, invalid }: { value: string; onChange: (v: string) => void; disabled?: boolean; invalid?: boolean }) {
  const refs = useRef<(HTMLInputElement | null)[]>([])
  const digits = Array.from({ length: 6 }, (_, i) => value[i] ?? '')
  const put = (i: number, raw: string) => {
    const typed = raw.replace(/\D/g, '')
    if (!typed) return
    const next = (value.slice(0, i) + typed + value.slice(i + typed.length)).slice(0, 6)
    onChange(next)
    refs.current[Math.min(i + typed.length, 5)]?.focus()
  }
  return (
    <div className="flex justify-between gap-2" role="group" aria-label="Verification code">
      {digits.map((d, i) => (
        <input
          key={i}
          ref={(el) => {
            refs.current[i] = el
          }}
          value={d}
          inputMode="numeric"
          autoComplete={i === 0 ? 'one-time-code' : 'off'}
          maxLength={6}
          disabled={disabled}
          aria-label={`Digit ${i + 1}`}
          aria-invalid={invalid || undefined}
          data-testid={`code-${i}`}
          className={`h-12 w-full min-w-0 rounded-lg border bg-background text-center font-mono text-xl font-semibold shadow-sm outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/30 disabled:opacity-60 sm:h-14 sm:text-2xl ${invalid ? 'border-destructive' : 'border-input'}`}
          onChange={(e) => put(i, e.target.value)}
          onFocus={(e) => e.target.select()}
          onKeyDown={(e) => {
            if (e.key === 'Backspace') {
              e.preventDefault()
              if (value[i]) onChange(value.slice(0, i) + value.slice(i + 1))
              else if (i > 0) {
                onChange(value.slice(0, i - 1) + value.slice(i))
                refs.current[i - 1]?.focus()
              }
            } else if (e.key === 'ArrowLeft' && i > 0) refs.current[i - 1]?.focus()
            else if (e.key === 'ArrowRight' && i < 5) refs.current[i + 1]?.focus()
          }}
          onPaste={(e) => {
            e.preventDefault()
            put(0, e.clipboardData.getData('text'))
          }}
        />
      ))}
    </div>
  )
}

/** Shown after registration: type the 6-digit code from the email (or click the link in it). */
export function VerifyEmailSentPage() {
  const { user, logout, setUser } = useAuth()
  const navigate = useNavigate()
  const [sending, setSending] = useState(false)
  const [code, setCode] = useState('')
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [wait, setWait] = useState(RESEND_WAIT)
  const tried = useRef('')

  useEffect(() => {
    if (wait <= 0) return
    const t = window.setTimeout(() => setWait((w) => w - 1), 1000)
    return () => window.clearTimeout(t)
  }, [wait])

  const submit = async (value: string) => {
    if (value.length !== 6 || checking) return
    tried.current = value
    setChecking(true)
    setError(null)
    try {
      const u = await authApi.verifyEmailCode(value)
      setUser(u)
      toast.success(`Email verified. Welcome to ${productName()}!`)
      navigate('/workspace', { replace: true })
    } catch (e) {
      setError(errorMessage(e))
      setCode('')
    } finally {
      setChecking(false)
    }
  }

  // Submit by itself once all six digits are in (once per distinct code).
  useEffect(() => {
    if (code.length === 6 && code !== tried.current) void submit(code)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [code])

  useEffect(() => {
    if (user?.email_verified) navigate('/workspace', { replace: true })
  }, [user, navigate])

  // Verifying usually happens in another tab; pick it up when the user comes back.
  useEffect(() => {
    const check = () => userApi.me().then(setUser).catch(() => undefined)
    window.addEventListener('focus', check)
    return () => window.removeEventListener('focus', check)
  }, [setUser])

  return (
    <AuthLayout title="Check your inbox" subtitle={<>We sent a 6-digit code to <strong className="text-foreground">{user?.email}</strong>.</>}>
      <div className="flex size-12 items-center justify-center rounded-full bg-accent text-primary">
        <MailCheck className="size-6" />
      </div>
      <form
        className="mt-5 space-y-3"
        onSubmit={(e) => {
          e.preventDefault()
          tried.current = ''
          void submit(code)
        }}
      >
        <CodeInput
          value={code}
          onChange={(v) => {
            setCode(v)
            if (error) setError(null)
          }}
          disabled={checking}
          invalid={!!error}
        />
        {error && (
          <p role="alert" className="text-sm font-medium text-destructive" data-testid="code-error">
            {error}
          </p>
        )}
        <Button type="submit" className="w-full" loading={checking} disabled={code.length !== 6}>
          Verify email
        </Button>
      </form>
      <p className="mt-4 text-sm text-muted-foreground">
        You can also click the button in that email. Can&rsquo;t find it? Check your spam or promotions folder.
      </p>
      <div className="mt-6 flex flex-col gap-2">
        <Button
          variant="outline"
          loading={sending}
          disabled={wait > 0}
          onClick={async () => {
            setSending(true)
            try {
              const r = await authApi.resendVerification()
              toast.success(r.message)
              setCode('')
              setError(null)
              tried.current = ''
              setWait(RESEND_WAIT)
            } catch (e) {
              toast.error(errorMessage(e))
            } finally {
              setSending(false)
            }
          }}
        >
          {wait > 0 ? `Send a new code in ${wait}s` : 'Send a new code'}
        </Button>
        <Button
          variant="ghost"
          onClick={async () => {
            await logout()
            navigate('/login')
          }}
        >
          Use a different account
        </Button>
      </div>
      {user && <DevMailboxHint email={user.email} />}
    </AuthLayout>
  )
}

/** Target of the link in the verification email. Works whether or not the user is signed in. */
export function VerifyEmailPage() {
  const [params] = useSearchParams()
  const token = params.get('token')
  const { status, user, setUser } = useAuth()
  const [state, setState] = useState<'pending' | 'ok' | 'error'>('pending')
  const [message, setMessage] = useState('')
  const ran = useRef(false)

  useEffect(() => {
    if (ran.current) return
    ran.current = true
    if (!token) {
      setState('error')
      setMessage('This link is missing its token.')
      return
    }
    authApi
      .verifyEmail(token)
      .then(() => setState('ok'))
      .catch((e) => {
        setState('error')
        setMessage(errorMessage(e))
      })
  }, [token])

  // The session may finish restoring after verification; reload the profile so the
  // in-memory user reflects the verified state before continuing.
  useEffect(() => {
    if (state === 'ok' && status === 'authenticated' && user && !user.email_verified) {
      userApi.me().then(setUser).catch(() => undefined)
    }
  }, [state, status, user, setUser])

  return (
    <AuthLayout title={state === 'ok' ? 'Email verified' : state === 'error' ? 'Verification failed' : 'Verifying…'}>
      {state === 'pending' && <div className="size-6 animate-spin rounded-full border-2 border-primary border-t-transparent" />}
      {state === 'ok' && (
        <div className="space-y-6">
          <div className="flex items-center gap-3 text-sm text-success-strong">
            <CheckCircle2 className="size-5" /> Your email address is confirmed.
          </div>
          <Button asChild className="w-full">
            <Link to={status === 'authenticated' ? '/workspace' : '/login'}>
              {status === 'authenticated' ? 'Continue setup' : 'Sign in to continue'}
            </Link>
          </Button>
        </div>
      )}
      {state === 'error' && (
        <div className="space-y-6">
          <div className="flex items-start gap-3 text-sm text-danger-strong">
            <XCircle className="mt-0.5 size-5 shrink-0" /> {message}
          </div>
          <Button asChild variant="outline" className="w-full">
            <Link to={status === 'authenticated' ? '/verify-email-sent' : '/login'}>Request a new link</Link>
          </Button>
        </div>
      )}
    </AuthLayout>
  )
}
