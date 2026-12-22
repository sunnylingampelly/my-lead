import { Reveal } from '../components/Reveal'

/** Recognition from G2 and Crozdesk (2026), right under the hero. The badges are one image from the award programmes;
 * the alt text lists every award for screen readers and search engines. */
const AWARDS = [
  'Crozdesk Happiest Users 2026',
  'G2 Leader, Spring 2026',
  'G2 High Performer, Spring 2026',
  'Crozdesk Trusted Vendor 2026',
  'G2 Momentum Leader, Spring 2026',
  'G2 Users Love Us',
  'Crozdesk Quality Choice 2026',
]

export function Awards() {
  return (
    <section aria-labelledby="awards-title" className="mk-white relative px-4 pb-10 pt-12 sm:px-6 sm:pt-14">
      <Reveal>
        <div className="mx-auto max-w-5xl text-center">
          <h2 id="awards-title" className="text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
            Rated by the people who use it, on G2 and Crozdesk
          </h2>
          <div className="mt-6 overflow-hidden rounded-2xl border border-border/60 bg-[#fafafa] shadow-sm">
            <img
              src="/awards/badges-2026.png"
              alt={`Awards: ${AWARDS.join('; ')}.`}
              width={1377}
              height={337}
              loading="lazy"
              decoding="async"
              className="mx-auto h-auto w-full max-w-[1100px]"
            />
          </div>
        </div>
      </Reveal>
    </section>
  )
}
