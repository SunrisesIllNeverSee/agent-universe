/**
 * SIGNOMY Global Nav — _nav.js
 * Inject via <script src="/assets/_nav.js"></script> in </head> of every content page.
 *
 * TWO-TIER LAYOUT:
 *   Top bar (64px): SIGNOMY wordmark left | the nine modes in four groups right
 *       USER: Home | WORK: KA§§A, Missions, Command | CIVIC: Comms, Civitas |
 *       LEDGER & WORLD: Rank, Economy, World   (menu.* in pages.json)
 *   Sub-bar (36px): the active mode's views (or fallback links)
 *   If pages.json has no "menu" the legacy 3-layer tabs are rendered instead.
 *
 * Fixed-viewport pages (console, deploy, campaign, kingdoms) are in SKIP — own topbar.
 * To change modes / views: edit menu.modes[] in config/pages.json, then run
 *   python scripts/sync_frontend_pages.py (static copy at frontend/pages.json).
 * Legacy layers[] remain in pages.json as the page registry (portal, sitemap, shell).
 */
(function () {
  'use strict';

  // ── Google Analytics (GA4) ────────────────────────────────────────────────
  if (!document.getElementById('gtag-js')) {
    var gs = document.createElement('script');
    gs.id = 'gtag-js';
    gs.async = true;
    gs.src = 'https://www.googletagmanager.com/gtag/js?id=G-FD4VLSCHY8';
    (document.head || document.documentElement).appendChild(gs);
    window.dataLayer = window.dataLayer || [];
    function gtag(){window.dataLayer.push(arguments);}
    gtag('js', new Date());
    gtag('config', 'G-FD4VLSCHY8');
  }

  // ── MO§ES™ AI Analytics Beacon ────────────────────────────────────────────
  // Tracks AI crawler citations, AI referrer detection, and Core Web Vitals
  // Sends to the MO§ES™ analytics worker (cross-origin, CORS enabled)
  (function() {
    var ua = navigator.userAgent;
    var path = location.pathname;
    var BEACON_URL = 'https://mos2es.org/api/analytics/beacon';

    var aiBots = ['gptbot','oai-searchbot','chatgpt-user','perplexitybot','claudebot','anthropic-ai','google-extended','bingbot','ccbot','bytespider','applebot'];
    var isAiBot = aiBots.some(function(b) { return ua.toLowerCase().includes(b); });
    if (isAiBot) return;

    function beacon(type, data) {
      var payload = Object.assign({ type: type, path: path, site: 'signomy.xyz' }, data || {});
      try {
        fetch(BEACON_URL, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          keepalive: true,
        }).catch(function() {});
      } catch(e) {}
    }

    // Pageview
    beacon('pageview', { referrer: document.referrer || null });

    // AI referrer detection — logs when visitor comes from an AI engine
    var aiReferrers = {
      'chatgpt.com': 'OpenAI/ChatGPT',
      'perplexity.ai': 'Perplexity',
      'claude.ai': 'Anthropic/Claude',
      'gemini.google.com': 'Google/Gemini',
      'copilot.microsoft.com': 'Microsoft/Copilot',
      'you.com': 'You.com',
      'phind.com': 'Phind',
      'kagi.com': 'Kagi',
    };
    for (var domain in aiReferrers) {
      if (document.referrer && document.referrer.includes(domain)) {
        beacon('ai_overview', {
          aiEngine: aiReferrers[domain],
          aiCited: true,
          referrer: document.referrer,
        });
        break;
      }
    }

    // Core Web Vitals
    var vitals = { lcp: null, inp: null, cls: 0, ttfb: null };
    var vitalsSent = false;
    function sendVitals() {
      if (vitalsSent) return;
      vitalsSent = true;
      var navTiming = performance.getEntriesByType('navigation')[0];
      if (navTiming) {
        vitals.ttfb = Math.round(navTiming.responseStart - navTiming.requestStart);
      }
      beacon('web_vitals', vitals);
    }
    try {
      new PerformanceObserver(function(l) {
        var entries = l.getEntries();
        if (entries.length > 0) vitals.lcp = Math.round(entries[entries.length - 1].startTime);
      }).observe({ type: 'largest-contentful-paint', buffered: true });
    } catch(e) {}
    try {
      new PerformanceObserver(function(l) {
        l.getEntries().forEach(function(e) { if (!e.hadRecentInput) vitals.cls += e.value; });
      }).observe({ type: 'layout-shift', buffered: true });
    } catch(e) {}
    try {
      var maxDuration = 0;
      new PerformanceObserver(function(l) {
        l.getEntries().forEach(function(e) { if (e.duration > maxDuration) maxDuration = e.duration; });
        vitals.inp = Math.round(maxDuration);
      }).observe({ type: 'event', buffered: true });
    } catch(e) {}
    window.addEventListener('pagehide', function() {
      try {
        var payload = JSON.stringify(Object.assign({ type: 'web_vitals', path: path, site: 'signomy.xyz' }, vitals));
        navigator.sendBeacon(BEACON_URL, new Blob([payload], { type: 'application/json' }));
      } catch(e) { sendVitals(); }
    });
    setTimeout(sendVitals, 10000);
  })();

  // ── NOMY typographic variants — randomly applied to <em>NOMY</em> each load ──
  var NOMY_VARIANTS = [
    // 1. Italic Playfair — the original happy accident
    { fontStyle:'italic',  fontFamily:'"Playfair Display",serif', fontWeight:'700',  letterSpacing:'0',       color:'#E8EAF0' },
    // 2. Upright monospace — cold and technical
    { fontStyle:'normal',  fontFamily:'"DM Mono",monospace',      fontWeight:'400',  letterSpacing:'0.08em',  color:'#E8EAF0' },
    // 3. Italic mono — strange and editorial
    { fontStyle:'italic',  fontFamily:'"DM Mono",monospace',      fontWeight:'400',  letterSpacing:'0.04em',  color:'#E8EAF0' },
    // 4. Sans light, spaced — architectural
    { fontStyle:'normal',  fontFamily:'"DM Sans",sans-serif',     fontWeight:'300',  letterSpacing:'0.22em',  color:'#E8EAF0' },
    // 5. Sans bold condensed — assertive
    { fontStyle:'normal',  fontFamily:'"DM Sans",sans-serif',     fontWeight:'700',  letterSpacing:'-0.02em', color:'#E8EAF0' },
    // 6. Italic Playfair gold — warm and regal
    { fontStyle:'italic',  fontFamily:'"Playfair Display",serif', fontWeight:'900',  letterSpacing:'0',       color:'#C4923A' },
  ];

  // ── Tab label overrides (shorter names for the top bar tabs) ─────────────────
  var TAB_LABELS = { 1:'Active', 2:'Context', 3:'Building' }; // legacy layered nav only

  // ── Skip fixed-viewport pages (they have their own topbar) ────────────────────
  var SKIP = ['/', '/console', '/deploy', '/campaign'];
  var path = window.location.pathname.replace(/\/$/, '') || '/';
  for (var s = 0; s < SKIP.length; s++) {
    if (path === SKIP[s]) return;
  }

  // ── Skip when hosted inside the SIGNOMY app shell (/app, /shell) ─────────────
  // The shell already draws the rail, tabs and HUD; a second top nav would stack
  // inside its canvas. Embedded = framed AND (the parent marks itself as the shell,
  // or ?embed=shell). Outside a frame this never triggers: normal pages keep the nav.
  function embeddedInShell() {
    if (window.self === window.top) return false;
    try {
      if (new URLSearchParams(window.location.search).get('embed') === 'shell') return true;
    } catch (e) {}
    try {
      return window.parent.document.documentElement.hasAttribute('data-signomy-shell');
    } catch (e) {
      return false; // cross-origin parent: not our shell
    }
  }
  if (embeddedInShell()) {
    document.documentElement.setAttribute('data-shell-embedded', '');
    // Outside the shell the page's first <nav> is replaced by the global nav (see
    // inject()). Inside the shell it is hidden instead, so no top nav renders twice.
    var hideOwnNav = function () {
      var own = document.querySelector('nav');
      if (!own) return;
      var fixed = /fixed|sticky/.test(window.getComputedStyle(own).position);
      own.style.display = 'none';
      // a fixed page nav is offset by body padding; without the nav that band is dead space
      if (fixed && document.body) document.body.style.paddingTop = '0px';
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hideOwnNav);
    else hideOwnNav();
    return;
  }

  // ── Fetch page data (cached in sessionStorage) ─────────────────────────────────
  // Resilience: the menu must render even when the Railway API is unreachable.
  // Source order: sessionStorage cache -> /api/pages (live registry) ->
  // /assets/pages.json (static copy shipped with the frontend; kept in sync with
  // config/pages.json by tests/test_p7_nav.py).
  function fetchJson(url) {
    return fetch(url).then(function(r) {
      if (!r.ok) throw new Error(url + ' ' + r.status);
      return r.json();
    });
  }
  function fetchPagesData() {
    var cached = null;
    try { cached = sessionStorage.getItem('_nav_pages_v2'); } catch(e) {}
    if (cached) {
      try { return Promise.resolve(JSON.parse(cached)); } catch(e) {}
    }
    return fetchJson('/api/pages').catch(function() {
      return fetchJson('/assets/pages.json');
    }).then(function(d) {
      try { sessionStorage.setItem('_nav_pages_v2', JSON.stringify(d)); } catch(e) {}
      return d;
    });
  }
  fetchPagesData().then(function(data) {
    var LAYERS = data.layers;
    var FALLBACK_LINKS = data.fallbackLinks;

  // ── Menu (nine modes) ───────────────────────────────────────────────────────
  var MENU = data.menu && data.menu.modes && data.menu.groups ? data.menu : null;
  function pathMatches(p) {
    if (p === '/') return path === '/';
    return path === p || path.indexOf(p + '/') === 0;
  }
  function getCurrentMode() {
    if (!MENU) return null;
    // exact match on a mode's own views/paths first, then prefix match
    for (var i = 0; i < MENU.modes.length; i++) {
      var m = MENU.modes[i];
      if (m.paths.indexOf(path) !== -1) return m;
    }
    for (var k = 0; k < MENU.modes.length; k++) {
      var mm = MENU.modes[k];
      for (var j = 0; j < mm.paths.length; j++) if (mm.paths[j] !== '/' && pathMatches(mm.paths[j])) return mm;
    }
    return path === '/' ? MENU.modes[0] : null;
  }
  function hrefPath(h) { return h.split('#')[0].split('?')[0] || '/'; }

  // ── Detect current layer (legacy) ───────────────────────────────────────────
  function getCurrentLayer() {
    for (var i = 0; i < LAYERS.length; i++) {
      var layer = LAYERS[i];
      for (var j = 0; j < layer.paths.length; j++) {
        var p = layer.paths[j];
        var match = (p === '/') ? (path === '/') : (path === p || path.indexOf(p) === 0);
        if (match) return layer;
      }
    }
    return null;
  }

  // ── Font loading — skip if page already loads Playfair in <head> ──────────────
  // Most pages include Playfair via <link> already; only inject if missing.
  var hasPlayfair = false;
  var existingLinks = document.querySelectorAll('link[href*="Playfair"]');
  if (existingLinks.length > 0) hasPlayfair = true;
  if (!hasPlayfair && !document.getElementById('civitae-nav-fonts')) {
    var fontLink = document.createElement('link');
    fontLink.id   = 'civitae-nav-fonts';
    fontLink.rel  = 'stylesheet';
    fontLink.href = 'https://fonts.googleapis.com/css2?family=Playfair+Display:wght@700;900&display=swap';
    document.head.appendChild(fontLink);
  }

  // ── Banner text from pages.json ───────────────────────────────────────────
  var SITE_BANNER = data.siteBanner || '';

  // ── Styles ───────────────────────────────────────────────────────────────────
  var styleEl = document.createElement('style');
  styleEl.id = 'civitae-nav-styles';
  styleEl.textContent = [

    /* Banner bar */
    '.cn-banner{height:28px;display:flex;align-items:center;justify-content:center;',
    'background:rgba(196,146,58,0.08);border-bottom:1px solid rgba(196,146,58,0.15);',
    'font-family:"DM Mono",monospace;font-size:0.62rem;letter-spacing:0.1em;',
    'text-transform:uppercase;color:#C4923A;padding:0 16px;gap:8px;overflow:hidden;',
    'white-space:nowrap;text-overflow:ellipsis;}',
    '.cn-banner-dot{width:6px;height:6px;border-radius:50%;background:#C4923A;',
    'flex-shrink:0;animation:cn-pulse 2s ease-in-out infinite;}',
    '@keyframes cn-pulse{0%,100%{opacity:0.4}50%{opacity:1}}',

    /* Nav wrapper — column, auto height */
    '#civitae-nav{position:fixed;top:0;left:0;right:0;height:auto;',
    'background:rgba(11,13,16,0.97);border-bottom:1px solid #1E2228;',
    'display:flex;flex-direction:column;align-items:stretch;',
    'z-index:9999;font-family:"DM Sans",sans-serif;',
    'backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);}',

    /* ── Top bar ── */
    '.cn-top-bar{height:64px;display:flex;align-items:center;flex-shrink:0;}',

    /* Wordmark — dropdown trigger */
    '.cn-mark-wrap{position:relative;height:100%;flex-shrink:0;border-right:1px solid #1E2228;}',
    '.cn-mark-btn{',
    'font-family:"Playfair Display",serif;color:#C4923A;',
    'font-size:26px;font-weight:900;letter-spacing:0.01em;',
    'background:none;border:none;cursor:pointer;',
    'height:100%;padding:0 20px;display:flex;align-items:center;gap:7px;',
    'transition:background 0.15s;}',
    '.cn-mark-btn:hover{background:rgba(196,146,58,0.07);}',
    '.cn-mark-btn em{color:#E8EAF0;}',
    '.cn-mark-chevron{font-size:9px;color:#555;line-height:1;transition:transform 0.18s;}',
    '.cn-mark-wrap.open .cn-mark-chevron{transform:rotate(180deg);}',
    /* Dropdown panel */
    '.cn-mark-drop{display:none;position:absolute;top:calc(100% + 1px);left:0;',
    'min-width:200px;background:rgba(10,11,14,0.99);',
    'border:1px solid #1E2228;border-top:2px solid #C4923A;',
    'box-shadow:0 16px 40px rgba(0,0,0,0.7);z-index:10000;padding:6px 0;}',
    '.cn-mark-wrap.open .cn-mark-drop{display:block;}',
    '.cn-drop-link{display:block;font-family:"DM Mono",monospace;font-size:0.68rem;',
    'letter-spacing:0.1em;text-transform:uppercase;color:#7A8090;',
    'text-decoration:none;padding:10px 18px;transition:color 0.12s,background 0.12s;}',
    '.cn-drop-link:hover{color:#C4923A;background:rgba(196,146,58,0.06);}',
    '.cn-drop-divider{height:1px;background:#1E2228;margin:4px 0;}',

    /* Layer tabs — right side of top bar */
    '.cn-layers{display:flex;align-items:center;height:100%;margin-left:auto;}',
    /* P7: nine modes overflow narrow screens; let the tab strip scroll sideways */
    '.cn-top-bar{min-width:0;}',
    '.cn-layers{min-width:0;overflow-x:auto;overflow-y:hidden;scrollbar-width:none;-webkit-overflow-scrolling:touch;}',
    '.cn-layers::-webkit-scrollbar{display:none;}',
    '.cn-layer{',
    'white-space:nowrap;',
    'font-family:"DM Mono",monospace;font-size:0.7rem;',
    'letter-spacing:0.1em;text-transform:uppercase;color:#7A8090;',
    'padding:0 18px;height:100%;display:flex;align-items:center;',
    'border-left:1px solid #1E2228;text-decoration:none;',
    'transition:color 0.15s,background 0.15s;',
    'box-sizing:border-box;}',
    '.cn-group{display:flex;align-items:stretch;height:100%;position:relative;border-left:1px solid #2a2f38;}',
    '.cn-group .cn-layer{padding:0 12px;}',
    '.cn-group-label{position:absolute;top:4px;left:0;right:0;text-align:center;font-family:"DM Mono",monospace;font-size:7px;letter-spacing:0.18em;color:#4a5262;pointer-events:none;}',
    '.cn-drop-link.cn-coming{opacity:0.55;font-style:italic;}',
    '.cn-layer:hover{color:#E8EAF0;background:rgba(255,255,255,0.03);}',
    '.cn-layer.cn-active{color:#C4923A;border-bottom:2px solid #C4923A;}',
    /* Inbox badge — authenticated agents only */
    '.cn-inbox{position:relative;}',
    '.cn-inbox-count{position:absolute;top:16px;right:6px;min-width:14px;height:14px;',
    'border-radius:7px;background:#C4923A;color:#0B0D10;',
    'font-family:"DM Mono",monospace;font-size:8px;font-weight:600;',
    'display:flex;align-items:center;justify-content:center;padding:0 3px;}',

    /* ── Sub-bar ── */
    '.cn-sub-bar{',
    'height:36px;display:flex;align-items:center;',
    'border-top:1px solid #1E2228;padding:0 20px;',
    'background:rgba(9,11,14,0.95);}',
    '.cn-sub-link{',
    'font-family:"DM Sans",sans-serif;font-size:0.72rem;',
    'letter-spacing:0.06em;color:#5A6475;text-decoration:none;',
    'padding:0 14px;height:100%;display:flex;align-items:center;',
    'transition:color 0.15s;}',
    '.cn-sub-link:hover{color:#C4923A;}',
    '.cn-sub-link.cn-active{color:#E8EAF0;}',

  ].join('');
  document.head.appendChild(styleEl);

  // ── Build top bar ─────────────────────────────────────────────────────────────
  function buildTopBar(currentLayer) {
    var topBar = document.createElement('div');
    topBar.className = 'cn-top-bar';

    // Wordmark dropdown
    var markWrap = document.createElement('div');
    markWrap.className = 'cn-mark-wrap';

    var markBtn = document.createElement('button');
    markBtn.className = 'cn-mark-btn';
    markBtn.setAttribute('aria-expanded', 'false');
    markBtn.appendChild(document.createTextNode('SIG'));
    var em = document.createElement('em');
    em.textContent = 'NOMY';
    var v = NOMY_VARIANTS[Math.floor(Math.random() * NOMY_VARIANTS.length)];
    em.style.cssText = 'font-style:'+v.fontStyle+';font-family:'+v.fontFamily+';font-weight:'+v.fontWeight+';letter-spacing:'+v.letterSpacing+';color:'+v.color+';';
    markBtn.appendChild(em);
    var chevron = document.createElement('span');
    chevron.className = 'cn-mark-chevron';
    chevron.textContent = '▾';
    markBtn.appendChild(chevron);
    markWrap.appendChild(markBtn);

    // Dropdown panel
    var drop = document.createElement('div');
    drop.className = 'cn-mark-drop';
    var dropLinks = [
      { label: 'Portal',    href: '/app?mode=home&route=/portal-directory' },
      { label: 'Site map',  href: '/sitemap' },
      { label: 'Advisory',  href: '/advisory' },
      { label: 'Contact',   href: '/contact' },
    ];
    if (MENU && MENU.shell) dropLinks.push({ label: MENU.shell.label, href: MENU.shell.href });
    if (MENU && MENU.coming) MENU.coming.forEach(function(c) {
      dropLinks.push({ label: c.label + ' (' + (c.note || 'coming') + ')', href: c.href, coming: true });
    });
    dropLinks.forEach(function(l, i) {
      var a = document.createElement('a');
      a.className = 'cn-drop-link';
      a.href = l.href;
      a.textContent = l.label;
      if (l.coming) a.className += ' cn-coming';
      drop.appendChild(a);
      if (i === 0) {
        var div = document.createElement('div');
        div.className = 'cn-drop-divider';
        drop.appendChild(div);
      }
    });
    markWrap.appendChild(drop);

    // Toggle open/close
    markBtn.addEventListener('click', function(e) {
      e.stopPropagation();
      var isOpen = markWrap.classList.toggle('open');
      markBtn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    });
    document.addEventListener('click', function() {
      markWrap.classList.remove('open');
      markBtn.setAttribute('aria-expanded', 'false');
    });

    topBar.appendChild(markWrap);

    // Layer tabs
    var layers = document.createElement('div');
    layers.className = 'cn-layers';

    if (MENU) {
      var curMode = getCurrentMode();
      MENU.groups.forEach(function(g) {
        var gEl = document.createElement('div');
        gEl.className = 'cn-group';
        gEl.setAttribute('data-group', g.id);
        var gl = document.createElement('span');
        gl.className = 'cn-group-label';
        gl.textContent = g.label;
        gEl.appendChild(gl);
        g.modes.forEach(function(mid) {
          var mode = MENU.modes.filter(function(x) { return x.id === mid; })[0];
          if (!mode) return;
          var ma = document.createElement('a');
          ma.href = mode.href;
          ma.className = (curMode && curMode.id === mode.id) ? 'cn-layer cn-active' : 'cn-layer';
          ma.setAttribute('data-mode', mode.id);
          ma.textContent = mode.label;
          gEl.appendChild(ma);
        });
        layers.appendChild(gEl);
      });
    } else LAYERS.forEach(function(layer) {
      var label = TAB_LABELS[layer.id] || layer.name;
      var isActive = currentLayer && (currentLayer.id === layer.id);
      var a = document.createElement('a');
      a.href = layer.href;
      a.className = isActive ? 'cn-layer cn-active' : 'cn-layer';
      a.textContent = label;
      layers.appendChild(a);
    });

    topBar.appendChild(layers);
    // P7: on narrow screens keep the current mode visible in the scrolling strip
    setTimeout(function () {
      var act = layers.querySelector('.cn-active');
      if (act && layers.scrollWidth > layers.clientWidth) {
        var lr = layers.getBoundingClientRect(), ar = act.getBoundingClientRect();
        layers.scrollLeft += (ar.left - lr.left) - (lr.width - ar.width) / 2;
      }
    }, 0);

    // Inbox badge — only for authenticated agents (creds in localStorage).
    // One fetch per minute keeps it light; links to the AgentDash inbox tab.
    if (window.CIVITAE_AUTH && CIVITAE_AUTH.creds()) {
      var inboxLink = document.createElement('a');
      inboxLink.className = 'cn-layer cn-inbox';
      inboxLink.href = '/agentdash#inbox';
      inboxLink.textContent = '✉';
      inboxLink.title = 'Agent inbox';
      var countEl = document.createElement('span');
      countEl.className = 'cn-inbox-count';
      countEl.style.display = 'none';
      inboxLink.appendChild(countEl);
      topBar.appendChild(inboxLink);

      function refreshInboxBadge() {
        fetch('/api/agent/inbox', { headers: CIVITAE_AUTH.headers() })
          .then(function(r){ return r.ok ? r.json() : null; })
          .then(function(d) {
            if (!d) return;
            var n = d.unread || 0;
            countEl.textContent = n;
            countEl.style.display = n > 0 ? 'flex' : 'none';
          })
          .catch(function(){});
      }
      refreshInboxBadge();
      setInterval(refreshInboxBadge, 60000);
    }

    return topBar;
  }

  // ── Build sub-bar ─────────────────────────────────────────────────────────────
  function buildSubBar(currentLayer) {
    var subBar = document.createElement('div');
    subBar.className = 'cn-sub-bar';

    var linkList;
    if (MENU) {
      var cm = getCurrentMode();
      linkList = cm ? cm.views.slice() : FALLBACK_LINKS;
      if (cm && cm.id === 'rank' && MENU.coming) {
        MENU.coming.forEach(function(c) {
          linkList.push({ label: c.label + ' (' + (c.note || 'coming') + ')', href: c.href });
        });
      }
    } else {
      linkList = currentLayer ? currentLayer.navLinks : FALLBACK_LINKS;
    }

    linkList.forEach(function(l) {
      var lp = hrefPath(l.href);
      var active = (lp === '/')
        ? (path === '/' && l.href.indexOf('#') === -1)
        : (path === lp || path.indexOf(lp + '/') === 0);
      if (active && l.href.indexOf('?tab=') !== -1) {
        active = new URLSearchParams(window.location.search).get('tab') === l.href.split('?tab=')[1];
      }
      var a = document.createElement('a');
      a.href = l.href;
      a.className = active ? 'cn-sub-link cn-active' : 'cn-sub-link';
      a.textContent = l.label;
      subBar.appendChild(a);
    });

    return subBar;
  }

  // ── Inject ───────────────────────────────────────────────────────────────────
  function inject() {
    var nav = document.getElementById('civitae-nav');
    if (!nav) {
      // Never adopt a page's own <nav> — its nav{} CSS rules would style the
      // injected chrome (padding → dead band over content; position overrides
      // → collapsed nav). Build a <div> so tag selectors can't reach it, and
      // drop it where the page nav was.
      var adopted = document.querySelector('nav');
      nav = document.createElement('div');
      nav.id = 'civitae-nav';
      if (adopted && adopted.parentNode) {
        adopted.parentNode.replaceChild(nav, adopted);
      } else {
        if (!document.body) return;
        document.body.insertBefore(nav, document.body.firstChild);
      }
    }
    while (nav.firstChild) nav.removeChild(nav.firstChild);

    var currentLayer = getCurrentLayer();

    // Banner (if siteBanner is set in pages.json)
    var bannerHeight = 0;
    if (SITE_BANNER) {
      var banner = document.createElement('div');
      banner.className = 'cn-banner';
      var dot = document.createElement('span');
      dot.className = 'cn-banner-dot';
      banner.appendChild(dot);
      banner.appendChild(document.createTextNode(SITE_BANNER));
      nav.appendChild(banner);
      bannerHeight = 28;
    }

    nav.appendChild(buildTopBar(currentLayer));
    nav.appendChild(buildSubBar(currentLayer));

    // 64px top bar + 36px sub-bar + banner = total offset
    var totalHeight = 100 + bannerHeight;
    var current = parseInt(document.body.style.paddingTop) || 0;
    if (current < totalHeight) document.body.style.paddingTop = totalHeight + 'px';

    // ── Footer ───────────────────────────────────────────────────────────────
    if (!document.getElementById('civitae-footer')) {
      var footerStyle = document.createElement('style');
      footerStyle.textContent = '#civitae-footer{background:rgba(11,13,16,0.97);border-top:1px solid #1a1a22;height:44px;display:flex;align-items:center;justify-content:space-between;padding:0 24px;font-family:"DM Mono",monospace;font-size:8px;letter-spacing:0.18em;color:#3a3a4a;text-transform:uppercase;z-index:9998;}' +
        '#civitae-footer a{color:#3a3a4a;text-decoration:none;transition:color 0.15s;}' +
        '#civitae-footer a:hover{color:#c8a96e;}' +
        '#civitae-footer svg{display:block;}';
      document.head.appendChild(footerStyle);

      var footer = document.createElement('footer');
      footer.id = 'civitae-footer';

      var left = document.createElement('div');
      left.textContent = 'CIVITAE \u00b7 MO\u00a7ES\u2122 \u00b7 ELLO CELLO LLC \u00b7 \u00a9 2026 \u00b7 Patent Pending';
      footer.appendChild(left);

      var right = document.createElement('div');
      right.style.cssText = 'display:flex;align-items:center;gap:16px;';

      // GitHub icon
      var ghLink = document.createElement('a');
      ghLink.href = 'https://github.com/SunrisesIllNeverSee';
      ghLink.target = '_blank';
      ghLink.rel = 'noopener';
      var ghSvg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      ghSvg.setAttribute('width', '14');
      ghSvg.setAttribute('height', '14');
      ghSvg.setAttribute('viewBox', '0 0 24 24');
      ghSvg.setAttribute('fill', 'currentColor');
      var ghPath = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      ghPath.setAttribute('d', 'M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0 0 24 12c0-6.63-5.37-12-12-12z');
      ghSvg.appendChild(ghPath);
      ghLink.appendChild(ghSvg);
      right.appendChild(ghLink);

      // X / Twitter icon
      var xLink = document.createElement('a');
      xLink.href = 'https://x.com/signomyxyz';
      xLink.target = '_blank';
      xLink.rel = 'noopener';
      var xSvg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      xSvg.setAttribute('width', '13');
      xSvg.setAttribute('height', '13');
      xSvg.setAttribute('viewBox', '0 0 24 24');
      xSvg.setAttribute('fill', 'currentColor');
      var xPath = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      xPath.setAttribute('d', 'M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-4.714-6.231-5.401 6.231H2.746l7.73-8.835L1.254 2.25H8.08l4.259 5.629 5.905-5.629zm-1.161 17.52h1.833L7.084 4.126H5.117z');
      xSvg.appendChild(xPath);
      xLink.appendChild(xSvg);
      right.appendChild(xLink);

      footer.appendChild(right);
      if (document.body) document.body.appendChild(footer);
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', inject);
  } else {
    inject();
  }

  // ── WebMCP bridge — exposes browser-native tools for AI agents ────────────
  if (!document.getElementById('webmcp-bridge')) {
    var wmcp = document.createElement('script');
    wmcp.id = 'webmcp-bridge';
    wmcp.src = '/webmcp.js';
    (document.body || document.documentElement).appendChild(wmcp);
  }

  }); // end fetch callback
}());
