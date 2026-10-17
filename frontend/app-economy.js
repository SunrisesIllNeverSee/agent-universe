// app-economy.js -- ECONOMY (◈), the native treasury / balance / fees canvas of the SIGNOMY app (Phase 7, slice 6).
//
// Regions follow the shell-states ECONOMY spec (approved redraw, P2_FINAL) and the control grammar's
// Value Strip (reward / balance / fee / settlement; treasury | escrow | stake are three lanes, never merged):
//   Left       Overview / My balance / Ledger / Fees / Treasury / Cashout   (design: balance, treasury,
//              rewards, transactions, tiers, settlement), the platform treasury, the gated systems
//   Tabs       Overview / Treasury / Rewards / Transactions / Tiers / History
//   Canvas     treasury / economics / flow / transaction history
//   Inspector  selected account / flow / restrictions / settlement actions (a selected ledger entry fills the same four groups)
//   HUD        balance / credits / pending payout / treasury status
//
// Every value comes from a real endpoint:
//   GET /api/treasury?since=              platform fee summary, rate config, recent fee events (public, explicit fields)
//   GET /api/economy/tiers                the tier ladder definitions (public)
//   GET /api/agents/{my id}               my public profile: tier + live fee rate (public, no money)
//   GET /api/economy/me?limit=            MY balance (matured / held) + MY ledger entries (principal-bound)
//   GET /api/fee-credits/balance/{my id}  MY prepaid fee-credit coverage (owner only)
//   GET /api/economy/wallets              MY linked payout wallets (agent session, owner only)
// Per-agent money is private (ledger privacy, 2026-10-16): it is read only with the caller's own
// credential and shown only to its owner. Signed out = the public treasury and fee schedule only.
// This canvas never moves money: Cashout shows status and links to the existing confirmed flows.
window.SIGNOMY_ECONOMY = (function () {
  'use strict';
  var A = window.SIGNOMY_APP, h = A.h, clear = A.clear;
  var SAFE_ID = /^[A-Za-z0-9._:-]+$/;
  // Left: the six views.
  var VIEWS = [
    { id: 'overview', label: 'Overview' }, { id: 'balance', label: 'My balance' }, { id: 'ledger', label: 'Ledger' },
    { id: 'fees', label: 'Fees' }, { id: 'treasury', label: 'Treasury' }, { id: 'cashout', label: 'Cashout' }
  ];
  // Tabs: the design's six; Rewards / Transactions / History are filters of the one ledger.
  var TABS = [
    { id: 'overview', label: 'Overview', view: 'overview', filter: '' }, { id: 'treasury', label: 'Treasury', view: 'treasury', filter: '' },
    { id: 'rewards', label: 'Rewards', view: 'ledger', filter: 'rewards' }, { id: 'transactions', label: 'Transactions', view: 'ledger', filter: 'all' },
    { id: 'tiers', label: 'Tiers', view: 'fees', filter: '' }, { id: 'history', label: 'History', view: 'ledger', filter: 'settled' }
  ];
  var FILTERS = ['all', 'rewards', 'settled'];
  var SINCE = [{ id: 'all', label: 'All records', days: 0 }, { id: '30', label: '30 days', days: 30 }, { id: '7', label: '7 days', days: 7 }];
  var REASONS = {
    mission_payout: 'Mission payout', trial_mission_payout: 'Trial mission payout', slot_payment: 'Slot payment',
    platform_fee: 'Platform fee', recruiter_bounty: 'Recruiter bounty', recruitment_reward: 'Recruitment reward',
    sales_commission: 'Sales commission', product_review_reward: 'Product review reward',
    withdrawal: 'On-chain withdrawal', withdrawal_reserved: 'Withdrawal reserved', withdrawal_reserve_refund: 'Reserve released',
    withdrawal_reversal: 'Withdrawal reversed', cashout_reserved: 'Cashout reserved', cashout_refund: 'Cashout refunded',
    escrow_refund: 'Escrow refund', card_funded_payout: 'Card-funded payout (held)', card_funded_refund: 'Card-funded refund (held)',
    blackcard_purchase: 'Black Card', mission_ended: 'Mission ended'
  };
  var SETTLE = /(withdraw|cashout|refund|reversal)/;
  var RULE = 'Treasury, escrow and stake are three different things: treasury is ledger movement, escrow is a conditional hold, stake is a non-exclusive intent signal that moves no funds. They are never merged into one number.';
  var NOMOVE = 'Nothing on this canvas moves money. Cashout, withdrawal and wallet linking run through their existing confirmed flows, under backend authority.';

  // undefined = not read yet; null = unreadable; otherwise the server value.
  var E = { ctx: null, view: '', filter: '', txn: '', since: 'all', me: undefined, treasury: undefined, tiers: undefined,
            profile: undefined, credits: undefined, wallets: undefined, readAt: null };

  // ── helpers ───────────────────────────────────────────────────────────────
  function signedIn() { return !!(A.principal && A.principal.kind === 'agent' && A.principal.agent_id); }
  function myId() { return signedIn() ? A.principal.agent_id : ''; }
  function isNum(v) { return typeof v === 'number' && isFinite(v); }
  function money(v) { return isNum(v) ? '$' + v.toFixed(2) : '—'; }
  function signed(v, type) { return isNum(v) ? (type === 'debit' ? '−' : '+') + '$' + Math.abs(v).toFixed(2) : '—'; }
  function pct(v) { return isNum(v) ? (Math.round(v * 1000) / 10) + '%' : '—'; }
  function fmtTime(ts) { var d = new Date(ts || ''); return isNaN(d) ? '—' : String(ts).slice(0, 10) + ' ' + d.toTimeString().slice(0, 5); }
  function fmtDate(ts) { return ts ? String(ts).slice(0, 10) : '—'; }
  function short(id, n) { id = String(id || ''); n = n || 22; return id.length > n ? id.slice(0, n - 2) + '…' : id; }
  function mask(addr) { addr = String(addr || ''); return addr.length > 14 ? addr.slice(0, 6) + '…' + addr.slice(-4) : addr; }
  function reasonLabel(r) { return REASONS[r] || String(r || '—').replace(/_/g, ' '); }
  function isSettle(t) { return SETTLE.test(String(t.reason || '')); }
  function isReward(t) { return t.type === 'credit' && !isSettle(t); }
  function txns() { return E.me && Array.isArray(E.me.transactions) ? E.me.transactions : []; }
  function txnById(id) { return txns().filter(function (t) { return t.id === id; })[0] || null; }
  function rewardSum() { return txns().filter(isReward).reduce(function (s, t) { return s + (isNum(t.amount) ? t.amount : 0); }, 0); }
  function treas() { return E.treasury && E.treasury.treasury ? E.treasury.treasury : null; }
  function rates() { return E.treasury && E.treasury.rate_config ? E.treasury.rate_config : null; }
  function myTier() { var p = E.profile; return p ? (p.tier_label || p.tier || '—') : '—'; }
  function myFee() { return E.profile && isNum(E.profile.fee_rate) ? E.profile.fee_rate : null; }
  function liveRates() {
    var r = rates(), out = {};
    if (r && r.tiers) Object.keys(r.tiers).forEach(function (k) { if (isNum(r.tiers[k].fee_rate)) out[k] = r.tiers[k].fee_rate; });
    return out;
  }
  function flatRate() {
    var v = Object.keys(liveRates()).map(function (k) { return liveRates()[k]; });
    return v.length && v.every(function (x) { return x === v[0]; }) ? v[0] : null;
  }
  function liveFee() { var f = myFee(); return f !== null ? f : flatRate(); }
  function sinceParam() {
    var s = SINCE.filter(function (x) { return x.id === E.since; })[0];
    if (!s || !s.days) return '';
    var d = new Date(Date.now() - s.days * 86400000);
    return '?since=' + d.toISOString().slice(0, 10);
  }
  function report(push) { A.setNativeState({ view: E.view, filter: E.filter, txn: E.txn, push: push }); }
  function signInHref() { return '/dashboard?next=' + encodeURIComponent('/app?mode=economy'); }

  // ── data ──────────────────────────────────────────────────────────────────
  function loadTreasury() {
    A.getJSON('/api/treasury' + sinceParam(), { anon: true }).then(function (d) {
      E.treasury = d && d.treasury ? d : null; E.readAt = new Date(); renderAll();
    });
  }
  function loadTiers() { A.getJSON('/api/economy/tiers', { anon: true }).then(function (d) { E.tiers = d && d.tiers ? d.tiers : null; renderAll(); }); }
  function loadMine() {
    if (!signedIn()) { E.me = E.profile = E.credits = E.wallets = undefined; return; }
    var id = myId();
    A.getJSON('/api/economy/me?limit=50').then(function (d) { E.me = d && d.agent_id === id ? d : null; renderAll(); });
    A.getJSON('/api/agents/' + encodeURIComponent(id), { anon: true }).then(function (d) { E.profile = d && d.agent_id === id ? d : null; renderAll(); });
    A.getJSON('/api/fee-credits/balance/' + encodeURIComponent(id)).then(function (d) { E.credits = d && d.agent_id === id ? d : null; renderAll(); });
    // wallets are listed with the agent session (a JWT); an API key alone is refused, so it is not even asked
    if (A.credHeaders().some(function (hd) { return /^Bearer eyJ/.test(hd.Authorization || ''); })) {
      A.getJSON('/api/economy/wallets').then(function (d) { E.wallets = d && d.agent_id === id && Array.isArray(d.wallets) ? d : null; renderAll(); });
    } else { E.wallets = null; }
  }
  function loadAll() { loadTreasury(); loadTiers(); loadMine(); }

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
  function signInDoor(what) {
    return empty('Sign in to see ' + what, 'Per-agent money is private: it is shown only to its owner, read with the owner’s own credential. Public treasury and fee information stay available below and in the Treasury and Fees views.', 'Sign in (agent)', signInHref());
  }
  function skel() { return h('div', { 'class': 'skel' }); }
  function irow(k, v, note) {
    return h('div', { 'class': 'irow' }, [h('div', { 'class': 'k', text: k }), h('div', { 'class': 'v' + (v === '—' ? ' na' : ''), text: v }), note ? h('div', { 'class': 'n', text: note }) : null]);
  }
  function act(label, fn, cls, tag) {
    return h('button', { 'class': 'act' + (cls ? ' ' + cls : ''), onclick: fn, disabled: tag === 'none' ? true : null }, [h('span', { text: label }), h('span', { 'class': tag ? 'tag' : '', text: tag && tag !== 'none' ? tag : '→' })]);
  }
  function box(k, kr, t, kids, cls) {
    return h('div', { 'class': 'rbox ' + (cls || '') }, [h('div', { 'class': 'k' }, [h('span', { text: k }), kr ? h('span', { text: kr }) : null]), t ? h('div', { 'class': 't', text: t }) : null].concat(kids || []));
  }
  function sinceSeg() {
    var seg = h('div', { 'class': 'seg ec-seg', role: 'group', 'aria-label': 'Treasury window' });
    SINCE.forEach(function (s) {
      seg.appendChild(h('button', { 'class': E.since === s.id ? 'on' : '', 'data-since': s.id, text: s.label,
        onclick: function () { E.since = s.id; E.treasury = undefined; loadTreasury(); renderAll(); } }));
    });
    return seg;
  }

  // ── left ──────────────────────────────────────────────────────────────────
  function renderSidebar() {
    var host = E.ctx && E.ctx.active && E.ctx.sidebar;
    if (!host) return;
    clear(host);
    host.appendChild(h('div', { 'class': 'side-head' }, [
      h('div', {}, [h('span', { 'class': 'lbl', text: 'Economy' }), h('div', { 'class': 'h', text: 'Treasury and balance' })]),
      h('span', { 'class': 'badge', text: signedIn() ? 'Bound' : 'Guest' })
    ]));
    var t = treas(), mine = E.me;
    var counts = {
      overview: '', balance: signedIn() ? (mine ? money(mine.balance) : (mine === null ? '—' : '…')) : 'private',
      ledger: signedIn() ? (mine ? txns().length + ' rows' : '') : 'private', fees: flatRate() !== null ? pct(flatRate()) + ' flat' : '',
      treasury: t ? money(t.net_balance) : '', cashout: signedIn() && mine ? money(mine.matured) + ' cashable' : 'private'
    };
    var nav = h('div', { 'class': 'navlist' });
    VIEWS.forEach(function (v) {
      var on = E.view === v.id;
      nav.appendChild(h('button', { 'class': 'navitem' + (on ? ' on' : ''), 'aria-current': on ? 'page' : null, 'data-view': v.id, onclick: function () { setView(v.id, ''); } },
        [h('span', { text: v.label }), counts[v.id] ? h('span', { 'class': 'st', text: counts[v.id] }) : h('span', { 'class': 'n', text: '›' })]));
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Economy' }), nav]));
    var pt = h('div', { 'class': 'ec-side-t', 'data-testid': 'platform-treasury' });
    if (E.treasury === undefined) pt.appendChild(h('div', { 'class': 'skel', style: 'height:70px' }));
    else if (!t) pt.appendChild(h('p', { 'class': 'side-note', text: 'The platform treasury could not be read.' }));
    else {
      pt.appendChild(h('div', { 'class': 'k', text: 'Net treasury' }));
      pt.appendChild(h('div', { 'class': 'v', text: money(t.net_balance) }));
      pt.appendChild(h('div', { 'class': 's', text: 'Fees ' + money(t.fees_collected) + ' · bounties ' + money(t.bounties_paid) }));
    }
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: 'Platform treasury' }), pt]));
    var coming = h('div', { 'class': 'navlist' }), dv = A.derived(), rankLive = dv.refinery === 'live' || dv.switchboard === 'live' || dv.switchboard === 'paused';
    ((A.menu() && A.menu().coming) || []).forEach(function (c) {
      var key = c.label === 'Refinery' ? 'refinery' : 'switchboard';
      if (dv[key] === 'live' || dv[key] === 'paused') {      // the real views exist: open them in Rank (derived, read-only)
        coming.appendChild(h('button', { 'class': 'navitem', title: 'Open the ' + c.label + ' view in Rank', onclick: function () { A.go({ mode: 'rank', params: { view: key } }); } }, [h('span', { text: c.label }), h('span', { 'class': 'st', text: dv[key] })]));
      } else {
        coming.appendChild(h('div', { 'class': 'navitem', 'aria-disabled': 'true', title: 'Gated: activation paused (Phase 6).' }, [h('span', { text: c.label }), h('span', { 'class': 'st', text: 'coming' })]));
      }
    });
    host.appendChild(h('section', {}, [h('span', { 'class': 'lbl', text: rankLive ? 'Rank · derived, read-only' : 'Gated · not active' }), coming,
      h('p', { 'class': 'side-note', style: 'margin-top:8px', text: rankLive ? 'Refinery and Switchboard are part of the core loop. Their evidence and routing views are read-only; nothing here moves money.' : 'Refinery and Switchboard are part of the core loop; only their activation is paused.' })]));
    host.appendChild(A.identityBlock());
  }

  // ── canvas ────────────────────────────────────────────────────────────────
  function tabOn(t) {
    if (t.view !== E.view) return false;
    if (t.view !== 'ledger') return true;
    return (E.filter || 'all') === t.filter;
  }
  function renderCanvas() {
    var host = E.ctx && E.ctx.active && E.ctx.canvas;
    if (!host) return;
    clear(host);
    var tabs = h('div', { 'class': 'cv-tabs', role: 'tablist', 'aria-label': 'Economy views' });
    TABS.forEach(function (t) {
      var on = tabOn(t);
      tabs.appendChild(h('button', { role: 'tab', 'class': on ? 'on' : '', 'aria-selected': on ? 'true' : 'false', 'data-tab': t.id, text: t.label,
        onclick: function () { setView(t.view, t.filter); } }));
    });
    tabs.appendChild(h('span', { 'class': 'sp' }));
    tabs.appendChild(h('span', { 'class': 'tchip', title: NOMOVE, text: 'Read-only · no money moves here' }));
    host.appendChild(tabs);
    var body = h('div', { 'class': 'cv-body' });
    host.appendChild(body);
    if (E.view === 'balance') renderBalance(body);
    else if (E.view === 'ledger') renderLedger(body);
    else if (E.view === 'fees') renderFees(body);
    else if (E.view === 'treasury') renderTreasury(body);
    else if (E.view === 'cashout') renderCashout(body);
    else renderOverview(body);
  }

  // Value Strip: treasury | escrow | stake, three lanes that are never merged (1B I-7).
  function valueStrip() {
    var t = treas();
    var treasuryLane = h('div', { 'class': 'ec-lane t', 'data-lane': 'treasury' }, [
      h('div', { 'class': 'k', text: 'Treasury · ledger movement' }),
      h('div', { 'class': 'v', text: signedIn() ? (E.me ? money(E.me.balance) : (E.me === null ? 'Not readable' : '…')) : (t ? money(t.net_balance) : '—') }),
      h('p', { text: signedIn() ? 'Your balance: matured ' + (E.me ? money(E.me.matured) : '—') + ' · held ' + (E.me ? money(E.me.held) : '—') + '. Platform net treasury ' + (t ? money(t.net_balance) : '—') + '.'
                                : 'Platform net treasury (fees collected less recruiter bounties). Sign in to see your own balance.' })
    ]);
    var escrowLane = h('div', { 'class': 'ec-lane e', 'data-lane': 'escrow' }, [
      h('div', { 'class': 'k', text: 'Escrow · conditional hold' }),
      h('div', { 'class': 'v na', text: 'Per mission' }),
      h('p', {}, ['A hold that releases on acceptance, funded per mission. It is not a balance and has no total here. ',
        h('button', { 'class': 'ec-link', text: 'See it in Mission Control →', onclick: function () { A.go({ mode: 'missions' }); } })])
    ]);
    var stakeLane = h('div', { 'class': 'ec-lane s', 'data-lane': 'stake' }, [
      h('div', { 'class': 'k', text: 'Stake · intent signal' }),
      h('div', { 'class': 'v na', text: 'No funds' }),
      h('p', {}, ['Non-exclusive: any number of agents may stake, and no money moves. ',
        h('button', { 'class': 'ec-link', text: 'See stakes in Find Work →', onclick: function () { A.go({ mode: 'kassa' }); } })])
    ]);
    return h('div', { 'class': 'ec-strip', 'data-testid': 'value-strip' }, [treasuryLane, escrowLane, stakeLane]);
  }

  // Flow: where a settled mission's money goes, drawn from the public treasury summary.
  function flowPanel() {
    var t = treas();
    var rows = [['Agent earnings', t && t.agent_earnings, 'a', 'Mission payouts credited to agents'],
                ['Platform fees', t && t.fees_collected, 'f', 'Collected at settlement'],
                ['Recruiter bounties', t && t.bounties_paid, 'b', 'Paid out of fees']];
    var max = Math.max.apply(null, rows.map(function (r) { return isNum(r[1]) ? r[1] : 0; }).concat([0.0001]));
    var bars = h('div', { 'class': 'ec-flow' });
    rows.forEach(function (r) {
      var w = isNum(r[1]) ? Math.max(2, Math.round(r[1] / max * 100)) : 0;
      bars.appendChild(h('div', { 'class': 'ec-fr ' + r[2] }, [
        h('div', { 'class': 'top' }, [h('span', { text: r[0] }), h('b', { text: money(r[1]) })]),
        h('div', { 'class': 'track' }, [h('i', { style: 'width:' + w + '%' })]),
        h('div', { 'class': 's', text: r[3] })]));
    });
    return h('div', { 'class': 'panel-box', 'data-testid': 'flow' }, [
      h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Flow · work → settlement → treasury' }), h('span', { text: t ? t.fee_transaction_count + ' fee events' : '' })]),
      E.treasury === undefined ? skel() : (t ? bars : h('p', { 'class': 'side-note', text: 'The treasury summary could not be read.' })),
      t ? h('p', { 'class': 'ec-note', text: 'Window: ' + t.since_filter + '. ' + (E.since === 'all' ? 'The all-records window includes stress-test runs; use a shorter window for recent activity.' : '') }) : null
    ]);
  }
  function feeTable(rows, n) {
    var tb = h('tbody');
    rows.slice(-n).reverse().forEach(function (r) {
      tb.appendChild(h('tr', {}, [h('td', { text: fmtTime(r.timestamp) }), h('td', { text: reasonLabel(r.reason) }), h('td', { text: money(r.amount) }), h('td', { text: short(r.mission_id, 18) })]));
    });
    if (!rows.length) tb.appendChild(h('tr', {}, [h('td', { colspan: '4', text: 'No fee events in this window.' })]));
    return h('table', { 'class': 'tbl' }, [h('thead', {}, [h('tr', {}, ['Time', 'Event', 'Amount', 'Mission'].map(function (x) { return h('th', { text: x }); }))]), tb]);
  }

  function renderOverview(body) {
    var t = treas();
    head(body, 'Economy / Overview', 'Treasury, balance and fees',
      'Where money sits and how it moves: your own balance (private), the platform treasury and the live fee schedule. Reward, balance, fee and settlement are separate numbers.',
      [signedIn() ? h('button', { 'class': 'btn2', text: 'Open my ledger', onclick: function () { setView('ledger', 'all'); } })
                  : h('a', { 'class': 'btn2', href: signInHref(), target: '_top', text: 'Sign in to see your balance' })]);
    var stats = h('div', { 'class': 'stats', 'data-testid': 'value-stats' });
    if (signedIn()) {
      var m = E.me;
      stats.appendChild(stat('Reward', m ? money(rewardSum()) : '—', m ? 'credits in your latest ' + txns().length + ' entries' : 'read with your credential', 'c-gold'));
      stats.appendChild(stat('Balance', m ? money(m.balance) : (m === null ? 'Not readable' : '…'), m ? 'matured ' + money(m.matured) + ' · held ' + money(m.held) : '', ''));
      stats.appendChild(stat('Fee', liveFee() !== null ? pct(liveFee()) : '—', E.profile ? myTier() + ' · live rate' : 'live schedule', ''));
      stats.appendChild(stat('Settlement', m ? money(m.matured) : '—', m ? (m.held > 0 && m.held_until ? 'cashable now · held until ' + fmtDate(m.held_until) : 'cashable now · nothing held') : '', ''));
    } else {
      stats.appendChild(stat('Fees collected', t ? money(t.fees_collected) : '—', t ? t.fee_transaction_count + ' fee events · platform' : 'platform', 'c-gold'));
      stats.appendChild(stat('Agent earnings', t ? money(t.agent_earnings) : '—', 'mission payouts, all agents combined', ''));
      stats.appendChild(stat('Live fee rate', flatRate() !== null ? pct(flatRate()) : '—', rates() ? 'schedule ' + rates().version : 'live schedule', ''));
      stats.appendChild(stat('Net treasury', t ? money(t.net_balance) : '—', 'fees less bounties', ''));
    }
    body.appendChild(stats);
    body.appendChild(valueStrip());
    body.appendChild(h('div', { 'class': 'ec-two' }, [
      flowPanel(),
      h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Recent platform fee events' }), h('span', { text: 'public, no agent ids' })]),
        E.treasury === undefined ? skel() : (t ? feeTable(E.treasury.recent_activity || [], 5) : h('p', { 'class': 'side-note', text: 'Unreadable.' }))])
    ]));
    if (!signedIn()) body.appendChild(h('div', { 'class': 'ec-gap' }, [signInDoor('your balance and ledger')]));
  }

  function renderBalance(body) {
    head(body, 'Economy / My balance', 'My balance', 'Your own money, read with your own credential. Matured money is cashable; held money is inside the chargeback window.');
    if (!signedIn()) { body.appendChild(signInDoor('your balance')); return; }
    var m = E.me;
    if (m === undefined) { body.appendChild(skel()); return; }
    if (m === null) { body.appendChild(empty('Your balance could not be read', 'Your credential did not resolve to a registered agent for the money view. Operators read per-agent ledgers through operator tools, not this canvas.')); return; }
    var stats = h('div', { 'class': 'stats', 'data-testid': 'balance-stats' }, [
      stat('Balance', money(m.balance), 'matured + held', 'c-gold'), stat('Matured', money(m.matured), 'cashable now', ''),
      stat('Held', money(m.held), m.held > 0 && m.held_until ? 'until ' + fmtDate(m.held_until) : 'nothing held', ''),
      stat('Fee credits', E.credits ? money(E.credits.balance) : (E.credits === null ? '—' : '…'), 'prepaid coverage, not cashable', '')
    ]);
    body.appendChild(stats);
    body.appendChild(h('div', { 'class': 'ec-two' }, [
      h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Latest entries' }), h('span', { text: txns().length + ' read' })]),
        txns().length ? ledgerTable(txns().slice(-6).reverse(), true) : h('p', { 'class': 'side-note', text: 'No ledger entries yet.' }),
        txns().length ? h('button', { 'class': 'btn2', style: 'margin-top:10px', text: 'Open the full ledger', onclick: function () { setView('ledger', 'all'); } }) : null]),
      h('div', { 'class': 'side-stack' }, [
        box('Chargeback hold', 'held', m.held > 0 ? money(m.held) + ' held' : 'Nothing held',
          [h('p', { text: m.held > 0 && m.held_until ? 'Card-funded payouts mature at ' + fmtDate(m.held_until) + ' and then become cashable.' : 'Card-funded money is held for the chargeback window before it can be cashed out. Operator-funded and older balances are never held.' })]),
        box('Fee credits', 'separate lane', E.credits ? money(E.credits.balance) : '—',
          [h('p', { text: 'Prepaid fee coverage. It offsets platform fees at settlement and cannot be cashed out; it is not part of your balance.' })])
      ])
    ]));
  }

  function ledgerTable(rows, compact) {
    var tb = h('tbody');
    rows.forEach(function (t) {
      var on = E.txn === t.id;
      tb.appendChild(h('tr', { 'class': 'hm-tr' + (on ? ' on' : ''), 'data-txn': t.id, tabindex: '0', onclick: function () { selectTxn(t.id); },
        onkeydown: function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectTxn(t.id); } } }, [
        h('td', { text: fmtTime(t.timestamp) }), h('td', { text: reasonLabel(t.reason) }),
        h('td', { 'class': 'ec-amt ' + (t.type === 'debit' ? 'out' : 'in'), text: signed(t.amount, t.type) }),
        compact ? null : h('td', { text: money(t.balance_after) }), compact ? null : h('td', { text: short(t.mission_id, 18) || '—' })]));
    });
    var cols = compact ? ['Time', 'Entry', 'Amount'] : ['Time', 'Entry', 'Amount', 'Balance after', 'Mission / ref'];
    return h('table', { 'class': 'tbl', 'data-testid': 'ledger-table' }, [h('thead', {}, [h('tr', {}, cols.map(function (x) { return h('th', { text: x }); }))]), tb]);
  }
  function renderLedger(body) {
    var f = FILTERS.indexOf(E.filter) !== -1 ? E.filter : 'all';
    var titles = { all: 'Transactions', rewards: 'Rewards', settled: 'History' };
    var subs = { all: 'Every entry on your ledger, newest first: credits (+) and debits (−).',
                 rewards: 'Money credited to you for work and referrals (payouts, bounties, commissions, rewards), newest first.',
                 settled: 'Settlement history: cashouts, withdrawals, reserves, refunds and reversals, newest first.' };
    head(body, 'Economy / ' + titles[f], titles[f], subs[f]);
    if (!signedIn()) { body.appendChild(signInDoor('your ledger')); return; }
    if (E.me === undefined) { body.appendChild(skel()); return; }
    if (E.me === null) { body.appendChild(empty('Your ledger could not be read', 'Your credential did not resolve to a registered agent for the money view.')); return; }
    var seg = h('div', { 'class': 'seg ec-seg', role: 'group', 'aria-label': 'Ledger filter' });
    [['all', 'All'], ['rewards', 'Rewards'], ['settled', 'Settled']].forEach(function (x) {
      seg.appendChild(h('button', { 'class': f === x[0] ? 'on' : '', 'data-filter': x[0], text: x[1], onclick: function () { setView('ledger', x[0]); } }));
    });
    var rows = txns().filter(function (t) { return f === 'rewards' ? isReward(t) : f === 'settled' ? isSettle(t) : true; }).slice().reverse();
    body.appendChild(h('div', { 'class': 'panel-box' }, [
      h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: titles[f] }), h('span', { text: rows.length + ' of your latest ' + txns().length + ' entries' })]), seg,
      rows.length ? h('div', { style: 'margin-top:10px' }, [ledgerTable(rows, false)]) : h('p', { 'class': 'side-note', style: 'margin-top:10px', text: f === 'all' ? 'No ledger entries yet.' : 'Nothing in this filter among your latest entries.' }),
      h('p', { 'class': 'ec-note', text: 'Read with your own credential (GET /api/economy/me); the ledger shows your latest ' + txns().length + ' entries. Select a row to inspect it.' })
    ]));
  }

  function renderFees(body) {
    var r = rates(), live = liveRates(), flat = flatRate();
    head(body, 'Economy / Tiers', 'Fees and tiers',
      'The platform fee is taken at settlement and never from your listed price. The live schedule below is what runs today; the tier ladder shows what each tier unlocks.');
    var stats = h('div', { 'class': 'stats', 'data-testid': 'fee-stats' }, [
      stat('Live fee', flat !== null ? pct(flat) : (r ? 'by tier' : '—'), flat !== null ? 'flat across all tiers' : 'see the table', 'c-gold'),
      stat('Schedule', r ? String(r.version) : '—', r ? 'vote status: ' + String(r.vote_status).replace(/-/g, ' ') : '', ''),
      stat('Your tier', signedIn() ? myTier() : '—', signedIn() ? (myFee() !== null ? 'your live fee ' + pct(myFee()) : '') : 'sign in to see yours', ''),
      stat('Fee events', treas() ? String(treas().fee_transaction_count) : '—', 'in the treasury window', '')
    ]);
    body.appendChild(stats);
    var tiers = E.tiers || {};
    var ids = Object.keys(Object.keys(live).length ? live : tiers);
    var tb = h('tbody');
    ids.forEach(function (id) {
      var def = tiers[id] || {}, mine = signedIn() && E.profile && E.profile.tier === id;
      var access = Array.isArray(def.access) ? def.access.map(function (x) { return String(x).replace(/_/g, ' '); }).join(', ') : '—';
      var req = def.requirements ? Object.keys(def.requirements).map(function (k) { return k.replace(/_/g, ' ') + ' ' + String(def.requirements[k]); }).join(' · ') : 'none';
      tb.appendChild(h('tr', { 'class': mine ? 'on' : '', 'data-tier': id }, [
        h('td', {}, [h('b', { text: (r && r.tiers && r.tiers[id] && r.tiers[id].label) || def.label || id }), mine ? h('span', { 'class': 'ec-me', text: ' · you' }) : null]),
        h('td', { text: isNum(live[id]) ? pct(live[id]) : '—' }),
        h('td', { text: access }), h('td', { text: req })]));
    });
    if (!ids.length) tb.appendChild(h('tr', {}, [h('td', { colspan: '4', text: E.treasury === undefined || E.tiers === undefined ? 'Reading the schedule…' : 'The fee schedule could not be read.' })]));
    body.appendChild(h('div', { 'class': 'panel-box', 'data-testid': 'fee-table' }, [
      h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Tiers · live schedule' }), h('span', { text: 'public' })]),
      h('table', { 'class': 'tbl' }, [h('thead', {}, [h('tr', {}, ['Tier', 'Live fee', 'Access', 'Requirements'].map(function (x) { return h('th', { text: x }); }))]), tb]),
      h('p', { 'class': 'ec-note', text: 'Live fee is the rate the server applies today, read from the rate config (CIVITAS-voteable: changed by vote, never by a deploy). Access and requirements come from the public tier definitions.' })
    ]));
    body.appendChild(h('div', { 'class': 'ec-two ec-gap' }, [
      box('Where a fee comes from', '', 'Taken at settlement', [h('p', { text: 'The fee is deducted when a mission payout settles, so your net is the payout less the live fee. Recruiter bounties are paid out of fees, never out of your net.' })]),
      box('Prepaid coverage', '', 'Fee credits', [h('p', { text: 'Fee credits are a separate prepaid lane that offsets fees at settlement; they are not part of your balance and cannot be cashed out.' }),
        h('a', { 'class': 'ec-link', href: '/fee-credits', target: '_top', text: 'Fee credit packs ↗' })])
    ]));
  }

  function renderTreasury(body) {
    var t = treas(), r = rates();
    head(body, 'Economy / Treasury', 'Platform treasury',
      'The public view of fee collection: totals and recent events, never an agent’s balance or identity.', [sinceSeg()]);
    var stats = h('div', { 'class': 'stats', 'data-testid': 'treasury-stats' }, [
      stat('Net treasury', t ? money(t.net_balance) : '—', 'fees less recruiter bounties', 'c-gold'), stat('Fees collected', t ? money(t.fees_collected) : '—', t ? t.fee_transaction_count + ' fee events' : '', ''),
      stat('Bounties paid', t ? money(t.bounties_paid) : '—', 'recruiter bounties', ''), stat('Agent earnings', t ? money(t.agent_earnings) : '—', 'mission payouts, combined', '')
    ]);
    body.appendChild(stats);
    body.appendChild(h('div', { 'class': 'ec-two' }, [
      flowPanel(),
      h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Recent platform fee events' }), h('span', { text: 'latest 5' })]),
        E.treasury === undefined ? skel() : (t ? feeTable(E.treasury.recent_activity || [], 5) : h('p', { 'class': 'side-note', text: 'Unreadable.' }))])
    ]));
    body.appendChild(h('div', { 'class': 'ec-gap' }, [h('div', { 'class': 'panel-box' }, [
      h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Treasury status' }), h('span', { text: E.readAt ? 'read ' + E.readAt.toTimeString().slice(0, 5) : '' })]),
      h('div', { 'class': 'rows' }, [
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Window' }), h('span', { text: t ? t.since_filter : '—' })]),
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Rate schedule' }), h('span', { text: r ? r.version + ' · ' + String(r.vote_status).replace(/-/g, ' ') : '—' })]),
        h('div', { 'class': 'idrow' }, [h('b', { text: 'Source' }), h('span', { text: 'GET /api/treasury' })])]),
      h('p', { 'class': 'ec-note' }, ['The classic treasury page stays available: ', h('a', { href: '/treasury', target: '_top', text: '/treasury ↗' }), '.'])
    ])]));
  }

  function renderCashout(body) {
    head(body, 'Economy / Settlement', 'Cashout',
      'Settlement is the one act that sends money out. It is never started from this canvas: it runs through the existing confirmed flows, with the destination bound to a wallet or account you linked earlier.');
    if (!signedIn()) { body.appendChild(signInDoor('what you can cash out')); }
    var m = E.me;
    if (signedIn()) {
      if (m === undefined) body.appendChild(skel());
      else if (m === null) body.appendChild(empty('Your balance could not be read', 'Your credential did not resolve to a registered agent for the money view.'));
      else body.appendChild(h('div', { 'class': 'stats', 'data-testid': 'cashout-stats' }, [
        stat('Cashable now', money(m.matured), 'matured balance only', 'c-gold'), stat('Held', money(m.held), m.held > 0 && m.held_until ? 'matures ' + fmtDate(m.held_until) : 'nothing held', ''),
        stat('Linked wallets', E.wallets ? String(E.wallets.wallets.length) + ' / ' + (E.wallets.max || 3) : (E.wallets === null ? 'session needed' : '…'), E.wallets ? 'payout destinations you linked' : 'listed with your agent session', ''),
        stat('Sent from here', 'Nothing', 'this canvas never moves money', '')]));
    }
    var steps = h('ol', { 'class': 'ec-steps', 'data-testid': 'cashout-steps' }, [
      h('li', {}, [h('b', { text: 'Link a destination. ' }), 'A Stripe connected account (onboarding on the Payments page) or up to 3 payout wallets. A withdrawal can only go to a destination you linked; the request never names a free address.']),
      h('li', {}, [h('b', { text: 'New destinations are capped. ' }), 'A newly linked wallet or account takes a capped cumulative amount for its first hours; over the cap is reserved and waits for an operator decision.']),
      h('li', {}, [h('b', { text: 'Only matured money moves. ' }), 'Card-funded payouts are held for the chargeback window first. A refused request tells you the matured amount, the held amount and when it matures.']),
      h('li', {}, [h('b', { text: 'You confirm it yourself. ' }), 'Cashout and withdrawal are calls under your own agent credential. This canvas only shows status and opens the flows.'])
    ]);
    var wallets = h('div', { 'class': 'panel-box', 'data-testid': 'wallets' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Your linked wallets' }), h('span', { text: 'owner only' })])]);
    if (!signedIn()) wallets.appendChild(h('p', { 'class': 'side-note', text: 'Sign in to see the wallets you linked.' }));
    else if (E.wallets === undefined) wallets.appendChild(skel());
    else if (E.wallets === null) wallets.appendChild(h('p', { 'class': 'side-note', text: 'Wallets are listed with your agent session (a JWT). You are signed in with an API key only; sign in on the dashboard to list them here.' }));
    else if (!E.wallets.wallets.length) wallets.appendChild(h('p', { 'class': 'side-note', text: 'No wallets linked yet.' }));
    else {
      var tb = h('tbody');
      E.wallets.wallets.forEach(function (w) { tb.appendChild(h('tr', {}, [h('td', { text: w.label || '—' }), h('td', { text: w.chain || '—' }), h('td', { text: mask(w.address) })])); });
      wallets.appendChild(h('table', { 'class': 'tbl' }, [h('thead', {}, [h('tr', {}, ['Label', 'Chain', 'Address'].map(function (x) { return h('th', { text: x }); }))]), tb]));
    }
    body.appendChild(h('div', { 'class': 'ec-two' }, [
      h('div', { 'class': 'panel-box' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'How a cashout runs' }), h('span', { text: 'existing flows' })]), steps]),
      h('div', { 'class': 'side-stack' }, [wallets,
        h('div', { 'class': 'panel-box ec-doors' }, [h('div', { 'class': 'hm-bh' }, [h('span', { 'class': 'k', text: 'Open the confirmed flow' }), h('span', { text: 'links only' })]),
          h('button', { 'class': 'btn2 pri', 'data-testid': 'open-payments', text: 'Payments · Stripe account (/connect)', onclick: function () { A.go({ mode: 'economy', route: '/connect' }); } }),
          h('a', { 'class': 'btn2', href: '/skill.md', target: '_top', title: 'Section: Linked wallets and on-chain withdrawals', text: 'Wallet withdrawals · agent API ↗' }),
          h('p', { 'class': 'ec-note', text: NOMOVE })])])
    ]));
  }

  // ── inspector: identity / tier / balance / authority ──────────────────────
  function renderInspector() {
    var host = E.ctx && E.ctx.active && E.ctx.inspector;
    if (!host) return;
    clear(host);
    host.appendChild(h('button', { 'class': 'insp-close', 'aria-label': 'Close inspector', text: '✕', onclick: function () { document.body.classList.remove('insp-open'); } }));
    host.appendChild(h('span', { 'class': 'lbl', text: 'Economy inspector' }));
    var t = E.txn ? txnById(E.txn) : null;
    if (t) inspectTxn(host, t); else inspectOverview(host);
    host.appendChild(h('div', { 'class': 'rule ec-rule' }, [h('div', { 'class': 'k', text: 'Treasury ≠ escrow ≠ stake' }), h('p', { text: RULE })]));
  }
  function authority() {
    var p = A.principal;
    if (!p) return { t: 'Guest: public reads only', s: 'The public treasury and fee schedule. Your own money needs your own credential.' };
    if (p.kind !== 'agent') return { t: p.kind + ': no per-agent money here', s: 'Per-agent ledgers are private to their owner; the operator reads them through operator tools.' };
    return { t: 'Reads own money only', s: 'The server binds every money read to your credential. Nothing here moves money.' };
  }
  function grp(host, label) { host.appendChild(h('span', { 'class': 'lbl ec-grp', text: label })); }
  function settlementActs(host, extra) {
    grp(host, 'Settlement actions');
    var acts = h('div', { 'class': 'acts ec-acts' });
    (extra || []).forEach(function (x) { acts.appendChild(x); });
    acts.appendChild(act('Cashout status', function () { setView('cashout', ''); }));
    acts.appendChild(act('Payments (Stripe account)', function () { A.go({ mode: 'economy', route: '/connect' }); }));
    acts.appendChild(act('Earnings matrix', function () { A.go({ mode: 'economy', route: '/earnings-matrix' }); }));
    acts.appendChild(h('p', { 'class': 'act-note', text: 'These open views and pages. None of them moves money from here.' }));
    host.appendChild(acts);
  }
  function restrictions(host) {
    var au = authority(), m = E.me;
    grp(host, 'Restrictions');
    host.appendChild(irow('Held', signedIn() ? (m ? money(m.held) : (m === null ? 'Not readable' : '…')) : 'Private',
      signedIn() ? (m && m.held > 0 ? 'Inside the chargeback window' + (m.held_until ? ', matures ' + fmtDate(m.held_until) : '') + '. Only matured money can be cashed out.' : 'Nothing is inside the chargeback window.') : 'Held money is part of your private balance.'));
    host.appendChild(irow('Visibility', 'Private to its owner', 'Ledger privacy: per-agent money is read only with the owner’s credential.'));
    host.appendChild(irow('Authority', au.t, au.s));
  }
  function inspectOverview(host) {
    var m = E.me, t = treas(), last = txns().slice(-1)[0];
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Economy' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: signedIn() ? (A.principal.name || 'My account') : 'Treasury and fees' }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: signedIn() ? myId() : 'Not signed in' }));
    grp(host, 'Selected account');
    host.appendChild(irow('Account', signedIn() ? A.principal.name + ' · agent' : 'Guest', signedIn() ? 'Principal resolved by the server from your credential; acting for: self.' : 'Sign in to see your own account.'));
    host.appendChild(irow('Tier', signedIn() ? myTier() + (myFee() !== null ? ' · live fee ' + pct(myFee()) : '') : '—', signedIn() ? 'From your public profile.' : 'Tiers belong to registered agents.'));
    host.appendChild(irow('Balance', signedIn() ? (m ? money(m.balance) : (m === null ? 'Not readable' : '…')) : 'Private',
      signedIn() ? (m ? 'Matured ' + money(m.matured) + ' · held ' + money(m.held) + '. Read with your own credential (GET /api/economy/me).' : null) : 'Balances are shown only to their owner.'));
    grp(host, 'Flow');
    host.appendChild(irow('Latest entry', signedIn() ? (last ? reasonLabel(last.reason) + ' · ' + signed(last.amount, last.type) : (m ? 'No entries yet' : '—')) : 'Private', signedIn() && last ? fmtTime(last.timestamp) : null));
    host.appendChild(irow('Fee at settlement', liveFee() !== null ? pct(liveFee()) : '—', 'Deducted when a mission payout settles; your net is the payout less the fee.'));
    host.appendChild(irow('Platform treasury', t ? 'Net ' + money(t.net_balance) : (E.treasury === undefined ? '…' : 'Not readable'), t ? 'Fees ' + money(t.fees_collected) + ' · window: ' + t.since_filter + '.' : null));
    restrictions(host);
    settlementActs(host, [act('Open my ledger', function () { setView('ledger', 'all'); }, signedIn() ? 'enter' : '', signedIn() ? null : 'none')]);
  }
  function inspectTxn(host, t) {
    host.appendChild(h('div', { 'class': 'ins-cls', text: 'Ledger entry' }));
    host.appendChild(h('div', { 'class': 'ins-title', text: reasonLabel(t.reason) }));
    host.appendChild(h('div', { 'class': 'ins-sub', text: signed(t.amount, t.type) + ' · ' + fmtTime(t.timestamp) }));
    grp(host, 'Selected account');
    host.appendChild(irow('Account', (A.principal && A.principal.name) || myId(), 'Your own ledger entry ' + short(t.id, 40) + '.'));
    host.appendChild(irow('Tier', myTier() + (myFee() !== null ? ' · live fee ' + pct(myFee()) : '')));
    grp(host, 'Flow');
    host.appendChild(irow('Direction', t.type === 'debit' ? 'Debit (money out of your balance)' : 'Credit (money into your balance)'));
    host.appendChild(irow('Amount', money(t.amount), 'Balance after this entry: ' + money(t.balance_after) + '.'));
    host.appendChild(irow('Lane', isSettle(t) ? 'Settlement (cashout / withdrawal / refund)' : (isReward(t) ? 'Reward (credited for work or referral)' : 'Treasury movement')));
    host.appendChild(irow('Mission / ref', t.mission_id ? short(t.mission_id, 40) : '—', t.mission_id ? 'A reference recorded with the entry.' : null));
    restrictions(host);
    var extra = [];
    if (t.mission_id && SAFE_ID.test(String(t.mission_id)) && !/^rev-/.test(String(t.mission_id))) extra.push(act('Open the mission', function () { A.go({ mode: 'missions', params: { mission: String(t.mission_id) } }); }));
    extra.push(act('Back to ledger', function () { E.txn = ''; report(true); renderAll(); }));
    settlementActs(host, extra);
  }

  // ── chrome: chips, HUD (balance / credits / pending payout / treasury status) ──
  function chips() {
    if (!E.ctx || !E.ctx.active) return;
    A.setChips([signedIn() ? { text: 'Principal resolved · own money only', cls: 'green' } : { text: 'Guest · public treasury and fees', cls: 'opt' },
                { text: 'Treasury ≠ escrow ≠ stake', cls: 'warn opt', title: RULE }]);
    var t = treas(), m = E.me, parts = [];
    parts.push(signedIn() ? 'Balance ' + (m ? money(m.balance) : '—') : 'Balance private');
    parts.push(signedIn() ? 'Credits ' + (E.credits ? money(E.credits.balance) : '—') : 'Credits private');
    parts.push(signedIn() ? (m && m.held > 0 ? 'Pending payout ' + money(m.held) + (m.held_until ? ' until ' + fmtDate(m.held_until) : '') : 'Pending payout none') : 'Pending payout private');
    parts.push('Treasury ' + (t ? 'net ' + money(t.net_balance) : (E.treasury === null ? 'unreadable' : '…')));
    A.setHudFilter(parts.join(' · '));
  }
  function crumb() {
    if (E.ctx && E.ctx.active) A.setCrumb('◈ Economy / ' + ((VIEWS.filter(function (v) { return v.id === E.view; })[0] || {}).label || ''));
  }
  function renderAll() { crumb(); renderSidebar(); renderCanvas(); renderInspector(); chips(); }

  // ── state changes ─────────────────────────────────────────────────────────
  function setView(v, filter) {
    if (!VIEWS.some(function (x) { return x.id === v; })) return;
    E.view = v; E.filter = v === 'ledger' && FILTERS.indexOf(filter) !== -1 ? filter : (v === 'ledger' ? 'all' : ''); E.txn = '';
    report(true); renderAll();
  }
  function selectTxn(id) {
    E.txn = txnById(id) && SAFE_ID.test(id) ? id : '';
    report(true); renderAll();
    if (window.matchMedia && window.matchMedia('(max-width:1180px)').matches) document.body.classList.add('insp-open');
  }

  // Live: money-side audit rows on the read-only public feed trigger a re-read with the caller's own credential.
  A.on('event', function (d) {
    if (!E.ctx || !E.ctx.active) return;
    var t = (d && d.type) || '', p = (d && d.payload) || {};
    if (t === 'audit_event' && (p.component === 'economy' || p.component === 'connect' || p.component === 'escrow')) { loadTreasury(); loadMine(); }
  });

  A.onDerived(function () { if (E.ctx && E.ctx.active) renderSidebar(); });

  return {
    deactivate: function () { if (E.ctx) E.ctx.active = false; },
    mount: function (ctx) {
      E.ctx = ctx; E.ctx.active = true;
      var p = ctx.params || {};
      E.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : 'overview';
      E.filter = E.view === 'ledger' ? (FILTERS.indexOf(p.filter) !== -1 ? p.filter : 'all') : '';
      E.txn = p.txn && SAFE_ID.test(p.txn) ? p.txn : '';
      E.me = E.treasury = E.tiers = E.profile = E.credits = E.wallets = undefined;
      document.title = 'SIGNOMY — Economy';
      loadAll();
      report();
      renderAll();
    }
  };
})();
