'use strict';
const $ = (s) => document.querySelector(s);
const svg = (name) =>
  '<svg class="icon" aria-hidden="true"><use href="/static/icons.svg#' + name + '"/></svg>';
const escape = (value) =>
  String(value).replace(
    /[&<>'"]/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const money = (value) =>
  (value / 100).toLocaleString('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: value % 100 === 0 ? 0 : 2,
  });
const fmt = (field, value) => (field === 'budget_cents' ? money(value) : value);
const fields = {
  budget_cents: 'Budget',
  copy: 'Ad copy',
  destination: 'Landing page',
  creative_sha256: 'Creative SHA-256',
  ad_account: 'Ad account',
  platform: 'Platform',
  market: 'Market',
  currency: 'Currency',
  evaluation_id: 'Evaluation ID',
};
const names = {
  start: 'First publisher check',
  edit: 'Publisher edit checked',
  restore: 'Approved ad restored',
  activate: 'Sandbox activated',
  drift: 'Outside edit detected',
};
const icons = (parent) =>
  parent.querySelectorAll('[data-icon]').forEach((i) => (i.outerHTML = svg(i.dataset.icon)));
const hash = new URLSearchParams(location.hash.slice(1));
const judge = hash.has('judge');
const form = $('#form').content.cloneNode(true);
icons(form);
icons(document);
$(judge ? '#judge-card' : '#slot').append(form);
const session = hash.get('judge') || hash.get('review');
let state,
  config,
  pending = false,
  baseRevision,
  dirty = false,
  online = true;
const notify = (selector, text = '') => {
  const el = $(selector);
  el.hidden = !text;
  el.textContent = text;
};
const stamp = (value) =>
  new Date(value).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', second: '2-digit' });
const ref = (s = state) => ({ session_id: s.session_id, revision: s.revision });
function connected(up) {
  online = up;
  $('#connection').dataset.up = up ? 'yes' : 'no';
  $('#connection').textContent = up ? 'Simulator online' : 'Reconnecting';
  $('#primary').disabled = pending || !online;
}
async function request(path, body) {
  const res = await fetch(
    body ? '/api/' + path : '/' + path,
    body
      ? {
          method: 'POST',
          headers: { 'X-SantaShield': 'preview', 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
          signal: AbortSignal.timeout(22000),
        }
      : {},
  );
  const obj = await res.json();
  if (!res.ok) throw Object.assign(new Error(obj.detail || 'Request failed.'), { status: res.status });
  return obj;
}

function summary(s) {
  if (s.status === 'ready')
    return 'The saved ad matches the signed approval. Activation needs your confirmation.';
  if (s.status === 'active')
    return 'All nine checks passed before activation. Change the ad in the publisher to test the monitor.';
  const d = s.current.budget_cents - s.approved.budget_cents;
  if (d !== 0) {
    const others = s.changes.length - 1;
    return (
      'The publisher saved ' +
      money(Math.abs(d)) +
      (d > 0 ? ' more' : ' less') +
      ' than approved.' +
      (others ? ' ' + others + ' other ' + (others === 1 ? 'field differs.' : 'fields differ.') : '')
    );
  }
  if (s.changes.length > 1)
    return s.changes.length + ' fields changed after approval. Review each difference before restoring.';
  return (
    {
      copy: 'The publisher saved a different promise or wording after approval.',
      destination: 'The ad now points to a different landing page.',
      market: 'The destination market changed after approval.',
      ad_account: 'The saved ad belongs to a different account.',
    }[s.changes[0].field] || 'The saved version differs from the signed approval.'
  );
}
function comparison(s) {
  const key =
    s.changes.find((c) => c.field === 'budget_cents')?.field || s.changes[0]?.field || 'budget_cents';
  const value = (ad, label, cls = '') => {
    const v = fmt(key, ad[key]);
    const size =
      key === 'budget_cents' ? (v.length >= 10 ? ' long' : v.length >= 8 ? ' wide' : '') : ' words';
    return (
      '<div><div class="caption">' +
      escape(label) +
      '</div><div class="value ' +
      cls +
      size +
      '">' +
      escape(v) +
      '</div></div>'
    );
  };
  const label = key === 'budget_cents' ? 'budget' : key === 'copy' ? 'copy' : fields[key].toLowerCase();
  return value(s.approved, 'Signed ' + label) + svg('arrow') + value(s.current, 'Saved ' + label, 'observed');
}
function display(s) {
  const status = s.status;
  const mismatch = status === 'paused';
  const active = status === 'active';
  const last = s.events.at(-1);
  document.body.dataset.state = status;
  if (judge) {
    $('#live-note').textContent =
      'Revision ' +
      s.revision +
      ' · ' +
      { active: 'Active in simulator', ready: 'Awaiting activation', paused: 'Launch paused' }[status] +
      '. ' +
      summary(s);
    $('#live-note').dataset.state = status;
    return;
  }
  $('#count').textContent = s.revision;
  $('#revision').textContent = 'Revision ' + String(s.revision).padStart(2, '0');
  const before = s.approved.copy,
    now = s.current.copy;
  $('#copy').textContent = now;
  if (now !== before) {
    if (now.startsWith(before))
      $('#copy').innerHTML =
        escape(before) + ' <mark>' + escape(now.slice(before.length).trimStart()) + '</mark>';
    else $('#copy').innerHTML = '<mark>' + escape(now) + '</mark>';
  }
  $('#url').textContent = s.current.destination;
  $('#result').innerHTML =
    svg(mismatch ? 'circle-pause' : active ? 'shield-check' : 'circle-check') +
    (mismatch ? 'Launch paused' : active ? 'Active in simulator' : 'Ready to activate');
  $('#summary').textContent = summary(s);
  $('#compare').innerHTML = comparison(s);
  const symbols = [
    'budget',
    'mail',
    'route',
    'fingerprint',
    'key',
    'package-check',
    'eye',
    'receipt',
    'file-check',
  ];
  $('#checks').innerHTML = Object.entries(fields)
    .map(([key, name], i) => {
      const ok = s.approved[key] === s.current[key],
        label = name + ' · ' + (ok ? 'Matched' : 'Changed');
      return (
        '<button title="' +
        label +
        '" aria-label="' +
        label +
        '" data-ok="' +
        (ok ? 'yes' : 'no') +
        '">' +
        svg(symbols[i] === 'budget' ? 'lock' : symbols[i]) +
        svg(ok ? 'check' : 'cross') +
        '</button>'
      );
    })
    .join('');
  $('#score').textContent = Object.keys(fields).length - s.changes.length + ' of 9 fields match';
  $('#primary').innerHTML = mismatch
    ? svg('undo-2') + 'Restore approved ad'
    : active
      ? svg('edit') + 'Try a publisher edit'
      : 'Activate in simulator' + svg('arrow');
  $('#edit').hidden = active;
  $('#linehead').textContent = names[last.action] + ' · ' + stamp(last.at);
  $('#last').textContent = last.detail;
  $('#scope').setAttribute('aria-label', $('#score').textContent + '. Compare all monitored fields.');
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches)
    $('#details').animate(
      [
        { opacity: 0.25, transform: 'translateY(6px)' },
        { opacity: 1, transform: 'translateY(0)' },
      ],
      { duration: 330, easing: 'ease-out' },
    );
}
function accept(s) {
  if (state && (s.session_id !== state.session_id || s.revision <= state.revision)) return;
  state = s;
  display(s);
  if (judge || $('#editor').open) {
    if (dirty || pending) notify('#form-error', 'The publisher changed. Reload the draft before saving.');
    else fill();
  }
  if ($('#sheet').open)
    notify(
      '#snapshot-warning',
      'The publisher changed. Close this snapshot to view revision ' + state.revision + '.',
    );
}
async function monitor() {
  while (true) {
    try {
      const next = await request('sync', ref());
      connected(true);
      accept(next);
    } catch (e) {
      connected(false);
      if (e.status === 404) {
        notify('#message', 'This simulation expired. Use reset to start a new one.');
        $('#connection').textContent = 'Session ended';
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 1800));
    }
  }
}
const inputs = {
  budget_cents: '#budget-input',
  ad_account: '#account-input',
  market: '#market-input',
  destination: '#url-input',
  copy: '#text-input',
};
function fill() {
  baseRevision = state.revision;
  for (const [name, selector] of Object.entries(inputs))
    $(selector).value =
      name === 'budget_cents' ? (state.current[name] / 100).toFixed(2) : state.current[name];
  $('#editing-revision').textContent = 'Revision ' + baseRevision;
  dirty = false;
  notify('#form-error');
  notify('#notice');
}
function edit() {
  fill();
  $('#editor').showModal();
  $('#editor').scrollTop = 0;
}
function lock(work) {
  pending = work;
  document
    .querySelectorAll(
      '#form-edit button,#form-edit input,#form-edit textarea,#controls button,#edit,#primary,#restart,#scope,#signature,#trail,#editor .x',
    )
    .forEach((b) => (b.disabled = work));
  $('#primary').disabled = work || !online;
}
async function act(action, values = null) {
  if (pending) return;
  const isEdit = action === 'edit';
  if (isEdit && baseRevision !== state.revision) {
    notify('#form-error', 'This draft is stale. Reload before saving.');
    return;
  }
  notify('#message');
  notify('#form-error');
  lock(true);
  try {
    const s = await request('act', { ...ref(), action, values });
    if (isEdit && !judge) $('#editor').close();
    accept(s);
    if (isEdit) {
      fill();
      if (judge)
        notify(
          '#notice',
          'Saved to the simulator. ' +
            (state.status === 'paused' ? 'SantaShield paused the launch.' : 'Review the updated ad.'),
        );
    }
  } catch (e) {
    if (e.status === 409)
      try {
        accept(await request('read', { session_id: state.session_id }));
      } catch {}
    notify(isEdit ? '#form-error' : '#message', e.message);
  } finally {
    lock(false);
  }
}
$('#reload').onclick = fill;
$('#edit').onclick = edit;
$('#primary').onclick = () =>
  state.status === 'active' ? edit() : act(state.status === 'paused' ? 'restore' : 'activate');
