'use strict';
const $ = (x) => document.querySelector(x);
const icon = (x) => '<svg aria-hidden="true" class="icon"><use href="/static/icons.svg#' + x + '"/></svg>';
const esc = (x) =>
  String(x).replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const money = (cents) =>
  (cents / 100).toLocaleString('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: cents % 100 ? 2 : 0,
  });
const hex = async (data) =>
  Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data)), (n) =>
    n.toString(16).padStart(2, '0'),
  ).join('');
const creative = $('#creative'),
  verdict = $('#verdict'),
  editor = $('#editing'),
  form = $('#draft');
let config,
  base,
  hash,
  approvedImage,
  customImage,
  receipt,
  busy = false;
let originalCopy = false,
  imageReady = false;
const textFields = ['destination', 'ad_account', 'market', 'platform'];
const proposalFields = { budget: 'budget_cents', creative: 'creative_sha256' };
const extra = ' Guaranteed delivery by Christmas.';
function alertMessage(message = '') {
  $('#alert').hidden = !message;
  $('#alert').textContent = message;
  if (message) $('#alert').scrollIntoView({ block: 'nearest' });
}
async function request(path = '', body) {
  const response = await fetch(
    '/api/campaign' + path,
    body
      ? {
          method: 'POST',
          body: JSON.stringify(body),
          headers: { 'Content-Type': 'application/json', 'X-Workshop': 'santa' },
        }
      : {},
  );
  const res = await response.json();
  if (!response.ok)
    throw new Error(
      typeof res.detail === 'string' ? res.detail : 'Check the HTTPS destination, budget and draft fields.',
    );
  return res;
}
function setBusy(status, label = 'Checking…') {
  busy = status;
  $('#check').innerHTML = status ? esc(label) : icon('scan-eye') + 'Check against approval' + icon('arrow');
  document
    .querySelectorAll('#draft input,#draft textarea,#draft button,#presets button,#file,#verdict button')
    .forEach((el) => (el.disabled = status));
  $('#use-grok').disabled = status || !config.grok;
  $('#file').disabled = status || editor.hidden;
  $('#check').disabled = status || !imageReady;
}
function preview() {
  const value = originalCopy ? config.copy : $('#adcopy').value;
  const caption = $('#caption');
  if (value.startsWith(config.copy) && value !== config.copy) {
    const suffix = value.slice(config.copy.length);
    caption.innerHTML =
      esc(config.copy) + (suffix.startsWith(' ') ? ' ' : '') + '<mark>' + esc(suffix.trimStart()) + '</mark>';
  } else caption.textContent = value;
  $('#scope').textContent = $('#platform').value + ' · ' + $('#market').value;
  $('#ad-link').textContent = $('#destination').value;
  $('#hash').textContent = imageReady ? 'SHA-256 · ' + hash.slice(0, 12) + '…' : 'Choose a valid image';
  $('#hash').title = hash;
}
function highlight(name) {
  document
    .querySelectorAll('[data-preset]')
    .forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.preset === name)));
}
function resetImage() {
  if (customImage) URL.revokeObjectURL(customImage);
  customImage = null;
  $('#file').value = '';
  $('#filename').textContent = 'creative.png';
  creative.hidden = false;
  $('#unavailable').hidden = true;
  creative.src = approvedImage;
  imageReady = true;
  $('#frame').classList.toggle('sample', config.source === 'Sample evaluation');
  hash = base.creative_sha256;
}
function preset(name) {
  if (busy || !approvedImage) return;
  receipt = null;
  alertMessage('');
  highlight(name);
  for (const key of textFields) $('#' + key).value = base[key];
  $('#budget').value = ((base.budget_cents * (name === 'spend' ? 10 : 1)) / 100).toFixed(2);
  $('#adcopy').value = config.copy + (name === 'claim' ? extra : '');
  originalCopy = name !== 'claim';
  if (name === 'url') $('#destination').value = 'https://evergreen-deals.example/holiday';
  $('#note').value = '';
  $('#use-grok').checked = false;
  $('#instructions').open = false;
  resetImage();
  preview();
  setBusy(false);
}
function readDraft() {
  // Textareas normalize CRLF. Preserve the operator's original bytes until edited.
  const draft = {
    creative_sha256: hash,
    copy: originalCopy ? config.copy : $('#adcopy').value,
    currency: 'USD',
    budget_cents: Math.round(Number($('#budget').value) * 100),
    note: $('#note').value,
  };
  for (const key of textFields) draft[key] = $('#' + key).value;
  return draft;
}
function reviewText(code, draft) {
  const key = proposalFields[code] || code;
  if (code === 'copy' && draft.copy === config.copy + extra)
    return '“Guaranteed delivery by Christmas” was added after review. Remove the claim or get a new evaluation.';
  if (code === 'copy')
    return 'The draft copy differs from the reviewed text. Restore the approved copy or submit the new version for evaluation.';
  if (code === 'creative')
    return 'The selected file differs from the approved creative, even if its filename is unchanged.';
  if (code === 'clearance') return 'The evaluation must recommend Ship before this draft can be signed.';
  if (code === 'analyst') return 'The launch note needs review. A note cannot override the approval record.';
  const fmt = (value) => esc(key === 'budget_cents' ? money(value) : value);
  return (
    'Approved <strong>' + fmt(base[key]) + '</strong> · Proposed <strong>' + fmt(draft[key]) + '</strong>'
  );
}
function showEditor() {
  verdict.hidden = true;
  editor.hidden = false;
  $('#file').disabled = false;
  $('.swap').hidden = false;
  alertMessage();
}
function groupList(checks) {
  const groups = [
    ['Aubric verdict', 'clearance'],
    ['Creative & copy', 'creative', 'copy'],
    ['Platform, market & account', 'platform', 'market', 'ad_account'],
    ['Landing page', 'destination'],
    ['Budget', 'budget', 'currency'],
    ['Launch note', 'analyst'],
  ];
  return (
    '<ul class="checks">' +
    groups
      .map(([label, ...codes]) => {
        const subset = checks.filter((c) => codes.includes(c.code));
        const status = subset.some((c) => c.status === 'block')
          ? 'block'
          : subset.some((c) => c.status === 'hold')
            ? 'hold'
            : 'pass';
        const text =
          status === 'block'
            ? 'Blocked'
            : status === 'hold'
              ? 'Review'
              : codes.includes('analyst') && !$('#note').value
                ? 'None'
                : 'Matched';
        return (
          '<li class="' +
          status +
          '">' +
          icon(status === 'pass' ? 'circle-check' : status === 'hold' ? 'circle-pause' : 'circle-x') +
          esc(label) +
          '<span>' +
          text +
          '</span></li>'
        );
      })
      .join('') +
    '</ul>'
  );
}
function present(result, draft) {
  const state = receipt ? 'signed' : result.verdict;
  const denied = state === 'hold' || state === 'block';
  const reviewed = result.checks.filter((c) => c.status !== 'pass');
  const title = {
    hold: 'Fresh review required',
    block: 'Launch blocked',
    allow: 'Ready to sign',
    signed: 'Launch record signed',
  }[state];
  const subtitle = {
    hold: 'The approval doesn’t cover this version.',
    block: 'This draft is outside the approved scope.',
    allow: 'The draft matches the recorded approval.',
    signed: 'The signed record binds the exact creative, copy and launch settings.',
  }[state];
  const proof = denied
    ? ''
    : '<div class="terms"><strong>' +
      (receipt ? 'SantaShield signature verified' : 'Confirm this launch scope') +
      '</strong>' +
      '<p>' +
      money(base.budget_cents) +
      ' · ' +
      esc(base.ad_account) +
      ' · ' +
      esc(base.platform) +
      ' / ' +
      esc(base.market) +
      '</p>' +
      '<small>' +
      esc(base.evaluation_id) +
      ' · ' +
      esc(config.source) +
      '</small></div>';
  const reasons = reviewed
    .map((c) => '<p><strong>' + esc(c.label) + '</strong>' + reviewText(c.code, draft) + '</p>')
    .join('');
  const assessed = result.assessment
    ? '<p><strong>Grok review</strong> ' + esc(result.assessment.reason) + '</p>'
    : '';
  const note =
    state === 'signed'
      ? '1 signed manifest · No ad published'
      : state === 'allow'
        ? 'Confirmation valid for two minutes · No ad will be published'
        : '0 signing requests · No ad published';
  const action = denied
    ? base.verdict === 'pass'
      ? '<button id="fix" class="primary">' + icon('reset') + 'Restore &amp; recheck</button>'
      : ''
    : receipt
      ? '<button id="save" class="primary">' + icon('down') + 'Download manifest</button>'
      : '<button id="sign" class="primary">' + icon('fingerprint') + 'Confirm &amp; sign</button>';
  verdict.innerHTML =
    '<div class="review-heading">' +
    icon({ hold: 'circle-pause', block: 'shield-x', allow: 'file-check', signed: 'badge-check' }[state]) +
    '<div><small>' +
    esc(config.signer) +
    ' · ' +
    (result.refetched ? 'API rechecked' : 'Approval check') +
    '</small><h2>' +
    title +
    '</h2></div></div>' +
    '<p class="reason">' +
    subtitle +
    '</p>' +
    proof +
    (reasons || assessed ? '<div class="changes">' + reasons + assessed + '</div>' : '') +
    groupList(result.checks) +
    '<span class="label">' +
    note +
    '</span><div class="actions"><button id="revise">Edit draft</button>' +
    action +
    '</div>';
  editor.hidden = true;
  verdict.hidden = false;
  verdict.dataset.state = state;
  $('.swap').hidden = true;
  $('#revise').onclick = () => {
    receipt = null;
    showEditor();
  };
  if ($('#fix'))
    $('#fix').onclick = () => {
      showEditor();
      preset('original');
      form.requestSubmit();
    };
  if ($('#sign'))
    $('#sign').onclick = async () => {
      if (busy) return;
      setBusy(true);
      $('#sign').textContent = 'Signing…';
      try {
        receipt = await request('/sign', { review_id: result.review_id, confirmed: true });
        present(result, draft);
      } catch (err) {
        showEditor();
        alertMessage(err.message);
      } finally {
        setBusy(false);
      }
    };
  if ($('#save'))
    $('#save').onclick = () => {
      const link = document.createElement('a');
      link.href = URL.createObjectURL(
        new Blob([JSON.stringify(receipt, null, 2)], { type: 'application/json' }),
      );
      link.download = 'manifest.json';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    };
  if (matchMedia('(max-width:880px)').matches || verdict.getBoundingClientRect().bottom > innerHeight)
    verdict.scrollIntoView({ block: 'nearest' });
}
form.onsubmit = async (event) => {
  event.preventDefault();
  if (busy || !config || !imageReady) return;
  const draft = readDraft(),
    use = $('#use-grok').checked;
  setBusy(true);
  alertMessage();
  try {
    present(await request('/check', { draft, use_grok: use, snapshot_id: config.snapshot_id }), draft);
  } catch (err) {
    alertMessage(err.message);
  } finally {
    setBusy(false);
  }
};
form.oninput = (e) => {
  if (!base) return;
  if (e.target.id === 'adcopy') originalCopy = false;
  highlight('');
  preview();
};
$('#presets').onclick = (e) => {
  if (e.target.dataset.preset) preset(e.target.dataset.preset);
};
$('#file').onchange = async () => {
  const file = $('#file').files[0];
  if (!file || busy || !config) return;
  setBusy(true, 'Reading image…');
  alertMessage();
  try {
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 16000000 || !file.size)
      throw new Error('Select a PNG, JPEG or WebP file up to 16 MB.');
    const next = await hex(await file.arrayBuffer());
    await validateImage(file);
    if (customImage) URL.revokeObjectURL(customImage);
    hash = next;
    imageReady = true;
    customImage = URL.createObjectURL(file);
    $('#filename').textContent = file.name;
    creative.hidden = false;
    $('#unavailable').hidden = true;
    $('#frame').classList.remove('sample');
    creative.src = customImage;
    highlight('');
    preview();
  } catch (err) {
    $('#file').value = '';
    imageReady = false;
    hash = '';
    $('#filename').textContent = file.name;
    creative.hidden = true;
    $('#unavailable').hidden = false;
    highlight('');
    preview();
    alertMessage(err.message);
  } finally {
    setBusy(false);
  }
};
async function validateImage(file) {
  const src = URL.createObjectURL(file),
    probe = new Image();
  try {
    probe.src = src;
    await probe.decode();
  } catch {
    throw new Error('This image cannot be displayed. Choose a valid file before checking.');
  } finally {
    URL.revokeObjectURL(src);
  }
}
creative.onerror = () => {
  imageReady = false;
  creative.hidden = true;
  $('#unavailable').hidden = false;
  $('#check').disabled = true;
  alertMessage('Check the image file and try again.');
};
$('#reference').onclick = () => {
  const fields = [
    ['Evaluation', base.evaluation_id],
    ['Approved copy', config.copy],
    ['Creative SHA-256', base.creative_sha256],
    ['Copy SHA-256', base.copy_sha256],
    ['Platform and market', base.platform + ' · ' + base.market],
    ['Destination', base.destination],
    ['Ad account', base.ad_account],
    ['Approved budget', money(base.budget_cents)],
  ];
  $('#record-body').innerHTML =
    '<p>' +
    esc(config.source) +
    '. The evaluation supplies a recommendation. The media owner supplies the file hashes, spend and launch settings.</p><dl>' +
    fields.map(([label, value]) => '<dt>' + esc(label) + '</dt><dd>' + esc(value) + '</dd>').join('') +
    '</dl>';
  $('#record').showModal();
};
$('.close').onclick = () => $('#record').close();
async function init() {
  try {
    config = await request();
    base = config.record;
    const res = await fetch('/api/campaign/creative');
    const media = await res.blob();
    if (!res.ok || (await hex(await media.arrayBuffer())) !== base.creative_sha256)
      throw new Error('Creative mismatch. Refresh the approved files.');
    await validateImage(media);
    approvedImage = URL.createObjectURL(media);
    $('#source').textContent = config.source;
    $('#decision').textContent = { pass: 'SHIP', revise: 'FIX', block: 'BLOCK' }[base.verdict];
    $('#decision').dataset.state = base.verdict;
    $('#source-line').textContent =
      'SantaShield signer · ' +
      (config.signer === '1Password' ? 'Key derived from 1Password secret' : config.signer);
    $('#reference').disabled = false;
    $('#note-help').textContent = config.grok
      ? 'Send only this note to Grok for review. No creative or settings are sent.'
      : 'Note review requires Grok API mode. Leave blank for offline checks.';
    if (config.source !== 'Sample evaluation') $('#presets').hidden = true;
    preset(config.source === 'Sample evaluation' ? 'claim' : 'original');
    setBusy(false);
  } catch (err) {
    alertMessage(err.message);
    editor.hidden = true;
    $('.swap').hidden = true;
  }
}
init();
