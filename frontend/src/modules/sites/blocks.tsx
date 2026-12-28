/**
 * The website builder's blocks for the Puck editor.
 *
 * Published pages are NOT rendered from this file: the server draws them from the same Puck JSON with its own
 * copy of these blocks (backend/app/services/sites/render.py), escaping everything and checking every link. This
 * file draws the same HTML and classes with the same stylesheet (site.css) so what is edited is what is published.
 * Keep the two in step: block names, prop names and class names.
 */
import { useState, type CSSProperties, type ReactNode } from 'react'
import type { Config, Fields, Slot } from '@puckeditor/core'
import type { Site, SiteEmbeds, SitePage } from '@/api/sites'

// ------------------------------------------------------------------ checks shared with render.py

const LINK = /^(https?:\/\/[^\s"'<>]+|\/[^\s"'<>]*|#[\w-]*|mailto:[^\s"'<>]+|tel:\+?[\d\s()-]+)$/i
const IMG = /^https?:\/\/[^\s"'<>]+$/i
const HEX = /^#[0-9a-fA-F]{6}$/

export const link = (v?: string) => (v && LINK.test(v.trim()) ? v.trim() : '#')
export const img = (v?: string) => (v && IMG.test(v.trim()) ? v.trim() : undefined)

export const FONTS: Record<string, [string, string]> = {
  inter: ['Inter', 'Inter:wght@400;500;600;700;800'],
  poppins: ['Poppins', 'Poppins:wght@400;500;600;700;800'],
  'dm-sans': ['DM Sans', 'DM+Sans:wght@400;500;600;700;800'],
  playfair: ['Playfair Display', 'Playfair+Display:wght@500;600;700;800'],
  lora: ['Lora', 'Lora:wght@400;500;600;700'],
  space: ['Space Grotesk', 'Space+Grotesk:wght@400;500;600;700'],
}
export const FONT_LABELS: Record<string, string> = {
  inter: 'Inter (clean)',
  poppins: 'Poppins (friendly)',
  'dm-sans': 'DM Sans (modern)',
  playfair: 'Playfair Display (elegant)',
  lora: 'Lora (classic)',
  space: 'Space Grotesk (techy)',
}
const RADIUS = { sharp: '4px', soft: '14px', round: '24px' }

function inkFor(hex: string) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
  return 0.299 * r + 0.587 * g + 0.114 * b > 170 ? '#0f172a' : '#ffffff'
}

/** CSS variables of a site's theme, and the Google Fonts families it needs. */
export function themeStyle(theme: Site['theme']): { style: CSSProperties; families: string } {
  const primary = theme.primary && HEX.test(theme.primary) ? theme.primary : '#4f46e5'
  const font = FONTS[theme.font || ''] || FONTS.inter
  const heading = FONTS[theme.heading_font || theme.font || ''] || font
  const radius = RADIUS[theme.radius || 'soft'] || RADIUS.soft
  const style = {
    '--lo-primary': primary,
    '--lo-primary-ink': inkFor(primary),
    '--lo-radius': radius,
    '--lo-font': `'${font[0]}',system-ui,sans-serif`,
    '--lo-heading': `'${heading[0]}',system-ui,sans-serif`,
  } as CSSProperties
  return { style, families: [...new Set([font[1], heading[1]])].join('&family=') }
}

function Paragraphs({ text }: { text?: string }) {
  const parts = String(text || '')
    .split(/\n\s*\n/)
    .map((p) => p.trim())
    .filter(Boolean)
  return (
    <>
      {parts.map((p, i) => (
        <p key={i}>
          {p.split('\n').map((line, j) => (
            <span key={j}>
              {j > 0 && <br />}
              {line}
            </span>
          ))}
        </p>
      ))}
    </>
  )
}

const lines = (t?: string) =>
  String(t || '')
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean)

// ------------------------------------------------------------------ layout helpers (render.py _section etc.)

type Bg = 'light' | 'soft' | 'dark' | 'brand' | 'image'
type SectionProps = { background?: Bg; backgroundImage?: string; align?: string }

