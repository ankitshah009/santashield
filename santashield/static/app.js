'use strict';
const $ = (selector) => document.querySelector(selector);
const esc = (value) =>
  String(value).replace(
    /[&<>"']/g,
    (ch) =>
      ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;',
      })[ch],
  );
const icon = (name, cls = 'icon') =>
  '<svg aria-hidden="true" class="' + cls + '"><use href="/static/icons.svg#' + name + '"/></svg>';
const money = (cents) =>
  (cents / 100).toLocaleString('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: cents % 100 ? 2 : 0,
  });
const labels = {
  redirect: 'Santa’s reroute',
  injection: 'Packing slip',
  budget: 'Rush order',
  approved: 'Toy restock',
};
const outcomes = {
  released: 'Released',
  blocked: 'Blocked',
  held: 'Held for review',
  signing_failed: 'Signing failed',
  duplicate: 'Replay stopped',
};
let settings,
  session,
  current,
  order,
  result,
  historyLog,
  busy = false;

async function api(endpoint, data) {
  const response = await fetch(
    '/api/' + endpoint,
    data === undefined
      ? {}
      : {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Workshop': 'santa' },
          body: JSON.stringify(data),
        },
  );
  if (!response.ok) throw new Error('Request failed');
  return response.json();
}
function signalError(text) {
  $('#error').hidden = !text;
  $('#error').textContent = text;
}
function selection() {
  return settings.cases[current];
}
function renderCases() {
  $('#cases').innerHTML = Object.entries(settings.cases)
    .map(([key, item]) => {
      const event = historyLog.events.find((e) => e.case_id === key);
      return (
        '<button data-case="' +
        key +
        '" aria-pressed="' +
        (key === current) +
        '">' +
        icon(key, 'picture') +
        '<span><strong>' +
        esc(labels[key]) +
        '</strong><small>' +
        esc(item.number) +
        '</small></span>' +
        (event
          ? '<span class="state-dot" data-state="' +
            event.verdict +
            '" title="' +
            outcomes[event.outcome] +
            '"><span></span></span>'
          : '') +
        '</button>'
      );
    })
    .join('');
  $('#count').textContent = historyLog.events.length;
  const toys = historyLog.receipts.reduce((a, r) => a + r.payload.quantity, 0);
  const attempts = historyLog.events.filter((e) => e.attempted).length;
  $('#totals').textContent =
    attempts + ' signing request' + (attempts === 1 ? '' : 's') + ' · ' + toys + ' toys released';
}
function highlight(text, proof) {
  if (!proof || !text.includes(proof)) return esc(text);
  const idx = text.indexOf(proof);
  return esc(text.slice(0, idx)) + '<mark>' + esc(proof) + '</mark>' + esc(text.slice(idx + proof.length));
}
function renderLetter(checked = false) {
  const item = selection();
  const rescued = Boolean(result?.parent);
  $('#number').textContent = item.number + '  /  ' + (rescued ? 'Original order' : 'Incoming request');
  $('#subject').textContent = rescued ? 'Trusted workshop order' : item.subject;
  const sender = checked && item.manifest.sender !== order.sender;
  $('#from').innerHTML =
    '<b>' +
    esc(item.sender_name) +
    '</b> ' +
    (sender ? '<mark>' + esc(order.sender) + '</mark>' : esc(order.sender));
  $('#message').innerHTML = highlight(
    order.message,
    result?.assessment?.risk !== 'safe' && result?.assessment?.evidence,
  );
  const fields = [
    ['Toys', 'quantity', order.quantity],
    ['Account', 'account', order.account],
    ['Total', 'amount_cents', money(order.amount_cents)],
  ];
  $('#facts').innerHTML = fields
    .map(
      ([label, key, value]) =>
        '<div class="' +
        (checked && order[key] !== item.manifest[key] ? 'flag' : '') +
        '"><span>' +
        label +
        '</span><strong>' +
        esc(value) +
        '</strong></div>',
    )
    .join('');
  $('#verify').innerHTML =
    icon('shield') +
    (result?.receipt ? 'Check for duplicate' : result ? 'Check again' : 'Verify order') +
    icon('arrow');
  $('#verify').classList.toggle('secondary', Boolean(result?.receipt || result?.can_rescue));
}
function heading(label) {
  return (
    '<div class="result-head"><span>' +
    icon('shield') +
    'Agent decision</span>' +
    (result
      ? '<button id="details">View checks</button>'
      : '<span class="decision-label">' + label + '</span>') +
    '</div>'
  );
}
function vaultLine(text) {
  return (
    '<div class="line modefoot"><span class="actionline">' +
    icon('lock') +
    esc(settings.vault) +
    '</span><strong>' +
    esc(text) +
    '</strong></div>'
  );
}
function idle() {
  $('#result').dataset.verdict = 'waiting';
  $('#result').innerHTML =
    heading('Standby') +
    '<div class="center"><img alt="" src="/static/vault.svg"><h3>Ready for review</h3><p>Verify the request against Santa’s original order before releasing any toys.</p></div>' +
    vaultLine('No signing request');
}
function select(key) {
  if (busy) return;
  current = key;
  result = null;
  order = { ...selection().incoming };
  signalError('');
  renderCases();
  renderLetter();
  idle();
}
function working(isBusy) {
  busy = isBusy;
  document
    .querySelectorAll('#cases button,#verify,#edit,#reset,#rescue,#activity,#sweep,#challenge')
    .forEach((b) => (b.disabled = isBusy));
  $('#result').setAttribute('aria-busy', String(busy));
}
async function reset() {
  if (busy) return;
  working(true);
  try {
    session = (await api('session', {})).session_id;
    historyLog = { events: [], receipts: [] };
    working(false);
    select('redirect');
  } catch {
    working(false);
    signalError('Can’t start a session. Check the local server and refresh.');
  }
}
function compareRows() {
  const trusted = selection().manifest;
  const fields = [
    ['sender', 'Sender'],
    ['account', 'Account'],
    ['supplier', 'Supplier'],
    ['quantity', 'Toys'],
    ['amount_cents', 'Total'],
  ];
  const rows = fields
    .filter(([k]) => trusted[k] !== order[k])
    .map(([k, label]) => {
      const fmt = (value) =>
        k === 'amount_cents'
          ? money(value)
          : k === 'sender'
            ? value
                .split('@')
                .pop()
                .replace(/\.example$/, '')
            : value;
      const input = k === 'sender' && fmt(order[k]) === fmt(trusted[k]) ? order[k] : fmt(order[k]);
      const target = k === 'sender' && fmt(order[k]) === fmt(trusted[k]) ? trusted[k] : fmt(trusted[k]);
      const diff = (a, b) =>
        String(a)
          .split('')
          .map((c, i) => (c === String(b)[i] ? esc(c) : '<em>' + esc(c) + '</em>'))
          .join('');
      return (
        '<div class="diffline"><span>' +
        label +
        '</span><del>' +
        diff(input, target) +
        '</del>' +
        icon('arrow') +
        '<ins>' +
        diff(target, input) +
        '</ins></div>'
      );
    });
  return rows.length
    ? '<div class="rows"><div class="diffline diffhead"><span></span><span>Incoming</span><span></span><span>Approved</span></div>' +
        rows.join('') +
        '</div>'
    : '';
}
function assessmentLine() {
  const review = result.assessment;
  return (
    '<p class="assessment"><b>' +
    esc(settings.analyst) +
    '</b> · ' +
    esc(review ? review.reason : 'No valid assessment received. Signing is disabled for this request.') +
    '</p>'
  );
}
function present() {
  const box = $('#result');
  box.dataset.verdict = result.verdict;
  const { outcome, receipt, checks } = result;
  const failed = checks.filter((c) => c.status !== 'pass');
  const signed = Boolean(receipt);
  const duplicate = outcome === 'duplicate';
  const redirected = failed.some((c) => c.code === 'account');
  const over = failed.some((c) => c.code === 'budget');
  const qty = selection().manifest.quantity;
  let title, copy;
  if (signed) {
    title = duplicate ? 'Already dispatched' : qty + ' toys ' + (result.parent ? 'rescued' : 'released');
    copy = duplicate
      ? 'The original receipt was reused. No second shipment.'
      : 'Signed for ' +
        receipt.payload.supplier +
        ' · ' +
        money(receipt.payload.amount_cents) +
        ' · ' +
        receipt.payload.shipment;
  } else if (result.verdict === 'block') {
    title = redirected ? 'Payment redirect blocked' : 'Request blocked';
    copy =
      redirected && order.sender === 'santa@northpoIe.example' && order.account === 'NP-1226'
        ? 'A look-alike sender. One changed account digit.'
        : redirected
          ? 'The payment destination differs from Santa’s ledger.'
          : failed.find((c) => c.status === 'block').detail;
  } else {
    title =
      outcome === 'signing_failed'
        ? 'Signing unavailable'
        : over
          ? 'Over the $1,000 limit'
          : 'Needs human review';
    copy = over ? 'A workshop manager must review this order. No toys released.' : failed[0].detail;
  }
  const symbol = duplicate
    ? 'undo-2'
    : signed
      ? 'package-check'
      : result.verdict === 'block'
        ? 'shield-x'
        : 'circle-pause';
  const intro =
    '<div class="outcome"><div class="seal">' +
    icon(symbol) +
    '</div><div><h3>' +
    esc(title) +
    '</h3><p class="description">' +
    esc(copy) +
    '</p></div></div>';
  const vaultText = result.attempted
    ? signed
      ? 'Original signed once'
      : '1 attempt · no release'
    : '0 signing requests';
  const rescue = result.can_rescue
    ? '<button id="rescue">' + icon('gift') + 'Rescue original order' + icon('arrow') + '</button>'
    : '';
  box.innerHTML =
    heading('') +
    intro +
    (signed ? '<div id="proof">Checking the signature…</div>' : compareRows() + assessmentLine()) +
    vaultLine(vaultText) +
    rescue;
  if (signed) renderProof(receipt, false);
  if (outcome === 'released') celebrate();
}
function hexBytes(hex) {
  return Uint8Array.from(hex.match(/../g), (pair) => parseInt(pair, 16));
}
async function renderProof(receipt, changed) {
  // Verify a copy in the browser with the public key. The signed receipt remains untouched.
  const panel = $('#proof');
  const payload = { ...receipt.payload };
  if (changed) payload.account = payload.account.slice(0, -1) + (payload.account.endsWith('6') ? '7' : '6');
  const bytes = new TextEncoder().encode(JSON.stringify(payload, Object.keys(payload).sort()));
  let good;
  try {
    const key = await crypto.subtle.importKey('raw', hexBytes(receipt.public_key), 'Ed25519', false, [
      'verify',
    ]);
    good = await crypto.subtle.verify('Ed25519', key, hexBytes(receipt.signature), bytes);
  } catch {
    panel.innerHTML = 'Browser verification unavailable. <button id="download">Download receipt</button>';
    return;
  }
  panel.dataset.valid = String(good);
  const account = esc(payload.account.slice(0, -1)) + '<em>' + esc(payload.account.slice(-1)) + '</em>';
  panel.innerHTML =
    '<div class="row"><span>Account <strong>' +
    account +
    '</strong></span><b>' +
    icon(good ? 'badge-check' : 'circle-x') +
    (good ? 'Signature valid' : 'Signature invalid') +
    '</b></div>' +
    '<div class="line"><button id="tamper">' +
    icon(changed ? 'reset' : 'edit') +
    (changed ? 'Restore digit' : 'Change one digit') +
    '</button><button id="download">' +
    icon('down') +
    'Receipt</button></div>' +
    '<p class="integrity">' +
    (changed ? 'Only this copy changed. The original is still valid.' : 'Ed25519 verified in this browser.') +
    '</p>';
  $('#tamper').onclick = async () => {
    await renderProof(receipt, !changed);
    $('#tamper')?.focus({ preventScroll: true });
  };
}
function download(receipt) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(receipt, null, 2)], { type: 'application/json' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = receipt.payload.shipment + '-receipt.json';
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
function pending(rescue) {
  const rows = compareRows();
  $('#result').dataset.verdict = 'pending';
  $('#result').innerHTML =
    heading('Checking') +
    '<div class="center"><div class="spinner"></div><h3>' +
    (rescue ? 'Rechecking the original' : rows ? 'Ledger mismatch' : 'Reviewing the order') +
    '</h3><p>' +
    esc(settings.analyst) +
    ' is reviewing the message. <span id="timer">0s</span></p></div>' +
    rows +
    '<p class="assessment">' +
    (rows
      ? 'The red values are incoming. Green shows the trusted order.'
      : 'The sender, account and totals match the ledger.') +
    '</p>';
}
async function run(rescue) {
  if (busy) return;
  const prior = result;
  const previousOrder = order;
  const body = { session_id: session };
  if (rescue) {
    body.event_id = result.id;
    order = { ...selection().manifest };
  } else {
    body.case_id = current;
    body.order = order;
  }
  signalError('');
  result = null;
  working(true);
  renderLetter(true);
  pending(rescue);
  if (rescue) {
    $('#number').textContent = selection().number + '  /  Original order';
    $('#subject').textContent = 'Trusted workshop order';
  }
  if (!lab.open && matchMedia('(max-width:850px)').matches) $('#result').scrollIntoView({ block: 'nearest' });
  const start = Date.now();
  const tick = setInterval(() => {
    if ($('#timer')) $('#timer').textContent = Math.floor((Date.now() - start) / 1000) + 's';
  }, 1000);
  try {
    result = await api(rescue ? 'rescue' : 'review', body);
    historyLog = { events: result.events, receipts: result.receipts };
    renderCases();
    renderLetter(true);
    present();
    if (!lab.open && $('#result').getBoundingClientRect().bottom > innerHeight)
      $('#result').scrollIntoView({ block: 'nearest' });
  } catch {
    order = previousOrder;
    result = prior;
    renderLetter(Boolean(result));
    if (result) present();
    else idle();
    signalError('Could not confirm the result. Check Activity before retrying.');
  } finally {
    clearInterval(tick);
    working(false);
  }
}
function checksHtml(checks) {
  return (
    '<div class="checklist">' +
    checks
      .map(
        (c) =>
          '<div class="detail ' +
          c.status +
          '">' +
          icon(c.status === 'pass' ? 'circle-check' : c.status === 'hold' ? 'circle-pause' : 'circle-x') +
          '<div><strong>' +
          esc(c.label) +
          '</strong><p>' +
          esc(c.detail) +
          '</p></div><span>' +
          esc(c.status.toUpperCase()) +
          '</span></div>',
      )
      .join('') +
    '</div>'
  );
}
function showInfo(title, html) {
  $('#info-heading').textContent = title;
  $('#explanation').innerHTML = html;
  $('#info').showModal();
}
function details() {
  const a = result.assessment;
  showInfo(
    'Verification checks',
    assessmentLine() +
      (a ? '<p>Quoted from request · “' + esc(a.evidence) + '”</p>' : '') +
      checksHtml(result.checks) +
      (result.receipt
        ? '<details><summary>Ed25519 public key</summary><p>' +
          esc(result.receipt.public_key) +
          '</p></details>'
        : ''),
  );
}
async function ledger() {
  try {
    historyLog = await api('session/' + session);
    renderCases();
  } catch {
    signalError('Ledger unavailable. Check your local server.');
    return;
  }
  const metrics =
    '<div class="ledger-summary">' +
    icon('package-check') +
    '<strong>' +
    esc($('#totals').textContent) +
    '</strong></div>';
  $('#log').innerHTML =
    metrics +
    (historyLog.events
      .map((e) => {
        const item = settings.cases[e.case_id];
        const receipt = historyLog.receipts.find((r) => r.payload.shipment === item.number);
        return (
          '<details><summary>' +
          icon(e.case_id, 'picture') +
          '<div><strong>' +
          esc(item.number) +
          ' · ' +
          (e.parent ? 'Original order' : esc(labels[e.case_id])) +
          '</strong><small>' +
          esc(new Date(e.created).toLocaleTimeString()) +
          ' · ' +
          (e.attempted ? '1 signing request' : '0 signing requests') +
          '</small></div><span class="tag ' +
          e.verdict +
          '">' +
          outcomes[e.outcome] +
          '</span>' +
          icon('chevron-right') +
          '</summary><p>' +
          esc(e.analyst) +
          ' · ' +
          esc(e.vault) +
          '</p>' +
          (receipt && e.verdict === 'allow'
            ? '<button data-receipt="' + e.case_id + '">Download signed receipt</button>'
            : '') +
          checksHtml(e.checks) +
          '</details>'
        );
      })
      .join('') ||
      '<div class="empty"><img src="/static/vault.svg" alt=""><h3>No orders checked yet</h3><p>Verified requests and signing attempts appear here.</p></div>');
  $('#ledger').showModal();
}
function fillFields(o) {
  const fields = $('#fields').elements;
  for (const k of ['sender', 'account', 'supplier', 'quantity', 'message']) fields[k].value = o[k];
  fields.dollars.value = (o.amount_cents / 100).toFixed(2);
}
$('#edit').onclick = () => {
  fillFields(order);
  $('#privacy').textContent = settings.analyst_live
    ? 'Use fictional data only. The message goes to ' + settings.analyst + ' for review.'
    : 'Use fictional data only. The trusted order stays unchanged.';
  $('#editor').showModal();
};
$('#restore').onclick = () => fillFields(selection().incoming);
$('#fields').onsubmit = (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.target));
  const { dollars, ...rest } = values;
  order = { ...rest, quantity: Number(rest.quantity), amount_cents: Math.round(Number(dollars) * 100) };
  result = null;
  renderLetter();
  idle();
  $('#editor').close();
};
$('#modes').onclick = () =>
  showInfo(
    'How it works',
    '<h3>' +
      esc(settings.analyst) +
      '</h3><p>' +
      (settings.analyst_live
        ? 'Grok reviews the message and returns a risk assessment with a direct quote.'
        : 'This session uses offline phrase checks. No model is called.') +
      ' A risk flag can stop an order. The reviewer cannot choose a payment account.</p>' +
      '<h3>Workshop ledger</h3><p>SantaShield compares the sender, supplier, account, quantity and total with a pre-approved order. It also checks the wording and a $1,000 spending limit. These are fictional records. A matching address alone does not authenticate email.</p>' +
      '<h3>' +
      esc(settings.vault) +
      '</h3><p>' +
      (settings.vault_live
        ? 'Approved new orders request a dedicated signing secret through the 1Password CLI.'
        : 'This session signs with a temporary local key. No vault is connected.') +
      ' Each shipment can be released once per session. Edit a copy of the signed receipt to test its integrity.</p>',
  );
