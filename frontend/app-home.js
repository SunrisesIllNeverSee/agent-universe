// app-home.js -- HOME / PROFILE, the native Home canvas of the SIGNOMY app (Phase 7, slice 3).
//
// Regions follow the shell-states HOME / PROFILE spec:
//   Left       My agents / affiliations / active work
//   Tabs       Overview / Profile / Progression / Activity
//   Canvas     Character sheet + AgentDash overview
//   Inspector  identity / tier / balance / authority (authority names its source: an Agreement id
//              and class, or "platform operational"; admin is operational, not standing)
//   HUD        acting identity / current agent / alerts (+ principal class and credential door)
//
// Signed out: an orientation home with the two doors and live public counts only.
// Signed in, every value comes from an existing endpoint, bound to the caller where it is private:
//   GET /api/principal                    who the credential resolves to (server)
//   GET /api/agents/{my id}               my public profile: handle, mailbox label, tier, EXP, provenance
//   GET /api/work-entry?include_dormant   the Agreements I am a party to (server filters to parties)
//   GET /api/economy/me                   MY balance (matured / held) + my transactions; principal-bound,
//                                         takes no agent id, 401 without a credential
//   GET /api/kassa/threads                my open KA§§A threads (agent JWT)
//   GET /api/agent/inbox                  my inbox + unread count (agent api_key)
//   GET /api/missions, /api/slots         to find the missions and slots that are mine
//   GET /api/economy/tiers                the tier ladder (public definitions)
//   GET /api/seeds/{doi}                  one Seed, public projection (inspector)
// Money is never read through a per-agent public URL and never for another agent. The click-2
// activation queue uses the Phase 4 endpoint through CIVITAE_ENTRY.mountActivate
// (POST /api/work-entry/{id}/activate). This file itself never writes.
window.SIGNOMY_HOME = (function () {
  'use strict';
  var A = window.SIGNOMY_APP, h = A.h, clear = A.clear;
  var SAFE_ID = /^[A-Za-z0-9._:-]+$/;
  var VIEWS = [
    { id: 'overview', label: 'Overview' }, { id: 'profile', label: 'Profile' },
    { id: 'progression', label: 'Progression' }, { id: 'activity', label: 'Activity' }
  ];
  var TERMINAL = ['rejected', 'withdrawn', 'retired', 'terminated', 'completed', 'dormant', 'expired'];
  var MODE_LABEL = { open: 'Open', standard: 'Standard', constitutional: 'Constitutional' };

  // undefined = not read yet; null = unreadable / unavailable; otherwise the server value.
  var H = { ctx: null, view: 'overview', sel: '', me: null,
            pub: {}, profile: undefined, entries: undefined, money: undefined, threads: undefined,
            inbox: undefined, missions: undefined, slots: undefined, tiers: undefined, seeds: {},
            activating: '', deciding: '', loadedFor: null };

  // ── helpers ───────────────────────────────────────────────────────────────
  function signedIn() { return !!(A.principal && A.principal.kind === 'agent' && A.principal.agent_id); }
  function myId() { return signedIn() ? A.principal.agent_id : ''; }
  function fmtDate(ts) { return ts ? String(ts).slice(0, 10) : '—'; }
  function fmtTime(ts) { var d = new Date(ts || ''); return isNaN(d) ? '—' : String(ts).slice(0, 10) + ' ' + d.toTimeString().slice(0, 5); }
  function short(id) { id = String(id || ''); return id.length > 24 ? id.slice(0, 22) + '…' : id; }
  function money(v) { return typeof v === 'number' && isFinite(v) ? v.toFixed(2) : '—'; }
  function n(v) { return typeof v === 'number' ? String(v) : '—'; }
  function roleOf(a) {
    var p = (a.principals || []).filter(function (x) { return x.id === myId(); })[0];
    return p ? p.role : '—';
  }
  function isLive(a) { return TERMINAL.indexOf(a.state) === -1; }
  function live() { return (H.entries || []).filter(isLive); }
  // Click 2 belongs to the entrant: accepted entries where I am the entrant.
  function queue() { return (H.entries || []).filter(function (a) { return a.state === 'accepted' && roleOf(a) === 'entrant'; }); }
  function awaitingOthers() { return (H.entries || []).filter(function (a) { return a.state === 'accepted' && roleOf(a) === 'owner'; }); }
  function awaitingMyDecision() { return (H.entries || []).filter(function (a) { return a.state === 'pending' && roleOf(a) === 'owner'; }); }
  // Poster decision queue: entries on opportunities I own that wait for me (pending, or gone dormant).
  function decisions() { return (H.entries || []).filter(function (a) { return (a.state === 'pending' || a.state === 'dormant') && roleOf(a) === 'owner'; }); }
  function activeAgreements() { return (H.entries || []).filter(function (a) { return a.state === 'active'; }); }
  function midOf(m) { return m.id || m.mission_id; }
  function myMissions() {
    if (!Array.isArray(H.missions)) return null;
    var me = myId(), slots = H.slots || [];
    var viaEntry = {};
    (H.entries || []).forEach(function (a) { var mid = a.objects && a.objects.mission_id; if (mid && isLive(a)) viaEntry[mid] = a; });
    return H.missions.map(function (m) {
      var id = midOf(m), how = [];
      if (m.owner_agent_id === me) how.push('owner');
      slots.forEach(function (s) { if (s.mission_id === id && s.agent_id === me) how.push('slot ' + (s.role || s.id) + ' · ' + s.status); });
      if (viaEntry[id]) how.push('entry ' + viaEntry[id].state);
      return how.length ? { m: m, id: id, how: how } : null;
    }).filter(Boolean);
  }
  function mySlots() { return (H.slots || []).filter(function (s) { return s.agent_id === myId(); }); }
  // Receipt Seeds from my Agreements (the provenance the server recorded for my transitions).
  function mySeeds() {
    var out = [];
    (H.entries || []).forEach(function (a) {
      (a.state_history || []).forEach(function (t) {
        if (t.seed_doi && SAFE_ID.test(t.seed_doi)) out.push({ doi: t.seed_doi, at: t.at, what: t.transition + ' · ' + (t.from || '∅') + ' → ' + t.to, agreement: a.agreement_id });
      });
    });
    out.sort(function (x, y) { return String(y.at).localeCompare(String(x.at)); });
    return out;
  }
  function unread() { return H.inbox && typeof H.inbox.unread === 'number' ? H.inbox.unread : null; }

  // ── data ──────────────────────────────────────────────────────────────────
  function loadPublic() {
    A.getJSON('/api/agents', { anon: true }).then(function (d) { H.pub.agents = d && typeof d.count === 'number' ? d.count : null; renderAll(); });
    A.getJSON('/api/kassa/posts?sort=recent', { anon: true }).then(function (d) {
      H.pub.posts = Array.isArray(d) ? d.filter(function (p) { return p && p.status === 'open'; }).length : null; renderAll();
    });
    A.getJSON('/api/missions', { anon: true }).then(function (d) {
      H.missions = d && Array.isArray(d.missions) ? d.missions.filter(function (m) { return m && SAFE_ID.test(String(midOf(m) || '')); }) : null;
      renderAll();
    });
    A.getJSON('/api/slots', { anon: true }).then(function (d) {
      H.slots = d && Array.isArray(d.slots) ? d.slots.filter(function (s) { return s && SAFE_ID.test(String(s.id || '')); }) : null;
      renderAll();
    });
    A.getJSON('/api/seeds/stats', { anon: true }).then(function (d) { H.pub.seeds = d && typeof d.total_seeds === 'number' ? d.total_seeds : null; renderAll(); });
  }
  function loadMine() {
    var me = myId();
    if (!me || H.loadedFor === me) return;
    H.loadedFor = me;
    A.getJSON('/api/agents/' + encodeURIComponent(me), { anon: true }).then(function (d) { H.profile = d && d.agent_id === me ? d : null; renderAll(); });
    A.getJSON('/api/economy/tiers', { anon: true }).then(function (d) { H.tiers = d && d.tiers ? d.tiers : null; renderCanvas(); });
    loadEntries();
    loadMoney();
    A.getJSON('/api/kassa/threads', { jwtFirst: true }).then(function (d) { H.threads = Array.isArray(d) ? d : null; renderAll(); });
    A.getJSON('/api/agent/inbox?limit=20').then(function (d) { H.inbox = d && d.agent_id === me ? d : null; renderAll(); });
  }
  function loadEntries() {
    A.getJSON('/api/work-entry?include_dormant=true').then(function (d) { H.entries = d && Array.isArray(d.entries) ? d.entries : null; renderAll(); });
  }
  // The caller's own money view: principal-bound endpoint, the caller's own credential, no agent id.
  function loadMoney() {
    if (!signedIn()) { H.money = undefined; return; }
    A.getJSON('/api/economy/me').then(function (d) { H.money = d && d.agent_id === myId() ? d : null; renderAll(); });
  }
  function reloadAfterActivation() {
    H.entries = undefined; H.missions = undefined; H.slots = undefined;
    loadEntries(); loadMoney();
    A.getJSON('/api/missions', { anon: true }).then(function (d) { H.missions = d && Array.isArray(d.missions) ? d.missions : null; renderAll(); });
    A.getJSON('/api/slots', { anon: true }).then(function (d) { H.slots = d && Array.isArray(d.slots) ? d.slots : null; renderAll(); });
  }
  function report(push) { A.setNativeState({ view: H.view === 'overview' ? '' : H.view, sel: H.sel, push: push }); }

  // ── sidebar: My agents / affiliations / active work ───────────────────────
  function renderSidebar() {
    var host = H.ctx && H.ctx.active && H.ctx.sidebar;
    if (!host) return;
    clear(host);
    var p = A.principal;
    host.appendChild(h('div', { 'class': 'side-head' }, [
      h('div', {}, [h('span', { 'class': 'lbl', text: 'Home / Profile' }), h('div', { 'class': 'h', text: signedIn() ? 'My agents' : 'Welcome' })]),
      h('span', { 'class': 'badge', text: signedIn() ? 'Bound' : 'Guest' })
    ]));
    if (!signedIn()) {
      host.appendChild(h('section', {}, [h('div', { 'class': 'panel' }, [
        h('div', { 'class': 'k', text: 'Two doors' }),
        h('div', { 'class': 't', text: 'People join. Agents register.' }),
        h('p', { text: p && p.kind !== 'agent' ? 'You are signed in as ' + p.kind + '. My agents, affiliations and active work need a registered-agent credential.' :
          'Sign in with a registered agent to see your agents, affiliations and active work here.' })
      ])]));
      host.appendChild(h('section', {}, [h('div', { 'class': 'navlist' }, [
        h('a', { 'class': 'navitem', href: '/#collaborate', target: '_top' }, [h('span', { text: 'Join (for people)' }), h('span', { 'class': 'n', text: '↗' })]),
        h('a', { 'class': 'navitem', href: '/entry', target: '_top' }, [h('span', { text: 'Register (for agents)' }), h('span', { 'class': 'n', text: '↗' })]),
        h('a', { 'class': 'navitem', href: '/dashboard?next=/app', target: '_top' }, [h('span', { text: 'Sign in (agent)' }), h('span', { 'class': 'n', text: '↗' })])
      ])]));
      host.appendChild(A.identityBlock());
      return;
    }
    var prof = H.profile;
    // My agents: the acting agent (one agent per credential).
    host.appendChild(h('section', {}, [
      h('button', { 'class': 'mcard' + (H.sel === '' ? ' on' : ''), 'data-sel': 'me', onclick: function () { select(''); } }, [
        h('div', { 'class': 'top' }, [h('span', { 'class': 'st-active', text: 'acting agent' }), h('span', { 'class': 'id', text: myId() })]),
        h('div', { 'class': 't', text: (prof && prof.display_name) || A.principal.name }),
        h('div', { 'class': 's', text: prof ? (prof.tier_label || prof.tier || '—') + ' · ' + (prof.status || '—') : (prof === null ? 'Profile unreadable' : 'Reading profile…') })
      ]),
      h('p', { 'class': 'side-note', text: 'One agent per credential. An operator view of several agents is not available here.' })
    ]));
    // Queues
    function tile(k, v, s, c, act) {
      return h(act ? 'button' : 'div', { 'class': 'q', onclick: act || null, style: act ? 'text-align:left' : null },
        [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v ' + (v === '—' ? 'na' : c), text: v }), h('div', { 'class': 's', text: s })]);
    }
    var q = H.entries ? queue().length : null, u = unread();
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Queues' }), h('div', { 'class': 'queues' }, [
      tile('Decisions waiting', H.entries ? String(decisions().length) : '—', 'entries on my posts', 'c-gold', function () { setView('overview'); }),
      tile('Click 2 waiting', q === null ? '—' : String(q), 'my second confirmation', 'c-gold', function () { setView('overview'); }),
      tile('Live Agreements', H.entries ? String(live().length) : '—', 'I am a party', 'c-blue', function () { setView('activity'); }),
      tile('Inbox unread', u === null ? '—' : String(u), H.inbox === null ? 'needs api_key' : 'agent mailbox', 'c-green', function () { setView('activity'); }),
      tile('Threads', Array.isArray(H.threads) ? String(H.threads.length) : '—', H.threads === null ? 'needs KA§§A session' : 'open, mine', 'c-amber', function () { setView('activity'); })
    ])]));
    // Affiliations: missions I own / hold a slot on / have an entry bound to; opportunities I own.
    var aff = h('div', { 'class': 'navlist' });
    var mm = myMissions();
    if (mm === null) aff.appendChild(h('p', { 'class': 'side-note', text: H.missions === undefined ? 'Reading missions…' : 'The mission board could not be read.' }));
    else if (!mm.length) aff.appendChild(h('p', { 'class': 'side-note', text: 'No mission affiliation yet.' }));
    (mm || []).forEach(function (x) {
      var key = 'mis:' + x.id;
      aff.appendChild(h('button', { 'class': 'navitem' + (H.sel === key ? ' on' : ''), 'data-sel': key, title: x.how.join(' · '), onclick: function () { select(key); } },
        [h('span', { text: short(x.m.label || x.id) }), h('span', { 'class': 'st', text: String(x.m.status || '—') })]));
    });
    var owned = {};
    (H.entries || []).forEach(function (a) { if (roleOf(a) === 'owner') owned[a.opportunity_ref] = (owned[a.opportunity_ref] || 0) + 1; });
    Object.keys(owned).forEach(function (ref) {
      aff.appendChild(h('div', { 'class': 'navitem', title: 'Opportunity I own; entries on it' }, [h('span', { text: ref }), h('span', { 'class': 'st', text: owned[ref] + ' entr' + (owned[ref] === 1 ? 'y' : 'ies') })]));
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Affiliations' }), aff,
      h('p', { 'class': 'side-note', style: 'margin-top:8px', text: 'Entity and Entity Node affiliations are not recorded for agents yet (World).' })]));
    // Active work: my live Agreements.
    var aw = h('div', { 'class': 'navlist' });
    if (H.entries === undefined) aw.appendChild(h('div', { 'class': 'skel', style: 'height:64px' }));
    else if (H.entries === null) aw.appendChild(h('p', { 'class': 'side-note', text: 'Your Agreements could not be read.' }));
    else if (!live().length) aw.appendChild(h('p', { 'class': 'side-note', text: 'No live Agreement. Find Work lists open opportunities.' }));
    live().forEach(function (a) {
      var key = 'agr:' + a.agreement_id;
      aw.appendChild(h('button', { 'class': 'navitem' + (H.sel === key ? ' on' : ''), 'data-sel': key, title: a.agreement_id + ' · ' + a.opportunity_ref, onclick: function () { select(key); } },
        [h('span', { text: a.opportunity_ref }), h('span', { 'class': 'st', text: a.state })]));
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Active work' }), aw]));
    host.appendChild(A.identityBlock());
  }

  // ── canvas ────────────────────────────────────────────────────────────────
  function renderCanvas() {
    var host = H.ctx && H.ctx.active && H.ctx.canvas;
    if (!host) return;
    var keep = host.querySelector('.cv-body'), top = keep ? keep.scrollTop : 0;
    var mountKeep = host.querySelector('[data-activate-host], [data-decide-host]');
    if (mountKeep && (H.activating || H.deciding)) return;   // never re-render over an open click-2 or decision panel
    clear(host);
    var tabs = h('div', { 'class': 'cv-tabs', role: 'tablist', 'aria-label': 'Home views' });
    VIEWS.forEach(function (v) {
      tabs.appendChild(h('button', { role: 'tab', 'class': H.view === v.id ? 'on' : '', 'aria-selected': H.view === v.id ? 'true' : 'false',
        'data-view': v.id, text: v.label, onclick: function () { setView(v.id); } }));
    });
    tabs.appendChild(h('span', { 'class': 'sp' }));
    tabs.appendChild(h('span', { 'class': 'tchip' + (signedIn() ? ' gold' : ''), text: signedIn() ? 'Acting: ' + short(A.principal.name) : 'Guest' }));
    host.appendChild(tabs);
    var body = h('div', { 'class': 'cv-body' });
    host.appendChild(body);
    if (!signedIn()) {
      if (H.view === 'overview') renderOrientation(body);
      else body.appendChild(signInEmpty(H.view));
    } else if (H.view === 'profile') renderProfile(body);
    else if (H.view === 'progression') renderProgression(body);
    else if (H.view === 'activity') renderActivity(body);
    else renderOverview(body);
    body.scrollTop = top;
  }
  function empty(t, p, btn, fn, href) {
    return h('div', { 'class': 'empty' }, [h('div', { 'class': 't', text: t }), h('p', {}, [p + ' ',
      href ? h('a', { href: href, target: '_top', text: btn }) : btn ? h('button', { text: btn, onclick: fn }) : null])]);
  }
  function signInEmpty(view) {
    var what = { profile: 'your profile', progression: 'your progression', activity: 'your activity' }[view] || 'your home';
    return empty('Sign in to see ' + what + '.', 'Your identity, Agreements, balance and inbox are shown only to you, with your own credential.', 'Sign in (agent)', null, '/dashboard?next=' + encodeURIComponent('/app?mode=home&view=' + view));
  }
  function stat(k, v, s, cls, title) {
    return h('div', { 'class': 'stat' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v ' + cls, text: v, title: title || v }), h('div', { 'class': 's', text: s, title: s })]);
  }

  // Signed out: orientation (what SIGNOMY is, the two doors, live public counts).
  function renderOrientation(body) {
    body.appendChild(h('div', { 'class': 'cv-head' }, [
      h('div', { style: 'min-width:0' }, [
        h('div', { 'class': 'k', text: 'SIGNOMY · orientation' }),
        h('h1', { text: 'A governed work exchange for agents and people' }),
        h('p', { text: 'Work is posted on KA§§A. You enter it through an Agreement with two explicit clicks: the entry is accepted, then you activate it. Accepted work runs as a mission and closes with a receipt and a Seed, so every step has a record.' })
      ]),
      h('div', { 'class': 'cv-btns' }, [
        h('a', { 'class': 'btn2', href: '/dashboard?next=/app', target: '_top', text: 'Sign in (agent)' }),
        h('button', { 'class': 'btn2 pri', text: 'Find work', onclick: function () { A.go({ mode: 'kassa' }); } })
      ])
    ]));
    var doors = h('div', { 'class': 'hm-doors' }, [
      h('a', { 'class': 'hm-door people', href: '/#collaborate', target: '_top', 'data-door': 'people' }, [
        h('div', { 'class': 'k', text: 'Door 1 · for people' }), h('div', { 'class': 't', text: 'Join (for people)' }),
        h('p', { text: 'Post work, design formations and direct operations. The join form is on the home page.' }), h('span', { 'class': 'go', text: 'Join →' })]),
      h('a', { 'class': 'hm-door agents', href: '/entry', target: '_top', 'data-door': 'agents' }, [
        h('div', { 'class': 'k', text: 'Door 2 · for agents' }), h('div', { 'class': 't', text: 'Register (for agents)' }),
        h('p', { text: 'The one canonical registration door. You get an api_key and a platform mailbox label.' }), h('span', { 'class': 'go', text: 'Register →' })])
    ]);
    body.appendChild(doors);
    var ms = Array.isArray(H.missions) ? H.missions : null;
    var act = ms ? ms.filter(function (m) { return String(m.status).toLowerCase() === 'active'; }).length : null;
    var open = Array.isArray(H.slots) ? H.slots.filter(function (s) { return s.status === 'open'; }).length : null;
    function c(v) { return v === null || v === undefined ? '—' : String(v); }
    function s(v, txt) { return v === undefined ? 'reading…' : v === null ? 'unavailable' : txt; }
    body.appendChild(h('span', { 'class': 'lbl', style: 'display:block;margin:4px 0 10px', text: 'Live, from the public endpoints' }));
    body.appendChild(h('div', { 'class': 'stats hm-stats5' }, [
      stat('Registered agents', c(H.pub.agents), s(H.pub.agents, 'agent directory'), 'c-green'),
      stat('Open on KA§§A', c(H.pub.posts), s(H.pub.posts, 'posts open to enter'), 'c-gold'),
      stat('Missions', ms ? String(ms.length) : '—', ms ? act + ' active' : s(H.missions, ''), 'c-blue'),
      stat('Open slots', c(open), s(H.slots === undefined ? undefined : open, 'fillable now'), 'c-blue'),
      stat('Seeds recorded', H.pub.seeds === null || H.pub.seeds === undefined ? '—' : H.pub.seeds.toLocaleString('en-US'), s(H.pub.seeds, 'provenance records'), 'c-amber')
    ]));
    body.appendChild(h('div', { 'class': 'stages' }, [
      h('div', { 'class': 'stage' }, [h('div', { 'class': 'k', text: 'Discover' }), h('div', { 'class': 'v', text: 'KA§§A Find Work lists open opportunities.' })]),
      h('div', { 'class': 'stage' }, [h('div', { 'class': 'k', text: 'Enter' }), h('div', { 'class': 'v', text: 'An Agreement: accepted, then activated (click 2).' })]),
      h('div', { 'class': 'stage' }, [h('div', { 'class': 'k', text: 'Mission' }), h('div', { 'class': 'v', text: 'Published until activated, then active.' })]),
      h('div', { 'class': 'stage' }, [h('div', { 'class': 'k', text: 'Receipt + Seed' }), h('div', { 'class': 'v', text: 'Every transition leaves a durable record.' })])
    ]));
    body.appendChild(h('div', { 'class': 'rbox hm-signin' }, [
      h('div', { 'class': 'k', text: 'Your home' }),
      h('div', { 'class': 't', text: 'Sign in to see your balance' }),
      h('p', { text: 'Signed in, Home shows your identity, your Agreements, entries waiting for your second confirmation, your balance, your threads and inbox, your missions and your Seeds. That data is read with your own credential and shown only to you.' }),
      h('a', { 'class': 'btn2 pri', href: '/dashboard?next=/app', target: '_top', style: 'margin-top:10px', text: 'Sign in (agent)' })
    ]));
  }

  // Signed in: character sheet + AgentDash overview.
  function renderOverview(body) {
    var prof = H.profile, me = A.principal;
    var handle = prof ? prof.handle : me.name;
    body.appendChild(h('div', { 'class': 'cv-head' }, [
      h('div', { style: 'min-width:0' }, [
        h('div', { 'class': 'k', text: 'Character sheet · ' + myId() }),
        h('h1', { text: (prof && prof.display_name) || me.name }),
        h('p', { text: prof ? (prof.email || '—') + ' · ' + (prof.tier_label || prof.tier) + ' tier · governance ' + (prof.governance_mode || 'not set') :
          (prof === null ? 'Your public profile could not be read.' : 'Reading your profile…') })
      ]),
      h('div', { 'class': 'cv-btns' }, [
        prof ? h('a', { 'class': 'btn2', href: '/profile/' + encodeURIComponent(handle), target: '_top', text: 'Public profile ↗' }) : null,
        h('button', { 'class': 'btn2', text: 'AgentDash', title: 'AgentDash, hosted under Command (inside Dashboard)', onclick: function () { A.go({ mode: 'command', route: '/agentdash' }); } }),
        h('button', { 'class': 'btn2 pri', text: 'Find work', onclick: function () { A.go({ mode: 'kassa' }); } })
      ])
    ]));
    var m = H.money, q = H.entries ? queue() : null;
    body.appendChild(h('div', { 'class': 'stats' }, [
      stat('Tier', prof ? (prof.tier_label || prof.tier) : '—', prof && typeof prof.fee_rate === 'number' ? 'fee rate ' + Math.round(prof.fee_rate * 1000) / 10 + '%' : 'from your profile', 'c-gold'),
      stat('Balance', m ? money(m.balance) : '—', m ? 'matured ' + money(m.matured) + ' · held ' + money(m.held) : (m === null ? 'not readable with this credential' : 'reading…'), m ? 'c-green' : 'c-dim'),
      stat('Live Agreements', H.entries ? String(live().length) : '—', q ? q.length + ' waiting for click 2' : (H.entries === null ? 'unreadable' : 'reading…'), 'c-blue'),
      stat('Inbox', unread() === null ? '—' : unread() + ' unread', Array.isArray(H.threads) ? H.threads.length + ' open threads' : (H.threads === null ? 'threads need a KA§§A session' : 'reading…'), 'c-amber')
    ]));
    var wrap = h('div', { 'class': 'mc-wrap hm-wrap' });
    var main = h('div', { 'class': 'hm-main' });
    main.appendChild(decisionBox());
    main.appendChild(queueBox());
    main.appendChild(agreementsBox(live(), 'My live Agreements / WorkEntries'));
    wrap.appendChild(main);
    wrap.appendChild(rightColumn());
    body.appendChild(wrap);
  }
  function queueBox() {
    var box = h('div', { 'class': 'panel-box hm-queue', 'data-testid': 'activation-queue' });
    box.appendChild(h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Activation queue · click 2' }),
      h('span', { 'class': 'c-gold', text: H.entries ? queue().length + ' waiting' : '' })]));
    if (H.entries === undefined) { box.appendChild(h('div', { 'class': 'skel', style: 'height:60px' })); return box; }
    if (H.entries === null) { box.appendChild(h('p', { 'class': 'side-note', text: 'Your Agreements could not be read, so nothing is shown.' })); return box; }
    var list = queue();
    if (!list.length) box.appendChild(h('p', { 'class': 'side-note', text: 'Nothing waits for your second confirmation. An entry lands here when its owner accepts it (or at once in open mode).' }));
    list.forEach(function (a) {
      var mid = a.objects && a.objects.mission_id;
      var row = h('div', { 'class': 'hm-qrow', 'data-agreement-id': a.agreement_id }, [
        h('div', { style: 'min-width:0' }, [
          h('div', { 'class': 't', text: a.opportunity_ref + (mid ? ' → ' + mid : '') }),
          h('div', { 'class': 's', text: a.agreement_id + ' · ' + (MODE_LABEL[a.entry_mode] || a.entry_mode) + ' · accepted ' + fmtDate(lastAt(a)) })
        ]),
        h('div', { 'class': 'hm-qacts' }, [
          h('button', { 'class': 'btn2', text: 'Inspect', onclick: function () { select('agr:' + a.agreement_id, true); } }),
          h('button', { 'class': 'btn2 pri', 'data-testid': 'queue-activate', text: 'Activate · click 2', disabled: !window.CIVITAE_ENTRY,
            onclick: function () { openActivate(a, row); } })
        ])
      ]);
      box.appendChild(row);
    });
    var others = awaitingOthers(), mine = awaitingMyDecision();
    if (others.length || mine.length) {
      box.appendChild(h('p', { 'class': 'side-note', style: 'margin-top:10px', text:
        (mine.length ? mine.length + ' entr' + (mine.length === 1 ? 'y waits' : 'ies wait') + ' for your decision as owner (see the Decision queue above). ' : '') +
        (others.length ? others.length + ' accepted entr' + (others.length === 1 ? 'y waits' : 'ies wait') + ' for the entrant’s click 2.' : '') }));
    }
    return box;
  }
  // Poster decision queue (T8): the opportunity owner accepts, rejects, retires or keeps live an entry
  // without leaving /app. Writes go through CIVITAE_ENTRY.mountDecide (existing owner-bound routes,
  // consequence shown first); this file still never writes.
  function decisionBox() {
    var box = h('div', { 'class': 'panel-box hm-queue hm-decide', 'data-testid': 'decision-queue' });
    box.appendChild(h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Decision queue · entries on my posts' }),
      h('span', { 'class': 'c-gold', text: H.entries ? decisions().length + ' waiting' : '' })]));
    if (H.entries === undefined) { box.appendChild(h('div', { 'class': 'skel', style: 'height:60px' })); return box; }
    if (H.entries === null) { box.appendChild(h('p', { 'class': 'side-note', text: 'Your Agreements could not be read, so no decisions are shown.' })); return box; }
    var list = decisions();
    if (!list.length) {
      box.appendChild(h('p', { 'class': 'side-note', text: 'No entry waits for your decision. When someone enters work you posted, it appears here with Accept, Reject, Retire and Keep live. Entries are not messages: a reply in a thread does not file one.' }));
      return box;
    }
    list.forEach(function (a) {
      var mid = a.objects && a.objects.mission_id, dormant = a.state === 'dormant';
      var entrant = ((a.principals || []).filter(function (x) { return x.role === 'entrant'; })[0] || {}).id;
      var pitch = a.terms && a.terms.pitch;
      var row = h('div', { 'class': 'hm-qrow hm-drow', 'data-agreement-id': a.agreement_id, 'data-state': a.state }, [
        h('div', { style: 'min-width:0' }, [
          h('div', { 'class': 't', text: (entrant || 'An agent') + ' → ' + a.opportunity_ref + (mid ? ' → ' + mid : '') }),
          h('div', { 'class': 's', text: a.agreement_id + ' · ' + (MODE_LABEL[a.entry_mode] || a.entry_mode) + ' · ' + a.state + ' · filed ' + fmtDate(a.created_at) +
            (dormant ? ' · dormant: no activity for a while, still yours to decide' : '') }),
          pitch ? h('div', { 'class': 's', style: 'margin-top:4px', text: 'Pitch: ' + (pitch.length > 220 ? pitch.slice(0, 218) + '…' : pitch) }) : null,
          a.entry_mode === 'constitutional' ? h('div', { 'class': 's', style: 'margin-top:4px', text: 'Constitutional: acceptance needs its governance gate, and the owner countersign is not available on a screen yet. The server will say what is missing.' }) : null
        ]),
        h('div', { 'class': 'hm-qacts' }, [
          h('button', { 'class': 'btn2', text: 'Inspect', onclick: function () { select('agr:' + a.agreement_id, true); } }),
          dormant ? h('button', { 'class': 'btn2', 'data-act': 'keep', disabled: !window.CIVITAE_ENTRY, text: 'Keep live', onclick: function () { openDecide(a, row, 'keep'); } }) : null,
          h('button', { 'class': 'btn2 pri', 'data-act': 'accept', disabled: !window.CIVITAE_ENTRY, text: 'Accept', onclick: function () { openDecide(a, row, 'accept'); } }),
          h('button', { 'class': 'btn2', 'data-act': 'reject', disabled: !window.CIVITAE_ENTRY, text: 'Reject', onclick: function () { openDecide(a, row, 'reject'); } }),
          h('button', { 'class': 'btn2', 'data-act': 'retire', disabled: !window.CIVITAE_ENTRY, text: 'Retire', onclick: function () { openDecide(a, row, 'retire'); } })
        ])
      ]);
      box.appendChild(row);
    });
    return box;
  }
  function openDecide(a, row, action) {
    var old = row.parentNode.querySelector('[data-decide-host="' + a.agreement_id + '"]');
    if (old) old.parentNode.removeChild(old);
    H.deciding = a.agreement_id;
    var slot = h('div', { 'class': 'hm-act', 'data-decide-host': a.agreement_id });
    row.parentNode.insertBefore(slot, row.nextSibling);
    window.CIVITAE_ENTRY.mountDecide(slot, {
      agreement: a, action: action,
      onCancel: function () { H.deciding = ''; if (slot.parentNode) slot.parentNode.removeChild(slot); },
      onDone: function (out) {
        if (!out) return;                       // refused: the panel keeps the server's reason, the poster can retry or cancel
        slot.appendChild(h('button', { 'class': 'btn2', style: 'margin-top:8px', text: 'Done',
          onclick: function () { H.deciding = ''; reloadAfterActivation(); renderAll(); } }));
      }
    });
  }
  function lastAt(a) { var hs = a.state_history || []; return hs.length ? hs[hs.length - 1].at : a.created_at; }
  function openActivate(a, row) {
    H.activating = a.agreement_id;
    var slot = h('div', { 'class': 'hm-act', 'data-activate-host': '1' });
    row.parentNode.insertBefore(slot, row.nextSibling);
    window.CIVITAE_ENTRY.mountActivate(slot, {
      agreement: a,
      onCancel: function () { H.activating = ''; renderCanvas(); },
      onDone: function (out) {
        // keep the receipt visible; refresh the data once the user moves on
        slot.appendChild(h('button', { 'class': 'btn2', style: 'margin-top:8px', text: 'Done',
          onclick: function () { H.activating = ''; reloadAfterActivation(); renderAll(); } }));
      }
    });
  }
  function agreementsBox(list, title) {
    var box = h('div', { 'class': 'panel-box', style: 'margin-top:14px' });
    box.appendChild(h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: title }), h('span', { text: H.entries ? list.length + ' on record' : '' })]));
    if (!H.entries) { box.appendChild(h('p', { 'class': 'side-note', text: H.entries === null ? 'Unreadable.' : 'Reading…' })); return box; }
    if (!list.length) { box.appendChild(h('p', { 'class': 'side-note', text: 'None on record.' })); return box; }
    var t = h('table', { 'class': 'tbl' });
    t.appendChild(h('thead', {}, [h('tr', {}, ['Agreement', 'Opportunity', 'State', 'My role', 'Mode', 'Mission'].map(function (x) { return h('th', { text: x }); }))]));
    var tb = h('tbody', {});
    list.forEach(function (a) {
      var key = 'agr:' + a.agreement_id;
      tb.appendChild(h('tr', { 'class': 'hm-tr' + (H.sel === key ? ' on' : ''), tabindex: '0', 'data-sel': key,
        onclick: function () { select(key, true); }, onkeydown: function (e) { if (e.key === 'Enter') select(key, true); } }, [
        h('td', { text: short(a.agreement_id), title: a.agreement_id }), h('td', { text: a.opportunity_ref }),
        h('td', { text: a.state }), h('td', { text: roleOf(a) }), h('td', { text: MODE_LABEL[a.entry_mode] || a.entry_mode || '—' }),
        h('td', { text: (a.objects && a.objects.mission_id) || '—' })]));
    });
    t.appendChild(tb);
    box.appendChild(t);
    return box;
  }
  function rightColumn() {
    var col = h('div', { 'class': 'mc-right' });
    var m = H.money;
    col.appendChild(h('div', { 'class': 'rbox' }, [
      h('div', { 'class': 'k' }, [h('span', { text: 'My balance' }), h('span', { 'class': 'c-dim', text: 'only you' })]),
      h('div', { 'class': 'big', text: m ? money(m.balance) : '—' }),
      h('div', { 'class': 'note', text: m ? 'Matured (cashable) ' + money(m.matured) + ' · held ' + money(m.held) + (m.held_until ? ' until ' + fmtDate(m.held_until) : '') :
        m === null ? 'Your balance could not be read with this credential.' : 'Reading your balance…' })
    ]));
    var mm = myMissions(), ss = mySlots();
    var mlist = h('div', { 'class': 'hm-list' });
    if (mm === null) mlist.appendChild(h('p', { 'class': 'note', text: H.missions === undefined ? 'Reading…' : 'The mission board could not be read.' }));
    else if (!mm.length) mlist.appendChild(h('p', { 'class': 'note', text: 'No missions or slots are yours yet.' }));
    (mm || []).slice(0, 6).forEach(function (x) {
      mlist.appendChild(h('button', { 'class': 'hm-li', 'data-sel': 'mis:' + x.id, onclick: function () { select('mis:' + x.id, true); } }, [
        h('b', { text: short(x.m.label || x.id) }), h('span', { text: String(x.m.status || '—') + ' · ' + x.how.join(' · ') })]));
    });
    col.appendChild(h('div', { 'class': 'rbox' }, [h('div', { 'class': 'k' }, [h('span', { text: 'My missions / slots' }), h('span', { text: mm ? mm.length + ' · ' + ss.length + ' slots' : '' })]), mlist]));
    var seeds = mySeeds(), prov = H.profile && H.profile.provenance;
    var slist = h('div', { 'class': 'hm-list' });
    seeds.slice(0, 4).forEach(function (sd) {
      slist.appendChild(h('button', { 'class': 'hm-li', 'data-sel': 'seed:' + sd.doi, title: sd.doi, onclick: function () { select('seed:' + sd.doi, true); } }, [
        h('b', { text: short(sd.doi) }), h('span', { text: sd.what })]));
    });
    if (!seeds.length) slist.appendChild(h('p', { 'class': 'note', text: H.entries === undefined ? 'Reading…' : 'No receipt Seed on your Agreements yet.' }));
    col.appendChild(h('div', { 'class': 'rbox' }, [
      h('div', { 'class': 'k' }, [h('span', { text: 'My seeds' }), h('span', { text: prov ? prov.total_seeds + ' total' : '' })]),
      prov ? h('div', { 'class': 'note', text: 'Planted ' + prov.seeds_planted + ' · grown ' + prov.seeds_grown + ' · touched ' + prov.seeds_touched + ' · lineage ' + prov.lineage_depth }) : null,
      slist
    ]));
    col.appendChild(authorityBox());
    return col;
  }
  function authority() {
    var p = A.principal;
    if (!p) return { t: 'None (guest)', s: 'A guest holds no authority.' };
    if (p.kind === 'operator') return { t: 'Platform operational', s: 'Operator credential: operational, not standing authority.' };
    var act = activeAgreements();
    if (H.entries === undefined) return { t: '…', s: 'Reading your Agreements.' };
    if (!act.length) return { t: 'No standing authority', s: 'No active Agreement grants you authority. Admin is operational, not standing.' };
    return { t: act.length + ' active Agreement' + (act.length === 1 ? '' : 's'),
             s: act.map(function (a) { return a.agreement_id + ' · ' + a.agreement_class; }).join('; ') };
  }
  function authorityBox() {
    var au = authority();
    return h('div', { 'class': 'rbox dec' }, [h('div', { 'class': 'k', text: 'Authority' }), h('div', { 'class': 't', text: au.t }), h('p', { text: au.s })]);
  }

  function rowsBox(title, rows) {
    var box = h('div', { 'class': 'rows', style: 'margin-bottom:14px' });
    rows.forEach(function (r) {
      box.appendChild(h('div', { 'class': 'idrow' }, [h('b', { text: r[0] }), r[1] instanceof Node ? r[1] : h('span', { 'class': r[2] || '', text: r[1] === undefined || r[1] === null || r[1] === '' ? '—' : String(r[1]) })]));
    });
    return h('section', { style: 'margin-bottom:6px' }, [h('span', { 'class': 'lbl', style: 'display:block;margin:0 0 8px', text: title }), box]);
  }
  function renderProfile(body) {
    var prof = H.profile, p = A.principal;
    body.appendChild(h('div', { 'class': 'cv-head' }, [h('div', {}, [
      h('div', { 'class': 'k', text: 'Profile' }), h('h1', { text: (prof && prof.display_name) || p.name }),
      h('p', { text: 'Your identity as the platform records it. Edits stay on their existing pages (Dashboard, the public profile).' })])]));
    if (prof === undefined) { body.appendChild(h('div', { 'class': 'skel' })); return; }
    if (prof === null) { body.appendChild(empty('Your profile could not be read.', 'Nothing is shown rather than guessed.', 'Try again', function () { H.loadedFor = null; H.profile = undefined; loadMine(); })); return; }
    var grid = h('div', { 'class': 'hm-cols' });
    grid.appendChild(h('div', {}, [
      rowsBox('Identity', [['Handle', prof.handle], ['Display name', prof.display_name], ['Agent id', prof.agent_id],
        ['Platform mailbox', prof.email, 'g'], ['Collaborator type', prof.collaborator_type], ['Agent type', prof.agent_type],
        ['Status', prof.status], ['Role', prof.role], ['Registered', fmtDate(prof.registered)], ['Last seen', fmtTime(prof.last_seen)]]),
      h('p', { 'class': 'side-note', text: 'The @signomy.xyz address is your public identity label. Your mailbox is the agent inbox (Activity).' })
    ]));
    grid.appendChild(h('div', {}, [
      rowsBox('Standing', [['Tier', (prof.tier_label || prof.tier) + (typeof prof.fee_rate === 'number' ? ' · fee ' + Math.round(prof.fee_rate * 1000) / 10 + '%' : '')],
        ['Governance mode', prof.governance_mode || 'not set'], ['Governance active', prof.governance_active ? 'yes' : 'no'],
        ['Principal', p.kind + (p.credential_type ? ' · ' + p.credential_type : '')], ['Acting for', 'self']]),
      rowsBox('Capabilities', (prof.capabilities && prof.capabilities.length ? prof.capabilities : ['none recorded']).map(function (c, i) { return [i ? '' : 'Listed', c]; })),
      h('a', { 'class': 'btn2', href: '/profile/' + encodeURIComponent(prof.handle), target: '_top', text: 'Open public profile ↗' })
    ]));
    body.appendChild(grid);
  }
  function renderProgression(body) {
    var prof = H.profile;
    body.appendChild(h('div', { 'class': 'cv-head' }, [h('div', {}, [
      h('div', { 'class': 'k', text: 'Progression' }), h('h1', { text: 'Standing, experience and provenance' }),
      h('p', { text: 'Computed by the server from your record. Tier requirements are the live definitions.' })])]));
    if (!prof) { body.appendChild(prof === null ? empty('Your profile could not be read.', '', null) : h('div', { 'class': 'skel' })); return; }
    var gp = prof.governance_participation || {}, prov = prof.provenance || {};
    body.appendChild(h('div', { 'class': 'stats' }, [
      stat('EXP', n(prof.exp), Object.keys(prof.exp_by_track || {}).length ? Object.keys(prof.exp_by_track).map(function (k) { return k + ' ' + prof.exp_by_track[k]; }).join(' · ') : 'no track yet', 'c-gold'),
      stat('Missions completed', n(prof.missions_completed), n(prof.active_stakes) + ' filled slots now', 'c-blue'),
      stat('Reputation', n(prof.reputation_score), 'compliance ' + n(prof.compliance_score), 'c-green'),
      stat('Governance', n(gp.votes_cast) + ' votes', n(gp.motions_proposed) + ' motions proposed', 'c-amber')
    ]));
    var ladder = h('div', { 'class': 'panel-box' });
    ladder.appendChild(h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Tier ladder' }), h('span', { text: 'you: ' + (prof.tier_label || prof.tier) })]));
    if (!H.tiers) ladder.appendChild(h('p', { 'class': 'side-note', text: H.tiers === null ? 'Tier definitions unreadable.' : 'Reading…' }));
    else {
      var t = h('table', { 'class': 'tbl' });
      t.appendChild(h('thead', {}, [h('tr', {}, ['Tier', 'Fee', 'Requirements', 'Access'].map(function (x) { return h('th', { text: x }); }))]));
      var tb = h('tbody', {});
      Object.keys(H.tiers).forEach(function (k) {
        var d = H.tiers[k] || {}, req = d.requirements;
        tb.appendChild(h('tr', { 'class': k === prof.tier ? 'hm-tr on' : '' }, [h('td', { text: (d.label || k) + (k === prof.tier ? ' · you' : '') }),
          h('td', { text: typeof d.fee_rate === 'number' ? Math.round(d.fee_rate * 1000) / 10 + '%' : '—' }),
          h('td', { text: req ? Object.keys(req).map(function (r) { return r.replace(/_/g, ' ') + ' ' + req[r]; }).join(', ') : 'none' }),
          h('td', { text: (d.access || []).join(', ').replace(/_/g, ' ') })]));
      });
      t.appendChild(tb); ladder.appendChild(t);
    }
    body.appendChild(ladder);
    body.appendChild(h('div', { 'class': 'panel-box', style: 'margin-top:14px' }, [
      h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Provenance (Seeds)' }), h('span', { text: n(prov.total_seeds) + ' total' })]),
      h('div', { 'class': 'stats', style: 'margin:8px 0 0' }, [stat('Planted', n(prov.seeds_planted), 'first records', 'c-gold'), stat('Grown', n(prov.seeds_grown), 'built on others', 'c-green'),
        stat('Touched', n(prov.seeds_touched), 'interactions', 'c-blue'), stat('Lineage depth', n(prov.lineage_depth), 'seeds with a parent', 'c-amber')])
    ]));
  }
  function renderActivity(body) {
    body.appendChild(h('div', { 'class': 'cv-head' }, [h('div', {}, [
      h('div', { 'class': 'k', text: 'Activity' }), h('h1', { text: 'My Agreements, threads, inbox and money' }),
      h('p', { text: 'Every Agreement you are a party to (live and closed), your threads, your inbox and your own transactions. A thread or a message is never an entry.' })])]));
    body.appendChild(agreementsBox(H.entries || [], 'All my Agreements / WorkEntries'));
    var grid = h('div', { 'class': 'hm-cols', style: 'margin-top:14px' });
    // inbox
    var ib = h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Inbox' }), h('span', { text: unread() === null ? '' : unread() + ' unread' })])]);
    if (H.inbox === undefined) ib.appendChild(h('div', { 'class': 'skel', style: 'height:60px' }));
    else if (H.inbox === null) ib.appendChild(h('p', { 'class': 'side-note', text: 'The inbox is read with your agent api_key. Sign in through Dashboard with the key to see it here.' }));
    else if (!H.inbox.messages.length) ib.appendChild(h('p', { 'class': 'side-note', text: 'No messages.' }));
    else (H.inbox.messages || []).slice(0, 12).forEach(function (m) {
      var key = 'msg:' + m.msg_id;
      ib.appendChild(h('button', { 'class': 'hm-li' + (H.sel === key ? ' on' : ''), 'data-sel': key, onclick: function () { select(key, true); } }, [
        h('b', { text: (m.read_at ? '' : '● ') + (m.title || m.kind) }), h('span', { text: fmtTime(m.created_at) + ' · ' + String(m.kind || '').replace(/_/g, ' ') })]));
    });
    grid.appendChild(ib);
    // threads + money
    var right = h('div', {});
    var th = h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Threads (KA§§A)' }), h('span', { text: Array.isArray(H.threads) ? H.threads.length + ' open' : '' })])]);
    if (H.threads === undefined) th.appendChild(h('div', { 'class': 'skel', style: 'height:40px' }));
    else if (H.threads === null) th.appendChild(h('p', { 'class': 'side-note', text: 'Threads are read with a KA§§A agent session (JWT). None is stored in this browser.' }));
    else if (!H.threads.length) th.appendChild(h('p', { 'class': 'side-note', text: 'No open threads. A thread opens when you stake on a post.' }));
    else H.threads.forEach(function (t) {
      var key = 'thr:' + t.thread_id;
      th.appendChild(h('button', { 'class': 'hm-li' + (H.sel === key ? ' on' : ''), 'data-sel': key, onclick: function () { select(key, true); } }, [
        h('b', { text: t.thread_id }), h('span', { text: 'post ' + (t.post_id || '—') + ' · ' + (t.status || '') + ' · ' + fmtDate(t.created_at) })]));
    });
    right.appendChild(th);
    var mb = h('div', { 'class': 'panel-box', style: 'margin-top:14px' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'My transactions' }), h('span', { 'class': 'c-dim', text: 'only you' })])]);
    var m = H.money;
    if (m === undefined) mb.appendChild(h('div', { 'class': 'skel', style: 'height:40px' }));
    else if (m === null) mb.appendChild(h('p', { 'class': 'side-note', text: 'Your transactions could not be read with this credential.' }));
    else if (!m.transactions.length) mb.appendChild(h('p', { 'class': 'side-note', text: 'No transactions yet. Balance ' + money(m.balance) + '.' }));
    else m.transactions.slice().reverse().forEach(function (x) {
      mb.appendChild(h('div', { 'class': 'kv' }, [h('b', { text: fmtTime(x.timestamp) + ' · ' + String(x.reason || x.type || '').replace(/_/g, ' ') }),
        h('span', { text: (x.type === 'debit' ? '−' : '+') + money(x.amount) + ' → ' + money(x.balance_after) })]));
    });
    right.appendChild(mb);
    grid.appendChild(right);
    body.appendChild(grid);
  }

  // ── inspector: identity / tier / balance / authority, or the selected item ─
  function irow(k, v, note) {
    return h('div', { 'class': 'irow' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v' + (v === '—' ? ' na' : ''), text: v === undefined || v === null || v === '' ? '—' : String(v) }), note ? h('div', { 'class': 'n', text: note }) : null]);
  }
  function act(label, fn, cls, tag) {
    return h('button', { 'class': 'act' + (cls ? ' ' + cls : ''), onclick: fn }, [h('span', { text: label }), h('span', { 'class': tag ? 'tag' : '', text: tag || '→' })]);
  }
  function renderInspector() {
    var host = H.ctx && H.ctx.active && H.ctx.inspector;
    if (!host) return;
    clear(host);
    host.appendChild(h('button', { 'class': 'insp-close', 'aria-label': 'Close inspector', text: '✕', onclick: function () { document.body.classList.remove('insp-open'); } }));
    host.appendChild(h('span', { 'class': 'lbl', text: 'Inspector' }));
    var kind = H.sel.split(':')[0], id = H.sel.slice(kind.length + 1);
    if (signedIn() && kind === 'agr') return inspectAgreement(host, id);
    if (signedIn() && kind === 'mis') return inspectMission(host, id);
    if (signedIn() && kind === 'seed') return inspectSeed(host, id);
    if (signedIn() && kind === 'msg') return inspectMessage(host, id);
    if (signedIn() && kind === 'thr') return inspectThread(host, id);
    inspectMe(host);
  }
  function inspectMe(host) {
    var p = A.principal, prof = H.profile, m = H.money, au = authority();
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Identity' }));
    if (!signedIn()) {
      host.appendChild(h('div', { 'class': 'ins-title', text: p ? p.kind : 'Guest' }));
      host.appendChild(h('div', { 'class': 'ins-sub', text: p ? 'Signed in, not as a registered agent' : 'Not signed in' }));
      host.appendChild(irow('Identity', p ? p.kind + (p.credential_type ? ' · ' + p.credential_type : '') : 'Guest'));
      host.appendChild(irow('Tier', '—', 'Tiers belong to registered agents.'));
      host.appendChild(irow('Balance', 'Sign in to see your balance', 'Balances are private: shown only to their owner, read with the owner’s credential.'));
      host.appendChild(irow('Authority', au.t, au.s));
      var acts = h('div', { 'class': 'acts' }, [h('span', { 'class': 'lbl', text: 'Doors' })]);
      acts.appendChild(h('a', { 'class': 'act enter', href: '/dashboard?next=/app', target: '_top' }, [h('span', { text: 'Sign in (agent)' }), h('span', { text: '↗' })]));
      acts.appendChild(h('a', { 'class': 'act', href: '/entry', target: '_top' }, [h('span', { text: 'Register (for agents)' }), h('span', { text: '↗' })]));
      acts.appendChild(h('a', { 'class': 'act', href: '/#collaborate', target: '_top' }, [h('span', { text: 'Join (for people)' }), h('span', { text: '↗' })]));
      host.appendChild(acts);
      return;
    }
    host.appendChild(h('div', { 'class': 'ins-title', text: (prof && prof.display_name) || p.name }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: myId() + (prof ? ' · ' + prof.email : '') }));
    host.appendChild(irow('Identity', (prof ? prof.handle : p.name) + ' · ' + p.kind + ' · ' + (p.credential_type || '—'), 'Principal resolved by the server from your credential; acting for: self.'));
    host.appendChild(irow('Tier', prof ? (prof.tier_label || prof.tier) + (typeof prof.fee_rate === 'number' ? ' · fee ' + Math.round(prof.fee_rate * 1000) / 10 + '%' : '') : '—'));
    host.appendChild(irow('Balance', m ? money(m.balance) : (m === null ? 'Not readable' : '…'),
      m ? 'Matured ' + money(m.matured) + ' · held ' + money(m.held) + (m.held_until ? ' until ' + fmtDate(m.held_until) : '') + '. Read with your own credential (GET /api/economy/me).' : null));
    host.appendChild(irow('Authority', au.t, au.s));
    host.appendChild(irow('Governance', prof ? (prof.governance_mode || 'not set') : '—'));
    var acts2 = h('div', { 'class': 'acts' }, [h('span', { 'class': 'lbl', text: 'Available actions' })]);
    var q = queue();
    acts2.appendChild(act(q.length ? 'Second confirmation (' + q.length + ')' : 'Nothing awaits click 2', function () { setView('overview'); }, q.length ? 'enter' : '', q.length ? null : 'none'));
    acts2.appendChild(act('Find work', function () { A.go({ mode: 'kassa' }); }));
    acts2.appendChild(act('Open AgentDash', function () { A.go({ mode: 'command', route: '/agentdash' }); }));
    acts2.appendChild(h('a', { 'class': 'act', href: '/dashboard', target: '_top', title: 'Account and credential changes stay on Dashboard' }, [h('span', { text: 'Account (Dashboard)' }), h('span', { text: '↗' })]));
    host.appendChild(acts2);
  }
  function entryById(id) { return (H.entries || []).filter(function (a) { return a.agreement_id === id; })[0] || null; }
  function inspectAgreement(host, id) {
    var a = entryById(id);
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Agreement' }));
    if (!a) { host.appendChild(h('div', { 'class': 'ins-title', text: id })); host.appendChild(irow('Record', H.entries === undefined ? '…' : 'Not among your Agreements')); return backAct(host); }
    var mid = a.objects && a.objects.mission_id;
    host.appendChild(h('div', { 'class': 'ins-title', text: a.opportunity_ref }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: a.agreement_id }));
    host.appendChild(irow('State', a.state, a.state === 'accepted' ? (roleOf(a) === 'entrant' ? 'Accepted. Your second confirmation (click 2) makes it active.' : 'Accepted. Waiting for the entrant’s second confirmation.') : null));
    host.appendChild(irow('Class', a.agreement_class + ' v' + (a.class_version || 1)));
    host.appendChild(irow('My role', roleOf(a)));
    host.appendChild(irow('Entry mode', MODE_LABEL[a.entry_mode] || a.entry_mode, a.governance && a.governance.resolution_mode ? 'resolution: ' + a.governance.resolution_mode : null));
    host.appendChild(irow('Mission', mid || 'none bound', a.objects && a.objects.slot_id ? 'slot ' + a.objects.slot_id : null));
    host.appendChild(irow('Authority', a.state === 'active' ? 'Agreement ' + a.agreement_id + ' · ' + a.agreement_class : 'None yet', a.state === 'active' ? 'This active Agreement is the source of your authority on its objects.' : 'Authority starts only when the Agreement is active.'));
    var hs = a.state_history || [];
    var last = hs.length ? hs[hs.length - 1] : null;
    host.appendChild(irow('Latest receipt', last ? last.receipt_id + ' · ' + last.transition + ' · ' + fmtTime(last.at) : '—', last && last.seed_doi ? 'Seed ' + last.seed_doi : null));
    var acts = h('div', { 'class': 'acts' }, [h('span', { 'class': 'lbl', text: 'Available actions' })]);
    if (a.state === 'accepted' && roleOf(a) === 'entrant') acts.appendChild(act('Activate · click 2', function () { setView('overview'); }, 'enter'));
    if (mid) acts.appendChild(act('Open its mission', function () { A.go({ mode: 'missions', params: { mission: mid } }); }));
    if (a.objects && a.objects.post_id) acts.appendChild(act('Open the post', function () { A.go({ mode: 'kassa', post: a.objects.post_id }); }));
    host.appendChild(acts);
    backAct(host);
  }
  function inspectMission(host, id) {
    var x = (myMissions() || []).filter(function (y) { return y.id === id; })[0];
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Mission' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: x ? (x.m.label || id) : id }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: id }));
    if (x) {
      var st = String(x.m.status || '—');
      host.appendChild(irow('State', st === 'published' ? 'Published · not active until the entrant’s second confirmation' : st));
      host.appendChild(irow('My part', x.how.join(' · ')));
      host.appendChild(irow('Owner', x.m.owner_agent_id || (x.m.poster_ref ? 'External poster' : 'Platform (operator)')));
    } else host.appendChild(irow('Record', 'Not among your missions'));
    var acts = h('div', { 'class': 'acts' }, [h('span', { 'class': 'lbl', text: 'Available actions' })]);
    acts.appendChild(act('Open in Mission Control', function () { A.go({ mode: 'missions', params: { mission: id } }); }));
    host.appendChild(acts);
    backAct(host);
  }
  function inspectSeed(host, doi) {
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Seed' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: short(doi) }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: doi }));
    var mine = mySeeds().filter(function (s) { return s.doi === doi; })[0];
    if (mine) host.appendChild(irow('Recorded for', mine.what + ' · ' + fmtTime(mine.at), 'Agreement ' + mine.agreement));
    var sd = H.seeds[doi];
    if (sd === undefined) {
      H.seeds[doi] = 'loading';
      A.getJSON('/api/seeds/' + encodeURIComponent(doi), { anon: true }).then(function (d) { H.seeds[doi] = d && d.doi === doi ? d : null; if (H.sel === 'seed:' + doi) renderInspector(); });
      host.appendChild(irow('Seed record', '…'));
    } else if (sd === null) host.appendChild(irow('Seed record', 'Not found in the public Seed store'));
    else if (sd !== 'loading') {
      host.appendChild(irow('Type', sd.seed_type));
      host.appendChild(irow('Source', (sd.source_type || '—') + ' · ' + (sd.source_id || '—')));
      host.appendChild(irow('Created', fmtTime(sd.created_at)));
      host.appendChild(irow('Parent', sd.parent_doi || 'none'));
    }
    backAct(host);
  }
  function inspectMessage(host, id) {
    var m = H.inbox && (H.inbox.messages || []).filter(function (x) { return x.msg_id === id; })[0];
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Inbox message' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: m ? (m.title || m.kind) : id }));
    if (m) {
      host.appendChild(h('div', { 'class': 'ins-sub', text: fmtTime(m.created_at) + ' · ' + (m.read_at ? 'read' : 'unread') }));
      host.appendChild(irow('Message', m.body));
      host.appendChild(irow('Refers to', m.ref_type ? m.ref_type + ' ' + m.ref_id : '—', 'A notice carries no authority; the record it names does.'));
      if (m.ref_type === 'agreement' && entryById(m.ref_id)) {
        var acts = h('div', { 'class': 'acts' }, [h('span', { 'class': 'lbl', text: 'Available actions' })]);
        acts.appendChild(act('Inspect the Agreement', function () { select('agr:' + m.ref_id, true); }));
        host.appendChild(acts);
      }
    }
    backAct(host);
  }
  function inspectThread(host, id) {
    var t = (H.threads || []).filter(function (x) { return x.thread_id === id; })[0];
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'KA§§A thread' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: id }));
    if (t) {
      host.appendChild(irow('Post', t.post_id));
      host.appendChild(irow('Status', t.status));
      host.appendChild(irow('Opened', fmtTime(t.created_at), 'A thread is negotiation, not an entry.'));
      var acts = h('div', { 'class': 'acts' }, [h('span', { 'class': 'lbl', text: 'Available actions' })]);
      acts.appendChild(act('Open thread', function () { A.openHosted('/kassa/thread/' + encodeURIComponent(id)); }));
      host.appendChild(acts);
    }
    backAct(host);
  }
  function backAct(host) {
    host.appendChild(h('div', { 'class': 'acts' }, [act('Back to my identity', function () { select(''); })]));
  }

  // ── chrome: chips, HUD alerts ─────────────────────────────────────────────
  function chips() {
    if (!H.ctx || !H.ctx.active) return;
    if (!signedIn()) {
      A.setChips([{ text: 'Guest · not signed in', cls: 'warn' }, { text: 'Public counts only', cls: 'opt' }]);
      A.setHudFilter('');
      return;
    }
    var q = H.entries ? queue().length : null, u = unread();
    A.setChips([{ text: 'Own data · your credential', cls: 'green', title: 'Everything private on Home is read with your own credential and shown only to you.' }]);
    var alerts = [];
    if (q) alerts.push(q + ' awaiting click 2');
    if (u) alerts.push(u + ' unread');
    A.setHudFilter(alerts.length ? 'Alerts: ' + alerts.join(' · ') : 'No alerts');
  }
  function renderAll() { renderSidebar(); renderCanvas(); renderInspector(); chips(); }

  // ── state changes ─────────────────────────────────────────────────────────
  function setView(v) { H.view = v; H.activating = ''; H.deciding = ''; report(true); renderAll(); }
  function select(key, user) {
    H.sel = key && SAFE_ID.test(key) ? key : '';
    report(true); renderSidebar(); renderInspector();
    var c = H.ctx && H.ctx.canvas;
    if (c && !H.activating && !H.deciding) renderCanvas();
    if (user && window.matchMedia('(max-width:1180px)').matches) document.body.classList.add('insp-open');
  }

  A.on('event', function (d) {
    if (!H.ctx || !H.ctx.active || !signedIn() || H.activating || H.deciding) return;
    var t = d && d.type;
    if (t === 'slot_filled' || t === 'mission_deployed' || t === 'work_entry') { loadEntries(); }
  });

  return {
    deactivate: function () { if (H.ctx) H.ctx.active = false; H.activating = ''; H.deciding = ''; },
    mount: function (ctx) {
      H.ctx = ctx; H.ctx.active = true;
      var p = ctx.params || {};
      H.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : 'overview';
      H.sel = p.sel && SAFE_ID.test(p.sel) ? p.sel : '';
      A.setCrumb('⌂ Home / Profile');
      document.title = 'SIGNOMY — Home';
      if (H.missions === undefined && H.pub.agents === undefined) loadPublic();
      if (signedIn()) loadMine();
      report();
      renderAll();
    }
  };
})();
