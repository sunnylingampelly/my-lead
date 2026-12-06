/* Lead Orbit booking pages loader. Inline: <div data-leadorbit-booking="ID"></div>.
   Pop-up: any element with data-leadorbit-booking-popup="ID". Pages render in isolated iframes. */
(function () {
  'use strict'
  if (window.LeadOrbitBooking) { window.LeadOrbitBooking.scan(); return }
  var me = document.currentScript || document.querySelector('script[src*="/embed/booking.js"]')
  var BASE = me ? new URL(me.src, location.href).origin : ''
  var frames = {}
  var seq = 0
  var openEl = null
  var lastFocus = null
  var css = '.lob-frame{width:100%;border:0;display:block;min-height:560px;background:transparent}' +
    '.lob-overlay{position:fixed;inset:0;z-index:2147483000;background:rgba(15,23,42,.55);display:flex;align-items:center;justify-content:center;padding:16px}' +
    '.lob-panel{position:relative;background:#fff;border-radius:14px;width:100%;max-width:900px;max-height:calc(100vh - 32px);overflow:auto;box-shadow:0 20px 60px rgba(15,23,42,.35)}' +
    '.lob-close{position:absolute;top:8px;right:8px;width:36px;height:36px;border:0;border-radius:50%;background:rgba(15,23,42,.06);color:#0f172a;font:20px/36px system-ui,sans-serif;cursor:pointer;z-index:1}'
  var style = document.createElement('style')
  style.textContent = css
  document.head.appendChild(style)

  function makeFrame(id) {
    var iid = 'b' + ++seq
    var p = new URLSearchParams({ iid: iid, page: location.href.slice(0, 1500) })
    var f = document.createElement('iframe')
    f.className = 'lob-frame'
    f.src = BASE + '/embed/booking/' + encodeURIComponent(id) + '?' + p.toString()
    f.title = 'Book a time'
    f.setAttribute('scrolling', 'no')
    frames[iid] = f
    return f
  }
  function mount(el) {
    if (el.getAttribute('data-lob-mounted')) return
    var id = el.getAttribute('data-leadorbit-booking')
    if (!id) return
    el.setAttribute('data-lob-mounted', '1')
    el.appendChild(makeFrame(id))
  }
  function close() {
    if (!openEl) return
    openEl.remove()
    openEl = null
    document.removeEventListener('keydown', onKey, true)
    if (lastFocus && lastFocus.focus) lastFocus.focus()
  }
  function onKey(e) { if (e.key === 'Escape') close() }
  function open(id) {
    if (openEl) close()
    lastFocus = document.activeElement
    var overlay = document.createElement('div')
    overlay.className = 'lob-overlay'
    var panel = document.createElement('div')
    panel.className = 'lob-panel'
    panel.setAttribute('role', 'dialog')
    panel.setAttribute('aria-modal', 'true')
    panel.setAttribute('aria-label', 'Book a time')
    var btn = document.createElement('button')
    btn.type = 'button'
    btn.className = 'lob-close'
    btn.setAttribute('aria-label', 'Close')
    btn.innerHTML = '&times;'
    btn.addEventListener('click', close)
    panel.appendChild(btn)
    panel.appendChild(makeFrame(id))
    overlay.appendChild(panel)
    overlay.addEventListener('click', function (e) { if (e.target === overlay) close() })
    document.body.appendChild(overlay)
    openEl = overlay
    document.addEventListener('keydown', onKey, true)
    btn.focus()
  }
  function scan() { document.querySelectorAll('[data-leadorbit-booking]').forEach(mount) }
  document.addEventListener('click', function (e) {
    var t = e.target && e.target.closest ? e.target.closest('[data-leadorbit-booking-popup]') : null
    if (!t) return
    e.preventDefault()
    open(t.getAttribute('data-leadorbit-booking-popup'))
  })
  window.addEventListener('message', function (e) {
    if (e.origin !== BASE) return
    var d = e.data
    if (!d || d.source !== 'leadorbit-booking' || !frames[d.iid]) return
    if (d.type === 'resize' && d.height > 0) frames[d.iid].style.height = Math.min(d.height, 5000) + 'px'
  })
  if (window.MutationObserver) {
    var timer = null
    new MutationObserver(function () { clearTimeout(timer); timer = setTimeout(scan, 50) }).observe(document.documentElement, { childList: true, subtree: true })
  }
  window.LeadOrbitBooking = { scan: scan, open: open, close: close }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', scan)
  else scan()
})()