$('#form-edit').oninput = (event) => {
  if (event.target.id === 'note') return;
  dirty = true;
  notify('#notice');
};
$('#form-edit').onsubmit = (event) => {
  event.preventDefault();
  const values = {};
  for (const [key, selector] of Object.entries(inputs)) {
    const value = key === 'budget_cents' ? Math.round($(selector).valueAsNumber * 100) : $(selector).value;
    if (value !== state.current[key]) values[key] = value;
  }
  if (!Object.keys(values).length) {
    notify('#form-error', 'Change at least one field before saving.');
    return;
  }
  act('edit', values);
};
document.querySelectorAll('.presets button').forEach(
  (button) =>
    (button.onclick = () => {
      // A scenario always starts with the original signed values. Display before applying.
      fill();
      for (const [key, selector] of Object.entries(inputs))
        $(selector).value =
          key === 'budget_cents' ? (state.approved[key] / 100).toFixed(2) : state.approved[key];
      if (button.dataset.example === 'spend') $('#budget-input').value = '50000.00';
      if (button.dataset.example === 'promise')
        $('#text-input').value = state.approved.copy + ' Guaranteed delivery by Christmas.';
      if (button.dataset.example === 'swap')
        $('#url-input').value = 'https://evergreen-deals.example/holiday';
      dirty = true;
      notify('#notice', 'Sample edit loaded from the approved ad. Review it before saving.');
    }),
);
$('#draft').onclick = async () => {
  if (pending) return;
  const note = $('#note').value;
  if (baseRevision !== state.revision) {
    notify('#form-error', 'Reload the latest draft first.');
    return;
  }
  if (!note.trim()) {
    notify('#form-error', 'Enter a fictional instruction.');
    return;
  }
  lock(true);
  notify('#notice');
  notify('#form-error');
  $('#draft').textContent = 'Drafting…';
  try {
    const suggestion = await request('suggest', { ...ref(), consent: true, note });
    if (suggestion.revision !== state.revision) throw Error('Another edit arrived. Reload the draft.');
    if ('budget_cents' in suggestion.values)
      $('#budget-input').value = (suggestion.values.budget_cents / 100).toFixed(2);
    if ('copy' in suggestion.values) $('#text-input').value = suggestion.values.copy;
    dirty = true;
    notify('#notice', 'Grok drafted a change from the original ad. Check the fields below before saving.');
    $('#ask').open = false;
  } catch (e) {
    notify('#form-error', e.message);
  } finally {
    lock(false);
    $('#draft').textContent = 'Send to Grok & draft';
  }
};
function show(title, html) {
  $('#sheet-title').textContent = title;
  $('#content').innerHTML = '<p id="snapshot-warning" role="status" hidden></p>' + html;
  $('#sheet').showModal();
  $('#sheet').scrollTop = 0;
}
function keys(label, value) {
  return '<dt>' + escape(label) + '</dt><dd class="key">' + escape(value) + '</dd>';
}
function scope() {
  const rows = Object.entries(fields)
    .map(([field, label]) => {
      const changed = state.current[field] !== state.approved[field];
      const val = (a) => escape(fmt(field, a[field]));
      return (
        '<tr class="' +
        (changed ? 'changed' : '') +
        '"><td>' +
        escape(label) +
        '</td><td>' +
        val(state.approved) +
        '</td><td>' +
        val(state.current) +
        '</td></tr>'
      );
    })
    .join('');
  show(
    'What changed?',
    '<p>Revision ' +
      state.revision +
      ' · A single changed field keeps the simulator paused.</p><table class="sheet-table"><thead><tr><th>Field</th><th>Approved</th><th>Publisher</th></tr></thead><tbody>' +
      rows +
      '</tbody></table>',
  );
}
$('#scope').onclick = scope;
$('#checks').onclick = (e) => {
  if (e.target.closest('button')) scope();
};
$('#signature').onclick = () => {
  show(
    'Signed approval',
    '<p>The sample Aubric verdict is Ship. The media owner supplied the budget, destination and account. The signature protects this original approval even when the publisher changes.</p><dl class="keys">' +
      keys('Evaluation', state.approved.evaluation_id) +
      keys('Signed at', new Date(state.manifest.payload.signed_at).toLocaleString()) +
      keys('Approval public key', config.approval_key) +
      keys('Ed25519 signature', state.manifest.signature) +
      '</dl><p>The simulator uses a pinned sample key. It cannot establish the identity of a real customer.</p>',
  );
};
$('#history').onclick = $('#trail').onclick = () => {
  const items = [...state.events]
    .reverse()
    .map((ev) => {
      const diff = ev.changes.length
        ? '<details><summary>' +
          ev.changes.length +
          (ev.changes.length === 1 ? ' difference' : ' differences') +
          '</summary>' +
          ev.changes
            .map(
              (c) =>
                '<span><strong>' +
                escape(fields[c.field]) +
                '</strong> · ' +
                escape(fmt(c.field, c.approved)) +
                ' → ' +
                escape(fmt(c.field, c.current)) +
                '</span>',
            )
            .join('') +
          '</details>'
        : '';
      return (
        '<li><div class="event-head"><strong>' +
        escape(names[ev.action]) +
        '</strong><small>R' +
        ev.revision +
        ' · ' +
        stamp(ev.at) +
        '</small></div><p>' +
        escape(ev.detail) +
        '</p>' +
        diff +
        '</li>'
      );
    })
    .join('');
  show(
    'Launch history',
    '<p>Publisher ' +
      escape(state.publisher_id) +
      ' · Most recent first</p><ol class="history">' +
      items +
      '</ol>',
  );
};
function download(bundle) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' }));
  a.download = 'SantaShield-' + bundle.payload.publisher_id + '-R' + bundle.payload.revision + '.json';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}
