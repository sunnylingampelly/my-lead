import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { defineConfig, loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { sentryVitePlugin } from '@sentry/vite-plugin'

/** Builds the hand-written service worker (pwa/sw.js) into dist/sw.js, filling in this build's version and the
 * app shell to precache: the entry chunk with its static imports and CSS, plus the offline page's needs. */
function serviceWorker(): Plugin {
  return {
    name: 'pwa-service-worker',
    apply: 'build',
    generateBundle(_options, bundle) {
      const template = readFileSync(path.resolve(__dirname, 'pwa/sw.js'), 'utf8')
      const shell = new Set<string>()
      for (const item of Object.values(bundle)) {
        if (item.type !== 'chunk' || !item.isEntry) continue
        shell.add(item.fileName)
        item.imports.forEach((f) => shell.add(f))
        item.viteMetadata?.importedCss.forEach((f) => shell.add(f))
      }
      const precache = [
        ...[...shell].map((f) => `/${f}`),
        '/manifest.webmanifest',
        '/favicon.svg',
        '/icons/icon-192.png',
        '/icons/logo-mark.png',
        '/icons/badge-96.png',
      ]
      const version = createHash('sha256')
        .update(template)
        .update(Object.keys(bundle).sort().join('\n'))
        .digest('hex')
        .slice(0, 12)
      this.emitFile({
        type: 'asset',
        fileName: 'sw.js',
        source: template
          .replace("const VERSION = '__BUILD_VERSION__'", `const VERSION = '${version}'`)
          .replace('const PRECACHE = __PRECACHE__', `const PRECACHE = ${JSON.stringify(precache)}`),
      })
    },
  }
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = env.VITE_PROXY_TARGET || 'http://127.0.0.1:8010'
  // Readable production stack traces in Sentry: with a Sentry auth token at build time, source maps are made,
  // uploaded to the leadorbit-frontend project and then deleted from dist, so they are never served publicly.
  // Without a token the build is unchanged (no maps).
  const sentryToken = env.SENTRY_AUTH_TOKEN || process.env.SENTRY_AUTH_TOKEN
  return {
    plugins: [
      react(),
      serviceWorker(),
      ...(sentryToken
        ? [
            sentryVitePlugin({
              org: 'leadorbit',
              project: 'leadorbit-frontend',
              authToken: sentryToken,
              sourcemaps: { filesToDeleteAfterUpload: ['./dist/**/*.map'] },
              telemetry: false,
            }),
          ]
        : []),
    ],
    resolve: { alias: { '@': path.resolve(__dirname, './src') } },
    build: {
      sourcemap: sentryToken ? 'hidden' : false,
      rollupOptions: {
        output: {
          // Heavy libraries get their own long-cached chunks, loaded only by the pages that use them.
          manualChunks(id) {
            // React and the CommonJS interop helpers are shared by everything: pin them to one vendor chunk,
            // otherwise Rollup folds them into the first manual chunk that needs them and the entry then
            // imports (and preloads) the charts / flow chunks on every page.
            if (id.includes('commonjsHelpers')) return 'vendor'
            if (!id.includes('node_modules')) return undefined
            if (/[\\/]node_modules[\\/](react|react-dom|scheduler|react-is|use-sync-external-store|clsx)[\\/]/.test(id)) return 'vendor'
            if (/[\\/]node_modules[\\/](@xyflow|d3-zoom|d3-drag|d3-selection|d3-transition)[\\/]/.test(id)) return 'flow'
            if (/[\\/]node_modules[\\/](recharts|d3-[^\\/]+|victory-vendor|internmap|decimal\.js-light)[\\/]/.test(id)) return 'charts'
            if (/[\\/]node_modules[\\/](grapesjs|grapesjs-preset-newsletter)[\\/]/.test(id)) return 'editor'
            // Animation library: only the public marketing site uses it.
            if (/[\\/]node_modules[\\/](framer-motion|motion-dom|motion-utils)[\\/]/.test(id)) return 'motion'
            return undefined
          },
        },
      },
    },
    server: {
      port: 5173,
      strictPort: true,
      // Same-origin API keeps the httpOnly refresh cookie first-party.
      proxy: {
        // ws: Lead Orbit Meet's signalling and AI-call relays are WebSockets under /api.
        '/api': { target, changeOrigin: false, ws: true },
        '/docs': { target },
        // Embeds (lead forms, chat widget) are served by the backend.
        '/embed': { target },
        // The Claude connector: its MCP endpoint and OAuth discovery documents.
        '^/mcp/?$': { target },
        '/.well-known/oauth-': { target },
      },
    },
  }
})
