import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Check, EyeOff, MessageSquareQuote, Star } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { type AdminTestimonial, testimonialsApi, useAdminTestimonials } from '@/api/testimonials'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Badge } from '@/components/ui/misc'
import { useUser } from '@/hooks/useAuth'
import { formatDate } from '@/lib/utils'

const TABS = [
  { key: 'pending', label: 'To review' },
  { key: 'approved', label: 'On the website' },
  { key: 'hidden', label: 'Hidden' },
] as const

/** Platform admin: approve customers' testimonials for the website (never edit their words), feature the best. */
export function TestimonialsAdmin() {
  const [tab, setTab] = useState<(typeof TABS)[number]['key']>('pending')
  const q = useAdminTestimonials(tab)
  const qc = useQueryClient()
  const isSuper = useUser().platform_role === 'super_admin'
  const [busy, setBusy] = useState<string | null>(null)
  const act = async (t: AdminTestimonial, body: { status?: 'approved' | 'hidden' | 'pending'; featured?: boolean }, done: string) => {
    setBusy(t.id)
    try {
      await testimonialsApi.moderate(t.id, body)
      toast.success(done)
      void qc.invalidateQueries({ queryKey: ['admin', 'testimonials'] })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  const counts = q.data?.counts
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        {TABS.map((x) => (
          <Button key={x.key} size="sm" variant={tab === x.key ? 'default' : 'outline'} onClick={() => setTab(x.key)}>
            {x.label}{counts ? ` (${counts[x.key] ?? 0})` : ''}
          </Button>
        ))}
      </div>
      {q.isLoading ? <LoadingRows rows={4} /> : q.isError || !q.data ? <ErrorState error={q.error} onRetry={() => void q.refetch()} /> : q.data.items.length === 0 ? (
        <Card>
          <EmptyState icon={MessageSquareQuote} title="Nothing here"
            description="Customers rate Lead Orbit from Help > Rate Lead Orbit in the app. Approved ones with their consent show on the home page." />
        </Card>
      ) : (
        <ul className="grid gap-4 lg:grid-cols-2">
          {q.data.items.map((t) => (
            <li key={t.id}>
              <Card className="flex h-full flex-col gap-3 p-5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex gap-0.5" aria-label={`${t.stars} out of 5 stars`}>
                    {Array.from({ length: 5 }, (_, k) => (
                      <Star key={k} className={`size-4 ${k < t.stars ? 'fill-amber-400 text-amber-400' : 'text-muted-foreground/30'}`} aria-hidden />
                    ))}
                  </div>
                  <div className="flex gap-1">
                    {!t.consent && <Badge variant="warning">Private: no consent</Badge>}
                    {t.featured && <Badge variant="success">Featured</Badge>}
                  </div>
                </div>
                <blockquote className="text-sm leading-6">“{t.text}”</blockquote>
                <div className="mt-auto text-xs text-muted-foreground">
                  <div className="font-medium text-foreground">{t.name}{t.role ? ` · ${t.role}` : ''}{t.company ? ` · ${t.company}` : ''}</div>
                  <div>{t.email}{t.organization ? ` · workspace ${t.organization}` : ''} · {formatDate(t.updated_at)}</div>
                </div>
                {isSuper && (
                  <div className="flex flex-wrap gap-2 border-t pt-3">
                    {t.status !== 'approved' && (
                      <Button size="sm" disabled={!t.consent || busy === t.id} title={t.consent ? undefined : 'The customer did not agree to publishing it'}
                        onClick={() => act(t, { status: 'approved' }, 'Approved: it shows on the website within 5 minutes')}>
                        <Check /> Approve
                      </Button>
                    )}
                    {t.status === 'approved' && (
                      <Button size="sm" variant="outline" disabled={busy === t.id}
                        onClick={() => act(t, { featured: !t.featured }, t.featured ? 'No longer featured' : 'Featured: shown first')}>
                        <Star /> {t.featured ? 'Unfeature' : 'Feature'}
                      </Button>
                    )}
                    {t.status !== 'hidden' && (
                      <Button size="sm" variant="ghost" disabled={busy === t.id} onClick={() => act(t, { status: 'hidden' }, 'Hidden')}>
                        <EyeOff /> Hide
                      </Button>
                    )}
                  </div>
                )}
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
