/** A client report opened from its share link (/r/:token), no login. Shows the agency's name (and brand on white
 * label), never "Lead Orbit" when the agency has its own brand. */
import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { BarChart3 } from 'lucide-react'
import { agencyApi, type PublicReport } from '@/api/agency'
import { errorMessage } from '@/api/client'
import { FullPageSpinner } from '@/components/page'
import { Button } from '@/components/ui/button'
import { ReportView, periodLabel } from './ReportView'

export function PublicReportPage() {
  const { token = '' } = useParams()
  const [data, setData] = useState<PublicReport | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    agencyApi
      .publicReport(token)
      .then((d) => {
        setData(d)
        document.title = `${d.workspace}: ${periodLabel(d)}`
      })
      .catch((e) => setError(errorMessage(e)))
  }, [token])

  if (error)
    return (
      <div className="flex min-h-screen items-center justify-center bg-muted/30 p-6">
        <div className="max-w-sm text-center">
          <BarChart3 className="mx-auto mb-3 size-8 text-muted-foreground" />
          <h1 className="text-lg font-semibold">This report isn't available</h1>
          <p className="mt-1 text-sm text-muted-foreground">{error}</p>
          <p className="mt-1 text-sm text-muted-foreground">Ask whoever sent it for a new link.</p>
        </div>
      </div>
    )
  if (!data) return <FullPageSpinner />

  const accent = data.from.color ?? undefined
  return (
    <div className="min-h-screen bg-muted/30">
      <header className="border-b bg-background" style={accent ? { borderTop: `4px solid ${accent}` } : undefined}>
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-5 py-4">
          <div className="flex items-center gap-3">
            {data.from.logo_url ? (
              <img src={data.from.logo_url} alt={data.from.name} className="h-8 max-w-[160px] object-contain" />
            ) : (
              <span className="font-semibold">{data.from.name}</span>
            )}
          </div>
          <Button variant="outline" size="sm" onClick={() => window.print()} className="print:hidden">
            Print or save as PDF
          </Button>
        </div>
      </header>
      <main className="mx-auto max-w-5xl space-y-6 px-5 py-8">
        <div>
          <p className="text-sm text-muted-foreground">{data.frequency === 'weekly' ? 'Weekly report' : 'Monthly report'}</p>
          <h1 className="text-2xl font-semibold tracking-tight">{data.workspace}</h1>
          <p className="text-sm text-muted-foreground">
            {periodLabel(data)} · times in {data.timezone}
          </p>
        </div>
        <ReportView data={data} />
        <footer className="pt-4 text-xs text-muted-foreground">
          Prepared by {data.from.name}
          {data.from.support_email && (
            <>
              {' · '}
              <a className="underline" href={`mailto:${data.from.support_email}`}>
                {data.from.support_email}
              </a>
            </>
          )}
        </footer>
      </main>
    </div>
  )
}
