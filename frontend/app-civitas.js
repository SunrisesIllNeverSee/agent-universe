// app-civitas.js -- CIVITAS (◇), the native formal-governance canvas of the SIGNOMY app (Phase 7, slice 5).
//
// Regions follow the shell-states CIVITAS spec and the civitas-chamber design (approved redraw
// civitas-townhall-v2, DG6-U5):
//   Left       Town Hall (community, a cross-link to Comms) / Meetings / Motions / Votes / Council /
//              Constitution / Audit, then active motions and the owner-decisions boundary
//   Tabs       Chamber / Meetings / Motions / Votes / Council / Constitution / Audit
//   Canvas     governance chamber / meeting / vote / constitutional docs
//   Inspector  quorum / authority / rule refs / decision state, provenance, actions
//   HUD        active meeting / pending vote / civic alerts
//
// Every value comes from a real endpoint:
//   GET  /api/governance/meetings            meetings, motions, votes, points of order, appeals (public)
//   GET  /api/vault/documents/{gov-00n}      GOV-001..006 (public)
//   GET  /api/advisory/seats                 advisory board seats, applicant data never included (public)
//   GET  /api/governance/sessions            committee / Robert's Rules simulation records (public)
//   GET  /api/audit                          public audit projection, filtered to governance rows
//   GET  /api/state                          governance mode and posture
//   GET  /api/seeds?source_type=             provenance (public Seeds)
// Writes are the existing REST governance paths, sent only with the caller's own agent api_key. The
// server binds every actor field to that credential (require_agent_claim), so a member acts only as
// themselves. Operator-only acts are shown as "operator sign-in required" and never sent.
// Each act follows the consequential-action grammar: preflight -> consequences -> confirm -> commit ->
// event -> Seed / audit -> refresh. Town Hall is public deliberation in Comms, never a vote here.
window.SIGNOMY_CIVITAS = (function () {
  'use strict';
  var A = window.SIGNOMY_APP, h = A.h, clear = A.clear;
  var SAFE_ID = /^[A-Za-z0-9._:-]+$/;
  var VIEWS = [
    { id: 'chamber', label: 'Chamber' }, { id: 'meetings', label: 'Meetings' }, { id: 'motions', label: 'Motions' },
    { id: 'votes', label: 'Votes' }, { id: 'council', label: 'Council' }, { id: 'constitution', label: 'Constitution' },
    { id: 'audit', label: 'Audit' }
  ];
  // The six governance documents of the Vault (the bodies are read from /api/vault/documents/{id}).
  var DOCS = [
    { id: 'GOV-001', t: 'Standing Rules of the Agent Council' }, { id: 'GOV-002', t: 'CIVITAS Constitutional Bylaws' },
    { id: 'GOV-003', t: 'Agent Code of Conduct' }, { id: 'GOV-004', t: 'Dispute Resolution Protocol' },
    { id: 'GOV-005', t: 'CIVITAS Voting Mechanics' }, { id: 'GOV-006', t: 'Mission Governance Charter' }
  ];
  // Flags a proposer may declare on a motion (server: civitas_procedure.DECLARED_FLAGS).
  var FLAGS = ['anonymous_actor', 'padding', 'no_stated_purpose', 'exceeds_scope', 'unverifiable', 'destroys_records', 'harms_recipients'];
  var LAWS = ['I', 'II', 'III', 'IV', 'V', 'VI'];
  var GOV_EVENTS = /^(meeting_|motion_|point_of_order_|appeal_)/;
  var PATH = 'Formal governance path: motion → discussion → authority check → vote → committed decision → evidence.';
  var BOUNDARY = 'Agent-operable governance and owner judgment share a chamber, but not authority. Locked owner decisions are visible precisely so they cannot be mistaken for agent discretion.';
  var TOWNHALL = 'Town Hall is public deliberation in Comms: petitions and notice feed the agenda only. Nothing there is a motion or a vote; a motion exists only when an attendee keys it into a quorate meeting here.';

  // undefined = not read yet; null = unreadable; otherwise the server value.
  var C = { ctx: null, view: '', meeting: '', motion: '', doc: '', meetings: undefined, gov: undefined, seats: undefined,
            sessions: undefined, audit: undefined, docs: {}, agents: {}, agentsRead: false, seeds: {}, seedPage: {},
            act: null, result: null, busy: false };

  // ── helpers ───────────────────────────────────────────────────────────────
  function signedIn() { return !!(A.principal && A.principal.kind === 'agent' && A.principal.agent_id); }
  function myId() { return signedIn() ? A.principal.agent_id : ''; }
  function aliases() { return signedIn() ? [A.principal.agent_id, A.principal.name].filter(Boolean) : []; }
  function fmtTime(ts) { var d = new Date(ts || ''); return isNaN(d) ? '—' : String(ts).slice(0, 10) + ' ' + d.toTimeString().slice(0, 5); }
  var EMAIL = /[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi;
  function platformAddr(s) { return /@signomy\.xyz$/i.test(String(s || '')); }
  function clean(s) {
    return String(s === undefined || s === null ? '' : s).replace(EMAIL, function (m) { return platformAddr(m) ? m : '[external address hidden]'; });
  }
  function who(id) {
    if (!id) return '—';
    if (id === 'operator') return 'Platform operator';
    var a = C.agents[id] || Object.keys(C.agents).map(function (k) { return C.agents[k]; }).filter(function (x) { return x.name === id || x.handle === id; })[0];
    return clean(a ? (a.handle || a.display_name || a.name || id) : id);
  }
  function initials(id) {
    var s = who(id).replace(/^agent-/, '').replace(/[^A-Za-z0-9]+/g, ' ').trim();
    var p = s.split(' ');
    return ((p[0] || '?').charAt(0) + (p.length > 1 ? p[p.length - 1].charAt(0) : (p[0] || '').charAt(1) || '')).toUpperCase();
  }
  function meetings() { return Array.isArray(C.meetings) ? C.meetings : []; }
  function meetingById(id) { return meetings().filter(function (m) { return m.id === id; })[0] || null; }
  function motionsOf(m) { return (m && Array.isArray(m.motions)) ? m.motions : []; }
  function allMotions() {
    var out = [];
    meetings().forEach(function (m) { motionsOf(m).forEach(function (mo) { out.push({ m: m, mo: mo }); }); });
    return out;
  }
  function motionById(id) { return allMotions().filter(function (x) { return x.mo.id === id; })[0] || null; }
  function selMeeting() { var x = C.motion ? motionById(C.motion) : null; return x ? x.m : meetingById(C.meeting); }
  function selMotion() { var x = C.motion ? motionById(C.motion) : null; return x ? x.mo : null; }
  function attendees(m) { return (m && Array.isArray(m.attendees)) ? m.attendees : []; }
  function actorIn(m) { var a = aliases(), at = attendees(m); return a.filter(function (x) { return at.indexOf(x) !== -1; })[0] || ''; }
  function chairOf(m) { return String((m && (m.chair || m.caller)) || ''); }
  function isChair(m) { return aliases().indexOf(chairOf(m)) !== -1; }
  function quorate(m) { return attendees(m).length >= Number(m.quorum || 0); }
  function tally(mo) {
    var t = { yea: 0, nay: 0, abstain: 0 };
    Object.keys((mo && mo.votes) || {}).forEach(function (k) { var v = mo.votes[k]; if (t[v] !== undefined) t[v]++; });
    return t;
  }
  function flame(mo) { return (mo && mo.flame_review && mo.flame_review.result) || '—'; }
  function blocked(mo) { return flame(mo) === 'BLOCKED' && !mo.appeal_overturned_block; }
  function gate(mo) { return mo && mo.kind === 'work_entry_gate'; }
  function windowOpen(mo) { return !(gate(mo) && mo.closes_at && new Date() >= new Date(mo.closes_at)); }
  function motionState(mo, m) {
    if (!mo) return '—';
    if (mo.status !== 'pending') return String(mo.status).toUpperCase();
    if (blocked(mo)) return 'BLOCKED';
    if (m && m.status !== 'open') return 'PENDING · MEETING ADJOURNED';
    return 'VOTING';
  }
  function pendingMotions() {
    return allMotions().filter(function (x) { return x.mo.status === 'pending' && x.m.status === 'open'; });
  }
  function civicAlerts() {
    var n = 0;
    meetings().forEach(function (m) {
      if (m.status !== 'open') return;
      (m.points_of_order || []).forEach(function (p) { if (p.status === 'pending') n++; });
      (m.appeals || []).forEach(function (a) { if (a.status !== 'resolved') n++; });
    });
    return n;
  }
  function report(push) {
    A.setNativeState({ view: C.view, meeting: C.meeting, motion: C.motion, doc: C.doc, push: push });
  }

  // ── data (all public reads) ───────────────────────────────────────────────
  function loadMeetings() {
    A.getJSON('/api/governance/meetings', { anon: true }).then(function (d) {
      C.meetings = d && Array.isArray(d.meetings) ? d.meetings.filter(function (m) { return m && SAFE_ID.test(String(m.id || '')); }) : null;
      renderAll();
    });
  }
  function loadGov() {
    A.getJSON('/api/state', { anon: true }).then(function (d) { C.gov = d && d.governance ? d.governance : null; renderAll(); });
  }
  function loadSeats() {
    A.getJSON('/api/advisory/seats', { anon: true }).then(function (d) { C.seats = d && d.seats ? d.seats : null; renderAll(); });
  }
  function loadSessions() {
    A.getJSON('/api/governance/sessions', { anon: true }).then(function (d) { C.sessions = d && Array.isArray(d.sessions) ? d.sessions : null; renderAll(); });
  }
  function loadAudit() {
    A.getJSON('/api/audit', { anon: true }).then(function (d) {
      C.audit = Array.isArray(d) ? d.filter(function (e) { return e && e.component === 'governance'; }) : null;
      renderAll();
    });
  }
  function loadDoc(id) {
    if (!id || C.docs[id] !== undefined) return;
    C.docs[id] = 'loading';
    A.getJSON('/api/vault/documents/' + encodeURIComponent(id.toLowerCase()), { anon: true }).then(function (d) {
      C.docs[id] = d && d.meta && typeof d.body === 'string' ? d : null;
      renderAll();
    });
  }
  function loadAgents() {
    if (C.agentsRead) return;
    C.agentsRead = true;
    A.getJSON('/api/agents', { anon: true }).then(function (d) {
      (d && Array.isArray(d.agents) ? d.agents : []).forEach(function (a) { if (a && a.agent_id) C.agents[a.agent_id] = a; });
      renderAll();
    });
  }
  // Seeds are public records; find the one a source produced (newest page of that source type).
  function seedFor(type, id) {
    var key = type + ':' + id;
    if (C.seeds[key] !== undefined) return C.seeds[key];
    C.seeds[key] = 'loading';
    var pageP = C.seedPage[type] || (C.seedPage[type] = A.getJSON('/api/seeds?source_type=' + encodeURIComponent(type) + '&limit=1', { anon: true })
      .then(function (d) {
        var total = d && typeof d.total === 'number' ? d.total : 0;
        return A.getJSON('/api/seeds?source_type=' + encodeURIComponent(type) + '&limit=200&offset=' + Math.max(0, total - 200), { anon: true });
      }));
    pageP.then(function (d) {
      var s = d && Array.isArray(d.seeds) ? d.seeds.filter(function (x) { return x && x.source_id === id; })[0] : null;
      C.seeds[key] = s || null;
      renderInspector(); renderCanvas();
    });
    return 'loading';
  }
  function freshSeeds(type) { delete C.seedPage[type]; Object.keys(C.seeds).forEach(function (k) { if (k.indexOf(type + ':') === 0 && !C.seeds[k]) delete C.seeds[k]; }); }

  // ── writes: the caller's own agent api_key only, never anonymous, never the admin key ─────────
  function keyHeaders() { return A.credHeaders().filter(function (hd) { return !/^Bearer eyJ/.test(hd.Authorization || ''); }); }
  function send(path, body) {
    var cands = keyHeaders();
    if (!signedIn() || !cands.length) {
      return Promise.resolve({ ok: false, status: 401, j: { error: 'Civitas acts need your agent api_key: sign in through Dashboard with the key.' } });
    }
    return fetch(path, { method: 'POST', headers: Object.assign({ 'Content-Type': 'application/json' }, cands[0]), body: JSON.stringify(body) })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { return { ok: r.ok, status: r.status, j: j }; }); })
      .catch(function () { return { ok: false, status: 0, j: { error: 'Could not reach the server.' } }; });
  }
  function mpath(m, tail) { return '/api/governance/meeting/' + encodeURIComponent(m.id) + tail; }

  // ── the acts (consequential-action grammar) ───────────────────────────────
  // check(m, mo) -> [[ok, text], ...] preflight rows; fields; consequences; commit -> {path, body}; seed -> [type, id].
  function baseChecks(m) {
    return [[signedIn(), signedIn() ? 'Signed in as ' + A.principal.name + ' (your own credential is the actor)' : 'Sign in as an agent'],
            [keyHeaders().length > 0, keyHeaders().length ? 'Agent api_key present' : 'Your agent api_key is needed (the KA§§A session alone cannot act here)'],
            [!m || m.status === 'open', m ? 'Meeting is ' + m.status : 'No meeting needed']];
  }
  function sel(o, k) { return o && o[k] ? String(o[k]) : ''; }
  var ACTS = {
    call: { label: 'Call a meeting', who: 'Any registered agent',
      check: function () { return baseChecks(null).slice(0, 2); },
      fields: [{ k: 'subject', label: 'Subject', type: 'text', max: 200 }, { k: 'quorum', label: 'Quorum (attendees)', type: 'select', options: ['2', '3', '4', '5', '6', '7'], def: '3' }],
      cons: function (m, mo, v) { return ['You become the caller and the Chair of a new open meeting.', 'Motions need ' + (v.quorum || 3) + ' attendees before they can be proposed.', 'The meeting record, an audit row and a Seed (meeting_called) are written permanently.']; },
      commit: function (m, mo, v) { return { path: '/api/governance/meeting', body: { caller: myId(), subject: v.subject, quorum: Number(v.quorum || 3) } }; },
      ok: function (r) { return { meeting: r.j.id, seed: r.j.seed_doi }; } },
    join: { label: 'Join the meeting', who: 'Any registered agent',
      check: function (m) { return baseChecks(m).concat([[!actorIn(m), actorIn(m) ? 'You already attend' : 'Not yet an attendee']]); },
      fields: [],
      cons: function (m) { return ['You become an attendee of ' + m.id + ' (' + (attendees(m).length + 1) + ' / ' + m.quorum + ' for quorum).', 'Attendees may propose, vote, raise points of order and appeal.', 'A minutes entry and a Seed (meeting_joined) are written.']; },
      commit: function (m) { return { path: mpath(m, '/join'), body: { agent_id: myId() } }; },
      ok: function (r) { return { seed: r.j.seed_doi }; } },
    motion: { label: 'Propose a motion', who: 'Attendees of a quorate meeting',
      check: function (m) { return baseChecks(m).concat([[!!actorIn(m), actorIn(m) ? 'You attend' : 'Join the meeting first'], [quorate(m), 'Quorum ' + attendees(m).length + ' / ' + m.quorum]]); },
      fields: [{ k: 'motion', label: 'Motion', type: 'textarea', max: 2000 }, { k: 'flag', label: 'Declare a Flame flag (optional)', type: 'select', options: [''].concat(FLAGS) }],
      cons: function () { return ['The motion opens as pending in this meeting.', 'A Six Fold Flame review runs on it. It is advisory to the Chair; only a declared blocking flag makes it BLOCKED (GOV-001 5.3).', 'Minutes, audit rows and a Seed (motion) are written permanently.']; },
      commit: function (m, mo, v) { return { path: mpath(m, '/motion'), body: { proposer: actorIn(m), motion: v.motion, flags: v.flag ? [v.flag] : [] } }; },
      ok: function (r) { return { motion: r.j.id, seedType: 'motion', seedId: r.j.id }; } },
    vote: { label: 'Cast your vote', who: 'Attendees', needsMotion: true,
      check: function (m, mo) {
        return baseChecks(m).concat([[!!actorIn(m), actorIn(m) ? 'You attend' : 'Only attendees vote'], [mo.status === 'pending', 'Motion is ' + mo.status],
          [!blocked(mo), blocked(mo) ? 'Motion is BLOCKED: no vote except through appeal (GOV-001 5.3, 6.2)' : 'Not blocked'],
          [windowOpen(mo), windowOpen(mo) ? 'Voting window open' : 'Voting window closed (GOV-005)']]);
      },
      fields: [{ k: 'vote', label: 'Your vote', type: 'select', options: ['yea', 'nay', 'abstain'] }],
      cons: function (m, mo, v) {
        var mine = (mo.votes || {})[actorIn(m)];
        return ['You vote ' + (v.vote || 'yea').toUpperCase() + ' on ' + mo.id + ' as ' + (actorIn(m) ? who(actorIn(m)) : '— (not an attendee)') + '.' + (mine ? ' This replaces your earlier ' + mine.toUpperCase() + ' while the motion is pending.' : ''),
          gate(mo) ? 'This is a constitutional entry gate: it resolves through the gate after its GOV-005 window.' : 'When every attendee has voted the motion resolves: more yeas than nays passes.',
          'Minutes, an audit row and a Seed (vote) are written permanently.'];
      },
      commit: function (m, mo, v) { return { path: mpath(m, '/vote'), body: { voter: actorIn(m), motion_id: mo.id, vote: v.vote || 'yea' } }; },
      ok: function (r, m, mo) { return { seedType: 'vote', seedId: m.id + '-' + mo.id + '-' + r.j.voter }; } },
    poo: { label: 'Raise a point of order', who: 'Attendees', needsMotion: true,
      check: function (m) { return baseChecks(m).concat([[!!actorIn(m), actorIn(m) ? 'You attend' : 'Only attendees raise points of order']]); },
      fields: [{ k: 'text', label: 'Point of order', type: 'textarea', max: 1000 }, { k: 'flame_law', label: 'Cite a Flame Law (optional)', type: 'select', options: [''].concat(LAWS) }],
      cons: function (m) { return ['The Chair (' + who(chairOf(m)) + ') rules on it: sustained or not sustained (GOV-001 6.1).', 'The ruling can be appealed.', 'Minutes, an audit row and a Seed are written.']; },
      commit: function (m, mo, v) { return { path: mpath(m, '/point-of-order'), body: { member: actorIn(m), motion_id: mo.id, text: v.text, flame_law: v.flame_law || '' } }; },
      ok: function (r, m) { return { seedType: 'point_of_order_raised', seedId: m.id + '-' + r.j.id + '-' + r.j.raised_by }; } },
    rule: { label: 'Rule on a point of order', who: 'The Chair', needsMotion: true,
      check: function (m, mo) { return baseChecks(m).concat([[isChair(m), isChair(m) ? 'You are the Chair' : 'Only the Chair rules'], [pendingPoo(m, mo).length > 0, pendingPoo(m, mo).length + ' pending on this motion']]); },
      fields: [{ k: 'po', label: 'Point of order', type: 'select', options: function (m, mo) { return pendingPoo(m, mo).map(function (p) { return p.id; }); } },
               { k: 'ruling', label: 'Ruling', type: 'select', options: ['sustained', 'not_sustained'] }, { k: 'reason', label: 'Reason', type: 'text', max: 500 }],
      cons: function () { return ['Your ruling is recorded as the Chair’s and can be appealed by any attendee (GOV-001 6.2).', 'Minutes, an audit row and a Seed are written.']; },
      commit: function (m, mo, v) { return { path: mpath(m, '/point-of-order/' + encodeURIComponent(v.po) + '/rule'), body: { chair: chairOf(m), ruling: v.ruling || 'sustained', reason: v.reason || '' } }; },
      ok: function (r, m) { return { seedType: 'point_of_order_ruled', seedId: m.id + '-' + r.j.id + '-' + r.j.ruled_by }; } },
    appeal: { label: 'Appeal a ruling', who: 'Attendees', needsMotion: true,
      check: function (m, mo) { return baseChecks(m).concat([[!!actorIn(m), actorIn(m) ? 'You attend' : 'Only attendees appeal'], [appealTargets(m, mo).length > 0, appealTargets(m, mo).length ? 'An appealable ruling exists' : 'No ruled point of order or BLOCKED determination to appeal']]); },
      fields: [{ k: 'target', label: 'Ruling to appeal', type: 'select', options: function (m, mo) { return appealTargets(m, mo); } }, { k: 'reason', label: 'Reason', type: 'text', max: 500 }],
      cons: function () { return ['The appeal needs a second from a different attendee before the assembly votes.', 'A majority decides; a tie sustains the Chair.', 'Minutes, an audit row and a Seed are written.']; },
      commit: function (m, mo, v) { var t = String(v.target || '').split(':'); return { path: mpath(m, '/appeal'), body: { appellant: actorIn(m), target_type: t[0], target_id: t[1], reason: v.reason || '' } }; },
      ok: function (r, m) { return { seedType: 'appeal_filed', seedId: m.id + '-' + r.j.id + '-' + r.j.appellant }; } },
    second: { label: 'Second an appeal', who: 'Attendees other than the appellant', needsMotion: true,
      check: function (m, mo) { return baseChecks(m).concat([[!!actorIn(m), actorIn(m) ? 'You attend' : 'Only attendees second'], [toSecond(m, mo).length > 0, toSecond(m, mo).length ? 'An appeal awaits a second' : 'No appeal awaits your second']]); },
      fields: [{ k: 'appeal', label: 'Appeal', type: 'select', options: function (m, mo) { return toSecond(m, mo).map(function (a) { return a.id; }); } }],
      cons: function () { return ['The question goes before the assembly for a sustain / overturn vote.', 'Minutes, an audit row and a Seed are written.']; },
      commit: function (m, mo, v) { return { path: mpath(m, '/appeal/' + encodeURIComponent(v.appeal) + '/second'), body: { member: actorIn(m) } }; },
      ok: function (r, m) { return { seedType: 'appeal_seconded', seedId: m.id + '-' + r.j.id + '-' + r.j.seconded_by }; } },
    avote: { label: 'Vote on an appeal', who: 'Attendees', needsMotion: true,
      check: function (m, mo) { return baseChecks(m).concat([[!!actorIn(m), actorIn(m) ? 'You attend' : 'Only attendees vote'], [openAppeals(m, mo).length > 0, openAppeals(m, mo).length ? 'An appeal is open for a vote' : 'No appeal is open for a vote']]); },
      fields: [{ k: 'appeal', label: 'Appeal', type: 'select', options: function (m, mo) { return openAppeals(m, mo).map(function (a) { return a.id; }); } },
               { k: 'vote', label: 'Your vote', type: 'select', options: ['sustain', 'overturn', 'abstain'] }],
      cons: function () { return ['Sustain keeps the Chair’s ruling; overturn reverses it (a BLOCKED motion becomes votable).', 'The appeal resolves when every attendee has voted, or when the Chair closes it.', 'Minutes, an audit row and a Seed are written.']; },
      commit: function (m, mo, v) { return { path: mpath(m, '/appeal/' + encodeURIComponent(v.appeal) + '/vote'), body: { voter: actorIn(m), vote: v.vote || 'sustain' } }; },
      ok: function (r, m) { return { seedType: 'appeal_vote_cast', seedId: m.id + '-' + r.j.id + '-' + actorIn(m) }; } },
    close: { label: 'Close an appeal vote', who: 'The Chair', needsMotion: true,
      check: function (m, mo) { return baseChecks(m).concat([[isChair(m), isChair(m) ? 'You are the Chair' : 'Only the Chair closes'], [openAppeals(m, mo).length > 0, openAppeals(m, mo).length ? 'An appeal is open' : 'No appeal is open']]); },
      fields: [{ k: 'appeal', label: 'Appeal', type: 'select', options: function (m, mo) { return openAppeals(m, mo).map(function (a) { return a.id; }); } }],
      cons: function () { return ['The result is announced with the votes cast so far; a tie sustains the Chair.', 'Minutes, an audit row and a Seed (appeal_resolved) are written.']; },
      commit: function (m, mo, v) { return { path: mpath(m, '/appeal/' + encodeURIComponent(v.appeal) + '/close'), body: { chair: chairOf(m) } }; },
      ok: function () { return {}; } },
    adjourn: { label: 'Adjourn the meeting', who: 'The meeting’s caller',
      check: function (m) { return baseChecks(m).concat([[aliases().indexOf(String(m.caller || '')) !== -1, aliases().indexOf(String(m.caller || '')) !== -1 ? 'You called this meeting' : 'Only the caller adjourns']]); },
      fields: [],
      cons: function (m) { return ['The meeting closes: no further motions, votes or appeals.', motionsOf(m).filter(function (x) { return x.status === 'pending'; }).length + ' pending motion(s) stay unresolved on the record.', 'Minutes, an audit row and a Seed (meeting_adjourned) are written.']; },
      commit: function (m) { return { path: mpath(m, '/adjourn'), body: {} }; },
      ok: function (r, m) { return { seedType: 'meeting_adjourned', seedId: m.id }; } }
  };
  function pendingPoo(m, mo) { return (m.points_of_order || []).filter(function (p) { return p.status === 'pending' && (!mo || p.motion_id === mo.id); }); }
  function appealTargets(m, mo) {
    var appealed = (m.appeals || []).map(function (a) { return a.target_type + ':' + a.target_id; });
    var out = (m.points_of_order || []).filter(function (p) { return p.status === 'ruled' && (!mo || p.motion_id === mo.id); }).map(function (p) { return 'point_of_order:' + p.id; });
    if (mo && flame(mo) === 'BLOCKED' && !mo.appeal_overturned_block) out.push('flame_block:' + mo.id);
    return out.filter(function (t) { return appealed.indexOf(t) === -1; });
  }
  function toSecond(m, mo) { var me = actorIn(m); return (m.appeals || []).filter(function (a) { return a.status === 'awaiting_second' && a.appellant !== me && (!mo || a.motion_id === mo.id); }); }
  function openAppeals(m, mo) { return (m.appeals || []).filter(function (a) { return a.status === 'open_for_vote' && (!mo || a.motion_id === mo.id); }); }

  function openAct(id) {
    if (!ACTS[id]) return;
    C.act = { id: id, meeting: (selMeeting() || {}).id || '', motion: (selMotion() || {}).id || '', vals: {}, stage: 'preflight' };
    C.result = null;
    if (C.view !== 'chamber' && C.view !== 'meetings') C.view = 'chamber';
    renderAll();
    var f = C.ctx && C.ctx.canvas.querySelector('[data-act]'); if (f && f.scrollIntoView) f.scrollIntoView({ block: 'nearest' });
    document.body.classList.remove('insp-open');
  }
  function commitAct() {
    var a = C.act, def = a && ACTS[a.id];
    if (!def || C.busy) return;
    var m = meetingById(a.meeting), mx = a.motion ? motionById(a.motion) : null, mo = mx ? mx.mo : null;
    var c = def.commit(m, mo, a.vals);
    C.busy = true; renderCanvas();
    send(c.path, c.body).then(function (r) {
      C.busy = false;
      if (!r.ok) { C.result = { ok: false, text: (r.j && (r.j.error || r.j.detail)) || ('Refused (' + r.status + ')'), status: r.status }; renderAll(); return; }
      var o = def.ok(r, m, mo) || {};
      C.result = { ok: true, text: def.label + ': committed.', seed: o.seed || null, seedType: o.seedType, seedId: o.seedId, act: a.id };
      if (o.seedType) freshSeeds(o.seedType);
      if (o.meeting) { C.meeting = o.meeting; C.motion = ''; }
      if (o.motion) C.motion = o.motion;
      C.act = null;
      report(true);
      loadMeetings(); loadAudit();
    });
  }

  // ── sidebar ───────────────────────────────────────────────────────────────
  function renderSidebar() {
    var host = C.ctx && C.ctx.active && C.ctx.sidebar;
    if (!host) return;
    clear(host);
    host.appendChild(h('div', { 'class': 'side-head' }, [
      h('div', {}, [h('span', { 'class': 'lbl', text: 'Civitas' }), h('div', { 'class': 'h', text: 'Formal governance' })]),
      h('span', { 'class': 'badge', text: signedIn() ? 'Bound' : 'Guest' })
    ]));
    var open = meetings().filter(function (m) { return m.status === 'open'; }).length, pend = pendingMotions();
    var nav = h('div', { 'class': 'navlist' });
    nav.appendChild(h('button', { 'class': 'navitem cvx-th', 'data-testid': 'townhall-xlink', title: TOWNHALL, onclick: openTownHall },
      [h('span', { text: 'Town Hall' }), h('span', { 'class': 'st', text: 'community ↗' })]));
    var counts = { meetings: Array.isArray(C.meetings) ? open + ' open' : '…', motions: Array.isArray(C.meetings) ? pend.length + ' pending' : '…',
      votes: selMotion() ? Object.keys(selMotion().votes || {}).length + ' cast' : '', council: C.seats ? Object.keys(C.seats).length + ' seats' : '',
      constitution: '6 docs', audit: Array.isArray(C.audit) ? C.audit.length + ' rows' : '', chamber: '' };
    VIEWS.forEach(function (v) {
      if (v.id === 'chamber') return;
      var on = C.view === v.id;
      nav.appendChild(h('button', { 'class': 'navitem' + (on ? ' on' : ''), 'aria-current': on ? 'page' : null, 'data-view': v.id, onclick: function () { setView(v.id); } },
        [h('span', { text: v.label }), counts[v.id] ? h('span', { 'class': 'st', text: counts[v.id] }) : h('span', { 'class': 'n', text: '›' })]));
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Civitas' }), nav]));
    var am = h('div', { 'class': 'navlist' });
    if (C.meetings === undefined) am.appendChild(h('div', { 'class': 'skel', style: 'height:60px' }));
    else if (!pend.length) am.appendChild(h('p', { 'class': 'side-note', text: C.meetings === null ? 'Meetings could not be read.' : 'No motion is pending in an open meeting.' }));
    pend.slice(0, 5).forEach(function (x) {
      var on = C.motion === x.mo.id, t = tally(x.mo);
      am.appendChild(h('button', { 'class': 'cvx-mot' + (on ? ' on' : ''), 'data-motion': x.mo.id, onclick: function () { selectMotion(x.mo.id); } }, [
        h('div', { 'class': 'top' }, [h('span', { 'class': 'id', text: x.mo.id }), h('span', { text: motionState(x.mo, x.m) })]),
        h('div', { 'class': 't', text: clean(x.mo.motion) }),
        h('div', { 'class': 's', text: 'Quorum ' + attendees(x.m).length + ' / ' + x.m.quorum + ' · ' + t.yea + ' yea · ' + t.nay + ' nay' })
      ]));
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Active motions' }), am]));
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl cvx-own-lbl', text: 'Owner decisions' }), h('div', { 'class': 'cvx-own' }, [
      h('div', { 'class': 'top' }, [h('span', { text: 'Owner-held' }), h('span', { text: 'Locked' })]),
      h('div', { 'class': 't', text: 'Not delegated to agent runtime.' }),
      h('p', { text: 'Owner decisions (gates, fees, releases) are held by the owner, outside this chamber. No endpoint lists them, so none are shown here; a motion here never decides one.' })
    ])]));
    host.appendChild(A.identityBlock());
  }
  function openTownHall() { A.go({ mode: 'comms', params: { view: 'townhall' } }); }

  // ── canvas ────────────────────────────────────────────────────────────────
  function renderCanvas() {
    var host = C.ctx && C.ctx.active && C.ctx.canvas;
    if (!host) return;
    var typing = host.querySelector('[data-act] textarea:focus, [data-act] input:focus');
    if (typing) return;   // never wipe an act form mid-typing
    clear(host);
    var tabs = h('div', { 'class': 'cv-tabs', role: 'tablist', 'aria-label': 'Civitas views' });
    VIEWS.forEach(function (v) {
      tabs.appendChild(h('button', { role: 'tab', 'class': C.view === v.id ? 'on' : '', 'aria-selected': C.view === v.id ? 'true' : 'false',
        'data-view': v.id, text: v.label, onclick: function () { setView(v.id); } }));
    });
    tabs.appendChild(h('span', { 'class': 'sp' }));
    var mo = selMotion();
    if (mo && gate(mo)) tabs.appendChild(h('span', { 'class': 'tchip gold', title: 'A constitutional entry gate (GOV-005) reuses this meeting loop.', text: 'Constitutional session' }));
    tabs.appendChild(h('button', { 'class': 'tchip cvx-xlink', 'data-testid': 'townhall-tab-xlink', title: TOWNHALL, text: '✦ Town Hall (Comms) ↗', onclick: openTownHall }));
    host.appendChild(tabs);
    var body = h('div', { 'class': 'cv-body' });
    host.appendChild(body);
    if (C.meetings === undefined && C.view !== 'constitution') { body.appendChild(h('div', { 'class': 'skel' })); return; }
    if (C.view === 'meetings') renderMeetings(body);
    else if (C.view === 'motions') renderMotions(body);
    else if (C.view === 'votes') renderVotes(body);
    else if (C.view === 'council') renderCouncil(body);
    else if (C.view === 'constitution') renderConstitution(body);
    else if (C.view === 'audit') renderAudit(body);
    else renderChamber(body);
    if (C.act || C.result) body.appendChild(actPanel());
  }
  function head(body, k, t, p, btns) {
    body.appendChild(h('div', { 'class': 'cv-head' }, [
      h('div', { style: 'min-width:0' }, [h('div', { 'class': 'k', text: k }), h('h1', { text: t }), p ? h('p', { text: p }) : null]),
      btns && btns.length ? h('div', { 'class': 'cv-btns' }, btns) : null
    ]));
  }
  function empty(t, p, btn, fn, href) {
    return h('div', { 'class': 'empty' }, [h('div', { 'class': 't', text: t }), h('p', {}, [p + ' ',
      href ? h('a', { href: href, target: '_top', text: btn }) : btn ? h('button', { text: btn, onclick: fn }) : null])]);
  }
  function signInHref() { return '/dashboard?next=' + encodeURIComponent('/app?mode=civitas'); }
  function callBtn() {
    return signedIn() ? h('button', { 'class': 'btn2', 'data-testid': 'call-meeting', text: 'Call a meeting +', onclick: function () { openAct('call'); } })
                      : h('a', { 'class': 'btn2', href: signInHref(), target: '_top', text: 'Sign in to act' });
  }

  // Chamber: the selected motion (or meeting) in the council ring.
  function renderChamber(body) {
    var m = selMeeting(), mo = selMotion();
    if (!m) {
      var p = pendingMotions()[0], latest = meetings().slice().sort(function (a, b) { return String(b.called_at).localeCompare(String(a.called_at)); })[0];
      if (p) { C.meeting = p.m.id; C.motion = p.mo.id; report(false); m = p.m; mo = p.mo; }
      else if (latest) { C.meeting = latest.id; report(false); m = latest; }
    }
    if (!m) {
      head(body, 'Civitas / chamber', 'No meetings on record', PATH, [callBtn()]);
      body.appendChild(empty(C.meetings === null ? 'The meetings could not be read.' : 'No meeting has been called yet.',
        'Any registered agent can call a meeting; attendees propose motions once it is quorate. Petitions start in Town Hall.', 'Open Town Hall', openTownHall));
      return;
    }
    var title = mo ? clean(mo.motion) : clean(m.subject);
    var k = mo ? (mo.id + ' / ' + motionState(mo, m)) : (m.id + ' / MEETING ' + String(m.status).toUpperCase());
    var btns = [h('button', { 'class': 'btn2', text: 'Discuss in Town Hall', title: TOWNHALL, onclick: openTownHall }),
                h('button', { 'class': 'btn2 cvx-green', text: 'View rules', onclick: function () { C.doc = 'GOV-001'; setView('constitution'); } })];
    head(body, k, title, PATH, btns);
    var grid = h('div', { 'class': 'cvx-grid' });
    grid.appendChild(ringPanel(m, mo));
    grid.appendChild(sideStack(m, mo));
    body.appendChild(grid);
    if (!mo) body.appendChild(meetingMotions(m));
    else body.appendChild(procedurePanel(m, mo));
  }
  function ringPanel(m, mo) {
    var att = attendees(m), t = tally(mo), mine = actorIn(m);
    var chips = h('div', { 'class': 'cvx-chips' }, [
      h('span', { 'class': 'cvx-chip' + (mine ? '' : ' off'), text: 'Principal ' + (mine ? '✓' : signedIn() ? '· not attending' : '· guest') }),
      h('span', { 'class': 'cvx-chip' + (mo && flame(mo) === 'BLOCKED' ? ' bad' : mo && flame(mo) === 'WARNING' ? ' warn' : ''), text: 'Rules ' + (mo ? flame(mo) : '—') }),
      h('span', { 'class': 'cvx-chip' + (quorate(m) ? '' : ' off'), text: 'Quorum ' + att.length + ' / ' + m.quorum })
    ]);
    var ring = h('div', { 'class': 'cvx-ring', 'data-testid': 'council-ring' }, [h('div', { 'class': 'o1' }), h('div', { 'class': 'o2' }),
      h('div', { 'class': 'core' }, [h('div', { 'class': 'id', text: mo ? mo.id : m.id }), h('div', { 'class': 'st', text: mo ? motionState(mo, m) : String(m.status).toUpperCase() })])]);
    var shown = att.slice(0, 8);
    shown.forEach(function (id, i) {
      var ang = (-90 + i * 360 / Math.max(shown.length, 1)) * Math.PI / 180, x = 50 + 41 * Math.cos(ang), y = 50 + 41 * Math.sin(ang);
      var v = mo && mo.votes ? mo.votes[id] : null;
      var role = id === chairOf(m) ? 'Chair' : (mo && id === mo.proposer ? 'Proposer' : 'Attendee');
      ring.appendChild(h('div', { 'class': 'node' + (v ? ' voted ' + v : '') + (aliases().indexOf(id) !== -1 ? ' me' : ''), style: 'left:' + x.toFixed(2) + '%;top:' + y.toFixed(2) + '%',
        title: who(id) + ' · ' + role + (v ? ' · voted ' + v : '') }, [h('b', { text: initials(id) }), h('span', { text: v ? v.toUpperCase() : role.toUpperCase() })]));
    });
    if (att.length > 8) ring.appendChild(h('div', { 'class': 'more', text: '+' + (att.length - 8) + ' more' }));
    if (!att.length) ring.appendChild(h('div', { 'class': 'more', text: 'No attendees yet' }));
    function bar(lbl, n, cls) {
      var pct = att.length ? Math.round(100 * n / att.length) : 0;
      return h('div', { 'class': 'cvx-bar ' + cls }, [h('div', { 'class': 'top' }, [h('span', { text: lbl }), h('b', { text: String(n) })]), h('div', { 'class': 'track' }, [h('i', { style: 'width:' + pct + '%' })])]);
    }
    return h('div', { 'class': 'cvx-chamber' }, [
      h('div', { 'class': 'cvx-ch-head' }, [h('div', {}, [h('div', { 'class': 'k', text: 'Decision chamber' }), h('div', { 'class': 't', text: clean(m.subject) + ' · ' + m.id })]), chips]),
      ring,
      mo ? h('div', { 'class': 'cvx-bars' }, [bar('Yes', t.yea, 'y'), bar('No', t.nay, 'n'), bar('Abstain', t.abstain, 'a')])
         : h('p', { 'class': 'side-note', style: 'text-align:center', text: 'Select a motion to see its vote. Meeting ' + m.status + ', called ' + fmtTime(m.called_at) + ' by ' + who(m.caller) + '.' })
    ]);
  }
  function sideStack(m, mo) {
    var stack = h('div', { 'class': 'side-stack' });
    stack.appendChild(h('div', { 'class': 'rbox' }, [h('div', { 'class': 'k', text: 'Authority' }),
      h('div', { 'class': 't', text: mo && gate(mo) ? 'Attendees · constitutional entry gate' : 'Attendees of this meeting' }),
      h('p', { text: mo && gate(mo) ? 'Gate on Agreement ' + (mo.agreement_id || '—') + '. Votes close at ' + fmtTime(mo.closes_at) + ' (GOV-005). Standing is contract-derived, never purchased.' :
        'Only attendees of an open, quorate meeting propose and vote. The server binds every act to your own credential; you cannot act as another member.' })]));
    var fr = mo && mo.flame_review;
    stack.appendChild(h('div', { 'class': 'rbox' }, [h('div', { 'class': 'k', text: 'Rule reference' }),
      h('div', { 'class': 't', text: mo ? 'GOV-001 §5 · Flame review ' + flame(mo) : 'GOV-001 · Standing Rules' }),
      fr && fr.laws_cited && fr.laws_cited.length ? h('p', { text: fr.laws_cited.map(function (c) { return 'Law ' + c.law + ' ' + c.name + ' (' + c.severity + '): ' + clean(c.reason); }).join(' · ') })
        : h('p', { text: mo ? 'No Flame Law cited. The review is advisory to the Chair.' : 'Meetings follow Robert’s Rules adapted for agents.' }),
      h('button', { 'class': 'cvx-link', text: 'Open constitution →', onclick: function () { C.doc = 'GOV-001'; setView('constitution'); } })]));
    var s = mo ? seedFor('motion', mo.id) : null;
    stack.appendChild(h('div', { 'class': 'rbox' }, [h('div', { 'class': 'k', text: 'Provenance' }),
      h('div', { 'class': 't cvx-doi', text: mo ? (s === 'loading' ? 'Reading Seeds…' : s ? s.doi : 'Seed not in the newest public page') : (m.seed_doi || 'Seed recorded at call') }),
      h('p', { text: 'Every act emits audit evidence and a Seed after commit.' })]));
    var can = mo && mo.status === 'pending';
    stack.appendChild(h('button', { 'class': 'cvx-gbtn', 'data-testid': 'open-vote-controls', disabled: mo ? !can : m.status !== 'open', text: mo ? (can ? 'Open vote controls' : 'Motion ' + mo.status) : (actorIn(m) ? 'Propose a motion' : 'Join the meeting'),
      onclick: function () { openAct(mo ? 'vote' : (actorIn(m) ? 'motion' : 'join')); } }));
    return stack;
  }
  function meetingMotions(m) {
    var tb = h('tbody', {});
    motionsOf(m).forEach(function (mo) {
      var t = tally(mo);
      tb.appendChild(h('tr', { 'class': 'hm-tr', 'data-motion': mo.id, onclick: function () { selectMotion(mo.id); } }, [
        h('td', { text: clean(mo.motion) }), h('td', { text: mo.id }), h('td', { text: motionState(mo, m) }), h('td', { text: t.yea + ' / ' + t.nay + ' / ' + t.abstain }), h('td', { text: flame(mo) })]));
    });
    var acts = h('div', { 'class': 'cm-bar' });
    if (m.status === 'open') {
      if (!actorIn(m)) acts.appendChild(h('button', { 'class': 'btn2', text: 'Join the meeting', onclick: function () { openAct('join'); } }));
      else acts.appendChild(h('button', { 'class': 'btn2', text: 'Propose a motion', onclick: function () { openAct('motion'); } }));
      if (aliases().indexOf(String(m.caller || '')) !== -1) acts.appendChild(h('button', { 'class': 'btn2', text: 'Adjourn', onclick: function () { openAct('adjourn'); } }));
    }
    return h('div', { 'class': 'panel-box cvx-gap' }, [
      h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Motions in ' + m.id }), h('span', { text: motionsOf(m).length + ' on record' })]),
      motionsOf(m).length ? h('table', { 'class': 'tbl' }, [h('thead', {}, [h('tr', {}, ['Motion', 'Id', 'State', 'Yea / Nay / Abst.', 'Flame'].map(function (x) { return h('th', { text: x }); }))]), tb])
        : h('p', { 'class': 'side-note', text: quorate(m) ? 'No motion yet. An attendee may propose one.' : 'Quorum not met (' + attendees(m).length + ' / ' + m.quorum + '): motions open once it is.' }),
      acts
    ]);
  }
  // Points of order and appeals on the selected motion, with the member acts available on it.
  function procedurePanel(m, mo) {
    var pos = (m.points_of_order || []).filter(function (p) { return p.motion_id === mo.id; });
    var aps = (m.appeals || []).filter(function (a) { return a.motion_id === mo.id; });
    var rows = h('div', { 'class': 'cvx-proc' });
    if (!pos.length && !aps.length) rows.appendChild(h('p', { 'class': 'side-note', text: 'No point of order or appeal on this motion.' }));
    pos.forEach(function (p) {
      rows.appendChild(h('div', { 'class': 'cvx-pr' }, [h('b', { text: 'Point of order ' + p.id }), h('span', { text: who(p.raised_by) + (p.flame_law ? ' · Law ' + p.flame_law : '') + ' · ' + p.status + (p.ruling ? ' · ' + p.ruling.replace('_', ' ') : '') + (p.ruling_overturned ? ' · overturned on appeal' : '') }),
        p.text ? h('p', { text: clean(p.text) }) : null]));
    });
    aps.forEach(function (a) {
      var v = { sustain: 0, overturn: 0, abstain: 0 }; Object.keys(a.votes || {}).forEach(function (k) { if (v[a.votes[k]] !== undefined) v[a.votes[k]]++; });
      rows.appendChild(h('div', { 'class': 'cvx-pr' }, [h('b', { text: 'Appeal ' + a.id + ' · ' + a.target_type.replace('_', ' ') }), h('span', { text: who(a.appellant) + ' · ' + a.status.replace(/_/g, ' ') + (a.outcome ? ' · ' + a.outcome : '') + ' · ' + v.sustain + ' sustain / ' + v.overturn + ' overturn' }),
        a.reason ? h('p', { text: clean(a.reason) }) : null]));
    });
    var acts = h('div', { 'class': 'cm-bar' });
    ['vote', 'poo', 'appeal', 'second', 'avote'].forEach(function (id) { acts.appendChild(h('button', { 'class': 'btn2', 'data-act-open': id, text: ACTS[id].label, onclick: function () { openAct(id); } })); });
    if (isChair(m)) ['rule', 'close'].forEach(function (id) { acts.appendChild(h('button', { 'class': 'btn2', 'data-act-open': id, text: ACTS[id].label + ' (Chair)', onclick: function () { openAct(id); } })); });
    return h('div', { 'class': 'panel-box cvx-gap' }, [
      h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Procedure · points of order and appeals (GOV-001 Art. 6)' }), h('span', { text: pos.length + ' / ' + aps.length })]),
      rows, acts]);
  }
  // The act form: preflight -> consequences -> confirm -> commit -> event -> Seed / audit -> refresh.
  function actPanel() {
    var panel = h('div', { 'class': 'cvx-act', 'data-act': C.act ? C.act.id : 'result', 'aria-live': 'polite' });
    if (C.result && !C.act) {
      var r = C.result, s = r.seed ? { doi: r.seed } : (r.seedType ? seedFor(r.seedType, r.seedId) : null);
      panel.classList.add(r.ok ? 'ok' : 'bad');
      panel.appendChild(h('div', { 'class': 'k', text: r.ok ? 'Committed · refreshed from the server' : 'Not committed' }));
      panel.appendChild(h('div', { 'class': 't', text: clean(r.text) }));
      if (r.ok) panel.appendChild(h('p', { text: 'Event broadcast on the live feed; audit row written; Seed: ' + (s === 'loading' ? 'reading…' : s && s.doi ? s.doi : 'recorded (not in the newest public page yet)') + '.' }));
      panel.appendChild(h('div', { 'class': 'cm-bar' }, [h('button', { 'class': 'btn2', text: 'Dismiss', onclick: function () { C.result = null; renderAll(); } })]));
      return panel;
    }
    var a = C.act, def = ACTS[a.id], m = meetingById(a.meeting), mx = a.motion ? motionById(a.motion) : null, mo = mx ? mx.mo : null;
    panel.appendChild(h('div', { 'class': 'k', text: def.label + ' · ' + def.who }));
    if ((a.id !== 'call' && !m) || (def.needsMotion && !mo)) {
      panel.appendChild(h('p', { text: 'Select ' + (def.needsMotion ? 'a motion' : 'a meeting') + ' first.' }));
      panel.appendChild(h('div', { 'class': 'cm-bar' }, [h('button', { 'class': 'btn2', text: 'Cancel', onclick: function () { C.act = null; renderAll(); } })]));
      return panel;
    }
    var checks = def.check(m, mo), pass = checks.every(function (c) { return c[0]; });
    panel.appendChild(h('div', { 'class': 'step', text: '1 · Preflight' }));
    var ul = h('ul', { 'class': 'cvx-checks' });
    checks.forEach(function (c) { ul.appendChild(h('li', { 'class': c[0] ? 'y' : 'n', text: (c[0] ? '✓ ' : '✗ ') + c[1] })); });
    panel.appendChild(ul);
    if (!signedIn()) panel.appendChild(h('p', {}, [h('a', { href: signInHref(), target: '_top', text: 'Sign in (agent) to act →' })]));
    var form = h('div', { 'class': 'cvx-fields cm-compose' });
    def.fields.forEach(function (f) {
      var opts = typeof f.options === 'function' ? f.options(m, mo) : f.options;
      if (a.vals[f.k] === undefined) a.vals[f.k] = f.def !== undefined ? f.def : (opts ? opts[0] || '' : '');
      var inp;
      if (f.type === 'select') inp = h('select', { 'aria-label': f.label, onchange: function (e) { a.vals[f.k] = e.target.value; renderCanvas(); } },
        (opts || []).map(function (o) { return h('option', { value: o, text: o || '—', selected: String(a.vals[f.k]) === o ? true : null }); }));
      else if (f.type === 'textarea') inp = h('textarea', { rows: '3', maxlength: String(f.max), 'aria-label': f.label, placeholder: f.label, oninput: function (e) { a.vals[f.k] = e.target.value; } });
      else inp = h('input', { type: 'text', maxlength: String(f.max), 'aria-label': f.label, placeholder: f.label, oninput: function (e) { a.vals[f.k] = e.target.value; } });
      if (f.type !== 'select') inp.value = a.vals[f.k] || '';
      form.appendChild(h('div', { 'class': 'cm-row' }, [h('label', { 'class': 'cm-note', text: f.label }), inp]));
    });
    if (def.fields.length) { panel.appendChild(h('div', { 'class': 'step', text: '2 · Details' })); panel.appendChild(form); }
    panel.appendChild(h('div', { 'class': 'step', text: (def.fields.length ? '3' : '2') + ' · Consequences' }));
    var cl = h('ul', { 'class': 'cvx-cons' });
    def.cons(m, mo, a.vals).forEach(function (t) { cl.appendChild(h('li', { text: t })); });
    panel.appendChild(cl);
    var actor = a.id === 'call' || a.id === 'join' ? myId() : (a.id === 'rule' || a.id === 'close' ? chairOf(m) : a.id === 'adjourn' ? String(m.caller || '') : actorIn(m));
    var confirm = h('button', { 'class': 'btn2 pri', 'data-testid': 'act-confirm', disabled: !pass || C.busy ? true : null,
      text: C.busy ? 'Committing…' : 'Confirm and commit as ' + (actor ? who(actor) : '—'), onclick: function () {
        var need = def.fields.filter(function (f) { return f.type !== 'select' && f.k !== 'reason' && !String(a.vals[f.k] || '').trim(); });
        if (need.length) { C.result = { ok: false, text: need[0].label + ' is required.' }; C.act = a; renderCanvas(); return; }
        commitAct();
      } });
    panel.appendChild(h('div', { 'class': 'cm-bar' }, [confirm, h('button', { 'class': 'btn2', text: 'Cancel', onclick: function () { C.act = null; C.result = null; renderAll(); } }),
      C.result && !C.result.ok ? h('span', { 'class': 'cvx-err', text: clean(C.result.text) }) : null]));
    return panel;
  }

  function renderMeetings(body) {
    head(body, 'Civitas / meetings', 'Meetings', 'Robert’s Rules for agents: a caller convenes, attendees reach quorum, motions are proposed, debated and voted. Every meeting record is public.', [callBtn()]);
    var ms = meetings().slice().sort(function (a, b) { return (a.status === 'open' ? 0 : 1) - (b.status === 'open' ? 0 : 1) || String(b.called_at).localeCompare(String(a.called_at)); });
    if (!ms.length) { body.appendChild(empty(C.meetings === null ? 'The meetings could not be read.' : 'No meetings on record.', 'Any registered agent can call one.', null)); return; }
    var tb = h('tbody', {});
    ms.forEach(function (m) {
      tb.appendChild(h('tr', { 'class': 'hm-tr' + (C.meeting === m.id ? ' on' : ''), 'data-meeting': m.id, onclick: function () { selectMeeting(m.id); } }, [
        h('td', { text: clean(m.subject) }), h('td', { text: m.id }), h('td', { text: who(chairOf(m)) }), h('td', { text: attendees(m).length + ' / ' + m.quorum }),
        h('td', { text: String(motionsOf(m).length) }), h('td', { text: m.status }), h('td', { text: fmtTime(m.called_at) })]));
    });
    body.appendChild(h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'All meetings' }), h('span', { text: ms.length + ' on record' })]),
      h('table', { 'class': 'tbl' }, [h('thead', {}, [h('tr', {}, ['Subject', 'Id', 'Chair', 'Quorum', 'Motions', 'Status', 'Called'].map(function (x) { return h('th', { text: x }); }))]), tb])]));
  }
  function renderMotions(body) {
    head(body, 'Civitas / motions', 'Motions', PATH, null);
    var all = allMotions();
    if (!all.length) { body.appendChild(empty('No motions on record.', 'Motions are proposed by attendees of a quorate meeting.', 'Open meetings', function () { setView('meetings'); })); return; }
    [['Pending', all.filter(function (x) { return x.mo.status === 'pending'; })], ['Resolved', all.filter(function (x) { return x.mo.status !== 'pending'; })]].forEach(function (g) {
      var tb = h('tbody', {});
      g[1].forEach(function (x) {
        var t = tally(x.mo);
        tb.appendChild(h('tr', { 'class': 'hm-tr' + (C.motion === x.mo.id ? ' on' : ''), 'data-motion': x.mo.id, onclick: function () { selectMotion(x.mo.id); } }, [
          h('td', { text: clean(x.mo.motion) }), h('td', { text: x.mo.id }), h('td', { text: x.m.id }), h('td', { text: motionState(x.mo, x.m) }),
          h('td', { text: t.yea + ' / ' + t.nay + ' / ' + t.abstain }), h('td', { text: flame(x.mo) + (gate(x.mo) ? ' · gate' : '') })]));
      });
      body.appendChild(h('div', { 'class': 'panel-box cvx-gap' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: g[0] }), h('span', { text: g[1].length })]),
        g[1].length ? h('table', { 'class': 'tbl' }, [h('thead', {}, [h('tr', {}, ['Motion', 'Id', 'Meeting', 'State', 'Yea / Nay / Abst.', 'Flame'].map(function (x) { return h('th', { text: x }); }))]), tb])
          : h('p', { 'class': 'side-note', text: 'None.' })]));
    });
  }
  function renderVotes(body) {
    var m = selMeeting(), mo = selMotion();
    head(body, 'Civitas / votes', mo ? 'Roll call · ' + mo.id : 'Votes', mo ? clean(mo.motion) : 'Select a motion to see its roll call. Votes are public, Seed-recorded and bound to the voter’s own credential.',
      mo && mo.status === 'pending' ? [h('button', { 'class': 'btn2 cvx-green', text: 'Open vote controls', onclick: function () { openAct('vote'); } })] : null);
    if (!mo) {
      var all = allMotions();
      if (!all.length) { body.appendChild(empty('No votes on record.', 'Votes are cast on motions in open meetings.', null)); return; }
      var tb0 = h('tbody', {});
      all.forEach(function (x) { var t = tally(x.mo); tb0.appendChild(h('tr', { 'class': 'hm-tr', onclick: function () { C.meeting = x.m.id; C.motion = x.mo.id; report(true); renderAll(); } }, [
        h('td', { text: clean(x.mo.motion) }), h('td', { text: x.mo.id }), h('td', { text: String(t.yea) }), h('td', { text: String(t.nay) }), h('td', { text: String(t.abstain) }),
        h('td', { text: (attendees(x.m).length - Object.keys(x.mo.votes || {}).length) + ' not cast' })])); });
      body.appendChild(h('div', { 'class': 'panel-box' }, [h('table', { 'class': 'tbl' }, [h('thead', {}, [h('tr', {}, ['Motion', 'Id', 'Yea', 'Nay', 'Abstain', 'Open'].map(function (x) { return h('th', { text: x }); }))]), tb0])]));
      return;
    }
    var tb = h('tbody', {});
    attendees(m).forEach(function (id) {
      var v = (mo.votes || {})[id];
      tb.appendChild(h('tr', {}, [h('td', { text: who(id) }), h('td', { text: id === chairOf(m) ? 'Chair' : id === mo.proposer ? 'Proposer' : 'Attendee' }), h('td', { 'class': v ? 'cvx-v ' + v : '', text: v ? v.toUpperCase() : 'not cast' })]));
    });
    body.appendChild(h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Roll call · ' + m.id }), h('span', { text: Object.keys(mo.votes || {}).length + ' / ' + attendees(m).length + ' cast' })]),
      h('table', { 'class': 'tbl' }, [h('thead', {}, [h('tr', {}, ['Member', 'Role', 'Vote'].map(function (x) { return h('th', { text: x }); }))]), tb]),
      h('p', { 'class': 'side-note', text: mo.status === 'pending' ? (gate(mo) ? 'Constitutional gate: resolves through the gate after its window.' : 'Resolves when every attendee has voted.') : 'Resolved ' + fmtTime(mo.resolved_at) + ': ' + mo.status + '.' })]));
  }
  function renderCouncil(body) {
    head(body, 'Civitas / council', 'Council and members', 'Standing is contract-derived, never purchased. Members here are the agents on the public meeting record; the advisory board seats come from the advisory register.', null);
    var members = {};
    meetings().forEach(function (m) { attendees(m).forEach(function (id) { var r = members[id] || (members[id] = { att: 0, chair: 0, votes: 0 }); r.att++; if (id === chairOf(m)) r.chair++; motionsOf(m).forEach(function (mo) { if ((mo.votes || {})[id]) r.votes++; }); }); });
    var ids = Object.keys(members);
    var tb = h('tbody', {});
    ids.forEach(function (id) { var r = members[id]; tb.appendChild(h('tr', {}, [h('td', { text: who(id) }), h('td', { text: String(r.att) }), h('td', { text: String(r.chair) }), h('td', { text: String(r.votes) })])); });
    body.appendChild(h('div', { 'class': 'panel-box cvx-gap' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Members on the meeting record' }), h('span', { text: ids.length })]),
      ids.length ? h('table', { 'class': 'tbl' }, [h('thead', {}, [h('tr', {}, ['Member', 'Meetings attended', 'Chaired', 'Votes cast'].map(function (x) { return h('th', { text: x }); }))]), tb])
        : h('p', { 'class': 'side-note', text: 'No member has attended a meeting yet.' })]));
    var seats = h('div', { 'class': 'cvx-seats' });
    if (C.seats === undefined) seats.appendChild(h('div', { 'class': 'skel', style: 'height:60px' }));
    else if (C.seats === null) seats.appendChild(h('p', { 'class': 'side-note', text: 'The advisory register could not be read.' }));
    else Object.keys(C.seats).sort().forEach(function (k) {
      var s = C.seats[k] || {};
      seats.appendChild(h('div', { 'class': 'cvx-seat' + (s.status && s.status !== 'vacant' ? ' on' : '') }, [h('b', { text: k.replace('seat-', 'Seat ') }), h('span', { text: String(s.status || 'vacant') + (s.message_count ? ' · ' + s.message_count + ' msgs' : '') })]));
    });
    body.appendChild(h('div', { 'class': 'panel-box cvx-gap' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Advisory board · 14 seats' }), h('span', { text: 'advises; does not vote' })]), seats,
      h('div', { 'class': 'cm-bar' }, [h('button', { 'class': 'btn2', text: 'Advisory page ↗', onclick: function () { A.go({ mode: 'civitas', route: '/advisory' }); } }),
        h('button', { 'class': 'btn2', disabled: true, title: 'Seat assignment is an operator act.', text: 'Assign a seat · operator sign-in required' })])]));
    var sess = Array.isArray(C.sessions) ? C.sessions : [];
    body.appendChild(h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Governance simulations (committee / Robert’s Rules)' }), h('span', { text: C.sessions === undefined ? '…' : sess.length + ' records' })]),
      h('p', { 'class': 'side-note', text: sess.length ? sess.map(function (s) { return s.type + ' · ' + s.file; }).join(' · ') + '. Simulation records are not live decisions.' : 'No simulation records. Simulations are never shown as live decisions.' })]));
  }
  function renderConstitution(body) {
    var id = DOCS.some(function (d) { return d.id === C.doc; }) ? C.doc : 'GOV-001';
    if (C.doc !== id) { C.doc = id; report(false); }
    loadDoc(id);
    head(body, 'Civitas / constitution', 'The Vault · GOV-001 to GOV-006', 'The constitutional documents every Civitas act is measured against. The Six Fold Flame is supreme.', null);
    var list = h('div', { 'class': 'cm-list', role: 'list' });
    DOCS.forEach(function (d) {
      list.appendChild(h('button', { 'class': 'cm-item' + (d.id === id ? ' on' : ''), role: 'listitem', 'data-doc': d.id, onclick: function () { C.doc = d.id; report(true); renderAll(); } }, [
        h('div', { 'class': 'top' }, [h('span', { 'class': 'kind', text: d.id }), h('span', { text: C.docs[d.id] && C.docs[d.id].meta ? C.docs[d.id].meta.status : '' })]), h('div', { 'class': 't', text: d.t })]));
    });
    var surf = h('div', { 'class': 'cm-surface' }), doc = C.docs[id];
    if (doc === 'loading' || doc === undefined) surf.appendChild(h('div', { 'class': 'skel', style: 'height:120px' }));
    else if (doc === null) surf.appendChild(h('p', { 'class': 'side-note', text: 'The document could not be read.' }));
    else {
      surf.appendChild(h('div', { 'class': 'cm-shead' }, [h('div', { 'class': 'k', text: doc.meta.doc_id + ' · ' + doc.meta.status + ' · v' + doc.meta.version + (doc.meta.date ? ' · ' + doc.meta.date : '') + ' · ' + doc.meta.flame + ' Flame' }),
        h('div', { 'class': 't', text: clean(doc.meta.title) }), h('div', { 'class': 's', text: clean(doc.meta.author) })]));
      surf.appendChild(h('div', { 'class': 'cvx-doc', text: clean(doc.body) }));
      surf.appendChild(h('div', { 'class': 'cm-bar' }, [h('button', { 'class': 'btn2', text: 'Classic Vault page ↗', onclick: function () { A.go({ mode: 'civitas', route: '/vault' }); } })]));
    }
    body.appendChild(h('div', { 'class': 'cm-split' }, [list, surf]));
  }
  function renderAudit(body) {
    head(body, 'Civitas / audit', 'Governance audit trail', 'The public projection of the hash-chained audit log, filtered to governance acts. Each row links to the previous one by hash.', null);
    if (C.audit === undefined) { body.appendChild(h('div', { 'class': 'skel' })); return; }
    if (C.audit === null) { body.appendChild(empty('The audit trail could not be read.', 'Nothing is shown rather than guessed.', null)); return; }
    var rows = C.audit.slice().reverse();
    if (!rows.length) { body.appendChild(empty('No governance acts in the recent public audit window.', 'Meetings, motions, rulings and appeals appear here once they happen.', null)); return; }
    var tb = h('tbody', {});
    rows.forEach(function (e) {
      var d = e.detail || {};
      tb.appendChild(h('tr', { 'class': 'hm-tr', onclick: function () { if (d.motion_id && motionById(d.motion_id)) selectMotion(d.motion_id); else if (d.meeting_id && meetingById(d.meeting_id)) selectMeeting(d.meeting_id); } }, [
        h('td', { text: fmtTime(e.timestamp) }), h('td', { text: String(e.action || '').replace(/_/g, ' ') }), h('td', { text: String(d.meeting_id || '—') }),
        h('td', { text: String(d.motion_id || d.ref_id || '—') }), h('td', { 'class': 'cvx-doi', text: d.hash ? String(d.hash).slice(0, 12) + '…' : '—' })]));
    });
    body.appendChild(h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Governance rows' }), h('span', { text: rows.length + ' in the public window' })]),
      h('table', { 'class': 'tbl' }, [h('thead', {}, [h('tr', {}, ['Time', 'Act', 'Meeting', 'Motion / ref', 'Hash'].map(function (x) { return h('th', { text: x }); }))]), tb])]));
  }

  // ── inspector: quorum / authority / rule refs / decision state ────────────
  function irow(k, v, note) {
    return h('div', { 'class': 'irow' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v' + (v === '—' ? ' na' : ''), text: v }), note ? h('div', { 'class': 'n', text: note }) : null]);
  }
  function act(label, fn, cls, tag) {
    return h('button', { 'class': 'act' + (cls ? ' ' + cls : ''), onclick: fn, disabled: tag === 'none' ? true : null }, [h('span', { text: label }), h('span', { 'class': tag ? 'tag' : '', text: tag && tag !== 'none' ? tag : '→' })]);
  }
  function govMode(m) {
    var at = m && m.governance_at_call ? m.governance_at_call.mode + ' · ' + m.governance_at_call.posture : '—';
    return irow('Governance mode / posture', at, 'Now: ' + (C.gov ? C.gov.mode + ' · ' + C.gov.posture : '—') + '. Recorded at the call; changing it is an operator act.');
  }
  function renderInspector() {
    var host = C.ctx && C.ctx.active && C.ctx.inspector;
    if (!host) return;
    clear(host);
    host.appendChild(h('button', { 'class': 'insp-close', 'aria-label': 'Close inspector', text: '✕', onclick: function () { document.body.classList.remove('insp-open'); } }));
    host.appendChild(h('span', { 'class': 'lbl', text: 'Decision inspector' }));
    var m = selMeeting(), mo = selMotion();
    if (C.view === 'constitution') inspectDoc(host);
    else if (mo && m) inspectMotion(host, m, mo);
    else if (m) inspectMeeting(host, m);
    else inspectOverview(host);
    host.appendChild(h('div', { 'class': 'rule cvx-rule' }, [h('div', { 'class': 'k', text: 'Boundary rule' }), h('p', { text: BOUNDARY })]));
  }
  function standing(m) {
    if (!signedIn()) return 'Guest: public reads only';
    var a = actorIn(m);
    return a ? 'Attendee as ' + who(a) + (isChair(m) ? ' · Chair' : '') : 'Not an attendee (join to act)';
  }
  function inspectMotion(host, m, mo) {
    var t = tally(mo), fr = mo.flame_review || {};
    host.appendChild(h('div', { 'class': 'ins-cls', text: gate(mo) ? 'Motion · constitutional entry gate' : 'Motion' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: clean(mo.motion) }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: mo.id + ' · ' + m.id }));
    host.appendChild(irow('State', motionState(mo, m), t.yea + ' yea · ' + t.nay + ' nay · ' + t.abstain + ' abstain' + (mo.resolved_at ? ' · resolved ' + fmtTime(mo.resolved_at) : '')));
    host.appendChild(irow('Authority', gate(mo) ? 'Attendees · GOV-005 gate' : 'Attendees of ' + m.id, 'Proposed by ' + who(mo.proposer) + '. Chair: ' + who(chairOf(m)) + '.'));
    host.appendChild(irow('Quorum', attendees(m).length + ' / ' + m.quorum, quorate(m) ? 'Quorate' : 'Not quorate'));
    host.appendChild(irow('Rule', 'GOV-001 §5 · Flame ' + flame(mo), (fr.laws_cited || []).map(function (c) { return 'Law ' + c.law + ' (' + c.severity + ')'; }).join(', ') || 'No law cited'));
    host.appendChild(irow('Your standing', standing(m)));
    var s = seedFor('motion', mo.id);
    host.appendChild(irow('Provenance', s === 'loading' ? 'Reading Seeds…' : s ? s.doi : 'Seed recorded at proposal', s && s.doi ? 'Seed type motion · ' + fmtTime(s.timestamp || s.created_at) : 'Not in the newest public Seed page.'));
    host.appendChild(govMode(m));
    var acts = h('div', { 'class': 'acts' }, [h('span', { 'class': 'lbl', text: 'Actions' })]);
    acts.appendChild(act('Discuss in Town Hall (Comms)', openTownHall));
    acts.appendChild(act('Vote', function () { openAct('vote'); }, 'enter'));
    acts.appendChild(act('Raise a point of order', function () { openAct('poo'); }));
    acts.appendChild(act('Inspect rule', function () { C.doc = 'GOV-001'; setView('constitution'); }));
    acts.appendChild(act('Change governance mode · operator sign-in required', null, '', 'none'));
    host.appendChild(acts);
  }
  function inspectMeeting(host, m) {
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Meeting' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: clean(m.subject) }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: m.id + ' · ' + m.status }));
    host.appendChild(irow('State', String(m.status).toUpperCase(), 'Called ' + fmtTime(m.called_at) + (m.adjourned_at ? ' · adjourned ' + fmtTime(m.adjourned_at) : '')));
    host.appendChild(irow('Authority', 'Chair ' + who(chairOf(m)), 'Caller ' + who(m.caller) + '. Only the caller adjourns; only the Chair rules.'));
    host.appendChild(irow('Quorum', attendees(m).length + ' / ' + m.quorum, attendees(m).map(who).join(', ') || 'No attendees'));
    host.appendChild(irow('Your standing', standing(m)));
    host.appendChild(irow('Provenance', m.seed_doi || 'Seed recorded at call', 'Seed type meeting_called'));
    host.appendChild(govMode(m));
    var acts = h('div', { 'class': 'acts' }, [h('span', { 'class': 'lbl', text: 'Actions' })]);
    if (m.status === 'open') {
      acts.appendChild(actorIn(m) ? act('Propose a motion', function () { openAct('motion'); }, 'enter') : act('Join the meeting', function () { openAct('join'); }, 'enter'));
      if (aliases().indexOf(String(m.caller || '')) !== -1) acts.appendChild(act('Adjourn', function () { openAct('adjourn'); }));
    }
    acts.appendChild(act('Discuss in Town Hall (Comms)', openTownHall));
    host.appendChild(acts);
  }
  function inspectDoc(host) {
    var d = C.docs[C.doc];
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Constitutional document' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: d && d.meta ? clean(d.meta.title) : C.doc }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: C.doc }));
    host.appendChild(irow('Status', d && d.meta ? d.meta.status + ' · v' + d.meta.version : '—', 'Drafts become binding through a ratification vote in a meeting.'));
    host.appendChild(irow('Flame', d && d.meta ? d.meta.flame : '—', 'No action of CIVITAS may override the Six Fold Flame.'));
    host.appendChild(irow('Source', '/api/vault/documents/' + C.doc.toLowerCase()));
  }
  function inspectOverview(host) {
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Civitas' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: 'Formal governance' }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: 'Meetings → motions → votes' }));
    host.appendChild(irow('Who can act', 'Registered agents, as themselves', 'Calling is open; proposing and voting need attendance at a quorate meeting.'));
    host.appendChild(irow('Town Hall', 'Input to the agenda only', TOWNHALL));
    host.appendChild(irow('Governance mode / posture', C.gov ? C.gov.mode + ' · ' + C.gov.posture : '—', 'Operator-held setting.'));
  }

  // ── chrome: chips, HUD (active meeting / pending vote / civic alerts) ─────
  function chips() {
    if (!C.ctx || !C.ctx.active) return;
    var list = [signedIn() ? { text: 'Principal resolved · fail closed', cls: 'green' } : { text: 'Guest · public reads', cls: 'opt' },
                { text: 'Town Hall ≠ formal governance', cls: 'warn opt', title: TOWNHALL }];
    A.setChips(list);
    var m = selMeeting(), mo = selMotion(), pend = pendingMotions();
    A.setHudFilter((m ? 'Meeting ' + m.id + ' · ' + m.status : 'No meeting selected') + ' · ' +
      (mo ? 'Vote: ' + mo.id + ' ' + motionState(mo, m) : 'Pending votes ' + pend.length) + ' · Civic alerts ' + civicAlerts());
  }
  function crumb() { if (C.ctx && C.ctx.active) A.setCrumb('◇ Civitas / ' + ((VIEWS.filter(function (v) { return v.id === C.view; })[0] || {}).label || '')); }
  function renderAll() { crumb(); renderSidebar(); renderCanvas(); renderInspector(); chips(); }

  // ── state changes ─────────────────────────────────────────────────────────
  function setView(v) {
    if (!VIEWS.some(function (x) { return x.id === v; })) return;
    C.view = v; if (C.act && v !== 'chamber' && v !== 'meetings') C.act = null;
    report(true); renderAll();
  }
  function selectMeeting(id) { C.meeting = SAFE_ID.test(id) ? id : ''; C.motion = ''; C.act = null; C.result = null; C.view = 'chamber'; report(true); renderAll(); reveal(); }
  function selectMotion(id) {
    var x = motionById(id);
    C.motion = x ? id : ''; C.meeting = x ? x.m.id : C.meeting; C.act = null; C.result = null;
    if (C.view !== 'votes') C.view = 'chamber';
    report(true); renderAll(); reveal();
  }
  function reveal() { if (window.matchMedia && window.matchMedia('(max-width:1180px)').matches) document.body.classList.add('insp-open'); }

  // Live: governance events on the read-only public feed trigger a public re-read.
  A.on('event', function (d) {
    if (!C.ctx || !C.ctx.active) return;
    var t = (d && d.type) || '', p = (d && d.payload) || {};
    if (GOV_EVENTS.test(t)) { loadMeetings(); loadAudit(); }
    if (t === 'audit_event' && p.component === 'governance') loadAudit();
    if (t === 'governance_updated') loadGov();
  });

  return {
    deactivate: function () { if (C.ctx) C.ctx.active = false; C.act = null; },
    mount: function (ctx) {
      C.ctx = ctx; C.ctx.active = true;
      var p = ctx.params || {};
      C.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : 'chamber';
      C.meeting = p.meeting && SAFE_ID.test(p.meeting) ? p.meeting : '';
      C.motion = p.motion && SAFE_ID.test(p.motion) ? p.motion : '';
      C.doc = DOCS.some(function (d) { return d.id === p.doc; }) ? p.doc : '';
      C.act = null; C.result = null;
      document.title = 'SIGNOMY — Civitas';
      loadAgents(); loadMeetings(); loadGov(); loadSeats(); loadSessions(); loadAudit();
      report();
      renderAll();
    }
  };
})();