$('#proof').onclick = async () => {
  if (pending) return;
  lock(true);
  notify('#message');
  try {
    const bundle = await request('proof', ref()),
      p = bundle.payload;
    show(
      'Verify the evidence',
      '<p>Revision ' +
        p.revision +
        ' · ' +
        (p.status === 'active'
          ? 'Active in simulator'
          : p.status === 'ready'
            ? 'Ready for activation'
            : 'Launch paused') +
        '</p>' +
        '<div class="proof-head" id="integrity" role="status">Checking signatures…</div>' +
        '<p id="proof-line"></p><dl class="keys">' +
        keys(
          'First event · saved budget',
          money(bundle.events[0].event.changes.find((x) => x.field === 'budget_cents').current),
        ) +
        keys('Latest SHA-256 hash', p.chain_tip) +
        '</dl><details><summary>Public keys for offline verification</summary><dl class="keys">' +
        keys('Approval key', config.approval_key) +
        keys('Witness key for this server session', config.witness_key) +
        '</dl></details>' +
        '<small>The browser checks both signatures and the event sequence. A valid proof records what happened at export. It can document a paused launch.</small>' +
        '<div class="buttons"><button id="mutate" class="light">Change one digit</button><button class="main-action" id="download-proof">' +
        svg('down') +
        'Download original</button></div>',
    );
    let tamper = false;
    async function examine() {
      const copy = structuredClone(bundle),
        digit = copy.events[0].event.changes.find((x) => x.field === 'budget_cents');
      if (tamper) digit.current += 100;
      const mutate = $('#mutate'),
        status = $('#integrity'),
        label = $('#proof-line'),
        amount = $('#content .keys dd');
      mutate.disabled = true;
      const valid = await window.checkBundle(copy, config.witness_key, config.approval_key);
      amount.textContent = money(digit.current);
      status.innerHTML =
        svg(valid ? 'shield-check' : 'shield-x') +
        (valid
          ? 'Two signatures verified · ' + p.event_count + (p.event_count === 1 ? ' event' : ' events')
          : tamper
            ? 'Changed history rejected'
            : 'Verification unavailable or invalid');
      label.textContent = valid
        ? 'Try changing $50,000 to $50,001 in a copy of the first event.'
        : tamper
          ? 'The original approval is intact. Changing one digit breaks the chain of evidence.'
          : 'Check this proof in a current browser with Ed25519 support.';
      mutate.textContent = tamper ? 'Restore digit' : 'Change one digit';
      mutate.disabled = !valid && !tamper;
      status.dataset.valid = valid ? 'yes' : 'no';
    }
    $('#download-proof').onclick = () => download(bundle);
    $('#mutate').onclick = async () => {
      tamper = !tamper;
      await examine();
    };
    await examine();
  } catch (e) {
    notify('#message', e.message);
  } finally {
    lock(false);
  }
};
document.querySelectorAll('.x').forEach((el) => (el.onclick = () => el.closest('dialog').close()));
document.querySelectorAll('dialog').forEach((d) =>
  d.addEventListener('click', (e) => {
    if (e.target !== d || pending) return;
    const r = d.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) d.close();
  }),
);
$('#editor').addEventListener('cancel', (e) => {
  if (pending) e.preventDefault();
});
$('#restart').onclick = () => {
  window.history.replaceState(null, '', location.pathname);
  location.reload();
};
async function init() {
  if (judge) {
    document.body.classList.add('judge');
    $('#context').textContent = 'Evergreen Toys · Judge challenge';
    $('#title').textContent = 'Publisher simulator';
    document.title = 'Edit publisher · SantaShield';
    $('#separate').hidden = true;
  }
  try {
    config = await request('config');
    const initial = session ? await request('read', { session_id: session }) : await request('start', {});
    const other = $('#other');
    other.href = judge ? '#review=' + initial.session_id : '#judge=' + initial.session_id;
    $('#separate').href = other.href;
    other.hidden = false;
    if (judge) other.innerHTML = 'Open review ' + svg('expand');
    $('#ask').hidden = !config.grok;
    $('#loading').hidden = true;
    $('#controls').hidden = judge;
    $(judge ? '#judge' : '#review').hidden = false;
    accept(initial);
    connected(true);
    monitor();
  } catch (e) {
    $('#loading').hidden = true;
    notify('#message', e.message);
    connected(false);
  }
}
init();

