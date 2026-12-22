import type { ReactNode } from 'react'
import { Check } from 'lucide-react'
import { CtaLink } from './Buttons'
import { Accent } from './GradientText'
import { Reveal } from './Reveal'
import { Eyebrow } from './Section'
import { appHref } from '@/lib/hosts'

/** The closing call to action: a white card on a violet gradient band, with the sign-up button. */
export function CTA({
  eyebrow = 'Get started',
  title,
  lead = 'Every workspace starts in simulation mode, so you can try forms, chat and campaigns before anything is sent for real.',
  tone = 'white',
}: {
  eyebrow?: string
  title?: ReactNode
  lead?: string
  /** The section's background, so it differs from the section above it. */
  tone?: 'white' | 'tint'
}) {
  return (
    <section className={`${tone === 'tint' ? 'mk-tint' : 'mk-white'} px-4 py-16 sm:px-6 sm:py-20`}>
      <Reveal className="relative mx-auto max-w-6xl overflow-hidden rounded-[2.5rem] bg-[linear-gradient(125deg,#312e81_0%,#4f46e5_38%,#7c3aed_70%,#c026d3_100%)] p-3 sm:p-6">
        <div className="pointer-events-none absolute -left-24 -top-24 size-96 rounded-full bg-white/20 blur-3xl" aria-hidden />
        <div className="pointer-events-none absolute -bottom-32 -right-10 size-96 rounded-full bg-fuchsia-300/30 blur-3xl" aria-hidden />
        <div className="relative rounded-[2rem] bg-white dark:bg-[#15141f] px-6 py-14 text-center text-[#0b0b14] dark:text-white shadow-[0_30px_80px_-30px_rgb(30_27_75/0.6)] sm:px-12 sm:py-20">
          <Eyebrow>{eyebrow}</Eyebrow>
          <h2 className="mx-auto max-w-3xl text-balance text-4xl font-medium leading-[1.05] tracking-[-0.035em] sm:text-[3.5rem]">
            {title ?? (
              <>
                Your next customer is on your website <Accent>right now.</Accent>
              </>
            )}
          </h2>
          <p className="mx-auto mt-6 max-w-xl text-pretty text-lg text-slate-600 dark:text-white/70">{lead}</p>
          <div className="mx-auto mt-10 flex max-w-sm flex-col items-stretch justify-center gap-3 sm:max-w-none sm:flex-row sm:items-center">
            <CtaLink to={appHref('/register')} arrow>
              Create your free account
            </CtaLink>
            <CtaLink to="/pricing" variant="outline-light">
              See pricing
            </CtaLink>
          </div>
          <ul className="mt-8 flex flex-wrap justify-center gap-x-6 gap-y-2 text-sm text-slate-500 dark:text-white/55">
            {['No monthly fee on Starter', 'No card to sign up', 'Simulation mode included'].map((t) => (
              <li key={t} className="flex items-center gap-1.5">
                <Check className="size-4 text-indigo-500" aria-hidden /> {t}
              </li>
            ))}
          </ul>
        </div>
      </Reveal>
    </section>
  )
}
