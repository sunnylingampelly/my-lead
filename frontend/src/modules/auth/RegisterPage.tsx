import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { AuthLayout } from '@/layouts/AuthLayout'
import { Button } from '@/components/ui/button'
import { Field, Input } from '@/components/ui/form-controls'
import { PasswordInput, PasswordStrength } from '@/components/ui/password-input'
import { authApi, invitationApi } from '@/api/services'
import { useAuth } from '@/hooks/useAuth'
import { applyServerErrors, emailSchema, passwordSchema } from '@/lib/forms'
import { ApiError } from '@/api/client'
import { whiteLabel } from '@/lib/brand'
import { agencySignup } from '@/lib/signupIntent'
import { referral } from '@/lib/referral'
import { referralsApi } from '@/api/referrals'
import { formatMoney } from '@/lib/money'
import { GoogleButton } from './GoogleButton'

const schema = z.object({
  full_name: z.string().trim().min(1, 'Your name is required').max(150),
  email: emailSchema,
  password: passwordSchema,
})
type Values = z.infer<typeof schema>

export function RegisterPage() {
  const { acceptAuth } = useAuth()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [agency, setAgency] = useState(params.get('agency') === '1')
  const inviteToken = params.get('invite') ?? undefined
  const invite = useQuery({
    queryKey: ['invite-preview', inviteToken],
    queryFn: () => invitationApi.preview(inviteToken!),
    enabled: !!inviteToken,
    retry: false,
  })
  const refCode = inviteToken ? null : referral.get()
  const invitedBy = useQuery({
    queryKey: ['referral-preview', refCode],
    queryFn: () => referralsApi.lookup(refCode!),
    enabled: !!refCode && !whiteLabel(),
    retry: false,
    staleTime: Infinity,
  })

  const { register, handleSubmit, formState, setError, watch } = useForm<Values>({
    resolver: zodResolver(schema),
    values: invite.data ? { full_name: '', email: invite.data.email, password: '' } : undefined,
    resetOptions: { keepDirtyValues: true },
  })

  const onSubmit = handleSubmit(async (values) => {
    try {
      if (!inviteToken) agencySignup.set(agency)
      const res = await authApi.register({ ...values, invitation_token: inviteToken })
      acceptAuth(res)
      navigate(res.user.email_verified ? '/workspace' : '/verify-email-sent', { replace: true })
    } catch (e) {
      if (e instanceof ApiError && e.code === 'EMAIL_TAKEN') {
        setError('email', { message: 'An account with this email already exists. Sign in instead.' })
        return
      }
      applyServerErrors(e, setError, ['full_name', 'email', 'password'])
    }
  })

  if (whiteLabel() && !inviteToken) {
    // An agency's own address: accounts are made from an invitation only (the server refuses others too).
    return (
      <AuthLayout title="Sign-up is by invitation" subtitle="Ask whoever runs your workspace to send you an invitation.">
        <Button asChild className="w-full">
          <Link to="/login">Sign in</Link>
        </Button>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout
      title={invite.data ? `Join ${invite.data.organization_name}` : 'Create your account'}
      subtitle={
        invite.data
          ? `You've been invited as ${invite.data.role_label}.`
          : 'Start with a free workspace. No card required.'
      }
    >
      {invitedBy.data?.valid && (
        <p className="mb-4 rounded-lg border border-success-border bg-success-soft px-3 py-2 text-sm text-success-strong" data-testid="referral-banner">
          Invited by <span className="font-medium">{invitedBy.data.referrer}</span>. Get {formatMoney(invitedBy.data.friend_reward_inr ?? 0, 'INR')} wallet
          credit after your first top-up of {formatMoney(invitedBy.data.min_topup_inr ?? 0, 'INR')} or more.
        </p>
      )}
      <GoogleButton
        label="Sign up with Google"
        next={inviteToken ? `/invite?token=${encodeURIComponent(inviteToken)}` : null}
      />
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <Field label="Full name" htmlFor="full_name" error={formState.errors.full_name?.message}>
          <Input id="full_name" autoComplete="name" autoFocus {...register('full_name')} aria-invalid={!!formState.errors.full_name} />
        </Field>
        <Field label="Work email" htmlFor="email" error={formState.errors.email?.message}>
          <Input
            id="email"
            type="email"
            autoComplete="email"
            readOnly={!!invite.data}
            {...register('email')}
            aria-invalid={!!formState.errors.email}
          />
        </Field>
        <Field
          label="Password"
          htmlFor="password"
          error={formState.errors.password?.message}
          hint="At least 10 characters with a letter and a number."
        >
          <PasswordInput id="password" autoComplete="new-password" {...register('password')} aria-invalid={!!formState.errors.password} />
          <PasswordStrength value={watch('password') ?? ''} />
        </Field>
        {!inviteToken && (
          <label className="flex items-start gap-2.5 rounded-lg border p-3 text-sm">
            <input type="checkbox" className="mt-0.5 size-4 accent-[hsl(var(--primary))]" checked={agency} onChange={(e) => { setAgency(e.target.checked); agencySignup.set(e.target.checked) }} />
            <span>
              <span className="font-medium">I run an agency</span>
              <span className="block text-muted-foreground">Manage leads for your clients, each in their own workspace, with client logins, budgets and reports.</span>
            </span>
          </label>
        )}
        <Button type="submit" className="w-full" loading={formState.isSubmitting}>
          Create account
        </Button>
      </form>
      <p className="mt-6 text-center text-sm text-muted-foreground">
        Already have an account?{' '}
        <Link to={inviteToken ? `/login?next=${encodeURIComponent(`/invite?token=${inviteToken}`)}` : '/login'} className="font-medium text-primary hover:underline">
          Sign in
        </Link>
      </p>
    </AuthLayout>
  )
}
