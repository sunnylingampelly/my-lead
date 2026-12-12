// Writes Lead Orbit's own product knowledge for the website assistant (Platform admin > Website assistant):
// every product page's description, features, compliance notes, pricing notes and FAQs, plus the home page FAQ.
// Prices and plan limits are NOT written here: the backend reads them live from the billing code.
//
//   node scripts/export-assistant-knowledge.mjs
//
// Output: backend/app/services/platform_assistant/knowledge/products.md (commit it; the backend syncs it into
// the assistant's knowledge on its next check).
import { build } from 'esbuild'
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { fileURLToPath, pathToFileURL } from 'node:url'
import path from 'node:path'

const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '..')
const out = path.resolve(root, '../backend/app/services/platform_assistant/knowledge/products.md')

const bundle = await build({
  entryPoints: [path.join(root, 'src/modules/marketing/products.ts')],
  bundle: true,
  platform: 'node',
  format: 'esm',
  outfile: path.join(root, 'node_modules/.cache/assistant-knowledge/products.mjs'),
  logLevel: 'silent',
  alias: { '@': path.join(root, 'src') },
  external: ['react', 'react/jsx-runtime', 'react-dom'],
})
void bundle
const tmp = path.join(root, 'node_modules/.cache/assistant-knowledge/products.mjs')
mkdirSync(path.dirname(tmp), { recursive: true })
const mod = await import(pathToFileURL(tmp).href)
rmSync(path.dirname(tmp), { recursive: true, force: true })
const clean = (s) => String(s ?? '').replace(/\s+/g, ' ').trim()

// FAQ arrays written as { q: '...', a: '...' } in page components (not exported).
function faqsIn(file) {
  const src = readFileSync(path.join(root, file), 'utf8')
  const re = /q:\s*'((?:[^'\\]|\\.)*)',\s*a:\s*'((?:[^'\\]|\\.)*)'/g
  return [...src.matchAll(re)].map((m) => ({ q: m[1].replace(/\\'/g, "'"), a: m[2].replace(/\\'/g, "'") }))
}

const lines = ['# Lead Orbit products', '']
for (const p of mod.PRODUCTS) {
  lines.push(`## ${p.name}${p.soon ? ' (coming soon)' : ''}`, '')
  lines.push(clean(p.line), '', clean(p.meta?.description), '', clean(p.hero?.subhead), '')
  for (const f of p.features ?? []) {
    lines.push(`### ${clean(f.title)}`, clean(f.text))
    for (const b of f.bullets ?? []) lines.push(`- ${clean(b)}`)
    lines.push('')
  }
  for (const u of p.useCases ?? []) lines.push(`- Example (${clean(u.industry)}): ${clean(u.text)}`)
  if (p.useCases?.length) lines.push('')
  for (const c of p.compliance ?? []) lines.push(`- ${clean(c.title)}: ${clean(c.text)}`)
  if (p.compliance?.length) lines.push('')
  if (p.pricing?.note) lines.push(`Pricing note: ${clean(p.pricing.note)}`, '')
  for (const f of p.faq ?? []) lines.push(`Q: ${clean(f.q)}`, `A: ${clean(f.a)}`, '')
}
const home = faqsIn('src/modules/marketing/HomePage.tsx')
if (home.length) {
  lines.push('## Frequently asked questions', '')
  for (const f of home) lines.push(`Q: ${clean(f.q)}`, `A: ${clean(f.a)}`, '')
}
writeFileSync(out, lines.join('\n').replace(/\n{3,}/g, '\n\n').trim() + '\n', 'utf8')
console.log(`Wrote ${out} (${mod.PRODUCTS.length} products, ${home.length} home FAQs)`)