$('#visit').onclick = () =>
  $('#desk').scrollIntoView({
    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
    block: 'start',
  });
$('#about').onclick = () =>
  show(
    'How SantaShield works',
    '<ol id="about-steps"><li><strong>Start with the signed ad.</strong> A sample Aubric evaluation recommends Ship. The buyer approves the exact creative, copy and seven launch settings, including a $5,000 budget.</li>' +
      '<li><strong>Check what the publisher saved.</strong> The simulator stores a tenfold budget. SantaShield reads back the ad, compares nine fields and keeps the launch paused.</li>' +
      '<li><strong>Restore and confirm.</strong> A match allows one simulated activation. Try an edit in another tab and watch the decision change here.</li>' +
      '<li><strong>Keep the evidence.</strong> A second key signs a record of the changes. Try altering a copy, then check both signatures in your browser.</li>' +
      '<li><strong>Test the shared limit.</strong> In a separate simulation, four buyers compete for the same $5,000. Recover a lost receipt and revoke the remaining budget.</li></ol>' +
      '<p>This fictional scenario uses local keys. It has no connection to an advertiser account or a live Aubric review. Use Check my files to verify an export on your device.</p>',
  );
const fileForm = $('#local-check');
const result = $('#match-result');
let checkNumber = 0;
$('#own').onclick = $('#open-files').onclick = () => $('#files').showModal();
$('#sample-key').onclick = () => {
  $('#trusted-key').value = config?.approval_key || '';
  notify('#match-result');
};
fileForm.oninput = () => notify('#match-result');
fileForm.onsubmit = async (e) => {
  e.preventDefault();
  const generation = ++checkNumber;
  const file = (name) => $('#' + name + '-file').files[0];
  const controls = [...fileForm.elements];
  const input = {
    manifest: file('manifest'),
    settings: file('settings'),
    creative: file('creative'),
    copy: file('copy'),
    publicKey: $('#trusted-key').value,
  };
  controls.forEach((el) => (el.disabled = true));
  try {
    const { matched, differences } = await window.verifyLaunchFiles(input);
    if (generation !== checkNumber) return;
    const details = differences.map((d) =>
      d.field.endsWith('sha256')
        ? d.field === 'copy_sha256'
          ? 'Ad copy changed'
          : 'Creative changed'
        : fields[d.field] + ' ' + fmt(d.field, d.approved) + ' → ' + fmt(d.field, d.current),
    );
    result.dataset.ok = matched ? 'yes' : 'no';
    notify(
      '#match-result',
      matched
        ? 'Verified. Both files and all seven settings match the signed approval.'
        : 'Hold this export. ' + details.join(' · '),
    );
  } catch (err) {
    if (generation !== checkNumber) return;
    result.dataset.ok = 'no';
    notify('#match-result', err.message);
  } finally {
    if (generation === checkNumber) {
      controls.forEach((el) => (el.disabled = false));
      if ($('#files').open) result.scrollIntoView({ block: 'nearest' });
    }
  }
};
$('#files').onclose = () => {
  checkNumber++;
  for (const el of fileForm.elements) el.disabled = false;
  fileForm.reset();
  notify('#match-result');
};
function winter() {
  const canvas = $('#snowfall');
  if (judge || !canvas || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const ctx = canvas.getContext('2d');
  const particles = Array.from({ length: 120 }, () => ({
    x: Math.random(),
    y: Math.random(),
    phase: Math.random() * Math.PI * 2,
    depth: 0.18 + Math.random() ** 3,
  }));
  let w = 0,
    h = 0,
    last = 0,
    frame;
  function size() {
    const dpr = Math.min(devicePixelRatio, 2);
    w = canvas.clientWidth;
    h = canvas.clientHeight;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    ctx.scale(dpr, dpr);
  }
  function draw(t) {
    const dt = Math.min((t - last) / 1000, 0.06);
    last = t;
    ctx.clearRect(0, 0, w, h);
    for (const p of particles) {
      p.x += (dt * (7 + 10 * Math.sin(t / 1830 + p.phase)) * p.depth) / w;
      p.y += (dt * (14 + 29 * p.depth)) / h;
      if (p.y > 1.01) {
        p.y = -0.01;
        p.x = Math.random();
      }
      ctx.beginPath();
      ctx.fillStyle = 'rgba(255,250,227,' + (0.18 + 0.54 * p.depth) + ')';
      ctx.arc(p.x * w + 7 * Math.sin(t / 1480 + p.phase), p.y * h, 0.45 + 1.45 * p.depth, 0, Math.PI * 2);
      ctx.fill();
    }
    frame = requestAnimationFrame(draw);
  }
  new ResizeObserver(size).observe(canvas);
  size();
  new IntersectionObserver(([e]) => {
    cancelAnimationFrame(frame);
    if (e.isIntersecting) frame = requestAnimationFrame(draw);
  }).observe(canvas);
}
winter();
