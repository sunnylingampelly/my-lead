import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Star } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { testimonialsApi, useMyTestimonial } from '@/api/testimonials'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, Input, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'

const STATUS = {
  pending: { label: 'Waiting for review', variant: 'secondary' },
  approved: { label: 'On the website', variant: 'success' },
  hidden: { label: 'Not shown', variant: 'outline' },
} as const

/** Account: rate Lead Orbit in your own words. With consent, the Lead Orbit team may show it on the website
 * after reviewing it (they never change the words). Opened from Help > Rate Lead Orbit (/account#testimonial). */
export function TestimonialCard() {
  const q = useMyTestimonial()
  const qc = useQueryClient()
  const { hash } = useLocation()
  const t = q.data?.testimonial
  const [stars, setStars] = useState(0)
  const [hover, setHover] = useState(0)
  const [text, setText] = useState('')
  const [name, setName] = useState('')
  const [role, setRole] = useState('')
  const [company, setCompany] = useState('')
  const [consent, setConsent] = useState(true)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!q.data) return
    const d = q.data
    setStars(d.testimonial?.stars ?? 0)
    setText(d.testimonial?.text ?? '')
    setName(d.testimonial?.name ?? d.defaults.name ?? '')
    setRole(d.testimonial?.role ?? '')
    setCompany(d.testimonial?.company ?? d.defaults.company ?? '')
    setConsent(d.testimonial?.consent ?? true)
  }, [q.data])

  useEffect(() => {
    if (hash === '#testimonial' && q.data) document.getElementById('testimonial')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [hash, q.data])

  if (!q.data?.can_write) return null
  const words = text.trim().length
  const ready = stars > 0 && words >= 20 && words <= 500 && name.trim().length >= 2

  const save = async () => {
    setBusy(true)
    try {
      await testimonialsApi.save({ stars, text: text.trim(), name: name.trim(), role: role.trim() || null, company: company.trim() || null, consent })
      toast.success(consent ? 'Thank you! We review it before it appears on our website.' : 'Thank you for your feedback!')
      void qc.invalidateQueries({ queryKey: ['testimonials', 'mine'] })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card id="testimonial" className="scroll-mt-20" data-testid="testimonial-card">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Rate Lead Orbit
          {t && <Badge variant={STATUS[t.status].variant}>{t.consent ? STATUS[t.status].label : 'Private feedback'}</Badge>}
        </CardTitle>
        <CardDescription>
          How is Lead Orbit working for you? Your words help other businesses decide, and tell us what to improve.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex items-center gap-1" role="radiogroup" aria-label="Your rating" onMouseLeave={() => setHover(0)}>
          {[1, 2, 3, 4, 5].map((n) => (
            <button
              key={n} type="button" role="radio" aria-checked={stars === n} aria-label={`${n} star${n > 1 ? 's' : ''}`}
              className="rounded p-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              onMouseEnter={() => setHover(n)} onClick={() => setStars(n)}
            >
              <Star className={`size-6 ${(hover || stars) >= n ? 'fill-amber-400 text-amber-400' : 'text-muted-foreground/40'}`} />
            </button>
          ))}
        </div>
        <Field label="In your own words" htmlFor="t-text" hint={`${words}/500 · at least 20 characters`}>
          <Textarea id="t-text" rows={4} maxLength={500} value={text} onChange={(e) => setText(e.target.value)}
            placeholder="What changed for your business since you started using Lead Orbit?" />
        </Field>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Name to show" htmlFor="t-name">
            <Input id="t-name" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Your role" htmlFor="t-role">
            <Input id="t-role" maxLength={80} placeholder="Founder" value={role} onChange={(e) => setRole(e.target.value)} />
          </Field>
          <Field label="Company" htmlFor="t-company">
            <Input id="t-company" maxLength={120} value={company} onChange={(e) => setCompany(e.target.value)} />
          </Field>
        </div>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-0.5 size-4 accent-primary" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          <span>
            Lead Orbit may show this on its website and marketing with my name, role and company.
            <span className="block text-xs text-muted-foreground">Untick to send it as private feedback only. You can change or delete it at any time.</span>
          </span>
        </label>
        {t?.status === 'approved' && (
          <p className="text-xs text-muted-foreground">Changing it takes it off the website until we review it again.</p>
        )}
      </CardContent>
      <CardFooter className="justify-between gap-2">
        {t ? (
          <Button variant="ghost" className="text-destructive" disabled={busy} onClick={async () => {
            setBusy(true)
            try {
              await testimonialsApi.remove()
              toast.success('Deleted')
              void qc.invalidateQueries({ queryKey: ['testimonials', 'mine'] })
            } catch (e) {
              toast.error(errorMessage(e))
            } finally {
              setBusy(false)
            }
          }}>
            Delete
          </Button>
        ) : <span />}
        <Button disabled={!ready || busy} onClick={() => void save()}>{t ? 'Update' : 'Send'}</Button>
      </CardFooter>
    </Card>
  )
}
