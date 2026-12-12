'use strict';

// Compare the final export with a pinned clearance, using only local File bytes.
(() => {
  const settingsFields = [
    'platform',
    'market',
    'destination',
    'ad_account',
    'budget_cents',
    'currency',
    'evaluation_id',
  ];
  const hashes = ['creative_sha256', 'copy_sha256'];
  const payloadFields = [...settingsFields, ...hashes, 'kind', 'verdict', 'signed_at'];
  const envelope = ['public_key', 'signature', 'payload'];

  function check(ok) {
    if (!ok) throw new Error('Invalid launch files');
  }

  async function bytes(file, limit = Infinity) {
    check(file instanceof Blob && file.size > 0 && file.size <= limit);
    const data = await file.arrayBuffer();
    check(data.byteLength === file.size);
    return data;
  }

  function utf8(data) {
    // Preserve a BOM. JSON must reject it, and copy must count it.
    return new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(data);
  }

  function exact(value, keys) {
    check(value && typeof value === 'object' && !Array.isArray(value));
    check(Object.keys(value).length === keys.length && keys.every((k) => Object.hasOwn(value, k)));
  }

  async function readJSON(file, manifest = false) {
    const raw = utf8(await bytes(file, 65536));
    const value = JSON.parse(raw);
    exact(value, manifest ? envelope : settingsFields);
    if (manifest) exact(value.payload, payloadFields);
    // Both schemas have fixed member counts and scalar leaves. Count separators
    // outside strings to catch even escaped duplicates discarded by JSON.parse.
    // Only integer tokens are allowed, so 1.0 and 1e0 cannot collapse to 1.
    const syntax = raw.replace(/"(?:[^"\\]|\\[\s\S])*"/g, '');
    const count = manifest ? envelope.length + payloadFields.length : settingsFields.length;
    check(!/[^{}\s:,\d-]/.test(syntax) && syntax.split(':').length === count + 1);
    const scope = manifest ? value.payload : value;
    check(Number.isSafeInteger(scope.budget_cents) && scope.budget_cents > 0);
    for (const key of Object.keys(scope)) {
      if (key !== 'budget_cents') {
        check(typeof scope[key] === 'string' && scope[key] && !/[\ud800-\udfff]/u.test(scope[key]));
      }
    }
    return value;
  }

  function decode(hex) {
    return Uint8Array.from(hex.match(/../g), (pair) => parseInt(pair, 16));
  }

  async function clearance(file, pin) {
    check(typeof pin === 'string' && /^[0-9a-f]{64}$/i.test(pin));
    const { public_key, signature, payload: p } = await readJSON(file, true);
    check(
      public_key === pin.toLowerCase() && typeof signature === 'string' && /^[0-9a-f]{128}$/.test(signature),
    );
    check(p.kind === 'ad-clearance-v1' && p.verdict === 'pass' && p.currency === 'USD');
    check(hashes.every((k) => /^[0-9a-f]{64}$/.test(p[k])));
    check(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(p.signed_at));
    check(
      !p.signed_at.startsWith('0000') &&
        new Date(p.signed_at).toISOString().slice(0, 19) === p.signed_at.slice(0, 19),
    );
    for (const name of [p.platform, p.market, p.ad_account, p.evaluation_id]) {
      check(
        [...name].length <= 128 && name === name.trim() && !/[\p{C}\p{Z}]/u.test(name.replaceAll(' ', '')),
      );
    }
    const authority = /^https:\/\/([^/?#]+)/i.exec(p.destination)?.[1];
    check(authority && !/[%@]/.test(authority) && !authority.endsWith(':'));
    check([...p.destination].length <= 2048 && !/[\p{C}\p{Z}\\]/u.test(p.destination));
    const url = new URL(p.destination);
    check(url.hostname && url.port !== '0');

    // Python's compact sorted JSON escapes each non-ASCII UTF-16 code unit.
    const canonical = JSON.stringify(p, Object.keys(p).sort()).replace(
      /[\u007f-\uffff]/g,
      (c) => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'),
    );
    const key = await crypto.subtle.importKey('raw', decode(pin), 'Ed25519', false, ['verify']);
    check(await crypto.subtle.verify('Ed25519', key, decode(signature), new TextEncoder().encode(canonical)));
    return p;
  }

  async function hash(file, copy = false) {
    const data = await bytes(file, copy ? 40000 : Infinity);
    if (copy) check([...utf8(data)].length <= 10000);
    const digest = await crypto.subtle.digest('SHA-256', data);
    return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
  }

  window.verifyLaunchFiles = async (input) => {
    try {
      const { manifest, creative, copy, settings, publicKey } = input;
      const approved = await clearance(manifest, publicKey);
      const current = await readJSON(settings);
      [current.creative_sha256, current.copy_sha256] = await Promise.all([hash(creative), hash(copy, true)]);
      const differences = [...settingsFields, ...hashes]
        .filter((field) => approved[field] !== current[field])
        .map((field) => ({ field, approved: approved[field], current: current[field] }));
      return { matched: differences.length === 0, differences };
    } catch {
      throw new Error(
        'Could not verify this export. Check the trusted key, signed manifest and file formats.',
      );
    }
  };
})();