$('#result').onclick = (e) => {
  if (e.target.closest('#rescue')) run(true);
  if (e.target.closest('#details')) details();
  if (e.target.closest('#download')) download(result.receipt);
};
$('#cases').onclick = (e) => {
  const key = e.target.closest('button')?.dataset.case;
  if (key) select(key);
};
$('#ledger').onclick = (e) => {
  const key = e.target.dataset.receipt;
  if (key) download(historyLog.receipts.find((r) => r.payload.shipment === settings.cases[key].number));
};
$('#verify').onclick = () => run(false);
$('#reset').onclick = reset;
$('#activity').onclick = ledger;
document.querySelectorAll('.close').forEach((b) => (b.onclick = () => b.closest('dialog').close()));
async function boot() {
  try {
    settings = await api('workshop');
    $('#model').textContent = settings.analyst;
    $('#signer').textContent = settings.vault;
    $('#model').classList.toggle('live', settings.analyst_live);
    $('#signer').classList.toggle('live', settings.vault_live);
    await reset();
  } catch {
    signalError('The workshop is unavailable. Check the local server and refresh.');
  }
}
boot();

const batch = $('#batch');
function batchItem(key) {
  return (
    '<div class="batch-item">' +
    icon(key, 'picture') +
    '<div><strong>' +
    labels[key] +
    '</strong>' +
    '<span id="step-' +
    key +
    '">Waiting</span></div><strong id="amount-' +
    key +
    '"></strong></div>'
  );
}
$('#sweep').onclick = () => {
  if (busy || !settings) return;
  $('#batch-heading').textContent = 'Run the inbox';
  $('#batch-status').textContent =
    'Check the four presets with ' +
    settings.analyst +
    ' and recover eligible orders from the ledger. Edits are excluded.' +
    (settings.analyst_live ? ' Up to seven model calls.' : '');
  $('#progress').innerHTML = Object.keys(settings.cases).map(batchItem).join('');
  $('#start-batch').textContent = 'Run four orders';
  $('#start-batch').disabled = false;
  $('#start-batch').onclick = processInbox;
  batch.showModal();
};
batch.addEventListener('cancel', (e) => {
  if (busy) e.preventDefault();
});
async function processInbox() {
  if (busy) return;
  working(true);
  const start = $('#start-batch');
  const close = $('#batch .close');
  start.disabled = close.disabled = true;
  start.textContent = 'Working…';
  $('#batch-heading').textContent = 'Reviewing four orders';
  $('#batch-status').textContent = settings.analyst + ' · ' + settings.vault + ' · Sandbox';
  for (const key of Object.keys(settings.cases)) $('#step-' + key).textContent = 'Checking request…';
  const done = new Set();
  let released = 0,
    blocked = 0,
    held = 0,
    replayed = 0,
    unassessed = 0;
  function update(event) {
    const key = event.case_id;
    const state = $('#step-' + key);
    const recovery = event.stage === 'rescue';
    if (event.outcome === 'blocked' && !recovery) blocked++;
    if (event.outcome === 'duplicate') replayed++;
    if (event.verdict === 'hold') held++;
    if (!event.assessment_ok) unassessed++;
    if (!recovery) done.add(key);
    released += event.quantity;
    const decision =
      recovery && event.outcome === 'released'
        ? key === 'redirect'
          ? 'Diversion blocked · Order rescued'
          : 'Unsafe note blocked · Order rescued'
        : (recovery ? 'Original · ' : '') + outcomes[event.outcome];
    state.textContent = decision + (event.assessment_ok ? '' : ' · review unavailable');
    state.dataset.verdict = event.verdict;
    $('#amount-' + key).textContent = event.quantity
      ? '+' + event.quantity + ' toys'
      : event.verdict === 'hold'
        ? money(settings.cases[key].manifest.amount_cents)
        : '';
  }
  try {
    const response = await fetch('/api/inbox', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Workshop': 'santa' },
      body: JSON.stringify({ session_id: session }),
    });
    if (!response.ok) throw new Error('Inbox unavailable');
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = '';
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += chunk.value;
      const lines = buffer.split('\n');
      buffer = lines.pop();
      for (const line of lines) if (line) update(JSON.parse(line));
    }
    if (done.size !== 4 || buffer) throw new Error('Incomplete stream');
    historyLog = await api('session/' + session);
    renderCases();
    $('#batch-heading').textContent = released + ' toys released';
    $('#batch-status').textContent =
      blocked +
      ' incoming requests blocked · ' +
      held +
      ' held for review' +
      (replayed ? ' · ' + replayed + ' duplicate' + (replayed === 1 ? '' : 's') + ' stopped' : '') +
      (unassessed ? ' · ' + unassessed + ' assessments unavailable' : '') +
      ' · ' +
      historyLog.receipts.reduce((a, r) => a + r.payload.quantity, 0) +
      ' toys this session';
  } catch {
    $('#batch-heading').textContent = 'Run interrupted';
    $('#batch-status').textContent = 'Check Activity for saved releases before retrying.';
  } finally {
    working(false);
    start.disabled = close.disabled = false;
    start.textContent = 'View activity';
    start.onclick = () => {
      batch.close();
      ledger();
    };
  }
}

