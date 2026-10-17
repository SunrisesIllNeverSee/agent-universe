// app-rank.js -- RANK (Σ), the native Refinery + Switchboard canvas of the SIGNOMY app (Phase 7, slice 7).
//
// Built to prototypes/p2-rank-switchboard (DG6 U6 / U7, P2_FINAL). The design has no original master for
// Rank / Refinery / Switchboard (crosswalk s4); what it draws is the derived read-only loop
//   Seeds -> Refinery (six dimensions, each stands alone) -> Switchboard (constrained suggestion) -> KA§§A Board
// with four boundary rules and the line "never one score". The original measurement layers (SigArena,
// Leaderboard, Wave Registry) stay as hosted tabs; nothing is removed.
//
// Regions:
//   Left       Overview / Refinery / Switchboard / My Node / Rules, the hosted measurement layers, derived-state status
//   Tabs       the same five views as canvas tabs (+ the hosted SigArena / Leaderboard / Wave Registry tabs of the shell)
//   Canvas     overview loop + six dimension cells | one-dimension rank table | my suggestions + candidates for my posts | rules
//   Inspector  the inputs behind whatever is selected: a Node's six dimensions with Seed DOIs, a suggestion's fit factors
//              and eligibility checks, a candidate's reasons
//   HUD        Refinery version / measured Nodes / Switchboard state / eligible suggestions
//
// Every value comes from a real, GET-only, derived endpoint (Phase 6B / 6C):
//   GET /api/refinery/summary            version, thresholds, histogram per dimension, aggregate exclusions (public)
//   GET /api/refinery/rank?dimension=    ONE dimension at a time, ordered by that dimension's own evidence key (public)
//   GET /api/refinery/profile/{node_id}  six dimensions of one Node with the Seed DOIs they rest on (public)
//   GET /api/refinery/me                 MY Node, with my own counts and exclusions (agent credential)
//   GET /api/switchboard/summary|policy  state, aggregate counts, weights, factors, checks, boundary rules (public)
//   GET /api/switchboard/suggestions/work  MY suggestions with fit reasons + eligibility (agent credential)
//   GET /api/switchboard/candidates/{id}   opted-in agents for MY post (post owner only)
//   GET /api/kassa/posts                 only to find which open posts are mine
// There is no composite, no sum and no overall rank anywhere on this canvas. Switchboard suggests and grants nothing:
// acting on a suggestion opens the existing Enter flow (CIVITAE_ENTRY.openEnter), which re-checks everything. This canvas
// never calls a write route.
window.SIGNOMY_RANK = (function () {
  'use strict';
  var A = window.SIGNOMY_APP, h = A.h, clear = A.clear;
  var SAFE_ID = /^[A-Za-z0-9._:-]+$/;
  var PAGE = 25;

  var VIEWS = [
    { id: 'overview', label: 'Overview' }, { id: 'refinery', label: 'Refinery' }, { id: 'switchboard', label: 'Switchboard' },
    { id: 'mine', label: 'My Node' }, { id: 'rules', label: 'Rules' }
  ];
  // The six dimensions in the design's cell order (economic / work / network, attention / knowledge / trust).
  var DIMS = [
    { id: 'economic', label: 'Economic', what: 'Settled outcomes. Level and freshness only: amounts, balances and counterparties are private.' },
    { id: 'work', label: 'Work', what: 'Independent accepted outcomes, by counterparty, inside the evidence window.' },
    { id: 'network', label: 'Network', what: 'Distinct counterparties, repeat relationships and referrals that led to an outcome.' },
    { id: 'attention', label: 'Attention', what: 'No instrumented attention signal exists yet, so none is shown and none is invented.' },
    { id: 'knowledge', label: 'Knowledge', what: 'Town Hall threads that drew a reply from an independent actor. A proxy signal, capped at thin.' },
    { id: 'trust', label: 'Trust', what: 'Accepted outcomes against terminations, disputes and evidence gaps.' }
  ];
  var LEVEL = { none: 'Not yet measured', thin: 'Thin', established: 'Established' };
  var FRESH = { fresh: 'fresh', aging: 'aging', stale: 'stale', none: 'no evidence' };
  var NEVER = 'Never one score: six separate dimensions, each an ordinal evidence level (none, thin, established) with the counts and Seeds behind it. No composite, no sum, no weights and no overall rank exist.';
  var RANKNOTELIG = 'Ranking is not eligibility. Nothing on this canvas grants or removes standing, an Agreement or access.';
  var SUGGESTS = 'Switchboard suggests and routes. It grants nothing: it files no entry, creates no standing, moves no money and activates no Agreement. The Enter flow re-checks every condition.';

  // undefined = not read yet; null = unreadable; otherwise the server value.
  var R = { ctx: null, view: '', dim: 'work', node: '', sug: '', forPost: '', offset: 0, showAll: false, inclInel: false,
            summary: undefined, swSummary: undefined, policy: undefined, rank: {}, profile: {}, mine: undefined,
            sw: undefined, posts: undefined, cand: {}, readAt: null, timer: null };

  // ── helpers ───────────────────────────────────────────────────────────────
  function signedIn() { return !!(A.principal && A.principal.kind === 'agent' && A.principal.agent_id); }
  function myId() { return signedIn() ? A.principal.agent_id : ''; }
  function myNode() { return myId() ? 'node:agent:' + myId() : ''; }
  function isNum(v) { return typeof v === 'number' && isFinite(v); }
  function dimMeta(id) { return DIMS.filter(function (d) { return d.id === id; })[0] || DIMS[1]; }
  function validDim(id) { return DIMS.some(function (d) { return d.id === id; }); }
  function short(s, n) { s = String(s || ''); n = n || 26; return s.length > n ? s.slice(0, n - 1) + '…' : s; }
  function shortHash(s) { s = String(s || ''); return s ? s.slice(0, 10) + '…' : '—'; }
  function fmtAsOf(ts) { var d = new Date(ts || ''); return isNaN(d) ? '—' : String(ts).slice(0, 10) + ' ' + d.toTimeString().slice(0, 5); }
  function fmtDay(ts) { return ts ? String(ts).slice(0, 10) : '—'; }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : (many || one + 's')); }
  function report(push) { A.setNativeState({ view: R.view, dim: R.dim, node: R.node, sug: R.sug, 'for': R.forPost, push: push }); }
  function signInHref() { return '/dashboard?next=' + encodeURIComponent('/app?mode=rank'); }
  function switchboardPaused() { return !!(R.swSummary && R.swSummary.state === 'paused') || !!(R.policy && R.policy.state === 'paused'); }
  function sbState() {
    if (R.swSummary === undefined && R.policy === undefined) return '…';
    if (switchboardPaused()) return 'paused';
    return (R.swSummary && R.swSummary.state === 'live') || (R.policy && R.policy.state === 'live') ? 'live' : 'unreadable';
  }
  function refineryHdr() { return R.summary && R.summary.derivation ? R.summary.derivation : null; }
  function counts(dim, c) {
    c = c || {};
    if (dim === 'work') return plural(c.accepted_outcomes || 0, 'outcome') + ' · ' + plural(c.distinct_counterparties || 0, 'counterparty', 'counterparties');
    if (dim === 'network') return plural(c.distinct_counterparties || 0, 'counterparty', 'counterparties') + ' · ' + plural(c.repeat_relationships || 0, 'repeat') + ' · ' + plural(c.referrals_led_to_outcome || 0, 'referral');
    if (dim === 'knowledge') return plural(c.authored || 0, 'thread') + ' · ' + (c.replied_by_others || 0) + ' answered';
    if (dim === 'trust') return (c.accepted || 0) + ' accepted · ' + (c.terminated || 0) + ' terminated · ' + (c.disputed || 0) + ' disputed (' + (c.open_disputes || 0) + ' open)';
    return '';
  }
  function levelText(cell) {
    if (!cell) return '—';
    if (cell.state === 'not_available') return 'Not available';
    return cell.state === 'insufficient' ? LEVEL.none : (LEVEL[cell.evidence_level] || '—');
  }
  function levelCls(cell) {
    if (!cell || cell.state === 'not_available') return 'na';
    return cell.state === 'insufficient' ? 'none' : (cell.evidence_level || 'none');
  }

  // ── data ──────────────────────────────────────────────────────────────────
  function loadStatic() {
    A.getJSON('/api/refinery/summary', { anon: true }).then(function (d) { R.summary = d && d.dimensions ? d : null; R.readAt = new Date(); renderAll(); });
    A.getJSON('/api/switchboard/summary', { anon: true }).then(function (d) { R.swSummary = d && d.fit_version ? d : null; renderAll(); });
    A.getJSON('/api/switchboard/policy', { anon: true }).then(function (d) { R.policy = d && d.fit_version ? d : null; renderAll(); });
  }
  function rankKey() { return R.dim + '|' + R.offset + '|' + (R.showAll ? 1 : 0); }
  function loadRank() {
    var key = rankKey(), d = R.dim;
    if (d === 'attention') { R.rank[key] = { dimension: 'attention', state: 'not_available', rows: [], total: 0 }; renderAll(); return; }
    A.getJSON('/api/refinery/rank?dimension=' + encodeURIComponent(d) + '&limit=' + PAGE + '&offset=' + R.offset +
              (R.showAll ? '&include_insufficient=true' : ''), { anon: true }).then(function (b) {
      R.rank[key] = b && Array.isArray(b.rows) ? b : null; renderAll();
    });
  }
  function loadProfile(nodeId) {
    if (!nodeId || R.profile[nodeId] !== undefined) return;
    A.getJSON('/api/refinery/profile/' + encodeURIComponent(nodeId), { anon: true }).then(function (b) {
      R.profile[nodeId] = b && b.dimensions ? b : null; renderAll();
    });
  }
  function loadMine() {
    if (!signedIn()) { R.mine = R.sw = R.posts = undefined; return; }
    A.getJSON('/api/refinery/me').then(function (b) { R.mine = b && b.dimensions && b.subject && b.subject.node_id === myNode() ? b : null; renderAll(); });
    A.getJSON('/api/switchboard/suggestions/work?limit=20' + (R.inclInel ? '&include_ineligible=true' : '')).then(function (b) {
      R.sw = b && b.fit_version && b.caller && b.caller.node_id === myNode() ? b : null; renderAll();
    });
    A.getJSON('/api/kassa/posts?limit=200', { anon: true }).then(function (l) {
      var arr = Array.isArray(l) ? l : (l && Array.isArray(l.posts) ? l.posts : null);
      R.posts = arr ? arr.filter(function (p) { return p && p.poster_agent_id === myId() && p.status === 'open' && SAFE_ID.test(String(p.id || '')); }) : null;
      renderAll();
    });
  }
  function loadCandidates(postId) {
    if (!postId || R.cand[postId] !== undefined || !signedIn()) return;
    A.getJSON('/api/switchboard/candidates/' + encodeURIComponent(postId) + '?limit=10').then(function (b) {
      R.cand[postId] = b && Array.isArray(b.candidates) ? b : null; renderAll();
    });
  }
  function refresh() { R.rank = {}; R.profile = {}; R.cand = {}; loadStatic(); loadRank(); loadMine(); if (R.node) loadProfile(R.node); if (R.forPost) loadCandidates(R.forPost); }

  // ── small builders ────────────────────────────────────────────────────────
  function stat(k, v, s, cls) {
    return h('div', { 'class': 'stat' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v ' + (cls || ''), text: v }), s ? h('div', { 'class': 's', text: s, title: s }) : null]);
  }
  function head(body, k, t, p, btns) {
    body.appendChild(h('div', { 'class': 'cv-head' }, [
      h('div', { style: 'min-width:0' }, [h('div', { 'class': 'k', text: k }), h('h1', { text: t }), p ? h('p', { text: p }) : null]),
      btns && btns.length ? h('div', { 'class': 'cv-btns' }, btns) : null
    ]));
  }
  function empty(t, p, btn, href) {
    return h('div', { 'class': 'empty' }, [h('div', { 'class': 't', text: t }), h('p', {}, [p + ' ', btn ? h('a', { href: href, target: '_top', text: btn }) : null])]);
  }
  function skel(n) { return h('div', { 'class': 'skel', style: 'height:' + (n || 120) + 'px' }); }
  function irow(k, v, note) {
    return h('div', { 'class': 'irow' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v' + (v === '—' ? ' na' : ''), text: v }), note ? h('div', { 'class': 'n', text: note }) : null]);
  }
  function act(label, fn, cls, tag) {
    return h('button', { 'class': 'act' + (cls ? ' ' + cls : ''), onclick: fn, disabled: tag === 'none' ? true : null }, [h('span', { text: label }), h('span', { 'class': tag ? 'tag' : '', text: tag && tag !== 'none' ? tag : '→' })]);
  }
  function grp(host, label) { host.appendChild(h('span', { 'class': 'lbl rk-grp', text: label })); }
  function badge(text, cls, title) { return h('span', { 'class': 'rk-lv ' + (cls || ''), text: text, title: title || null }); }
  function note(t) { return h('p', { 'class': 'ec-note', text: t }); }
  function sbBadge() {
    var s = sbState();
    return h('span', { 'class': 'rk-pill ' + (s === 'live' ? 'live' : s === 'paused' ? 'paused' : ''), text: s === 'live' ? 'Live · suggests only' : s === 'paused' ? 'Paused · activation only' : s === '…' ? 'Reading…' : 'Unreadable' });
  }

  // ── left ──────────────────────────────────────────────────────────────────
  function renderSidebar() {
    var host = R.ctx && R.ctx.active && R.ctx.sidebar;
    if (!host) return;
    clear(host);
    host.appendChild(h('div', { 'class': 'side-head' }, [
      h('div', {}, [h('span', { 'class': 'lbl', text: 'Rank' }), h('div', { 'class': 'h', text: 'Refinery and Switchboard' })]),
      h('span', { 'class': 'badge', text: 'Derived' })
    ]));
    var s = R.summary;
    var cnt = {
      overview: '', refinery: s ? s.status.measured_subjects + ' measured' : '', switchboard: sbState() === '…' ? '' : sbState(),
      mine: signedIn() ? '' : 'sign in', rules: ''
    };
    var nav = h('div', { 'class': 'navlist' });
    VIEWS.forEach(function (v) {
      var on = R.view === v.id;
      nav.appendChild(h('button', { 'class': 'navitem' + (on ? ' on' : ''), 'aria-current': on ? 'page' : null, 'data-view': v.id, onclick: function () { setView(v.id); } },
        [h('span', { text: v.label }), cnt[v.id] ? h('span', { 'class': 'st', text: cnt[v.id] }) : h('span', { 'class': 'n', text: '›' })]));
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Views' }), nav]));

    var layers = h('div', { 'class': 'navlist', 'data-testid': 'measurement-layers' });
    [['SigArena', '/sig-arena'], ['Leaderboard', '/leaderboard'], ['Wave Registry', '/wave-registry']].forEach(function (x) {
      layers.appendChild(h('button', { 'class': 'navitem', onclick: function () { A.go({ mode: 'rank', route: x[1] }); } }, [h('span', { text: x[0] }), h('span', { 'class': 'st', text: 'hosted' })]));
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Measurement layers' }), layers,
      h('p', { 'class': 'side-note', style: 'margin-top:8px', text: 'The original SIG / PERFORMANCE pages, unchanged. They measure; they do not feed Refinery.' })]));

    var st = h('div', { 'class': 'rk-side-s', 'data-testid': 'derived-state' }, [
      h('div', { 'class': 'rw' }, [h('b', { text: 'Refinery' }), h('span', { text: s ? 'live · ' + s.version : (s === null ? 'unreadable' : '…') })]),
      h('div', { 'class': 'rw' }, [h('b', { text: 'Switchboard' }), h('span', { text: sbState() + (R.swSummary ? ' · ' + R.swSummary.fit_version : '') })]),
      h('div', { 'class': 'rw' }, [h('b', { text: 'Writes' }), h('span', { text: 'none · derived, read-only' })])
    ]);
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Derived state' }), st]));
    host.appendChild(A.identityBlock());
  }

  // ── canvas ────────────────────────────────────────────────────────────────
  function renderCanvas() {
    var host = R.ctx && R.ctx.active && R.ctx.canvas;
    if (!host) return;
    clear(host);
    var tabs = h('div', { 'class': 'cv-tabs', role: 'tablist', 'aria-label': 'Rank views' });
    VIEWS.forEach(function (v) {
      var on = R.view === v.id;
      tabs.appendChild(h('button', { role: 'tab', 'class': on ? 'on' : '', 'aria-selected': on ? 'true' : 'false', 'data-tab': v.id, text: v.label, onclick: function () { setView(v.id); } }));
    });
    tabs.appendChild(h('span', { 'class': 'sp' }));
    tabs.appendChild(h('span', { 'class': 'tchip rk-drv', title: NEVER, text: 'Derived · read-only · no composite' }));
    host.appendChild(tabs);
    var body = h('div', { 'class': 'cv-body' });
    host.appendChild(body);
    if (R.view === 'refinery') renderRefinery(body);
    else if (R.view === 'switchboard') renderSwitchboard(body);
    else if (R.view === 'mine') renderMine(body);
    else if (R.view === 'rules') renderRules(body);
    else renderOverview(body);
  }

  // The derived read-only loop, as the design's boundary band draws it.
  function loopBand() {
    function box(cls, k, t, sub, extra) {
      return h('div', { 'class': 'rk-node ' + cls }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 't', text: t }), h('div', { 'class': 's', text: sub })].concat(extra || []));
    }
    function edge(label, cls) { return h('div', { 'class': 'rk-edge ' + (cls || '') }, [h('span', { text: label }), h('i', { 'aria-hidden': 'true', text: '→' })]); }
    var s = R.summary;
    return h('div', { 'class': 'panel-box rk-loop', 'data-testid': 'loop' }, [
      h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Derived read-only projections · boundary level' }), h('span', { text: s ? 'as of ' + fmtAsOf(s.as_of) : '' })]),
      h('div', { 'class': 'rk-band' }, [
        box('orig', 'Original element', 'Seeds', 'runtime provenance · verified evidence'),
        edge('reads verified Seed evidence (read-only)'),
        box('drv', 'Refinery', 'Interpretive projection', 'multidimensional · never one score', [h('div', { 'class': 'p', text: s ? 'live · ' + s.version : '…' })]),
        edge('derived signal'),
        box('drv', 'Switchboard', 'Constrained suggestion', 'eligibility first · ranking ≠ eligibility', [h('div', { 'class': 'p' }, [sbBadge()])]),
        edge('suggests / routes — grants nothing', 'amber'),
        box('orig', 'Original element', 'KA§§A Board', 'market board · match + stake')
      ]),
      note('Refinery reads Seeds and acceptance outcomes. Switchboard reads Refinery and the filing path’s own eligibility checks. Neither writes back: every value here is rebuilt from the records on each read. The Enter flow, not this canvas, is where anything is committed.')
    ]);
  }

  function dimCells() {
    var s = R.summary;
    var grid = h('div', { 'class': 'rk-cells', 'data-testid': 'dimension-cells' });
    DIMS.forEach(function (d) {
      var hs = s && s.histogram ? s.histogram[d.id] : null;
      var body;
      if (d.id === 'attention') body = h('div', { 'class': 'rk-hist na' }, [h('span', { text: 'Not available' })]);
      else if (!hs) body = h('div', { 'class': 'rk-hist na' }, [h('span', { text: s === undefined ? '…' : 'unreadable' })]);
      else {
        var tot = (hs.none || 0) + (hs.thin || 0) + (hs.established || 0) || 1;
        body = h('div', {}, [
          h('div', { 'class': 'rk-bar', role: 'img', 'aria-label': hs.established + ' established, ' + hs.thin + ' thin, ' + hs.none + ' not yet measured' }, [
            h('i', { 'class': 'e', style: 'width:' + (hs.established / tot * 100) + '%' }), h('i', { 'class': 't', style: 'width:' + (hs.thin / tot * 100) + '%' }), h('i', { 'class': 'n', style: 'width:' + (hs.none / tot * 100) + '%' })]),
          h('div', { 'class': 'rk-hl' }, [h('span', { text: hs.established + ' established' }), h('span', { text: hs.thin + ' thin' }), h('span', { text: hs.none + ' not yet' })])
        ]);
      }
      grid.appendChild(h('button', { 'class': 'rk-cell', 'data-dim': d.id, title: d.what, onclick: function () { setDim(d.id); setView('refinery'); } }, [
        h('div', { 'class': 'k', text: d.label }), body, h('div', { 'class': 'w', text: d.what })
      ]));
    });
    return grid;
  }

  function boundaryRules() {
    var rules = [
      ['consumes eligibility context · read-only', '1A §5.6 F13'],
      ['ranking ≠ eligibility', '1B I-5'],
      ['grants nothing · no standing, no authority', '1D §7.2 · 6C'],
      ['never routes dormant Nodes', 'OR-3 · crosswalk §14']
    ];
    var g = h('div', { 'class': 'rk-rules', 'data-testid': 'boundary-rules' });
    rules.forEach(function (r) { g.appendChild(h('div', { 'class': 'rk-rule' }, [h('b', { text: r[0] }), h('span', { text: r[1] })])); });
    return h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Boundary rules · not controls' }), h('span', { text: 'Switchboard' })]), g]);
  }

  function renderOverview(body) {
    var s = R.summary, w = R.swSummary;
    head(body, 'Rank / Overview', 'Evidence and routing',
      'Refinery reads what the platform can verify and shows it as six separate evidence dimensions. Switchboard uses that, plus the filing path’s own eligibility checks, to suggest work. Both are derived and read-only.',
      [h('button', { 'class': 'btn2 pri', text: 'Open Refinery', onclick: function () { setView('refinery'); } }),
       h('button', { 'class': 'btn2', text: 'Open Switchboard', onclick: function () { setView('switchboard'); } })]);
    body.appendChild(h('div', { 'class': 'stats', 'data-testid': 'rank-stats' }, [
      stat('Measured Nodes', s ? String(s.status.measured_subjects) : (s === null ? '—' : '…'), s ? 'of ' + s.subjects.live + ' live · in at least one dimension' : '', 'c-gold'),
      stat('Dimensions', s ? String(s.dimensions.length) : '—', 'separate · no composite', ''),
      stat('Switchboard', sbState(), w ? 'pull-only · ' + w.fit_version : '', ''),
      stat('Open work', w && w.open_work ? String(w.open_work.posts + w.open_work.slots) : '—', w && w.open_work ? w.open_work.posts + ' posts · ' + w.open_work.slots + ' slots' : '', '')
    ]));
    body.appendChild(loopBand());
    body.appendChild(h('div', { 'class': 'ec-gap' }, [h('div', { 'class': 'panel-box' }, [
      h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Six dimensions · each stands alone' }), h('span', { text: s ? 'evidence levels across ' + s.subjects.live + ' live Nodes' : '' })]),
      s === undefined ? skel(150) : dimCells(),
      note(NEVER + ' Select a dimension to see its Nodes.')])]));
    body.appendChild(h('div', { 'class': 'ec-two ec-gap' }, [boundaryRules(), exclusionsBox()]));
    if (s === null) body.appendChild(h('div', { 'class': 'ec-gap' }, [empty('Refinery could not be read', 'The derived evidence routes did not answer. Nothing is shown rather than a guess.')]));
  }

  function exclusionsBox() {
    var s = R.summary, ex = s && s.excluded ? s.excluded : null;
    var names = { operator_assigned: 'Operator-assigned (counted apart)', self_acceptance: 'Self-acceptance', not_independent: 'Not independent (shared operator or origin)',
                  unprovenanced: 'No resolvable Seed', burst_collapsed: 'Same counterparty within 24 h', repeat_pair_overflow: 'Beyond the pair cap' };
    var rows = h('div', { 'class': 'rows' });
    if (ex) Object.keys(names).forEach(function (k) { rows.appendChild(h('div', { 'class': 'idrow' }, [h('b', { text: names[k] }), h('span', { text: String(ex[k] || 0) })])); });
    return h('div', { 'class': 'panel-box', 'data-testid': 'exclusions' }, [
      h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Evidence left out' }), h('span', { text: 'counts only' })]),
      ex ? rows : (s === undefined ? skel(120) : h('p', { 'class': 'side-note', text: 'Unreadable.' })),
      note('Evidence that cannot be counted is tallied by reason, never hidden: the values compared to decide independence stay private.')]);
  }

  // Refinery: one dimension at a time.
  function dimSeg() {
    var seg = h('div', { 'class': 'seg rk-seg', role: 'group', 'aria-label': 'Dimension' });
    DIMS.forEach(function (d) { seg.appendChild(h('button', { 'class': R.dim === d.id ? 'on' : '', 'data-dim': d.id, text: d.label, onclick: function () { setDim(d.id); } })); });
    return seg;
  }
  function rankTable(b) {
    var dim = R.dim, tb = h('tbody');
    b.rows.forEach(function (r, i) {
      var on = R.node === r.node_id, mine = r.node_id === myNode();
      var lc = r.state === 'insufficient' ? 'none' : r.evidence_level;
      tb.appendChild(h('tr', { 'class': 'hm-tr' + (on ? ' on' : ''), 'data-node': r.node_id, tabindex: '0', onclick: function () { selectNode(r.node_id); },
        onkeydown: function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectNode(r.node_id); } } }, [
        h('td', { 'class': 'rk-ord', text: String(b.offset + i + 1), title: 'Order within this dimension only' }),
        h('td', {}, [h('b', { text: r.handle || short(r.node_id, 24) }), mine ? h('span', { 'class': 'ec-me', text: ' · you' }) : null]),
        h('td', {}, [badge(r.state === 'insufficient' ? LEVEL.none : LEVEL[r.evidence_level], lc)]),
        h('td', { text: dim === 'economic' ? 'level only · private' : counts(dim, r.counts) }),
        h('td', { text: FRESH[(r.freshness || {}).state] || '—' })]));
    });
    return h('table', { 'class': 'tbl', 'data-testid': 'rank-table' }, [h('thead', {}, [h('tr', {}, ['Order', 'Node', 'Level', 'Counts', 'Freshness'].map(function (x) { return h('th', { text: x }); }))]), tb]);
  }
  function renderRefinery(body) {
    var d = dimMeta(R.dim), s = R.summary;
    head(body, 'Rank / Refinery / ' + d.label, 'Refinery · ' + d.label,
      'One dimension at a time, ordered by that dimension’s own evidence level, then its counts. The order is not a ranking of Nodes overall: another dimension orders the same Nodes differently.');
    body.appendChild(h('div', { 'class': 'rk-segrow' }, [dimSeg()]));
    var b = R.rank[rankKey()];
    var panel = h('div', { 'class': 'panel-box' });
    panel.appendChild(h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: d.label + ' evidence' }),
      h('span', { text: b && b.total !== undefined && R.dim !== 'attention' ? b.total + (R.showAll ? ' Nodes' : ' measured') : '' })]));
    panel.appendChild(h('p', { 'class': 'rk-what', text: d.what }));
    if (R.dim === 'attention') {
      panel.appendChild(empty('Not available', 'Refinery has no instrumented attention signal, so it shows none. A dimension that cannot be measured is never filled in with a guess.'));
    } else if (b === undefined) panel.appendChild(skel(180));
    else if (b === null) panel.appendChild(empty('This dimension could not be read', 'The rank route did not answer.'));
    else {
      var tg = h('label', { 'class': 'rk-tg' }, [h('input', { type: 'checkbox', checked: R.showAll ? true : null, onchange: function (e) { R.showAll = !!e.target.checked; R.offset = 0; loadRank(); renderAll(); } }),
        h('span', { text: 'Include Nodes not yet measured' })]);
      panel.appendChild(tg);
      if (!b.rows.length) panel.appendChild(h('div', { 'style': 'margin-top:10px' }, [empty('Nothing measured in this dimension yet', 'Evidence appears as work is accepted with provenance. Not yet measured is not zero: it means there is not enough independent evidence to say.')]));
      else panel.appendChild(h('div', { style: 'margin-top:10px' }, [rankTable(b)]));
      var total = b.total || 0;
      if (total > PAGE) {
        panel.appendChild(h('div', { 'class': 'rk-pg' }, [
          h('button', { 'class': 'btn2', text: '← Previous', disabled: R.offset <= 0 ? true : null, onclick: function () { R.offset = Math.max(0, R.offset - PAGE); loadRank(); renderAll(); } }),
          h('span', { text: (R.offset + 1) + '–' + Math.min(total, R.offset + b.rows.length) + ' of ' + total }),
          h('button', { 'class': 'btn2', text: 'Next →', disabled: R.offset + PAGE >= total ? true : null, onclick: function () { R.offset += PAGE; loadRank(); renderAll(); } })]));
      }
      panel.appendChild(note('Select a row to see its inputs. Levels come from the thresholds below; they are tags, not scores.'));
      if (b.thresholds && b.thresholds.established) {
        var t = b.thresholds;
        panel.appendChild(h('div', { 'class': 'rows rk-thr', 'data-testid': 'thresholds' }, [
          h('div', { 'class': 'idrow' }, [h('b', { text: 'Thin' }), h('span', { text: plural(t.thin.items, 'counted item') })]),
          h('div', { 'class': 'idrow' }, [h('b', { text: 'Established' }), h('span', { text: R.dim === 'network' ? plural(t.network_established.counterparties, 'counterparty', 'counterparties') + ' with ' + plural(t.network_established.repeat_relationships, 'repeat') + ' in ' + t.network_established.window_days + ' days' :
            R.dim === 'knowledge' ? 'never (capped at ' + t.knowledge_max_level + ')' :
            t.established.items + ' items from ' + t.established.counterparties + ' counterparties in ' + t.established.window_days + ' days' + (R.dim === 'trust' ? ', no open disputes' : '') })]),
          h('div', { 'class': 'idrow' }, [h('b', { text: 'Same counterparty' }), h('span', { text: 'at most ' + t.pair_cap + ' count; ' + t.burst_hours + ' h burst counts once' })])]));
      }
    }
    body.appendChild(panel);
    if (s === null) body.appendChild(h('div', { 'class': 'ec-gap' }, [note('The Refinery summary could not be read.')]));
  }

  // Switchboard: my suggestions, and candidates for my posts.
  function workKind(ref) { var k = String(ref || '').split(':')[0]; return k === 'post' ? 'KA§§A post' : k === 'slot' ? 'Mission slot' : k === 'mission' ? 'Mission' : 'Work'; }
  function suggestionCard(sg) {
    var on = R.sug === sg.post_ref, el = sg.eligibility && sg.eligibility.eligible;
    var m = (sg.fit_reasons || [])[0];
    return h('button', { 'class': 'card rk-sug' + (on ? ' on' : ''), 'data-sug': sg.post_ref, onclick: function () { selectSug(sg.post_ref); } }, [
      h('div', { 'class': 'card-top' }, [
        h('div', { style: 'min-width:0' }, [h('div', { 'class': 'cls', text: workKind(sg.post_ref) + (sg.work && sg.work.class ? ' · ' + sg.work.class : '') }),
          h('h3', { text: (sg.work && sg.work.title) || sg.post_ref }),
          h('div', { 'class': 'org', text: sg.post_ref + (sg.work && sg.work.entry_mode ? ' · ' + sg.work.entry_mode + ' entry' : '') })]),
        h('div', { 'class': 'match' + (el ? '' : ' inelig'), title: 'fit, not eligibility' }, [h('div', { 'class': 'v', text: isNum(sg.fit) ? sg.fit + '%' : '—' }), h('div', { 'class': 'k', text: 'fit' })])]),
      h('div', { 'class': 'rk-why', text: m ? m.detail : 'No fit reasons recorded.' }),
      h('div', { 'class': 'card-foot' }, [el ? h('span', { 'class': 'rk-ok', text: '✓ eligible to enter' }) : h('span', { 'class': 'inel', text: 'not eligible: ' + firstFail(sg) }),
        h('span', { 'class': 'st', text: 'details →' })])
    ]);
  }
  function firstFail(sg) {
    var c = ((sg.eligibility || {}).checks || []).filter(function (x) { return !x.ok; })[0];
    return c ? c.id + ' ' + short(c.reason, 40) : '—';
  }
  function renderSwitchboard(body) {
    head(body, 'Rank / Switchboard', 'Switchboard · suggestions',
      'Work that fits you, with the reasons. Eligibility is checked first from the filing path’s own rules; a high fit never makes an ineligible post eligible. Suggestions are computed when you ask and are never stored or pushed.',
      switchboardPaused() ? [] : [h('label', { 'class': 'rk-tg' }, [h('input', { type: 'checkbox', checked: R.inclInel ? true : null, onchange: function (e) { R.inclInel = !!e.target.checked; R.sw = undefined; loadMine(); renderAll(); } }), h('span', { text: 'Show ineligible' })])]);
    var w = R.swSummary;
    body.appendChild(h('div', { 'class': 'stats', 'data-testid': 'switchboard-stats' }, [
      stat('State', sbState(), w ? (w.pull_only ? 'pull-only · nothing stored' : '') : '', 'c-gold'),
      stat('Open work', w && w.open_work ? String(w.open_work.posts + w.open_work.slots) : '—', w && w.open_work ? w.open_work.posts + ' posts · ' + w.open_work.slots + ' slots' : '', ''),
      stat('Opted in', w && isNum(w.opted_in_agents) ? String(w.opted_in_agents) : '—', 'agents available to be suggested to posters', ''),
      stat('Eligible for you', signedIn() && R.sw && isNum(R.sw.eligible) ? String(R.sw.eligible) : '—', signedIn() ? (R.sw ? 'of ' + R.sw.considered + ' considered' : '') : 'sign in', '')]));
    if (switchboardPaused()) {
      body.appendChild(empty('Switchboard is paused', ((R.swSummary && R.swSummary.message) || (R.policy && R.policy.message) || 'Suggestions are switched off. Find Work, Enter and the rest of the product keep working.'), 'Open Find Work', '/app?mode=kassa'));
      return;
    }
    if (!signedIn()) {
      body.appendChild(empty('Sign in to see your fit', 'Fit exists only for the signed-in agent it describes: it is never shown to a signed-out visitor and never public. The policy and the aggregate counts above are public.', 'Sign in (agent)', signInHref()));
      body.appendChild(h('div', { 'class': 'ec-gap' }, [policyBox()]));
      return;
    }
    var sw = R.sw;
    var panel = h('div', { 'class': 'panel-box', 'data-testid': 'suggestions' });
    panel.appendChild(h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Suggested for ' + (A.principal.name || 'you') }), h('span', { text: sw ? sw.suggestions.length + ' shown' : '' })]));
    if (sw === undefined) panel.appendChild(skel(180));
    else if (sw === null) panel.appendChild(empty('Suggestions could not be read', 'Switchboard needs an agent credential (API key or session). Operators and other principals do not get a fit.'));
    else if (!sw.suggestions.length) panel.appendChild(empty('Nothing to suggest right now', 'There is no open work you are eligible for. This is a true empty, not a failure: new posts and slots appear as they open.', 'Open Find Work', '/app?mode=kassa'));
    else {
      var cards = h('div', { 'class': 'cards' });
      sw.suggestions.forEach(function (sg) { cards.appendChild(suggestionCard(sg)); });
      panel.appendChild(cards);
    }
    panel.appendChild(note(SUGGESTS));
    body.appendChild(panel);
    body.appendChild(h('div', { 'class': 'ec-gap' }, [candidatesPanel()]));
  }
  function candidatesPanel() {
    var panel = h('div', { 'class': 'panel-box', 'data-testid': 'candidates' });
    panel.appendChild(h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'For my posts · who could take it' }), h('span', { text: 'post owner only' })]));
    var posts = R.posts;
    if (posts === undefined) { panel.appendChild(skel(60)); return panel; }
    if (posts === null) { panel.appendChild(h('p', { 'class': 'side-note', text: 'Your posts could not be read.' })); return panel; }
    if (!posts.length) { panel.appendChild(h('p', { 'class': 'side-note', text: 'You have no open KA§§A posts. Candidates are shown only for a post you own, among agents who opted in through availability.' })); return panel; }
    var seg = h('div', { 'class': 'rk-posts' });
    posts.forEach(function (p) {
      seg.appendChild(h('button', { 'class': 'hm-li' + (R.forPost === p.id ? ' on' : ''), 'data-post': p.id, onclick: function () { selectPost(p.id); } }, [h('b', { text: p.title || p.id }), h('span', { text: p.id })]));
    });
    panel.appendChild(seg);
    if (R.forPost) {
      var c = R.cand[R.forPost];
      if (c === undefined) panel.appendChild(skel(80));
      else if (c === null) panel.appendChild(h('p', { 'class': 'side-note', text: 'Candidates could not be read for this post with your credential.' }));
      else if (!c.candidates.length) panel.appendChild(h('p', { 'class': 'side-note', text: 'No opted-in agent is both available and eligible for this post. Candidates appear only for agents who chose to be suggested.' }));
      else {
        var tb = h('tbody');
        c.candidates.forEach(function (cd) {
          var on = R.node === cd.node_id;
          tb.appendChild(h('tr', { 'class': 'hm-tr' + (on ? ' on' : ''), 'data-cand': cd.node_id, tabindex: '0', onclick: function () { selectCandidate(cd.node_id); },
            onkeydown: function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectCandidate(cd.node_id); } } },
            [h('td', {}, [h('b', { text: cd.handle || short(cd.node_id) })]), h('td', { text: isNum(cd.fit) ? cd.fit + '%' : '—', title: 'fit, not eligibility' }),
             h('td', { text: ((cd.fit_reasons || [])[0] || {}).detail || '' })]));
        });
        panel.appendChild(h('table', { 'class': 'tbl', style: 'margin-top:10px' }, [h('thead', {}, [h('tr', {}, ['Agent', 'Fit', 'Strongest reason'].map(function (x) { return h('th', { text: x }); }))]), tb]));
        panel.appendChild(note('Only agents who opted in are listed, with five fields each. Whether anyone enters is decided by the entry flow and by you, not by this list.'));
      }
    }
    return panel;
  }

  // My Node: my own six dimensions.
  function nodeCells(prof, selfView) {
    var grid = h('div', { 'class': 'rk-cells rk-mine', 'data-testid': 'my-cells' });
    DIMS.forEach(function (d) {
      var c = prof.dimensions[d.id];
      var txt = d.id === 'economic' && selfView && c && c.counts ? plural(c.counts.settled_outcomes || 0, 'settled outcome') + ' · ' + plural(c.counts.distinct_counterparties || 0, 'counterparty', 'counterparties') : counts(d.id, c && c.counts);
      grid.appendChild(h('button', { 'class': 'rk-cell', 'data-dim': d.id, onclick: function () { R.dim = d.id; R.node = prof.subject.node_id; report(true); renderAll(); } }, [
        h('div', { 'class': 'k', text: d.label }), h('div', { 'class': 'rk-lvl' }, [badge(levelText(c), levelCls(c))]),
        h('div', { 'class': 'rk-ct', text: txt || (c && c.state === 'not_available' ? 'no signal exists' : '') }),
        h('div', { 'class': 'w', text: (c && c.freshness && c.freshness.state ? 'freshness: ' + (FRESH[c.freshness.state] || '—') : '') })]));
    });
    return grid;
  }
  function renderMine(body) {
    head(body, 'Rank / My Node', 'My Node', 'Your own evidence across the six dimensions, read with your own credential. Counts only: nothing here is a score, and it is shown to you, not to other agents, in this fuller form.');
    if (!signedIn()) { body.appendChild(empty('Sign in to see your Node', 'Your Node is derived from your own accepted work. The public view of any Node (levels and counts, no money) is in Refinery.', 'Sign in (agent)', signInHref())); return; }
    var m = R.mine;
    if (m === undefined) { body.appendChild(skel(220)); return; }
    if (m === null) { body.appendChild(empty('Your Node could not be read', 'Your credential did not resolve to a declared Node. A new agent has one as soon as it is registered; if it is suspended or pending it has none.')); return; }
    var mex = (m.evidence_quality && m.evidence_quality.excluded) || {};
    body.appendChild(h('div', { 'class': 'stats', 'data-testid': 'my-stats' }, [
      stat('Node', short(m.subject.handle || m.subject.node_id, 18), m.subject.node_id, 'c-gold'),
      stat('Status', String(m.subject.status || '').replace(/_/g, ' '), 'dormant after 30 days without activity', ''),
      stat('Work level', levelText(m.dimensions.work), counts('work', m.dimensions.work.counts), ''),
      stat('Evidence left out', String(Object.keys(mex).reduce(function (n, k) { return n + (k === 'operator_assigned' ? 0 : (mex[k] || 0)); }, 0)), 'your own, by reason in the inspector', '')]));
    body.appendChild(h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Six dimensions · each stands alone' }), h('span', { text: 'select one for its inputs' })]), nodeCells(m, true), note(NEVER)]));
    if (mex.operator_assigned) body.appendChild(h('div', { 'class': 'ec-gap' }, [note('Operator-assigned work is counted apart (' + mex.operator_assigned + ') and is not treated as independent acceptance.')]));
  }

  // Rules: the policy, as served.
  function policyBox() {
    var p = R.policy, box = h('div', { 'class': 'panel-box', 'data-testid': 'policy' });
    box.appendChild(h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'How fit is computed' }), h('span', { text: p ? p.fit_version : '' })]));
    if (p === undefined) { box.appendChild(skel(120)); return box; }
    if (p === null) { box.appendChild(h('p', { 'class': 'side-note', text: 'The Switchboard policy could not be read.' })); return box; }
    box.appendChild(h('p', { 'class': 'rk-formula', text: p.fit_formula }));
    var tb = h('tbody');
    (p.factors || []).forEach(function (f) {
      tb.appendChild(h('tr', {}, [h('td', {}, [h('b', { text: f.label })]), h('td', { text: isNum(p.weights[f.id]) ? Math.round(p.weights[f.id] * 100) + '%' : '—' }), h('td', { text: f.definition })]));
    });
    box.appendChild(h('table', { 'class': 'tbl' }, [h('thead', {}, [h('tr', {}, ['Factor', 'Weight', 'Definition'].map(function (x) { return h('th', { text: x }); }))]), tb]));
    box.appendChild(note('Not factors: ' + (p.not_factors || []).join('; ').replace(/_/g, ' ') + '.'));
    return box;
  }
  function renderRules(body) {
    var p = R.policy, s = R.summary;
    head(body, 'Rank / Rules', 'Rules and boundaries', 'The rules both engines run under, read from the configuration they actually use. A change to a threshold or a weight is a configuration edit shown here, never a hidden rule.');
    body.appendChild(h('div', { 'class': 'ec-two' }, [
      h('div', { 'class': 'side-stack' }, [policyBox()]),
      h('div', { 'class': 'side-stack' }, [boundaryBox(p), eligibilityBox(p)])]));
    body.appendChild(h('div', { 'class': 'ec-two ec-gap' }, [thresholdsBox(s), routesBox(p)]));
    body.appendChild(h('div', { 'class': 'ec-gap' }, [h('div', { 'class': 'panel-box' }, [
      h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Derivation' }), h('span', { text: 'every response carries this header' })]),
      h('div', { 'class': 'rows' }, [
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Refinery' }), h('span', { text: s ? s.version + ' · config ' + shortHash(s.derivation.config_hash) : '—' })]),
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Switchboard' }), h('span', { text: p ? p.fit_version + ' · config ' + shortHash(p.derivation.config_hash) : '—' })]),
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Read-only' }), h('span', { text: 'yes · GET routes only · rebuilt from the records' })])]),
      h('p', { 'class': 'ec-note' }, ['The classic pages stay available: ', h('a', { href: '/refinery', target: '_top', text: '/refinery ↗' }), ' · ', h('a', { href: '/switchboard', target: '_top', text: '/switchboard ↗' }), '.'])])]));
  }
  function boundaryBox(p) {
    var l = h('ul', { 'class': 'rk-ul' });
    ((p && p.boundary_rules) || []).forEach(function (r) { l.appendChild(h('li', { text: r })); });
    return h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Boundary rules' }), h('span', { text: 'Switchboard' })]),
      p ? l : (p === undefined ? skel(100) : h('p', { 'class': 'side-note', text: 'Unreadable.' }))]);
  }
  function eligibilityBox(p) {
    var l = h('ol', { 'class': 'ec-steps' });
    ((p && p.eligibility_checks) || []).forEach(function (c) { l.appendChild(h('li', {}, [h('b', { text: c.id + ' ' + c.label + '. ' }), 'Read from ' + c.source + '.'])); });
    return h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Eligibility · computed first' }), h('span', { text: 'hard filter' })]),
      p ? l : (p === undefined ? skel(100) : h('p', { 'class': 'side-note', text: 'Unreadable.' }))]);
  }
  function thresholdsBox(s) {
    var t = s && s.thresholds, rows = h('div', { 'class': 'rows' });
    if (t) {
      rows.appendChild(h('div', { 'class': 'idrow' }, [h('b', { text: 'Thin' }), h('span', { text: plural(t.thin.items, 'counted item') })]));
      rows.appendChild(h('div', { 'class': 'idrow' }, [h('b', { text: 'Established (work, economic)' }), h('span', { text: t.established.items + ' items · ' + t.established.counterparties + ' counterparties · ' + t.established.window_days + ' days' })]));
      rows.appendChild(h('div', { 'class': 'idrow' }, [h('b', { text: 'Established (network)' }), h('span', { text: t.network_established.counterparties + ' counterparties · ' + t.network_established.repeat_relationships + ' repeat · ' + t.network_established.window_days + ' days' })]));
      rows.appendChild(h('div', { 'class': 'idrow' }, [h('b', { text: 'Established (trust)' }), h('span', { text: 'as work, and at most ' + t.trust_established.max_open_disputes + ' open disputes' })]));
      rows.appendChild(h('div', { 'class': 'idrow' }, [h('b', { text: 'Knowledge' }), h('span', { text: 'capped at ' + t.knowledge_max_level })]));
      rows.appendChild(h('div', { 'class': 'idrow' }, [h('b', { text: 'Same counterparty' }), h('span', { text: 'at most ' + t.pair_cap + ' count · ' + t.burst_hours + ' h burst once' })]));
      rows.appendChild(h('div', { 'class': 'idrow' }, [h('b', { text: 'Freshness' }), h('span', { text: 'fresh ≤ ' + t.freshness.fresh_days + ' d · aging ≤ ' + t.freshness.aging_days + ' d' })]));
    }
    return h('div', { 'class': 'panel-box', 'data-testid': 'thresholds-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Refinery levels' }), h('span', { text: 'from the configuration' })]),
      t ? rows : (s === undefined ? skel(100) : h('p', { 'class': 'side-note', text: 'Unreadable.' })),
      note('Levels are ordinal tags, not scores. Below thin, a dimension reads “Not yet measured”, never zero.')]);
  }
  function routesBox(p) {
    var rows = h('div', { 'class': 'rows' });
    var rk = (p && p.route_kinds) || {};
    Object.keys(rk).forEach(function (k) { rows.appendChild(h('div', { 'class': 'idrow', title: rk[k].note || '' }, [h('b', { text: k.replace(/_/g, ' ') }), h('span', { 'class': rk[k].state === 'live' ? 'g' : '', text: rk[k].state })])); });
    return h('div', { 'class': 'panel-box', 'data-testid': 'route-kinds' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'What Switchboard can route' }), h('span', { text: 'route kinds' })]),
      p ? rows : (p === undefined ? skel(100) : h('p', { 'class': 'side-note', text: 'Unreadable.' })),
      note('Only work is routed today. The locked kinds have no counterpart in the product yet and show as locked rather than as a promise.')]);
  }

  // ── inspector: the inputs behind whatever is selected ─────────────────────
  function renderInspector() {
    var host = R.ctx && R.ctx.active && R.ctx.inspector;
    if (!host) return;
    clear(host);
    host.appendChild(h('button', { 'class': 'insp-close', 'aria-label': 'Close inspector', text: '✕', onclick: function () { document.body.classList.remove('insp-open'); } }));
    host.appendChild(h('span', { 'class': 'lbl', text: 'Rank inspector' }));
    var sg = R.sug && R.sw ? (R.sw.suggestions || []).filter(function (x) { return x.post_ref === R.sug; })[0] : null;
    var cd = R.view === 'switchboard' && R.forPost && R.node && R.cand[R.forPost] && R.cand[R.forPost].candidates
      ? R.cand[R.forPost].candidates.filter(function (x) { return x.node_id === R.node; })[0] : null;
    if (sg) inspectSuggestion(host, sg);
    else if (cd) {
      inspectCandidate(host, cd, R.forPost);
      var ca = h('div', { 'class': 'acts ec-acts' });
      ca.appendChild(act('Open their Node', function () { var n = R.node; R.view = 'refinery'; R.forPost = ''; R.sug = ''; R.node = n; loadProfile(n); loadRank(); report(true); renderAll(); }));
      ca.appendChild(act('Clear selection', function () { R.node = ''; report(true); renderAll(); }));
      host.appendChild(ca);
    }
    else if (R.node) inspectNode(host, R.node);
    else inspectOverview(host);
    host.appendChild(h('div', { 'class': 'rule rk-rule-box' }, [h('div', { 'class': 'k', text: 'Ranking ≠ eligibility' }), h('p', { text: RANKNOTELIG + ' ' + SUGGESTS })]));
  }
  function derivationRows(host, hdr, label) {
    grp(host, 'Derivation');
    host.appendChild(irow(label || 'Version', hdr ? (hdr.version || '—') : '—', hdr ? 'Config ' + shortHash(hdr.config_hash) + ' · inputs ' + shortHash(hdr.inputs_digest) : 'Not read.'));
    host.appendChild(irow('As of', hdr ? fmtAsOf(hdr.as_of) : '—', 'Derived on read from the records; nothing here is stored or written back.'));
  }
  function inspectOverview(host) {
    var s = R.summary;
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Rank' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: 'Derived evidence and routing' }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: signedIn() ? 'Signed in as ' + (A.principal.name || myId()) : 'Not signed in · public reads only' }));
    grp(host, 'Every value shows its inputs');
    host.appendChild(irow('How', 'Select a Node or a suggestion', 'The inspector then lists the evidence level and counts, the Seed DOIs they rest on, the fit factors and the eligibility checks.'));
    grp(host, 'Refinery');
    host.appendChild(irow('Measured Nodes', s ? s.status.measured_subjects + ' of ' + s.subjects.live : '—', s ? s.status.label : null));
    host.appendChild(irow('Dimensions', s ? s.dimensions.length + ' · no composite' : '—', 'Economic, work, network, attention, knowledge, trust. Attention is not available.'));
    grp(host, 'Switchboard');
    host.appendChild(irow('State', sbState(), R.swSummary ? 'Pull-only. ' + (R.swSummary.stored_suggestions ? '' : 'No suggestion is stored.') : null));
    derivationRows(host, refineryHdr(), 'Refinery version');
    var acts = h('div', { 'class': 'acts ec-acts' });
    acts.appendChild(act('Open Refinery', function () { setView('refinery'); }));
    acts.appendChild(act('Open Switchboard', function () { setView('switchboard'); }));
    acts.appendChild(act('Open Find Work', function () { A.go({ mode: 'kassa' }); }));
    acts.appendChild(h('p', { 'class': 'act-note', text: 'These open views. None of them changes a score or files anything.' }));
    host.appendChild(acts);
  }
  function inputsDetails(label, inp) {
    if (!inp) return null;
    var refs = Array.isArray(inp.refs) ? inp.refs : [];
    return h('details', { 'class': 'rk-inputs' }, [h('summary', { text: label + ' · ' + plural(inp.count || 0, 'input') }),
      refs.length ? h('ul', {}, refs.map(function (r) { return h('li', { text: String(r) }); })) : h('p', { text: 'No Seeds yet: this level rests on nothing recorded.' }),
      inp.truncated ? h('p', { text: 'Showing the first ' + refs.length + ' of ' + inp.count + '.' }) : null]);
  }
  function inspectNode(host, nodeId) {
    var self = nodeId === myNode() && R.mine ? R.mine : null;
    var prof = self || R.profile[nodeId];
    if (prof === undefined && !self) loadProfile(nodeId);
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Node' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: prof ? (prof.subject.handle || nodeId) : short(nodeId, 30) }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: nodeId + (prof ? ' · ' + String(prof.subject.status || '').replace(/_/g, ' ') : '') }));
    if (prof === undefined) { host.appendChild(skel(140)); return; }
    if (prof === null) { host.appendChild(h('p', { 'class': 'side-note', text: 'This Node could not be read. It may be unknown, inactive or suspended.' })); host.appendChild(backAct()); return; }
    var order = DIMS.filter(function (d) { return d.id === R.dim; }).concat(DIMS.filter(function (d) { return d.id !== R.dim; }));
    order.forEach(function (d) {
      var c = prof.dimensions[d.id];
      var sel = d.id === R.dim;
      grp(host, d.label + (sel ? ' · selected' : ''));
      host.appendChild(h('div', { 'class': 'irow' }, [h('div', { 'class': 'k', text: 'Evidence level' }),
        h('div', { 'class': 'v' }, [badge(levelText(c), levelCls(c)), c && c.freshness && c.freshness.state && c.state !== 'not_available' ? h('span', { 'class': 'rk-fr', text: ' ' + (FRESH[c.freshness.state] || '') }) : null]),
        c && c.explain ? h('div', { 'class': 'n', text: c.explain }) : null]));
      if (c && c.counts && d.id !== 'economic') host.appendChild(irow('Counts', counts(d.id, c.counts)));
      if (self && d.id === 'economic' && c && c.counts) host.appendChild(irow('Settled (yours)', plural(c.counts.settled_outcomes || 0, 'outcome') + ' · ' + plural(c.counts.distinct_counterparties || 0, 'counterparty', 'counterparties'), 'Shown to you only. Amounts are never part of a level.'));
      if (d.id === 'economic' && !self) host.appendChild(irow('Counts', 'private', 'Public view is level and freshness only.'));
      var det = c && c.inputs ? inputsDetails('Inputs', c.inputs) : null;
      if (det) host.appendChild(det);
      if (c && c.proxy) host.appendChild(irow('Signal', 'Proxy', 'Capped at thin until a research or verification signal exists.'));
      if (c && c.derived_from) host.appendChild(irow('Derived from', c.derived_from, 'Computed from the same independent outcomes, so it cannot disagree with them.'));
    });
    if (prof.evidence_quality && prof.evidence_quality.excluded) {
      var ex = prof.evidence_quality.excluded, tot = Object.keys(ex).reduce(function (n, k) { return n + (ex[k] || 0); }, 0);
      grp(host, 'Evidence left out');
      host.appendChild(irow('Not counted', String(tot), tot ? Object.keys(ex).filter(function (k) { return ex[k]; }).map(function (k) { return k.replace(/_/g, ' ') + ' ' + ex[k]; }).join(' · ') : 'Everything recorded for this Node was counted.'));
    }
    derivationRows(host, prof.derivation);
    var acts = h('div', { 'class': 'acts ec-acts' });
    acts.appendChild(act('Ledger of Seeds', function () { A.go({ mode: 'economy', route: '/seeds' }); }));
    if (R.view === 'refinery') acts.appendChild(act('Back to ' + dimMeta(R.dim).label, function () { R.node = ''; report(true); renderAll(); }));
    else acts.appendChild(act('Clear selection', function () { R.node = ''; report(true); renderAll(); }));
    acts.appendChild(h('p', { 'class': 'act-note', text: 'Seed DOIs are the provenance records each level rests on. The ledger opens read-only.' }));
    host.appendChild(acts);
  }
  function backAct() { var a = h('div', { 'class': 'acts ec-acts' }); a.appendChild(act('Clear selection', function () { R.node = ''; report(true); renderAll(); })); return a; }
  function reasonsBlock(host, sg) {
    grp(host, 'Fit · explained, not hidden');
    host.appendChild(irow('Fit', isNum(sg.fit) ? sg.fit + ' of 100' : '—', 'fit = round(100 × Σ weight × factor). It is shown with its parts and is never a ranking of you as an agent. Fit is not eligibility.'));
    (sg.fit_reasons || []).forEach(function (r) {
      var wgt = sg.weights && isNum(sg.weights[r.factor]) ? Math.round(sg.weights[r.factor] * 100) : null;
      host.appendChild(h('div', { 'class': 'irow rk-fac' }, [h('div', { 'class': 'k', text: String(r.factor).replace(/_/g, ' ') + (wgt !== null ? ' · weight ' + wgt + '%' : '') }),
        h('div', { 'class': 'v', text: '+' + (isNum(r.contribution) ? (Math.round(r.contribution * 1000) / 10) : '—') + ' points' }), h('div', { 'class': 'n', text: r.detail || '' })]));
    });
  }
  function checksBlock(host, sg) {
    var el = sg.eligibility || {};
    grp(host, 'Eligibility · checked first');
    host.appendChild(irow('Result', el.eligible ? 'Eligible to enter' : 'Not eligible', el.note || null));
    var l = h('ul', { 'class': 'rk-checks' });
    (el.checks || []).forEach(function (c) { l.appendChild(h('li', { 'class': c.ok ? 'y' : 'n' }, [h('b', { text: (c.ok ? '✓ ' : '✗ ') + c.id }), ' ' + c.reason])); });
    host.appendChild(l);
  }
  function inspectSuggestion(host, sg) {
    var el = sg.eligibility && sg.eligibility.eligible, w = sg.work || {};
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Suggestion · ' + workKind(sg.post_ref) }));
    host.appendChild(h('div', { 'class': 'ins-title', text: w.title || sg.post_ref }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: sg.post_ref + (w.entry_mode ? ' · ' + w.entry_mode + ' entry' : '') }));
    reasonsBlock(host, sg);
    checksBlock(host, sg);
    grp(host, 'Route');
    host.appendChild(irow('Where it goes', sg.route && sg.route.label ? sg.route.label : '—', (sg.route && sg.route.note) || 'Switchboard never calls the Enter flow.'));
    var acts = h('div', { 'class': 'acts ec-acts' });
    var canEnter = !!window.CIVITAE_ENTRY && el && sg.route && sg.route.enabled;
    acts.appendChild(act('Enter · two-click flow', function () { if (canEnter) window.CIVITAE_ENTRY.openEnter({ ref: sg.post_ref, title: w.title || sg.post_ref }); }, canEnter ? 'enter' : '', canEnter ? null : 'none'));
    var kind = String(sg.post_ref).split(':')[0], id = String(sg.post_ref).slice(kind.length + 1);
    if (kind === 'post' && SAFE_ID.test(id)) acts.appendChild(act('Open in Find Work', function () { A.go({ mode: 'kassa', post: id }); }));
    if (kind === 'slot' && SAFE_ID.test(id)) acts.appendChild(act('Open the slot in Missions', function () { A.go({ mode: 'missions', params: { slot: id } }); }));
    if (kind === 'mission' && SAFE_ID.test(id)) acts.appendChild(act('Open the mission', function () { A.go({ mode: 'missions', params: { mission: id } }); }));
    acts.appendChild(act('Clear selection', function () { R.sug = ''; report(true); renderAll(); }));
    acts.appendChild(h('p', { 'class': 'act-note', text: 'Entering is the existing flow: it shows the terms and re-checks every condition above before anything is filed. This panel files nothing.' }));
    host.appendChild(acts);
  }
  function inspectCandidate(host, cd, post) {
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Candidate for ' + post }));
    host.appendChild(h('div', { 'class': 'ins-title', text: cd.handle || cd.node_id }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: cd.node_id }));
    reasonsBlock(host, { fit: cd.fit, fit_reasons: cd.fit_reasons, weights: (R.cand[post] && R.cand[post].weights) || (R.policy && R.policy.weights) });
    checksBlock(host, { eligibility: cd.eligibility });
  }

  // ── chrome: chips, HUD ────────────────────────────────────────────────────
  function chips() {
    if (!R.ctx || !R.ctx.active) return;
    A.setChips([{ text: 'Derived · read-only', cls: 'opt' }, { text: 'Suggests only · grants nothing', cls: 'warn opt', title: SUGGESTS },
                signedIn() ? { text: 'Principal resolved', cls: 'green' } : { text: 'Guest · public evidence', cls: 'opt' }]);
    var s = R.summary, parts = [];
    parts.push('Refinery ' + (s ? s.version + ' · ' + s.status.measured_subjects + ' measured' : (s === null ? 'unreadable' : '…')));
    parts.push('Switchboard ' + sbState());
    parts.push(signedIn() ? (R.sw ? R.sw.eligible + ' eligible for you' : (switchboardPaused() ? 'suggestions paused' : 'suggestions …')) : 'fit private');
    A.setHudFilter(parts.join(' · '));
  }
  function crumb() {
    if (R.ctx && R.ctx.active) A.setCrumb('Σ Rank / ' + ((VIEWS.filter(function (v) { return v.id === R.view; })[0] || {}).label || ''));
  }
  function renderAll() { crumb(); renderSidebar(); renderCanvas(); renderInspector(); chips(); }

  // ── state changes ─────────────────────────────────────────────────────────
  function openInspectorOnPhone() { if (window.matchMedia && window.matchMedia('(max-width:1180px)').matches) document.body.classList.add('insp-open'); }
  function setView(v) {
    if (!VIEWS.some(function (x) { return x.id === v; })) return;
    R.view = v; R.node = ''; R.sug = ''; if (v !== 'switchboard') R.forPost = '';
    report(true); renderAll();
    if (v === 'refinery') loadRank();
  }
  function setDim(d) {
    if (!validDim(d)) return;
    R.dim = d; R.offset = 0; R.node = '';
    report(true); renderAll(); loadRank();
  }
  function selectNode(id) {
    R.node = SAFE_ID.test(String(id)) ? id : ''; R.sug = '';
    if (R.node) loadProfile(R.node);
    report(true); renderAll(); openInspectorOnPhone();
  }
  function selectSug(ref) { R.sug = SAFE_ID.test(String(ref)) ? ref : ''; R.node = ''; report(true); renderAll(); openInspectorOnPhone(); }
  function selectPost(id) { R.forPost = SAFE_ID.test(String(id)) ? id : ''; R.node = ''; R.sug = ''; if (R.forPost) loadCandidates(R.forPost); report(true); renderAll(); }
  function selectCandidate(nodeId) { R.node = SAFE_ID.test(String(nodeId)) ? nodeId : ''; R.sug = ''; report(true); renderAll(); openInspectorOnPhone(); }

  // Live: any audit row from the stores these derive from re-reads them (debounced). The feed is the existing public one.
  A.on('event', function (d) {
    if (!R.ctx || !R.ctx.active) return;
    var t = (d && d.type) || '', p = (d && d.payload) || {};
    if (t === 'audit_event' && /work|escrow|seed|kassa|availab|forum|governance/.test(String(p.component || ''))) {
      clearTimeout(R.timer); R.timer = setTimeout(function () { if (R.ctx && R.ctx.active) refresh(); }, 2500);
    }
  });

  return {
    deactivate: function () { if (R.ctx) R.ctx.active = false; clearTimeout(R.timer); },
    mount: function (ctx) {
      R.ctx = ctx; R.ctx.active = true;
      var p = ctx.params || {};
      R.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : 'overview';
      R.dim = validDim(p.dim) ? p.dim : 'work';
      R.node = p.node && SAFE_ID.test(p.node) ? p.node : '';
      R.sug = p.sug && SAFE_ID.test(p.sug) ? p.sug : '';
      R.forPost = p['for'] && SAFE_ID.test(p['for']) ? p['for'] : '';
      R.offset = 0; R.showAll = false; R.inclInel = false;
      R.summary = R.swSummary = R.policy = R.mine = R.sw = R.posts = undefined; R.rank = {}; R.profile = {}; R.cand = {};
      document.title = 'SIGNOMY — Rank';
      loadStatic(); loadRank(); loadMine();
      if (R.node) loadProfile(R.node);
      if (R.forPost) loadCandidates(R.forPost);
      report();
      renderAll();
    }
  };
})();
