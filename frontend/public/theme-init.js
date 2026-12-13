// Apply the saved theme before first paint to avoid a light flash in dark mode. A file (not an inline script) so
// the app's Content-Security-Policy can allow scripts from this site only.
try {
  var t = localStorage.getItem('sc-theme') || 'system'
  if (t === 'dark' || (t === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches))
    document.documentElement.classList.add('dark')
} catch (e) {}
