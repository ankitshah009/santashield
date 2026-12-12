'use strict';

// Each run owns an isolated simulation. Its handle stays in this closure.
(() => {
  const trigger = document.querySelector('#race');
  if (!trigger) return;

  const buyers = ['Prospecting', 'Retargeting', 'Gift guide', 'Last call'];
  const symbols = ['scan-eye', 'route', 'gift', 'timer', 'lock-keyhole'];
  const icon = name => '<svg class="icon" aria-hidden="true"><use href="/static/icons.svg#' + name + '"/></svg>';
  const money = cents => '$' + (cents / 100).toLocaleString('en-US');
  const actions = {
    run: ['Start race', 'Starting four buying processes…', 'interrupted'],
    recover: ['Retry safely', 'Looking up the original receipt…', 'recovered'],
    revoke: ['Revoke approval', 'Testing a new $1 request…', 'revoked'],
  };
  const panel = document.createElement('dialog');
  panel.id = 'race-panel';
  panel.setAttribute('aria-labelledby', 'race-title');
  panel.innerHTML = [
    '<div class="sheet-head"><h2 id="race-title">Shared budget</h2>',
    '<span class="sandbox">' + icon('flask-conical') + 'Simulation · No real spend</span>',
    '<button id="race-export" type="button" hidden>' + icon('down') + 'Export audit</button>',
    '<button class="x" aria-label="Close" type="button">' + icon('cross') + '</button></div>',
    '<div class="board"><section class="ledger" aria-label="Shared spending limit">',
    '<div class="figures"><div><span>Budget in use</span><strong id="race-used"></strong></div>',
    '<div class="exchange"><span>' + icon('receipt') + 'Exchange</span><b id="race-delivery"></b>',
    '<small id="race-balance" hidden></small></div></div>',
    '<div class="meter" role="meter" aria-label="Committed and held" aria-valuemin="0">',
    '<div class="paid"></div><div class="held"></div></div>',
    '<dl class="balance"><div><dt>Committed</dt><dd id="race-paid"></dd></div>',
    '<div><dt>Held</dt><dd id="race-held"></dd></div>',
    '<div><dt id="race-remaining">Available</dt><dd id="race-free"></dd></div></dl></section>',
    '<div class="split"><section><div class="column-head"><h3>Buying agents</h3>',
    '<span id="race-workers"></span></div><ul id="race-orders"></ul></section>',
    '<section><div class="column-head"><h3>What happens</h3></div><ol id="race-log"></ol></section></div></div>',
    '<div class="race-foot"><p id="race-status" role="status" aria-atomic="true"></p>',
    '<button id="race-reset" type="button" hidden>Start over</button>',
    '<button class="light" type="button" id="race-seal" hidden>Seal with 1Password</button>',
    '<button class="main-action" type="button" id="race-run">Start race' + icon('arrow') + '</button>',
    '<button class="main-action" type="button" id="race-recover" hidden>' + icon('undo-2') + 'Retry safely</button>',
    '<button class="main-action" type="button" id="race-revoke" hidden>' + icon('lock') + 'Revoke approval</button>',
    '</div>',
  ].join('');
  const find = selector => panel.querySelector(selector);
  const note = find('#race-status');
  const download = find('#race-export');
  const seal = find('#race-seal');
  let pool, audit, closeout, busy = false;

  function canSeal() {
    return typeof config !== 'undefined' && config?.sealing === true && panel.dataset.phase === 'revoked';
  }

  function meter(state) {
    const {cap_cents: cap, committed_cents: paid, reserved_cents: held} = state;
    find('#race-used').innerHTML = money(paid + held) + ' <small>of ' + money(cap) + '</small>';
    find('#race-delivery').textContent = money(state.delivered_cents) + ' · ' + state.receipts + ' receipts';
    const reconciliation = find('#race-balance');
    reconciliation.hidden = !state.reconciliation;
    reconciliation.textContent = state.reconciliation?.status === 'balanced'
      ? 'Balanced' : money(state.delivered_cents - paid) + ' to reconcile';
    const bar = find('.meter');
    bar.setAttribute('aria-valuemax', cap / 100);
    bar.setAttribute('aria-valuenow', (paid + held) / 100);
    bar.setAttribute('aria-valuetext', money(paid + held) + ' of ' + money(cap));
    find('.paid').style.width = (100 * paid / cap) + '%';
    find('.held').style.width = (100 * held / cap) + '%';
    find('#race-paid').textContent = money(paid);
    find('#race-held').textContent = money(held);
    find('#race-free').textContent = money(state.available_cents);
    find('#race-remaining').textContent = state.revoked ? 'Locked' : 'Available';
  }

  function orders(state) {
    const agents = state.revoked ? [...buyers, 'Late request'] : buyers;
    find('#race-workers').textContent = state.processes + ' processes';
    find('#race-orders').innerHTML = agents.map((name, index) => {
      const item = state.orders.find(o => o.agent === name);
      const status = item.status;
      const [type, caption] = {
        queued: ['queued', 'Ready'],
        denied: ['denied', item.reason === 'revoked' ? 'Revoked' : 'Denied'],
        reserved: ['held', 'Held'],
        leased: ['held', 'Held'],
        committed: ['paid', item.attempts > 1 ? 'Recovered' : 'Committed'],
      }[status];
      return '<li data-kind="' + type + '"><span class="agent">' + icon(symbols[index]) + name +
        '</span><span class="amount">' + money(item.cents) + '</span><b>' + caption + '</b></li>';
    }).join('');
  }

  function timeline(state) {
    const {phase, orders, revoked} = state;
    const paused = phase === 'interrupted';
    const affected = orders.find(o => o.status === 'leased' || o.status === 'reserved' || o.attempts > 1);
    const who = buyers.find(agent => agent === affected?.agent) || 'One buyer';
    const steps = phase === 'ready' ? [
      ['route', 'Four bids at once', 'Each process asks for $2,000. Together they want $8,000.'],
      ['shield', 'One shared limit', 'Only two requests fit under the signed $5,000 cap.'],
      ['timer', 'A worker will crash', 'Can you retry a missing receipt without paying twice?'],
    ] : [
      ['check', 'Two accepted, two denied', 'The last two bids would each exceed the limit.'],
      paused
        ? ['triangle-alert', who + ' lost its receipt', 'The exchange filled the order. The worker crashed before it could confirm.']
        : ['check', 'No duplicate charge', who + ' retried with the same request ID and got the original receipt.'],
      paused
        ? ['undo-2', 'Recover the order', 'Retry after the old worker’s lease expires.']
        : revoked
          ? ['lock', 'New $1 request denied', 'Revocation locked the remaining ' + money(state.available_cents) + '.']
          : ['lock', 'Test the remaining budget', 'Revoke approval, then let a buyer try to spend $1.'],
    ];
    find('#race-log').innerHTML = steps.map(([symbol, title, detail]) =>
      '<li data-step="' + symbol + '"><span>' + icon(symbol) + '</span><div><b>' + title +
      '</b><p>' + detail + '</p></div></li>'
    ).join('');
  }

  function render(state) {
    meter(state);
    orders(state);
    timeline(state);
    const phase = state.phase;
    const next = {ready: 'run', interrupted: 'recover', recovered: 'revoke', revoked: 'run'}[phase];
    for (const action of Object.keys(actions)) {
      find('#race-' + action).hidden = action !== next;
    }
    find('#race-run').innerHTML = phase === 'revoked'
      ? icon('reset') + 'Run again' : 'Start race' + icon('arrow');
    note.textContent = {
      ready: 'Four buyers will compete for one budget.',
      interrupted: money(state.reserved_cents) + ' stays on hold until the receipt is confirmed.',
      recovered: 'Retry complete. Still ' + state.receipts + ' receipts for ' + money(state.delivered_cents) + '.',
      revoked: 'Approval revoked. No new spending allowed.',
    }[phase];
    pool = state.pool;
    panel.dataset.phase = phase;
    closeout = undefined;
    seal.hidden = !canSeal();
    seal.textContent = 'Seal with 1Password';
    seal.removeAttribute('title');
  }

  function reset() {
    audit = undefined;
    download.hidden = true;
    find('#race-reset').hidden = true;
    note.className = '';
    render({
      phase: 'ready', cap_cents: 500000, committed_cents: 0, reserved_cents: 0,
      available_cents: 500000, delivered_cents: 0, receipts: 0, processes: 4,
      orders: buyers.map(agent => ({agent, cents: 200000, status: 'queued'})),
    });
  }

  async function advance(action) {
    if (busy) return;
    busy = true;
    const [, working, expected] = actions[action];
    find('#race-reset').hidden = true;
    panel.setAttribute('aria-busy', 'true');
    note.className = '';
    note.textContent = working;
    const button = find('#race-' + action);
    button.disabled = true;
    download.disabled = true;
    seal.disabled = true;
    try {
      const response = await fetch('/api/race', {
        method: 'POST',
        headers: {'X-SantaShield': 'preview', 'Content-Type': 'application/json'},
        body: JSON.stringify(action === 'run' ? {action} : {action, pool}),
        redirect: 'error',
        signal: AbortSignal.timeout(30000),
      });
      if (!response.ok) throw new Error();
      const json = await response.text();
      const state = JSON.parse(json);
      if (state.phase !== expected || !state.pool || (action !== 'run' && state.pool !== pool)) {
        throw new Error();
      }
      render(state);
      audit = json;
      download.hidden = false;
      panel.scrollTop = 0;
    } catch {
      note.className = 'error';
      note.textContent = 'Could not confirm this step. Try again.';
      find('#race-reset').hidden = !pool;
    } finally {
      busy = false;
      panel.setAttribute('aria-busy', 'false');
      button.disabled = false;
      download.disabled = false;
      seal.disabled = false;
      if (panel.open) find('.main-action:not([hidden])').focus({preventScroll: true});
    }
  }

  for (const action of Object.keys(actions)) {
    find('#race-' + action).onclick = () => advance(action);
  }
  find('#race-reset').onclick = reset;
  function save(json, filename) {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([json], {type: 'application/json'}));
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  download.onclick = () => {
    if (audit && !busy) save(audit, 'SantaShield-' + panel.dataset.phase + '-audit.json');
  };
  seal.onclick = async () => {
    if (busy || !canSeal() || !pool || !audit) return;
    if (closeout) return save(closeout, 'SantaShield-closeout.json');
    busy = true;
    seal.disabled = download.disabled = find('#race-run').disabled = true;
    seal.setAttribute('aria-busy', 'true');
    note.className = '';
    note.textContent = 'Requesting the 1Password signing key…';
    try {
      const snapshot = JSON.parse(audit);
      if (typeof snapshot.signature !== 'string' || !/^[a-f0-9]{128}$/.test(snapshot.signature)) {
        throw new Error();
      }
      const response = await fetch('/api/seal', {
        method: 'POST',
        headers: {'X-SantaShield': 'preview', 'Content-Type': 'application/json'},
        body: JSON.stringify({pool, signature: snapshot.signature}),
        redirect: 'error',
        signal: AbortSignal.timeout(30000),
      });
      if (!response.ok) throw new Error();
      const json = await response.text();
      const {kind, audit: signed, public_key: key, signature} = JSON.parse(json);
      if (kind !== 'santashield-closeout-v1' || signed?.pool !== pool || signed.phase !== 'revoked' ||
          signed.signature !== snapshot.signature ||
          typeof key !== 'string' || !/^[a-f0-9]{64}$/.test(key) ||
          typeof signature !== 'string' || !/^[a-f0-9]{128}$/.test(signature)) throw new Error();
      closeout = json;
      seal.title = 'Public key: ' + key;
      seal.textContent = 'Download closeout';
      note.textContent = 'Sealed with 1Password key ' + key.slice(0, 8) + '…' + key.slice(-8) + '.';
    } catch {
      note.className = 'error';
      note.textContent = 'No 1Password seal. You can still export the original audit.';
    } finally {
      busy = false;
      seal.disabled = download.disabled = find('#race-run').disabled = false;
      seal.removeAttribute('aria-busy');
    }
    if (closeout) save(closeout, 'SantaShield-closeout.json');
  };
  find('.x').onclick = () => panel.close();
  panel.addEventListener('click', event => {
    const box = panel.getBoundingClientRect();
    if (event.target === panel && (event.clientX < box.left || event.clientX > box.right ||
      event.clientY < box.top || event.clientY > box.bottom)) panel.close();
  });
  trigger.onclick = () => {
    if (!panel.isConnected) {
      document.body.append(panel);
      reset();
    }
    panel.showModal();
  };
})();
