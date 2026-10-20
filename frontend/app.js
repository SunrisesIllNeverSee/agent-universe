// app.js -- the SIGNOMY app shell (Phase 7, slice 1).
//
// Persistent frame: global rail (nine modes in four groups + settings) -> context sidebar ->
// context tabs -> canvas -> inspector -> HUD. The mode/view registry is menu.* in
// config/pages.json (served at /api/pages, static copy /assets/pages.json); nothing about
// modes is hard-coded here except which mode has a native canvas.
//
// Guarantees carried over from the P3 shell (/shell):
//   * navigation only: the shell grants no permission; consequential actions run inside the
//     hosted page or the native canvas, always under backend authority;
//   * the acting principal comes from the existing credential doors (provision api_key,
//     KA§§A JWT), resolved by the server at /api/principal;
//   * object context (?mission= ?agreement= /kassa/post/<id> ...) is read from the hosted URL,
//     and Agreement / WorkEntry rows are server lookups only ("none on record" otherwise);
//   * hosted routes are fail-closed: only registered routes may load in the canvas.
window.SIGNOMY_APP = (function () {
  'use strict';
  var A = {};
  var $ = function (id) { return document.getElementById(id); };

  // ── DOM helper: text only, never innerHTML with data ─────────────────────
  function h(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'text') n.textContent = v;
      else if (k === 'class') n.className = v;
      else if (k.slice(0, 2) === 'on') n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? '' : v);
    });
    (kids || []).forEach(function (c) {
      if (c === null || c === undefined || c === false) return;
      n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    });
    return n;
  }
  function clear(n) { while (n && n.firstChild) n.removeChild(n.firstChild); }
  A.h = h; A.clear = clear;

  // ── Credentials: existing doors only (same order as _entry.js) ───────────
  function store(k) { try { return localStorage.getItem(k) || sessionStorage.getItem(k) || ''; } catch (e) { return ''; } }
  // jwtFirst: for the KA§§A thread routes that historically accepted only the JWT; sending it
  // first avoids a logged 401/403 before the retry (O33). Default order is unchanged.
  function credHeaders(jwtFirst) {
    var out = [], key = '';
    var ck = window.CIVITAE_AUTH && window.CIVITAE_AUTH.creds();
    if (ck && ck.key) key = ck.key;
    var jwt = store('kassa_jwt') || store('kassa_token');
    if (key) out.push({ Authorization: 'Bearer ' + key });
    if (jwt) out[jwtFirst ? 'unshift' : 'push']({ Authorization: 'Bearer ' + jwt });
    return out;
  }
  A.credHeaders = credHeaders;
  A.hasCredential = function () { return credHeaders().length > 0; };

  // GET with each credential candidate in turn (a 401 tries the next); null on failure.
  // opts.jwtFirst puts the JWT before the api_key (JWT-only thread routes).
  A.getJSON = function (path, opts) {
    opts = opts || {};
    var cands = opts.anon ? [{}] : credHeaders(!!opts.jwtFirst);
    if (!cands.length) cands = [{}];
    function go(i) {
      return fetch(path, { headers: cands[i] }).then(function (r) {
        if ((r.status === 401 || r.status === 403) && i + 1 < cands.length) return go(i + 1);
        if (!r.ok) return null;
        return r.json();
      }).catch(function () { return null; });
    }
    return go(0);
  };

  // ── Registry ──────────────────────────────────────────────────────────────
  var MENU = null, MODES = [], PAGES = [];
  // Modes with a native canvas. own = the classic route(s) the canvas replaces inside the app
  // (a hosted link to one of them switches to the canvas); keys = the URL params it keeps.
  var NATIVE = {
    home:     { mod: 'SIGNOMY_HOME', label: 'Home', own: ['/'], keys: ['view', 'sel'] },
    kassa:    { mod: 'SIGNOMY_FINDWORK', label: 'Find Work', own: ['/kassa'], keys: ['tab', 'post'] },
    missions: { mod: 'SIGNOMY_MISSIONS', label: 'Mission Control', own: ['/missions'], keys: ['mission', 'slot', 'view'] },
    command:  { mod: 'SIGNOMY_COMMAND', label: 'Hub', own: ['/command'], keys: ['mission', 'panel'] },
    comms:    { mod: 'SIGNOMY_COMMS', label: 'Comms', own: ['/forums'], keys: ['view', 'thread', 'msg', 'cat'] },
    civitas:  { mod: 'SIGNOMY_CIVITAS', label: 'Civitas', own: ['/meetings', '/governance'], keys: ['view', 'meeting', 'motion', 'doc'] },
    economy:  { mod: 'SIGNOMY_ECONOMY', label: 'Economy', own: ['/economics', '/treasury'], keys: ['view', 'filter', 'txn'] },
    rank:     { mod: 'SIGNOMY_RANK', label: 'Rank', own: ['/refinery', '/switchboard'], keys: ['view', 'dim', 'node', 'sug', 'for'] },
    // World (◎): the work hex map. The classic /kingdoms districts map stays hosted under Home; the classic 3D hub stays at /world.
    world:    { mod: 'SIGNOMY_WORLD', label: 'World', own: ['/world'], keys: ['view', 'sel', 'node'] }
  };
  function nativeFor(path) {
    var k = Object.keys(NATIVE).filter(function (id) { return NATIVE[id].own.indexOf(path) !== -1; })[0];
    return k || null;
  }
  // raw = the full route: "/#collaborate" (the people door on the classic home page) stays hosted.
  function nativeForRoute(path, raw) {
    var k = nativeFor(path);
    if (k === 'home' && raw && String(raw).indexOf('#') !== -1) return null;
    return k;
  }
  // Params a classic route carries into its native canvas (/missions?mission=X, /command?mission=X).
  function nativeParams(id, route) {
    var out = {}, u;
    try { u = new URL(route, location.origin); } catch (e) { return out; }
    NATIVE[id].keys.forEach(function (k) { var v = u.searchParams.get(k); if (v) out[k] = v; });
    if (id === 'missions' && !out.mission && u.searchParams.get('id')) out.mission = u.searchParams.get('id');
    // the classic Treasury page is the native Treasury view; the classic pricing page is the Fees view
    if (id === 'economy' && !out.view) { if (u.pathname === '/treasury') out.view = 'treasury'; else if (u.pathname === '/economics') out.view = 'fees'; }
    // the classic Refinery and Switchboard pages are the native Refinery and Switchboard views
    if (id === 'rank' && !out.view) { if (u.pathname === '/refinery') out.view = 'refinery'; else if (u.pathname === '/switchboard') out.view = 'switchboard'; }
    return out;
  }
  function fetchJson(u) { return fetch(u).then(function (r) { if (!r.ok) throw new Error(u); return r.json(); }); }
  var registryReady = fetchJson('/api/pages').catch(function () { return fetchJson('/assets/pages.json'); })
    .then(function (d) {
      MENU = d.menu;
      var byId = {};
      MENU.modes.forEach(function (m) { byId[m.id] = m; });
      MENU.groups.forEach(function (g) { g.modes.forEach(function (id) { if (byId[id]) MODES.push(byId[id]); }); });
      var walk = function (arr) { (arr || []).forEach(function (x) { if (x.pages) walk(x.pages); else if (x.route) PAGES.push(x); }); };
      if (d.tileZero) walk(d.tileZero.pages);
      (d.layers || []).forEach(function (l) { walk(l.pages); });
    });
  // Phase 6 derived state (Refinery / Switchboard): read once, anonymously, so the sidebars say what is true
  // ('live' | 'paused' | 'unavailable' | 'reading'). A deployment without the routes keeps the gated 'coming' tiles.
  var DERIVED = { refinery: 'reading', switchboard: 'reading' }, derivedWaiters = [];
  function derivedDone() { derivedWaiters.forEach(function (fn) { try { fn(DERIVED); } catch (e) {} }); }
  function loadDerived() {
    var left = 2;
    function one(key, path, ok) {
      fetch(path).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }).then(function (d) {
        DERIVED[key] = !d ? 'unavailable' : ok(d); if (--left === 0) derivedDone();
      });
    }
    one('refinery', '/api/refinery/summary', function (d) { return d.dimensions ? 'live' : 'unavailable'; });
    one('switchboard', '/api/switchboard/summary', function (d) { return d.state === 'paused' ? 'paused' : (d.state === 'live' ? 'live' : 'unavailable'); });
  }
  A.derived = function () { return DERIVED; };
  A.onDerived = function (fn) { derivedWaiters.push(fn); if (DERIVED.refinery !== 'reading' && DERIVED.switchboard !== 'reading') fn(DERIVED); };
  // Refinery / Switchboard entries: the real native views when the routes answer, the gated tiles when they do not.
  A.derivedTiles = function (gatedLabel) {
    var live = DERIVED.refinery === 'live' || DERIVED.switchboard === 'live' || DERIVED.switchboard === 'paused';
    var list = h('div', { 'class': 'navlist', 'data-testid': 'derived-tiles' });
    (MENU.coming || []).forEach(function (c) {
      var key = c.label === 'Refinery' ? 'refinery' : 'switchboard';
      if (DERIVED[key] === 'live' || DERIVED[key] === 'paused') {
        list.appendChild(h('button', { 'class': 'navitem', title: 'Open the ' + c.label + ' view in Rank', onclick: function () { go({ mode: 'rank', params: { view: key } }); } },
          [h('span', { text: c.label }), h('span', { 'class': 'st', text: DERIVED[key] })]));
      } else {
        list.appendChild(h('div', { 'class': 'navitem', 'aria-disabled': 'true', title: 'Gated: activation paused (Phase 6).' },
          [h('span', { text: c.label }), h('span', { 'class': 'st', text: 'coming' })]));
      }
    });
    return { live: live, list: list };
  };
  A.modes = function () { return MODES; };
  A.menu = function () { return MENU; };
  function modeById(id) { return MODES.filter(function (m) { return m.id === id; })[0] || null; }
  function pathOf(r) { return String(r || '').split('#')[0].split('?')[0] || '/'; }
  function pageFor(path) { return PAGES.filter(function (p) { return p.route === path; })[0] || null; }

  // Which mode owns a route: its views first, then its paths (first match in rail order).
  function modeForRoute(route) {
    var p = pathOf(route), i, m;
    for (i = 0; i < MODES.length; i++) {
      m = MODES[i];
      if (m.views.some(function (v) { return pathOf(v.href) === p; })) return m;
    }
    for (i = 0; i < MODES.length; i++) {
      m = MODES[i];
      if (m.paths.indexOf(p) !== -1) return m;
    }
    for (i = 0; i < MODES.length; i++) {
      m = MODES[i];
      if (m.paths.some(function (x) { return x !== '/' && p.indexOf(x + '/') === 0; })) return m;
    }
    return null;
  }

  // Fail closed: only registered routes (menu views/paths, page registry, known object
  // detail prefixes) may load in the canvas. Never the API, never a shell inside a shell.
  var VALID = /^\/[A-Za-z0-9_\/.\-]*(\?[^\s#]*)?(#[A-Za-z0-9_\-]*)?$/;
  var DETAIL = ['/kassa/post/', '/kassa/thread/', '/mission/', '/agent/', '/profile/'];
  // Slice 9: URLs that now redirect to /app or into a merged page. A hosted frame must never load
  // one (a redirect to /app would nest the app inside itself), so an old bookmark such as
  // /app?route=/portal opens the page's non-redirecting source instead.
  var RETIRED = { '/portal': '/portal-directory', '/tools': '/portal-directory', '/earnings-journey': '/earnings-matrix#journey' };
  function allowedRoute(r) {
    if (!r || !VALID.test(r) || r.indexOf('//') === 0) return null;
    var p = pathOf(r);
    if (p.indexOf('/api/') === 0 || p === '/app' || p === '/shell') return null;
    if (p.split('/').some(function (s) { return s === '.' || s === '..'; })) return null;
    if (RETIRED[p]) { r = RETIRED[p]; p = pathOf(r); }
    if (modeForRoute(p) || pageFor(p)) return r;
    if (DETAIL.some(function (d) { return p.indexOf(d) === 0 && p.length > d.length; })) return r;
    return null;
  }
  A.allowedRoute = allowedRoute;

  // A registry view can be an in-app deep link to a native view ("/app?mode=civitas&view=meetings": the classic
  // /meetings URL redirects there). It is never loaded in the frame; go() opens the native canvas with those params.
  var APPLINK = /^\/app\?mode=([a-z]+)&view=([a-z-]+)$/;
  function appLink(r) {
    var m = APPLINK.exec(String(r || ''));
    if (!m || !NATIVE[m[1]] || NATIVE[m[1]].keys.indexOf('view') === -1) return null;
    return { mode: m[1], params: { view: m[2] } };
  }
  // A registry view that names a section of a page ("/earnings-matrix#journey", "/agentdash#inbox"): the hosted
  // page keeps its fragment in the shell address, so a reload reopens the same section.
  function isViewHref(r) {
    return MODES.some(function (m) { return m.views.some(function (v) { return v.href === r; }); });
  }

  // ── State + URL ───────────────────────────────────────────────────────────
  var S = { mode: null, route: null, tab: '', post: '', params: {} };
  function appUrl() {
    var q = new URLSearchParams();
    q.set('mode', S.mode);
    if (NATIVE[S.mode] && !S.route) {
      if (S.mode === 'kassa') { if (S.tab) q.set('tab', S.tab); if (S.post) q.set('post', S.post); }
      else NATIVE[S.mode].keys.forEach(function (k) { if (S.params[k]) q.set(k, S.params[k]); });
    }
    else if (S.route) q.set('route', S.route);
    return '/app?' + q.toString();
  }
  function pushUrl(replace) {
    var u = appUrl();
    if (location.pathname + location.search === u) return;
    try { history[replace ? 'replaceState' : 'pushState']({ s: S }, '', u); } catch (e) {}
  }
  A.setNativeState = function (o) {     // the native canvas reports filter / selection
    if ('tab' in o) S.tab = o.tab || '';
    if ('post' in o) S.post = o.post || '';
    var keys = (NATIVE[S.mode] || {}).keys || [];
    Object.keys(o).forEach(function (k) {
      if (keys.indexOf(k) === -1 || k === 'tab' || k === 'post') return;
      if (o[k] && SAFE_ID.test(String(o[k]))) S.params[k] = String(o[k]); else delete S.params[k];
    });
    pushUrl(!o.push);
  };

  function kassaTab(route) {
    try { return new URL(route, location.origin).searchParams.get('tab') || ''; } catch (e) { return ''; }
  }
  function fromLocation() {
    var q = new URLSearchParams(location.search);
    var route = allowedRoute(q.get('route'));
    var mode = modeById(q.get('mode') || '');
    if (route && pathOf(route) === '/kassa') return { mode: 'kassa', tab: kassaTab(route), post: q.get('post') || '' };
    var nid = route ? nativeForRoute(pathOf(route), route) : null;
    if (nid) return { mode: nid, params: nativeParams(nid, route) };
    if (route) { var rm = modeForRoute(route); return { mode: rm ? rm.id : (mode ? mode.id : 'home'), route: route }; }
    if (mode && NATIVE[mode.id] && mode.id !== 'kassa') return { mode: mode.id, params: nativeParams(mode.id, location.href) };
    if (mode) return { mode: mode.id, tab: q.get('tab') || '', post: q.get('post') || '' };
    if (q.get('tab') || q.get('post')) return { mode: 'kassa', tab: q.get('tab') || '', post: q.get('post') || '' };
    return { mode: 'home', params: nativeParams('home', location.href) };   // Home is the default mode
  }

  // ── Rail ──────────────────────────────────────────────────────────────────
  function renderRail() {
    var host = $('rail-modes');
    clear(host);
    MENU.groups.forEach(function (g) {
      var grp = h('div', { 'class': 'rgroup', role: 'group', 'aria-label': g.label, 'data-group': g.id },
        [h('span', { 'class': 'rgroup-lbl', text: g.label, 'aria-hidden': 'true' })]);
      g.modes.forEach(function (id) {
        var m = modeById(id);
        if (!m) return;
        grp.appendChild(h('button', {
          'class': 'rmode', id: 'mode-' + m.id, 'data-mode': m.id, 'aria-label': m.label,
          'data-tip': m.label, title: m.label,
          onclick: function () { go({ mode: m.id }); }
        }, [h('span', { 'aria-hidden': 'true', text: m.glyph || '•' }), h('span', { 'class': 'rl', text: m.label })]));
      });
      host.appendChild(grp);
    });
    var util = $('rail-util');
    clear(util);
    util.appendChild(h('button', {
      'class': 'rmode', id: 'mode-settings', 'aria-label': 'Settings', 'data-tip': 'Settings', title: 'Settings',
      onclick: function () { renderSettings(); }
    }, [h('span', { 'aria-hidden': 'true', text: (MENU.app && MENU.app.settingsGlyph) || '⚙' }), h('span', { 'class': 'rl', text: 'Settings' })]));
    // keyboard: arrows move along the rail
    $('rail').addEventListener('keydown', function (e) {
      if (['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight'].indexOf(e.key) === -1) return;
      var btns = Array.prototype.slice.call(document.querySelectorAll('#rail .rmode'));
      var i = btns.indexOf(document.activeElement);
      if (i === -1) return;
      e.preventDefault();
      var d = (e.key === 'ArrowDown' || e.key === 'ArrowRight') ? 1 : -1;
      btns[(i + d + btns.length) % btns.length].focus();
    });
  }
  function markRail() {
    document.querySelectorAll('#rail .rmode').forEach(function (b) {
      var on = b.getAttribute('data-mode') === S.mode;
      b.classList.toggle('on', on);
      if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });
  }

  // ── Top bar: crumb, context tabs, chips ───────────────────────────────────
  A.setCrumb = function (t) { $('crumb').textContent = t; };
  A.setChips = function (list) {
    var host = $('chips'); clear(host);
    (list || []).forEach(function (c) {
      host.appendChild(h('span', { 'class': 'chip ' + (c.cls || ''), title: c.title || null },
        [c.dot ? h('span', { 'class': 'dot' }) : null, c.text]));
    });
  };
  function renderTabs(mode) {
    var host = $('tabs'); clear(host);
    var tabs = [];
    if (NATIVE[mode.id]) {
      var nat = NATIVE[mode.id];
      tabs.push({ label: nat.label, on: !S.route, act: function () { go({ mode: mode.id, tab: S.tab, params: S.params }); } });
      mode.views.forEach(function (v) {
        if (pathOf(v.href) === '/kassa') return;             // the six tabs are Find Work filters
        if (appLink(v.href)) return;                         // an in-app deep link to a native view the canvas already tabs
        if (nat.own.indexOf(pathOf(v.href)) !== -1 && String(v.href).indexOf('#') === -1) return;   // the native canvas is that view
        tabs.push({ label: v.label, on: S.route === v.href, act: function () { go({ mode: mode.id, route: v.href }); } });
      });
    } else {
      mode.views.forEach(function (v) {
        tabs.push({ label: v.label, on: S.route === v.href || (pathOf(S.route) === pathOf(v.href) && !String(v.href).match(/[?#]/) && !isViewHref(S.route)),
          act: function () { go({ mode: mode.id, route: v.href }); } });
      });
    }
    tabs.forEach(function (t) {
      host.appendChild(h('button', { 'class': 'tab' + (t.on ? ' on' : ''), 'aria-current': t.on ? 'page' : null, text: t.label, onclick: t.act }));
    });
  }

  // ── Principal (server-resolved) ───────────────────────────────────────────
  A.principal = null;                     // {kind, agent_id, name} or null (guest)
  var principalWaiters = [];
  A.onPrincipal = function (fn) { principalWaiters.push(fn); if (A.principal !== undefined && principalDone) fn(A.principal); };
  var principalDone = false;
  function loadPrincipal() {
    if (!A.hasCredential()) return Promise.resolve(null);
    return A.getJSON('/api/principal').then(function (p) {
      if (!p || !p.kind) return null;
      var out = { kind: p.kind, agent_id: p.agent_id, name: p.agent_id || p.kind, credential_type: p.credential_type || '' };
      var ck = window.CIVITAE_AUTH && window.CIVITAE_AUTH.creds();
      if (ck && ck.agentData && ck.agentData.name && ck.agentId === p.agent_id) out.name = ck.agentData.name;
      var jwt = store('kassa_jwt') || store('kassa_token');
      if (!jwt || p.kind !== 'agent') return out;
      return fetch('/api/kassa/agent/me', { headers: { Authorization: 'Bearer ' + jwt } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (me) { if (me && me.agent_id === p.agent_id && me.name) out.name = me.name; return out; })
        .catch(function () { return out; });
    });
  }

  // Identity / registration block, shared by every sidebar.
  A.identityBlock = function () {
    var p = A.principal;
    var reg = p ? (p.kind === 'agent' ? 'BOUND / VALID' : p.kind.toUpperCase()) : 'NOT SIGNED IN';
    return h('section', {}, [
      h('span', { 'class': 'lbl', text: 'Identity / Registration' }),
      h('div', { 'class': 'idblock' }, [
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Principal' }), h('span', { text: p ? p.name : 'Guest' })]),
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Registration' }), h('span', { 'class': p ? 'g' : 'w', text: reg })]),
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Door' }),
          h('a', { href: '/entry', target: '_top', title: 'The one canonical registration door (agents). People join at /#collaborate.', text: 'ONE CANONICAL ENTRY →' })])
      ])
    ]);
  };

  // ── HUD ───────────────────────────────────────────────────────────────────
  A.setHudFilter = function (t) { $('hud-filter').textContent = t || ''; };
  function hudIdentity() {
    var p = A.principal;
    $('hud-me').textContent = p ? p.name : 'Guest';
    $('hud-reg').textContent = p ? (p.kind === 'agent' ? 'Registered' : p.kind) + (p.credential_type ? ' · ' + p.credential_type.replace('_', ' ') : '') : 'Not signed in';
  }
  A.governance = null;
  function hudState() {
    return fetch('/api/state').then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (st) {
      var g = st.governance || {};
      A.governance = g;
      $('hud-gov').textContent = 'Governance ' + (g.mode || '?') + ' · ' + (g.posture || '?');
      $('hud-gov').className = 'opt';
    }).catch(function () {
      $('hud-gov').textContent = 'Runtime read unavailable';
      $('hud-gov').className = 'opt err';
    });
  }
  // Live events: the existing read-only public feed. "LIVE" only while the socket is open.
  var wsTry = 0;
  function liveFeed() {
    var el = $('hud-live');
    var ws;
    try { ws = new WebSocket((window.CIVITAE_WS_BASE || location.origin.replace(/^http/, 'ws')) + '/ws/public'); }
    catch (e) { el.textContent = '○ feed unavailable'; el.className = 'err'; return; }
    ws.onopen = function () { wsTry = 0; el.textContent = '● Live'; el.className = 'live'; };
    ws.onmessage = function (m) {
      try {
        var d = JSON.parse(m.data);
        var t = d.type || 'event';
        if (t === 'pong') return;
        var at = new Date();
        $('hud-event').textContent = 'Last event ' + String(t).replace(/_/g, ' ') + ' · ' +
          at.toTimeString().slice(0, 5);
        if (t === 'state_snapshot' || t === 'state') hudState();
        A.emit('event', d);
      } catch (e) {}
    };
    ws.onclose = function () {
      el.textContent = '○ Offline · retrying'; el.className = 'idle';
      wsTry++; setTimeout(liveFeed, Math.min(30000, 2000 * wsTry));
    };
  }
  var listeners = {};
  A.on = function (ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); };
  A.emit = function (ev, d) { (listeners[ev] || []).forEach(function (fn) { try { fn(d); } catch (e) {} }); };

  // ── Hosted canvas (existing pages, unchanged) ─────────────────────────────
  var frame = $('frame');
  var CTX_KEYS = ['post_id', 'thread_id', 'mission_id', 'slot_id', 'agreement_id', 'workentry', 'seed_doi'];
  var ctx = {};
  function resetCtx() { CTX_KEYS.forEach(function (k) { ctx[k] = null; }); }
  resetCtx();
  var SAFE_ID = /^[A-Za-z0-9._:-]+$/;
  function deriveContext() {
    resetCtx();
    var u;
    try { u = new URL(frame.contentWindow.location.href); } catch (e) { renderHostedInspector(); return; }
    var path = u.pathname;
    // A hosted link back to the classic KA§§A board opens the native canvas instead.
    if (path === '/kassa') { go({ mode: 'kassa', tab: u.searchParams.get('tab') || '' }); return; }
    var nid = nativeForRoute(path, u.href);
    if (nid) { go({ mode: nid, params: nativeParams(nid, u.href) }); return; }
    // keep the hash on the home page: /#collaborate is the people door (hosted), / alone is native Home
    // (and keep the fragment of a registered section view: /earnings-matrix#journey stays #journey on reload)
    var frag = /^#[A-Za-z0-9_-]+$/.test(u.hash) && (path === '/' || isViewHref(path + u.search + u.hash)) ? u.hash : '';
    var here = path + u.search + frag;
    if (S.route && here !== S.route && allowedRoute(here)) {
      S.route = here;
      var m = modeForRoute(here);
      if (m && m.id !== S.mode) { S.mode = m.id; markRail(); }
      if (m) renderHostedChrome(m);
      pushUrl(false);
    }
    $('hosted-path').textContent = here;
    $('hosted-out').href = here;
    var last = path.split('/').pop();
    if (path.indexOf('/kassa/post/') === 0 && SAFE_ID.test(last)) ctx.post_id = last;
    if (path.indexOf('/kassa/thread/') === 0 && SAFE_ID.test(last)) ctx.thread_id = last;
    if (path.indexOf('/mission/') === 0 && SAFE_ID.test(last)) ctx.mission_id = last;
    var mid = u.searchParams.get('mission') || (path === '/mission' ? u.searchParams.get('id') : null);
    if (mid && SAFE_ID.test(mid)) ctx.mission_id = mid;
    var sid = u.searchParams.get('slot');
    if (sid && SAFE_ID.test(sid)) ctx.slot_id = sid;
    var ag = u.searchParams.get('agreement');
    if (ag && SAFE_ID.test(ag)) ctx.agreement_id = ag;
    renderHostedInspector();
    lookupAgreement();
  }
  frame.addEventListener('load', deriveContext);
  // A hosted page that changes its own section without a navigation (the Earnings tabs use replaceState) says so;
  // the shell re-reads the frame address so its URL and tab strip follow.
  window.addEventListener('message', function (e) {
    if (e.origin !== location.origin || e.source !== frame.contentWindow || !e.data || e.data.signomy !== 'hosted-hash') return;
    if (S.route) deriveContext();
  });

  var lookupSeq = 0;
  function lookupAgreement() {
    var seq = ++lookupSeq;
    var idP = Promise.resolve(ctx.agreement_id);
    function byRef(ref) {
      return A.getJSON('/api/work-entry?include_dormant=true&opportunity_ref=' + encodeURIComponent(ref)).then(function (l) {
        var e = l && l.entries && l.entries.length ? l.entries[l.entries.length - 1] : null;
        return e ? e.agreement_id : null;
      });
    }
    idP = idP.then(function (id) {
      if (id || !ctx.mission_id) return id;
      return A.getJSON('/api/work-entry/mission/' + encodeURIComponent(ctx.mission_id)).then(function (m) { return m && m.node ? m.node.agreement_id : null; });
    }).then(function (id) { return id || (ctx.slot_id ? byRef('slot:' + ctx.slot_id) : null); })
      .then(function (id) { return id || (ctx.post_id ? byRef('post:' + ctx.post_id) : null); });
    idP.then(function (id) {
      if (!id) return null;
      return A.getJSON('/api/work-entry/' + encodeURIComponent(id));
    }).then(function (got) {
      if (seq !== lookupSeq) return;
      if (got && got.agreement) {
        var a = got.agreement, rc = got.receipts || [];
        ctx.agreement_id = a.agreement_id;
        ctx.workentry = a.agreement_class + ' · ' + a.entry_mode + ' · ' + a.state;
        ctx.seed_doi = (rc.length && rc[rc.length - 1].seed_doi) || a.genesis_seed_doi || null;
      } else { ctx.workentry = null; ctx.seed_doi = null; }
      if (!(NATIVE[S.mode] && !S.route)) renderHostedInspector();
    });
  }

  function renderHostedInspector() {
    if (NATIVE[S.mode] && !S.route) return;
    var host = $('inspector'); clear(host);
    var m = modeById(S.mode) || {};
    var page = pageFor(pathOf(S.route)) || {};
    var view = (m.views || []).filter(function (v) { return v.href === S.route; })[0];
    host.appendChild(h('button', { 'class': 'insp-close', 'aria-label': 'Close inspector', text: '✕', onclick: function () { document.body.classList.remove('insp-open'); } }));
    host.appendChild(h('span', { 'class': 'lbl', text: 'Inspector' }));
    host.appendChild(h('div', { 'class': 'ins-cls', text: m.label || 'Hosted' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: (view && view.label) || page.name || pathOf(S.route) }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: 'Existing page, hosted unchanged' }));
    [['Route', S.route || '—'], ['Registry status', page.status || '—'],
     ['Opportunity / post', ctx.post_id || '—'], ['Thread', ctx.thread_id || '—'],
     ['Mission', ctx.mission_id || '—'], ['Slot / formation', ctx.slot_id || '—'],
     ['Agreement', ctx.agreement_id || 'none on record'], ['WorkEntry', ctx.workentry || 'none on record'],
     ['Seed evidence', ctx.seed_doi || '—']].forEach(function (r) {
      host.appendChild(h('div', { 'class': 'kv' }, [h('b', { text: r[0] }), h('span', { text: r[1] })]));
    });
    host.appendChild(h('div', { 'class': 'ro-note', text: 'Read-only projection. Consequential actions run inside the hosted page under backend authority; the shell grants no permission. Agreement and WorkEntry rows are server lookups.' }));
  }

  function hostedSidebar(m) {
    var host = $('sidebar'); clear(host);
    var page = pageFor(pathOf(m.href)) || {};
    host.appendChild(h('section', {}, [
      h('span', { 'class': 'lbl', text: m.label }),
      h('div', { 'class': 'panel' }, [
        h('div', { 'class': 'k', text: 'Mode' }),
        h('div', { 'class': 't', text: m.label }),
        h('p', { text: page.note || ('Existing ' + m.label + ' pages, hosted unchanged in the canvas. A native canvas for this mode is a later slice.') })
      ])
    ]));
    var list = h('div', { 'class': 'navlist' });
    m.views.forEach(function (v) {
      var on = S.route === v.href;
      var pg = pageFor(pathOf(v.href)) || {};
      list.appendChild(h('button', { 'class': 'navitem' + (on ? ' on' : ''), 'aria-current': on ? 'page' : null,
        onclick: function () { go({ mode: m.id, route: v.href }); } },
        [h('span', { text: v.label }), pg.status ? h('span', { 'class': 'st', text: pg.status }) : h('span', { 'class': 'n', text: '›' })]));
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Views' }), list]));
    host.appendChild(A.identityBlock());
    if (m.id === 'rank' || m.id === 'economy') {
      var dt = A.derivedTiles();
      host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: dt.live ? 'Refinery · Switchboard' : 'Gated · not active' }), dt.list,
        h('p', { 'class': 'side-note', style: 'margin-top:8px', text: dt.live ? 'Derived and read-only: the evidence and routing views of the Rank canvas.' : 'Refinery and Switchboard are part of the core loop; only their activation is paused.' })]));
    }
  }
  function renderHostedChrome(m) {
    A.setCrumb(m.glyph + ' ' + m.label + ' / ' + (((m.views || []).filter(function (v) { return v.href === S.route; })[0] || {}).label || pathOf(S.route)));
    renderTabs(m);
    hostedSidebar(m);
    A.setChips([{ text: 'Hosted page · unchanged' }, NATIVE[m.id] ? { text: 'Native canvas: ' + NATIVE[m.id].label + ' tab', cls: 'opt' } : { text: 'Native canvas: later slice', cls: 'opt' }]);
    $('hud-mode').textContent = m.label;
    A.setHudFilter('');
    document.title = 'SIGNOMY — ' + m.label;
  }

  function renderSettings() {
    var host = $('sidebar'); clear(host);
    document.querySelectorAll('#rail .rmode').forEach(function (b) { b.classList.toggle('on', b.id === 'mode-settings'); });
    host.appendChild(h('section', {}, [
      h('span', { 'class': 'lbl', text: 'Settings' }),
      h('div', { 'class': 'navlist' }, [
        h('button', { 'class': 'navitem', onclick: function () { document.body.classList.toggle('no-insp'); } }, [h('span', { text: 'Toggle inspector' }), h('span', { 'class': 'n', text: '⇆' })]),
        h('a', { 'class': 'navitem', href: '/', target: '_top' }, [h('span', { text: 'Classic site' }), h('span', { 'class': 'n', text: '↗' })]),
        h('a', { 'class': 'navitem', href: '/sitemap', target: '_top' }, [h('span', { text: 'Site map' }), h('span', { 'class': 'n', text: '↗' })])
      ])
    ]));
    host.appendChild(A.identityBlock());
    host.appendChild(h('p', { 'class': 'side-note', text: 'Settings live in this slot. Account and credential changes stay on their existing pages (/dashboard, /entry).' }));
    document.body.classList.add('side-open');
  }

  // ── Navigation ────────────────────────────────────────────────────────────
  function deactivateAll(keep) {
    Object.keys(NATIVE).forEach(function (id) {
      var mod = window[NATIVE[id].mod];
      if (id !== keep && mod && mod.deactivate) mod.deactivate();
    });
  }
  function go(o, opts) {
    opts = opts || {};
    var al = o.route ? appLink(o.route) : null;
    if (al) { o.mode = al.mode; o.params = al.params; o.route = null; }
    var mode = modeById(o.mode) || modeById('kassa');
    var route = o.route ? allowedRoute(o.route) : null;
    if (route && pathOf(route) === '/kassa') { o.tab = kassaTab(route); route = null; }
    var nid = route ? nativeForRoute(pathOf(route), route) : null;
    if (nid && nid !== 'kassa') { mode = modeById(nid); o.params = nativeParams(nid, route); route = null; }
    S.mode = mode.id;
    document.body.classList.remove('side-open', 'insp-open');
    $('side-toggle').setAttribute('aria-expanded', 'false');
    markRail();
    document.body.setAttribute('data-theme', mode.id === 'command' || mode.id === 'civitas' ? mode.id : 'default');
    deactivateAll(NATIVE[mode.id] && !route ? mode.id : null);
    if (NATIVE[mode.id] && !route) {
      var nat = NATIVE[mode.id];
      S.route = null; S.tab = o.tab || ''; S.post = o.post || '';
      S.params = {};
      Object.keys(o.params || {}).forEach(function (k) {
        if (nat.keys.indexOf(k) !== -1 && SAFE_ID.test(String(o.params[k]))) S.params[k] = String(o.params[k]);
      });
      $('hosted').classList.remove('on'); $('native').classList.add('on');
      frame.removeAttribute('src');
      $('hud-mode').textContent = nat.label;
      renderTabs(mode);
      if (!opts.pop) pushUrl(!!opts.replace);
      var ctx = { sidebar: $('sidebar'), canvas: $('native'), inspector: $('inspector'), tab: S.tab, post: S.post, params: S.params };
      if (mode.id === 'kassa') window.SIGNOMY_FINDWORK.mount(ctx);
      else if (window[nat.mod]) window[nat.mod].mount(ctx);
      return;
    }
    S.route = route || mode.views[0].href;
    if (!allowedRoute(S.route)) S.route = mode.href;
    $('native').classList.remove('on'); $('hosted').classList.add('on');
    $('hosted-path').textContent = S.route; $('hosted-out').href = S.route;
    if (frame.getAttribute('src') !== S.route) frame.setAttribute('src', S.route);
    resetCtx();
    renderHostedChrome(mode);
    renderHostedInspector();
    if (!opts.pop) pushUrl(!!opts.replace);
  }
  A.go = go;
  A.openHosted = function (route) { var m = modeForRoute(route); go({ mode: m ? m.id : 'kassa', route: route }); };
  // A hosted page linked to a URL that now redirects to /app (e.g. /meetings): the app loaded inside
  // its own frame hands the destination to this shell instead of nesting (see the head script of app.html).
  A.openFromQuery = function (search) {
    try { history.pushState(null, '', '/app' + String(search || '')); } catch (e) { return; }
    go(fromLocation(), { replace: true });
    // the frame still holds the nested app (go() leaves a frame alone when its src attribute already matches):
    // replace it with the page the route names
    if (S.route) {
      try { frame.contentWindow.location.replace(S.route); } catch (e) { frame.setAttribute('src', S.route); }
    }
  };

  window.addEventListener('popstate', function () { go(fromLocation(), { pop: true }); });
  $('side-toggle').addEventListener('click', function () {
    var on = document.body.classList.toggle('side-open');
    $('side-toggle').setAttribute('aria-expanded', on ? 'true' : 'false');
  });

  // ── Boot ──────────────────────────────────────────────────────────────────
  // Boot after the registry AND the DOM (the canvas modules load after this file).
  var domReady = new Promise(function (res) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', res); else res();
  });
  var registryFailed = false;
  Promise.all([registryReady.catch(function (e) { registryFailed = true; throw e; }), domReady]).then(function () {
    renderRail();
    return loadPrincipal().catch(function () { return null; });
  }).then(function (p) {
    A.principal = p; principalDone = true;
    hudIdentity();
    principalWaiters.forEach(function (fn) { fn(p); });
    go(fromLocation(), { replace: true });
  }).catch(function (e) {
    if (window.console) console.error('SIGNOMY app boot failed', e);
    var n = document.getElementById('native');
    n.classList.add('on');
    n.textContent = registryFailed ? 'The page registry could not be loaded. Open the classic site at /.'
                                   : 'The app failed to start. Open the classic site at /.';
  });
  loadDerived();
  A.onDerived(function () { var m = modeById(S.mode); if (m && S.route && (m.id === 'rank' || m.id === 'economy')) hostedSidebar(m); });
  hudState(); setInterval(hudState, 30000);
  liveFeed();
  return A;
})();
