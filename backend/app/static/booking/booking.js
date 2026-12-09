/* Lead Orbit booking page runtime (hosted page, embed iframe and the manage page). Vanilla JS, no dependencies. */
(function () {
  'use strict'
  var cfgEl = document.getElementById('bk-config')
  if (!cfgEl) return
  var cfg = JSON.parse(cfgEl.textContent || '{}')
  var qs = new URLSearchParams(location.search)
  var inFrame = window.parent !== window
  var $ = function (id) { return document.getElementById(id) }
  var guessTz = 'UTC'
  try { guessTz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' } catch (e) { /* keep UTC */ }
  var tz = cfg.mode === 'manage' ? cfg.timezone || guessTz : guessTz
  var month = null // {y, m} (m 0-based) in the visitor's zone
  var days = {} // 'YYYY-MM-DD' -> [ISO]
  var selectedDate = null
  var chosen = null
  var busy = false

  function post(type, extra) {
    if (!inFrame) return
    var msg = { source: 'leadorbit-booking', iid: cfg.iid || qs.get('iid') || '', type: type }
    for (var k in extra || {}) msg[k] = extra[k]
    try { window.parent.postMessage(msg, '*') } catch (e) { /* ignore */ }
  }
  function resize() { post('resize', { height: document.documentElement.scrollHeight }) }
  if (window.ResizeObserver) new ResizeObserver(resize).observe(document.body)
  else setInterval(resize, 500)

  function call(method, path, body) {
    return fetch(cfg.api + path, { method: method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined, credentials: 'omit' })
      .then(function (r) { return r.json().catch(function () { return {} }).then(function (b) { return { ok: r.ok, status: r.status, body: b } }) })
  }
  function fmt(iso, opts) {
    var o = { timeZone: tz }
    for (var k in opts) o[k] = opts[k]
    try { return new Intl.DateTimeFormat(undefined, o).format(new Date(iso)) } catch (e) { o.timeZone = 'UTC'; return new Intl.DateTimeFormat(undefined, o).format(new Date(iso)) }
  }
  function longWhen(iso) { return fmt(iso, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', hour: 'numeric', minute: '2-digit' }) + ' (' + tz.replace(/_/g, ' ') + ')' }
  function pad(n) { return (n < 10 ? '0' : '') + n }
  function todayIn(zone) {
    var p = {}
    try { new Intl.DateTimeFormat('en-CA', { timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date()).forEach(function (x) { p[x.type] = x.value }) } catch (e) { return new Date() }
    return new Date(Number(p.year), Number(p.month) - 1, Number(p.day))
  }
  function status(text) { var s = $('sc-status'); if (s) s.textContent = text || '' }

  // ------------------------------------------------------------ time zone
  function setupTz() {
    var sel = $('bk-tz')
    if (!sel) return
    var zones = []
    try { zones = Intl.supportedValuesOf('timeZone') } catch (e) { zones = ['UTC', 'Asia/Kolkata', 'Asia/Dubai', 'Europe/London', 'America/New_York', 'America/Los_Angeles', 'Asia/Singapore', 'Australia/Sydney'] }
    if (zones.indexOf(tz) < 0) zones.unshift(tz)
    if (zones.indexOf('UTC') < 0) zones.push('UTC')
    sel.innerHTML = ''
    zones.forEach(function (z) { var o = document.createElement('option'); o.value = z; o.textContent = z.replace(/_/g, ' '); if (z === tz) o.selected = true; sel.appendChild(o) })
    sel.addEventListener('change', function () { tz = sel.value; load() })
  }

  // ------------------------------------------------------------ calendar
  function lastAllowed() { var t = todayIn(tz); t.setDate(t.getDate() + (cfg.max_days_ahead || 30)); return t }
  function load() {
    var cal = $('bk-cal')
    if (!cal) return
    var today = todayIn(tz)
    if (!month) month = { y: today.getFullYear(), m: today.getMonth() }
    var first = new Date(month.y, month.m, 1)
    var start = first < today ? today : first
    var end = new Date(month.y, month.m + 1, 0)
    var n = Math.max(1, Math.round((end - start) / 864e5) + 1)
    var p = new URLSearchParams({ start: start.getFullYear() + '-' + pad(start.getMonth() + 1) + '-' + pad(start.getDate()), days: String(n), tz: tz })
    if (cfg.manage_token) p.set('token', cfg.manage_token)
    $('bk-slots').innerHTML = '<p class="bk-empty">Loading available times…</p>'
    call('GET', '/' + encodeURIComponent(cfg.public_id) + '/slots?' + p.toString()).then(function (r) {
      days = (r.ok && r.body.days) || {}
      if (!selectedDate || !days[selectedDate]) selectedDate = Object.keys(days).sort()[0] || null
      drawCalendar()
      drawSlots(r.ok ? null : (r.body.error && r.body.error.message) || 'Could not load times. Please try again.')
    }).catch(function () { drawCalendar(); drawSlots('Could not load times. Check your connection and try again.') })
  }
  function drawCalendar() {
    var cal = $('bk-cal')
    var today = todayIn(tz)
    var label = new Intl.DateTimeFormat(undefined, { month: 'long', year: 'numeric' }).format(new Date(month.y, month.m, 1))
    var canPrev = new Date(month.y, month.m, 1) > new Date(today.getFullYear(), today.getMonth(), 1)
    var canNext = new Date(month.y, month.m + 1, 1) <= lastAllowed()
    var h = '<div class="bk-cal-head"><button type="button" class="bk-nav" id="bk-prev" aria-label="Previous month"' + (canPrev ? '' : ' disabled') + '>‹</button>' +
      '<span class="bk-cal-title">' + label + '</span><button type="button" class="bk-nav" id="bk-next" aria-label="Next month"' + (canNext ? '' : ' disabled') + '>›</button></div><div class="bk-grid" role="grid">'
    ;['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].forEach(function (d) { h += '<span class="bk-dow">' + d + '</span>' })
    var first = new Date(month.y, month.m, 1)
    var lead = (first.getDay() + 6) % 7
    for (var i = 0; i < lead; i++) h += '<span></span>'
    var count = new Date(month.y, month.m + 1, 0).getDate()
    for (var d = 1; d <= count; d++) {
      var key = month.y + '-' + pad(month.m + 1) + '-' + pad(d)
      var open = days[key] && days[key].length
      h += '<button type="button" class="bk-day' + (open ? ' bk-open' : '') + (key === selectedDate ? ' bk-sel' : '') + '" data-date="' + key + '"' + (open ? '' : ' disabled') +
        ' aria-label="' + key + (open ? ', available' : ', unavailable') + '">' + d + '</button>'
    }
    cal.innerHTML = h + '</div>'
    $('bk-prev').onclick = function () { month = { y: month.m ? month.y : month.y - 1, m: (month.m + 11) % 12 }; selectedDate = null; load() }
    $('bk-next').onclick = function () { month = { y: month.m === 11 ? month.y + 1 : month.y, m: (month.m + 1) % 12 }; selectedDate = null; load() }
    cal.querySelectorAll('.bk-open').forEach(function (b) { b.onclick = function () { selectedDate = b.getAttribute('data-date'); drawCalendar(); drawSlots() } })
  }
  function drawSlots(err) {
    var box = $('bk-slots')
    if (err) { box.innerHTML = '<p class="bk-empty"></p>'; box.firstChild.textContent = err; return }
    if (!selectedDate) {
      box.innerHTML = '<p class="bk-empty">No times left this month. Try the next month.</p>'
      return
    }
    var parts = selectedDate.split('-')
    var title = new Intl.DateTimeFormat(undefined, { weekday: 'long', day: 'numeric', month: 'long' }).format(new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2])))
    var h = '<p class="bk-slots-title">' + title + '</p>'
    days[selectedDate].forEach(function (iso) { h += '<button type="button" class="bk-slot" data-start="' + iso + '">' + fmt(iso, { hour: 'numeric', minute: '2-digit' }) + '</button>' })
    box.innerHTML = h
    box.querySelectorAll('.bk-slot').forEach(function (b) { b.onclick = function () { pick(b.getAttribute('data-start')) } })
  }

  // ------------------------------------------------------------ booking
  function show(step) {
    document.querySelectorAll('.bk-step').forEach(function (s) { s.hidden = s.getAttribute('data-step') !== step })
    resize()
  }
  function pick(iso) {
    chosen = iso
    if (cfg.mode === 'manage') return reschedule(iso)
    $('bk-chosen').textContent = longWhen(iso)
    show('details')
    var n = $('f_name'); if (n) n.focus()
  }
  function val(id) { var el = $('f_' + id); return el ? el.value.trim() : '' }
  function setErr(id, msg) {
    var el = $('e_' + id); if (el) el.textContent = msg || ''
    var input = $('f_' + id); if (input) { if (msg) input.setAttribute('aria-invalid', 'true'); else input.removeAttribute('aria-invalid') }
  }
  function clearErrs() { document.querySelectorAll('.sc-error').forEach(function (e) { e.textContent = '' }); document.querySelectorAll('[aria-invalid]').forEach(function (e) { e.removeAttribute('aria-invalid') }); $('sc-summary').textContent = '' }
  function submit(e) {
    e.preventDefault()
    if (busy || !chosen) return
    clearErrs()
    var errs = {}
    if (!val('name')) errs.name = 'Please enter your name'
    if (cfg.email_required && !val('email')) errs.email = 'Please enter your email address'
    if (cfg.phone_shown && cfg.phone_required && !val('phone')) errs.phone = 'Please enter your phone number'
    var answers = {}
    ;(cfg.custom || []).forEach(function (c) { var v = val('q_' + c.id); if (v) answers[c.id] = v; else if (c.required) errs['q_' + c.id] = 'This field is required' })
    if (Object.keys(errs).length) { for (var k in errs) setErr(k, errs[k]); $('sc-summary').textContent = 'Please check the highlighted fields.'; return }
    busy = true
    $('bk-submit').disabled = true
    status('Booking…')
    call('POST', '/' + encodeURIComponent(cfg.public_id) + '/book', {
      start: chosen, timezone: tz, name: val('name'), email: val('email') || null, phone: cfg.phone_shown ? val('phone') || null : null,
      phone_country: cfg.default_country || null, answers: answers, render_token: cfg.token, hp: ($('bk_website') || {}).value || '',
      page_url: cfg.hosted ? location.href : qs.get('page') || null,
      marketing_consent: !!($('f_marketing_consent') || {}).checked,
    }).then(function (r) {
      busy = false
      $('bk-submit').disabled = false
      status('')
      if (r.ok) return done(r.body)
      var err = (r.body && r.body.error) || {}
      if (err.code === 'INVALID_FIELDS' && err.details && err.details.fields) {
        for (var f in err.details.fields) setErr(f === 'name' || f === 'email' || f === 'phone' ? f : 'q_' + f, err.details.fields[f])
      }
      if (err.code === 'SLOT_TAKEN') { show('pick'); load() }
      $('sc-summary').textContent = err.message || 'Something went wrong. Please try again.'
      resize()
    }).catch(function () { busy = false; $('bk-submit').disabled = false; status('Network error. Please try again.') })
  }
  function done(body) {
    var b = body.booking
    $('bk-done-when').textContent = longWhen((b && b.start) || chosen)
    $('bk-done-msg').textContent = body.message || ''
    var links = $('bk-done-links')
    links.innerHTML = ''
    if (b && b.calendar) {
      links.appendChild(document.createTextNode('Add to calendar: '))
      ;[['Google', b.calendar.google], ['Outlook', b.calendar.outlook]].forEach(function (x) {
        if (!x[1]) return
        var a = document.createElement('a'); a.href = x[1]; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = x[0]; links.appendChild(a)
      })
    }
    var pay = $('bk-done-pay')
    if (pay) {
      pay.innerHTML = ''
      if (b && b.payment && b.payment.url) {
        pay.appendChild(document.createTextNode('Payment due: ₹' + Number(b.payment.amount).toLocaleString('en-IN', { minimumFractionDigits: 2 }) + '. '))
        var pa = document.createElement('a'); pa.href = b.payment.url; pa.target = '_blank'; pa.rel = 'noopener noreferrer'
        pa.className = 'sc-btn bk-pay-btn'; pa.textContent = 'Pay now by UPI'; pay.appendChild(pa)
      }
      pay.hidden = !pay.firstChild
    }
    show('done')
    post('booked', {})
    var d = document.querySelector('.bk-done'); if (d) d.focus()
  }

  // ------------------------------------------------------------ manage
  function reschedule(iso) {
    if (busy) return
    if (!window.confirm('Move your booking to ' + longWhen(iso) + '?')) return
    busy = true
    status('Moving your booking…')
    call('POST', '/manage/' + encodeURIComponent(cfg.manage_token) + '/reschedule', { start: iso, timezone: tz }).then(function (r) {
      busy = false
      if (!r.ok) { status((r.body.error && r.body.error.message) || 'Could not reschedule. Please try again.'); load(); return }
      $('bk-current').textContent = longWhen(r.body.booking.start)
      $('bk-status').textContent = 'Rescheduled. We have emailed you the new details.'
      $('bk-resched').hidden = true
      document.querySelector('.bk-manage-actions').hidden = true
      if (r.body.booking.manage_url) setTimeout(function () { location.href = r.body.booking.manage_url }, 2500)
      status('')
    }).catch(function () { busy = false; status('Network error. Please try again.') })
  }
  function setupManage() {
    $('bk-current').textContent = longWhen(cfg.start)
    if (!cfg.open) return
    $('bk-show-cancel').onclick = function () { $('bk-cancel-form').hidden = false; $('bk-resched').hidden = true; resize() }
    $('bk-show-reschedule').onclick = function () { $('bk-resched').hidden = false; $('bk-cancel-form').hidden = true; setupTz(); load() }
    $('bk-cancel-form').addEventListener('submit', function (e) {
      e.preventDefault()
      if (busy) return
      busy = true
      status('Cancelling…')
      call('POST', '/manage/' + encodeURIComponent(cfg.manage_token) + '/cancel', { reason: $('bk-reason').value.trim() || null }).then(function (r) {
        busy = false
        if (!r.ok) { status((r.body.error && r.body.error.message) || 'Could not cancel. Please try again.'); return }
        $('bk-status').textContent = 'Your booking is cancelled. We have emailed you a confirmation.'
        $('bk-cancel-form').hidden = true
        document.querySelector('.bk-manage-actions').hidden = true
        status('')
      }).catch(function () { busy = false; status('Network error. Please try again.') })
    })
  }

  // Prefill from the link (?name=&email=&phone=), e.g. a lead form that sends people on to this page.
  function prefill() {
    ;['name', 'email', 'phone'].forEach(function (k) {
      var v = qs.get(k), el = $('f_' + k)
      if (v && el && !el.value) el.value = v.slice(0, 320)
    })
  }

  if (cfg.mode === 'manage') setupManage()
  else {
    prefill()
    setupTz()
    load()
    $('bk-form').addEventListener('submit', submit)
    $('bk-back').onclick = function () { show('pick') }
  }
  resize()
})()
