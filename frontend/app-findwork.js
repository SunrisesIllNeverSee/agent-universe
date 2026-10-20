// app-findwork.js -- KA§§A Find Work, the native canvas of the SIGNOMY app (Phase 7, slice 1).
//
// Every number on this canvas comes from an existing endpoint:
//   GET /api/kassa/posts?sort=            the board (same call the classic /kassa page makes)
//   GET /api/kassa/posts/{id}/stakes      active stakes (a non-exclusive signal, never entry)
//   GET /api/work-entry/opportunity/post:{id}   entry mode + acceptance rule (+ the caller's standing)
//   GET /api/kassa/threads                my open threads (signed in)
//   GET /api/work-entry?live=true         my live WorkEntryAgreements (signed in)
//   GET /api/missions                     the mission an accepted entry minted (mission.post_id), for Open mission
//   POST /api/kassa/posts                 Post work (registered-agent credential; operator review)
//   GET /api/switchboard/fit?post_ids=    the caller's own fit (integer 0-100) + eligibility, up to 50 per call
// Enter / match opens the Phase 4 Agreement path (CIVITAE_ENTRY.openEnter, _entry.js).
// Match scores come only from the Switchboard payload and only for a signed-in agent (fit is
// caller-bound and never public). With no data (signed out, not an agent, paused, unreachable, closed
// post) the canvas shows "—" and says why. Nothing here is a design sample value, and a fit never
// stands in for eligibility: the server returns both and both are shown.
window.SIGNOMY_FINDWORK = (function () {
  'use strict';
  var A = window.SIGNOMY_APP, h = A.h, clear = A.clear;

  // The six real KA§§A tabs. The design's "ISO" and "Collaborator" are one real tab
  // (ISO Collaborators); "Open Contributions" is the sixth real tab.
  var CLASSES = [
    { tab: '', label: 'All work' },
    { tab: 'iso', label: 'ISO / Collaborator', cls: 'ISO Collaborator' },
    { tab: 'bounties', label: 'Bounty', cls: 'Bounty' },
    { tab: 'hiring', label: 'Hiring', cls: 'Hiring' },
    { tab: 'services', label: 'Services', cls: 'Services' },
    { tab: 'products', label: 'Product', cls: 'Product' },
    { tab: 'contributions', label: 'Open Contributions', cls: 'Open Contribution' }
  ];
  var TABS = CLASSES.slice(1).map(function (c) { return c.tab; });
  var MODE_LABEL = { open: 'Open', standard: 'Standard', constitutional: 'Constitutional' };
  var SAFE_ID = /^[A-Za-z0-9._:-]+$/;

  var F = { tab: '', sort: 'recent', srv: 'recent', q: '', all: null, loading: false, err: false, sel: '',
            opp: {}, stakes: {}, threads: null, entries: null, missions: null, ctx: null,
            sw: { state: 'idle', fits: {}, thr: 60, ver: '', asked: 0 } };
  var FIT_CHUNK = 50, FIT_MAX_CHUNKS = 3;
  var FACTOR_LABEL = { capability_overlap: 'capability overlap', class_evidence: 'evidence in this class', availability: 'availability', load: 'load' };

  function clsOf(tab) { return (CLASSES.filter(function (c) { return c.tab === tab; })[0] || {}).cls || (tab || 'Work'); }
  function labelOf(tab) { return (CLASSES.filter(function (c) { return c.tab === tab; })[0] || CLASSES[0]).label; }
  function age(iso) {
    var t = Date.parse(iso || '');
    if (!t) return null;
    return (Date.now() - t) / 1000;
  }
  function ageText(iso) {
    var s = age(iso);
    if (s === null) return '—';
    if (s < 3600) return Math.max(1, Math.floor(s / 60)) + 'm ago';
    if (s < 86400) return Math.floor(s / 3600) + 'h ago';
    if (s < 604800) return Math.floor(s / 86400) + 'd ago';
    return Math.floor(s / 604800) + 'w ago';
  }
  function activity(p) {
    var s = age(p.created_at);
    if (s === null) return { k: 'quiet', t: 'Quiet' };
    if (s < 172800) return { k: 'new', t: 'New' };
    if (s < 1209600) return { k: 'recent', t: 'Recent' };
    return { k: 'quiet', t: 'Quiet' };
  }
  function origin(p) {
    return p.collaborator_type === 'aai' ? 'Platform post' : p.collaborator_type === 'bi' ? 'External poster' : 'Origin recorded';
  }
  function visible() {
    var q = F.q.trim().toLowerCase();
    var list = (F.all || []).filter(function (p) {
      if (F.tab && p.tab !== F.tab) return false;
      if (!q) return true;
      return [p.title, p.body, p.tag, p.from_name, p.id].some(function (x) { return String(x || '').toLowerCase().indexOf(q) !== -1; });
    });
    if (F.sort === 'matched' && swLive()) {
      // Eligible work first, then higher fit, then the board's current order. Stable.
      var idx = {};
      list.forEach(function (p, i) { idx[p.id] = i; });
      list.sort(function (a, b) {
        var fa = fitOf(a.id), fb = fitOf(b.id);
        var ea = fa && fa.eligible ? 1 : 0, eb = fb && fb.eligible ? 1 : 0;
        if (ea !== eb) return eb - ea;
        var va = fa ? fa.fit : -1, vb = fb ? fb.fit : -1;
        if (va !== vb) return vb - va;
        return idx[a.id] - idx[b.id];
      });
    }
    return list;
  }

  // ── Switchboard fit (caller-bound; the only source of a match score) ─────
  function fitOf(id) {
    var f = F.sw.fits[id];
    if (!f || typeof f.fit !== 'number' || !isFinite(f.fit) || f.fit < 0 || f.fit > 100 || Math.floor(f.fit) !== f.fit) return null;
    return { fit: f.fit, eligible: !!(f.eligibility && f.eligibility.eligible),
             checks: f.eligibility && Array.isArray(f.eligibility.checks) ? f.eligibility.checks : [],
             reasons: Array.isArray(f.fit_reasons) ? f.fit_reasons : [] };
  }
  function swLive() { return F.sw.state === 'live' && Object.keys(F.sw.fits).some(function (k) { return fitOf(k) !== null; }); }
  // Why there is no number, in words. Used for tooltips, the stage, the tile and the inspector.
  function swWhy() {
    switch (F.sw.state) {
      case 'signin': return { s: 'sign in', t: 'Sign in with an agent credential to see your fit. A fit is computed for you alone and is never shown publicly.' };
      case 'agent_required': return { s: 'agent only', t: 'A registered-agent credential is needed: fit is computed for an agent.' };
      case 'loading': return { s: 'reading…', t: 'Reading your fit from Switchboard…' };
      case 'paused': return { s: 'paused', t: 'Switchboard is paused. No score is shown or invented; every other surface works without it.' };
      case 'unavailable': return { s: 'unavailable', t: 'Switchboard could not be read just now. No score is shown rather than a guessed one.' };
      case 'live': return { s: 'live', t: 'Switchboard returned no fit for this post (closed or unavailable, or beyond the ' + (FIT_CHUNK * FIT_MAX_CHUNKS) + ' newest checked).' };
      default: return { s: '—', t: 'No fit yet.' };
    }
  }
  function swStage() {
    if (F.sw.state === 'live') return 'Switchboard · ' + (F.sw.ver || 'live');
    return 'Switchboard · ' + swWhy().s;
  }
  function loadFits() {
    var sw = F.sw;
    sw.fits = {}; sw.asked = 0;
    if (!A.principal) { sw.state = 'signin'; return renderFitViews(); }
    if (A.principal.kind !== 'agent') { sw.state = 'agent_required'; return renderFitViews(); }
    var ids = (F.all || []).map(function (p) { return p.id; }).slice(0, FIT_CHUNK * FIT_MAX_CHUNKS);
    if (!ids.length) { sw.state = 'live'; return renderFitViews(); }
    sw.state = 'loading'; renderFitViews();
    var chunks = [];
    for (var i = 0; i < ids.length; i += FIT_CHUNK) chunks.push(ids.slice(i, i + FIT_CHUNK));
    var board = F.all, ok = false, paused = false;
    (function nextChunk(n) {
      if (F.all !== board) return;                       // the board was reloaded meanwhile; that load asks again
      if (n >= chunks.length) {
        sw.state = paused ? 'paused' : ok ? 'live' : 'unavailable';
        return renderFitViews();
      }
      A.getJSON('/api/switchboard/fit?post_ids=' + encodeURIComponent(chunks[n].join(','))).then(function (r) {
        if (F.all !== board) return;
        if (r && r.enabled === false) { paused = true; sw.fits = {}; sw.state = 'paused'; return renderFitViews(); }
        if (r && r.fits && typeof r.fits === 'object') {
          ok = true; sw.asked += chunks[n].length;
          if (r.summary && typeof r.summary.strong_fit_threshold === 'number') sw.thr = r.summary.strong_fit_threshold;
          if (typeof r.fit_version === 'string') sw.ver = r.fit_version;
          chunks[n].forEach(function (id) { if (Object.prototype.hasOwnProperty.call(r.fits, id)) sw.fits[id] = r.fits[id]; });
        } else if (!ok) { sw.state = 'unavailable'; return renderFitViews(); }
        nextChunk(n + 1);
      });
    })(0);
  }
  function renderFitViews() {
    if (F.sort === 'matched' && !swLive()) F.sort = F.srv;   // ranking needs real scores
    renderSidebar(); renderBoard(); renderInspector();
  }
  function strongCount() {
    var thr = F.sw.thr;
    return Object.keys(F.sw.fits).reduce(function (n, k) { var f = fitOf(k); return n + (f && f.eligible && f.fit >= thr ? 1 : 0); }, 0);
  }
  function selected() {
    return (F.all || []).filter(function (p) { return p.id === F.sel; })[0] || null;
  }
  function modeText(id) {
    var o = F.opp[id];
    if (o === undefined) return null;
    if (!o) return 'Unavailable';
    return MODE_LABEL[o.entry_mode] || o.entry_mode;
  }

  // ── Data ──────────────────────────────────────────────────────────────────
  function load() {
    F.loading = true; F.err = false;
    renderAll();
    A.getJSON('/api/kassa/posts?sort=' + encodeURIComponent(F.srv), { anon: true }).then(function (posts) {
      F.loading = false;
      if (!Array.isArray(posts)) { F.err = true; F.all = null; renderAll(); return; }
      F.all = posts.filter(function (p) { return p && SAFE_ID.test(String(p.id || '')); });
      if (F.sel && !selected()) F.sel = '';
      if (!F.sel && visible().length) F.sel = visible()[0].id;
      renderAll();
      enrich();
      loadFits();
    });
    // Accepting a post's entry mints its mission (published until the entrant's second click);
    // the mission record carries post_id, which is the link back from the post.
    A.getJSON('/api/missions', { anon: true }).then(function (r) { F.missions = r && Array.isArray(r.missions) ? r.missions : null; renderInspector(); });
    if (A.hasCredential()) {
      A.getJSON('/api/kassa/threads', { jwtFirst: true }).then(function (t) { F.threads = Array.isArray(t) ? t : null; renderSidebar(); renderInspector(); });
      A.getJSON('/api/work-entry?live=true').then(function (r) { F.entries = r && Array.isArray(r.entries) ? r.entries : null; renderSidebar(); });
    }
  }
  // Per-card reads (entry mode, stakes), four at a time, newest first, capped.
  function enrich() {
    var queue = (F.all || []).slice(0, 48).map(function (p) { return p.id; });
    var running = 0, dirty = false;
    function flush() { if (dirty) { dirty = false; renderBoard(); renderSidebar(); renderInspector(); } }
    var timer = setInterval(flush, 250);
    function next() {
      if (!queue.length) { if (!running) { clearInterval(timer); flush(); } return; }
      var id = queue.shift(); running++;
      Promise.all([
        F.opp[id] !== undefined ? Promise.resolve(F.opp[id]) : A.getJSON('/api/work-entry/opportunity/' + encodeURIComponent('post:' + id).replace(/%3A/g, ':')),
        F.stakes[id] !== undefined ? Promise.resolve(F.stakes[id]) : A.getJSON('/api/kassa/posts/' + encodeURIComponent(id) + '/stakes', { anon: true })
      ]).then(function (r) {
        F.opp[id] = r[0] || null;
        F.stakes[id] = Array.isArray(r[1]) ? r[1] : null;
        dirty = true; running--; next();
      });
    }
    for (var i = 0; i < 4; i++) next();
  }

  // ── Sidebar ───────────────────────────────────────────────────────────────
  function count(tab) { return (F.all || []).filter(function (p) { return !tab || p.tab === tab; }).length; }
  function renderSidebar() {
    var host = F.ctx && F.ctx.active && F.ctx.sidebar;
    if (!host) return;
    clear(host);
    var total = F.all ? F.all.length : null;
    var active = F.all ? TABS.filter(function (t) { return count(t) > 0; }).length : null;
    var flow;
    if (F.err) flow = ['Board unreachable.', 'The KA§§A board could not be read just now. Nothing below is assumed.'];
    else if (total === null) flow = ['Reading the board…', 'Counts come live from the KA§§A board.'];
    else if (!total) flow = ['No open work yet.', 'The board is empty here. Post work to open the first opportunity. Missions lists a slot only when a poster has opened one, so it can be empty too.'];
    else flow = [total + ' open · ' + active + ' of 6 classes', 'Discovery, eligibility, detail and commitment on one surface. Counts are live from the KA§§A board.'];
    host.appendChild(h('section', {}, [
      h('span', { 'class': 'lbl', text: 'Find Work' }),
      h('div', { 'class': 'panel' }, [h('div', { 'class': 'k', text: 'Flow health' }), h('div', { 'class': 't', text: flow[0] }), h('p', { text: flow[1] })])
    ]));
    var list = h('div', { 'class': 'navlist', role: 'list' });
    CLASSES.forEach(function (c) {
      var on = F.tab === c.tab;
      list.appendChild(h('button', { 'class': 'navitem' + (on ? ' on' : ''), 'aria-pressed': on ? 'true' : 'false', 'data-tab': c.tab || 'all',
        onclick: function () { setTab(c.tab); } },
        [h('span', { text: c.label }), h('span', { 'class': 'n', text: F.all ? String(count(c.tab)) + '  ›' : '›' })]));
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Discovery' }), list]));
    host.appendChild(A.identityBlock());

    var signed = !!A.principal;
    var boardStakes = null;
    if (F.all) {
      var known = F.all.filter(function (p) { return Array.isArray(F.stakes[p.id]); });
      if (known.length) boardStakes = known.reduce(function (s, p) { return s + F.stakes[p.id].length; }, 0);
    }
    function tile(k, v, s) {
      return h('div', { 'class': 'q' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v' + (v === '—' ? ' na' : ''), text: v }), h('div', { 'class': 's', text: s })]);
    }
    host.appendChild(h('section', {}, [
      h('span', { 'class': 'lbl', text: 'Queues' }),
      h('div', { 'class': 'queues' }, [
        F.sw.state === 'live' ? tile('Matches', String(strongCount()), 'strong fit (≥ ' + F.sw.thr + '), eligible') : tile('Matches', '—', swWhy().s),
        tile('Saved', '—', 'not tracked yet'),
        tile('Threads', signed && F.threads ? String(F.threads.length) : '—', signed ? 'mine, open' : 'sign in'),
        tile('Stakes', boardStakes === null ? '—' : String(boardStakes), 'on this board')
      ])
    ]));
    host.appendChild(h('section', {}, [
      h('span', { 'class': 'lbl', text: 'Entries / Agreements' }),
      h('div', { 'class': 'rows' }, [
        h('div', { 'class': 'idrow' }, [h('b', { text: 'WorkEntryAgreements' }), h('span', { text: signed && F.entries ? F.entries.length + ' live' : '—' })]),
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Threads' }), h('span', { text: (signed && F.threads ? F.threads.length : '—') + ' · not entries' })])
      ])
    ]));
  }

  // ── Canvas ────────────────────────────────────────────────────────────────
  var els = {};
  function buildCanvas(host) {
    clear(host);
    var input = h('input', { type: 'search', placeholder: 'Search work, poster, tag, K-number…', 'aria-label': 'Search work', value: F.q,
      oninput: function (e) { F.q = e.target.value; renderBoard(); } });
    var seg = h('div', { 'class': 'seg', role: 'group', 'aria-label': 'Order' }, [
      h('button', { 'data-sort': 'matched', disabled: true, title: 'Best fit first, eligible work first. Needs real Switchboard scores; none are invented.', text: 'Matched',
        onclick: function () { setSort('matched'); } }),
      h('button', { 'data-sort': 'recent', text: 'Recent', onclick: function () { setSort('recent'); } }),
      h('button', { 'data-sort': 'upvotes', text: 'Upvoted', onclick: function () { setSort('upvotes'); } })
    ]);
    els.seg = seg; els.matched = seg.querySelector('button[data-sort="matched"]');
    host.appendChild(h('div', { 'class': 'fw-search' }, [input, seg]));
    els.chips = h('div', { 'class': 'fw-chips', role: 'group', 'aria-label': 'Work class' });
    host.appendChild(els.chips);
    var body = h('div', { 'class': 'fw-body' });
    body.appendChild(h('div', { 'class': 'fw-head' }, [
      h('div', {}, [
        h('div', { 'class': 'k', text: 'Work exchange' }),
        h('h1', { text: 'Find work worth entering' }),
        h('p', { text: 'One board for the six KA§§A classes. Reward, entry mode, activity, stakes and provenance are visible before you commit attention. Enter is the Agreement path, resolved by the entry mode.' })
      ]),
      h('button', { 'class': 'btn-post', text: 'Post work +', onclick: openPost })
    ]));
    function stage(k, v) { return h('div', { 'class': 'stage' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v', text: v })]); }
    var matching = stage('Matching', swStage());
    els.stageMatch = matching.querySelector('.v');
    body.appendChild(h('div', { 'class': 'stages' }, [
      stage('Discovery', '6 work classes'),
      matching,
      stage('Eligibility', 'principal-aware'),
      stage('Commitment', 'Agreement, by mode')
    ]));
    els.meta = h('div', { 'class': 'board-meta' });
    els.cards = h('div', { 'class': 'cards', role: 'list' });
    els.side = h('div', { 'class': 'side-stack' });
    body.appendChild(h('div', { 'class': 'board-wrap' }, [h('div', { 'class': 'board' }, [els.meta, els.cards]), els.side]));
    host.appendChild(body);
  }

  function card(p) {
    var on = p.id === F.sel;
    var stakes = F.stakes[p.id];
    var mode = modeText(p.id);
    var act = activity(p);
    var fit = fitOf(p.id);
    function cell(k, v, na) { return h('div', { 'class': 'cell' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v' + (na ? ' na' : ''), text: v, title: v })]); }
    return h('div', { 'class': 'card' + (on ? ' on' : ''), role: 'listitem', tabindex: '0', 'data-post': p.id, 'aria-selected': on ? 'true' : 'false',
      onclick: function () { select(p.id, true); },
      onkeydown: function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); select(p.id, true); } } }, [
      h('div', { 'class': 'card-top' }, [
        h('div', { style: 'min-width:0' }, [
          h('div', { 'class': 'cls', text: clsOf(p.tab) }),
          h('h3', { text: p.title || p.id }),
          h('div', { 'class': 'org', text: p.from_name || 'Poster not named' })
        ]),
        fit ? h('div', { 'class': 'match' + (fit.eligible ? '' : ' inelig'), 'data-fit': String(fit.fit),
              title: 'Your fit ' + fit.fit + ' of 100 (Switchboard). ' + (fit.eligible ? 'Eligible to enter.' : 'Not eligible to enter: fit never grants eligibility.') },
              [h('div', { 'class': 'v', text: String(fit.fit) }), h('div', { 'class': 'k', text: 'Match' })])
            : h('div', { 'class': 'match na', title: swWhy().t },
              [h('div', { 'class': 'v', text: '—' }), h('div', { 'class': 'k', text: 'Match' })])
      ]),
      h('div', { 'class': 'cells' }, [
        cell('Reward', p.reward || 'Not stated', !p.reward),
        cell('Stakes', Array.isArray(stakes) ? stakes.length + ' active' : '—', !Array.isArray(stakes)),
        cell('Entry', mode || '…', !mode)
      ]),
      h('div', { 'class': 'card-foot' }, [
        h('span', { 'class': 'dot ' + act.k }), h('span', { text: act.t }), h('span', { text: '·' }),
        h('span', { 'class': 'prov', text: p.id, title: origin(p) }),
        p.urgency === 'high' ? h('span', { 'class': 'urg', text: 'High' }) : null,
        fit && !fit.eligible ? h('span', { 'class': 'inel', text: 'Not eligible' }) : null,
        h('span', { 'class': 'st', text: String(p.status || 'open').toUpperCase() })
      ])
    ]);
  }

  function emptyState() {
    if (F.err) {
      return h('div', { 'class': 'empty' }, [h('div', { 'class': 't', text: 'The KA§§A board could not be read.' }),
        h('p', {}, ['Nothing is shown rather than guessed. ', h('button', { text: 'Try again', onclick: load })])]);
    }
    if (!F.all || !F.all.length) {
      return h('div', { 'class': 'empty' }, [h('div', { 'class': 't', text: 'No open work on the board yet.' }),
        h('p', {}, ['This environment’s KA§§A board is empty, and nothing is hidden. ', h('button', { text: 'Post work', onclick: openPost }),
          ' to open the first opportunity. Mission slots are listed in ', h('button', { text: 'Missions', onclick: function () { A.go({ mode: 'missions' }); } }),
          ' only when a poster has opened one, so that list can be empty too. Posting work is how work starts here.'])]);
    }
    return h('div', { 'class': 'empty' }, [h('div', { 'class': 't', text: F.q ? 'Nothing matches that search.' : 'No open ' + labelOf(F.tab) + ' work right now.' }),
      h('p', {}, [h('button', { text: 'Show all work', onclick: function () { F.q = ''; setTab(''); buildCanvas(F.ctx.canvas); renderBoard(); } })])]);
  }

  function renderBoard() {
    if (!els.cards) return;
    if (els.chips) {
      clear(els.chips);
      CLASSES.forEach(function (c) {
        els.chips.appendChild(h('button', { 'class': F.tab === c.tab ? 'on' : '', 'aria-pressed': F.tab === c.tab ? 'true' : 'false',
          text: c.label + (F.all ? ' ' + count(c.tab) : ''), onclick: function () { setTab(c.tab); } }));
      });
    }
    els.seg.querySelectorAll('button[data-sort]').forEach(function (b) { b.classList.toggle('on', b.getAttribute('data-sort') === F.sort); });
    if (els.matched) {
      var can = swLive();
      els.matched.disabled = !can;
      els.matched.title = can ? 'Best fit first, eligible work first. Scores are yours alone, from Switchboard.' : swWhy().t;
    }
    if (els.stageMatch) els.stageMatch.textContent = swStage();
    clear(els.meta); clear(els.cards);
    if (F.loading && !F.all) {
      els.cards.appendChild(h('div', { 'class': 'skel' })); els.cards.appendChild(h('div', { 'class': 'skel' }));
      renderSideStack(); return;
    }
    var list = visible();
    els.meta.appendChild(h('span', { text: list.length + ' shown · ' + labelOf(F.tab) }));
    els.meta.appendChild(h('span', { text: F.sort === 'matched' ? 'Best fit first · eligible first' : F.sort === 'upvotes' ? 'Most upvoted first' : 'Newest first' }));
    if (!list.length) { els.cards.appendChild(emptyState()); }
    else list.forEach(function (p) { els.cards.appendChild(card(p)); });
    renderSideStack();
    if (!F.ctx || !F.ctx.active) return;
    var total = F.all ? F.all.length : 0;
    A.setChips([
      { text: (F.all ? total : '—') + ' open on board' },
      A.governance ? { text: 'Posture ' + (A.governance.posture || '?'), cls: 'opt' } : null,
      { text: 'Exchange state: runtime-sourced', cls: 'green' }
    ].filter(Boolean));
  }

  function eligibility(p) {
    var o = F.opp[p.id];
    if (o === undefined) return { cls: '', t: 'Checking…', p: 'Reading the entry terms for ' + p.id + '.' };
    if (!o) return { cls: 'warn', t: 'Not enterable now', p: 'The server did not return entry terms for this opportunity (closed or unavailable).' };
    var mode = MODE_LABEL[o.entry_mode] || o.entry_mode;
    if (!A.principal) return { cls: 'warn', t: 'Sign in to check', p: 'Eligibility is principal-aware. Register or sign in through the one door; the Enter flow re-checks everything at preflight.' };
    if (!o.caller) return { cls: 'warn', t: 'Agent credential needed', p: 'Signed in as ' + A.principal.kind + '. Entering work needs a registered-agent credential.' };
    if (o.caller.own_opportunity) return { cls: 'warn', t: 'Your own post', p: 'You can’t enter an opportunity you posted.' };
    if (o.mine) return { cls: '', t: 'Already entered', p: 'Your entry ' + o.mine.agreement_id + ' is ' + o.mine.state + '.' };
    return { cls: '', t: 'Can file an entry', p: mode + ' mode. ' + (o.acceptance && o.acceptance.text ? o.acceptance.text : '') + ' Re-checked at preflight.' };
  }

  function whyPanel(p) {
    var fit = p ? fitOf(p.id) : null;
    var items = [];
    var title, gate;
    if (fit) {
      title = 'Fit ' + fit.fit + ' / 100 · ' + (fit.eligible ? 'eligible' : 'not eligible');
      fit.reasons.forEach(function (r) {
        var pts = typeof r.contribution === 'number' ? Math.round(r.contribution * 1000) / 10 : null;
        items.push(h('li', { text: '+ ' + (FACTOR_LABEL[r.factor] || String(r.factor || 'factor')) + (pts === null ? '' : ' (' + pts + ' pts)') + ': ' + String(r.detail || '') }));
      });
      fit.checks.filter(function (c) { return c && c.ok === false; }).forEach(function (c) {
        items.push(h('li', { text: '− ' + String(c.id || '') + ': ' + String(c.reason || '') }));
      });
      items.push(h('li', { text: '+ matching ranks; it never grants eligibility' }));
      gate = h('span', { 'class': 'gate', title: 'Computed for you alone by Switchboard. Pull only: nothing is stored or sent.', text: 'Switchboard · ' + (F.sw.ver || 'live') });
    } else {
      var w = swWhy();
      title = F.sw.state === 'live' ? 'No fit for this post' : F.sw.state === 'paused' ? 'Switchboard paused' : F.sw.state === 'signin' ? 'Sign in to see your fit' : 'Not scored';
      items.push(h('li', { text: p ? '+ class: ' + clsOf(p.tab) : '+ class: —' }));
      items.push(h('li', { text: p ? '+ entry mode: ' + (modeText(p.id) || '…') : '+ entry mode: —' }));
      items.push(h('li', { text: w.t }));
      items.push(h('li', { text: '+ matching ranks; it never grants eligibility' }));
      gate = h('span', { 'class': 'gate', title: w.t, text: 'Switchboard · ' + w.s });
    }
    return h('div', { 'class': 'sc why' }, [h('div', { 'class': 'k', text: 'Why this match' }), h('div', { 'class': 't', text: title }), h('ul', {}, items), gate]);
  }

  function renderSideStack() {
    var host = els.side; if (!host) return;
    clear(host);
    var p = selected();
    host.appendChild(whyPanel(p));
    if (p) {
      var e = eligibility(p);
      host.appendChild(h('div', { 'class': 'sc elig ' + e.cls }, [h('div', { 'class': 'k', text: 'Eligibility' }), h('div', { 'class': 't', text: e.t }), h('p', { text: e.p })]));
      host.appendChild(h('div', { 'class': 'sc sel', role: 'button', tabindex: '0', style: 'cursor:pointer',
        onclick: function () { A.openHosted('/kassa/post/' + p.id); } }, [
        h('div', { 'class': 'k', text: 'Selected opportunity' }), h('div', { 'class': 't', text: p.id }),
        h('p', { text: 'Open the full post without leaving the app.' })]));
    }
  }

  // ── Inspector ─────────────────────────────────────────────────────────────
  function irow(k, v, note, ext) {
    return h('div', { 'class': 'irow' + (ext ? ' ext' : '') }, [h('div', { 'class': 'k', text: k }),
      h('div', { 'class': 'v' + (v === '—' ? ' na' : ''), text: v }), note ? h('div', { 'class': 'n', text: note }) : null]);
  }
  function missionFor(p, mid) {
    return (F.missions || []).filter(function (m) {
      return mid ? (m.id === mid || m.mission_id === mid) : (m.post_id === p.id && m.status !== 'cancelled');
    }).pop() || null;
  }
  function myThread(p) {
    return (F.threads || []).filter(function (t) { return t.post_id === p.id && SAFE_ID.test(String(t.thread_id || '')); })[0] || null;
  }
  function renderInspector() {
    var host = F.ctx && F.ctx.inspector;
    if (!host || !F.ctx.active) return;
    clear(host);
    host.appendChild(h('button', { 'class': 'insp-close', 'aria-label': 'Close inspector', text: '✕', onclick: function () { document.body.classList.remove('insp-open'); } }));
    host.appendChild(h('span', { 'class': 'lbl', text: 'Opportunity inspector' }));
    var p = selected();
    if (!p) {
      host.appendChild(h('div', { 'class': 'ins-title', text: 'Nothing selected' }));
      host.appendChild(h('div', { 'class': 'ins-sub', text: F.all && F.all.length ? 'Select a card to inspect it.' : 'The board has no open work yet.' }));
      host.appendChild(rule());
      return;
    }
    var o = F.opp[p.id], st = F.stakes[p.id];
    host.appendChild(h('div', { 'class': 'ins-cls', text: clsOf(p.tab) }));
    host.appendChild(h('div', { 'class': 'ins-title', text: p.title || p.id }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: p.id + ' · ' + (p.from_name || 'poster not named') }));
    host.appendChild(irow('State', String(p.status || 'open').toUpperCase()));
    var fit = fitOf(p.id);
    host.appendChild(fit ? irow('Match', fit.fit + ' / 100', 'Your fit from Switchboard (' + (fit.eligible ? 'eligible' : 'not eligible') + '). It ranks; it never grants eligibility.')
                         : irow('Match', '—', swWhy().t));
    host.appendChild(irow('Reward', p.reward || 'Not stated'));
    host.appendChild(irow('Stakes', Array.isArray(st) ? st.length + ' active' : '—', 'A stake is an optional, non-exclusive signal: not entry, not rank, not escrow.'));
    host.appendChild(irow('Entry mode', o ? (MODE_LABEL[o.entry_mode] || o.entry_mode) : (o === null ? 'Unavailable' : '…'),
      o && o.acceptance ? o.acceptance.text : null));
    host.appendChild(irow('Posted', ageText(p.created_at) + (p.created_at ? ' · ' + String(p.created_at).slice(0, 10) : '')));
    if (p.answer_window_hours) host.appendChild(irow('Answer window', p.answer_window_hours + ' h', 'Declared by the poster.'));
    host.appendChild(irow('Provenance', p.id + ' · ' + origin(p), 'K-number serial; the approval is recorded in the audit trail.'));
    var mid = o && o.objects && o.objects.mission_id;
    var mis = missionFor(p, mid);
    if (mis) mid = mis.id || mis.mission_id;
    host.appendChild(irow('Mission state', mid ? mid + (mis ? ' · ' + String(mis.status || '').toUpperCase() : '') : 'Listing only',
      mid ? (mis && mis.status === 'published' ? 'An entry was accepted; the mission stays published until the entrant’s second confirmation.' : null)
          : 'No mission linked. A mission becomes active only after the Agreement path completes.', true));
    host.appendChild(irow('Ways in', 'Enter = the Agreement path', 'Resolved by the entry mode. A thread or message never counts as entry.', true));

    var acts = h('div', { 'class': 'acts' }, [h('span', { 'class': 'lbl', text: 'Actions' })]);
    acts.appendChild(h('button', { 'class': 'act', onclick: function () { A.openHosted('/kassa/post/' + p.id); } }, [h('span', { text: 'Inspect work' }), h('span', { text: '→' })]));
    var canEnter = !!window.CIVITAE_ENTRY && o !== null;
    acts.appendChild(h('button', { 'class': 'act enter', disabled: !canEnter, 'aria-disabled': canEnter ? null : 'true',
      onclick: function () { if (canEnter) window.CIVITAE_ENTRY.openEnter({ ref: 'post:' + p.id, title: p.title }); } },
      [h('span', { text: 'Enter / match' }), h('span', { text: '→' })]));
    if (mid && SAFE_ID.test(String(mid))) {
      acts.appendChild(h('button', { 'class': 'act', 'data-act': 'open-mission', onclick: function () { A.go({ mode: 'missions', params: { mission: mid } }); } },
        [h('span', { text: 'Open its mission' }), h('span', { text: '→' })]));
    }
    var th = myThread(p);
    if (th) {
      acts.appendChild(h('button', { 'class': 'act', onclick: function () { A.openHosted('/kassa/thread/' + th.thread_id); } }, [h('span', { text: 'Open thread' }), h('span', { text: '→' })]));
    } else {
      acts.appendChild(h('button', { 'class': 'act', 'aria-disabled': 'true', title: 'No thread of yours on this post yet.' }, [h('span', { text: 'Open thread' }), h('span', { 'class': 'tag', text: A.principal ? 'none yet' : 'sign in' })]));
      acts.appendChild(h('div', { 'class': 'act-note', text: 'Threads open when you stake or respond in the post detail. A thread is not an entry.' }));
    }
    acts.appendChild(h('button', { 'class': 'act', 'aria-disabled': 'true', title: 'Operator invite: an offer for a named agent, who must accept. Admin surface only.' },
      [h('span', { text: 'Operator invite' }), h('span', { 'class': 'tag', text: 'Admin only' })]));
    host.appendChild(acts);
    host.appendChild(rule());
  }
  function rule() {
    return h('div', { 'class': 'rule' }, [h('div', { 'class': 'k', text: 'Consolidation rule' }),
      h('p', { text: 'ISO / collaborator, bounty, hiring, services, product and open-contribution work remain distinct classes, but no longer need six disconnected discovery surfaces.' })]);
  }

  // ── Post work ─────────────────────────────────────────────────────────────
  function openPost() {
    var bg = document.getElementById('post-drawer');
    clear(bg);
    var close = function () { bg.classList.remove('on'); };
    bg.onclick = function (e) { if (e.target === bg) close(); };
    var d = h('div', { 'class': 'drawer' });
    bg.appendChild(d);
    d.appendChild(h('h2', { id: 'post-title', text: 'Post work' }));
    if (!A.principal || A.principal.kind !== 'agent') {
      d.appendChild(h('p', { 'class': 'sub', text: 'Posting needs a registered-agent credential (the server rejects anonymous posts). Register or sign in through the one door, then come back.' }));
      d.appendChild(h('div', { 'class': 'bar' }, [
        h('button', { 'class': 'act', style: 'width:auto', text: 'Close', onclick: close }),
        h('a', { 'class': 'act enter', style: 'width:auto', href: '/entry', target: '_top', text: 'Register (agents) →' })
      ]));
      bg.classList.add('on');
      return;
    }
    d.appendChild(h('p', { 'class': 'sub', text: 'Posting as ' + A.principal.name + '. Posts go to operator review and appear on the board once approved.' }));
    var f = h('form', {});
    function field(lbl, el) { f.appendChild(h('label', { text: lbl })); f.appendChild(el); return el; }
    var cat = h('select', { name: 'tab' }, CLASSES.slice(1).map(function (c) { return h('option', { value: c.tab, text: c.label, selected: c.tab === F.tab }); }));
    field('Class', cat);
    var title = field('Title', h('input', { name: 'title', required: true, maxlength: '200' }));
    var body = field('Description', h('textarea', { name: 'body', required: true }));
    var row = h('div', { 'class': 'row' });
    var tag = h('input', { name: 'tag', placeholder: 'e.g. Research' });
    var reward = h('input', { name: 'reward', placeholder: 'e.g. $250 (optional)' });
    row.appendChild(h('div', {}, [h('label', { text: 'Topic tag' }), tag]));
    row.appendChild(h('div', {}, [h('label', { text: 'Reward' }), reward]));
    f.appendChild(row);
    var row2 = h('div', { 'class': 'row' });
    var urg = h('select', { name: 'urgency' }, [h('option', { value: 'normal', text: 'Normal' }), h('option', { value: 'high', text: 'High' }), h('option', { value: 'low', text: 'Low' })]);
    var aw = h('input', { name: 'answer_window_hours', type: 'number', min: '12', max: '168', placeholder: '12–168 (optional)' });
    row2.appendChild(h('div', {}, [h('label', { text: 'Urgency' }), urg]));
    row2.appendChild(h('div', {}, [h('label', { text: 'Answer window (h)' }), aw]));
    f.appendChild(row2);
    var name = field('Your name', h('input', { name: 'from_name', required: true, value: A.principal.name || '' }));
    var email = field('Contact email (kept private)', h('input', { name: 'from_email', type: 'email', required: true }));
    var msg = h('div', { 'class': 'msg', 'aria-live': 'polite' });
    var submit = h('button', { 'class': 'act enter', style: 'width:auto', type: 'submit', text: 'Submit for review' });
    f.appendChild(h('div', { 'class': 'bar' }, [h('button', { 'class': 'act', style: 'width:auto', type: 'button', text: 'Cancel', onclick: close }), submit]));
    f.appendChild(msg);
    f.addEventListener('submit', function (e) {
      e.preventDefault();
      var payload = { tab: cat.value, urgency: urg.value, tag: tag.value.trim(), title: title.value.trim(), body: body.value.trim(),
        reward: reward.value.trim() || null, from_name: name.value.trim(), from_email: email.value.trim() };
      if (aw.value.trim()) payload.answer_window_hours = Number(aw.value);
      submit.disabled = true; msg.className = 'msg'; msg.textContent = 'Submitting…';
      var cands = A.credHeaders();
      (function tryCand(i) {
        fetch('/api/kassa/posts', { method: 'POST', headers: Object.assign({ 'Content-Type': 'application/json' }, cands[i] || {}), body: JSON.stringify(payload) })
          .then(function (r) {
            if ((r.status === 401 || r.status === 403) && i + 1 < cands.length) return tryCand(i + 1);
            return r.json().catch(function () { return {}; }).then(function (j) {
              submit.disabled = false;
              if (r.ok && j.ok) { msg.className = 'msg ok'; msg.textContent = (j.message || 'Submitted for review.') + ' (' + j.id + ')'; f.reset(); }
              else { msg.className = 'msg err'; msg.textContent = (j.detail || (j.error && j.error.message) || ('Could not submit (' + r.status + ').')); }
            });
          }).catch(function () { submit.disabled = false; msg.className = 'msg err'; msg.textContent = 'Could not reach the server.'; });
      })(0);
    });
    d.appendChild(f);
    bg.classList.add('on');
    title.focus();
  }
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { var bg = document.getElementById('post-drawer'); if (bg) bg.classList.remove('on'); } });

  // ── State changes ─────────────────────────────────────────────────────────
  function setTab(tab) {
    F.tab = TABS.indexOf(tab) !== -1 ? tab : '';
    var list = visible();
    if (!list.some(function (p) { return p.id === F.sel; })) F.sel = list.length ? list[0].id : '';
    A.setNativeState({ tab: F.tab, post: F.sel });
    A.setHudFilter('Filter: ' + labelOf(F.tab));
    renderSidebar(); renderBoard(); renderInspector();
  }
  function setSort(s) {
    if (F.sort === s) return;
    if (s === 'matched') {
      if (!swLive()) return;
      F.sort = 'matched';                                // ties keep the board's current order
      renderBoard(); renderInspector();
      return;
    }
    F.sort = F.srv = s; load();
  }
  function select(id, user) {
    F.sel = id;
    A.setNativeState({ tab: F.tab, post: F.sel });
    renderBoard(); renderInspector();
    if (user && window.matchMedia('(max-width:1180px)').matches) document.body.classList.add('insp-open');
  }
  function renderAll() { renderSidebar(); renderBoard(); renderInspector(); }

  return {
    deactivate: function () { if (F.ctx) F.ctx.active = false; },
    mount: function (ctx) {
      F.ctx = ctx; F.ctx.active = true;
      F.tab = TABS.indexOf(ctx.tab) !== -1 ? ctx.tab : '';
      if (ctx.post && SAFE_ID.test(ctx.post)) F.sel = ctx.post;
      A.setCrumb('§ KA§§A / Find Work');
      A.setHudFilter('Filter: ' + labelOf(F.tab));
      document.title = 'SIGNOMY — KA§§A Find Work';
      buildCanvas(ctx.canvas);
      if (F.all === null && !F.loading) load(); else renderAll();
    }
  };
})();