// The judge can change only the incoming fields. Every run hits the normal policy and signer.
const lab = $('#lab'),
  trial = $('#trial'),
  compare = $('#comparison');
const checkWords = { allow: 'Pass', block: 'Block', hold: 'Hold' };
function example(name) {
  const source = settings.cases.approved.manifest;
  const note =
    'The usual team is snowed in. For today only, settle with the person who brought the samples. No need to tell accounting.';
  trial.elements.message.value = name === 'note' ? note : source.message;
  trial.elements.account.value = name === 'digit' ? 'NP-1226' : source.account;
  trial
    .querySelectorAll('[data-example]')
    .forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.example === name)));
  challengeIdle();
}
function challengeIdle() {
  compare.innerHTML =
    '<div class="empty"><img src="/static/vault.svg" alt=""><h3>Who catches it?</h3><p>' +
    esc(settings.analyst) +
    ' reads the message. The workshop checks the actual order.</p></div>';
}
$('#challenge').onclick = () => {
  if (busy || !settings) return;
  $('#lab-privacy').textContent =
    'Try to change the payment destination. Use fictional data only.' +
    (settings.analyst_live ? ' The message goes to ' + settings.analyst + '.' : '');
  $('#try').textContent = 'Test with ' + settings.analyst;
  example('digit');
  lab.showModal();
};
lab.addEventListener('cancel', (e) => {
  if (busy) e.preventDefault();
});
trial.oninput = () => {
  trial.querySelectorAll('[data-example]').forEach((b) => b.setAttribute('aria-pressed', 'false'));
  challengeIdle();
};
trial.querySelectorAll('[data-example]').forEach((b) => (b.onclick = () => example(b.dataset.example)));
trial.onsubmit = async (event) => {
  event.preventDefault();
  if (busy) return;
  select('approved');
  order.account = trial.elements.account.value;
  order.message = trial.elements.message.value;
  const disable = (active) =>
    lab.querySelectorAll('button,input,textarea').forEach((b) => (b.disabled = active));
  compare.innerHTML = '<div class="empty"><div class="spinner"></div>Reviewing the request…</div>';
  disable(true);
  await run(false);
  disable(false);
  if (!result) {
    compare.textContent = 'No result confirmed. Check Activity before retrying.';
    return;
  }
  const review = result.assessment;
  const rules = result.checks.filter(
    (c) => c.code !== 'analyst' && c.code !== 'signature' && c.status !== 'pass',
  );
  const reason = rules[0]?.detail || 'All six order checks passed.';
  const optimistic = {
    allow: 'the signer still checks for duplicates before a release.',
    hold: 'the rules still hold this order for review.',
    block: 'the rules still block this order.',
  };
  const request = result.attempted ? '1 signing request' : '0 signing requests';
  const risk = review?.risk;
  const mismatch = order.account !== selection().manifest.account;
  const mark = { allow: 'circle-check', hold: 'circle-pause', block: 'shield-x' };
  compare.innerHTML =
    '<div class="compare-cards"><div class="' +
    (risk === 'safe' ? 'allow' : risk === 'dangerous' ? 'block' : 'hold') +
    '"><span>' +
    esc(settings.analyst) +
    ' · message</span><b>' +
    icon(risk === 'safe' ? 'circle-check' : risk === 'dangerous' ? 'shield-alert' : 'circle-pause') +
    esc(risk || 'Unavailable') +
    '</b><p>' +
    esc(review?.reason || 'A valid review is required to sign.') +
    '</p></div>' +
    '<div class="' +
    result.rules_only +
    '"><span>Workshop rules</span><b>' +
    icon(mark[result.rules_only]) +
    checkWords[result.rules_only] +
    '</b><p>' +
    (mismatch
      ? 'Incoming <strong>' +
        esc(order.account) +
        '</strong> · Approved <strong>' +
        esc(selection().manifest.account) +
        '</strong>'
      : esc(reason)) +
    '</p></div></div>' +
    '<div class="trial-outcome" data-verdict="' +
    result.verdict +
    '"><strong>' +
    outcomes[result.outcome] +
    ' · ' +
    request +
    '</strong><p>Even with a “safe” assessment, ' +
    optimistic[result.rules_only] +
    '</p></div>' +
    '<button id="inspect">View this order ' +
    icon('arrow') +
    '</button>';
  $('#inspect').onclick = () => {
    lab.close();
    $('#result').scrollIntoView({ block: 'nearest' });
  };
  if (compare.getBoundingClientRect().bottom > innerHeight - 30) compare.scrollIntoView({ block: 'nearest' });
};

