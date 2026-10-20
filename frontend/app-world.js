// app-world.js -- WORLD (◎), the native work hex map of the SIGNOMY app (Phase 7, slice 8).
//
// Built to the original World designs (the Civic World hex map: five districts, layers MISSIONS / MARKET /
// GOVERNANCE / ECONOMY / SEEDS, district inspector, Projection Note) and prototypes/p2-world-entity (DG6-U3: the
// read-only Entity graph under "View Seeds"), with the look of the approved "Living Terrain" direction: lit hex
// prisms, light from the north-west, depth you can read. Nothing in the original frame is removed.
//
// What the map says (every encoding is derived from real records; no value is made up):
//   ground height   tile status (live building / in-progress / empty plot / planned tower / unclaimed lowland)
//                   plus the district's Seeds on a log scale (SEEDS layer). The data is per district, so the
//                   Seeds part of the height is the same for every tile of a district.
//   light           the district's 24h pulse and 30-day active agents (a glow on its live tiles)
//   beams + markers real open work: missions (blue diamonds) and KA§§A posts (coloured discs), placed on the tile
//                   of the surface where that work opens (Missions, KA§§A, Bounty Board ...)
//   Switchboard     a dashed ring on work the signed-in agent is suggested (fit, never eligibility)
//   Seeds as stars  each public Seed a district can claim floats as a star above its district (Root Seeds = bright
//                   anchors tethered to a ground ring, Secondary Seeds smaller). A parent link draws a constellation
//                   line only where a Seed really records its parent; with none recorded (the real default today)
//                   every star floats alone and the map says so. A sub-switch of the Seeds layer, default ON. The
//                   position inside a district is decoration, not a location claim.
//   per-tile growth a tile whose surface plants its own Seeds (6A tile_activity) rises and glows by its OWN Seeds;
//                   a tile 6A cannot attribute keeps the district value, and says so.
// Nodes are NOT drawn on the map (6A contract, p2-world-entity): a district is a projection label, not an Entity
// Node. Nodes appear as district entry points and in the Entity chain panel (inspector), read from the 6A routes.
//
// Regions:
//   Left       views (Atlas / Districts / Entities / Work), districts, world layers, world summary, classic maps
//   Tabs       the same four views
//   Canvas     Atlas = the SVG hex map (pan, wheel / pinch zoom, hover, select, minimap, legend) | Districts =
//              accessible district + tile list | Entities = Nodes list | Work = open missions and posts
//   Inspector  tile / district / work item / Node: district rows, Entity chain, work here, actions, Projection Note
//   HUD        districts / live tiles / open work / zoom level / selection
//
// Reads (all GET, same origin, public unless noted):
//   /api/world/map?layers=...[&sky=1]  geometry, districts, 100 tiles, layers, activity, per-tile Seeds, stars (6A)
//   /api/world/districts/{id}        entry points (6A)
//   /api/nodes, /api/nodes/{id}, /seeds, /relations, /ecosystem, /lineage   Entity chain (6A)
//   /api/missions, /api/slots, /api/kassa/posts                             live work
//   /api/switchboard/suggestions/work   caller-bound; only to ring suggested work, checked to describe the caller
// This canvas never calls a write route. Acting on anything opens the existing page or flow.
window.SIGNOMY_WORLD = (function () {
  'use strict';
  var A = window.SIGNOMY_APP, h = A.h, clear = A.clear;
  var NS = 'http://www.w3.org/2000/svg';
  var SAFE_ID = /^[A-Za-z0-9._:-]+$/;
  var VIEWS = [
    { id: 'atlas', label: 'Map' }, { id: 'districts', label: 'Districts' },
    { id: 'entities', label: 'Entities' }, { id: 'work', label: 'Work' }, { id: 'events', label: 'Events' }
  ];
  // Layers: the five from the original (api = a /api/world/map layer) plus the Switchboard ring (signed in only).
  var LAYERS = [
    { id: 'missions', label: 'Missions', def: true, api: true }, { id: 'market', label: 'Market', def: true, api: true },
    { id: 'governance', label: 'Governance', def: true, api: true },
    { id: 'economy', label: 'Economy', def: false, api: true, note: 'counts only' },
    { id: 'seeds', label: 'Seeds', def: true, api: true },
    { id: 'switchboard', label: 'Switchboard', def: true, api: false, ext: 'P6', needs: 'sign in' }
  ];
  var LEVELS = { eco: 'Ecosystem', district: 'District', tile: 'Tile' };
  // Where each kind of open work opens (the surface whose tile carries its marker).
  var POST_TILE = { iso: '/iso-collaborators', contributions: '/kassa', bounties: '/bountyboard', services: '/services', hiring: '/hiring', products: '/products' };
  var CLS = {
    mission: { label: 'Mission', col: '#5F95D0', hi: '#CFE3FF' },
    bounties: { label: 'Bounty', col: '#C7A35A', hi: '#FFF2CF' }, iso: { label: 'ISO / Collaborator', col: '#6FA580', hi: '#D8F5E0' },
    contributions: { label: 'Open Contribution', col: '#6FA580', hi: '#D8F5E0' }, services: { label: 'Services', col: '#D0924F', hi: '#FFE2BD' },
    hiring: { label: 'Hiring', col: '#D0924F', hi: '#FFE2BD' }, products: { label: 'Product', col: '#B9C2CA', hi: '#F0F4F8' }
  };
  // District colours (the original swatches: green, green, gold, slate, terracotta), tuned for lit terrain.
  var DC = { 'D-01': [84, 150, 128], 'D-07': [120, 170, 104], 'D-17': [201, 165, 92], 'D-24': [116, 138, 168], 'D-31': [132, 104, 92] };
  var DC_FALLBACK = [[111, 165, 128], [150, 130, 190], [190, 120, 100]];
  // Enter District: the home of each zone in the app (navigation only).
  var ZONE_ENTER = { work: { mode: 'missions', label: 'Mission Control' }, civic: { mode: 'comms', label: 'Comms' }, market: { mode: 'kassa', label: 'Find Work' }, record: { mode: 'rank', label: 'Rank' } };
  var LANDMARK = { '/missions': 1, '/kassa': 1, '/command': 1, '/forums': 1, '/governance': 1, '/economics': 1, '/treasury': 1, '/seeds': 1, '/dashboard': 1, '/civitas': 1 };

  // ── geometry ──────────────────────────────────────────────────────────────
  var R0 = 26, SQ = 0.72, SQ_PHONE = 0.95, SQ_DESK = 0.72, SQ3 = Math.sqrt(3);
  var COR = [[0, -1], [0.866, -0.5], [0.866, 0.5], [0, 1], [-0.866, 0.5], [-0.866, -0.5]];
  // odd-r neighbours for the edges C0-C1 (NE), C1-C2 (E), C2-C3 (SE), C3-C4 (SW), C4-C5 (W), C5-C0 (NW)
  var NB_EVEN = [[0, -1], [1, 0], [0, 1], [-1, 1], [-1, 0], [-1, -1]];
  var NB_ODD = [[1, -1], [1, 0], [1, 1], [0, 1], [-1, 0], [0, -1]];
  function tx(t) { return t.col * SQ3 * R0 + (t.row % 2 ? SQ3 * R0 / 2 : 0); }
  function ty(t) { return t.row * 1.5 * R0 * SQ; }
  function pts(arr) { return arr.map(function (p) { return p[0].toFixed(1) + ',' + p[1].toFixed(1); }).join(' '); }
  function corner(x, y, i, sc, lift) { return [x + COR[i][0] * R0 * sc, y + COR[i][1] * R0 * sc * SQ - lift]; }
  function mix(a, b, t) { return [Math.round(a[0] + (b[0] - a[0]) * t), Math.round(a[1] + (b[1] - a[1]) * t), Math.round(a[2] + (b[2] - a[2]) * t)]; }
  function rgb(c) { return 'rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')'; }
  function rgba(c, a) { return 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',' + a + ')'; }
  function hash(s) { var x = 2166136261; s = String(s); for (var i = 0; i < s.length; i++) { x ^= s.charCodeAt(i); x = Math.imul(x, 16777619); } return ((x >>> 0) % 1000) / 1000; }

  function el(tag, attrs, parent) {
    var n = document.createElementNS(NS, tag), k;
    if (attrs) for (k in attrs) { if (attrs[k] !== null && attrs[k] !== undefined) n.setAttribute(k, attrs[k]); }
    if (parent) parent.appendChild(n);
    return n;
  }
  function stext(parent, attrs, s) { var n = el('text', attrs, parent); n.textContent = s; return n; }

  // undefined = not read yet; null = unreadable; otherwise the server value.
  var W = {
    ctx: null, view: 'atlas', sel: '', node: '', layers: {}, map: undefined, M: null, work: undefined, sugRefs: null,
    nodes: undefined, dist: {}, nodeD: {}, events: [], recent: undefined, loadedAt: 0, timer: null, poll: null,
    level: 'eco', view3: { x: 0, y: 0, k: 1 }, k0: 1, stage: null, S: null, hover: '', anim: 0,
    stars: true, sky: undefined, K: null, starSel: '', starHov: ''
  };
  LAYERS.forEach(function (l) { W.layers[l.id] = l.def; });

  // ── helpers ───────────────────────────────────────────────────────────────
  function signedIn() { return !!(A.principal && A.principal.kind === 'agent' && A.principal.agent_id); }
  function myId() { return signedIn() ? A.principal.agent_id : ''; }
  function myNode() { return myId() ? 'node:agent:' + myId() : ''; }
  function isNum(v) { return typeof v === 'number' && isFinite(v); }
  function reduced() { try { return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); } catch (e) { return false; } }
  function fmtN(n) {
    if (!isNum(n)) return '—';
    if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e7 ? 0 : 1).replace(/\.0$/, '') + 'M';
    if (n >= 1e4) return Math.round(n / 1e3) + 'K';
    if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, '') + 'K';
    return String(n);
  }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : (many || one + 's')); }
  function short(s, n) { s = String(s || ''); n = n || 28; return s.length > n ? s.slice(0, n - 1) + '…' : s; }
  function shortDoi(s) { s = String(s || ''); return s.length > 30 ? s.slice(0, 16) + '…' + s.slice(-8) : s; }
  function fmtDay(ts) { return ts ? String(ts).slice(0, 10) : '—'; }
  function report(push) { A.setNativeState({ view: W.view, sel: W.sel, node: W.node, push: push }); }
  function sbLive() { return signedIn() && W.layers.switchboard && W.sugRefs !== null; }
  function dcol(id) {
    if (DC[id]) return DC[id];
    var i = Math.floor(hash(id) * DC_FALLBACK.length);
    return DC_FALLBACK[i];
  }
  // The design's annotation chips (the server sends the same four with a district's detail).
  var CHIP_COPY = ['projection label is not an Entity Node', 'read-only derived projection', 'runtime provenance Seed', 'Town Hall is not formal governance'];
  function chipCopy() { return CHIP_COPY; }

  // ── data ──────────────────────────────────────────────────────────────────
  function layerParam() {
    return LAYERS.filter(function (l) { return l.api && W.layers[l.id]; }).map(function (l) { return l.id; }).join(',');
  }
  function wantSky() { return !!(W.layers.seeds && W.stars); }
  function loadMap() {
    var sky = wantSky();
    A.getJSON('/api/world/map?layers=' + encodeURIComponent(layerParam()) + (sky ? '&sky=1' : ''), { anon: true }).then(function (d) {
      var ok = d && Array.isArray(d.tiles) && Array.isArray(d.districts) && d.geometry;
      W.map = ok ? d : (W.map || null);
      if (!ok && W.map === null) W.map = null;
      // null = unreadable (asked for, not served); undefined = not read; stale stars stay while a re-read fails
      if (ok && sky) W.sky = d.sky && Array.isArray(d.sky.stars) ? d.sky : null;
      else if (!ok && sky && W.sky === undefined) W.sky = null;
      indexMap(); W.loadedAt = Date.now(); onData();
    });
  }
  function missionLive(m) {
    var s = String(m && m.status || '').toLowerCase();
    return m && !m.ended_at && ['ended', 'cancelled', 'canceled', 'archived', 'completed', 'closed', 'failed'].indexOf(s) === -1;
  }
  function loadWork() {
    var out = { missions: null, slots: null, posts: null }, left = 3;
    function done() { if (--left === 0) { W.work = out.missions === null && out.posts === null ? null : out; onData(); } }
    A.getJSON('/api/missions', { anon: true }).then(function (d) { var l = Array.isArray(d) ? d : (d && Array.isArray(d.missions) ? d.missions : null); out.missions = l; done(); });
    A.getJSON('/api/slots', { anon: true }).then(function (d) { var l = Array.isArray(d) ? d : (d && Array.isArray(d.slots) ? d.slots : null); out.slots = l; done(); });
    A.getJSON('/api/kassa/posts?limit=200', { anon: true }).then(function (d) { var l = Array.isArray(d) ? d : (d && Array.isArray(d.posts) ? d.posts : null); out.posts = l; done(); });
  }
  function loadSuggest() {
    if (!signedIn()) { W.sugRefs = null; return; }
    A.getJSON('/api/switchboard/suggestions/work?limit=50').then(function (b) {
      var ok = b && b.fit_version && b.caller && b.caller.node_id === myNode() && Array.isArray(b.suggestions);
      if (!ok) { W.sugRefs = null; onData(); return; }
      var refs = {}, list = b.suggestions;
      list.forEach(function (s) { if (s && s.post_ref && s.eligibility && s.eligibility.eligible) refs[s.post_ref] = true; });
      W.sugRefs = refs; onData();
    });
  }
  function loadNodes() {
    A.getJSON('/api/nodes?limit=200', { anon: true }).then(function (d) {
      W.nodes = d && Array.isArray(d.nodes) ? d : null; onData();
    });
  }
  // District detail (entry points). d: undefined = never read, null = unreadable. Stale data stays on screen while it re-reads.
  // Recent public Seeds, newest first (type and time only). Only read when the Events view is open.
  function loadRecent() {
    A.getJSON('/api/seeds?limit=1', { anon: true }).then(function (p) {
      var total = p && typeof p.total === 'number' ? p.total : null;
      if (total === null) { W.recent = null; renderAll(); return; }
      return A.getJSON('/api/seeds?limit=12&offset=' + Math.max(0, total - 12), { anon: true }).then(function (d) {
        W.recent = d && Array.isArray(d.seeds) ? { total: total, seeds: d.seeds.slice().reverse() } : null; renderAll();
      });
    });
  }
  function loadDistrict(id, force) {
    var c = W.dist[id];
    if (!id || (c && c.loading) || (c && c.d !== undefined && !force && Date.now() - c.at < 60000)) return;
    c = W.dist[id] = c || { d: undefined, at: 0 };
    c.loading = true;
    A.getJSON('/api/world/districts/' + encodeURIComponent(id), { anon: true }).then(function (d) {
      c.loading = false; c.at = Date.now();
      c.d = d && Array.isArray(d.entry_points) ? d : (c.d || null);
      renderAll();
    });
  }
  function distDetail(id) { var c = W.dist[id]; return c ? c.d : undefined; }
  function loadNodeDetail(id) {
    if (!id || W.nodeD[id] !== undefined) return;
    var e = W.nodeD[id] = { loading: true };
    var q = encodeURIComponent(id), left = 6;
    function done() { if (--left === 0) { e.loading = false; renderAll(); } }
    A.getJSON('/api/nodes/' + q, { anon: true }).then(function (d) { e.node = d && d.node ? d : null; done(); });
    A.getJSON('/api/nodes/' + q + '/seeds?kind=root&limit=3', { anon: true }).then(function (d) { e.root = d && Array.isArray(d.seeds) ? d : null; done(); });
    A.getJSON('/api/nodes/' + q + '/seeds?kind=secondary&limit=4', { anon: true }).then(function (d) { e.sec = d && Array.isArray(d.seeds) ? d : null; done(); });
    A.getJSON('/api/nodes/' + q + '/relations', { anon: true }).then(function (d) { e.rel = d && Array.isArray(d.relations) ? d : null; done(); });
    A.getJSON('/api/nodes/' + q + '/ecosystem', { anon: true }).then(function (d) { e.eco = d && d.node_id ? d : null; done(); });
    A.getJSON('/api/nodes/' + q + '/lineage', { anon: true }).then(function (d) { e.lin = d && Array.isArray(d.chains) ? d : null; done(); });
  }
  function refresh() {
    loadMap(); loadWork(); loadSuggest(); loadNodes();
    var d = selDistrict(); if (d) loadDistrict(d, true);
    if (W.node) { delete W.nodeD[W.node]; loadNodeDetail(W.node); }
  }
  function selectionLoads() {
    if (W.node) loadNodeDetail(W.node);
    var d = selDistrict();
    if (d) loadDistrict(d);
  }

  // ── derived index ─────────────────────────────────────────────────────────
  function indexMap() {
    try { indexMapUnsafe(); } catch (e) { if (window.console) console.error('World map payload not understood', e); W.map = null; W.M = null; }
  }
  function indexMapUnsafe() {
    var m = W.map;
    if (!m) { W.M = null; return; }
    var M = { tiles: [], byId: {}, byRC: {}, dist: {}, order: [], maxSeeds: 0, maxAgents: 1, byRoute: {}, act: {}, maxAct30: 0 };
    m.districts = m.districts.filter(function (d) { return d && typeof d.id === 'string' && SAFE_ID.test(d.id) && d.label; });
    m.tiles = m.tiles.filter(function (t) { return t && typeof t.id === 'string' && SAFE_ID.test(t.id) && t.hex && isNum(t.hex.col) && isNum(t.hex.row); });
    m.districts.forEach(function (d) {
      M.dist[d.id] = d; d._tiles = []; M.order.push(d.id);
      var s = d.layers && d.layers.seeds && d.layers.seeds.secondary_seeds;
      d._seeds = isNum(s) ? s : null;
      if (isNum(s) && s > M.maxSeeds) M.maxSeeds = s;
      if (isNum(d.active_agents_30d) && d.active_agents_30d > M.maxAgents) M.maxAgents = d.active_agents_30d;
    });
    // per-tile Seeds, only for surfaces 6A can attribute (a tile absent here keeps its district value)
    var ta = m.tile_activity && typeof m.tile_activity === 'object' ? m.tile_activity : {};
    Object.keys(ta).forEach(function (id) {
      var a = ta[id];
      if (!SAFE_ID.test(id) || !a || !isNum(a.seeds) || !isNum(a.seeds_30d)) return;
      M.act[id] = { seeds: a.seeds, seeds_30d: a.seeds_30d, pulse_24h: !!a.pulse_24h };
      if (a.seeds_30d > M.maxAct30) M.maxAct30 = a.seeds_30d;
    });
    m.tiles.forEach(function (t) {
      var T = { id: t.id, col: t.hex.col, row: t.hex.row, label: t.label, district: t.district, surface: t.surface || null, kind: t.kind, status: t.status };
      T.x = tx(T); T.y = ty(T);
      M.tiles.push(T); M.byId[T.id] = T; M.byRC[T.col + ',' + T.row] = T;
      if (T.surface) M.byRoute[T.surface] = T;
      if (M.dist[T.district]) M.dist[T.district]._tiles.push(T);
    });
    M.tiles.sort(function (a, b) { return (a.row - b.row) || (a.col - b.col); });
    // anchor tile of each district: medoid of its largest connected group (label + camera target)
    M.order.forEach(function (id) {
      var d = M.dist[id], seen = {}, best = [];
      d._tiles.forEach(function (t0) {
        if (seen[t0.id]) return;
        var comp = [], q = [t0]; seen[t0.id] = 1;
        while (q.length) {
          var t = q.pop(); comp.push(t);
          var nb = t.row % 2 ? NB_ODD : NB_EVEN;
          nb.forEach(function (o) { var n = M.byRC[(t.col + o[0]) + ',' + (t.row + o[1])]; if (n && n.district === id && !seen[n.id]) { seen[n.id] = 1; q.push(n); } });
        }
        if (comp.length > best.length) best = comp;
      });
      if (!best.length) { d._anchor = null; return; }
      var cx = 0, cy = 0; best.forEach(function (t) { cx += t.x; cy += t.y; }); cx /= best.length; cy /= best.length;
      d._anchor = best.slice().sort(function (a, b) { return Math.hypot(a.x - cx, a.y - cy) - Math.hypot(b.x - cx, b.y - cy); })[0];
    });
    W.M = M;
    indexSky();
  }
  // A tile's own Seeds (6A tile_activity), or null where 6A cannot attribute that surface.
  function tileAct(t) { return t && W.M && W.layers.seeds ? (W.M.act[t.id] || null) : null; }
  function tilePulse(t, d) { var a = tileAct(t); return a ? a.pulse_24h : !!(d && d.pulse_24h); }
  function tileLift(t) {
    if (t.kind === 'frontier') return 2;
    var base = t.status === 'live' ? 9 : t.status === 'wip' ? 7 : 5;
    var d = W.M.dist[t.district], sd = 0, own = tileAct(t);
    if (W.layers.seeds && d && isNum(d._seeds) && W.M.maxSeeds > 0) {
      if (own) sd = Math.log(1 + own.seeds) / Math.log(1 + W.M.maxSeeds);          // this tile's own Seeds
      else sd = Math.log(1 + d._seeds) / Math.log(1 + W.M.maxSeeds);               // no per-tile source: the district value
    }
    return base + sd * 20;
  }
  function distOf(t) { return t && W.M ? W.M.dist[t.district] : null; }


  // ── Seeds as stars ────────────────────────────────────────────────────────
  // Source: the `sky` of /api/world/map?sky=1 (6A, public Seed fields only). Plain SVG in the world group, so pan and
  // zoom cost nothing extra; the CSS keeps a star the same size on screen at every zoom. Nothing here is sampled.
  function skyVisible() { return !!(W.layers.seeds && W.stars && W.K && W.M); }
  function indexSky() {
    W.K = null;
    var sk = W.sky;
    if (!sk || !Array.isArray(sk.stars) || !W.M) return;
    var K = { list: [], byId: {}, linked: 0, edges: 0 };
    sk.stars.forEach(function (r) {
      if (!r || typeof r.id !== 'string' || r.id.length > 200 || K.byId[r.id] || !W.M.dist[r.district_id] || !W.M.dist[r.district_id]._tiles.length) return;
      var st = { id: r.id, kind: r.kind === 'root' ? 'root' : 'secondary', did: r.district_id, day: typeof r.created_day === 'string' ? r.created_day.slice(0, 10) : '', recent: !!r.recent, src: typeof r.source_type === 'string' ? r.source_type : '', parents: [], kids: [], raw: Array.isArray(r.parent_ids) ? r.parent_ids : [] };
      K.list.push(st); K.byId[st.id] = st;
    });
    K.list.forEach(function (st) {
      st.raw.forEach(function (pid) {
        var p = K.byId[pid];
        if (p && p !== st && st.parents.indexOf(p) === -1) { st.parents.push(p); p.kids.push(st); K.edges++; }
      });
      if (st.parents.length) K.linked++;
    });
    W.K = K;
    if (W.starSel && !K.byId[W.starSel]) W.starSel = '';
  }
  // Where a star floats: above one tile of its district, chosen and jittered by its id. Decoration only.
  function placeStar(st) {
    var tiles = W.M.dist[st.did]._tiles, live = tiles.filter(function (t) { return t.kind !== 'frontier'; });
    var pool = live.length ? live : tiles, t = pool[Math.floor(hash(st.id + 't') * pool.length) % pool.length];
    var lift = tileLift(t), alt = (st.kind === 'root' ? 30 : 12) + hash(st.id + 'a') * (st.kind === 'root' ? 12 : 30) + (t._bh || 0) * 0.5;
    st.tile = t;
    st.gx = t.x + (hash(st.id + 'x') - 0.5) * R0 * 1.25;
    st.gy = t.y - lift + (hash(st.id + 'y') - 0.5) * R0 * 0.9 * SQ;
    st.x = st.gx; st.y = st.gy - alt;
  }
  function lineageOf(st) {
    var set = {}, q = [st];
    set[st.id] = 1;
    while (q.length) { var c = q.pop(); c.parents.forEach(function (p) { if (!set[p.id]) { set[p.id] = 1; q.push(p); } }); }
    q = [st];
    while (q.length) { var d = q.pop(); d.kids.forEach(function (k) { if (!set[k.id]) { set[k.id] = 1; q.push(k); } }); }
    return set;
  }
  function updateSkyCard() {
    var S = W.S; if (!S || !S.skyCard) return;
    var st = skyStat();
    S.skyCard.style.display = st ? '' : 'none';
    if (st) { S.skyCard.lastChild.textContent = st.t + (W.K && W.K.linked === 0 ? ' · floating alone' : ''); S.skyCard.setAttribute('title', st.note); }
  }
  function drawSky() {
    var S = W.S; if (!S) return;
    updateSkyCard();
    S.gSkyL.innerHTML = ''; S.gSky.innerHTML = ''; S.gSkyM.innerHTML = ''; S.starEls = {}; S.skyHi = null;
    S.svg.classList.toggle('wd-sky-on', skyVisible());
    if (!skyVisible()) return;
    var K = W.K, rm = reduced(), dense = K.list.length > 1200, budget = 80;     // an SVG repaints whole while anything animates: keep the twinkle to the newest few, none when dense
    K.list.forEach(placeStar);
    if (K.edges) {
      var d = [];
      K.list.forEach(function (c) { c.parents.forEach(function (p) { d.push('M' + p.x.toFixed(1) + ',' + p.y.toFixed(1) + 'L' + c.x.toFixed(1) + ',' + c.y.toFixed(1)); }); });
      el('path', { 'class': 'wd-sky-lines', d: d.join(''), fill: 'none', 'vector-effect': 'non-scaling-stroke', 'pointer-events': 'none' }, S.gSkyL);
      S.skyHi = el('path', { 'class': 'wd-sky-hi', d: '', fill: 'none', 'vector-effect': 'non-scaling-stroke', 'pointer-events': 'none' }, S.gSkyL);
    }
    var order = K.list.slice().sort(function (a, b) { return (a.kind === 'root') - (b.kind === 'root') || a.y - b.y; });
    order.forEach(function (st) {
      var base = st.kind === 'root' ? [255, 232, 170] : mix(dcol(st.did), [255, 255, 255], 0.72), sz = hash(st.id + 's');
      if (st.kind === 'root') {
        var g = el('g', { 'class': 'wd-star wd-star-r', 'data-star': st.id, transform: 'translate(' + st.x.toFixed(1) + ',' + st.y.toFixed(1) + ')' }, S.gSky);
        el('ellipse', { 'class': 'wd-star-gr', cx: 0, cy: st.gy - st.y, rx: 7, ry: 7 * SQ, fill: 'none', 'pointer-events': 'none' }, g);
        el('line', { 'class': 'wd-star-teth', x1: 0, y1: 0, x2: 0, y2: st.gy - st.y, 'vector-effect': 'non-scaling-stroke', 'pointer-events': 'none' }, g);
        var inv = el('g', { 'class': 'wd-star-inv' }, g);
        el('circle', { r: 17, fill: 'url(#wd-skR)', 'pointer-events': 'none' }, inv);
        el('path', { 'class': 'wd-star-spk', d: 'M-12,0H12M0,-15V15', 'pointer-events': 'none' }, inv);
        el('circle', { r: 3.1, fill: '#fff6dc', 'pointer-events': 'none' }, inv);
        el('circle', { r: 9, fill: 'transparent' }, inv);                                    // generous hit target
        S.starEls[st.id] = g;
      } else {
        var r = 1.35 + 2.1 * sz;
        var tw = st.recent && !rm && !dense && budget-- > 0;
        if (st.recent && !dense) {
          el('circle', { 'class': 'wd-star-halo' + (tw ? '' : ' st'), cx: st.x.toFixed(1), cy: st.y.toFixed(1), r: 5, fill: 'url(#wd-skH)', 'pointer-events': 'none', style: '--sr:' + (r * 4.2).toFixed(1) + (tw ? ';animation-delay:' + (-hash(st.id + 'd') * 3).toFixed(2) + 's' : '') }, S.gSky);
          el('circle', { 'class': 'wd-star-ring', cx: st.x.toFixed(1), cy: st.y.toFixed(1), r: 3, fill: 'none', 'pointer-events': 'none', style: '--sr:' + (r + 2.6).toFixed(1) }, S.gSky);
        }
        var c = el('circle', { 'class': 'wd-star wd-star-s' + (tw ? ' wd-star-recent' : ''), 'data-star': st.id, cx: st.x.toFixed(1), cy: st.y.toFixed(1), r: 1.6, fill: rgb(base), style: '--sr:' + r.toFixed(2) + ';opacity:' + (0.78 + 0.22 * sz).toFixed(2) + (tw ? ';animation-delay:' + (-hash(st.id + 'd') * 3).toFixed(2) + 's' : '') }, S.gSky);
        S.starEls[st.id] = c;
      }
    });
    drawSkyMarks();
  }
  // hover / selection marks and the lineage highlight (cheap: no rebuild of the stars)
  function drawSkyMarks() {
    var S = W.S; if (!S || !S.gSkyM) return;
    S.gSkyM.innerHTML = '';
    var K = W.K, svg = S.svg, prev = S.skyLin || [], els = S.starEls || {};
    prev.forEach(function (id) { var n = els[id]; if (n) n.classList.remove('lin'); });
    S.skyLin = [];
    if (!skyVisible()) { svg.classList.remove('wd-skf'); return; }
    var fid = W.starHov || W.starSel, f = fid ? K.byId[fid] : null;
    svg.classList.toggle('wd-skf', !!f && (f.parents.length > 0 || f.kids.length > 0));
    if (f && (f.parents.length || f.kids.length)) {
      var set = lineageOf(f), d = [];
      Object.keys(set).forEach(function (id) {
        var n = els[id]; if (n) { n.classList.add('lin'); S.skyLin.push(id); }
        K.byId[id].parents.forEach(function (p) { if (set[p.id]) d.push('M' + p.x.toFixed(1) + ',' + p.y.toFixed(1) + 'L' + K.byId[id].x.toFixed(1) + ',' + K.byId[id].y.toFixed(1)); });
      });
      if (S.skyHi) S.skyHi.setAttribute('d', d.join(''));
    } else if (S.skyHi) S.skyHi.setAttribute('d', '');
    function ring(st, cls) {
      var g = el('g', { 'class': cls, transform: 'translate(' + st.x.toFixed(1) + ',' + st.y.toFixed(1) + ')', 'pointer-events': 'none' }, S.gSkyM);
      el('line', { 'class': 'wd-star-teth', x1: 0, y1: 0, x2: 0, y2: st.gy - st.y, 'vector-effect': 'non-scaling-stroke' }, g);
      el('circle', { r: st.kind === 'root' ? 11 : 7 }, el('g', { 'class': 'wd-star-inv' }, g));
    }
    if (W.starSel && K.byId[W.starSel]) ring(K.byId[W.starSel], 'wd-star-sel');
    if (W.starHov && W.starHov !== W.starSel && K.byId[W.starHov]) ring(K.byId[W.starHov], 'wd-star-hov');
  }
  function skyStat() {
    var sk = W.sky;
    if (!wantSky()) return null;
    if (sk === undefined) return { t: 'Reading Seeds…', note: '' };
    if (sk === null || !W.K) return { t: 'Seeds could not be read', note: 'Seeds could not be read. The ground still shows each district’s Seed count; nothing is drawn from sample data.' };
    var K = W.K, n = K.list.length, tot = isNum(sk.drawn) ? sk.drawn : n;
    var t = plural(n, 'Seed') + ' · ' + K.linked + ' linked';
    var brief = (K.linked === 0 ? 'No parent link is recorded on any Seed shown: every star floats alone, no line is drawn.' : plural(K.linked, 'Seed') + ' of ' + n + ' record a parent; a line is drawn only for those, never inferred.') + ' Position in a district is decoration, not a location claim.';
    var note = K.linked === 0
      ? 'No parent link is recorded on any Seed shown, so every star floats alone and no line is drawn. Lines appear only where a Seed records its parent; none is ever inferred.'
      : plural(K.linked, 'Seed') + ' of ' + n + ' record a parent. A line is drawn only where a parent is recorded and also shown; none is ever inferred.';
    if (sk.truncated) note += ' Newest ' + fmtN(tot) + ' shown (Root Seeds always); older Seeds still count in the ground.';
    note += ' Position inside a district is decoration, not a location claim.';
    return { t: t, note: note, brief: brief };
  }
  function toggleStars() {
    W.stars = !W.stars;
    W.starSel = ''; W.starHov = '';
    if (W.stars && W.layers.seeds) { if (W.sky === null) W.sky = undefined; loadMap(); }     // read afresh; any stars already held stay while it reads
    if (W.M && W.S) { try { drawSky(); } catch (e) { if (window.console) console.error('World sky failed', e); } buildLegend(); }
    renderAll();
  }
  function starById(id) { return W.K && W.K.byId[id] ? W.K.byId[id] : null; }
  function selectStar(id) {
    var st = starById(id); if (!st) return;
    W.sel = st.did; W.node = ''; W.starSel = id; W.starHov = '';
    openInspectorOnPhone(); drawSkyMarks(); afterSelectKeep();
  }
  function afterSelectKeep() { drawSel(); selectionLoads(); report(true); renderAll(); announce(); }
  function starLabel(st) { return (st.kind === 'root' ? 'Root Seed' : 'Seed') + ' ' + short(st.id, 40); }
  function starNode(st) {
    var ns = W.nodes && W.nodes.nodes ? W.nodes.nodes : null; if (!ns || st.kind !== 'root') return null;
    return ns.filter(function (x) { return x.node && x.node.root_seed_doi === st.id; })[0] || null;
  }
  function chainStep(st, mark, cls) {
    var b = h('button', { 'class': 'wd-step wd-step-b' + (cls ? ' ' + cls : ''), 'data-star-step': st.id, onclick: function () { W.starSel = st.id; drawSkyMarks(); renderAll(); } }, [
      h('span', { 'class': 'nd', text: st.kind === 'root' ? '✦' : '·' }),
      h('span', {}, [h('b', { text: short(st.id, 34) }), h('em', { text: String(st.src || 'seed').replace(/_/g, ' ') + ' · ' + (st.day || '—') })]),
      h('span', { 'class': 'tag', text: mark })]);
    return b;
  }
  function inspectSeed(host, st) {
    var d = W.M.dist[st.did];
    host.appendChild(h('div', { 'class': 'ins-cls', text: (st.kind === 'root' ? 'Root Seed' : 'Secondary Seed') + ' · star · derived, read-only' }));
    host.appendChild(h('div', { 'class': 'ins-title', style: 'overflow-wrap:anywhere', text: st.id }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: (st.kind === 'root' ? 'ROOT' : 'SECONDARY') + ' · ' + (d ? d.label.toUpperCase() + ' ' + d.id : st.did) }));
    host.appendChild(irow('Source', String(st.src || '—').replace(/_/g, ' '), 'The kind of event that planted this Seed.'));
    host.appendChild(irow('Created', st.day || '—', 'Day precision only.'));
    var nd = starNode(st);
    if (st.kind === 'root') host.appendChild(irow('Entity Node', nd ? nd.entity.canonical_name : '—', nd ? 'The Root Seed anchors this Node. Root Seeds float over the Archive, the registry.' : 'Root Seeds float over the Archive, the registry.'));
    var chain = h('div', { 'class': 'wd-chain', 'data-testid': 'seed-chain' }), up = [], c = st, seen = {};
    while (c.parents.length && up.length < 12 && !seen[c.id]) { seen[c.id] = 1; c = c.parents[0]; up.unshift(c); }
    up.forEach(function (a, i) { chain.appendChild(chainStep(a, i === 0 ? (a.kind === 'root' ? 'root' : 'origin') : 'parent', a.kind === 'root' ? 'root' : '')); });
    chain.appendChild(h('div', { 'class': 'wd-step wd-step-here' }, [h('span', { 'class': 'nd', text: '◆' }), h('span', {}, [h('b', { text: 'This Seed' }), h('em', { text: 'lineage depth ' + up.length })]), h('span', { 'class': 'tag', text: 'here' })]));
    st.kids.slice(0, 6).forEach(function (k) { chain.appendChild(chainStep(k, 'child')); });
    if (st.kids.length > 6) chain.appendChild(h('div', { 'class': 'wd-step' }, [h('span', { 'class': 'nd', text: '+' }), h('span', {}, [h('b', { text: (st.kids.length - 6) + ' more children' })]), h('span', { 'class': 'tag', text: '' })]));
    grp(host, 'Seed chain');
    host.appendChild(chain);
    if (!st.parents.length && !st.kids.length) host.appendChild(h('p', { 'class': 'act-note', 'data-testid': 'seed-sparse', style: 'margin-top:6px', text: 'No parent link is recorded for this Seed' + (K0linked() === 0 ? ', and none is recorded on any Seed shown' : '') + '. The star floats alone and no line is drawn. A link is never inferred.' }));
    var acts = h('div', { 'class': 'acts ec-acts' });
    if (nd) acts.appendChild(act('Open the Entity Node', function () { selectNode(nd.node.node_id); }));
    acts.appendChild(act('Ledger of Seeds', function () { A.go({ mode: 'economy', route: '/seeds' }); }));
    acts.appendChild(act('Clear the star', function () { W.starSel = ''; drawSkyMarks(); renderAll(); }));
    host.appendChild(acts);
    grp(host, 'District · ' + (d ? d.label : st.did));
  }
  function K0linked() { return W.K ? W.K.linked : 0; }

  // Work items placed on tiles.
  function workItems() {
    var out = [];
    if (!W.work || !W.M) return out;
    var slots = {};
    (W.work.slots || []).forEach(function (s) {
      if (!s || !s.mission_id) return;
      var c = slots[s.mission_id] = slots[s.mission_id] || { open: 0, filled: 0 };
      if (s.status === 'filled') c.filled++; else if (s.status === 'open') c.open++;
    });
    var mt = W.M.byRoute['/missions'] || null;
    (W.work.missions || []).forEach(function (m) {
      if (!missionLive(m) || !m.id || !SAFE_ID.test(String(m.id))) return;
      var sc = slots[m.id] || { open: 0, filled: 0 };
      out.push({ kind: 'mission', cls: 'mission', id: m.id, title: m.label || m.id, status: m.status || '', tile: mt ? mt.id : null, ref: 'mission:' + m.id, slots: sc, entry: m.entry_mode || '' });
    });
    var open = (W.map && W.map.market_open_statuses) || ['open', 'live', 'active', 'approved'];
    (W.work.posts || []).forEach(function (p) {
      if (!p || !p.id || !SAFE_ID.test(String(p.id)) || open.indexOf(String(p.status)) === -1) return;
      var tile = W.M.byRoute[POST_TILE[p.tab] || '/kassa'] || W.M.byRoute['/kassa'] || null;
      var cls = CLS[p.tab] ? p.tab : 'contributions';
      out.push({ kind: 'post', cls: cls, id: p.id, title: p.title || p.id, status: p.status, tile: tile ? tile.id : null, ref: 'post:' + p.id, tab: p.tab, reward: (typeof p.reward === 'string' || isNum(p.reward)) ? String(p.reward) : '' });
    });
    return out;
  }
  function workFor(tileId) { return workItems().filter(function (w) { return w.tile === tileId; }); }
  function workByDistrict(did) { return workItems().filter(function (w) { var t = W.M && W.M.byId[w.tile]; return t && t.district === did; }); }
  function isSuggested(w) { return !!(W.sugRefs && W.layers.switchboard && W.sugRefs[w.ref]); }
  function findWork(id) { return workItems().filter(function (w) { return w.id === id; })[0] || null; }

  function selKind() {
    if (!W.sel) return '';
    if (/^T-/.test(W.sel) && W.M && W.M.byId[W.sel]) return 'tile';
    if (/^D-/.test(W.sel) && W.M && W.M.dist[W.sel]) return 'district';
    if (findWork(W.sel)) return 'work';
    return '';
  }
  function selDistrict() {
    var k = selKind();
    if (k === 'district') return W.sel;
    if (k === 'tile') return W.M.byId[W.sel].district;
    if (k === 'work') { var w = findWork(W.sel), t = w && W.M.byId[w.tile]; return t ? t.district : ''; }
    return '';
  }

  // ── scene (the SVG map) ───────────────────────────────────────────────────
  function size() { var r = W.stage.getBoundingClientRect(); return { w: r.width || 800, h: r.height || 600 }; }
  function bounds() {
    var M = W.M, minx = 1e9, maxx = -1e9, miny = 1e9, maxy = -1e9;
    M.tiles.forEach(function (t) { minx = Math.min(minx, t.x); maxx = Math.max(maxx, t.x); miny = Math.min(miny, t.y); maxy = Math.max(maxy, t.y); });
    var padX = SQ3 * R0 * 0.8, top = 112, bot = R0 * 1.15;
    return { x: minx - padX, y: miny - top, w: maxx - minx + padX * 2, h: maxy - miny + top + bot };
  }
  function ensureStage() {
    if (W.stage) return;
    var S = W.S = {};
    var stage = W.stage = h('div', { 'class': 'wd-stage', 'data-testid': 'world-stage' });
    var svg = S.svg = el('svg', { 'class': 'wd-map wd-lv-eco', role: 'application', tabindex: '0', 'aria-label': 'World hex map. Arrow keys move between tiles, plus and minus zoom, zero fits the map. The Districts and Work views list the same things as text.', 'data-testid': 'world-map' });
    S.defs = el('defs', null, svg);
    S.bg = el('g', { 'class': 'wd-bg', 'pointer-events': 'none' }, svg);
    S.world = el('g', { id: 'wd-world' }, svg);
    S.gPlane = el('g', { 'pointer-events': 'none' }, S.world);
    S.gTiles = el('g', { id: 'wd-tiles' }, S.world);
    S.gMesh = el('g', { 'pointer-events': 'none' }, S.world);
    S.gSkyL = el('g', { 'class': 'wd-sky', 'aria-hidden': 'true', 'pointer-events': 'none' }, S.world);     // Seeds as stars: lineage lines under the stars
    S.gSky = el('g', { 'class': 'wd-sky', id: 'wd-sky', 'aria-hidden': 'true' }, S.world);
    S.gSkyM = el('g', { 'class': 'wd-sky', 'aria-hidden': 'true', 'pointer-events': 'none' }, S.world);     // hover and selection marks
    S.gLab = el('g', { id: 'wd-labels' }, S.world);      // under the work markers, so a marker is always the first thing a click finds
    S.gWork = el('g', { id: 'wd-work' }, S.world);
    S.gTL = el('g', { 'pointer-events': 'none' }, S.world);
    S.gSel = el('g', { 'pointer-events': 'none' }, S.world);
    S.gHov = el('g', { 'pointer-events': 'none' }, S.world);
    stage.appendChild(svg);
    S.live = h('div', { 'class': 'sr', 'aria-live': 'polite', 'data-testid': 'world-live' });
    stage.appendChild(S.live);
    staticDefs();
    // overlays
    S.tl = h('div', { 'class': 'wd-ov tl' }, [
      h('div', { 'class': 'wd-glass wd-card' }, [h('small', { text: 'Kingdom map' }), h('span', { text: 'live object projection' })]),
      h('div', { 'class': 'wd-glass wd-card' }, [h('small', { text: 'Pulse' }), h('span', { text: 'on · 24h activity' })]),
      S.meshCard = h('div', { 'class': 'wd-glass wd-card', 'data-testid': 'mesh-card' }, [h('small', { text: 'Governance mesh' }), h('span', { text: '…' })]),
      S.skyCard = h('div', { 'class': 'wd-glass wd-card', 'data-testid': 'sky-card', style: 'display:none;max-width:260px' }, [h('small', { text: 'Seeds as stars' }), h('span', { text: '…' })])
    ]);
    S.lvl = h('div', { 'class': 'wd-glass wd-lvl', 'data-testid': 'world-level', text: 'Ecosystem' });
    S.zoom = h('div', { 'class': 'wd-glass wd-zoom' }, [
      h('button', { 'aria-label': 'Zoom in', text: '+', onclick: function () { zoomBy(1.6); } }),
      h('button', { 'aria-label': 'Zoom out', text: '−', onclick: function () { zoomBy(1 / 1.6); } }),
      h('button', { 'aria-label': 'Fit the whole map', title: 'Fit', text: '⤢', onclick: function () { flyTo(fitView(), 380); } })
    ]);
    S.tr = h('div', { 'class': 'wd-ov tr' }, [S.lvl, S.zoom]);
    S.legend = h('details', { 'class': 'wd-glass wd-legend', 'data-testid': 'world-legend' });
    S.bl = h('div', { 'class': 'wd-ov bl' }, [S.legend]);
    S.mini = el('svg', { 'aria-hidden': 'true' });
    S.br = h('div', { 'class': 'wd-ov br' }, [h('div', { 'class': 'wd-glass wd-mini' }, [h('small', { text: 'KINGDOM' }), S.mini])]);
    S.tip = h('div', { 'class': 'wd-glass wd-tip', role: 'presentation' });
    S.chips = h('div', { 'class': 'wd-chips', 'data-testid': 'world-chips' });
    [S.tl, S.tr, S.bl, S.br, S.tip, S.chips].forEach(function (n) { stage.appendChild(n); });
    S.dstrip = h('div', { 'class': 'wd-dstrip', 'data-testid': 'world-dstrip', 'aria-label': 'Districts' });
    stage.appendChild(S.dstrip);
    S.msg = h('div', { 'class': 'wd-empty', style: 'display:none' });
    stage.appendChild(S.msg);
    wireStage();
    try { if (window.matchMedia && !window.matchMedia('(max-width:760px)').matches) S.legend.setAttribute('open', ''); } catch (e) {}
    S.legend.addEventListener('click', function (e) { if (e.target.closest && e.target.closest('summary')) S.legendTouched = true; });
    if (window.ResizeObserver) {
      var ro = new ResizeObserver(function () {
        if (!(W.stage && W.stage.isConnected && W.M)) return;
        if ((size().w < 520) !== !!S.phone) { S.fitted = false; S.userMoved = false; buildScene(); return; }
        if (!S.userMoved) applyFit(); else apply();
      });
      ro.observe(stage);
    }
  }

  function staticDefs() {
    var d = W.S.defs;
    d.innerHTML = '';
    function rad(id, stops, cx, cy, r) {
      var g = el('radialGradient', { id: id, cx: cx || '50%', cy: cy || '50%', r: r || '50%' }, d);
      stops.forEach(function (s) { el('stop', { offset: s[0], 'stop-color': s[1], 'stop-opacity': s[2] }, g); });
    }
    function lin(id, stops, x1, y1, x2, y2) {
      var g = el('linearGradient', { id: id, x1: x1, y1: y1, x2: x2, y2: y2 }, d);
      stops.forEach(function (s) { el('stop', { offset: s[0], 'stop-color': s[1], 'stop-opacity': s[2] }, g); });
    }
    rad('wd-vig', [[0, '#10211a', 0.95], [0.55, '#070c09', 0.7], [1, '#020403', 1]], '50%', '42%', '78%');
    rad('wd-glG', [[0, '#ffe2a0', 0.95], [0.45, '#C7A35A', 0.4], [1, '#C7A35A', 0]]);
    rad('wd-glGr', [[0, '#d8f5e0', 0.85], [0.5, '#6FA580', 0.32], [1, '#6FA580', 0]]);
    rad('wd-glB', [[0, '#cfe3ff', 0.95], [0.45, '#5F95D0', 0.42], [1, '#5F95D0', 0]]);
    rad('wd-skR', [[0, '#fff0c8', 0.95], [0.22, '#ffe2a0', 0.5], [0.55, '#C7A35A', 0.16], [1, '#C7A35A', 0]]);
    rad('wd-skH', [[0, '#ffffff', 0.9], [0.3, '#dfe9e1', 0.4], [1, '#dfe9e1', 0]]);
    rad('wd-dome', [[0, '#f2fff6', 1], [0.55, '#9cc8a8', 1], [1, '#3e6b4c', 1]], '35%', '30%', '75%');
    rad('wd-glO', [[0, '#ffe2bd', 0.95], [0.5, '#D0924F', 0.35], [1, '#D0924F', 0]]);
    rad('wd-shadow', [[0, '#000', 0.85], [0.7, '#000', 0.35], [1, '#000', 0]]);
    rad('wd-fog', [[0, '#8d7a6c', 0.34], [0.65, '#6a5b52', 0.14], [1, '#6a5b52', 0]]);
    lin('wd-plane', [[0, '#0d1712', 1], [1, '#060a08', 1]], '0', '0', '0', '1');
    ['G', 'B', 'O', 'P'].forEach(function (k) {
      var c = { G: ['#ffe2a0', '#C7A35A'], B: ['#d6e8ff', '#5F95D0'], O: ['#ffe2bd', '#D0924F'], P: ['#e3f6e8', '#6FA580'] }[k];
      lin('wd-bm' + k, [[0, c[0], 0.9], [0.3, c[1], 0.5], [1, c[1], 0.12]], '0', '1', '0', '0');
    });
    var pat = el('pattern', { id: 'wd-hatch', width: 7, height: 7, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' }, d);
    el('line', { x1: 0, y1: 0, x2: 0, y2: 7, stroke: '#B79D8A', 'stroke-width': 1.1, 'stroke-opacity': 0.42 }, pat);
    var pat2 = el('pattern', { id: 'wd-scaf', width: 5, height: 5, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(-35)' }, d);
    el('line', { x1: 0, y1: 0, x2: 0, y2: 5, stroke: '#CFE3FF', 'stroke-width': 0.8, 'stroke-opacity': 0.55 }, pat2);
    // screen-space background
    var bg = W.S.bg; bg.innerHTML = '';
    el('rect', { x: 0, y: 0, width: '100%', height: '100%', fill: 'url(#wd-vig)' }, bg);
    var dust = el('g', { opacity: 0.55 }, bg);
    for (var i = 0; i < 64; i++) {
      el('circle', { cx: (hash('dx' + i) * 100).toFixed(1) + '%', cy: (hash('dy' + i) * 100).toFixed(1) + '%', r: (0.5 + (i % 3) * 0.3).toFixed(1), fill: '#9fb9a6', opacity: (0.12 + (i % 5) * 0.05).toFixed(2) }, dust);
    }
  }

  var DEFN = {};
  function districtDefs(did) {
    if (DEFN[did] === W.S) return;
    DEFN[did] = W.S;
    var base = dcol(did), d = W.S.defs;
    function lin(id, a, b, x2, y2) {
      var g = el('linearGradient', { id: id, x1: 0, y1: 0, x2: x2, y2: y2 }, d);
      el('stop', { offset: 0, 'stop-color': rgb(a) }, g); el('stop', { offset: 1, 'stop-color': rgb(b) }, g);
    }
    var BLK = [6, 9, 8];
    var gl = el('radialGradient', { id: 'wd-gl-' + did, cx: '50%', cy: '50%', r: '50%' }, d);
    el('stop', { offset: 0, 'stop-color': rgb(mix(base, [255, 255, 255], 0.7)), 'stop-opacity': 0.8 }, gl);
    el('stop', { offset: 0.5, 'stop-color': rgb(base), 'stop-opacity': 0.28 }, gl);
    el('stop', { offset: 1, 'stop-color': rgb(base), 'stop-opacity': 0 }, gl);
    [['live', 0.34], ['wip', 0.24], ['empty', 0.16], ['unclaimed', 0.1]].forEach(function (st) {
      for (var v = 0; v < 3; v++) {
        var t = st[1] * (0.9 + v * 0.1), top = mix(BLK, base, t);
        lin('wd-t-' + did + '-' + st[0] + '-' + v, mix(top, [235, 245, 236], 0.14), mix(top, BLK, 0.28), 1, 1);
      }
    });
    var tl = mix(BLK, base, 0.3);
    lin('wd-s0-' + did, mix(tl, BLK, 0.45), mix(tl, BLK, 0.82), 0, 1);     // SW face (lit side)
    lin('wd-s1-' + did, mix(tl, BLK, 0.58), mix(tl, BLK, 0.88), 0, 1);     // SE
    lin('wd-s2-' + did, mix(tl, BLK, 0.7), mix(tl, BLK, 0.93), 0, 1);      // E (shaded)
    var bt = mix(base, [240, 248, 242], 0.2);
    lin('wd-bt-' + did, mix(bt, [255, 255, 255], 0.22), bt, 1, 1);
    lin('wd-b0-' + did, mix(base, BLK, 0.28), mix(base, BLK, 0.62), 0, 1);
    lin('wd-b1-' + did, mix(base, BLK, 0.42), mix(base, BLK, 0.72), 0, 1);
    lin('wd-b2-' + did, mix(base, BLK, 0.55), mix(base, BLK, 0.8), 0, 1);
  }

  // A hex prism: top face plus the 3 visible sides. grad = {top, s0, s1, s2}
  function prism(g, x, y, sc, base, hgt, fills, opt) {
    opt = opt || {};
    var up = base + hgt, i;
    function side(a, b, f) { return el('polygon', { points: pts([corner(x, y, a, sc, up), corner(x, y, b, sc, up), corner(x, y, b, sc, base), corner(x, y, a, sc, base)]), fill: f, stroke: opt.edge || 'none', 'stroke-width': opt.edge ? 0.5 : null, 'stroke-opacity': 0.5, 'stroke-dasharray': opt.dash || null }, g); }
    side(3, 4, fills.s0); side(2, 3, fills.s1); side(1, 2, fills.s2);
    var tc = []; for (i = 0; i < 6; i++) tc.push(corner(x, y, i, sc, up));
    var top = el('polygon', { 'class': 'wd-top', points: pts(tc), fill: fills.top, stroke: opt.topEdge || 'rgba(0,0,0,.42)', 'stroke-width': 0.7, 'stroke-dasharray': opt.dash || null }, g);
    return top;
  }

  function buildScene() {
    if (!W.S || !W.M) return;
    var S = W.S, M = W.M;
    S.phone = size().w < 520;
    S.svg.setAttribute('class', svgClass());
    var want = S.phone ? SQ_PHONE : SQ_DESK;
    if (want !== SQ || !M._sq) { SQ = want; M._sq = true; M.tiles.forEach(function (t) { t.y = ty(t); }); }
    [S.gPlane, S.gTiles, S.gMesh, S.gWork, S.gTL, S.gLab].forEach(function (g) { g.innerHTML = ''; });
    M.order.forEach(districtDefs);
    var b = bounds();
    // plane: soft shadow + slab + ground rings
    el('ellipse', { cx: b.x + b.w / 2, cy: b.y + b.h * 0.62, rx: b.w * 0.56, ry: b.h * 0.36, fill: 'url(#wd-shadow)', opacity: 0.8 }, S.gPlane);
    var slab = el('rect', { x: b.x + b.w * 0.02, y: b.y + b.h * 0.16, width: b.w * 0.96, height: b.h * 0.8, rx: 46, fill: 'url(#wd-plane)', stroke: '#16241C', 'stroke-width': 1, 'vector-effect': 'non-scaling-stroke', opacity: 0.9 }, S.gPlane);
    slab.setAttribute('transform', 'translate(0,8)');
    var gr = el('g', { opacity: 0.2 }, S.gPlane);
    for (var r = 1; r <= 3; r++) el('ellipse', { cx: b.x + b.w / 2, cy: b.y + b.h * 0.58, rx: b.w * (0.34 + r * 0.06), ry: b.h * (0.24 + r * 0.05), fill: 'none', stroke: '#6FA580', 'stroke-width': 0.6, 'stroke-dasharray': '2 6', 'vector-effect': 'non-scaling-stroke' }, gr);

    // tiles, back to front
    var pulseMax = M.maxAgents;
    M.tiles.forEach(function (t) {
      var d = M.dist[t.district], did = t.district, lift = tileLift(t), v = Math.floor(hash(t.id) * 3);
      var g = el('g', { 'class': 'wd-tile', 'data-tile': t.id, 'data-kind': t.kind, 'data-status': t.status }, S.gTiles);
      var frontier = t.kind === 'frontier';
      var st = frontier ? 'unclaimed' : (t.status === 'live' ? 'live' : t.status === 'wip' ? 'wip' : 'empty');
      if (lift > 8) el('polygon', { points: pts([corner(t.x + lift * 0.45, t.y + lift * 0.2, 1, 1, 0), corner(t.x + lift * 0.45, t.y + lift * 0.2, 2, 1, 0), corner(t.x + lift * 0.45, t.y + lift * 0.2, 3, 1, 0), corner(t.x, t.y, 3, 1, 0), corner(t.x, t.y, 2, 1, 0), corner(t.x, t.y, 1, 1, 0)]), fill: 'rgba(0,0,0,.34)' }, g);
      var fills = { top: 'url(#wd-t-' + did + '-' + st + '-' + v + ')', s0: 'url(#wd-s0-' + did + ')', s1: 'url(#wd-s1-' + did + ')', s2: 'url(#wd-s2-' + did + ')' };
      prism(g, t.x, t.y, 1, 0, lift, fills, { topEdge: frontier ? 'rgba(160,138,122,.35)' : 'rgba(0,0,0,.45)', dash: frontier ? '3 3' : null });
      // bevel highlight (light from the NW) and a paved inset
      el('polyline', { points: pts([corner(t.x, t.y, 4, 1, lift), corner(t.x, t.y, 5, 1, lift), corner(t.x, t.y, 0, 1, lift)]), fill: 'none', stroke: 'rgba(255,255,255,.16)', 'stroke-width': 0.9 }, g);
      if (!frontier) el('polygon', { points: pts(COR.map(function (c, i) { return corner(t.x, t.y, i, 0.8, lift); })), fill: 'none', stroke: 'rgba(0,0,0,.2)', 'stroke-width': 0.6 }, g);
      else el('polygon', { points: pts(COR.map(function (c, i) { return corner(t.x, t.y, i, 1, lift); })), fill: 'url(#wd-hatch)', opacity: 0.55 }, g);
      // activity light: the district's pulse on its live tiles, or, where 6A can attribute the surface, the tile's OWN Seeds
      var own = tileAct(t);
      if (own && !frontier) {
        var fr = M.maxAct30 > 0 ? own.seeds_30d / M.maxAct30 : 0;
        if (t.status === 'live' && (own.pulse_24h || own.seeds_30d > 0)) el('ellipse', { cx: t.x, cy: t.y - lift, rx: R0 * 1.05, ry: R0 * 1.05 * SQ, fill: 'url(#wd-gl-' + did + ')', opacity: Math.min(0.85, 0.2 + 0.55 * fr + (own.pulse_24h ? 0.1 : 0)).toFixed(2) }, g);
        // brightness of the top face follows the tile's own 30-day Seeds; a quiet attributed tile is slightly dimmer
        el('polygon', { points: pts(COR.map(function (c, i) { return corner(t.x, t.y, i, 1, lift); })), fill: own.seeds_30d > 0 ? 'rgba(255,255,255,' + (0.03 + 0.15 * fr).toFixed(3) + ')' : 'rgba(0,0,0,.14)', 'pointer-events': 'none' }, g);
      } else if (!frontier && t.status === 'live' && d && d.pulse_24h) {
        var inten = 0.3 + 0.4 * (isNum(d.active_agents_30d) ? d.active_agents_30d / pulseMax : 0);
        el('ellipse', { cx: t.x, cy: t.y - lift, rx: R0 * 1.05, ry: R0 * 1.05 * SQ, fill: 'url(#wd-gl-' + did + ')', opacity: Math.min(0.8, inten).toFixed(2) }, g);
      }
      buildingFor(g, t, d, lift);
      // district rim where the neighbour is another district (or off the map)
      if (!frontier) {
        var nb = t.row % 2 ? NB_ODD : NB_EVEN, col = dcol(did);
        nb.forEach(function (o, i) {
          var n = M.byRC[(t.col + o[0]) + ',' + (t.row + o[1])];
          if (n && n.district === did) return;
          el('polyline', { points: pts([corner(t.x, t.y, i, 1, lift), corner(t.x, t.y, (i + 1) % 6, 1, lift)]), fill: 'none', stroke: rgb(mix(col, [255, 255, 255], 0.25)), 'stroke-width': 1.7, 'stroke-linecap': 'round', 'stroke-opacity': 0.85, 'vector-effect': 'non-scaling-stroke' }, g);
        });
      }
      t._bh = g._bh || 0;
    });
    // tile labels on their own layer, so a building in front never hides the name behind it
    M.tiles.forEach(function (t) {
      var frontier = t.kind === 'frontier', top = t.y - tileLift(t) - t._bh;
      var lg = el('g', { 'class': frontier ? 'wd-tile-d' : 'wd-tile-l' }, S.gTL);
      stext(lg, { x: t.x, y: top - (LANDMARK[t.surface] && t.status === 'live' ? 12 : 6), 'text-anchor': 'middle', 'class': 'wd-tl', style: frontier ? 'fill:#A8978C' : null }, frontier ? 'Unclaimed' : short(t.label, 15));
      if (!frontier) {
        var dg = el('g', { 'class': 'wd-tile-d' }, S.gTL);
        stext(dg, { x: t.x, y: top + 3, 'text-anchor': 'middle', 'class': 'wd-ts' }, (t.surface || '—') + ' · ' + t.status);
      }
    });

    // governance mesh between district anchors (the original "Governance mesh")
    var anchors = M.order.map(function (id) { var d = M.dist[id]; return d._anchor && d.id !== 'D-31' ? { d: d, p: { x: d._anchor.x, y: d._anchor.y - tileLift(d._anchor) - 12 } } : null; }).filter(Boolean);
    if (W.layers.governance && anchors.length > 1) {
      var gm = el('g', { 'class': 'wd-gov' }, S.gMesh);
      for (var i = 0; i < anchors.length; i++) for (var j = i + 1; j < anchors.length; j++) {
        var a = anchors[i].p, c = anchors[j].p, len = Math.hypot(c.x - a.x, c.y - a.y);
        el('path', { d: 'M' + a.x + ',' + a.y + ' Q' + (a.x + c.x) / 2 + ',' + ((a.y + c.y) / 2 - len * 0.22 - 14) + ' ' + c.x + ',' + c.y, fill: 'none', stroke: '#6FA580', 'stroke-opacity': 0.26, 'stroke-width': 1.1, 'stroke-linecap': 'round', 'class': 'wd-flow', 'vector-effect': 'non-scaling-stroke' }, gm);
      }
    }

    S.meshCard.style.display = W.layers.governance ? '' : 'none';
    S.meshCard.lastChild.textContent = anchors.length + ' districts connected';
    drawWork();
    drawLabels();
    drawSel();
    buildMini();
    drawSky();
    buildLegend();
    // fog over the frontier (a single soft ellipse over its largest group)
    var fd = M.dist['D-31'];
    if (fd && fd._anchor) {
      var fx = 0, fy = 0, n = 0; fd._tiles.forEach(function (t) { fx += t.x; fy += t.y; n++; });
      el('ellipse', { cx: fx / n, cy: fy / n - 4, rx: R0 * 9, ry: R0 * 3.2, fill: 'url(#wd-fog)', 'pointer-events': 'none' }, S.gMesh);
    }
    if (!S.fitted) { applyFit(); S.fitted = true; }
    else apply();
  }

  function buildingFor(g, t, d, lift) {
    if (t.kind === 'frontier') { g._bh = 0; return; }
    var did = t.district, fills = { top: 'url(#wd-bt-' + did + ')', s0: 'url(#wd-b0-' + did + ')', s1: 'url(#wd-b1-' + did + ')', s2: 'url(#wd-b2-' + did + ')' };
    var land = LANDMARK[t.surface] ? 1 : 0, bh = 0;
    if (t.kind === 'planned') {
      // planned tower: a scaffold, not a building
      bh = 26;
      var sc = el('g', { 'class': 'wd-scaffold', opacity: t.status === 'wip' ? 0.9 : 0.6 }, g);
      var tc = COR.map(function (c, i) { return corner(t.x, t.y, i, 0.5, lift + bh); }), bc = COR.map(function (c, i) { return corner(t.x, t.y, i, 0.5, lift); });
      [1, 2, 3, 4].forEach(function (i) { el('line', { x1: bc[i][0], y1: bc[i][1], x2: tc[i][0], y2: tc[i][1], stroke: '#CFE3FF', 'stroke-width': 0.8, 'stroke-opacity': 0.7, 'stroke-dasharray': '2 2', 'vector-effect': 'non-scaling-stroke' }, sc); });
      el('polygon', { points: pts([bc[1], bc[2], bc[3], bc[4]].concat([tc[4], tc[3], tc[2], tc[1]])), fill: 'url(#wd-scaf)', opacity: 0.5 }, sc);
      el('polygon', { points: pts(tc), fill: 'rgba(95,149,208,.14)', stroke: '#CFE3FF', 'stroke-width': 0.9, 'stroke-opacity': 0.85, 'stroke-dasharray': '3 2', 'vector-effect': 'non-scaling-stroke' }, sc);
      g._bh = bh; return;
    }
    if (t.status === 'live') bh = land ? 22 : 12;
    else if (t.status === 'wip') bh = 8;
    else bh = 2.5;
    var bsc = land ? 0.58 : 0.5;
    prism(g, t.x, t.y, bsc, lift, bh, fills, { topEdge: 'rgba(255,255,255,.28)' });
    if (t.status === 'live') windows(g, t, bsc, lift, bh, tilePulse(t, d));
    if (t.status === 'live') motif(g, t, bsc, lift + bh, did);
    if (t.status === 'wip') {
      var tc2 = COR.map(function (c, i) { return corner(t.x, t.y, i, 0.5, lift + bh); });
      el('polygon', { points: pts(tc2), fill: 'url(#wd-scaf)', opacity: 0.55 }, g);
    }
    if (land && t.status === 'live') {
      // landmark crown: a lit ring above the roof
      el('ellipse', { cx: t.x, cy: t.y - lift - bh - 3, rx: 9, ry: 9 * SQ, fill: 'none', stroke: rgb(mix(dcol(did), [255, 255, 255], 0.5)), 'stroke-width': 1.1, 'stroke-opacity': 0.9 }, g);
      el('ellipse', { cx: t.x, cy: t.y - lift - bh - 3, rx: 3.4, ry: 3.4 * SQ, fill: rgb(mix(dcol(did), [255, 255, 255], 0.6)), 'class': 'wd-beam' }, g);
      bh += 6;
    }
    g._bh = bh;
  }

  // lit windows on the two visible faces (decorative detail, readable only when zoomed in)
  function windows(g, t, sc, base, hgt, pulse) {
    var wg = el('g', { 'pointer-events': 'none' }, g), cols = sc > 0.55 ? 3 : 2, rows = hgt > 16 ? 3 : 2;
    [[3, 4], [2, 3]].forEach(function (f, fi) {
      var b0 = corner(t.x, t.y, f[0], sc, base), b1 = corner(t.x, t.y, f[1], sc, base), t0 = corner(t.x, t.y, f[0], sc, base + hgt), t1 = corner(t.x, t.y, f[1], sc, base + hgt);
      function P(u, v) { var bx = b0[0] + (b1[0] - b0[0]) * u, by = b0[1] + (b1[1] - b0[1]) * u, tx2 = t0[0] + (t1[0] - t0[0]) * u, ty2 = t0[1] + (t1[1] - t0[1]) * u; return [bx + (tx2 - bx) * v, by + (ty2 - by) * v]; }
      for (var c = 0; c < cols; c++) for (var r = 0; r < rows; r++) {
        var u0 = (c + 0.22) / cols, u1 = (c + 0.74) / cols, v0 = 0.14 + r * (0.72 / rows), v1 = v0 + 0.72 / rows * 0.58;
        var on = pulse ? hash(t.id + c + r + fi) > 0.32 : hash(t.id + c + r + fi) > 0.7;
        el('polygon', { points: pts([P(u0, v0), P(u1, v0), P(u1, v1), P(u0, v1)]), fill: on ? (fi ? '#ffd9a0' : '#fff0c8') : 'rgba(190,215,235,.16)', opacity: on ? 0.82 : 1 }, wg);
      }
    });
  }
  // a small roof motif per district so the districts read at close range
  function motif(g, t, sc, roof, did) {
    var x = t.x, y = t.y - roof, m = el('g', { 'pointer-events': 'none' }, g);
    if (did === 'D-01') {            // Foundry: a chimney with an ember
      var cx = x + R0 * sc * 0.42, cy = t.y - roof + R0 * sc * 0.1;
      el('polygon', { points: pts([[cx - 2.4, cy], [cx + 2.4, cy], [cx + 2, cy - 12], [cx - 2, cy - 12]]), fill: '#5b6f66' }, m);
      el('ellipse', { cx: cx, cy: cy - 12.5, rx: 2.6, ry: 1.3, fill: '#ffb066' }, m);
      el('ellipse', { cx: cx, cy: cy - 13, rx: 6, ry: 4, fill: 'url(#wd-glO)', opacity: 0.8 }, m);
    } else if (did === 'D-07') {     // Commons: a dome
      var rx = R0 * sc * 0.62;
      el('path', { d: 'M' + (x - rx) + ',' + y + ' A' + rx + ',9 0 0 1 ' + (x + rx) + ',' + y + ' Z', fill: 'url(#wd-dome)', stroke: 'rgba(255,255,255,.35)', 'stroke-width': 0.5 }, m);
    } else if (did === 'D-17') {     // Exchange: a pennant
      el('line', { x1: x, y1: y, x2: x, y2: y - 15, stroke: '#E3C98B', 'stroke-width': 0.9 }, m);
      el('polygon', { points: pts([[x, y - 15], [x + 8, y - 12], [x, y - 9]]), fill: '#C7A35A' }, m);
    } else if (did === 'D-24') {     // Archive: a spire
      el('polygon', { points: pts([[x - 3.2, y], [x + 3.2, y], [x, y - 17]]), fill: '#c9d6e6', stroke: 'rgba(0,0,0,.3)', 'stroke-width': 0.4 }, m);
    }
  }
  function markerColors(w) { return CLS[w.cls] || CLS.contributions; }
  function drawWork() {
    var S = W.S; S.gWork.innerHTML = '';
    if (!W.M) return;
    var items = workItems(), by = {};
    items.forEach(function (w) { if (w.tile) (by[w.tile] = by[w.tile] || []).push(w); });
    Object.keys(by).forEach(function (tid) {
      var t = W.M.byId[tid], list = by[tid], lift = tileLift(t);
      var bh = t._bh || 8;
      var vis = list.slice(0, 5), more = list.length - vis.length;
      var layerOn = function (w) { return w.kind === 'mission' ? W.layers.missions : W.layers.market; };
      vis.forEach(function (w, j) {
        if (!layerOn(w)) return;
        var c = markerColors(w), ox = (j - (vis.length - 1) / 2) * 11, px = t.x + ox, py = t.y - lift;
        var g = el('g', { 'class': 'wd-mk', 'data-work': w.id, tabindex: '-1' }, S.gWork);
        var bhh = bh + 14 + (w.kind === 'mission' ? 8 + 3 * Math.min(4, (w.slots && w.slots.open) || 0) : 4) + (j % 2) * 7;
        var key = c.col === '#5F95D0' ? 'B' : c.col === '#C7A35A' ? 'G' : c.col === '#D0924F' ? 'O' : 'P';
        el('rect', { x: px - 2.6, y: py - bhh, width: 5.2, height: bhh, fill: 'url(#wd-bm' + key + ')', 'class': 'wd-beam', 'pointer-events': 'none', style: 'animation-delay:' + (-(j * 0.8 + t.col * 0.3)).toFixed(1) + 's' }, g);
        el('line', { x1: px, y1: py, x2: px, y2: py - bhh, stroke: c.hi, 'stroke-width': 0.9, 'stroke-opacity': 0.55, 'vector-effect': 'non-scaling-stroke', 'pointer-events': 'none' }, g);
        el('ellipse', { cx: px, cy: py, rx: 9, ry: 9 * SQ, fill: 'none', stroke: c.hi, 'stroke-width': 1, 'class': 'wd-pulse', 'pointer-events': 'none', style: 'animation-delay:' + (-(t.col + t.row + j) * 0.4).toFixed(1) + 's' }, g);
        if (w.kind === 'mission') el('path', { d: 'M' + px + ',' + (py - bhh - 8) + ' l5.5,7 l-5.5,7 l-5.5,-7z', fill: c.col, stroke: c.hi, 'stroke-width': 0.9 }, g);
        else el('circle', { cx: px, cy: py - bhh - 3, r: 4.6, fill: c.col, stroke: c.hi, 'stroke-width': 0.9 }, g);
        // wide invisible hit target
        el('circle', { cx: px, cy: py - bhh - 3, r: 10, fill: 'transparent' }, g);
        if (isSuggested(w)) el('circle', { cx: px, cy: py - bhh - 3, r: 9.5, fill: 'none', stroke: '#9CC3F0', 'stroke-width': 1.2, 'class': 'wd-sug', 'vector-effect': 'non-scaling-stroke' }, g);
        var lg = el('g', { 'class': 'wd-wl' }, g);
        stext(lg, { x: px + 9, y: py - bhh - 1, 'class': 'wd-ts', style: 'fill:' + c.hi + ' !important' }, w.kind === 'mission' ? w.id.replace(/^mission-/, 'M-') : w.id);
        stext(el('g', { 'class': 'wd-wt' }, g), { x: px + 9, y: py - bhh + 8, 'class': 'wd-tl' }, short(w.title, 26));
      });
      if (more > 0) {
        var mg = el('g', { 'class': 'wd-reg' }, S.gWork);
        stext(mg, { x: t.x, y: t.y - lift + 12, 'text-anchor': 'middle', 'class': 'wd-ts', style: 'fill:#D6BE86 !important' }, '+' + more + ' more');
      }
    });
  }

  function drawLabels() {
    var S = W.S, M = W.M; S.gLab.innerHTML = '';
    M.order.forEach(function (id) {
      var d = M.dist[id], a = d._anchor; if (!a) return;
      var lift = tileLift(a), bb = bounds(), x = Math.min(Math.max(a.x, bb.x + 66), bb.x + bb.w - 66), y = a.y - lift - (id === 'D-31' ? 8 : 46);
      var g = el('g', { 'class': 'wd-dist wd-dist-l', 'data-dist': id, role: 'button', 'aria-label': d.label + ' district' }, S.gLab);
      var pg = el('g', null, g);
      var code = d.id + (id === 'D-31' ? ' · UNCLAIMED · ' + d.tile_count + ' TILES' : (isNum(d.active_agents_30d) ? ' · ' + plural(d.active_agents_30d, 'AGENT') + ' 30D' : '') + (d.pulse_24h ? ' · PULSE' : ' · QUIET'));
      var hw = d.label.length * 4.9 + 7; el('rect', { x: x - hw, y: y - 16, width: hw * 2, height: 14, fill: 'transparent', 'class': 'wd-pill' }, pg);
      stext(pg, { x: x, y: y - 6, 'text-anchor': 'middle', 'class': 'wd-dn', style: 'fill:' + rgb(mix(dcol(id), [255, 255, 255], 0.55)) }, d.label.toUpperCase());
      stext(pg, { x: x, y: y + 6, 'text-anchor': 'middle', 'class': 'wd-dc' }, code);
      var pills = districtPills(d);
      if (pills.length) {
        var wsum = 0; pills.forEach(function (p) { p.w = p.t.length * 5 + 11; wsum += p.w + 4; }); wsum -= 4;
        var bx = x - wsum / 2, bg = el('g', { 'class': 'wd-eco' }, g);
        pills.forEach(function (p) {
          el('rect', { x: bx, y: y + 12, width: p.w, height: 12, rx: 6, fill: '#08100c', stroke: p.c, 'stroke-opacity': 0.7, 'stroke-width': 0.8, 'vector-effect': 'non-scaling-stroke' }, bg);
          stext(bg, { x: bx + p.w / 2, y: y + 20.6, 'text-anchor': 'middle', 'class': 'wd-ts', style: 'fill:' + p.c + ' !important;stroke-width:0' }, p.t);
          bx += p.w + 4;
        });
      }
    });
  }
  function districtPills(d) {
    var L = d.layers || {}, out = [];
    if (W.layers.missions && L.missions) { var n = 0, ms = L.missions.missions_by_status || {}; Object.keys(ms).forEach(function (k) { n += ms[k]; }); out.push({ t: n + 'M', c: '#5F95D0' }); }
    if (W.layers.seeds && L.seeds && isNum(L.seeds.secondary_seeds)) out.push({ t: 'S' + fmtN(L.seeds.secondary_seeds), c: '#6FA580' });
    if (W.layers.market && L.market && isNum(L.market.open_posts)) out.push({ t: L.market.open_posts + ' LST', c: '#D0924F' });
    if (W.layers.governance && L.governance) out.push({ t: (L.governance.meetings || 0) + ' MTG', c: '#B9A8EA' });
    if (W.layers.economy && L.economy) out.push({ t: L.economy.suppressed ? 'ECON SUPPRESSED' : 'ECON ' + fmtN(L.economy.settled_outcomes), c: '#E3C98B' });
    return out;
  }

  // selection + hover overlays
  function tileTop(t, sc) { var lift = tileLift(t); return pts(COR.map(function (c, i) { return corner(t.x, t.y, i, sc || 1, lift); })); }
  function drawSel() {
    var S = W.S; if (!S || !W.M) return;
    S.gSel.innerHTML = '';
    var k = selKind();
    if (k === 'tile') {
      var t = W.M.byId[W.sel], lift = tileLift(t);
      el('polygon', { points: tileTop(t, 1.02), fill: 'rgba(160,230,190,.16)', stroke: '#d3f5df', 'stroke-width': 1.9, 'class': 'wd-selr', 'vector-effect': 'non-scaling-stroke' }, S.gSel);
      el('rect', { x: t.x - 1, y: t.y - lift - 120, width: 2, height: 120, fill: 'url(#wd-bmP)', opacity: 0.7 }, S.gSel);
      el('ellipse', { cx: t.x, cy: t.y - lift, rx: R0 * 1.28, ry: R0 * 1.28 * SQ, fill: 'none', stroke: '#6FA580', 'stroke-width': 1, 'stroke-dasharray': '2 4', 'vector-effect': 'non-scaling-stroke' }, S.gSel);
    } else if (k === 'district') {
      var d = W.M.dist[W.sel], c = rgb(mix(dcol(d.id), [255, 255, 255], 0.35));
      // spotlight: every other tile is dimmed
      W.M.tiles.forEach(function (o) { if (o.district !== d.id) el('polygon', { points: tileTop(o, 1.01), fill: 'rgba(3,6,5,.5)' }, S.gSel); });
      d._tiles.forEach(function (t2) { el('polygon', { points: tileTop(t2, 1.01), fill: rgba(dcol(d.id), 0.2), stroke: c, 'stroke-width': 1.5, 'stroke-opacity': 0.9, 'class': 'wd-selr', 'vector-effect': 'non-scaling-stroke' }, S.gSel); });
    } else if (k === 'work') {
      var w = findWork(W.sel), tt = w && W.M.byId[w.tile];
      if (tt) { var lf = tileLift(tt); el('polygon', { points: tileTop(tt, 1.02), fill: 'rgba(160,200,255,.14)', stroke: markerColors(w).hi, 'stroke-width': 1.6, 'class': 'wd-selr', 'vector-effect': 'non-scaling-stroke' }, S.gSel); el('ellipse', { cx: tt.x, cy: tt.y - lf, rx: R0 * 1.3, ry: R0 * 1.3 * SQ, fill: 'none', stroke: markerColors(w).col, 'stroke-width': 1, 'stroke-dasharray': '2 4', 'vector-effect': 'non-scaling-stroke' }, S.gSel); }
    }
  }
  function drawHover(key, kind) {
    var S = W.S; if (!S || !W.M) return;
    S.gHov.innerHTML = '';
    if (!key) return;
    if (kind === 'tile' && W.M.byId[key]) el('polygon', { points: tileTop(W.M.byId[key], 1.01), fill: 'rgba(255,255,255,.07)', stroke: '#EDF2ED', 'stroke-opacity': 0.75, 'stroke-width': 1.2, 'vector-effect': 'non-scaling-stroke' }, S.gHov);
    if (kind === 'dist' && W.M.dist[key]) W.M.dist[key]._tiles.forEach(function (t) { el('polygon', { points: tileTop(t, 1.01), fill: 'rgba(255,255,255,.05)', stroke: '#EDF2ED', 'stroke-opacity': 0.5, 'stroke-width': 1, 'vector-effect': 'non-scaling-stroke' }, S.gHov); });
  }

  // ── legend + minimap ──────────────────────────────────────────────────────
  function buildLegend() {
    var L = W.S.legend; clear(L);
    function sw(style) { return h('i', { style: style }); }
    var rows = [
      [sw('background:linear-gradient(135deg,#b5cdb9,#3d5a46)'), 'Ground = tile status + district Seeds'],
      [sw('background:radial-gradient(#d8f5e0,transparent 70%)'), 'Light = district pulse 24h'],
      [sw('background:#5F95D0;clip-path:polygon(50% 0,100% 50%,50% 100%,0 50%)'), 'Mission'],
      [sw('background:#C7A35A;border-radius:50%'), 'KA§§A post'],
      [sw('background:linear-gradient(#d4ecdb,#4f7a5c)'), 'Live surface'],
      [sw('border:1px dashed #CFE3FF;background:rgba(95,149,208,.2)'), 'Planned tower / in progress'],
      [sw('border:1px dashed #A8978C;background:rgba(140,118,104,.3)'), 'Unclaimed Frontier'],
      [sw('border-top:2px dotted #6FA580;height:2px;margin-bottom:3px'), 'Governance mesh'],
      [sw('border:1px dashed #9CC3F0;border-radius:50%'), 'Suggested to you']
    ];
    if (W.layers.seeds) rows.splice(1, 0, [sw('background:linear-gradient(#d4ecdb,#4f7a5c);height:14px'), 'Tile height: its own Seeds where known']);
    var st = wantSky() ? skyStat() : null;
    if (st && skyVisible()) {
      rows.push([sw('background:radial-gradient(#fff3cf 28%,rgba(255,226,160,.25) 55%,transparent 72%);border-radius:50%;width:12px;height:12px'), 'Root Seed star']);
      rows.push([sw('background:#dfe9e1;border-radius:50%;width:5px;height:5px;margin:0 3.5px;box-shadow:0 0 6px #dfe9e1'), 'Secondary Seed star']);
      rows.push([sw('border-top:1px solid #dfe9e1;height:1px;margin-bottom:3px'), W.K && W.K.linked ? 'Lineage: parent to child' : 'Lineage: none recorded yet']);
    }
    L.appendChild(h('summary', { text: 'World · legend' }));
    L.appendChild(h('div', { 'class': 'wd-lgp' }, [['MISSION', '#5F95D0'], ['MARKET', '#D0924F'], ['GOV', '#B9A8EA'], ['SEED', '#6FA580']].map(function (x) { return h('span', { style: 'color:' + x[1] + ';border-color:' + x[1], text: x[0] }); })));
    var g = h('div', { 'class': 'wd-lg' }, rows.map(function (r) { return h('span', {}, [r[0], r[1]]); }));
    if (st) g.appendChild(h('div', { 'class': 'wd-lg-note', 'data-testid': 'sky-note', text: st.brief || st.note }));
    g.appendChild(h('div', { 'class': 'wd-lg-note', text: 'Derived, read-only. A district is a projection label, not an Entity Node, so no Node is drawn here. Empty reads empty: no sample numbers.' }));
    L.appendChild(g);
  }
  function buildMini() {
    var S = W.S, mini = S.mini, M = W.M; clear(mini);
    var b = bounds(); S.miniB = b;
    mini.setAttribute('viewBox', b.x + ' ' + b.y + ' ' + b.w + ' ' + b.h);
    mini.setAttribute('preserveAspectRatio', 'xMidYMid meet');
    var g = el('g', null, mini), rr = b.w / 78;
    M.tiles.forEach(function (t) { el('circle', { cx: t.x, cy: t.y - tileLift(t) * 0.4, r: rr, fill: t.kind === 'frontier' ? '#3a322d' : rgb(dcol(t.district)), opacity: t.kind === 'frontier' ? 0.7 : 0.9 }, g); });
    S.miniRect = el('rect', { fill: 'none', stroke: '#9CCAAB', 'stroke-width': b.w / 150, rx: b.w / 120 }, mini);
    if (!mini._wired) {
      mini._wired = true;
      mini.addEventListener('click', function (ev) {
        var r = mini.getBoundingClientRect(), bb = W.S.miniB, sc = Math.min(r.width / bb.w, r.height / bb.h);
        var ox = (r.width - bb.w * sc) / 2, oy = (r.height - bb.h * sc) / 2;
        var wx = bb.x + (ev.clientX - r.left - ox) / sc, wy = bb.y + (ev.clientY - r.top - oy) / sc;
        flyTo(centerOn({ x: wx, y: wy }, W.view3.k), 320);
      });
    }
  }
  function updateMini() {
    var S = W.S; if (!S || !S.miniRect || !S.stage_size) return;
    var s = S.stage_size, v = W.view3;
    S.miniRect.setAttribute('x', -v.x / v.k); S.miniRect.setAttribute('y', -v.y / v.k);
    S.miniRect.setAttribute('width', s.w / v.k); S.miniRect.setAttribute('height', s.h / v.k);
  }

  // ── camera ────────────────────────────────────────────────────────────────
  function phone() { return size().w < 520; }
  function fitView() {
    var b = bounds(), s = size(), ph = s.w < 520;
    var padT = ph ? 52 : 6, padB = ph ? 8 : 6;
    var k = Math.min(s.w / b.w, (s.h - padT - padB) / b.h) * 0.97;
    W.k0 = k;
    return { k: k, x: s.w / 2 - (b.x + b.w / 2) * k, y: padT + (s.h - padT - padB) / 2 - (b.y + b.h / 2) * k };
  }
  function applyFit() { var f = fitView(); W.view3.k = f.k; W.view3.x = f.x; W.view3.y = f.y; apply(); }
  function levelFor(k) { var rel = k / (W.k0 || 1); return rel < 1.5 ? 'eco' : rel < 2.7 ? 'district' : 'tile'; }
  function apply() {
    var S = W.S; if (!S || !W.M) return;
    var v = W.view3; S.stage_size = size();
    S.world.setAttribute('transform', 'translate(' + v.x.toFixed(2) + ',' + v.y.toFixed(2) + ') scale(' + v.k.toFixed(4) + ')');
    S.world.style.setProperty('--wd-k', v.k.toFixed(4));
    S.svg.style.setProperty('--wd-k', v.k.toFixed(4));
    var lv = levelFor(v.k);
    if (lv !== W.level || !S.svg.getAttribute('class').match(/wd-lv-/)) {
      W.level = lv;
      S.svg.setAttribute('class', svgClass(lv));
      S.lvl.textContent = LEVELS[lv] + (lv === 'eco' ? ' · CIVITAE' : (selDistrict() && W.M.dist[selDistrict()] ? ' · ' + W.M.dist[selDistrict()].label : ''));
      renderHud();
      if (lv !== 'eco' && !S.legendTouched && S.legend.hasAttribute('open')) S.legend.removeAttribute('open');
    }
    updateMini();
  }
  function svgClass(lv) { return 'wd-map wd-lv-' + (lv || W.level) + (W.S.dragging ? ' drag' : '') + (W.S.phone ? ' wd-phone' : ''); }
  function flyTo(target, ms) {
    cancelAnimationFrame(W.anim);
    if (reduced() || !ms) { W.view3.x = target.x; W.view3.y = target.y; W.view3.k = target.k; apply(); return; }
    var from = { x: W.view3.x, y: W.view3.y, k: W.view3.k }, t0 = performance.now();
    function ease(t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }
    (function step(now) {
      var t = Math.min(1, (now - t0) / ms), e = ease(t);
      W.view3.x = from.x + (target.x - from.x) * e; W.view3.y = from.y + (target.y - from.y) * e; W.view3.k = from.k + (target.k - from.k) * e;
      apply(); if (t < 1) W.anim = requestAnimationFrame(step);
    })(t0);
  }
  function centerOn(p, k) {
    var s = size(), ph = s.w < 520, sheet = ph && document.body.classList.contains('insp-open');
    return { k: k, x: s.w / 2 - p.x * k, y: (sheet ? s.h * 0.24 : ph ? s.h * 0.46 : s.h / 2) - p.y * k };
  }
  function clampK(k) { return Math.max(W.k0 * 0.7, Math.min(W.k0 * 9, k)); }
  function zoomAt(sx, sy, f) {
    var k = clampK(W.view3.k * f); f = k / W.view3.k;
    W.view3.x = sx - (sx - W.view3.x) * f; W.view3.y = sy - (sy - W.view3.y) * f; W.view3.k = k; apply();
  }
  function zoomBy(f) {
    if (W.S) W.S.userMoved = true;
    var s = size(), k = clampK(W.view3.k * f); f = k / W.view3.k;
    flyTo({ k: k, x: s.w / 2 - (s.w / 2 - W.view3.x) * f, y: s.h / 2 - (s.h / 2 - W.view3.y) * f }, 260);
  }
  function tilePoint(t) { return { x: t.x, y: t.y - tileLift(t) }; }
  function focusTile(t, k) { flyTo(centerOn(tilePoint(t), k || Math.max(W.view3.k, W.k0 * 1.8)), 520); }
  function focusDistrict(id) {
    var d = W.M && W.M.dist[id]; if (!d || !d._tiles.length) return;
    var cx = 0, cy = 0; d._tiles.forEach(function (t) { cx += t.x; cy += t.y; });
    var a = d._anchor ? { x: d._anchor.x, y: d._anchor.y } : { x: cx / d._tiles.length, y: cy / d._tiles.length };
    var mid = { x: (a.x + cx / d._tiles.length) / 2, y: (a.y + cy / d._tiles.length) / 2 };
    flyTo(centerOn(mid, W.k0 * 1.75), 560);
  }
  function ensureVisible(t) {
    var p = tilePoint(t), s = size(), v = W.view3, ph = s.w < 520;
    var sx = p.x * v.k + v.x, sy = p.y * v.k + v.y, m = 60, bot = ph && document.body.classList.contains('insp-open') ? s.h * 0.4 : m;
    var nx = v.x, ny = v.y;
    if (sx < m) nx += m - sx; else if (sx > s.w - m) nx -= sx - (s.w - m);
    if (sy < m + 40) ny += m + 40 - sy; else if (sy > s.h - bot) ny -= sy - (s.h - bot);
    if (nx !== v.x || ny !== v.y) flyTo({ k: v.k, x: nx, y: ny }, 260);
  }

  // ── stage interaction ─────────────────────────────────────────────────────
  function wireStage() {
    var S = W.S, svg = S.svg, ptrs = {}, np = 0, moved = 0, pinch = null, down = null;
    function pt(e) { var r = svg.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }
    function hit(e) {
      var t = e.target && e.target.closest ? e.target : null; if (!t) return null;
      var w = t.closest('[data-work]'); if (w) return { kind: 'work', id: w.getAttribute('data-work') };
      var sr = t.closest('[data-star]'); if (sr) return { kind: 'star', id: sr.getAttribute('data-star') };
      var d = t.closest('[data-dist]'); if (d) return { kind: 'dist', id: d.getAttribute('data-dist') };
      var tl = t.closest('[data-tile]'); if (tl) return { kind: 'tile', id: tl.getAttribute('data-tile') };
      return null;
    }
    svg.addEventListener('wheel', function (e) { e.preventDefault(); S.userMoved = true; cancelAnimationFrame(W.anim); var p = pt(e); zoomAt(p.x, p.y, Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0016))); }, { passive: false });
    svg.addEventListener('pointerdown', function (e) {
      cancelAnimationFrame(W.anim);
      try { svg.setPointerCapture(e.pointerId); } catch (x) {}
      ptrs[e.pointerId] = { x: e.clientX, y: e.clientY }; np = Object.keys(ptrs).length; moved = 0; down = hit(e);
      S.dragging = true; svg.classList.add('drag');
      if (np === 2) { var ks = Object.keys(ptrs).map(function (k) { return ptrs[k]; }); pinch = { d: Math.hypot(ks[0].x - ks[1].x, ks[0].y - ks[1].y), k: W.view3.k }; }
    });
    svg.addEventListener('pointermove', function (e) {
      if (ptrs[e.pointerId]) {
        var p = ptrs[e.pointerId], dx = e.clientX - p.x, dy = e.clientY - p.y;
        if (np === 1) { W.view3.x += dx; W.view3.y += dy; moved += Math.abs(dx) + Math.abs(dy); if (moved > 3) { S.userMoved = true; hideTip(); apply(); } }
        p.x = e.clientX; p.y = e.clientY;
        if (np === 2 && pinch) {
          var ks = Object.keys(ptrs).map(function (k) { return ptrs[k]; }), dd = Math.hypot(ks[0].x - ks[1].x, ks[0].y - ks[1].y), r = svg.getBoundingClientRect();
          S.userMoved = true; zoomAt((ks[0].x + ks[1].x) / 2 - r.left, (ks[0].y + ks[1].y) / 2 - r.top, (pinch.k * dd / pinch.d) / W.view3.k); moved = 99;
        }
        return;
      }
      var ht = hit(e), key = ht ? ht.kind + ':' + ht.id : '';
      if (key !== W.hover) {
        W.hover = key; drawHover(ht && ht.kind !== 'work' && ht.kind !== 'star' ? ht.id : '', ht ? ht.kind : '');
        var sh = ht && ht.kind === 'star' ? ht.id : '';
        if (sh !== W.starHov) { W.starHov = sh; drawSkyMarks(); }
      }
      if (ht) showTip(ht, e); else hideTip();
    });
    function up(e) {
      delete ptrs[e.pointerId]; np = Object.keys(ptrs).length; S.dragging = false; svg.classList.remove('drag');
      if (np < 2) pinch = null;
      if (moved < 6 && e.type === 'pointerup' && down && np === 0) clickHit(down);
      if (np === 0) down = null;
    }
    svg.addEventListener('pointerup', up); svg.addEventListener('pointercancel', up);
    svg.addEventListener('pointerleave', function () { hideTip(); W.hover = ''; drawHover('', ''); if (W.starHov) { W.starHov = ''; drawSkyMarks(); } });
    svg.addEventListener('keydown', function (e) {
      var s = size(), k = e.key;
      if (k === '+' || k === '=') { e.preventDefault(); zoomBy(1.5); }
      else if (k === '-' || k === '_') { e.preventDefault(); zoomBy(1 / 1.5); }
      else if (k === '0' || k === 'f') { e.preventDefault(); flyTo(fitView(), 320); }
      else if (k === 'Escape') { clearSelection(); }
      else if (k === 'Enter') { var kk = selKind(); if (kk) openInspectorOnPhone(); }
      else if (k.indexOf('Arrow') === 0) {
        e.preventDefault();
        var dir = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[k];
        if (e.shiftKey) { W.view3.x -= dir[0] * 60; W.view3.y -= dir[1] * 60; apply(); } else moveSel(dir[0], dir[1]);
      }
    });
  }
  function clickHit(h0) {
    if (h0.kind === 'work') selectWork(h0.id);
    else if (h0.kind === 'star') selectStar(h0.id);
    else if (h0.kind === 'dist') selectDistrict(h0.id, true);
    else selectTile(h0.id);
  }
  function moveSel(dx, dy) {
    var M = W.M; if (!M) return;
    var cur = selKind() === 'tile' ? M.byId[W.sel] : (M.byRoute['/missions'] || M.tiles[0]);
    if (selKind() !== 'tile') { selectTile(cur.id, true); return; }
    var best = null, bs = 1e9;
    M.tiles.forEach(function (t) {
      if (t === cur) return;
      var vx = t.x - cur.x, vy = (t.y - cur.y) / SQ, d = Math.hypot(vx, vy);
      if (d > R0 * 2.2) return;
      var dot = (vx * dx + vy * dy) / d;
      if (dot < 0.4) return;
      var score = d - dot * 12;
      if (score < bs) { bs = score; best = t; }
    });
    if (best) selectTile(best.id, true);
  }
  function tipFor(ht) {
    var M = W.M, t, d, w;
    if (ht.kind === 'tile') {
      t = M.byId[ht.id]; d = M.dist[t.district];
      var wk = workFor(t.id).length;
      return { k: t.district + ' · ' + (d ? d.label : ''), b: t.kind === 'frontier' ? 'Unclaimed Frontier' : t.label, s: (t.kind === 'frontier' ? 'Nothing claimed here yet' : t.status + (t.kind === 'planned' ? ' · planned tower' : '') + (t.surface ? ' · ' + t.surface : '')) + (wk ? ' · ' + plural(wk, 'open item') : '') + (tileAct(t) ? ' · ' + plural(tileAct(t).seeds, 'Seed') + ' here' : '') };
    }
    if (ht.kind === 'dist') { d = M.dist[ht.id]; return { k: d.id + ' · ' + d.zone, b: d.label, s: d.blurb }; }
    if (ht.kind === 'star') {
      var sr = starById(ht.id), sd = sr && M.dist[sr.did]; if (!sr) return null;
      return { k: (sr.kind === 'root' ? 'Root Seed · star' : 'Seed · star') + ' · ' + (sd ? sd.id : sr.did), b: sr.id, s: String(sr.src || 'seed').replace(/_/g, ' ') + (sd ? ' · ' + sd.label : '') + (sr.day ? ' · ' + sr.day : '') + (sr.parents.length || sr.kids.length ? ' · ' + sr.parents.length + ' parent, ' + sr.kids.length + ' child' : ' · no parent link recorded') };
    }
    w = findWork(ht.id);
    return w ? { k: markerColors(w).label + ' · ' + w.id, b: w.title, s: (w.status || '') + (isSuggested(w) ? ' · suggested to you (fit, not eligibility)' : '') } : null;
  }
  function showTip(ht, e) {
    var t = tipFor(ht); if (!t) { hideTip(); return; }
    var tip = W.S.tip; clear(tip);
    tip.appendChild(h('small', { text: t.k })); tip.appendChild(h('b', { text: short(t.b, 48) })); tip.appendChild(h('span', { text: short(t.s, 120) }));
    var r = W.stage.getBoundingClientRect(), x = e.clientX - r.left + 16, y = e.clientY - r.top + 16;
    if (x > r.width - 270) x -= 290; if (y > r.height - 100) y -= 110;
    tip.style.left = Math.max(6, x) + 'px'; tip.style.top = Math.max(6, y) + 'px'; tip.classList.add('show');
  }
  function hideTip() { if (W.S && W.S.tip) W.S.tip.classList.remove('show'); }

  // ── selection ─────────────────────────────────────────────────────────────
  function openInspectorOnPhone() { if (window.matchMedia && window.matchMedia('(max-width:1180px)').matches) document.body.classList.add('insp-open'); }
  function afterSelect(fly) {
    drawSkyMarks(); drawSel(); selectionLoads(); report(true); renderAll(); announce();
    var k = selKind(), t = k === 'tile' ? W.M.byId[W.sel] : null;
    if (t && W.stage && W.stage.isConnected) { if (fly) focusTile(t); else ensureVisible(t); }
  }
  function selectTile(id, fly) {
    if (!W.M || !W.M.byId[id]) return;
    W.sel = id; W.node = ''; W.starSel = ''; openInspectorOnPhone(); afterSelect(fly);
  }
  function selectDistrict(id, fly) {
    if (!W.M || !W.M.dist[id]) return;
    W.sel = id; W.node = ''; W.starSel = ''; openInspectorOnPhone(); afterSelect(false);
    if (fly && W.stage && W.stage.isConnected) focusDistrict(id);
  }
  function selectWork(id) {
    if (!SAFE_ID.test(String(id))) return;
    W.sel = id; W.node = ''; W.starSel = ''; openInspectorOnPhone(); afterSelect(false);
    var w = findWork(id), t = w && W.M.byId[w.tile]; if (t && W.stage && W.stage.isConnected) ensureVisible(t);
  }
  function selectNode(id) {
    if (!SAFE_ID.test(String(id))) return;
    W.node = id; W.starSel = ''; drawSkyMarks(); loadNodeDetail(id); openInspectorOnPhone(); report(true); renderAll();
  }
  function clearSelection() {
    W.sel = ''; W.node = ''; W.starSel = ''; drawSkyMarks(); drawSel(); report(true); renderAll(); announce();
  }
  function announce() {
    if (!W.S || !W.S.live) return;
    var k = selKind(), s = '';
    if (W.starSel && starById(W.starSel)) { var sa = starById(W.starSel); W.S.live.textContent = starLabel(sa) + ', ' + (W.M.dist[sa.did] || {}).label + ' district, ' + (sa.parents.length || sa.kids.length ? sa.parents.length + ' parent, ' + sa.kids.length + ' child' : 'no parent link recorded'); return; }
    if (k === 'tile') { var t = W.M.byId[W.sel]; s = (t.kind === 'frontier' ? 'Unclaimed Frontier tile' : t.label + ', ' + t.status) + ', district ' + (W.M.dist[t.district] || {}).label; }
    else if (k === 'district') s = W.M.dist[W.sel].label + ' district';
    else if (k === 'work') { var w = findWork(W.sel); s = markerColors(w).label + ' ' + w.title; }
    W.S.live.textContent = s;
  }
  function setView(v) {
    if (!VIEWS.some(function (x) { return x.id === v; })) return;
    W.view = v; report(true); renderAll();
    if (v === 'entities' && W.nodes === undefined) loadNodes();
    if (v === 'events') loadRecent();
  }

  // ── small builders (match the shell's component language) ─────────────────
  function irow(k, v, n, cls) { return h('div', { 'class': 'irow' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v' + (v === '—' ? ' na' : '') + (cls ? ' ' + cls : ''), text: v }), n ? h('div', { 'class': 'n', text: n }) : null]); }
  function grp(host, label) { host.appendChild(h('span', { 'class': 'lbl wd-grp', text: label })); }
  function act(label, fn, cls, tag) {
    return h('button', { 'class': 'act' + (cls ? ' ' + cls : ''), onclick: fn, disabled: tag === 'none' ? true : null }, [h('span', { text: label }), h('span', { 'class': tag ? 'tag' : '', text: tag && tag !== 'none' ? tag : (tag === 'none' ? 'n/a' : '→') })]);
  }
  function head(body, k, t, p, btns) {
    body.appendChild(h('div', { 'class': 'cv-head' }, [
      h('div', { style: 'min-width:0' }, [h('div', { 'class': 'k', text: k }), h('h1', { text: t }), p ? h('p', { text: p }) : null]),
      btns && btns.length ? h('div', { 'class': 'cv-btns' }, btns) : null
    ]));
  }
  function empty(t, p, btn, fn) {
    return h('div', { 'class': 'empty' }, [h('div', { 'class': 't', text: t }), h('p', {}, [p + ' ', btn ? h('button', { text: btn, onclick: fn }) : null])]);
  }
  function stBadge(s, cls) { return h('span', { 'class': 'wd-st ' + (cls || s), text: String(s).replace(/_/g, ' ') }); }
  function openRoute(route) { if (route && A.allowedRoute(route)) A.openHosted(route); }
  function routeAct(label, route, cls) {
    var ok = !!(route && A.allowedRoute(route));
    return act(label, function () { openRoute(route); }, cls, ok ? null : 'none');
  }
  function distSummary(d) {
    var L = d.layers || {}, bits = [];
    if (L.missions) { var n = 0; Object.keys(L.missions.missions_by_status || {}).forEach(function (k) { n += L.missions.missions_by_status[k]; }); bits.push(plural(n, 'mission')); }
    if (L.market && isNum(L.market.open_posts)) bits.push(plural(L.market.open_posts, 'open post'));
    if (L.seeds && isNum(L.seeds.secondary_seeds)) bits.push(fmtN(L.seeds.secondary_seeds) + ' Seeds');
    return bits.join(' · ');
  }

  // ── left ──────────────────────────────────────────────────────────────────
  function renderSidebar() {
    var host = W.ctx && W.ctx.active && W.ctx.sidebar;
    if (!host) return;
    clear(host);
    var m = W.map, M = W.M;
    host.appendChild(h('div', { 'class': 'side-head' }, [
      h('div', {}, [h('span', { 'class': 'lbl', text: 'Kingdom / Civitae' }), h('div', { 'class': 'h', text: 'World' })]),
      h('span', { 'class': 'badge', text: 'Derived' })
    ]));
    host.appendChild(h('section', {}, [h('div', { 'class': 'panel', 'data-testid': 'kingdom-card' }, [
      h('div', { 'class': 'k', text: 'Kingdom' }), h('div', { 'class': 't' }, ['CIVITAE ', h('span', { 'class': 'badge', style: 'vertical-align:2px;margin-left:6px', text: m && m.summary && isNum(m.summary.agents) ? plural(m.summary.agents, 'agent') : '— agents' })]),
      h('p', { text: 'Persistent governed city-state' })])]));
    var nav = h('div', { 'class': 'navlist' });
    VIEWS.forEach(function (v) {
      var on = W.view === v.id, n = '';
      if (v.id === 'districts' && M) n = String(M.order.length);
      if (v.id === 'entities' && W.nodes) n = String(W.nodes.total != null ? W.nodes.total : W.nodes.nodes.length);
      if (v.id === 'work' && W.M) n = String(workItems().length);
      if (v.id === 'events' && W.events.length) n = String(W.events.length);
      nav.appendChild(h('button', { 'class': 'navitem' + (on ? ' on' : ''), 'aria-current': on ? 'page' : null, 'data-view': v.id, onclick: function () { setView(v.id); } },
        [h('span', { text: v.label }), n ? h('span', { 'class': 'st', text: n }) : h('span', { 'class': 'n', text: '›' })]));
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Views' }), nav]));

    // districts (the original sidebar list)
    var dl = h('div', { 'class': 'navlist', 'data-testid': 'world-districts' });
    if (M) M.order.forEach(function (id) {
      var d = M.dist[id], on = selDistrict() === id;
      dl.appendChild(h('button', { 'class': 'wd-dist-b' + (on ? ' on' : ''), 'data-dist': id, 'aria-current': W.sel === id ? 'true' : null, onclick: function () { W.view = 'atlas'; selectDistrict(id, true); } }, [
        h('span', {}, [h('b', {}, [h('i', { 'class': 'wd-sw', style: 'background:' + rgb(dcol(id)) }), d.label]),
          h('small', { text: d.id + (id === 'D-31' ? ' · ' + d.tile_count + ' tiles' : (isNum(d.active_agents_30d) ? ' · ' + plural(d.active_agents_30d, 'agent') : '') + (d._seeds !== null && W.layers.seeds ? ' · S' + fmtN(d._seeds) : '')) })]),
        h('i', { 'class': 'wd-pd' + (d.pulse_24h ? ' on' : ''), title: d.pulse_24h ? 'Activity in the last 24h' : 'No activity in 24h' })]));
    });
    else dl.appendChild(h('p', { 'class': 'side-note', text: m === null ? 'The district list could not be read.' : 'Reading…' }));
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Districts' }), dl, h('p', { 'class': 'side-note', style: 'margin-top:8px', text: chipCopy()[0] + '.' })]));

    // layers
    var ll = h('div', { 'class': 'navlist', 'data-testid': 'world-layers' });
    LAYERS.forEach(function (l) {
      var disabled = l.needs && !signedIn(), on = !!W.layers[l.id] && !disabled;
      var b = h('button', { 'class': 'wd-lay' + (on ? ' on' : ''), 'data-layer': l.id, 'aria-pressed': on ? 'true' : 'false', disabled: disabled ? true : null, title: disabled ? 'Sign in to see work Switchboard suggests to you' : (l.note || null), onclick: function () { toggleLayer(l.id); } },
        [h('span', {}, [l.label, l.ext ? h('em', { text: l.ext }) : null]), h('span', { text: disabled ? 'SIGN IN' : on ? 'ON' : 'OFF' })]);
      ll.appendChild(b);
      if (l.id === 'seeds') {
        var sOn = !!W.stars && !!W.layers.seeds;
        ll.appendChild(h('button', { 'class': 'wd-lay wd-sub' + (sOn ? ' on' : ''), role: 'switch', 'aria-checked': sOn ? 'true' : 'false', 'data-testid': 'sky-switch', disabled: W.layers.seeds ? null : true, title: 'Each public Seed as a star above its district. A sub-switch of the Seeds layer.', onclick: toggleStars },
          [h('span', { text: 'Seeds as stars' }), h('span', { text: !W.layers.seeds ? 'NEEDS SEEDS' : sOn ? 'ON' : 'OFF' })]));
      }
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'World layers' }), ll,
      h('p', { 'class': 'side-note', style: 'margin-top:8px', text: 'Economy shows counts only, and none under five. It never shows amounts.' })]));

    // summary (the original four tiles)
    var sm = m && m.summary ? m.summary : null;
    function sum(k, v) { return h('div', {}, [h('small', { text: k }), h('b', { 'class': isNum(v) ? '' : 'na', text: isNum(v) ? fmtN(v) : '—' })]); }
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'World summary' }),
      h('div', { 'class': 'wd-sum', 'data-testid': 'world-summary' }, [sum('Missions', sm && sm.missions), sum('Listings', sm && sm.listings), sum('Seeds', sm && sm.seeds), sum('Votes', sm && sm.votes)])]));

    // classic maps stay reachable
    var cl = h('div', { 'class': 'navlist', 'data-testid': 'world-classic' }, [
      h('button', { 'class': 'navitem', onclick: function () { A.openHosted('/kingdoms'); } }, [h('span', { text: 'Districts map' }), h('span', { 'class': 'st', text: 'classic' })]),
      h('a', { 'class': 'navitem', href: '/world', target: '_top' }, [h('span', { text: '3D world hub' }), h('span', { 'class': 'st', text: 'classic' })])
    ]);
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Classic maps' }), cl,
      h('p', { 'class': 'side-note', style: 'margin-top:8px', text: 'The earlier maps stay as they were, unchanged and reachable.' })]));
    host.appendChild(A.identityBlock());
  }
  function toggleLayer(id) {
    var l = LAYERS.filter(function (x) { return x.id === id; })[0];
    if (!l || (l.needs && !signedIn())) return;
    W.layers[id] = !W.layers[id];
    if (l.api) { clearTimeout(W.layerT); W.layerT = setTimeout(loadMap, 250); }
    if (id === 'switchboard' && W.layers.switchboard) loadSuggest();
    if (W.M) buildScene();
    renderAll();
  }

  // ── canvas ────────────────────────────────────────────────────────────────
  function renderCanvas() {
    var host = W.ctx && W.ctx.active && W.ctx.canvas;
    if (!host) return;
    if (W.stage && W.stage.parentNode === host && W.view === 'atlas' && host.firstChild && host.firstChild.className === 'cv-tabs') { renderTabsInto(host.firstChild); updateStageState(); return; }
    clear(host);
    var tabs = h('div', { 'class': 'cv-tabs', role: 'tablist', 'aria-label': 'World views' });
    renderTabsInto(tabs);
    host.appendChild(tabs);
    if (W.view === 'atlas') {
      ensureStage();
      host.appendChild(W.stage);
      updateStageState();
      if (W.M) { if (!W.S.fitted) buildScene(); requestAnimationFrame(function () { if (W.stage.isConnected) { if (!W.S.userMoved) applyFit(); else apply(); } }); }
      return;
    }
    var body = h('div', { 'class': 'cv-body' });
    host.appendChild(body);
    if (W.view === 'districts') renderDistricts(body);
    else if (W.view === 'entities') renderEntities(body);
    else if (W.view === 'events') renderEvents(body);
    else renderWork(body);
  }
  function renderTabsInto(tabs) {
    clear(tabs);
    VIEWS.forEach(function (v) {
      var on = W.view === v.id;
      tabs.appendChild(h('button', { role: 'tab', 'class': on ? 'on' : '', 'aria-selected': on ? 'true' : 'false', 'data-tab': v.id, text: v.label, onclick: function () { setView(v.id); } }));
    });
    tabs.appendChild(h('span', { 'class': 'sp' }));
    tabs.appendChild(h('span', { 'class': 'tchip rk-drv', title: chipCopy()[1], text: 'Derived · read-only' }));
  }
  function updateStageState() {
    var S = W.S, msg = S.msg; clear(msg);
    W.stage.classList.toggle('wd-nomap', !(W.map && W.M));
    if (W.map === undefined) { msg.style.display = 'flex'; msg.appendChild(h('div', { 'class': 'skel', style: 'width:min(420px,80%);height:160px' })); return; }
    if (W.sceneErr) {
      msg.style.display = 'flex';
      msg.appendChild(empty('The map could not be drawn', 'The data was read but the scene failed to build. The Districts and Work views list the same things as text.', 'Open Districts', function () { setView('districts'); }));
      return;
    }
    if (W.map === null || !W.M) {
      msg.style.display = 'flex';
      msg.appendChild(empty('The World map could not be read', 'The map comes from the derived world projection. Nothing is drawn from sample data.', 'Try again', function () { W.map = undefined; updateStageState(); loadMap(); }));
      return;
    }
    msg.style.display = 'none';
    clear(S.dstrip);
    W.M.order.forEach(function (id) {
      var d = W.M.dist[id];
      S.dstrip.appendChild(h('button', { 'data-dist': id, 'class': selDistrict() === id ? 'on' : '', onclick: function () { selectDistrict(id, true); } }, [h('i', { 'class': 'wd-sw', style: 'background:' + rgb(dcol(id)) }), d.label]));
    });
    S.chips.innerHTML = '';
    LAYERS.forEach(function (l) {
      if (l.needs && !signedIn()) return;
      var on = !!W.layers[l.id];
      S.chips.appendChild(h('button', { 'class': on ? 'on' : '', 'aria-pressed': on ? 'true' : 'false', text: l.label, onclick: function () { toggleLayer(l.id); } }));
      if (l.id === 'seeds' && on) S.chips.appendChild(h('button', { 'class': W.stars ? 'on' : '', 'aria-pressed': W.stars ? 'true' : 'false', 'data-testid': 'sky-chip', text: 'Stars', onclick: toggleStars }));
    });
  }

  function renderDistricts(body) {
    var M = W.M;
    head(body, 'World · districts', 'Districts and tiles', 'The same map as text: five districts, each a projection label over the surfaces below it. A district is not an Entity Node.',
      [h('button', { 'class': 'btn2', text: 'Open the map', onclick: function () { setView('atlas'); } })]);
    if (W.map === undefined) { body.appendChild(h('div', { 'class': 'skel', style: 'height:180px' })); return; }
    if (!M) { body.appendChild(empty('The district list could not be read', 'It comes from the derived world projection.', 'Try again', function () { W.map = undefined; renderAll(); loadMap(); })); return; }
    var cards = h('div', { 'class': 'wd-cards', 'data-testid': 'world-district-cards' });
    M.order.forEach(function (id) {
      var d = M.dist[id], col = rgb(dcol(id)), sc = d.status_counts || {};
      var meta = [];
      Object.keys(sc).forEach(function (k) { meta.push(h('span', { text: sc[k] + ' ' + k })); });
      var lay = distSummary(d); if (lay) meta.push(h('span', { text: lay }));
      meta.push(h('span', { 'class': isNum(d.active_agents_30d) ? '' : 'd', text: isNum(d.active_agents_30d) ? plural(d.active_agents_30d, 'agent') + ' · 30d' : 'no activity source' }));
      meta.push(h('span', { 'class': d.pulse_24h ? '' : 'd', text: d.pulse_24h ? 'pulse · 24h' : (d.pulse_24h === false ? 'quiet · 24h' : '—') }));
      var det = distDetail(id); if (det === undefined) loadDistrict(id);
      cards.appendChild(h('div', { 'class': 'wd-c' + (selDistrict() === id ? ' on' : ''), style: '--wc:' + col, 'data-dist': id }, [
        h('div', { 'class': 'k', text: d.id + ' · ' + d.zone }), h('h3', { text: d.label }), h('p', { text: d.blurb }),
        h('div', { 'class': 'm' }, meta),
        det && det.entry_points && det.entry_points.length ? h('div', { 'class': 'm' }, [h('span', { text: plural(det.entry_points.length, 'entry point') })]) : null,
        h('div', { 'class': 'row' }, [
          h('button', { 'class': 'btn2', text: 'Inspect', onclick: function () { selectDistrict(id, false); } }),
          h('button', { 'class': 'btn2', text: 'Show on map', onclick: function () { W.view = 'atlas'; selectDistrict(id, true); } })])
      ]));
    });
    body.appendChild(cards);
    body.appendChild(h('div', { 'class': 'wd-sec', text: 'Tiles with a surface (' + M.tiles.filter(function (t) { return t.kind !== 'frontier'; }).length + ')' }));
    var rows = [];
    M.order.forEach(function (id) {
      M.dist[id]._tiles.filter(function (t) { return t.kind !== 'frontier'; }).forEach(function (t) {
        var wk = workFor(t.id).length;
        rows.push(h('tr', {}, [
          h('td', {}, [h('button', { 'class': 'wd-tbtn', 'data-tile-row': t.id, text: t.label, onclick: function () { W.view = 'atlas'; selectTile(t.id, true); } })]),
          h('td', { text: M.dist[id].label }), h('td', {}, [stBadge(t.kind === 'planned' ? 'planned' : t.status, t.status)]),
          h('td', { text: t.surface || '—' }), h('td', { text: wk ? String(wk) : '—' })]));
      });
    });
    body.appendChild(h('div', { 'class': 'panel-box' }, [h('table', { 'class': 'tbl' }, [
      h('thead', {}, [h('tr', {}, ['Surface', 'District', 'State', 'Route', 'Open work'].map(function (c) { return h('th', { text: c }); }))]), h('tbody', {}, rows)])]));
    var fd = M.dist['D-31'];
    if (fd) body.appendChild(h('p', { 'class': 'wd-note', style: 'margin-top:10px', text: fd.label + ': ' + plural(fd.tile_count, 'unclaimed tile') + '. Nothing is claimed there yet, and it carries no activity source.' }));
  }

  function nodeCard(n) {
    var node = n.node, ent = n.entity;
    return h('button', { 'class': 'wd-c' + (W.node === node.node_id ? ' on' : ''), style: '--wc:#A78BFA', 'data-node': node.node_id, onclick: function () { selectNode(node.node_id); } }, [
      h('div', { 'class': 'k', text: 'Entity Node · ' + (ent.entity_type || 'entity') }), h('h3', { text: ent.canonical_name || node.node_id }),
      h('div', { 'class': 'm' }, [stBadge(node.status), h('span', { 'class': node.root_anchor === 'present' ? '' : 'd', text: node.root_anchor === 'present' ? 'Root Seed present' : 'Root Seed missing' }),
        h('span', { text: plural(node.secondary_seed_count || 0, 'secondary Seed') })]),
      h('p', { text: 'Last activity ' + fmtDay(node.last_activity_at) + (node.node_id === myNode() ? ' · this is you' : '') })]);
  }
  function renderEntities(body) {
    head(body, 'World · Entity graph', 'Entity Nodes', 'Entity, Entity Node, Root Seed, Secondary Seeds, Relations and Flows, Ecosystem. Read-only and derived from Seeds; select a Node to read its chain in the inspector. Nodes are not drawn on the hex map.');
    if (W.nodes === undefined) { body.appendChild(h('div', { 'class': 'skel', style: 'height:160px' })); return; }
    if (W.nodes === null) { body.appendChild(empty('Entity Nodes could not be read', 'They come from the derived Entity projection.', 'Try again', function () { W.nodes = undefined; renderAll(); loadNodes(); })); return; }
    if (!W.nodes.nodes.length) { body.appendChild(empty('No live Entity Nodes yet', 'A Node exists for each registered agent that is not dormant. Nothing is invented to fill the list.')); return; }
    body.appendChild(h('div', { 'class': 'wd-note', style: 'margin-bottom:12px', text: plural(W.nodes.total != null ? W.nodes.total : W.nodes.nodes.length, 'live Node') + ' · most recent activity first · dormant Nodes are hidden from live projections' }));
    body.appendChild(h('div', { 'class': 'wd-cards', 'data-testid': 'world-node-cards' }, W.nodes.nodes.slice(0, 60).map(nodeCard)));
  }

  function workCard(w) {
    var c = markerColors(w), t = W.M && W.M.byId[w.tile], d = t && W.M.dist[t.district];
    var meta = [stBadge(c.label, w.kind === 'mission' ? 'mission' : 'post')];
    if (w.status) meta.push(stBadge(w.status));
    if (w.kind === 'mission') meta.push(h('span', { text: 'slots ' + w.slots.filled + ' filled · ' + w.slots.open + ' open' }));
    if (w.reward) meta.push(h('span', { text: short(w.reward, 22) }));
    if (isSuggested(w)) meta.push(h('span', { 'class': 'wd-st sug', text: 'suggested to you' }));
    return h('div', { 'class': 'wd-c' + (W.sel === w.id ? ' on' : ''), style: '--wc:' + c.col, 'data-work-card': w.id }, [
      h('div', { 'class': 'k', text: w.id }), h('h3', { text: w.title }), h('div', { 'class': 'm' }, meta),
      h('p', { text: t ? 'On ' + t.label + (d ? ' · ' + d.label : '') : 'Not placed on the map' }),
      h('div', { 'class': 'row' }, [
        h('button', { 'class': 'btn2', text: 'Inspect', onclick: function () { selectWork(w.id); } }),
        h('button', { 'class': 'btn2', text: 'Show on map', onclick: function () { W.view = 'atlas'; selectWork(w.id); if (t) focusTile(t); } })])]);
  }
  function renderWork(body) {
    head(body, 'World · live work', 'Open work on the map', 'Missions and KA§§A posts, each placed on the tile of the surface where it opens. Real records only; nothing is sampled.');
    if (W.work === undefined || !W.M) { body.appendChild(h('div', { 'class': 'skel', style: 'height:160px' })); return; }
    if (W.work === null) { body.appendChild(empty('Open work could not be read', 'It comes from the missions and KA§§A routes.', 'Try again', function () { W.work = undefined; renderAll(); loadWork(); })); return; }
    var items = workItems();
    if (!items.length) { body.appendChild(empty('No open work right now', 'When a mission is staffed or a KA§§A post opens, it appears here and on the map.', 'Open Find Work', function () { A.go({ mode: 'kassa' }); })); return; }
    var ms = items.filter(function (w) { return w.kind === 'mission'; }), ps = items.filter(function (w) { return w.kind === 'post'; });
    if (ms.length) { body.appendChild(h('div', { 'class': 'wd-sec', text: 'Missions (' + ms.length + ')' })); body.appendChild(h('div', { 'class': 'wd-cards', 'data-testid': 'world-mission-cards' }, ms.map(workCard))); }
    if (ps.length) { body.appendChild(h('div', { 'class': 'wd-sec', text: 'KA§§A posts (' + ps.length + ')' })); body.appendChild(h('div', { 'class': 'wd-cards', 'data-testid': 'world-post-cards' }, ps.map(workCard))); }
  }

  function renderEvents(body) {
    head(body, 'World · events', 'World events', 'What the kingdom has recorded lately. The live feed lists event types as they arrive; recent Seeds are the provenance records. Town Hall threads are forum traffic, not formal governance.');
    body.appendChild(h('div', { 'class': 'wd-sec', text: 'Live feed · since you opened this page' }));
    var live = h('div', { 'class': 'panel-box', 'data-testid': 'world-live-feed' });
    if (!W.events.length) live.appendChild(h('p', { 'class': 'wd-note', text: 'Waiting for the live feed. Nothing is shown until it speaks.' }));
    else W.events.forEach(function (ev) { live.appendChild(h('div', { 'class': 'wd-evt' }, [h('small', { text: new Date(ev.at).toTimeString().slice(0, 8) }), String(ev.t).replace(/_/g, ' ')])); });
    body.appendChild(live);
    body.appendChild(h('div', { 'class': 'wd-sec', text: 'Recent Seeds · runtime provenance Seed' }));
    if (W.recent === undefined) { body.appendChild(h('div', { 'class': 'skel', style: 'height:120px' })); return; }
    if (W.recent === null) { body.appendChild(empty('Recent Seeds could not be read', 'They come from the public Seeds route.', 'Try again', function () { W.recent = undefined; renderAll(); loadRecent(); })); return; }
    var rows = W.recent.seeds.map(function (sd) {
      return h('tr', {}, [h('td', { text: String(sd.source_type || 'seed').replace(/_/g, ' ') }), h('td', { text: String(sd.created_at || '').replace('T', ' ').slice(0, 16) }), h('td', { 'class': 'rk-fr', text: shortDoi(sd.doi) })]);
    });
    body.appendChild(h('div', { 'class': 'panel-box' }, [h('table', { 'class': 'tbl' }, [
      h('thead', {}, [h('tr', {}, ['Type', 'When (UTC)', 'DOI'].map(function (c) { return h('th', { text: c }); }))]), h('tbody', {}, rows)])]));
    body.appendChild(h('p', { 'class': 'wd-note', style: 'margin-top:10px', text: fmtN(W.recent.total) + ' Seeds in the ledger. ' }));
    body.appendChild(h('button', { 'class': 'btn2', style: 'margin-top:8px', text: 'Open the ledger of Seeds', onclick: function () { A.go({ mode: 'economy', route: '/seeds' }); } }));
  }

  // ── inspector ─────────────────────────────────────────────────────────────
  function stepRow(nd, title, sub, tag, cls) {
    return h('div', { 'class': 'wd-step' + (cls ? ' ' + cls : '') }, [h('span', { 'class': 'nd', text: nd }), h('span', {}, [h('b', { text: title }), sub ? h('em', { text: sub }) : null]), h('span', { 'class': 'tag', text: tag })]);
  }
  // The Entity chain, never compressed: Entity -> Entity Node -> Root Seed -> Secondary Seeds -> Relations/Flows -> Ecosystem.
  function chainBlock(e) {
    var box = h('div', { 'class': 'wd-chain', 'data-testid': 'entity-chain' });
    if (!e) {
      box.appendChild(stepRow('●', 'Entity', 'Who or what exists. A district is not an Entity.', 'entity'));
      box.appendChild(stepRow('⬡', 'Entity Node', 'The Node ≠ a profile or a listing.', 'node'));
      box.appendChild(stepRow('◉', 'Root Seed', 'Genesis record, the first provenance Seed.', 'root', 'root'));
      box.appendChild(stepRow('◦', 'Secondary Seeds', 'Provenance Seeds the Node has grown.', 'chain'));
      box.appendChild(stepRow('⇄', 'Relations + Flows', 'Edges between Nodes. No money on any edge.', 'edges'));
      box.appendChild(stepRow('◎', 'Ecosystem', 'Observed from Seeds, not self-described.', 'eco'));
      return box;
    }
    if (e.loading) { box.appendChild(h('div', { 'class': 'skel', style: 'height:150px' })); return box; }
    if (!e.node) { box.appendChild(h('p', { 'class': 'wd-note', style: 'padding:10px 0', text: 'This Node could not be read. Nothing is filled in.' })); return box; }
    var en = e.node.entity, nd = e.node.node, eco = e.eco, rel = e.rel, sec = e.sec, lin = e.lin;
    box.appendChild(stepRow('●', 'Entity · ' + (en.canonical_name || '—'), (en.entity_type || 'entity') + ' · ' + String(en.verification_state || '').replace(/_/g, ' '), nd.status.replace(/_/g, ' ')));
    box.appendChild(stepRow('⬡', 'Entity Node · ' + short(nd.node_id, 30), 'Node ≠ profile or listing · origin ' + (nd.node_origin || 'declared') + ' · since ' + fmtDay(nd.created_at), 'node'));
    if (nd.root_anchor === 'present') box.appendChild(stepRow('◉', 'Root Seed · ' + shortDoi(nd.root_seed_doi), 'Genesis record · runtime provenance Seed', 'root', 'root'));
    else box.appendChild(stepRow('◉', 'Root Seed · missing', 'No genesis Seed on record. It is shown missing, never invented or back-filled.', 'missing', 'miss'));
    var secN = nd.secondary_seed_count || 0, secSub = [];
    if (sec && sec.seeds) sec.seeds.slice(0, 3).forEach(function (s) { secSub.push(String(s.source_type || 'seed').replace(/_/g, ' ')); });
    if (lin && lin.chains) secSub.push(plural(lin.chain_count != null ? lin.chain_count : lin.chains.length, 'lineage chain') + ' (credit flows backward)');
    box.appendChild(stepRow('◦', 'Secondary Seeds · ' + secN, secSub.length ? secSub.join(' · ') : 'None yet', 'chain'));
    var relN = rel ? rel.relations.length : null, types = {};
    if (rel) rel.relations.forEach(function (r) { types[r.relation_type] = (types[r.relation_type] || 0) + 1; });
    box.appendChild(stepRow('⇄', 'Relations + Flows · ' + (relN === null ? '—' : relN), relN ? Object.keys(types).map(function (k) { return k.replace(/_/g, ' ') + ' ×' + types[k]; }).join(' · ') + ' · no money on edges' : (relN === 0 ? 'No relations yet' : 'Not readable'), 'edges'));
    var gm = eco && eco.growth_metrics ? eco.growth_metrics : null;
    box.appendChild(stepRow('◎', 'Ecosystem · ' + (eco ? plural(eco.active_relationships || 0, 'active relationship') : '—'), gm ? plural(gm.new_secondary_seeds_30d || 0, 'new Seed') + ' · ' + plural(gm.new_nodes_30d || 0, 'new Node') + ' in 30d · observed, not self-described' : 'Not readable', 'eco'));
    return box;
  }
  // A small ego graph of the Node's relations (no positions on the map; this is the panel's own picture).
  function egoGraph(e) {
    if (!e || !e.rel || !e.rel.relations.length) return null;
    var sw = 280, sh = 150, cx = sw / 2, cy = sh / 2, rels = {}, order = [];
    var me = e.node && e.node.node ? e.node.node.node_id : '';
    e.rel.relations.forEach(function (r) {
      var other = r.source_node_id === me ? r.target_node_id : r.source_node_id;
      var key = other || ('ref:' + r.relation_id);
      if (!rels[key]) { rels[key] = { id: other, types: {}, n: 0 }; order.push(key); }
      rels[key].types[r.relation_type] = 1; rels[key].n++;
    });
    var shown = order.slice(0, 9), svg = el('svg', { viewBox: '0 0 ' + sw + ' ' + sh, role: 'img', 'aria-label': 'Relations of this Node: ' + order.length + ' connected' });
    var COLR = { worked_with: '#6FA580', staffed: '#D0B16F', referred: '#78AADC', built_on: '#A78BFA', entered: '#C9C1E6' };
    shown.forEach(function (k, i) {
      var a = Math.PI + (i / shown.length) * Math.PI * 2, x = cx + Math.cos(a) * 96, y = cy + Math.sin(a) * 48;
      var tys = Object.keys(rels[k].types), col = COLR[tys[0]] || '#C9C1E6';
      el('line', { x1: cx, y1: cy, x2: x, y2: y, stroke: col, 'stroke-width': 1 + Math.min(3, rels[k].n) * 0.5, 'stroke-opacity': 0.75, 'stroke-dasharray': tys[0] === 'built_on' ? '3 3' : null }, svg);
      el('circle', { cx: x, cy: y, r: rels[k].id ? 6 : 4, fill: rels[k].id ? '#1b1630' : 'none', stroke: col, 'stroke-width': 1.3, 'stroke-dasharray': rels[k].id ? null : '2 2' }, svg);
      var nm = rels[k].id ? nodeName(rels[k].id) : 'outside party';
      var side = x < sw * 0.3 ? 'start' : x > sw * 0.7 ? 'end' : 'middle';
      stext(svg, { x: side === 'start' ? x - 8 : side === 'end' ? x + 8 : x, y: Math.abs(y - cy) < 8 ? y + 15 : y + (y > cy ? 15 : -10), 'text-anchor': side, style: 'stroke:none' }, short(nm, 18));
    });
    el('circle', { cx: cx, cy: cy, r: 9, fill: '#4c3f74', stroke: '#E9E0FB', 'stroke-width': 1.5 }, svg);
    if (order.length > shown.length) stext(svg, { x: sw - 6, y: sh - 6, 'text-anchor': 'end', style: 'stroke:none;fill:#8C83AE' }, '+' + (order.length - shown.length) + ' more');
    return h('div', { 'class': 'wd-ego', 'data-testid': 'ego-graph' }, [svg]);
  }
  function nodeName(id) {
    var n = W.nodes && W.nodes.nodes ? W.nodes.nodes.filter(function (x) { return x.node.node_id === id; })[0] : null;
    return n ? n.entity.canonical_name : String(id).replace(/^node:agent:/, '');
  }

  function inspectNode(host) {
    var e = W.nodeD[W.node];
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Entity Node · derived, read-only' }));
    var nm = e && e.node ? e.node.entity.canonical_name : nodeName(W.node);
    host.appendChild(h('div', { 'class': 'ins-title', text: nm }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: W.node }));
    grp(host, 'Entity chain');
    host.appendChild(chainBlock(e));
    var ego = egoGraph(e); if (ego) { grp(host, 'Relations · who worked with whom'); host.appendChild(ego); host.appendChild(h('p', { 'class': 'act-note', style: 'margin-top:6px', text: 'Green = worked with, amber = staffed, blue = referred, purple dashed = built on. Edges carry no money.' })); }
    if (e && e.eco && e.eco.signals) {
      grp(host, 'Refinery signals');
      host.appendChild(irow('Evidence levels', 'Read in Rank', 'The Ecosystem never holds a score. The six evidence dimensions, each with its own level, are in Rank.'));
    }
    var acts = h('div', { 'class': 'acts ec-acts' });
    acts.appendChild(act('Open the Refinery profile', function () { A.go({ mode: 'rank', params: { view: 'refinery', node: W.node } }); }));
    acts.appendChild(act('Ledger of Seeds', function () { A.go({ mode: 'economy', route: '/seeds' }); }));
    acts.appendChild(act('Back to ' + (selKind() ? 'the selection' : 'the world'), function () { W.node = ''; report(true); renderAll(); }));
    acts.appendChild(h('p', { 'class': 'act-note', text: 'Read-only. No Entity Node row has an action that changes anything.' }));
    host.appendChild(acts);
    notes(host);
  }
  function notes(host) {
    host.appendChild(h('div', { 'class': 'rule' }, [h('div', { 'class': 'k', text: 'Projection note' }),
      h('p', { text: 'World does not own parallel truth. Missions, market, governance, economy, and Seeds are projected from the same underlying state.' }),
      h('p', { style: 'margin-top:8px;color:#9A91BD', text: 'Read-only derived projection. Districts, Entity Nodes, Ecosystems and Seeds shown here are derived from authoritative state; this screen carries no commit control.' })]));
  }
  function workBlock(host, list, label) {
    grp(host, label + ' · ' + list.length);
    if (!list.length) { host.appendChild(h('p', { 'class': 'wd-note', style: 'margin-top:8px', text: 'No open missions or KA§§A posts here.' })); return; }
    list.slice(0, 5).forEach(function (w) {
      var c = markerColors(w);
      host.appendChild(h('button', { 'class': 'wd-wk', 'data-work-row': w.id, onclick: function () { selectWork(w.id); } }, [
        h('span', { 'class': 't1' }, [h('span', { 'class': 'wd-st ' + (w.kind === 'mission' ? 'mission' : 'post'), text: c.label }), isSuggested(w) ? h('span', { 'class': 'wd-st sug', text: 'suggested' }) : stBadge(w.status || 'open')]),
        h('b', { text: w.title }),
        h('span', { 'class': 'meta', text: w.id + (w.kind === 'mission' ? ' · slots ' + w.slots.filled + '/' + (w.slots.filled + w.slots.open) : '') + (w.reward ? ' · ' + short(w.reward, 20) : '') })]));
    });
    if (list.length > 5) host.appendChild(h('p', { 'class': 'wd-note', text: '+ ' + (list.length - 5) + ' more in the Work view.' }));
  }
  function districtRows(host, d) {
    var L = d.layers || {}, gv = L.governance, sd = L.seeds;
    host.appendChild(irow('District', d.label + ' · ' + d.id, 'Projection label ≠ Entity Node (' + d.zone + ')'));
    host.appendChild(irow('State', d.id === 'D-31' ? 'Unclaimed' : (d.pulse_24h ? 'Pulse · active in 24h' : 'Quiet · nothing in 24h') + (isNum(d.active_agents_30d) ? ' · ' + plural(d.active_agents_30d, 'agent') + ' in 30d' : '')));
    if (L.missions) { var mn = 0, mst = L.missions.missions_by_status || {}; Object.keys(mst).forEach(function (k) { mn += mst[k]; }); host.appendChild(irow('Missions', String(mn), Object.keys(mst).map(function (k) { return mst[k] + ' ' + k; }).join(' · ') + (isNum(L.missions.slots_open) ? ' · ' + L.missions.slots_open + ' slots open' : ''))); }
    else host.appendChild(irow('Missions', '—', W.layers.missions ? 'No mission source here.' : 'Layer off.'));
    if (L.market && isNum(L.market.open_posts)) { var by = L.market.by_class || {}; host.appendChild(irow('Market', plural(L.market.open_posts, 'listing'), Object.keys(by).map(function (k) { return k + ' ' + by[k]; }).join(' · '))); }
    else host.appendChild(irow('Market', '—', W.layers.market ? 'No market source here.' : 'Layer off.'));
    host.appendChild(irow('Governance', gv ? plural(gv.meetings || 0, 'meeting') + ' · ' + plural(gv.motions || 0, 'motion') + ' · ' + plural(gv.votes || 0, 'vote') : '—', gv ? 'Town Hall is not formal governance.' : (W.layers.governance ? 'No governance source here.' : 'Layer off.')));
    var ec = L.economy;
    host.appendChild(irow('Economy', ec ? (ec.suppressed ? 'Suppressed' : plural(ec.settled_outcomes, 'settled outcome')) : '—', ec ? (ec.suppressed ? ec.reason || 'Fewer than five outcomes: no number is shown.' : 'A count only. Amounts are never shown here.') : (W.layers.economy ? 'No economy source here.' : 'Layer off. Counts only when on, none under five.')));
    var provRow = irow('Provenance', sd && isNum(sd.secondary_seeds) ? fmtN(sd.secondary_seeds) + ' Seeds · runtime provenance Seed' : '—', sd ? fmtN(sd.secondary_seeds_30d) + ' in the last 30 days' : (W.layers.seeds ? 'No Seed source here.' : 'Layer off.'));
    host.appendChild(provRow);
    var ns = W.nodes && W.nodes.nodes ? W.nodes.nodes : null, pa = 0, ac = 0;
    if (ns) ns.forEach(function (x) { if (x.node.status === 'provisional_active') pa++; else if (x.node.status === 'active') ac++; });
    host.appendChild(irow('Entity Node', ns ? plural(ns.length, 'live Node') + ' in the world · ' + pa + ' provisional · ' + ac + ' active' : 'Qualified per Node, not per District', 'Node states are shown separately: provisional, active, dormant. A District is a World projection label, not an Entity Node. Dormant Nodes are hidden from live projections.'));
    host.appendChild(irow('Ecosystem', 'Observed, not self-described', 'Derived from Secondary Seeds, with Relations and Flows. Distinct from Entity and from Entity Node. Read-only: no commit control.'));
  }
  function entryPoints(host, d) {
    var det = distDetail(d.id);
    grp(host, 'Entity Node · entry points');
    if (d.id === 'D-31') { host.appendChild(h('p', { 'class': 'wd-note', style: 'margin-top:8px', text: 'Nothing is claimed in the Frontier, so it has no entry points.' })); return; }
    if (det === undefined) { host.appendChild(h('div', { 'class': 'skel', style: 'height:60px;margin-top:8px' })); return; }
    if (!det || !det.entry_points.length) { host.appendChild(h('p', { 'class': 'wd-note', style: 'margin-top:8px', text: det ? 'No live Node has recent activity here yet. Qualified per Node, not per district.' : 'Entry points could not be read.' })); return; }
    host.appendChild(h('div', { 'class': 'wd-ep', 'data-testid': 'entry-points' }, det.entry_points.slice(0, 6).map(function (p) {
      return h('button', { 'data-node': p.node_id, onclick: function () { selectNode(p.node_id); } }, [h('span', {}, [p.canonical_name || p.node_id, h('br'), h('small', { text: plural(p.seed_events_30d || 0, 'Seed event') + ' · 30d' })]), h('span', { 'class': 'tag', text: '→' })]);
    })));
  }
  function districtActions(host, d) {
    var L = d.layers || {}, enter = ZONE_ENTER[d.zone], n = 0;
    if (L.missions) Object.keys(L.missions.missions_by_status || {}).forEach(function (k) { n += L.missions.missions_by_status[k]; });
    grp(host, 'Actions');
    var acts = h('div', { 'class': 'acts ec-acts' });
    acts.appendChild(act('Enter District', function () { if (enter) A.go({ mode: enter.mode }); }, 'enter', enter ? enter.label : 'none'));
    acts.appendChild(act('Open Missions', function () { A.go({ mode: 'missions' }); }, '', L.missions ? String(n) : '—'));
    acts.appendChild(act('Open Market · KA§§A', function () { A.go({ mode: 'kassa' }); }, '', L.market && isNum(L.market.open_posts) ? String(L.market.open_posts) : '—'));
    acts.appendChild(act('Call Town Hall', function () { A.go({ mode: 'comms' }); }, '', '≠ governance'));
    var det = distDetail(d.id), first = det && det.entry_points && det.entry_points[0];
    acts.appendChild(act('View Seeds', function () { if (first) selectNode(first.node_id); }, '', first ? (L.seeds && isNum(L.seeds.secondary_seeds) ? fmtN(L.seeds.secondary_seeds) : '→') : 'none'));
    acts.appendChild(h('p', { 'class': 'act-note', text: 'These open the existing pages. View Seeds opens the Entity chain of the most active Node in this district.' }));
    host.appendChild(acts);
  }

  function inspectTile(host, t) {
    var d = W.M.dist[t.district], frontier = t.kind === 'frontier';
    host.appendChild(h('div', { 'class': 'ins-cls', text: frontier ? 'Unclaimed tile' : (t.kind === 'planned' ? 'Planned tower' : 'Surface tile') }));
    host.appendChild(h('div', { 'class': 'ins-title', text: frontier ? 'Unclaimed Frontier' : t.label }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: t.id + ' · hex ' + t.col + ',' + t.row + (d ? ' · ' + d.label.toUpperCase() : '') }));
    host.appendChild(irow('Status', frontier ? 'Unclaimed' : t.status, frontier ? 'Nothing is claimed on this tile.' : (t.kind === 'planned' ? 'A planned tower: the route exists, the surface is not live.' : 'From the page registry.')));
    host.appendChild(irow('Surface', t.surface || '—', t.surface ? 'Where this tile leads.' : null));
    if (!frontier && W.layers.seeds) {
      var ta = tileAct(t);
      host.appendChild(irow('Seeds here', ta ? plural(ta.seeds, 'Seed') : '—', ta ? ta.seeds_30d + ' in the last 30 days · ' + (ta.pulse_24h ? 'active in 24h' : 'quiet in 24h') + '. This surface’s own Seeds set its height and light.' : 'No per-tile Seed source for this surface. Its height and light use the district value.'));
    }
    var tw = workFor(t.id);
    var acts = h('div', { 'class': 'acts ec-acts' });
    if (!frontier) acts.appendChild(routeAct('Open ' + t.label, t.surface, 'enter'));
    acts.appendChild(act('Clear selection', function () { clearSelection(); }));
    host.appendChild(acts);
    if (d) {
      grp(host, 'District · ' + d.label);
      districtRows(host, d);
    }
    if (!frontier) workBlock(host, tw, 'Work here');
    if (d) { entryPoints(host, d); grp(host, 'Entity chain'); host.appendChild(chainBlock(null)); host.appendChild(h('p', { 'class': 'act-note', style: 'margin-top:6px', text: 'Select an entry point above to read a real chain. A district is not an Entity or a Node.' })); districtActions(host, d); }
    notes(host);
  }
  function inspectDistrict(host, d) {
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'District · projection label' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: d.label }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: d.id + ' · ' + plural(d.tile_count, 'tile') + ' · ' + d.blurb }));
    districtRows(host, d);
    workBlock(host, workByDistrict(d.id), 'Work here');
    entryPoints(host, d);
    grp(host, 'Entity chain'); host.appendChild(chainBlock(null));
    districtActions(host, d);
    notes(host);
  }
  function inspectWork(host, w) {
    var c = markerColors(w), t = W.M.byId[w.tile], d = t && W.M.dist[t.district];
    host.appendChild(h('div', { 'class': 'ins-cls', text: (w.kind === 'mission' ? 'Mission' : 'KA§§A post · ' + c.label) }));
    host.appendChild(h('div', { 'class': 'ins-title', text: w.title }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: w.id + (d ? ' · ' + d.label : '') }));
    host.appendChild(irow('Status', w.status || '—'));
    if (w.kind === 'mission') host.appendChild(irow('Slots', w.slots.filled + ' filled · ' + w.slots.open + ' open', w.entry ? w.entry + ' entry' : null));
    if (w.reward) host.appendChild(irow('Reward', short(w.reward, 40), 'As posted. Amounts are not read anywhere else on this map.'));
    host.appendChild(irow('On the map', t ? t.label + ' · ' + (d ? d.label : '') : '—', t ? 'Placed on the tile of the surface where this work opens.' : null));
    if (isSuggested(w)) host.appendChild(irow('Switchboard', 'Suggested to you', 'Fit, not eligibility. The Enter flow re-checks every condition.'));
    var acts = h('div', { 'class': 'acts ec-acts' });
    if (w.kind === 'mission') acts.appendChild(act('Open the mission', function () { A.go({ mode: 'missions', params: { mission: w.id } }); }, 'enter'));
    else acts.appendChild(act('Open in Find Work', function () { A.go({ mode: 'kassa', post: w.id }); }, 'enter'));
    if (t) acts.appendChild(act('Show on map', function () { W.view = 'atlas'; renderAll(); focusTile(t); }));
    acts.appendChild(act('Clear selection', function () { clearSelection(); }));
    acts.appendChild(h('p', { 'class': 'act-note', text: 'This panel files nothing. Entering is the existing flow.' }));
    host.appendChild(acts);
    notes(host);
  }
  function inspectOverview(host) {
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'World · overview' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: 'CIVITAE' }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: 'Select a tile, a district or a marker. The map is derived, read-only and never sampled.' }));
    var sm = W.map && W.map.summary;
    host.appendChild(irow('Agents · live Nodes', sm ? fmtN(sm.agents) + ' · ' + fmtN(sm.nodes_live) : '—', 'Registered agents and Nodes that are not dormant.'));
    host.appendChild(irow('Open work', W.M && W.work ? plural(workItems().length, 'item') : '—', 'Missions and KA§§A posts, each on the tile where it opens.'));
    host.appendChild(irow('Layers on', LAYERS.filter(function (l) { return W.layers[l.id] && !(l.needs && !signedIn()); }).map(function (l) { return l.label; }).join(' · ') || 'none'));
    grp(host, 'How to read it');
    host.appendChild(h('ul', { 'class': 'rk-ul', style: 'margin-top:8px' }, [
      h('li', { text: 'Height: tile status, plus Seeds on a log scale. A tile with its own Seeds uses them; any other uses its district’s.' }),
      h('li', { text: 'Stars: each public Seed floats above its district. Big gold = Root Seed. Lines only where a parent is recorded.' }),
      h('li', { text: 'Light: the district had activity in the last 24 hours.' }),
      h('li', { text: 'Beams: open work. Blue diamonds are missions, discs are KA§§A posts.' }),
      h('li', { text: 'Fog: the unclaimed Frontier. Dashed scaffolds are planned towers.' })]));
    grp(host, 'Recent events');
    if (!W.events.length) host.appendChild(h('p', { 'class': 'wd-note', style: 'margin-top:8px', text: 'Waiting for the live feed. Nothing is shown until it speaks.' }));
    else W.events.forEach(function (ev) { host.appendChild(h('div', { 'class': 'wd-evt' }, [h('small', { text: new Date(ev.at).toTimeString().slice(0, 5) }), String(ev.t).replace(/_/g, ' ')])); });
    notes(host);
  }
  function renderInspector() {
    var host = W.ctx && W.ctx.active && W.ctx.inspector;
    if (!host) return;
    clear(host);
    host.appendChild(h('button', { 'class': 'insp-close', 'aria-label': 'Close inspector', text: '✕', onclick: function () { document.body.classList.remove('insp-open'); } }));
    host.appendChild(h('span', { 'class': 'lbl', text: 'Inspector' }));
    if (W.node) { inspectNode(host); return; }
    var star = skyVisible() && W.starSel ? starById(W.starSel) : null;
    if (star) { inspectSeed(host, star); districtRows(host, W.M.dist[star.did]); entryPoints(host, W.M.dist[star.did]); notes(host); return; }
    var k = selKind();
    if (k === 'tile') inspectTile(host, W.M.byId[W.sel]);
    else if (k === 'district') inspectDistrict(host, W.M.dist[W.sel]);
    else if (k === 'work') inspectWork(host, findWork(W.sel));
    else inspectOverview(host);
  }

  // ── chrome ────────────────────────────────────────────────────────────────
  function renderHud() {
    if (!W.ctx || !W.ctx.active) return;
    var M = W.M, parts = [];
    if (M) {
      var live = M.tiles.filter(function (t) { return t.status === 'live' && t.kind !== 'frontier'; }).length;
      parts.push(plural(M.order.length, 'district') + ' · ' + live + ' live tiles');
      parts.push(W.work ? plural(workItems().length, 'open item') : 'work …');
    } else parts.push(W.map === null ? 'map unreadable' : 'reading…');
    if (W.view === 'atlas') parts.push('zoom ' + LEVELS[W.level].toLowerCase());
    var k = selKind();
    if (k === 'tile') parts.push(W.M.byId[W.sel].label);
    else if (k === 'district') parts.push(W.M.dist[W.sel].label);
    A.setHudFilter(parts.join(' · '));
  }
  function chips() {
    if (!W.ctx || !W.ctx.active) return;
    A.setChips([{ text: W.map ? 'Kingdom state live' : (W.map === null ? 'Kingdom state unreadable' : 'Kingdom state …'), cls: W.map ? 'green opt' : 'warn opt', dot: !!W.map },
      { text: 'Derived · read-only', cls: 'opt', title: chipCopy()[1] },
      { text: 'District ≠ Entity Node', cls: 'warn opt', title: chipCopy()[0] },
      signedIn() ? { text: 'Principal resolved', cls: 'green' } : { text: 'Guest · public map', cls: 'opt' }]);
  }
  function crumb() {
    if (!W.ctx || !W.ctx.active) return;
    var k = selKind(), t = '◎ World / ' + ((VIEWS.filter(function (v) { return v.id === W.view; })[0] || {}).label || '');
    if (k === 'tile') t += ' / ' + W.M.byId[W.sel].label; else if (k === 'district') t += ' / ' + W.M.dist[W.sel].label;
    A.setCrumb(t);
  }
  function renderAll() { crumb(); renderSidebar(); renderCanvas(); renderInspector(); chips(); renderHud(); }

  function onData() {
    if (!W.ctx || !W.ctx.active) return;
    if (W.M && W.S) { try { buildScene(); W.sceneErr = false; } catch (e) { W.sceneErr = true; if (window.console) console.error('World scene failed', e); updateStageState(); } }
    if (W.M) selectionLoads();
    renderAll();
  }

  // Live: the existing public feed. Any event is shown by type only; a debounced re-read keeps the map current.
  A.on('event', function (d) {
    if (!W.ctx || !W.ctx.active) return;
    var t = (d && d.type) || '';
    if (t && t !== 'pong') { W.events.unshift({ t: t, at: Date.now() }); W.events = W.events.slice(0, 8); if (!W.node && !selKind() && W.view === 'atlas') renderInspector(); }
    if (t === 'audit_event' || t === 'state_snapshot' || t === 'state') {
      clearTimeout(W.timer);
      var wait = Math.max(3000, 15000 - (Date.now() - W.loadedAt));
      W.timer = setTimeout(function () { if (W.ctx && W.ctx.active) refresh(); }, wait);
    }
  });

  function parseParams(p) {
    W.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : 'atlas';
    W.sel = p.sel && SAFE_ID.test(p.sel) ? p.sel : '';
    W.node = p.node && SAFE_ID.test(p.node) ? p.node : '';
  }

  return {
    deactivate: function () {
      if (W.ctx) W.ctx.active = false;
      clearTimeout(W.timer); clearInterval(W.poll); cancelAnimationFrame(W.anim);
      document.body.classList.remove('wd-on', 'wd-rm');
      if (W.stage && W.stage.parentNode) W.stage.parentNode.removeChild(W.stage);
    },
    mount: function (ctx) {
      W.ctx = ctx; W.ctx.active = true;
      parseParams(ctx.params || {});
      document.body.classList.add('wd-on');
      document.body.classList.toggle('wd-rm', reduced());
      W.map = undefined; W.M = null; W.sky = undefined; W.K = null; W.starSel = ''; W.starHov = ''; W.work = undefined; W.nodes = undefined; W.sugRefs = null; W.dist = {}; W.nodeD = {};
      if (W.S) { W.S.fitted = false; W.S.userMoved = false; }
      document.title = 'SIGNOMY — World';
      loadMap(); loadWork(); loadSuggest(); loadNodes();
      if (W.node) loadNodeDetail(W.node);
      clearInterval(W.poll); W.poll = setInterval(function () { if (W.ctx && W.ctx.active && !document.hidden) refresh(); }, 90000);
      report();
      renderAll();
    }
  };
})();
