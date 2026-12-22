import { Reveal } from '../components/Reveal'

/** Product facts (not usage numbers): each one is true of Lead Orbit today and is spelled out on the product pages. */
const FACTS = [
  { value: '₹0', label: 'Monthly fee on the Starter plan. Pay only for what you send.' },
  { value: '11+', label: 'Languages the AI chatbot replies in, Hinglish and Arabic included.' },
  { value: '7', label: 'Industry setup packs that build your pipeline, form, chatbot and workflows.' },
  { value: '3', label: 'Currencies to pay in: rupees, dirhams and US dollars.' },
]

/** A gradient band of large numbers between dividers. */
export function FactsBand() {
  return (
    <section aria-label="Lead Orbit in numbers" className="mk-white px-4 pb-16 sm:px-6 sm:pb-20">
      <Reveal className="relative mx-auto max-w-6xl overflow-hidden rounded-[2rem] bg-[linear-gradient(120deg,#312e81_0%,#4f46e5_40%,#7c3aed_75%,#a855f7_100%)] px-6 py-12 text-white sm:px-10 sm:py-16">
        <div className="pointer-events-none absolute -right-20 -top-28 size-96 rounded-full bg-white/15 blur-3xl" aria-hidden />
        <dl className="relative grid grid-cols-1 divide-y divide-white/15 sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-4 lg:divide-x">
          {FACTS.map((f, i) => (
            <div key={f.value} className={`py-6 sm:px-6 lg:py-2 ${i === 0 ? 'lg:pl-0' : ''} ${i >= 2 ? 'sm:border-t sm:border-white/15 lg:border-t-0' : ''}`}>
              <dt className="sr-only">{f.label}</dt>
              <dd>
                <span className="block text-5xl font-light tracking-[-0.04em] sm:text-6xl">{f.value}</span>
                <span className="mt-3 block max-w-[16rem] text-[15px] leading-relaxed text-white/75">{f.label}</span>
              </dd>
            </div>
          ))}
        </dl>
      </Reveal>
    </section>
  )
}