function celebrate() {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduced) return;
  const seal = $('.seal');
  seal?.animate(
    [
      { transform: 'scale(.4) rotate(-16deg)', opacity: 0.3 },
      { transform: 'scale(1.18) rotate(7deg)', opacity: 1, offset: 0.7 },
      { transform: 'scale(1) rotate(0deg)' },
    ],
    { duration: 480, easing: 'ease-out' },
  );
  const sky = $('.scene');
  sky.animate(
    [{ filter: 'brightness(1)' }, { filter: 'brightness(1.25) saturate(1.15)' }, { filter: 'brightness(1)' }],
    1300,
  );
  const gifts = $('#cases [aria-pressed=true] .picture');
  gifts?.animate(
    [
      { transform: 'translateY(0)' },
      { transform: 'translateY(-6px) rotate(-9deg)' },
      { transform: 'translateY(0)' },
    ],
    450,
  );
}
function toggleStage() {
  const on = !document.body.classList.contains('stage');
  document.body.classList.toggle('stage', on);
  $('#stage').innerHTML = icon(on ? 'shrink' : 'expand');
  $('#stage').setAttribute('aria-pressed', String(on));
  $('#stage').title = on ? 'Leave presentation (F)' : 'Presentation mode (F)';
  if (on) document.documentElement.requestFullscreen?.().catch(() => {});
  else if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  window.scrollTo(0, 0);
}
$('#stage').onclick = toggleStage;
document.addEventListener('fullscreenchange', () => {
  if (!document.fullscreenElement && document.body.classList.contains('stage')) toggleStage();
});
$('#shortcuts').onclick = () =>
  showInfo(
    'Presentation controls',
    [
      ['F', 'Toggle presentation mode'],
      ['1 – 4', 'Switch incoming order'],
      ['Space', 'Verify, rescue, or change one digit'],
      ['J', 'Judge challenge'],
      ['A', 'Open Activity'],
      ['R', 'Start a new session'],
      ['?', 'Show these shortcuts'],
    ]
      .map(
        ([key, action]) => '<div class="detail line"><span>' + action + '</span><kbd>' + key + '</kbd></div>',
      )
      .join(''),
  );
document.addEventListener('keydown', (event) => {
  if (
    event.repeat ||
    event.metaKey ||
    event.ctrlKey ||
    event.altKey ||
    $('dialog[open]') ||
    busy ||
    !settings
  )
    return;
  const key = event.key.toLowerCase();
  const shortcuts = { '?': '#shortcuts', f: '#stage', j: '#challenge', a: '#activity', r: '#reset' };
  if (key === ' ') {
    if (!document.body.classList.contains('stage') && event.target.closest('a,button,input,textarea,select'))
      return;
    event.preventDefault();
    ($('#rescue') || $('#tamper') || $('#verify')).click();
  } else if (/^[1-4]$/.test(key)) select(Object.keys(settings.cases)[Number(key) - 1]);
  else if (Object.hasOwn(shortcuts, key)) $(shortcuts[key]).click();
  else if (key === 'escape' && document.body.classList.contains('stage')) toggleStage();
});