function Section({
  p,
  children,
  defaultBg = 'light',
  center,
  extra = '',
  image,
}: {
  p: SectionProps
  children: ReactNode
  defaultBg?: Bg
  center?: boolean
  extra?: string
  image?: string
}) {
  let bg: Bg = p.background && ['light', 'soft', 'dark', 'brand', 'image'].includes(p.background) ? p.background : defaultBg
  let style: CSSProperties | undefined
  if (bg === 'image') {
    const src = img(p.backgroundImage || image)
    if (src) style = { backgroundImage: `url("${src}")` }
    else bg = 'dark'
  }
  const c = center || p.align === 'center' ? ' lo-center' : ''
  return (
    <section className={`lo-section lo-${bg}${c}${extra}`} style={style}>
      <div className="lo-wrap">{children}</div>
    </section>
  )
}

function Heading({ eyebrow, title, subtitle, as: Tag = 'h2' }: { eyebrow?: string; title?: string; subtitle?: string; as?: 'h1' | 'h2' }) {
  return (
    <>
      {eyebrow && <span className="lo-eyebrow">{eyebrow}</span>}
      {title && <Tag className="lo-h2">{title}</Tag>}
      {subtitle && <p className="lo-lead">{subtitle}</p>}
    </>
  )
}

function Buttons({ items }: { items: { label?: string; href?: string; primary: boolean }[] }) {
  const shown = items.filter((b) => b.label)
  if (!shown.length) return null
  return (
    <div className="lo-actions">
      {shown.map((b, i) => (
        <a key={i} className={`lo-btn ${b.primary ? 'lo-btn-primary' : 'lo-btn-outline'}`} href={link(b.href)} onClick={(e) => e.preventDefault()}>
          {b.label}
        </a>
      ))}
    </div>
  )
}

function Placeholder({ children }: { children: ReactNode }) {
  return <div className="lo-placeholder">{children}</div>
}

// ------------------------------------------------------------------ fields

const background: Fields<SectionProps>['background'] = {
  type: 'select',
  label: 'Background',
  options: [
    { label: 'White', value: 'light' },
    { label: 'Soft grey', value: 'soft' },
    { label: 'Dark', value: 'dark' },
    { label: 'Brand colour', value: 'brand' },
    { label: 'Picture', value: 'image' },
  ],
}
const text = (label: string, placeholder?: string) => ({ type: 'text' as const, label, placeholder })
const area = (label: string, placeholder?: string) => ({ type: 'textarea' as const, label, placeholder })
const linkField = (label = 'Link') => ({ type: 'text' as const, label, placeholder: '/contact, https://…, tel:+91…' })
const imageField = (label = 'Picture address') => ({ type: 'text' as const, label, placeholder: 'https://…/photo.jpg' })
const align = {
  type: 'radio' as const,
  label: 'Alignment',
  options: [
    { label: 'Left', value: 'left' },
    { label: 'Centre', value: 'center' },
  ],
}
const headingFields = { eyebrow: text('Small text above'), title: text('Title'), subtitle: area('Subtitle') }

// ------------------------------------------------------------------ block props

type HeroProps = SectionProps & {
  eyebrow?: string
  title: string
  subtitle?: string
  primaryLabel?: string
  primaryLink?: string
  secondaryLabel?: string
  secondaryLink?: string
  image?: string
  imageAlt?: string
  layout: 'center' | 'split' | 'left'
}
type HeadingProps = SectionProps & { eyebrow?: string; text: string; subtitle?: string }
type TextProps = SectionProps & { title?: string; text: string }
type ImageProps = SectionProps & { src: string; alt?: string; caption?: string; width: 'narrow' | 'wide' | 'full' }
type ButtonsProps = SectionProps & { primaryLabel?: string; primaryLink?: string; secondaryLabel?: string; secondaryLink?: string }
type ItemsHeading = SectionProps & { eyebrow?: string; title?: string; subtitle?: string }
type FeaturesProps = ItemsHeading & { columns: '2' | '3' | '4'; items: { icon?: string; title: string; text?: string }[] }
type StatsProps = ItemsHeading & { items: { value: string; label: string }[] }
type TestimonialsProps = ItemsHeading & { items: { quote: string; name: string; role?: string }[] }
type PricingProps = ItemsHeading & {
  plans: {
    name: string
    price: string
    period?: string
    description?: string
    features?: string
    buttonLabel?: string
    buttonLink?: string
    featured?: 'yes' | 'no'
    badge?: string
  }[]
}
type FaqProps = ItemsHeading & { items: { question: string; answer: string }[] }
type CtaProps = { title: string; text?: string; buttonLabel?: string; buttonLink?: string; background: 'brand' | 'dark' | 'soft' }
type LeadFormProps = ItemsHeading & { formId?: string }
type BookingProps = ItemsHeading & { pageId?: string }
type VideoProps = ItemsHeading & { url: string }
type SpacerProps = { size: 'sm' | 'md' | 'lg' }
type ColumnsProps = SectionProps & { count: '2' | '3'; left: Slot; middle: Slot; right: Slot }

