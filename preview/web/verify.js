'use strict';

// Verify a downloaded publisher-proof-v1 snapshot entirely in the browser.
// Both key pins must come from outside the bundle. A valid proof may say paused.
(() => {
  const encoder = new TextEncoder();
  const fields = [
    'platform',
    'market',
    'destination',
    'ad_account',
    'budget_cents',
    'currency',
    'evaluation_id',
    'creative_sha256',
    'copy',
  ];
  const signedFields = [...fields.filter((k) => k !== 'copy'), 'copy_sha256'];

  function check(condition) {
    if (!condition) throw new Error('Invalid publisher proof');
  }

  function exact(object, keys) {
    check(object && typeof object === 'object' && !Array.isArray(object));
    check(Object.keys(object).length === keys.length && keys.every((k) => Object.hasOwn(object, k)));
  }

  function list(value) {
    check(Array.isArray(value) && Object.keys(value).length === value.length);
  }

  function text(value) {
    return typeof value === 'string' && value.length > 0 && !/[\ud800-\udfff]/u.test(value);
  }

  function hex(value, bytes) {
    check(typeof value === 'string' && value.length === bytes * 2 && /^[a-f0-9]+$/i.test(value));
    return value.toLowerCase();
  }

  function decode(value) {
    return Uint8Array.from(value.match(/../g), (pair) => parseInt(pair, 16));
  }

  // All schema keys are ASCII. Python ensure_ascii=True escapes non-ASCII
  // as UTF-16 code units, including both halves of a supplementary character.
  function canonical(value) {
    return JSON.stringify(value, (_, item) => {
      if (item && typeof item === 'object' && !Array.isArray(item)) {
        return Object.fromEntries(
          Object.keys(item)
            .sort()
            .map((key) => [key, item[key]]),
        );
      }
      return item;
    }).replace(/[\u007f-\uffff]/g, (c) => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));
  }

  async function sha256(value) {
    const digest = await crypto.subtle.digest('SHA-256', encoder.encode(value));
    return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
  }

  async function signed(receipt, pin) {
    check(hex(receipt.public_key, 32) === pin);
    const signature = decode(hex(receipt.signature, 64));
    const key = await crypto.subtle.importKey('raw', decode(pin), 'Ed25519', false, ['verify']);
    check(await crypto.subtle.verify('Ed25519', key, signature, encoder.encode(canonical(receipt.payload))));
  }

  function utc(value) {
    check(text(value) && /^[0-9]{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value));
    check(!value.startsWith('0000') && new Date(value).toISOString().slice(0, 19) === value.slice(0, 19));
  }

  function approval(manifest, approved) {
    exact(manifest, ['public_key', 'payload', 'signature']);
    const p = manifest.payload;
    exact(p, [...signedFields, 'kind', 'verdict', 'signed_at']);
    check(p.kind === 'ad-clearance-v1' && p.verdict === 'pass' && p.currency === 'USD');
    check(signedFields.every((k) => p[k] === approved[k]));
    utc(p.signed_at);
    for (const name of [p.platform, p.market, p.ad_account, p.evaluation_id]) {
      check(text(name) && [...name].length <= 128 && name === name.trim());
      check(!/[\p{C}\p{Z}]/u.test(name.replaceAll(' ', '')));
    }
    const authority = /^https:\/\/([^/?#]+)/i.exec(p.destination)?.[1];
    check(authority && !/[%@]/.test(authority) && !authority.endsWith(':'));
    check([...p.destination].length <= 2048 && !/[\p{C}\p{Z}\\]/u.test(p.destination));
    const url = new URL(p.destination);
    check(url.hostname && url.port !== '0');
  }

  async function ad(value) {
    exact(value, [...fields, 'copy_sha256']);
    check(Number.isSafeInteger(value.budget_cents) && value.budget_cents > 0);
    check(fields.every((k) => k === 'budget_cents' || text(value[k])));
    check(hex(value.creative_sha256, 32) === value.creative_sha256);
    check((await sha256(value.copy)) === value.copy_sha256);
  }

  function changes(entries, approved) {
    list(entries);
    const names = [];
    for (const entry of entries) {
      exact(entry, ['field', 'approved', 'current']);
      const { field, current } = entry;
      check(fields.includes(field) && !names.includes(field));
      check(entry.approved === approved[field] && current !== approved[field]);
      check(field === 'budget_cents' ? Number.isSafeInteger(current) && current > 0 : text(current));
      names.push(field);
    }
    return names;
  }

  async function history(links, payload) {
    let previous = '0'.repeat(64);
    let status;
    for (let i = 0; i < links.length; i++) {
      const link = links[i];
      exact(link, ['index', 'previous', 'event', 'hash']);
      const { index, event } = link;
      check(index === i + 1 && link.previous === previous);
      exact(event, ['revision', 'action', 'status', 'changed_fields', 'detail', 'changes', 'at']);
      check(event.revision === index && text(event.detail) && event.detail.trim());
      utc(event.at);
      const action = event.action;
      check(['start', 'edit', 'restore', 'activate', 'drift'].includes(action));
      check((action === 'start') === (index === 1));
      const names = changes(event.changes, payload.approved);
      list(event.changed_fields);
      check(
        names.length === event.changed_fields.length && names.every((k, j) => event.changed_fields[j] === k),
      );
      if (action === 'activate') {
        check(status === 'ready' && !names.length && event.status === 'active');
      } else {
        check(action !== 'restore' || !names.length);
        check(event.status === (names.length ? 'paused' : 'ready'));
      }
      status = event.status;
      previous = await sha256(canonical({ index, previous, event }));
      check(previous === link.hash);
    }
    check(previous === payload.chain_tip && status === payload.status);
    check(canonical(links.at(-1).event.changes) === canonical(payload.changes));
  }

  window.checkBundle = async (bundle, witnessHex, approvalHex) => {
    try {
      const witnessPin = hex(witnessHex, 32);
      const approvalPin = hex(approvalHex, 32);
      check(witnessPin !== approvalPin);
      // Keep the bytes and the state being checked together across async operations.
      const snapshot = structuredClone(bundle);
      exact(snapshot, ['public_key', 'payload', 'signature', 'events']);
      check(snapshot.public_key === witnessPin && hex(snapshot.signature, 64) === snapshot.signature);
      const { payload: p, events } = snapshot;
      exact(p, [
        'kind',
        'publisher_id',
        'revision',
        'status',
        'matched',
        'signature_valid',
        'manifest',
        'approved',
        'current',
        'changes',
        'event_count',
        'chain_tip',
      ]);
      check(p.kind === 'publisher-proof-v1' && p.signature_valid === true);
      check(text(p.publisher_id) && p.publisher_id.trim());
      list(events);
      check(events.length > 0 && events.length === p.revision && p.event_count === p.revision);
      approval(p.manifest, p.approved);
      const changed = fields.filter((k) => p.approved[k] !== p.current[k]);
      const recorded = changes(p.changes, p.approved);
      check(p.matched === (changed.length === 0) && changed.length === recorded.length);
      check(changed.every((k, i) => recorded[i] === k && p.changes[i].current === p.current[k]));
      await Promise.all([
        signed(snapshot, witnessPin),
        signed(p.manifest, approvalPin),
        ad(p.approved),
        ad(p.current),
        history(events, p),
      ]);
      return true;
    } catch {
      // Includes browsers without Ed25519 or a secure Web Crypto context.
      return false;
    }
  };
})();
