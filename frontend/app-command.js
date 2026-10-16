// app-command.js -- COMMAND, the native hub canvas of the SIGNOMY app (Phase 7, slice 2).
//
// Command is the hub. Console (the cockpit), Mission, Deploy, Campaign, Dashboard and AgentDash
// stay their own systems at their own routes; the hub links to them and hosts them in the canvas.
// COMMAND is not DEPLOY and not CAMPAIGN; Mission Control is not COMMAND.
//
// Overview panels read only what exists (all public reads unless noted):
//   GET /api/state                   governance mode / posture / role, systems
//   GET /api/ready                   runtime readiness checks
//   GET /api/agents                  registered agents (public directory fields; email is never shown)
//   GET /api/missions, /api/slots    mission + slot counts
//   GET /api/governance/meetings     formal governance sessions (Civitas)
//   GET /api/treasury                platform fee summary (the server says it may include test data)
//   GET /api/audit                   the public audit trail (LIVE FEED)
//   GET /api/principal               who is signed in (credential; server-resolved)
//   GET /api/work-entry?live=true    my live Agreements (credential) -> my missions
//   GET /api/work-entry/mission/{id}/deploy/preflight   deploy preflight (party / operator only)
// ARM DEPLOY mounts the existing Phase 4 preflight + second confirmation (CIVITAE_ENTRY.mountDeploy,
// mode "command"); the hub itself never writes. Operator-only data stays behind the existing
// auth: no admin key ever reaches this page; the hub says "operator sign-in required" instead.
window.SIGNOMY_COMMAND = (function () {
  'use strict';
  var A = window.SIGNOMY_APP, h = A.h, clear = A.clear;
  var SAFE_ID = /^[A-Za-z0-9._:-]+$/;
  var PANELS = [{ id: 'overview', label: 'Overview' }, { id: 'deploy', label: 'Deploy authority' },
                { id: 'feed', label: 'Live feed' }, { id: 'registrar', label: 'Registrar' }];
  // The hub's systems (registry views of the Command mode), described by what they are.
  var SYSTEMS = {
    '/console': ['Console', 'The cockpit: operator messaging and live runtime (sign-in required).'],
    '/mission': ['Mission', 'Mission detail and the create-mission form.'],
    '/deploy': ['Deploy', 'ARM DEPLOY: bound to an active Agreement with deploy authority.'],
    '/campaign': ['Campaign', 'Campaign planning. Not DEPLOY, not COMMAND.'],
    '/dashboard': ['Dashboard', 'Your account surface; AgentDash lives inside it.'],
    '/agentdash': ['AgentDash', 'Agent workspace inside Dashboard: inbox, threads, matches.']
  };
  var POSTURES = ['SCOUT', 'DEFENSE', 'OFFENSE'];

  var C = { state: undefined, ready: undefined, agents: undefined, missions: undefined, slots: undefined, meetings: undefined,
            treasury: undefined, audit: undefined, mine: undefined, pre: {}, panel: 'overview', mission: '', ctx: null, armed: false };

  function n(v) { return v === undefined ? '…' : v === null ? '—' : String(v); }
  function short(id) { id = String(id || ''); return id.length > 22 ? id.slice(0, 20) + '…' : id; }
  function fmtTime(ts) { var d = new Date(ts || ''); return isNaN(d) ? '—' : d.toTimeString().slice(0, 8); }
  function gov() { return (C.state && C.state.governance) || null; }
  function myMissionIds() {
    var seen = [];
    (C.mine || []).forEach(function (a) { var m = a.objects && a.objects.mission_id; if (m && SAFE_ID.test(m) && seen.indexOf(m) === -1) seen.push(m); });
    return seen;
  }
  function missionRec(id) { return (C.missions || []).filter(function (m) { return (m.id || m.mission_id) === id; })[0] || null; }
  function isOperator() { return !!(A.principal && A.principal.kind === 'operator'); }

  // ── data ──────────────────────────────────────────────────────────────────
  function load() {
    function set(k) { return function (v) { C[k] = v; renderAll(); }; }
    A.getJSON('/api/state', { anon: true }).then(set('state'));
    A.getJSON('/api/ready', { anon: true }).then(set('ready'));
    A.getJSON('/api/agents', { anon: true }).then(function (d) { C.agents = d && Array.isArray(d.agents) ? d.agents : null; renderAll(); });
    A.getJSON('/api/missions', { anon: true }).then(function (d) { C.missions = d && Array.isArray(d.missions) ? d.missions : null; renderAll(); });
    A.getJSON('/api/slots', { anon: true }).then(function (d) { C.slots = d && Array.isArray(d.slots) ? d.slots : null; renderAll(); });
    A.getJSON('/api/governance/meetings', { anon: true }).then(function (d) { C.meetings = d && Array.isArray(d.meetings) ? d.meetings : null; renderAll(); });
    A.getJSON('/api/treasury', { anon: true }).then(set('treasury'));
    A.getJSON('/api/audit', { anon: true }).then(function (d) { C.audit = Array.isArray(d) ? d : null; renderAll(); });
    if (A.hasCredential()) {
      A.getJSON('/api/work-entry?live=true').then(function (d) {
        C.mine = d && Array.isArray(d.entries) ? d.entries : null;
        var ids = myMissionIds();
        if (!C.mission && ids.length) { C.mission = ids[0]; report(); }
        if (C.mission) preflight(C.mission);
        renderAll();
      });
    } else C.mine = null;
  }
  function preflight(id) {
    if (!id || !A.hasCredential() || C.pre[id] !== undefined) return;
    C.pre[id] = 'loading';
    A.getJSON('/api/work-entry/mission/' + encodeURIComponent(id) + '/deploy/preflight').then(function (d) {
      C.pre[id] = d && d.gate ? d : null;
      renderAll();
    });
  }
  function report() { A.setNativeState({ mission: C.mission, panel: C.panel === 'overview' ? '' : C.panel }); }

  // ── sidebar: the hub's systems, posture, objective ────────────────────────
  function renderSidebar() {
    var host = C.ctx && C.ctx.active && C.ctx.sidebar;
    if (!host) return;
    clear(host);
    var mode = (A.modes() || []).filter(function (m) { return m.id === 'command'; })[0];
    var views = mode ? mode.views.filter(function (v) { return SYSTEMS[v.href]; }) : [];
    host.appendChild(h('div', { 'class': 'side-head' }, [
      h('div', {}, [h('span', { 'class': 'lbl', text: 'Command hub' }), h('div', { 'class': 'h', text: 'Systems' })]),
      h('span', { 'class': 'badge', text: views.length + ' linked' })
    ]));
    var list = h('div', { role: 'list' });
    list.appendChild(h('button', { 'class': 'ucard on', role: 'listitem', 'aria-current': 'true', onclick: function () { setPanel('overview'); } }, [
      h('div', { 'class': 't' }, [h('span', { text: 'Hub' }), h('i', { 'class': 'g' })]),
      h('div', { 'class': 's', text: 'Operational overview (this canvas)' })]));
    views.forEach(function (v) {
      var meta = SYSTEMS[v.href];
      list.appendChild(h('button', { 'class': 'ucard', role: 'listitem', 'data-route': v.href,
        onclick: function () { A.go({ mode: 'command', route: v.href }); } }, [
        h('div', { 'class': 't' }, [h('span', { text: v.label }), h('i', { 'class': v.href === '/console' ? 'a' : '' })]),
        h('div', { 'class': 's', text: meta[1] })]));
    });
    host.appendChild(h('section', {}, [list]));
    var g = gov();
    var pos = h('div', { 'class': 'posture', role: 'list', 'aria-label': 'Runtime posture (read-only)' });
    POSTURES.forEach(function (p) {
      var on = g && String(g.posture || '').toUpperCase() === p;
      pos.appendChild(h('div', { 'class': on ? 'on' : '', role: 'listitem' }, [h('span', { text: p }), h('span', { text: on ? '●' : '○' })]));
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Posture · read-only' }), pos,
      h('p', { 'class': 'side-note', style: 'margin-top:8px', text: g ? 'Runtime posture from /api/state. It changes only through the governed runtime, not from the hub.' : 'Runtime state not read yet.' })]));
    var m = missionRec(C.mission);
    host.appendChild(h('section', {}, [h('div', { 'class': 'objective' }, [h('div', { 'class': 'k', text: 'Mission objective' }),
      h('p', { text: m ? (m.objective || 'No objective recorded.') : (A.principal ? 'No mission of yours selected. Missions you hold an Agreement on appear here.' : 'Sign in to see the missions you hold an Agreement on.') })])]));
    host.appendChild(A.identityBlock());
  }

  // ── canvas ────────────────────────────────────────────────────────────────
  function renderCanvas() {
    var host = C.ctx && C.ctx.active && C.ctx.canvas;
    if (!host) return;
    var prev = host.querySelector('.cv-body'), top = prev ? prev.scrollTop : 0;
    var keepDeploy = C.armed && host.querySelector('#hub-deploy-host');
    var deployEl = keepDeploy ? keepDeploy.firstChild : null;
    clear(host);
    var g = gov();
    var tabs = h('div', { 'class': 'cv-tabs', role: 'tablist', 'aria-label': 'Hub panels' });
    PANELS.forEach(function (p) {
      tabs.appendChild(h('button', { role: 'tab', 'class': C.panel === p.id ? 'on' : '', 'aria-selected': C.panel === p.id ? 'true' : 'false',
        'data-panel': p.id, text: p.label, onclick: function () { setPanel(p.id); } }));
    });
    tabs.appendChild(h('span', { 'class': 'sp' }));
    if (g) {
      tabs.appendChild(h('span', { 'class': 'tchip gold', text: 'Posture ' + (g.posture || '?') }));
      tabs.appendChild(h('span', { 'class': 'tchip', text: 'Role ' + (g.role || '?') }));
      tabs.appendChild(h('span', { 'class': 'tchip', text: 'Gov ' + (g.mode || '?') }));
    }
    host.appendChild(tabs);
    var body = h('div', { 'class': 'cv-body' });
    host.appendChild(body);
    body.appendChild(h('div', { 'class': 'cv-head' }, [
      h('div', { style: 'min-width:0' }, [
        h('div', { 'class': 'k', text: 'Command / operational hub' }),
        h('h1', { text: 'Command hub' }),
        h('p', { text: 'Overview of the runtime, agents, missions, governance and treasury, with one door to each system: Console, Mission, Deploy, Campaign, Dashboard and AgentDash. Governance stays visible before any deploy.' })
      ]),
      h('div', { 'class': 'cv-btns' }, [
        h('button', { 'class': 'btn2', text: 'Open Console', onclick: function () { A.go({ mode: 'command', route: '/console' }); } }),
        h('button', { 'class': 'btn2', text: 'Open Deploy', onclick: function () { A.go({ mode: 'command', route: '/deploy' }); } })
      ])
    ]));
    if (C.panel === 'feed') renderFeed(body);
    else if (C.panel === 'registrar') renderRegistrar(body);
    else {
      var wrap = h('div', { 'class': 'hub-wrap' });
      wrap.appendChild(C.panel === 'deploy' ? deployPanel() : overview());
      wrap.appendChild(rightColumn(deployEl));
      body.appendChild(wrap);
    }
    body.scrollTop = top;
  }
  function tile(k, v, s, go, opts) {
    opts = opts || {};
    var na = v === '—' || v === '…' || opts.na;
    return h(go ? 'button' : 'div', { 'class': 'tile' + (opts.lock ? ' lock' : ''), onclick: go || null, 'data-tile': k }, [
      h('div', { 'class': 'k' }, [h('span', { text: k }), opts.tag ? h('span', { 'class': opts.tagCls || '', text: opts.tag }) : null]),
      h('div', { 'class': 'v' + (na ? ' na' : ''), text: v }),
      h('div', { 'class': 's', text: s }),
      go ? h('div', { 'class': 'go', text: (opts.goText || 'Open') + ' →' }) : null
    ]);
  }
  function overview() {
    var g = gov();
    var agents = C.agents, missions = C.missions, slots = C.slots;
    var active = agents ? agents.filter(function (a) { return a.status === 'active'; }).length : null;
    function byState(st) { return missions ? missions.filter(function (m) { return String(m.status) === st; }).length : null; }
    var openSlots = slots ? slots.filter(function (s) { return s.status === 'open'; }).length : null;
    var openMeet = C.meetings ? C.meetings.filter(function (m) { return m.status === 'open'; }).length : null;
    var tr = C.treasury && C.treasury.treasury;
    var rd = C.ready;
    var checks = rd && rd.checks ? Object.keys(rd.checks) : [];
    var failing = checks.filter(function (k) { return !rd.checks[k]; });
    var lastEv = C.audit && C.audit.length ? C.audit[C.audit.length - 1] : null;
    var grid = h('div', { 'class': 'hub-grid', role: 'group', 'aria-label': 'Operational overview' });
    grid.appendChild(h('div', { 'class': 'gl' }, [h('div', { 'class': 'k', text: 'Operational overview' }), h('div', { 'class': 'v', text: 'runtime-sourced · read-only' })]));
    var tiles = h('div', { 'class': 'tiles' });
    tiles.appendChild(tile('Runtime', rd === undefined ? '…' : rd ? (rd.ready ? 'Ready' : 'Not ready') : '—',
      rd ? (failing.length ? 'failing: ' + failing.join(', ') : checks.length + ' checks pass') + (rd.version ? ' · v' + rd.version : '') : 'readiness could not be read', null,
      { tag: rd ? (rd.ready ? 'OK' : 'WARN') : '', tagCls: rd && rd.ready ? 'c-green' : 'c-amber' }));
    tiles.appendChild(tile('Agents', agents ? String(agents.length) : n(agents), agents ? active + ' active · registered directory' : 'directory could not be read',
      function () { setPanel('registrar'); }, { goText: 'Registrar' }));
    tiles.appendChild(tile('Missions', missions ? String(missions.length) : n(missions),
      missions ? byState('active') + ' active · ' + byState('published') + ' published (awaiting 2nd confirmation)' : 'missions could not be read',
      function () { A.go({ mode: 'missions' }); }, { goText: 'Mission Control' }));
    tiles.appendChild(tile('Open slots', slots ? String(openSlots) : n(slots), slots ? 'of ' + slots.length + ' slots, across all missions' : 'slots could not be read',
      function () { A.go({ mode: 'missions', params: { view: 'overview' } }); }, { goText: 'Mission board' }));
    tiles.appendChild(tile('Governance', g ? String(g.mode || '—') : n(C.state), g ? 'posture ' + g.posture + ' · role ' + g.role : 'runtime state could not be read',
      null, { tag: g ? g.posture : '' }));
    tiles.appendChild(tile('Formal sessions', C.meetings ? String(openMeet) : n(C.meetings), C.meetings ? 'open of ' + C.meetings.length + ' governance meetings (Civitas)' : 'meetings could not be read',
      function () { A.go({ mode: 'civitas' }); }, { goText: 'Civitas' }));
    tiles.appendChild(tile('Treasury fees', tr ? String(tr.fees_collected) : n(C.treasury),
      tr ? 'net ' + tr.net_balance + ' · agent earnings ' + tr.agent_earnings + '. ' + (tr.since_filter || '') : 'treasury could not be read',
      function () { A.go({ mode: 'economy' }); }, { goText: 'Economy' }));
    tiles.appendChild(tile('Last audit event', lastEv ? fmtTime(lastEv.timestamp) : n(C.audit),
      lastEv ? String(lastEv.component || '') + ' · ' + String(lastEv.action || '').replace(/_/g, ' ') : 'audit trail could not be read',
      function () { setPanel('feed'); }, { goText: 'Live feed' }));
    tiles.appendChild(tile('Operator stats', isOperator() ? 'Open Console' : 'Operator sign-in required',
      'Operator-only figures stay behind the existing operator auth. The hub never holds an admin key.',
      isOperator() ? function () { A.go({ mode: 'command', route: '/console' }); } : null, { lock: true, na: !isOperator(), tag: 'operator' }));
    grid.appendChild(tiles);
    grid.appendChild(h('div', { 'class': 'legend' }, [h('span', { text: '● read-only' }), h('span', { 'class': 'w', text: '● needs sign-in' }), h('span', { text: '○ no data yet' })]));
    return grid;
  }
  function deployPanel() {
    var box = h('div', { 'class': 'hub-grid', role: 'group', 'aria-label': 'Deploy authority' });
    box.appendChild(h('div', { 'class': 'gl' }, [h('div', { 'class': 'k', text: 'Deploy authority' }), h('div', { 'class': 'v', text: 'missions you hold an Agreement on' })]));
    if (!A.principal) {
      box.appendChild(h('div', { 'class': 'empty' }, [h('div', { 'class': 't', text: 'Sign in to see your deploy authority.' }),
        h('p', {}, ['Deploy authority comes from an active Agreement on a mission. ', h('a', { href: '/entry', target: '_top', text: 'Register or sign in' })])]));
      return box;
    }
    var ids = myMissionIds();
    if (C.mine === undefined) { box.appendChild(h('div', { 'class': 'skel' })); return box; }
    if (!ids.length) {
      box.appendChild(h('div', { 'class': 'empty' }, [h('div', { 'class': 't', text: 'No mission bound to your Agreements yet.' }),
        h('p', {}, ['Enter work in Find Work or a slot in Mission Control; once an Agreement binds a mission it appears here. ',
          h('button', { text: 'Open Mission Control', onclick: function () { A.go({ mode: 'missions' }); } })])]));
      return box;
    }
    var t = h('table', { 'class': 'tbl' });
    t.appendChild(h('thead', {}, [h('tr', {}, ['Mission', 'Status', 'Agreement', 'Gate', 'Deploy', ''].map(function (x) { return h('th', { text: x }); }))]));
    var tb = h('tbody', {});
    ids.forEach(function (id) {
      preflight(id);
      var p = C.pre[id], m = missionRec(id);
      var ready = p && p !== 'loading';
      tb.appendChild(h('tr', { 'data-mission': id }, [
        h('td', { text: (m && m.label ? m.label + ' · ' : '') + id }),
        h('td', { text: m ? m.status : (ready ? p.mission_status : '…') }),
        h('td', { text: ready ? (p.agreement_id || 'none with authority') : p === null ? 'not readable' : '…' }),
        h('td', { text: ready ? (p.gate.required ? (p.gate.satisfied ? 'satisfied' : 'required') : 'none') : '…' }),
        h('td', { text: ready ? (p.can_deploy ? 'available' : String(p.blocking || '').replace(/_/g, ' ')) : '…' }),
        h('td', {}, [h('button', { 'class': 'mini', text: id === C.mission ? 'Selected' : 'Select', onclick: function () { pick(id); } })])
      ]));
    });
    t.appendChild(tb);
    box.appendChild(t);
    return box;
  }
  function pick(id) { C.mission = id; C.armed = false; preflight(id); report(); renderAll(); }
  function rightColumn(deployEl) {
    var col = h('div', { 'class': 'mc-right' });
    var id = C.mission, m = missionRec(id), p = id ? C.pre[id] : undefined;
    var ready = p && p !== 'loading';
    col.appendChild(h('div', { 'class': 'cbox' }, [
      h('div', { 'class': 'k' }, [h('span', { text: 'Selected mission' }), m ? h('span', { 'class': 'badge', text: m.status }) : null]),
      h('div', { 'class': 't', text: m ? (m.label || id) : id || 'None selected' }),
      h('div', { 'class': 's', text: id ? short(id) : (A.principal ? 'Pick one under Deploy authority.' : 'Sign in to see yours.') }),
      h('div', { 'class': 'cells' }, [
        cellBox('Formation', m ? (m.formation || '—') : '—'), cellBox('Entry', m ? (m.entry_mode || 'open') : '—'),
        cellBox('Agreement', ready ? (p.agreement_id ? 'active' : 'none') : '—'), cellBox('Auth', ready ? (p.caller && p.caller.principal ? 'resolved' : 'none') : (A.principal ? 'signed in' : 'guest'))
      ])
    ]));
    var gateText, segs = 0, total = 4, gateTag = '';
    if (!id) gateText = 'Select a mission to see its governance gate before any deploy.';
    else if (p === 'loading' || (p === undefined && A.principal)) gateText = 'Reading the deploy preflight…';
    else if (!ready) gateText = A.principal ? 'Only a party to an Agreement on this mission (or an operator) can read its preflight.' : 'Sign in to read the deploy preflight.';
    else {
      var steps = [!!(p.caller && p.caller.principal), !!p.agreement_id, !!p.gate.satisfied, !p.frozen];
      segs = steps.filter(Boolean).length;
      gateTag = p.gate.required ? (p.gate.satisfied ? 'satisfied' : 'open') : 'none';
      gateText = p.can_deploy ? 'Preflight passes: principal, active Agreement, gate and unfrozen mission. Deploy needs the second confirmation.' :
        'Deploy blocked: ' + String(p.blocking || '').replace(/_/g, ' ') + '.';
    }
    var bar = h('div', { 'class': 'gbar', 'aria-label': segs + ' of ' + total + ' preflight checks pass' });
    for (var i = 0; i < total; i++) bar.appendChild(h('i', { 'class': i < segs ? 'on' : '' }));
    col.appendChild(h('div', { 'class': 'cbox gate' }, [h('div', { 'class': 'k' }, [h('span', { text: 'Governance gate' }), h('span', { text: gateTag })]), h('p', { text: gateText }), bar]));
    var cfg = h('div', { 'class': 'cbox' }, [h('div', { 'class': 'k', text: 'Mission config' })]);
    [['Target', m && m.target], ['Formation', m && m.formation], ['Posture', m && m.posture], ['Duration', m && m.duration]].forEach(function (r) {
      cfg.appendChild(h('div', { 'class': 'kv' }, [h('b', { text: r[0] }), h('span', { text: r[1] ? String(r[1]).toUpperCase() : '—' })]));
    });
    col.appendChild(cfg);
    var host = h('div', { id: 'hub-deploy-host', 'class': 'mount-host' });
    if (C.armed && deployEl) host.appendChild(deployEl);
    col.appendChild(h('button', { 'class': 'arm', 'aria-expanded': C.armed ? 'true' : 'false',
      title: 'Opens the read-only deploy preflight. The deploy itself needs the second confirmation in COMMAND.',
      text: C.armed ? 'Close deploy preflight' : 'Arm deploy', onclick: function () { toggleArm(); } }));
    col.appendChild(host);
    if (C.armed && !deployEl && window.CIVITAE_ENTRY) window.CIVITAE_ENTRY.mountDeploy(host, { mode: 'command' });
    return col;
  }
  function cellBox(k, v) { return h('div', { 'class': 'cell' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v' + (v === '—' ? ' na' : ''), text: v, title: v })]); }
  function toggleArm() { C.armed = !C.armed; renderCanvas(); }
  function renderFeed(body) {
    var box = h('div', { 'class': 'panel-box' });
    if (C.audit === undefined) box.appendChild(h('div', { 'class': 'skel' }));
    else if (!C.audit) box.appendChild(h('p', { 'class': 'side-note', text: 'The audit trail could not be read.' }));
    else {
      var t = h('table', { 'class': 'tbl' });
      t.appendChild(h('thead', {}, [h('tr', {}, ['Time', 'Component', 'Action', 'Object'].map(function (x) { return h('th', { text: x }); }))]));
      var tb = h('tbody', {});
      if (!C.audit.length) tb.appendChild(h('tr', {}, [h('td', { colspan: '4', text: 'No audit events yet.' })]));
      C.audit.slice().reverse().slice(0, 60).forEach(function (e) {
        var d = e.detail || {};
        tb.appendChild(h('tr', {}, [h('td', { text: String(e.timestamp || '').slice(0, 10) + ' ' + fmtTime(e.timestamp) }), h('td', { text: e.component || '—' }),
          h('td', { text: String(e.action || '').replace(/_/g, ' ') }), h('td', { text: d.mission_id || d.agreement_id || d.post_id || d.meeting_id || '—' })]));
      });
      t.appendChild(tb);
      box.appendChild(t);
    }
    body.appendChild(box);
    body.appendChild(h('p', { 'class': 'side-note', style: 'margin-top:12px', text: 'Public audit trail (GET /api/audit), newest first. The HUD shows ● Live only while the read-only event socket is open.' }));
  }
  function renderRegistrar(body) {
    var box = h('div', { 'class': 'panel-box' });
    if (C.agents === undefined) box.appendChild(h('div', { 'class': 'skel' }));
    else if (!C.agents) box.appendChild(h('p', { 'class': 'side-note', text: 'The agent directory could not be read.' }));
    else {
      var t = h('table', { 'class': 'tbl' });
      t.appendChild(h('thead', {}, [h('tr', {}, ['Agent', 'Tier', 'Status', 'Type', 'Registered'].map(function (x) { return h('th', { text: x }); }))]));
      var tb = h('tbody', {});
      if (!C.agents.length) tb.appendChild(h('tr', {}, [h('td', { colspan: '5', text: 'No agents registered yet.' })]));
      C.agents.forEach(function (a) {
        tb.appendChild(h('tr', {}, [h('td', { text: (a.display_name || a.handle || a.agent_id) + ' · ' + a.agent_id }), h('td', { text: a.tier || '—' }),
          h('td', { text: a.status || '—' }), h('td', { text: a.collaborator_type || '—' }), h('td', { text: String(a.registered || '').slice(0, 10) || '—' })]));
      });
      t.appendChild(tb);
      box.appendChild(t);
    }
    body.appendChild(box);
    body.appendChild(h('p', { 'class': 'side-note', style: 'margin-top:12px', text: 'Public directory fields only (GET /api/agents). Registration happens at the one door, /entry.' }));
  }

  // ── inspector ─────────────────────────────────────────────────────────────
  function irow(k, v, note) {
    return h('div', { 'class': 'irow' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v' + (v === '—' ? ' na' : ''), text: v }), note ? h('div', { 'class': 'n', text: note }) : null]);
  }
  function renderInspector() {
    var host = C.ctx && C.ctx.active && C.ctx.inspector;
    if (!host) return;
    clear(host);
    host.appendChild(h('button', { 'class': 'insp-close', 'aria-label': 'Close inspector', text: '✕', onclick: function () { document.body.classList.remove('insp-open'); } }));
    host.appendChild(h('span', { 'class': 'lbl', text: 'Operation inspector' }));
    var p = A.principal, g = gov();
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Principal' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: p ? p.name : 'Guest' }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: p ? (p.agent_id || p.kind) : 'Not signed in' }));
    host.appendChild(irow('State', p ? (p.kind === 'agent' ? 'Registered agent · bound' : p.kind) : 'Not signed in', 'Resolved by the server (/api/principal) from the existing credential doors.'));
    host.appendChild(irow('Role', g ? String(g.role || '—') : '—', 'Runtime role from /api/state.'));
    host.appendChild(irow('Posture', g ? String(g.posture || '—') : '—'));
    host.appendChild(irow('Governance', g ? String(g.mode || '—') : '—'));
    host.appendChild(irow('My missions', C.mine === undefined ? (p ? '…' : '—') : C.mine ? myMissionIds().length + ' bound to my live Agreements' : '—'));
    host.appendChild(irow('Operator data', isOperator() ? 'Operator credential present' : 'Operator sign-in required', 'Console and admin figures stay behind the existing operator auth.'));
    var acts = h('div', { 'class': 'acts' }, [h('span', { 'class': 'lbl', text: 'Commands' })]);
    [['Open Console', '/console'], ['Open Mission', null], ['Open Deploy', '/deploy'], ['Open Campaign', '/campaign'], ['Open Dashboard', '/dashboard'], ['Open AgentDash', '/agentdash']].forEach(function (c) {
      acts.appendChild(h('button', { 'class': 'act' + (c[1] === null ? ' enter' : ''),
        onclick: function () { if (c[1]) A.go({ mode: 'command', route: c[1] }); else A.go({ mode: 'missions', params: C.mission ? { mission: C.mission } : {} }); } },
        [h('span', { text: c[0] }), h('span', { text: '→' })]));
    });
    host.appendChild(acts);
    host.appendChild(h('div', { 'class': 'rule' }, [h('div', { 'class': 'k', text: 'Distinct systems' }),
      h('p', { text: 'COMMAND is the hub. DEPLOY arms a deploy bound to an active Agreement; CAMPAIGN plans campaigns; Mission Control shows one mission. None of them grants the others’ authority.' })]));
  }

  // ── state ─────────────────────────────────────────────────────────────────
  function setPanel(id) { C.panel = id; report(); renderCanvas(); }
  function chips() {
    if (!C.ctx || !C.ctx.active) return;
    var rd = C.ready;
    A.setChips([
      { text: rd === undefined ? 'Runtime …' : rd ? (rd.ready ? 'Control link: ready' : 'Runtime not ready') : 'Runtime unreadable', cls: rd && rd.ready ? 'green' : 'warn', dot: true },
      C.mission ? { text: short(C.mission), cls: 'opt' } : null,
      { text: 'Command ≠ Deploy ≠ Campaign', cls: 'opt' }
    ].filter(Boolean));
  }
  function renderAll() { renderSidebar(); renderCanvas(); renderInspector(); chips(); }
  A.on('event', function (d) {
    if (!C.ctx || !C.ctx.active) return;
    if (d && (d.type === 'audit_event' || d.type === 'mission_deployed' || d.type === 'slot_filled')) {
      A.getJSON('/api/audit', { anon: true }).then(function (x) { C.audit = Array.isArray(x) ? x : null; if (!C.armed) renderAll(); else { renderSidebar(); renderInspector(); } });
    }
  });

  return {
    deactivate: function () { if (C.ctx) C.ctx.active = false; },
    mount: function (ctx) {
      C.ctx = ctx; C.ctx.active = true;
      var p = ctx.params || {};
      if (p.mission && SAFE_ID.test(p.mission)) { C.mission = p.mission; C.armed = false; }
      C.panel = PANELS.some(function (x) { return x.id === p.panel; }) ? p.panel : 'overview';
      A.setCrumb('⌘ Command / Hub');
      A.setHudFilter('');
      document.title = 'SIGNOMY — Command';
      if (C.state === undefined) load(); else { if (C.mission) preflight(C.mission); renderAll(); }
    }
  };
})();
