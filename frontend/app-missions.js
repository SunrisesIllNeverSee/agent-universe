// app-missions.js -- Mission Control, the native Missions canvas of the SIGNOMY app (Phase 7, slice 2).
//
// Every value on this canvas comes from an existing endpoint (the same ones /missions uses):
//   GET /api/missions                     the mission records (status: published | active | ended ...)
//   GET /api/slots                        every slot (status: open | reserved | filled), revenue split, entry mode
//   GET /api/missions/{id}                one mission + the Agreements bound to it (server summary, public)
//   GET /api/work-entry/mission/{id}      Agreement receipts + deployments (parties / operator only)
//   GET /api/escrow?mission_id=           the escrow on the mission (its poster / payees / operator only)
//   GET /api/work-entry?live=true         my live entries (signed in)
//   GET /api/audit                        the public audit trail, filtered to this mission (HISTORY + events)
// Fill / enter a slot opens the Phase 4 Agreement path (CIVITAE_ENTRY.openEnter with ref slot:<id>);
// PROGRESS mounts the Phase 4 Mission Control panel (CIVITAE_ENTRY.mountMission). The canvas itself
// never writes. A mission stays PUBLISHED, not active, until the entrant's second confirmation.
// Design sample values (mission ids, rewards, approvals, LIVE counts) are never shown as real.
window.SIGNOMY_MISSIONS = (function () {
  'use strict';
  var A = window.SIGNOMY_APP, h = A.h, clear = A.clear;
  var SAFE_ID = /^[A-Za-z0-9._:-]+$/;
  var VIEWS = [
    { id: 'graph', label: 'Graph' }, { id: 'overview', label: 'Overview' }, { id: 'team', label: 'Team' },
    { id: 'progress', label: 'Progress' }, { id: 'comms', label: 'Comms' }, { id: 'history', label: 'History' }
  ];
  var FILTERS = [
    { id: '', label: 'All' }, { id: 'published', label: 'Published' }, { id: 'active', label: 'Active' },
    { id: 'open', label: 'Open slots' }, { id: 'ended', label: 'Ended' }
  ];
  var MODE_LABEL = { open: 'Open', standard: 'Standard', constitutional: 'Constitutional' };
  var STATE_TEXT = {
    published: 'Published · not active until the entrant’s second confirmation',
    active: 'Active',
    ended: 'Ended',
    completed: 'Completed',
    cancelled: 'Cancelled'
  };

  var M = { missions: null, slots: null, err: false, loading: false, sel: '', slot: '', view: 'graph', filter: '',
            detail: {}, wem: {}, escrow: {}, audit: null, mine: null, ctx: null, hideEvents: false };

  // ── helpers ───────────────────────────────────────────────────────────────
  function midOf(m) { return m.id || m.mission_id; }
  function stateOf(m) { return String((m && m.status) || 'unknown').toLowerCase(); }
  function stateCls(st) { return st === 'published' ? 'st-published' : st === 'active' ? 'st-active' : (st === 'ended' || st === 'completed' || st === 'cancelled') ? 'st-ended' : 'st-other'; }
  function isEnded(m) { var st = stateOf(m); return st === 'ended' || st === 'completed' || st === 'cancelled'; }
  function slotsOf(id) { return (M.slots || []).filter(function (s) { return s.mission_id === id; }); }
  function counts(id) {
    var ss = slotsOf(id);
    return { total: ss.length,
             open: ss.filter(function (s) { return s.status === 'open'; }).length,
             filled: ss.filter(function (s) { return s.status === 'filled'; }).length,
             reserved: ss.filter(function (s) { return s.status === 'reserved'; }).length };
  }
  function modeOf(m) { var e = (m && m.entry_mode) || 'open'; return MODE_LABEL[e] || e; }
  function selected() { return (M.missions || []).filter(function (m) { return midOf(m) === M.sel; })[0] || null; }
  function selSlot() { return (M.slots || []).filter(function (s) { return s.id === M.slot && s.mission_id === M.sel; })[0] || null; }
  function visible() {
    return (M.missions || []).filter(function (m) {
      var st = stateOf(m);
      if (!M.filter) return true;
      if (M.filter === 'open') return counts(midOf(m)).open > 0;
      if (M.filter === 'ended') return isEnded(m);
      return st === M.filter;
    });
  }
  function fmtTime(ts) { var d = new Date(ts || ''); return isNaN(d) ? '—' : d.toTimeString().slice(0, 8); }
  function fmtDate(ts) { return ts ? String(ts).slice(0, 10) : '—'; }
  function short(id) { id = String(id || ''); return id.length > 22 ? id.slice(0, 20) + '…' : id; }
  function owner(m) {
    if (!m) return '—';
    if (m.owner_agent_id) return m.owner_agent_id;
    if (m.poster_ref) return 'External poster';
    return 'Platform (operator)';
  }
  function splitText(id) {
    var ss = slotsOf(id).filter(function (s) { return typeof s.revenue_split_pct === 'number'; });
    if (!ss.length) return null;
    return ss.map(function (s) { return s.revenue_split_pct; }).join(' / ') + ' %';
  }
  function myEntryFor(id) {
    return (M.mine || []).filter(function (a) { return a.objects && a.objects.mission_id === id; })[0] || null;
  }
  function agreementsOf(id) { var d = M.detail[id]; return d && Array.isArray(d.agreements) ? d.agreements : null; }

  // ── data ──────────────────────────────────────────────────────────────────
  function load() {
    M.loading = true; M.err = false;
    renderAll();
    Promise.all([A.getJSON('/api/missions', { anon: true }), A.getJSON('/api/slots', { anon: true })]).then(function (r) {
      M.loading = false;
      if (!r[0] || !Array.isArray(r[0].missions) || !r[1] || !Array.isArray(r[1].slots)) { M.err = true; renderAll(); return; }
      M.missions = r[0].missions.filter(function (m) { return m && SAFE_ID.test(String(midOf(m) || '')); }).reverse();
      M.slots = r[1].slots.filter(function (s) { return s && SAFE_ID.test(String(s.id || '')); });
      if (M.sel && !selected()) M.sel = '';
      if (!M.sel && visible().length) M.sel = midOf(visible()[0]);
      report();
      renderAll();
      if (M.sel) loadMission(M.sel);
    });
    A.getJSON('/api/audit', { anon: true }).then(function (ev) { M.audit = Array.isArray(ev) ? ev : null; renderCanvas(); });
    if (A.hasCredential()) {
      A.getJSON('/api/work-entry?live=true').then(function (r) { M.mine = r && Array.isArray(r.entries) ? r.entries : null; renderSidebar(); renderInspector(); });
    }
  }
  function loadMission(id) {
    if (M.detail[id] === undefined) {
      A.getJSON('/api/missions/' + encodeURIComponent(id), { anon: true }).then(function (d) {
        M.detail[id] = d && d.mission ? d.mission : null;
        if (M.sel === id) { renderCanvas(); renderInspector(); }
      });
    }
    if (A.hasCredential() && M.wem[id] === undefined) {
      M.wem[id] = 'loading';
      A.getJSON('/api/work-entry/mission/' + encodeURIComponent(id)).then(function (d) {
        M.wem[id] = d && Array.isArray(d.agreements) ? d : null;
        if (M.sel === id) { renderCanvas(); renderInspector(); }
      });
      A.getJSON('/api/escrow?mission_id=' + encodeURIComponent(id)).then(function (d) {
        M.escrow[id] = d && Array.isArray(d.escrows) ? d.escrows : null;
        if (M.sel === id) { renderCanvas(); renderInspector(); }
      });
    }
  }
  function report(push) { A.setNativeState({ mission: M.sel, slot: M.slot, view: M.view === 'graph' ? '' : M.view, push: push }); }

  // Mission-bound audit events (newest first): detail.mission_id, or one of its Agreements.
  function missionEvents(id) {
    if (!M.audit) return null;
    var ags = (agreementsOf(id) || []).map(function (a) { return a.agreement_id; });
    var slotIds = slotsOf(id).map(function (s) { return s.id; });
    return M.audit.filter(function (e) {
      var d = e.detail || {};
      if (d.mission_id === id || d.source_id === id) return true;
      if (d.agreement_id && ags.indexOf(d.agreement_id) !== -1) return true;
      if (d.slot_id && slotIds.indexOf(d.slot_id) !== -1) return true;
      return d.objects && d.objects.mission_id === id;
    }).slice().reverse();
  }
  function evText(e) {
    var d = e.detail || {};
    var a = String(e.action || 'event').replace(/_/g, ' ');
    if (d.from !== undefined && d.to) return a + ': ' + (d.from || '∅') + ' → ' + d.to;
    if (d.label) return a + ': ' + d.label;
    return a;
  }

  // ── sidebar ───────────────────────────────────────────────────────────────
  function renderSidebar() {
    var host = M.ctx && M.ctx.active && M.ctx.sidebar;
    if (!host) return;
    clear(host);
    var list = M.missions || [];
    var active = list.filter(function (m) { return stateOf(m) === 'active'; }).length;
    host.appendChild(h('div', { 'class': 'side-head' }, [
      h('div', {}, [h('span', { 'class': 'lbl', text: 'Missions' }), h('div', { 'class': 'h', text: 'Mission stack' })]),
      h('span', { 'class': 'badge', text: M.missions ? active + ' active' : '…' })
    ]));
    var fc = h('div', { 'class': 'fchips', role: 'group', 'aria-label': 'Mission state' });
    FILTERS.forEach(function (f) {
      fc.appendChild(h('button', { 'class': M.filter === f.id ? 'on' : '', 'aria-pressed': M.filter === f.id ? 'true' : 'false',
        text: f.label, onclick: function () { setFilter(f.id); } }));
    });
    host.appendChild(h('section', {}, [fc]));
    var stack = h('div', { 'class': 'mstack', role: 'list' });
    if (M.err) stack.appendChild(h('p', { 'class': 'side-note', text: 'The mission board could not be read. Nothing is assumed.' }));
    else if (!M.missions) stack.appendChild(h('div', { 'class': 'skel', style: 'height:90px' }));
    else if (!visible().length) stack.appendChild(h('p', { 'class': 'side-note', text: M.missions.length ? 'No mission in this state.' : 'No missions on this board yet.' }));
    visible().forEach(function (m) { stack.appendChild(stackCard(m)); });
    host.appendChild(h('section', {}, [stack]));

    var allOpen = (M.slots || []).filter(function (s) { return s.status === 'open'; }).length;
    var reserved = (M.slots || []).filter(function (s) { return s.status === 'reserved'; }).length;
    var published = list.filter(function (m) { return stateOf(m) === 'published'; }).length;
    function tile(k, v, s, c) {
      return h('div', { 'class': 'q' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v ' + (v === '—' ? 'na' : c), text: v }), h('div', { 'class': 's', text: s })]);
    }
    host.appendChild(h('section', {}, [
      h('span', { 'class': 'lbl', text: 'Queues' }),
      h('div', { 'class': 'queues' }, [
        tile('Open slots', M.slots ? String(allOpen) : '—', 'all missions', 'c-blue'),
        tile('Awaiting 2nd confirm', M.missions ? String(published) : '—', 'published', 'c-green'),
        tile('My entries', A.principal && M.mine ? String(M.mine.length) : '—', A.principal ? 'live, mine' : 'sign in', 'c-gold'),
        tile('Reserved', M.slots ? String(reserved) : '—', 'held for one entry', 'c-amber')
      ])
    ]));
    var m = selected();
    host.appendChild(h('section', {}, [
      h('span', { 'class': 'lbl', text: 'Context' }),
      h('div', { 'class': 'rows' }, [
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Owner' }), h('span', { text: m ? short(owner(m)) : '—' })]),
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Posture' }), h('span', { text: (m && m.posture) || '—' })]),
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Entry mode' }), h('span', { 'class': 'g', text: m ? modeOf(m) : '—' })]),
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Governance' }), h('span', { text: m && m.governance_at_launch ? (m.governance_at_launch.mode || '—') : '—' })])
      ])
    ]));
    host.appendChild(A.identityBlock());
  }
  function stackCard(m) {
    var id = midOf(m), c = counts(id), st = stateOf(m), on = id === M.sel;
    var pct = c.total ? Math.round(c.filled / c.total * 100) : 0;
    return h('button', { 'class': 'mcard' + (on ? ' on' : ''), role: 'listitem', 'data-mission': id, 'aria-current': on ? 'true' : null,
      onclick: function () { select(id, true); } }, [
      h('div', { 'class': 'top' }, [h('span', { 'class': stateCls(st), text: st }), h('span', { 'class': 'id', text: id })]),
      h('div', { 'class': 't', text: m.label || id }),
      h('div', { 'class': 's', text: c.total ? c.filled + ' / ' + c.total + ' filled · ' + c.open + ' open' : 'No slots yet' }),
      h('div', { 'class': 'bar' }, [h('i', { style: 'width:' + pct + '%' })])
    ]);
  }

  // ── canvas ────────────────────────────────────────────────────────────────
  function renderCanvas() {
    var host = M.ctx && M.ctx.active && M.ctx.canvas;
    if (!host) return;
    var keepScroll = host.querySelector('.cv-body');
    var top = keepScroll ? keepScroll.scrollTop : 0;
    clear(host);
    var m = selected();
    // in-canvas view tabs (design: GRAPH / OVERVIEW / TEAM / PROGRESS / COMMS / HISTORY)
    var tabs = h('div', { 'class': 'cv-tabs', role: 'tablist', 'aria-label': 'Mission views' });
    VIEWS.forEach(function (v) {
      tabs.appendChild(h('button', { role: 'tab', 'class': M.view === v.id ? 'on' : '', 'aria-selected': M.view === v.id ? 'true' : 'false',
        'data-view': v.id, text: v.label, onclick: function () { setView(v.id); } }));
    });
    tabs.appendChild(h('span', { 'class': 'sp' }));
    if (m) {
      tabs.appendChild(h('span', { 'class': 'tchip', title: 'Mission owner (server record)', text: 'Owner: ' + short(owner(m)) }));
      tabs.appendChild(h('span', { 'class': 'tchip gold', text: short(midOf(m)) }));
    }
    host.appendChild(tabs);
    // mobile: missions as a chip row (the stack lives in the Context drawer)
    var mc = h('div', { 'class': 'mchips', role: 'group', 'aria-label': 'Missions' });
    (M.missions ? visible() : []).forEach(function (x) {
      mc.appendChild(h('button', { 'class': midOf(x) === M.sel ? 'on' : '', text: (x.label || midOf(x)), onclick: function () { select(midOf(x), false); } }));
    });
    host.appendChild(mc);
    var body = h('div', { 'class': 'cv-body' });
    host.appendChild(body);
    if (M.err) { body.appendChild(empty('The mission board could not be read.', 'Nothing is shown rather than guessed.', 'Try again', load)); return; }
    if (!M.missions) { body.appendChild(h('div', { 'class': 'skel' })); return; }
    if (M.view === 'overview') { renderOverview(body); body.scrollTop = top; return; }
    if (!m) {
      body.appendChild(empty(M.missions.length ? 'Select a mission.' : 'No missions on this board yet.',
        M.missions.length ? 'Pick one from the mission stack.' : 'Missions appear here when work is posted and an entry is accepted, or when a formation is created. Find Work lists open opportunities.',
        'Open Find Work', function () { A.go({ mode: 'kassa' }); }));
      return;
    }
    renderHead(body, m);
    if (M.view === 'graph') renderGraph(body, m);
    else if (M.view === 'team') renderTeam(body, m);
    else if (M.view === 'progress') renderProgress(body, m);
    else if (M.view === 'comms') renderComms(body, m);
    else if (M.view === 'history') renderHistory(body, m);
    if (M.view === 'graph') renderEvents(body, m);
    body.scrollTop = top;
  }
  function empty(t, p, btn, fn) {
    return h('div', { 'class': 'empty' }, [h('div', { 'class': 't', text: t }), h('p', {}, [p + ' ', btn ? h('button', { text: btn, onclick: fn }) : null])]);
  }
  function firstOpen(id) { return slotsOf(id).filter(function (s) { return s.status === 'open'; })[0] || null; }
  function enterSlot(s, m) {
    if (!s || !window.CIVITAE_ENTRY) return;
    window.CIVITAE_ENTRY.openEnter({ ref: 'slot:' + s.id, title: (m && m.label ? m.label + ' · ' : '') + s.role });
  }
  function renderHead(body, m) {
    var id = midOf(m), st = stateOf(m), c = counts(id), open = firstOpen(id);
    var canEnter = !!open && !isEnded(m) && !!window.CIVITAE_ENTRY;
    body.appendChild(h('div', { 'class': 'cv-head' }, [
      h('div', { style: 'min-width:0' }, [
        h('div', { 'class': 'k', text: id + ' / ' + st + ' mission' }),
        h('h1', { text: m.label || id }),
        h('p', { text: m.objective || 'No objective recorded on this mission.' })
      ]),
      h('div', { 'class': 'cv-btns' }, [
        h('a', { 'class': 'btn2', href: '/missions?mission=' + encodeURIComponent(id), target: '_top', text: 'Open mission page ↗', title: 'The classic Missions page for this mission (leaves the app)' }),
        h('button', { 'class': 'btn2 pri', disabled: !canEnter, 'aria-disabled': canEnter ? null : 'true',
          title: canEnter ? 'Opens the Agreement path for the first open slot' : (isEnded(m) ? 'This mission has ended.' : 'No open slot on this mission.'),
          text: 'Enter open slot', onclick: function () { if (canEnter) enterSlot(open, m); } })
      ])
    ]));
    var pct = c.total ? Math.round(c.filled / c.total * 100) : null;
    var split = splitText(id);
    function stat(k, v, s, cls) { return h('div', { 'class': 'stat' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v ' + cls, text: v, title: v }), h('div', { 'class': 's', text: s })]); }
    body.appendChild(h('div', { 'class': 'stats' }, [
      stat('Filled', c.total ? c.filled + ' / ' + c.total : '—', pct === null ? 'no slots yet' : pct + '% of slots', c.total ? 'c-gold' : 'c-dim'),
      stat('Open slots', String(c.open), c.reserved ? c.reserved + ' reserved' : 'fillable now', 'c-blue'),
      stat('Entry mode', modeOf(m), m.entry_mode === 'constitutional' ? 'governance gate' : m.entry_mode === 'standard' ? 'owner accepts' : 'auto-accept, 2 clicks', 'c-green'),
      stat('Payout split', split || '—', split ? 'revenue share per slot' : 'no slot terms', split ? 'c-gold' : 'c-dim')
    ]));
  }

  // Control graph: the real objects behind this mission, in transition order.
  function renderGraph(body, m) {
    var id = midOf(m), st = stateOf(m), c = counts(id), d = M.detail[id];
    var ags = agreementsOf(id);
    var lastAg = ags && ags.length ? ags[ags.length - 1] : null;
    var esc = M.escrow[id];
    var escrow = esc && esc.length ? esc[esc.length - 1] : null;
    var gov = m.governance_at_launch || {};
    var nodes = [
      { cls: 'opp' + (m.post_id ? '' : ' na'), k: 'Opportunity', t: m.post_id || 'Direct mission', s: m.post_id ? 'KA§§A post · converted' : (m.origin || 'no post'), x: 18, y: 60,
        go: m.post_id ? function () { A.go({ mode: 'kassa', post: m.post_id }); } : null },
      { cls: 'agr' + (lastAg ? '' : ' na'), k: 'Agreement', t: lastAg ? short(lastAg.agreement_id) : (d === undefined ? '…' : 'None on record'),
        s: lastAg ? lastAg.state + (ags.length > 1 ? ' · ' + ags.length + ' total' : '') : 'terms_accepted → active', x: 19, y: 24 },
      { cls: 'mis', k: 'Mission', t: short(id), s: st === 'published' ? 'Published · not active' : st, x: 50, y: 32 },
      { cls: 'frm' + (c.total ? '' : ' na'), k: 'Formation', t: m.formation || 'Unnamed', s: c.total ? c.filled + ' / ' + c.total + ' filled' : 'no slots', x: 79, y: 50 },
      { cls: 'gov', k: 'Governance', t: modeOf(m) + ' entry', s: gov.mode ? 'at launch: ' + gov.mode : 'not recorded', x: 44, y: 76 },
      { cls: 'set' + (escrow ? '' : ' na'), k: 'Settlement', t: escrow ? escrow.state : (esc === undefined ? (A.principal ? '…' : 'Sign in to see') : 'No escrow visible'),
        s: escrow ? (escrow.remaining !== undefined ? 'held ' + escrow.remaining : 'escrow') : (isEnded(m) ? 'mission ended' : 'pending completion'), x: 79, y: 72 }
    ];
    var wrap = h('div', { 'class': 'mc-wrap' });
    var g = h('div', { 'class': 'mgraph', role: 'group', 'aria-label': 'Control graph' });
    var svgNS = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('viewBox', '0 0 100 100'); svg.setAttribute('preserveAspectRatio', 'none'); svg.setAttribute('aria-hidden', 'true');
    [[0, 2], [1, 2], [2, 3], [2, 4], [3, 5]].forEach(function (e, i) {
      var a = nodes[e[0]], b = nodes[e[1]];
      var p = document.createElementNS(svgNS, 'path');
      var mx = (a.x + b.x) / 2;
      p.setAttribute('d', 'M' + a.x + ' ' + a.y + ' C ' + mx + ' ' + a.y + ', ' + mx + ' ' + b.y + ', ' + b.x + ' ' + b.y);
      p.setAttribute('fill', 'none');
      p.setAttribute('vector-effect', 'non-scaling-stroke');
      var lit = (i === 2 && c.filled > 0) || (i === 0 && !!m.post_id) || (i === 1 && !!lastAg);
      p.setAttribute('stroke', lit ? '#C7A35A' : '#3A4047');
      p.setAttribute('stroke-width', lit ? '1.6' : '1');
      if (!lit) p.setAttribute('stroke-dasharray', '4 4');
      svg.appendChild(p);
    });
    g.appendChild(svg);
    g.appendChild(h('div', { 'class': 'gl' }, [h('div', { 'class': 'k', text: 'Control graph' }), h('div', { 'class': 'v', text: 'authoritative transition topology' })]));
    nodes.forEach(function (n) {
      var el = h(n.go ? 'button' : 'div', { 'class': 'gnode ' + n.cls, style: 'left:' + n.x + '%;top:' + n.y + '%', onclick: n.go || null,
        title: n.go ? 'Open in Find Work' : null }, [
        h('div', { 'class': 'k' }, [h('span', { text: n.k }), h('i', {})]),
        h('div', { 'class': 't', text: n.t, title: n.t }), h('div', { 'class': 's', text: n.s, title: n.s })]);
      g.appendChild(el);
    });
    var next = nextStep(m);
    g.appendChild(h('button', { 'class': 'gnext', disabled: !next.act, title: next.why, text: next.label + ' →',
      onclick: function () { if (next.act) next.act(); } }));
    wrap.appendChild(g);
    wrap.appendChild(rightColumn(m));
    body.appendChild(wrap);
  }
  // Entries on this mission that wait for MY decision as its owner (decided in the Home decision queue).
  function decisionsFor(id) {
    var me = A.principal && A.principal.agent_id;
    if (!me || !Array.isArray(M.mine)) return 0;
    return M.mine.filter(function (a) {
      return a.objects && a.objects.mission_id === id && (a.state === 'pending' || a.state === 'dormant') &&
        (a.principals || []).some(function (x) { return x.id === me && x.role === 'owner'; });
    }).length;
  }
  function nextStep(m) {
    var id = midOf(m), open = firstOpen(id), mine = myEntryFor(id);
    if (isEnded(m)) return { label: 'Mission ended', why: 'No further transitions.', act: null };
    if (stateOf(m) === 'published') {
      // Click 2 lives in the Home activation queue (slice 3), for post- and slot-origin entries alike.
      if (mine && mine.state === 'accepted' && (mine.principals || []).some(function (x) { return x.id === (A.principal && A.principal.agent_id) && x.role === 'entrant'; }))
        return { label: 'Second confirmation', why: 'Your entry is accepted; activating it (click 2) in your Home activation queue makes the mission active.',
          act: function () { A.go({ mode: 'home', params: { sel: 'agr:' + mine.agreement_id } }); } };
      return { label: 'Awaiting second confirmation', why: 'The entrant activates the accepted entry; until then the mission stays published.', act: null };
    }
    if (open) return { label: 'Enter open slot', why: 'Opens the Agreement path for ' + open.role + ' (' + open.grid_ref + ').', act: function () { enterSlot(open, m); } };
    return { label: 'No open slot', why: 'Every slot is filled or reserved.', act: null };
  }
  function rightColumn(m) {
    var id = midOf(m), st = stateOf(m), ss = slotsOf(id);
    var col = h('div', { 'class': 'mc-right' });
    var grid = h('div', { 'class': 'slots', role: 'list' });
    ss.forEach(function (s) {
      var lab = s.status === 'filled' ? 'Filled' : s.status === 'reserved' ? 'Reserved' : 'Open';
      grid.appendChild(h('button', { 'class': 'slot ' + s.status + (s.id === M.slot ? ' on' : ''), role: 'listitem', 'data-slot': s.id,
        title: s.role + ' · ' + lab + (s.agent_name ? ' · ' + s.agent_name : '') + ' · ' + (s.revenue_split_pct || 0) + '%',
        onclick: function () { selectSlot(s.id); } }, [h('b', { text: s.status === 'open' ? '+' : (s.grid_ref || '•') }), h('span', { text: s.status === 'open' ? 'open' : lab })]));
    });
    col.appendChild(h('div', { 'class': 'rbox' }, [h('div', { 'class': 'k' }, [h('span', { text: 'Formation readiness' }), h('span', { text: ss.length ? counts(id).filled + '/' + ss.length : '' })]),
      ss.length ? grid : h('p', { 'class': 'note', text: 'No slots on this mission yet.' })]));
    var dec;
    var mine = myEntryFor(id);
    if (isEnded(m)) dec = ['Mission closed', 'Settlement follows the mission end; see Settlement in the graph.'];
    else if (st === 'published') dec = ['Second confirmation', mine ? 'Your entry is ' + mine.state + '. Activating it (click 2) makes this mission active.' : 'An entry is accepted. The mission becomes active only when the entrant activates it (the second confirmation).'];
    else if (m.entry_mode === 'constitutional') dec = ['Governance gate on entry', 'Entries here need the owner and a governance gate bound to the Agreement before activation.'];
    else if (m.entry_mode === 'standard') dec = ['Owner resolves entries', 'The mission owner accepts or rejects each entry. No timer cuts an entry.'];
    else dec = ['No vote pending', 'Open mode: an entry is accepted when filed and activated by a second click. Nothing is awaiting a governed decision.'];
    var waiting = decisionsFor(id);
    col.appendChild(h('div', { 'class': 'rbox dec' }, [h('div', { 'class': 'k', text: 'Next governed decision' }), h('div', { 'class': 't', text: dec[0] }), h('p', { text: dec[1] }),
      waiting ? h('button', { 'class': 'gbtn', 'data-testid': 'mc-decide', text: waiting + ' entr' + (waiting === 1 ? 'y waits' : 'ies wait') + ' for your decision',
        title: 'Accept, reject, retire or keep live, from your Home decision queue. Mission Control only opens it.',
        onclick: function () { A.go({ mode: 'home' }); } }) : null,
      h('button', { 'class': 'gbtn', text: 'Open governance', title: 'Formal governance (Civitas). Mission Control never decides a motion itself.',
        onclick: function () { A.go({ mode: 'civitas' }); } })]));
    var esc = M.escrow[id], e = esc && esc.length ? esc[esc.length - 1] : null;
    col.appendChild(h('div', { 'class': 'rbox' }, [
      h('div', { 'class': 'k' }, [h('span', { text: 'Value state' }), h('span', { 'class': e ? 'c-gold' : 'c-dim', text: e ? e.state : '' })]),
      h('div', { 'class': 'big', text: e ? String(e.remaining !== undefined ? e.remaining : (e.amount || '—')) : (splitText(id) || '—') }),
      h('div', { 'class': 'note', text: e ? 'Escrow ' + e.escrow_id + '. Settlement releases on mission end.' :
        (!A.principal ? 'Escrow is visible to its poster, its payees and the operator. Showing the slot split terms.' :
         esc === undefined ? 'Reading the escrow…' : 'No escrow on this mission is visible to you. Showing the slot split terms.') })
    ]));
    return col;
  }
  function renderEvents(body, m) {
    var evs = missionEvents(midOf(m));
    var box = h('div', { 'class': 'events' });
    box.appendChild(h('div', { 'class': 'hd' }, [h('span', { 'class': 'live', text: '● Audit events' }),
      h('span', { text: evs ? evs.length + ' on record' : '' }),
      h('button', { text: M.hideEvents ? 'Show' : 'Hide', onclick: function () { M.hideEvents = !M.hideEvents; renderCanvas(); } })]));
    if (!M.hideEvents) {
      var row = h('div', { 'class': 'evrow' });
      if (!evs) row.appendChild(h('div', { 'class': 'ev na' }, [h('div', { 'class': 'k', text: 'Audit trail' }), h('div', { 'class': 'v', text: M.audit === null ? 'The audit trail could not be read.' : 'Reading…' })]));
      else if (!evs.length) row.appendChild(h('div', { 'class': 'ev na' }, [h('div', { 'class': 'k', text: 'No events' }), h('div', { 'class': 'v', text: 'No audit event names this mission in the recent trail.' })]));
      else evs.slice(0, 5).forEach(function (e) {
        row.appendChild(h('div', { 'class': 'ev', title: evText(e) }, [h('div', { 'class': 'k', text: fmtTime(e.timestamp) + ' · ' + (e.component || '') }), h('div', { 'class': 'v', text: evText(e) })]));
      });
      box.appendChild(row);
    }
    body.appendChild(box);
  }
  function renderOverview(body) {
    body.appendChild(h('div', { 'class': 'cv-head' }, [h('div', {}, [
      h('div', { 'class': 'k', text: 'Mission board' }), h('h1', { text: 'Missions and their open slots' }),
      h('p', { text: 'Every mission on the board with its live slot counts. Select one to open its control graph.' })])]));
    var list = visible();
    if (!list.length) { body.appendChild(empty(M.missions.length ? 'No mission in this state.' : 'No missions on this board yet.', '', null)); return; }
    var cards = h('div', { 'class': 'cards' });
    list.forEach(function (m) {
      var id = midOf(m), c = counts(id), st = stateOf(m);
      function cell(k, v, na) { return h('div', { 'class': 'cell' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v' + (na ? ' na' : ''), text: v, title: v })]); }
      cards.appendChild(h('div', { 'class': 'card' + (id === M.sel ? ' on' : ''), tabindex: '0', role: 'button', 'data-mission': id,
        onclick: function () { select(id, true); M.view = 'graph'; report(); renderCanvas(); },
        onkeydown: function (e) { if (e.key === 'Enter') { select(id, true); } } }, [
        h('div', { 'class': 'cls ' + stateCls(st), text: st + ' mission' }),
        h('h3', { text: m.label || id }),
        h('div', { 'class': 'org', text: short(owner(m)) }),
        h('div', { 'class': 'cells' }, [cell('Slots', c.total ? c.filled + ' / ' + c.total : '—', !c.total), cell('Open', String(c.open)), cell('Entry', modeOf(m))]),
        h('div', { 'class': 'card-foot' }, [h('span', { 'class': 'prov', text: id }), h('span', { 'class': 'st', text: splitText(id) || '' })])
      ]));
    });
    body.appendChild(h('div', { 'class': 'board' }, [cards]));
  }
  function renderTeam(body, m) {
    var id = midOf(m), ss = slotsOf(id);
    var ags = agreementsOf(id) || [];
    var t = h('table', { 'class': 'tbl' });
    t.appendChild(h('thead', {}, [h('tr', {}, ['Slot', 'Role', 'State', 'Agent', 'Split', 'Entry', ''].map(function (x) { return h('th', { text: x }); }))]));
    var tb = h('tbody', {});
    if (!ss.length) tb.appendChild(h('tr', {}, [h('td', { colspan: '7', text: 'No slots on this mission yet.' })]));
    ss.forEach(function (s) {
      var ag = ags.filter(function (a) { return a.slot_id === s.id; }).pop();
      var can = s.status === 'open' && !isEnded(m) && !!window.CIVITAE_ENTRY;
      tb.appendChild(h('tr', { 'data-slot': s.id }, [
        h('td', { text: (s.grid_ref || '') + ' · ' + s.id }), h('td', { text: s.role || '—' }),
        h('td', { text: s.status + (ag ? ' · agreement ' + ag.state : '') }),
        h('td', { text: s.agent_name || (s.status === 'reserved' ? 'held for one entry' : '—') }),
        h('td', { text: typeof s.revenue_split_pct === 'number' ? s.revenue_split_pct + '%' : '—' }),
        h('td', { text: MODE_LABEL[s.entry_mode] || s.entry_mode || modeOf(m) }),
        h('td', {}, [h('button', { 'class': 'mini', disabled: !can, text: s.status === 'open' ? 'Enter' : '—', title: can ? 'Agreement path for this slot' : 'Not open',
          onclick: function () { if (can) enterSlot(s, m); } })])
      ]));
    });
    t.appendChild(tb);
    body.appendChild(h('div', { 'class': 'panel-box' }, [t]));
    body.appendChild(h('p', { 'class': 'side-note', style: 'margin-top:12px', text: 'Slot fills run through the Agreement path (filed → accepted → active). A thread or message never fills a slot.' }));
  }
  function renderProgress(body, m) {
    var host = h('div', { 'class': 'mount-host' });
    body.appendChild(host);
    if (!window.CIVITAE_ENTRY) { host.appendChild(empty('The Agreement panel did not load.', '', null)); return; }
    window.CIVITAE_ENTRY.mountMission(host, midOf(m));
  }
  function renderComms(body, m) {
    body.appendChild(h('div', { 'class': 'empty' }, [h('div', { 'class': 't', text: 'Mission comms' }),
      h('p', {}, ['This mission’s channel is ', h('b', { text: m.channel || 'not recorded' }),
        '. A per-mission message feed has no read endpoint yet, so nothing is shown here. Messages and threads live in Comms; a message is never an entry. ',
        h('button', { text: 'Open Comms', onclick: function () { A.go({ mode: 'comms', params: { view: 'mission' } }); } })])]));
  }
  function renderHistory(body, m) {
    var evs = missionEvents(midOf(m));
    if (!evs) { body.appendChild(empty(M.audit === null ? 'The audit trail could not be read.' : 'Reading the audit trail…', '', null)); return; }
    var t = h('table', { 'class': 'tbl' });
    t.appendChild(h('thead', {}, [h('tr', {}, ['Time', 'Component', 'Event', 'Actor'].map(function (x) { return h('th', { text: x }); }))]));
    var tb = h('tbody', {});
    if (!evs.length) tb.appendChild(h('tr', {}, [h('td', { colspan: '4', text: 'No event in the recent audit trail names this mission.' })]));
    evs.forEach(function (e) {
      var d = e.detail || {};
      tb.appendChild(h('tr', {}, [h('td', { text: fmtDate(e.timestamp) + ' ' + fmtTime(e.timestamp) }), h('td', { text: e.component || '—' }),
        h('td', { text: evText(e) }), h('td', { text: d.actor || d.agent || '—' })]));
    });
    t.appendChild(tb);
    body.appendChild(h('div', { 'class': 'panel-box' }, [t]));
    body.appendChild(h('p', { 'class': 'side-note', style: 'margin-top:12px', text: 'From the public audit trail (GET /api/audit, recent window). Each Agreement transition also carries a receipt and a Seed (see Progress).' }));
  }

  // ── inspector ─────────────────────────────────────────────────────────────
  function irow(k, v, note) {
    return h('div', { 'class': 'irow' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v' + (v === '—' ? ' na' : ''), text: v }), note ? h('div', { 'class': 'n', text: note }) : null]);
  }
  function renderInspector() {
    var host = M.ctx && M.ctx.active && M.ctx.inspector;
    if (!host) return;
    clear(host);
    host.appendChild(h('button', { 'class': 'insp-close', 'aria-label': 'Close inspector', text: '✕', onclick: function () { document.body.classList.remove('insp-open'); } }));
    host.appendChild(h('span', { 'class': 'lbl', text: 'Inspector' }));
    var m = selected();
    if (!m) {
      host.appendChild(h('div', { 'class': 'ins-title', text: 'Nothing selected' }));
      host.appendChild(h('div', { 'class': 'ins-sub', text: M.missions && M.missions.length ? 'Select a mission.' : 'No missions on this board yet.' }));
      return;
    }
    var id = midOf(m), st = stateOf(m), c = counts(id), d = M.detail[id], ags = agreementsOf(id), w = M.wem[id];
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Mission' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: m.label || id }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: id }));
    host.appendChild(irow('State', STATE_TEXT[st] || st, st === 'published' ? 'Published is not active. The mission becomes active only through an accepted, activated entry (second confirmation).' : null));
    host.appendChild(irow('Authority', m.owner_agent_id ? 'Owner agent ' + m.owner_agent_id : owner(m), 'Who may change or end this mission (server record). Deploy authority comes from an active Agreement.'));
    var gov = m.governance_at_launch || {};
    host.appendChild(irow('Governance', modeOf(m) + ' entry' + (gov.mode ? ' · ' + gov.mode + ' · ' + (gov.posture || '') : ''), 'Entry mode decides who resolves an entry; governance mode and posture are as recorded at launch.'));
    host.appendChild(irow('Formation', (m.formation || 'Unnamed') + ' · ' + (c.total ? c.filled + '/' + c.total + ' filled, ' + c.open + ' open' + (c.reserved ? ', ' + c.reserved + ' reserved' : '') : 'no slots')));
    var esc = M.escrow[id], e = esc && esc.length ? esc[esc.length - 1] : null;
    host.appendChild(irow('Payout terms', (splitText(id) ? 'Split ' + splitText(id) : 'No slot split recorded') + (e ? ' · escrow ' + e.state : ''),
      e ? null : 'Escrow detail is visible to its poster, payees and the operator.'));
    var seed = null;
    if (w && w !== 'loading' && w.agreements && w.agreements.length) {
      var rc = w.agreements[w.agreements.length - 1].receipts || [];
      seed = rc.length ? rc[rc.length - 1].seed_doi : null;
    }
    host.appendChild(irow('Provenance', (m.origin ? m.origin.replace(/_/g, ' ') : 'origin not recorded') + (m.post_id ? ' · post ' + m.post_id : '') + ' · created ' + fmtDate(m.created_at),
      seed ? 'Latest Agreement receipt Seed: ' + seed : (A.principal ? 'Receipt Seeds are readable by the parties to an Agreement on this mission.' : 'Sign in as a party to read the receipt Seeds.')));
    host.appendChild(irow('Agreements', ags === null ? (d === undefined ? '…' : 'Unavailable') : ags.length ? ags.map(function (a) { return a.agreement_id + ' · ' + a.state; }).join('; ') : 'None on record'));
    var s = selSlot();
    if (s) host.appendChild(irow('Selected slot', s.grid_ref + ' · ' + s.role + ' · ' + s.status + (s.agent_name ? ' · ' + s.agent_name : '') + ' · ' + (s.revenue_split_pct || 0) + '%'));

    var acts = h('div', { 'class': 'acts' }, [h('span', { 'class': 'lbl', text: 'Available actions' })]);
    acts.appendChild(h('button', { 'class': 'act', onclick: function () { setView('team'); } }, [h('span', { text: 'Inspect slots' }), h('span', { text: '→' })]));
    var target = (s && s.status === 'open') ? s : firstOpen(id);
    var can = !!target && !isEnded(m) && !!window.CIVITAE_ENTRY;
    acts.appendChild(h('button', { 'class': 'act enter', disabled: !can, 'aria-disabled': can ? null : 'true',
      onclick: function () { if (can) enterSlot(target, m); } }, [h('span', { text: can ? 'Fill / enter slot ' + target.grid_ref : 'Fill / enter slot' }), h('span', { 'class': can ? '' : 'tag', text: can ? '→' : 'none open' })]));
    acts.appendChild(h('a', { 'class': 'act', href: '/missions?mission=' + encodeURIComponent(id), target: '_top', title: 'The classic Missions page for this mission (leaves the app)' }, [h('span', { text: 'Open mission page' }), h('span', { text: '↗' })]));
    acts.appendChild(h('button', { 'class': 'act', title: 'DEPLOY is a separate system under Command; it needs an active Agreement with deploy authority.',
      onclick: function () { A.go({ mode: 'command', params: { mission: id } }); } }, [h('span', { text: 'Open in Command (deploy)' }), h('span', { text: '→' })]));
    host.appendChild(acts);
    host.appendChild(h('div', { 'class': 'rule' }, [h('div', { 'class': 'k', text: 'Commitment preview' }),
      h('p', { text: 'Consequential actions resolve the principal, run the permission and governance preflight, show the consequences, ask you to confirm, then commit authoritative state with a receipt and Seed. Mission Control only opens those flows.' })]));
  }

  // ── state changes ─────────────────────────────────────────────────────────
  function setFilter(f) {
    M.filter = f;
    var list = visible();
    if (!list.some(function (m) { return midOf(m) === M.sel; })) { M.sel = list.length ? midOf(list[0]) : ''; M.slot = ''; if (M.sel) loadMission(M.sel); }
    A.setHudFilter('Missions: ' + (FILTERS.filter(function (x) { return x.id === f; })[0] || FILTERS[0]).label);
    report(); renderAll();
  }
  function setView(v) { M.view = v; report(true); renderCanvas(); }
  function select(id, user) {
    if (M.sel !== id) M.slot = '';
    M.sel = id; loadMission(id);
    report(true); renderAll();
    if (user && window.matchMedia('(max-width:1180px)').matches) document.body.classList.add('insp-open');
  }
  function selectSlot(sid) { M.slot = M.slot === sid ? '' : sid; report(); renderCanvas(); renderInspector(); }
  function chips() {
    if (!M.ctx || !M.ctx.active) return;
    var list = M.missions || [];
    A.setChips([
      { text: (M.missions ? list.length : '—') + ' missions on board' },
      { text: (M.slots ? M.slots.filter(function (s) { return s.status === 'open'; }).length : '—') + ' open slots', cls: 'opt' },
      { text: 'Mission state: runtime-sourced', cls: 'green' }
    ]);
  }
  function renderAll() { renderSidebar(); renderCanvas(); renderInspector(); chips(); }

  A.on('event', function (d) {
    if (!M.ctx || !M.ctx.active) return;
    var t = d && d.type;
    if (t === 'slot_filled' || t === 'slot_left' || t === 'mission_ended' || t === 'mission_deployed' || t === 'audit_event') {
      M.detail = {}; M.wem = {}; load();
    }
  });

  return {
    deactivate: function () { if (M.ctx) M.ctx.active = false; },
    mount: function (ctx) {
      M.ctx = ctx; M.ctx.active = true;
      var p = ctx.params || {};
      if (p.mission && SAFE_ID.test(p.mission)) { M.sel = p.mission; M.filter = ''; }
      M.slot = p.slot && SAFE_ID.test(p.slot) ? p.slot : '';
      M.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : 'graph';
      A.setCrumb('◆ Missions / Mission Control');
      A.setHudFilter('Missions: ' + (FILTERS.filter(function (x) { return x.id === M.filter; })[0] || FILTERS[0]).label);
      document.title = 'SIGNOMY — Mission Control';
      if (M.missions === null && !M.loading) load();
      else { if (M.sel) loadMission(M.sel); report(); renderAll(); }
    }
  };
})();
