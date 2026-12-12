/*! Lead Orbit chat widget loader. Paste: <script src=".../embed/chat.js" data-bot="KEY" async></script>
 *  JS API: LeadOrbit.chat.open() / close() / toggle() / identify({name, email, phone})
 *          / setAttributes({...}) / on('lead' | 'open' | 'close' | 'message', fn) / off(event, fn)
 *  The launcher lives in a closed shadow root (no style clashes with the page); the chat itself runs in an
 *  iframe served by Lead Orbit, isolated from the page. Messages between them are origin-checked. */
(function () {
  "use strict";
  var w = window, d = document;
  // window.LeadOrbit; window.Signalcraft (the platform's former name) stays an alias for snippets already pasted.
  var root = (w.LeadOrbit = w.LeadOrbit || w.Signalcraft || {});
  w.Signalcraft = root;
  if (root.chat && root.chat._loaded) return;
  var script = d.currentScript || d.querySelector('script[data-bot][src*="/embed/chat.js"]');
  var key = script && script.getAttribute("data-bot");
  if (!key) return;
  var base = new URL(script.src, location.href).origin;
  var VERSION = "__SC_VERSION__";
  var listeners = {}, pending = [], frame = null, ready = false, isOpen = false, cfg = null, ui = null;
  var earlier = root.chat && root.chat.q ? root.chat.q : [];

  function emit(name, data) {
    (listeners[name] || []).slice().forEach(function (fn) {
      try { fn(data); } catch (e) { if (w.console) console.error(e); }
    });
  }
  function post(msg) {
    msg = Object.assign({ sc: 1 }, msg);
    if (frame && ready) frame.contentWindow.postMessage(msg, base);
    else pending.push(msg);
  }
  function pageInfo() {
    return { type: "page", url: location.href, title: d.title, referrer: d.referrer, host: location.origin };
  }

  var api = {
    _loaded: true,
    open: function () { if (ui) openChat(true); else pending.push({ sc: 1, type: "__open" }); },
    close: function () { if (ui) closeChat(); },
    toggle: function () { if (isOpen) api.close(); else api.open(); },
    identify: function (data) {
      if (!data || typeof data !== "object") return;
      post({ type: "identify", data: { name: data.name, email: data.email, phone: data.phone } });
    },
    setAttributes: function (attrs) {
      if (attrs && typeof attrs === "object") post({ type: "attributes", data: attrs });
    },
    on: function (name, fn) { if (typeof fn === "function") (listeners[name] = listeners[name] || []).push(fn); },
    off: function (name, fn) { listeners[name] = (listeners[name] || []).filter(function (f) { return f !== fn; }); },
  };
  root.chat = api;
  earlier.forEach(function (c) { try { api[c[0]].apply(api, [].slice.call(c, 1)); } catch (e) { /* ignore */ } });

  function mobile() { return w.matchMedia && w.matchMedia("(max-width: 640px)").matches; }
  function pathMatches(paths) {
    if (!paths || !paths.length) return true;
    var p = location.pathname;
    return paths.some(function (pat) {
      pat = String(pat || "").trim();
      if (!pat) return false;
      if (pat.charAt(pat.length - 1) === "*") return p.indexOf(pat.slice(0, -1)) === 0;
      return p === pat || p === pat.replace(/\/$/, "");
    });
  }

  var ICONS = {
    chat: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3h11A2.5 2.5 0 0 1 20 5.5v8a2.5 2.5 0 0 1-2.5 2.5H10l-4.2 3.6c-.5.4-1.3.1-1.3-.6V16A2.5 2.5 0 0 1 4 13.5z"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.6 9.3a2.5 2.5 0 0 1 4.8 1c0 1.7-2.4 2.2-2.4 3.7" stroke="#fff" stroke-width="1.8" fill="none" stroke-linecap="round"/><circle cx="12" cy="17" r="1.1" fill="#fff"/>',
    sparkles: '<path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8zM18.5 14l.9 2.1 2.1.9-2.1.9-.9 2.1-.9-2.1-2.1-.9 2.1-.9z"/>',
    wave: '<path d="M7.5 11.5V6a1.5 1.5 0 0 1 3 0v4.5V4.8a1.5 1.5 0 0 1 3 0v5.7V6a1.5 1.5 0 0 1 3 0v8a6 6 0 0 1-6 6h-.6a6 6 0 0 1-4.6-2.2L3 14.6a1.5 1.5 0 0 1 2.2-2z"/>',
    close: '<path d="M6 6l12 12M18 6L6 18" stroke="#fff" stroke-width="2.2" stroke-linecap="round" fill="none"/>',
  };
  function svg(name) {
    return '<span class="ico"><svg viewBox="0 0 24 24" width="26" height="26" fill="#fff" aria-hidden="true" focusable="false">' + ICONS[name] + "</svg></span>";
  }
  function launcherHtml(a) {
    return svg(ICONS[a.launcher_icon] ? a.launcher_icon : "chat") + (a.launcher_text ? "<span>" + esc(a.launcher_text) + "</span>" : "") +
      '<span class="badge" hidden></span><span class="dot" aria-hidden="true"></span>';
  }
  // Swap the launcher's icon with a quick rotate-and-fade.
  function setLauncher(html) {
    if (!ui) return;
    ui.btn.classList.add("swap");
    setTimeout(function () {
      ui.btn.innerHTML = html;
      ui.badge = ui.btn.querySelector(".badge");
      ui.btn.classList.remove("swap");
    }, 120);
  }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function css(a) {
    var side = a.position === "left" ? "left" : "right";
    var x = (a.offset_x | 0) + "px", y = (a.offset_y | 0) + "px";
    return ":host{all:initial}" +
      "*{box-sizing:border-box;font-family:Inter,system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif}" +
      ".wrap{position:fixed;z-index:2147483000;" + side + ":" + x + ";bottom:" + y + ";display:flex;flex-direction:column;align-items:" + (side === "left" ? "flex-start" : "flex-end") + ";gap:12px;pointer-events:none}" +
      ".wrap>*{pointer-events:auto}" +
      ".btn{display:flex;align-items:center;justify-content:center;gap:8px;height:58px;min-width:58px;padding:0 16px;border:0;border-radius:29px;background:var(--c);background-image:linear-gradient(135deg,var(--c) 0%,color-mix(in srgb,var(--c) 72%,#1e1b4b) 100%);color:#fff;cursor:pointer;box-shadow:0 10px 28px -6px color-mix(in srgb,var(--c) 60%,transparent),0 4px 12px rgba(15,23,42,.18),inset 0 1px 0 rgba(255,255,255,.18);transition:transform .2s ease,box-shadow .2s ease;font-size:15px;font-weight:600;letter-spacing:-.01em;position:relative}" +
      ".btn:hover{transform:translateY(-2px) scale(1.03);box-shadow:0 14px 34px -6px color-mix(in srgb,var(--c) 65%,transparent),0 6px 16px rgba(15,23,42,.2),inset 0 1px 0 rgba(255,255,255,.18)}" +
      ".btn:active{transform:scale(.97)}" +
      // With a text label the launcher is a slimmer pill; icon-only stays a round 58px button.
      ".btn.text{height:46px;min-width:46px;border-radius:23px;padding:0 18px 0 14px;font-size:14px}" +
      ".btn.text svg{width:20px;height:20px}" +
      ".btn.text .dot{bottom:1px;width:12px;height:12px}" +
      ".btn:focus-visible{outline:3px solid #fff;outline-offset:2px;box-shadow:0 0 0 6px var(--c)}" +
      // Attention: a soft ring pulses a few times after the page loads, until the visitor interacts.
      ".btn.pulse::before,.btn.pulse::after{content:'';position:absolute;inset:0;border-radius:inherit;border:2px solid var(--c);opacity:0;animation:ring 2.4s ease-out 1.2s 3;pointer-events:none}" +
      ".btn.pulse::after{animation-delay:1.9s}" +
      "@keyframes ring{0%{opacity:.55;transform:scale(1)}100%{opacity:0;transform:scale(1.55)}}" +
      ".btn .ico{display:inline-flex;transition:transform .25s ease,opacity .2s ease}" +
      ".btn.swap .ico{transform:rotate(-90deg) scale(.6);opacity:0}" +
      ".dot{position:absolute;bottom:3px;" + (side === "left" ? "left" : "right") + ":3px;width:13px;height:13px;border-radius:50%;background:#22c55e;border:2.5px solid #fff;box-shadow:0 0 0 1px rgba(15,23,42,.06)}" +
      ".wrap.open .dot{display:none}" +
      ".badge{position:absolute;top:-4px;" + (side === "left" ? "right" : "left") + ":-4px;min-width:20px;height:20px;padding:0 6px;border-radius:10px;background:#ef4444;color:#fff;font-size:12px;font-weight:700;line-height:20px;text-align:center;border:2px solid #fff}" +
      ".badge[hidden],.bubble[hidden],.frame[hidden]{display:none}" +
      ".frame{width:390px;height:min(660px,calc(100vh - 110px));border:0;border-radius:22px;box-shadow:0 24px 64px -12px rgba(15,23,42,.35),0 0 0 1px rgba(15,23,42,.06);background:#fff;color-scheme:normal;animation:open .22s cubic-bezier(.2,.9,.3,1.2);transform-origin:bottom " + side + "}" +
      "@keyframes open{from{opacity:0;transform:translateY(10px) scale(.97)}to{opacity:1;transform:none}}" +
      // Welcome popup: a card with the bot's face, a short typing pause, the message and quick replies.
      ".bubble{width:312px;max-width:calc(100vw - 32px);background:#fff;color:#0f172a;border-radius:20px;padding:0;box-shadow:0 22px 50px -12px rgba(15,23,42,.38),0 0 0 1px rgba(15,23,42,.06);font-size:14px;line-height:1.5;position:relative;cursor:pointer;animation:pop .45s cubic-bezier(.2,.9,.3,1.25);overflow:hidden;transform-origin:bottom " + side + "}" +
      ".bubble .top{display:flex;align-items:center;gap:10px;padding:14px 40px 12px 14px;background:linear-gradient(135deg,color-mix(in srgb,var(--c) 10%,#fff),#fff)}" +
      ".bubble .av{width:38px;height:38px;border-radius:50%;flex:none;display:flex;align-items:center;justify-content:center;background:linear-gradient(135deg,var(--c),color-mix(in srgb,var(--c) 60%,#1e1b4b));position:relative}" +
      ".bubble .av img{width:100%;height:100%;border-radius:50%;object-fit:cover}" +
      ".bubble .av svg{width:20px;height:20px}" +
      ".bubble .av i{position:absolute;right:-1px;bottom:-1px;width:11px;height:11px;border-radius:50%;background:#22c55e;border:2px solid #fff}" +
      ".bubble .nm{font-weight:650;font-size:14px;letter-spacing:-.01em;color:#0f172a;line-height:1.25}" +
      ".bubble .st{font-size:12px;color:#16a34a;font-weight:500}" +
      ".bubble .msg{padding:2px 16px 14px;color:#334155;min-height:22px}" +
      ".bubble .typing{display:inline-flex;gap:4px;padding:6px 0}" +
      ".bubble .typing b{width:7px;height:7px;border-radius:50%;background:#94a3b8;animation:blink 1s infinite ease-in-out}" +
      ".bubble .typing b:nth-child(2){animation-delay:.15s}.bubble .typing b:nth-child(3){animation-delay:.3s}" +
      "@keyframes blink{0%,80%,100%{opacity:.3;transform:translateY(0)}40%{opacity:1;transform:translateY(-3px)}}" +
      ".bubble .chips{display:flex;flex-wrap:wrap;gap:6px;padding:0 14px 14px}" +
      ".bubble .chip{border:1px solid color-mix(in srgb,var(--c) 30%,#e2e8f0);background:color-mix(in srgb,var(--c) 6%,#fff);color:color-mix(in srgb,var(--c) 80%,#0f172a);border-radius:999px;padding:7px 12px;font-size:13px;font-weight:550;cursor:pointer;transition:background .15s ease,transform .15s ease}" +
      ".bubble .chip:hover{background:var(--c);color:#fff;border-color:var(--c);transform:translateY(-1px)}" +
      ".bubble .x{position:absolute;top:10px;right:10px;width:24px;height:24px;border:0;border-radius:12px;background:rgba(15,23,42,.06);color:#334155;cursor:pointer;font-size:15px;line-height:24px;padding:0}" +
      ".bubble .x:hover{background:rgba(15,23,42,.12)}" +
      "@keyframes pop{from{opacity:0;transform:translateY(14px) scale(.92)}to{opacity:1;transform:none}}" +
      "@media (max-width:640px){.frame{width:calc(100vw - 24px);height:calc(100vh - 100px)}" +
      (a.mobile_fullscreen ? ".wrap.open{inset:0;left:0;right:0;bottom:0;gap:0}.wrap.open .frame{width:100vw;height:100%;height:100dvh;border-radius:0}.wrap.open .btn{display:none}" : "") + "}" +
      "@media (prefers-reduced-motion:reduce){.btn,.bubble,.frame,.btn .ico,.bubble .typing b{transition:none;animation:none}.btn.pulse::before,.btn.pulse::after{display:none}}";
  }

  function build(c) {
    var a = c.appearance || {};
    var host = d.createElement("div");
    host.id = "leadorbit-chat";
    host.setAttribute("data-leadorbit", "chat");
    var shadow = host.attachShadow ? host.attachShadow({ mode: "closed" }) : host;
    var style = d.createElement("style");
    style.textContent = css(a);
    var wrap = d.createElement("div");
    wrap.className = "wrap";
    wrap.style.setProperty("--c", /^#[0-9a-f]{6}$/i.test(a.color || "") ? a.color : "#4f46e5");
    var bubble = d.createElement("div");
    bubble.className = "bubble";
    bubble.hidden = true;
    bubble.setAttribute("role", "status");
    var btn = d.createElement("button");
    btn.type = "button";
    btn.className = "btn pulse" + (a.launcher_text ? " text" : "");
    btn.setAttribute("aria-label", "Open chat");
    btn.setAttribute("aria-expanded", "false");
    btn.innerHTML = launcherHtml(a);
    wrap.appendChild(bubble);
    wrap.appendChild(btn);
    shadow.appendChild(style);
    shadow.appendChild(wrap);
    (d.body || d.documentElement).appendChild(host);
    return { host: host, shadow: shadow, wrap: wrap, btn: btn, bubble: bubble, badge: btn.querySelector(".badge"), a: a };
  }

  function makeFrame() {
    if (frame) return frame;
    frame = d.createElement("iframe");
    frame.className = "frame";
    frame.hidden = true;
    frame.title = (cfg && cfg.name ? cfg.name + " " : "") + "chat";
    frame.setAttribute("allow", "clipboard-write");
    frame.src = base + "/embed/chat/" + encodeURIComponent(key) + "?v=" + VERSION + "&h=" + encodeURIComponent(location.origin);
    ui.wrap.insertBefore(frame, ui.bubble);
    return frame;
  }

  function setBadge(n) {
    if (!ui) return;
    ui.badge.hidden = !n;
    ui.badge.textContent = n > 9 ? "9+" : String(n || "");
    ui.btn.setAttribute("aria-label", n ? "Open chat, " + n + " unread message" + (n > 1 ? "s" : "") : "Open chat");
  }

  function openChat(focus) {
    makeFrame();
    isOpen = true;
    frame.hidden = false;
    ui.bubble.hidden = true;
    ui.wrap.classList.add("open");
    ui.btn.setAttribute("aria-expanded", "true");
    ui.btn.setAttribute("aria-label", "Close chat");
    ui.btn.classList.remove("pulse", "text");
    setLauncher(svg("close") + '<span class="badge" hidden></span>');
    post({ type: "open" });
    if (focus) setTimeout(function () { try { frame.focus(); } catch (e) { /* ignore */ } }, 50);
    emit("open");
  }

  function closeChat() {
    if (!frame || !isOpen) return;
    isOpen = false;
    frame.hidden = true;
    ui.wrap.classList.remove("open");
    var a = ui.a;
    ui.btn.setAttribute("aria-expanded", "false");
    if (a.launcher_text) ui.btn.classList.add("text");
    setLauncher(launcherHtml(a));
    setTimeout(function () { setBadge(0); }, 130);
    post({ type: "close" });
    try { ui.btn.focus(); } catch (e) { /* ignore */ }
    emit("close");
  }

  // The welcome popup: the bot's avatar and name, "Online", a short typing pause, the message, and up to three
  // of the bot's quick replies (a click opens the chat and asks that question). Once per visit.
  function proactive(p) {
    if (!p || !p.enabled || !p.message || !pathMatches(p.paths)) return;
    var k = "sc-proactive-" + key;
    try { if (sessionStorage.getItem(k)) return; } catch (e) { /* storage blocked */ }
    setTimeout(function () {
      if (isOpen) return;
      var b = ui.bubble;
      var name = (cfg && cfg.appearance && cfg.appearance.title) || (cfg && cfg.name) || "";
      var avatar = cfg && cfg.avatar_url && /^https:\/\//.test(cfg.avatar_url)
        ? '<img alt="" src="' + esc(cfg.avatar_url) + '">' : '<svg viewBox="0 0 24 24" fill="#fff" aria-hidden="true">' + ICONS.sparkles + "</svg>";
      var chips = ((cfg && cfg.quick_replies) || []).slice(0, 3);
      b.innerHTML = '<button type="button" class="x" aria-label="Dismiss">×</button>' +
        '<div class="top"><span class="av">' + avatar + '<i></i></span><span><div class="nm"></div><div class="st">Online · replies instantly</div></span></div>' +
        '<div class="msg"><span class="typing" aria-label="Typing"><b></b><b></b><b></b></span></div>' +
        (chips.length ? '<div class="chips" hidden></div>' : "");
      b.querySelector(".nm").textContent = name;
      b.hidden = false;
      try { sessionStorage.setItem(k, "1"); } catch (e) { /* ignore */ }
      b.querySelector(".x").addEventListener("click", function (e) { e.stopPropagation(); b.hidden = true; });
      b.addEventListener("click", function () { post({ type: "proactive", text: p.message }); openChat(true); });
      makeFrame();
      setTimeout(function () {
        var msg = b.querySelector(".msg");
        msg.textContent = p.message;
        var box = b.querySelector(".chips");
        if (box) {
          chips.forEach(function (c) {
            var chip = d.createElement("button");
            chip.type = "button";
            chip.className = "chip";
            chip.textContent = String(c).slice(0, 60);
            chip.addEventListener("click", function (e) {
              e.stopPropagation();
              post({ type: "proactive", text: p.message });
              openChat(true);
              post({ type: "send", text: String(c) });
            });
            box.appendChild(chip);
          });
          box.hidden = false;
        }
        post({ type: "proactive_shown", text: p.message });
      }, 900);
    }, Math.max(0, (p.delay_seconds | 0) * 1000));
  }

  w.addEventListener("message", function (e) {
    if (!frame || e.source !== frame.contentWindow || e.origin !== base) return;
    var m = e.data;
    if (!m || typeof m !== "object" || m.sc !== 1) return;
    if (m.type === "ready") {
      ready = true;
      frame.contentWindow.postMessage(Object.assign({ sc: 1 }, pageInfo()), base);
      if (isOpen) frame.contentWindow.postMessage({ sc: 1, type: "open" }, base);
      pending.splice(0).forEach(function (p) { if (p.type !== "__open") frame.contentWindow.postMessage(p, base); });
    } else if (m.type === "close") closeChat();
    else if (m.type === "unread") { if (!isOpen) setBadge(m.count | 0); }
    else if (m.type === "lead") emit("lead", m.data || {});
    else if (m.type === "message") emit("message", m.data || {});
  });

  function init(c) {
    cfg = c;
    if (mobile() && c.appearance && c.appearance.show_on_mobile === false) return;
    ui = build(c);
    ui.btn.addEventListener("click", function () { if (isOpen) closeChat(); else openChat(true); });
    ui.btn.addEventListener("animationend", function () { ui.btn.classList.remove("pulse"); }, { once: true });
    d.addEventListener("keydown", function (e) { if (e.key === "Escape" && isOpen) closeChat(); });
    var start = function () { makeFrame(); };
    if (w.requestIdleCallback) w.requestIdleCallback(start, { timeout: 3000 }); else setTimeout(start, 1200);
    proactive(c.proactive);
    if (pending.some(function (p) { return p.type === "__open"; })) openChat(false);
    var last = location.href;
    setInterval(function () { if (location.href !== last) { last = location.href; post(pageInfo()); } }, 1500);
  }

  function boot() {
    fetch(base + "/api/v1/public/chat/" + encodeURIComponent(key) + "/config?host=" + encodeURIComponent(location.origin), { credentials: "omit" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (c) { if (c) init(c); })
      .catch(function () { /* the widget simply doesn't show */ });
  }
  if (d.readyState === "loading") d.addEventListener("DOMContentLoaded", boot); else boot();
})();