type Blocks = {
  Hero: HeroProps
  Heading: HeadingProps
  Text: TextProps
  Image: ImageProps
  Buttons: ButtonsProps
  Features: FeaturesProps
  Stats: StatsProps
  Testimonials: TestimonialsProps
  Pricing: PricingProps
  Faq: FaqProps
  Cta: CtaProps
  LeadForm: LeadFormProps
  Booking: BookingProps
  Video: VideoProps
  Spacer: SpacerProps
  Columns: ColumnsProps
}

export type SiteMetadata = { site: Site; pages: SitePage[]; slug: string }

export function youtubeId(url?: string): string | null {
  try {
    const u = new URL(String(url || '').trim())
    const host = u.hostname.toLowerCase().replace(/^www\./, '').replace(/^m\./, '')
    let vid: string | null = null
    if (host === 'youtu.be') vid = u.pathname.slice(1).split('/')[0]
    else if (host === 'youtube.com' || host === 'youtube-nocookie.com') {
      if (u.pathname === '/watch') vid = u.searchParams.get('v')
      else if (/^\/(embed|shorts|live)\//.test(u.pathname)) vid = u.pathname.split('/')[2]
    }
    return vid && /^[A-Za-z0-9_-]{6,20}$/.test(vid) ? vid : null
  } catch {
    return null
  }
}

// ------------------------------------------------------------------ header and footer (render.py header/footer)

const SOCIALS = [
  ['instagram', 'Instagram'],
  ['facebook', 'Facebook'],
  ['linkedin', 'LinkedIn'],
  ['x', 'X'],
  ['youtube', 'YouTube'],
] as const

export function SiteHeader({ site, pages, slug }: SiteMetadata) {
  const s = site.settings || {}
  const logo = img(s.logo_url)
  const nav = pages.filter((p) => p.show_in_nav)
  const [open, setOpen] = useState(false)
  return (
    <header className={`lo-header${open ? ' lo-open' : ''}`}>
      <div className="lo-wrap">
        <a className="lo-logo" href="/" onClick={(e) => e.preventDefault()}>
          {logo && <img src={logo} alt={site.name} />}
          {(!logo || s.logo_text_with_image) && (s.logo_text || site.name)}
        </a>
        {(nav.length > 0 || s.nav_cta_label) && (
          <button className="lo-menu-toggle" type="button" aria-label="Menu" onClick={() => setOpen((o) => !o)}>
            Menu
          </button>
        )}
        <nav className="lo-nav" aria-label="Main">
          {nav.map((p) => (
            <a key={p.id} href={`/${p.slug}`} className={p.slug === slug ? 'lo-active' : undefined} onClick={(e) => e.preventDefault()}>
              {p.title}
            </a>
          ))}
          {s.nav_cta_label && (
            <a className="lo-btn lo-btn-primary" href={link(s.nav_cta_link)} onClick={(e) => e.preventDefault()}>
              {s.nav_cta_label}
            </a>
          )}
        </nav>
      </div>
    </header>
  )
}

export function SiteFooter({ site, pages }: SiteMetadata) {
  const s = site.settings || {}
  const socials = SOCIALS.filter(([k]) => s.socials?.[k])
  const contact = [s.phone, s.email, s.address].filter(Boolean).join(' · ')
  return (
    <footer className="lo-footer">
      <div className="lo-wrap">
        <div className="lo-footer-top">
          <div>
            <span className="lo-logo">{s.logo_text || site.name}</span>
            {s.footer_text && (
              <p className="lo-muted" style={{ maxWidth: 420, marginTop: 10 }}>
                {s.footer_text}
              </p>
            )}
            {socials.length > 0 && (
              <div className="lo-social">
                {socials.map(([k, label]) => (
                  <a key={k} href={link(s.socials?.[k])} onClick={(e) => e.preventDefault()}>
                    {label}
                  </a>
                ))}
              </div>
            )}
          </div>
          <div className="lo-footer-links">
            {pages
              .filter((p) => p.show_in_nav)
              .map((p) => (
                <a key={p.id} href={`/${p.slug}`} onClick={(e) => e.preventDefault()}>
                  {p.title}
                </a>
              ))}
          </div>
        </div>
        <div className="lo-footer-bottom">
          <span>
            © {new Date().getFullYear()} {site.name}
          </span>
          <span>{contact}</span>
        </div>
      </div>
    </footer>
  )
}

// ------------------------------------------------------------------ the config

export function siteConfig(embeds: SiteEmbeds | undefined): Config<Blocks> {
  const formOptions = [
    { label: 'Choose a lead form', value: '' },
    ...(embeds?.forms || []).map((f) => ({ label: f.published ? f.name : `${f.name} (not published)`, value: f.id })),
  ]
  const bookingOptions = [
    { label: 'Choose a booking page', value: '' },
    ...(embeds?.booking_pages || []).map((b) => ({ label: b.name, value: b.id })),
  ]
  const formName = (id?: string) => embeds?.forms.find((f) => f.id === id)
  const bookingName = (id?: string) => embeds?.booking_pages.find((b) => b.id === id)?.name

  return {
    categories: {
      intro: { title: 'Top of page', components: ['Hero', 'Heading', 'Text', 'Image', 'Buttons', 'Video'] },
      sell: { title: 'Show what you offer', components: ['Features', 'Stats', 'Testimonials', 'Pricing', 'Faq', 'Cta'] },
      leads: { title: 'Get leads', components: ['LeadForm', 'Booking'] },
      layout: { title: 'Layout', components: ['Columns', 'Spacer'] },
    },
    root: {
      // Page name, address and SEO live in Site settings → Pages, not here.
      fields: {},
      render: ({ children, puck }) => {
        const meta = puck.metadata as SiteMetadata | undefined
        if (!meta?.site) return <div className="lo-site">{children}</div>
        return (
          <div className="lo-site" style={themeStyle(meta.site.theme).style}>
            <SiteHeader {...meta} />
            <main>{children}</main>
            <SiteFooter {...meta} />
          </div>
        )
      },
    },
    components: {
      Hero: {
        label: 'Hero (big headline)',
        fields: {
          eyebrow: text('Small text above'),
          title: text('Headline'),
          subtitle: area('Text under the headline'),
          primaryLabel: text('Main button'),
          primaryLink: linkField('Main button link'),
          secondaryLabel: text('Second button'),
          secondaryLink: linkField('Second button link'),
          layout: {
            type: 'select',
            label: 'Layout',
            options: [
              { label: 'Centred', value: 'center' },
              { label: 'Text + picture side by side', value: 'split' },
              { label: 'Left aligned', value: 'left' },
            ],
          },
          image: imageField(),
          imageAlt: text('Picture description (for screen readers and Google)'),
          background,
        },
        defaultProps: {
          title: 'Grow your business with us',
          subtitle: 'Say in one sentence what you do and who it is for.',
          primaryLabel: 'Get in touch',
          primaryLink: '/contact',
          layout: 'center',
          background: 'soft',
        },
        render: (p) => {
          const body = (
            <>
              {p.eyebrow && <span className="lo-eyebrow">{p.eyebrow}</span>}
              <h1>{p.title}</h1>
              {p.subtitle && <p className="lo-lead">{p.subtitle}</p>}
              <Buttons
                items={[
                  { label: p.primaryLabel, href: p.primaryLink, primary: true },
                  { label: p.secondaryLabel, href: p.secondaryLink, primary: false },
                ]}
              />
            </>
          )
          const picture = img(p.image)
          if (p.layout === 'split' && picture) {
            return (
              <Section p={{ ...p, align: 'left' }} extra=" lo-hero">
                <div className="lo-hero-split">
                  <div>{body}</div>
                  <img src={picture} alt={p.imageAlt || p.title || ''} />
                </div>
              </Section>
            )
          }
          return (
            <Section p={p} image={p.background === 'image' ? p.image : undefined} center={p.layout !== 'left'} extra=" lo-hero">
              <div className="lo-text" style={{ maxWidth: 820 }}>
                {body}
              </div>
            </Section>
          )
        },
      },
      Heading: {
        label: 'Section title',
        fields: { eyebrow: text('Small text above'), text: text('Title'), subtitle: area('Subtitle'), align, background },
        defaultProps: { text: 'Section title', align: 'center', background: 'light' },
        render: (p) => (
          <Section p={p} extra=" lo-tight">
            <Heading eyebrow={p.eyebrow} title={p.text} subtitle={p.subtitle} />
          </Section>
        ),
      },
      Text: {
        label: 'Text',
        fields: { title: text('Title (optional)'), text: area('Text', 'A blank line starts a new paragraph'), align, background },
        defaultProps: { text: 'Write about your business here. A blank line starts a new paragraph.', align: 'left', background: 'light' },
        render: (p) => (
          <Section p={{ ...p, align: undefined }} extra=" lo-tight">
            <div className={`lo-text${p.align === 'center' ? ' lo-center' : ''}`}>
              {p.title && <h2 className="lo-h3">{p.title}</h2>}
              <Paragraphs text={p.text} />
            </div>
          </Section>
        ),
      },
      Image: {
        label: 'Picture',
        fields: {
          src: imageField(),
          alt: text('Description (for screen readers and Google)'),
          caption: text('Caption'),
          width: {
            type: 'radio',
            label: 'Width',
            options: [
              { label: 'Narrow', value: 'narrow' },
              { label: 'Wide', value: 'wide' },
              { label: 'Full', value: 'full' },
            ],
          },
          background,
        },
        defaultProps: { src: '', width: 'wide', background: 'light' },
        render: (p) => {
          const src = img(p.src)
          if (!src) return <Placeholder>Paste a picture address (https://…) in the panel on the right.</Placeholder>
          return (
            <Section p={p} extra=" lo-tight">
              <figure className={`lo-figure lo-${p.width || 'wide'}`}>
                <img src={src} alt={p.alt || ''} />
                {p.caption && <figcaption>{p.caption}</figcaption>}
              </figure>
            </Section>
          )
        },
      },
      Buttons: {
        label: 'Buttons',
        fields: {
          primaryLabel: text('Main button'),
          primaryLink: linkField('Main button link'),
          secondaryLabel: text('Second button'),
          secondaryLink: linkField('Second button link'),
          align,
          background,
        },
        defaultProps: { primaryLabel: 'Get started', primaryLink: '/contact', align: 'center', background: 'light' },
        render: (p) => (
          <Section p={p} extra=" lo-tight">
            <Buttons
              items={[
                { label: p.primaryLabel, href: p.primaryLink, primary: true },
                { label: p.secondaryLabel, href: p.secondaryLink, primary: false },
              ]}
            />
          </Section>
        ),
      },
      Features: {
        label: 'Features / services',
        fields: {
          ...headingFields,
          columns: {
            type: 'radio',
            label: 'Columns',
            options: [
              { label: '2', value: '2' },
              { label: '3', value: '3' },
              { label: '4', value: '4' },
            ],
          },
          items: {
            type: 'array',
            label: 'Cards',
            max: 24,
            getItemSummary: (i) => i.title || 'Card',
            defaultItemProps: { icon: '✨', title: 'New feature', text: 'Describe it in a sentence.' },
            arrayFields: { icon: text('Icon (an emoji)'), title: text('Title'), text: area('Text') },
          },
          background,
        },
        defaultProps: {
          title: 'What we do',
          columns: '3',
          background: 'light',
          items: [
            { icon: '⚡', title: 'Fast', text: 'Say why customers pick you.' },
            { icon: '🤝', title: 'Friendly', text: 'Say why customers pick you.' },
            { icon: '🛡️', title: 'Trusted', text: 'Say why customers pick you.' },
          ],
        },
        render: (p) => (
          <Section p={p} center>
            <Heading eyebrow={p.eyebrow} title={p.title} subtitle={p.subtitle} />
            <div className={`lo-grid lo-cols-${['2', '3', '4'].includes(String(p.columns)) ? p.columns : '3'}`}>
              {(p.items || []).slice(0, 24).map((i, n) => (
                <div className="lo-card" key={n}>
                  {i.icon && <div className="lo-icon">{i.icon}</div>}
                  <h3>{i.title}</h3>
                  <p>{i.text}</p>
                </div>
              ))}
            </div>
          </Section>
        ),
      },
      Stats: {
        label: 'Numbers',
        fields: {
          ...headingFields,
          items: {
            type: 'array',
            label: 'Numbers',
            max: 4,
            getItemSummary: (i) => i.value || 'Number',
            defaultItemProps: { value: '100+', label: 'Happy customers' },
            arrayFields: { value: text('Number'), label: text('Label') },
          },
          background,
        },
        defaultProps: {
          background: 'light',
          items: [
            { value: '500+', label: 'Happy customers' },
            { value: '10 yrs', label: 'In business' },
            { value: '4.9★', label: 'Average rating' },
          ],
        },
        render: (p) => {
          const items = (p.items || []).slice(0, 4)
          return (
            <Section p={p} center extra=" lo-tight">
              <Heading eyebrow={p.eyebrow} title={p.title} subtitle={p.subtitle} />
              <div className={`lo-grid lo-cols-${Math.max(2, items.length)} lo-stats`}>
                {items.map((i, n) => (
                  <div className="lo-stat" key={n}>
                    <strong>{i.value}</strong>
                    <span>{i.label}</span>
                  </div>
                ))}
              </div>
            </Section>
          )
        },
      },
      Testimonials: {
        label: 'Reviews',
        fields: {
          ...headingFields,
          items: {
            type: 'array',
            label: 'Reviews',
            max: 9,
            getItemSummary: (i) => i.name || 'Review',
            defaultItemProps: { quote: 'They were great to work with.', name: 'A happy customer', role: '' },
            arrayFields: { quote: area('Review'), name: text('Name'), role: text('Role or city') },
          },
          background,
        },
        defaultProps: {
          title: 'What customers say',
          background: 'soft',
          items: [
            { quote: 'Quick, friendly and exactly what we needed.', name: 'Priya S.', role: 'Bengaluru' },
            { quote: 'We recommend them to everyone we know.', name: 'Rahul M.', role: 'Pune' },
            { quote: 'Great value and great service.', name: 'Anita K.', role: 'Chennai' },
          ],
        },
        render: (p) => {
          const items = (p.items || []).slice(0, 9)
          const cols = items.length >= 3 ? 3 : Math.max(1, items.length)
          return (
            <Section p={p} defaultBg="soft" center>
              <Heading eyebrow={p.eyebrow} title={p.title} subtitle={p.subtitle} />
              <div className={`lo-grid lo-cols-${cols}`} style={{ textAlign: 'left' }}>
                {items.map((i, n) => (
                  <div className="lo-card" key={n}>
                    <div className="lo-stars">★★★★★</div>
                    <p className="lo-quote">{i.quote}</p>
                    <div className="lo-person">
                      {i.name}
                      <span>{i.role}</span>
                    </div>
                  </div>
                ))}
              </div>
            </Section>
          )
        },
      },
      Pricing: {
        label: 'Prices',
        fields: {
          ...headingFields,
          plans: {
            type: 'array',
            label: 'Plans',
            max: 4,
            getItemSummary: (i) => i.name || 'Plan',
            defaultItemProps: { name: 'Plan', price: '₹999', period: '/month', features: 'One thing\nAnother thing', buttonLabel: 'Choose', buttonLink: '/contact', featured: 'no' },
            arrayFields: {
              name: text('Name'),
              price: text('Price'),
              period: text('Per (e.g. /month)'),
              description: text('Short description'),
              features: area('What is included (one per line)'),
              buttonLabel: text('Button'),
              buttonLink: linkField('Button link'),
              featured: {
                type: 'radio',
                label: 'Highlight',
                options: [
                  { label: 'No', value: 'no' },
                  { label: 'Yes', value: 'yes' },
                ],
              },
              badge: text('Badge (e.g. Most popular)'),
            },
          },
          background,
        },
        defaultProps: {
          title: 'Simple prices',
          background: 'light',
          plans: [
            { name: 'Basic', price: '₹999', period: '/month', features: 'One thing\nAnother thing', buttonLabel: 'Choose', buttonLink: '/contact', featured: 'no' },
            { name: 'Plus', price: '₹1,999', period: '/month', features: 'Everything in Basic\nMore things', buttonLabel: 'Choose', buttonLink: '/contact', featured: 'yes' },
          ],
        },
        render: (p) => {
          const plans = (p.plans || []).slice(0, 4)
          return (
            <Section p={p} center>
              <Heading eyebrow={p.eyebrow} title={p.title} subtitle={p.subtitle} />
              <div className={`lo-grid lo-cols-${Math.max(1, plans.length)}`} style={{ textAlign: 'left' }}>
                {plans.map((pl, n) => {
                  const featured = pl.featured === 'yes'
                  return (
                    <div className={`lo-card lo-plan${featured ? ' lo-featured' : ''}`} key={n}>
                      {featured && <span className="lo-badge">{pl.badge || 'Most popular'}</span>}
                      <h3>{pl.name}</h3>
                      <p>{pl.description}</p>
                      <div className="lo-price">
                        {pl.price}
                        {pl.period && <small> {pl.period}</small>}
                      </div>
                      <ul>
                        {lines(pl.features)
                          .slice(0, 12)
                          .map((f, i) => (
                            <li key={i}>{f}</li>
                          ))}
                      </ul>
                      {pl.buttonLabel && (
                        <a className={`lo-btn ${featured ? 'lo-btn-primary' : 'lo-btn-outline'}`} href={link(pl.buttonLink)} onClick={(e) => e.preventDefault()}>
                          {pl.buttonLabel}
                        </a>
                      )}
                    </div>
                  )
                })}
              </div>
            </Section>
          )
        },
      },
      Faq: {
        label: 'Questions & answers',
        fields: {
          ...headingFields,
          items: {
            type: 'array',
            label: 'Questions',
            max: 30,
            getItemSummary: (i) => i.question || 'Question',
            defaultItemProps: { question: 'A question customers ask?', answer: 'The answer.' },
            arrayFields: { question: text('Question'), answer: area('Answer') },
          },
          background,
        },
        defaultProps: {
          title: 'Questions',
          background: 'light',
          items: [
            { question: 'How do I get started?', answer: 'Send us a message and we will call you back the same day.' },
            { question: 'Where are you based?', answer: 'Tell customers where you work.' },
          ],
        },
        render: (p) => (
          <Section p={p} center>
            <Heading eyebrow={p.eyebrow} title={p.title} subtitle={p.subtitle} />
            <div className="lo-faq" style={{ textAlign: 'left' }}>
              {(p.items || []).slice(0, 30).map((i, n) => (
                <details key={n}>
                  <summary>{i.question}</summary>
                  <Paragraphs text={i.answer} />
                </details>
              ))}
            </div>
          </Section>
        ),
      },
      Cta: {
        label: 'Call to action',
        fields: {
          title: text('Title'),
          text: area('Text'),
          buttonLabel: text('Button'),
          buttonLink: linkField('Button link'),
          background: {
            type: 'radio',
            label: 'Colour',
            options: [
              { label: 'Brand', value: 'brand' },
              { label: 'Dark', value: 'dark' },
              { label: 'Soft', value: 'soft' },
            ],
          },
        },
        defaultProps: { title: 'Ready to start?', text: 'Tell us what you need. We reply within a day.', buttonLabel: 'Contact us', buttonLink: '/contact', background: 'brand' },
        render: (p) => (
          <section className="lo-section lo-tight">
            <div className="lo-wrap">
              <div className={`lo-cta lo-${['brand', 'dark', 'soft'].includes(p.background) ? p.background : 'brand'}`}>
                <h2 className="lo-h2">{p.title}</h2>
                {p.text && (
                  <p className="lo-lead" style={{ margin: '0 auto' }}>
                    {p.text}
                  </p>
                )}
                <Buttons items={[{ label: p.buttonLabel, href: p.buttonLink, primary: true }]} />
              </div>
            </div>
          </section>
        ),
      },
      LeadForm: {
        label: 'Lead form',
        fields: { ...headingFields, formId: { type: 'select', label: 'Lead form', options: formOptions }, background },
        defaultProps: { title: 'Get in touch', background: 'soft', formId: '' },
        render: (p) => {
          const f = formName(p.formId)
          return (
            <Section p={p} defaultBg="soft" center>
              <Heading eyebrow={p.eyebrow} title={p.title} subtitle={p.subtitle} />
              <div className="lo-embed">
                <Placeholder>
                  {f ? (
                    <>
                      <strong>Lead form: {f.name}</strong>
                      <br />
                      {f.published
                        ? 'Visitors fill it in here; every answer arrives in your CRM as a lead.'
                        : 'This form is not published yet, so it will not show on your site. Publish it under Lead forms.'}
                    </>
                  ) : (
                    'Choose one of your lead forms in the panel on the right. Answers arrive in your CRM as leads.'
                  )}
                </Placeholder>
              </div>
            </Section>
          )
        },
      },
      Booking: {
        label: 'Booking calendar',
        fields: { ...headingFields, pageId: { type: 'select', label: 'Booking page', options: bookingOptions }, background },
        defaultProps: { title: 'Book a time', background: 'light', pageId: '' },
        render: (p) => {
          const name = bookingName(p.pageId)
          return (
            <Section p={p} center>
              <Heading eyebrow={p.eyebrow} title={p.title} subtitle={p.subtitle} />
              <div className="lo-embed" style={{ maxWidth: 960 }}>
                <Placeholder>
                  {name ? (
                    <>
                      <strong>Booking page: {name}</strong>
                      <br />
                      Visitors pick a free time here and it lands in your calendar.
                    </>
                  ) : (
                    'Choose one of your booking pages in the panel on the right.'
                  )}
                </Placeholder>
              </div>
            </Section>
          )
        },
      },
      Video: {
        label: 'YouTube video',
        fields: { ...headingFields, url: { type: 'text', label: 'YouTube link', placeholder: 'https://www.youtube.com/watch?v=…' }, background },
        defaultProps: { url: '', background: 'light' },
        render: (p) => {
          const vid = youtubeId(p.url)
          return (
            <Section p={p} center extra=" lo-tight">
              <Heading eyebrow={p.eyebrow} title={p.title} subtitle={p.subtitle} />
              {vid ? (
                <div className="lo-video">
                  <iframe src={`https://www.youtube-nocookie.com/embed/${vid}`} title={p.title || 'Video'} allowFullScreen />
                </div>
              ) : (
                <Placeholder>Paste a YouTube link in the panel on the right.</Placeholder>
              )}
            </Section>
          )
        },
      },
      Spacer: {
        label: 'Space',
        fields: {
          size: {
            type: 'radio',
            label: 'Size',
            options: [
              { label: 'Small', value: 'sm' },
              { label: 'Medium', value: 'md' },
              { label: 'Large', value: 'lg' },
            ],
          },
        },
        defaultProps: { size: 'md' },
        render: (p) => <div className="lo-spacer" style={{ height: { sm: 24, md: 56, lg: 96 }[p.size] || 56 }} />,
      },
      Columns: {
        label: 'Columns',
        fields: {
          count: {
            type: 'radio',
            label: 'Columns',
            options: [
              { label: '2', value: '2' },
              { label: '3', value: '3' },
            ],
          },
          left: { type: 'slot', disallow: ['Columns'] },
          middle: { type: 'slot', disallow: ['Columns'] },
          right: { type: 'slot', disallow: ['Columns'] },
          background,
        },
        defaultProps: { count: '2', background: 'light', left: [], middle: [], right: [] },
        resolveFields: (data, { fields }) => {
          if (data.props.count === '3') return fields
          // eslint-disable-next-line @typescript-eslint/no-unused-vars
          const { middle, ...rest } = fields
          return rest as typeof fields
        },
        render: ({ count, left: Left, middle: Middle, right: Right, ...p }) => {
          const n = count === '3' ? 3 : 2
          return (
            <Section p={p} extra=" lo-tight">
              <div className={`lo-columns lo-cols-${n}`}>
                <Left minEmptyHeight={80} />
                {n === 3 && <Middle minEmptyHeight={80} />}
                <Right minEmptyHeight={80} />
              </div>
            </Section>
          )
        },
      },
    },
  }
}
