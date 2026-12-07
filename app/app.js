// Bar Tab owner app. Static, no dependencies. Reads a Bar Tab realm on gno.land (onyx-1) with vm/qeval and lets the
// tab's owner act through the Adena wallet, or copy the same action as a gnokey command.
// Security: chain data only ever reaches the DOM through textContent / text nodes (see h()); every argument sent to a
// wallet or put in a command is validated first; the page never asks for or touches a key or seed phrase.
'use strict';

(() => {
  // ---------- constants
  const RPC = 'https://rpc.onyx.testnets.gno.land';
  const WALLET_RPC = 'https://rpc.onyx.testnets.gno.land:443';
  const CHAIN_ID = 'onyx-1';
  const CHAIN_NAME = 'Gno.land testnet (onyx-1)';
  const GNOWEB = 'https://onyx.testnets.gno.land';
  const DEFAULT_PKG = 'gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv5';
  const WUGNOT_KEY = 'gno.land/r/gnoland/wugnot.wugnot';
  const POLL_MS = 10000;
  const RPC_TIMEOUT_MS = 12000;
  const MAX_RESPONSE = 1 << 20; // 1 MiB of RPC text is far more than a 20-line ledger
  const INT64_MAX = 9223372036854775807n;
  const MAX_HOLD_SECS = 2592000; // realm limit: 30 days
  const GAS = { Approve: { wanted: 250000000, fee: 500000 } };
  const GAS_DEFAULT = { wanted: 20000000, fee: 100000 };

  const ADDR_RE = /^g1[0-9a-z]{38}$/;
  const PKG_RE = /^gno\.land\/r\/[a-z0-9_]+(?:\/[a-z0-9_]+){0,6}$/;
  const TOKEN_KEY_RE = /^gno\.land\/r\/[a-z0-9_]+(?:\/[a-z0-9_]+){0,6}\.[A-Za-z0-9_]{1,32}$/;
  const NAME_RE = /^[a-z0-9_-]{1,32}$/;
  const KEYNAME_RE = /^[A-Za-z0-9._-]{1,64}$/;
  const SAFE_ARG_RE = /^[A-Za-z0-9._\/:@-]+$/;

  const REASONS = {
    'over-per-payment': 'over the per-payment cap',
    'over-daily-cap': 'over the daily cap',
    'payee-hold': 'new payee address still on hold',
    'unknown-payee': 'not a payee',
    'swap-not-allowed': 'token not on the swap list',
    'min-out-below-quote': 'minimum below the router’s quote',
    'frozen': 'the tab is frozen',
    'closed': 'the tab is closed',
    'expired': 'the tab has expired',
    'insufficient-balance': 'not enough on the tab',
    'too-many-pending': 'too many orders already waiting',
    'quote-below-min-out': 'pool can’t fill the minimum now',
    'router-is-for-swaps': 'the router only takes swaps',
    'bad-route': 'bad swap route',
    'bad-fee': 'bad pool fee',
    'no-quote': 'no quote from the router',
  };
  const ACTIONS = {
    order: 'Payment', swap: 'Swap', open: 'Tab opened', topup: 'Top-up', approve: 'You approved', reject: 'You rejected',
    freeze: 'Frozen', unfreeze: 'Unfrozen', caps: 'Caps changed', payee: 'Payee', payeehold: 'Payee hold changed',
    allowswap: 'Swap token added', disallowswap: 'Swap token removed', close: 'Tab closed',
  };

  // ---------- state
  const state = {
    pkg: DEFAULT_PKG, tabId: 1, tabCount: null, info: null, raw: '', fetchedAt: 0, error: '', loading: true,
    account: null, network: '', gnokeyMode: false, keyName: 'owner', busy: '', confirm: '', revealed: new Set(),
    renderedSig: '', controlsSig: '',
  };
  let pollTimer = 0;
  let inflight = null;
  let lastManual = 0;

  // ---------- small helpers
  const $ = (id) => document.getElementById(id);

  // h builds an element. String children become text nodes; never innerHTML.
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    if (props) {
      for (const [k, v] of Object.entries(props)) {
        if (v == null || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = String(v);
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : String(v));
      }
    }
    for (const kid of kids.flat(3)) {
      if (kid == null || kid === false || kid === '') continue;
      el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }

  function clip(s, n) { s = String(s); return s.length > n ? s.slice(0, n) + '…' : s; }
  function short(addr) { return typeof addr === 'string' && addr.length > 16 ? addr.slice(0, 7) + '…' + addr.slice(-5) : String(addr || ''); }
  function nowChain() {
    if (!state.info) return Math.floor(Date.now() / 1000);
    return state.info.now + Math.max(0, Math.floor(Date.now() / 1000) - state.fetchedAt);
  }

  function isWugnot(token) { return token === WUGNOT_KEY || /\/wugnot\.wugnot$/.test(token || ''); }
  // unitOf: how to show amounts of a token. GNOT tabs are ugnot; wugnot is 1:1 with ugnot, so both show as GNOT.
  function unitOf(token, symbol, decimals) {
    if (!token || isWugnot(token)) return { sym: 'GNOT', dec: 6 };
    const d = Number.isInteger(decimals) && decimals >= 0 && decimals <= 30 ? decimals : 0;
    return { sym: symbol || symbolOf(token), dec: d };
  }
  function symbolOf(path) {
    const s = String(path || '');
    const dot = s.lastIndexOf('.');
    if (dot > s.lastIndexOf('/')) return s.slice(dot + 1);
    return s.slice(s.lastIndexOf('/') + 1);
  }

  function fmtUnits(v, dec) {
    v = BigInt(v);
    const neg = v < 0n;
    const a = neg ? -v : v;
    const base = 10n ** BigInt(dec);
    const ip = (a / base).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    const fp = dec > 0 ? (a % base).toString().padStart(dec, '0').replace(/0+$/, '') : '';
    return (neg ? '-' : '') + ip + (fp ? '.' + fp : '');
  }
  function fmtAmt(v, unit) { return fmtUnits(v, unit.dec) + ' ' + unit.sym; }
  function plainUnits(v, dec) { return fmtUnits(v, dec).replace(/,/g, ''); }

  // parseUnits turns "12.5" into base units as a BigInt, or throws a plain-language error.
  function parseUnits(str, dec, label, { allowZero = true } = {}) {
    const s = String(str || '').trim();
    if (!s) throw new Error(label + ': enter an amount');
    const m = /^(\d{1,19})(?:\.(\d*))?$/.exec(s);
    if (!m) throw new Error(label + ': use digits and one dot, like 2.5');
    const frac = m[2] || '';
    if (frac.length > dec) throw new Error(label + ': at most ' + dec + ' decimals');
    const v = BigInt(m[1]) * 10n ** BigInt(dec) + BigInt((frac + '0'.repeat(dec)).slice(0, dec) || '0');
    if (v > INT64_MAX) throw new Error(label + ': too large');
    if (!allowZero && v <= 0n) throw new Error(label + ': must be more than 0');
    return v;
  }
  function parseIntStrict(str, label, min, max) {
    const s = String(str || '').trim();
    if (!/^\d{1,19}$/.test(s)) throw new Error(label + ': whole number only');
    const v = BigInt(s);
    if (v < BigInt(min) || v > BigInt(max)) throw new Error(label + ': must be ' + min + ' to ' + max);
    return v;
  }

  function fmtDuration(secs) {
    secs = Number(secs);
    if (!Number.isFinite(secs) || secs <= 0) return 'none';
    if (secs < 60) return secs + ' s';
    if (secs < 3600) { const m = Math.floor(secs / 60), s = secs % 60; return m + ' min' + (s ? ' ' + s + ' s' : ''); }
    if (secs <= 48 * 3600) { const hr = Math.floor(secs / 3600), m = Math.floor((secs % 3600) / 60); return hr + ' h' + (m ? ' ' + m + ' min' : ''); }
    const d = Math.floor(secs / 86400), hr = Math.floor((secs % 86400) / 3600);
    return d + ' days' + (hr ? ' ' + hr + ' h' : '');
  }
  const dtf = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  function fmtTime(unix) { return dtf.format(new Date(Number(unix) * 1000)); }
  function isoUTC(unix) { return new Date(Number(unix) * 1000).toISOString().replace('.000Z', 'Z'); }
  function fmtAgo(unix) {
    const d = nowChain() - Number(unix);
    if (d < 0) return 'in ' + fmtDuration(-d);
    if (d < 45) return 'just now';
    return fmtDuration(d).replace(/ \d+ (s|min)$/, '') + ' ago';
  }
  function fmtIn(unix) { return fmtDuration(Number(unix) - nowChain()).replace(/ \d+ s$/, ''); }

  // ---------- base64 / bech32 / realm address
  function b64encode(bytes) { let s = ''; for (const b of bytes) s += String.fromCharCode(b); return btoa(s); }
  function b64decode(str) {
    const bin = atob(str);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  const BECH = 'qpzry9x8gf2tvdw0s3jn54khce6mua7l';
  function bech32(hrp, bytes) {
    const G = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3];
    const polymod = (vals) => {
      let c = 1;
      for (const v of vals) {
        const b = c >>> 25;
        c = ((c & 0x1ffffff) << 5) ^ v;
        for (let i = 0; i < 5; i++) if ((b >>> i) & 1) c ^= G[i];
      }
      return c >>> 0;
    };
    const data = [];
    let acc = 0, bits = 0;
    for (const b of bytes) { acc = (acc << 8) | b; bits += 8; while (bits >= 5) { bits -= 5; data.push((acc >>> bits) & 31); } acc &= 0xff; }
    if (bits) data.push((acc << (5 - bits)) & 31);
    const exp = [...hrp].map((c) => c.charCodeAt(0) >> 5).concat([0], [...hrp].map((c) => c.charCodeAt(0) & 31));
    const p = (polymod(exp.concat(data, [0, 0, 0, 0, 0, 0])) ^ 1) >>> 0;
    const chk = [];
    for (let i = 0; i < 6; i++) chk.push(Math.floor(p / 2 ** (5 * (5 - i))) & 31);
    return hrp + '1' + data.concat(chk).map((d) => BECH[d]).join('');
  }
  // A realm's address: the first 20 bytes of sha256("pkgPath:" + path), bech32 with prefix g.
  const realmAddrCache = new Map();
  async function realmAddress(pkg) {
    if (realmAddrCache.has(pkg)) return realmAddrCache.get(pkg);
    if (!(window.crypto && crypto.subtle)) return '';
    const dig = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode('pkgPath:' + pkg)));
    const a = bech32('g', dig.slice(0, 20));
    realmAddrCache.set(pkg, a);
    return a;
  }

  // ---------- RPC reads
  // goUnquote decodes a Go double-quoted string literal starting at s[i] (which must be '"').
  function goUnquote(s, i) {
    if (s[i] !== '"') throw new Error('expected a string');
    const bytes = [];
    const enc = new TextEncoder();
    const pushCp = (cp) => { if (cp > 0x10ffff || (cp >= 0xd800 && cp <= 0xdfff)) cp = 0xfffd; bytes.push(...enc.encode(String.fromCodePoint(cp))); };
    const hex = (n) => {
      const t = s.slice(i + 2, i + 2 + n);
      if (t.length !== n || !/^[0-9a-fA-F]+$/.test(t)) throw new Error('bad escape');
      i += 2 + n;
      return parseInt(t, 16);
    };
    i++;
    while (i < s.length) {
      const c = s[i];
      if (c === '"') return { value: new TextDecoder('utf-8').decode(Uint8Array.from(bytes)), end: i + 1 };
      if (c === '\\') {
        const n = s[i + 1];
        const simple = { n: 10, t: 9, r: 13, a: 7, b: 8, f: 12, v: 11, '\\': 92, '"': 34, "'": 39 };
        if (n in simple) { bytes.push(simple[n]); i += 2; }
        else if (n === 'x') bytes.push(hex(2));
        else if (n === 'u') pushCp(hex(4));
        else if (n === 'U') pushCp(hex(8));
        else if (n >= '0' && n <= '7') {
          const t = s.slice(i + 1, i + 4);
          if (!/^[0-7]{3}$/.test(t)) throw new Error('bad escape');
          bytes.push(parseInt(t, 8) & 0xff); i += 4;
        } else throw new Error('bad escape');
      } else {
        const cp = s.codePointAt(i);
        pushCp(cp);
        i += cp > 0xffff ? 2 : 1;
      }
    }
    throw new Error('unterminated string');
  }
  // parseGoResult reads qeval output like `("..." string)` or `(2 int)`.
  function parseGoResult(out) {
    const s = String(out).trim();
    let m = /^\((-?\d{1,19}) (?:int|int64|int32|uint64|uint32|uint)\)$/.exec(s);
    if (m) return { type: 'int', value: BigInt(m[1]) };
    if (s.startsWith('("')) {
      const r = goUnquote(s, 1);
      if (s.slice(r.end) !== ' string)') throw new Error('unexpected result shape');
      return { type: 'string', value: r.value };
    }
    throw new Error('unexpected result shape');
  }

  async function qeval(pkg, expr) {
    const data = b64encode(new TextEncoder().encode(pkg + '.' + expr));
    const url = RPC + '/abci_query?path=' + encodeURIComponent('"vm/qeval"') + '&data=' + encodeURIComponent('"' + data + '"');
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), RPC_TIMEOUT_MS);
    let txt;
    try {
      const r = await fetch(url, { signal: ctl.signal, cache: 'no-store', credentials: 'omit', referrerPolicy: 'no-referrer' });
      if (!r.ok) throw new Error('the node answered HTTP ' + r.status);
      txt = await r.text();
    } catch (e) {
      throw new Error(e && e.name === 'AbortError' ? 'the node did not answer in time' : (e && e.message) || 'network error');
    } finally { clearTimeout(timer); }
    if (txt.length > MAX_RESPONSE) throw new Error('the node sent an oversized answer');
    let j;
    try { j = JSON.parse(txt); } catch { throw new Error('the node sent something that is not JSON'); }
    const rb = j && j.result && j.result.response && j.result.response.ResponseBase;
    if (!rb) throw new Error((j && j.error && clip(j.error.message || 'RPC error', 160)) || 'unexpected RPC answer');
    if (rb.Error) {
      const log = String(rb.Log || '').slice(0, 400);
      const err = new Error(clip(log || 'query failed', 200));
      err.chainLog = log;
      throw err;
    }
    if (typeof rb.Data !== 'string') throw new Error('empty answer');
    return parseGoResult(new TextDecoder('utf-8').decode(b64decode(rb.Data)));
  }

  // ---------- TabInfo validation
  function bigReviver(k, v, ctx) {
    if (typeof v === 'number' && !Number.isSafeInteger(v) && ctx && typeof ctx.source === 'string' && /^-?\d+$/.test(ctx.source)) return BigInt(ctx.source);
    return v;
  }
  function I(v, name) {
    if (typeof v === 'bigint') return v;
    if (typeof v === 'number' && Number.isInteger(v)) return BigInt(v);
    throw new Error('TabInfo field ' + name + ' is not a whole number');
  }
  const Num = (v, name) => Number(I(v, name));
  function S(v, name, max = 300) {
    if (v == null) return '';
    if (typeof v !== 'string') throw new Error('TabInfo field ' + name + ' is not text');
    return clip(v, max);
  }
  function A(v, name, max) {
    if (v == null) return [];
    if (!Array.isArray(v)) throw new Error('TabInfo field ' + name + ' is not a list');
    return v.slice(0, max);
  }
  function normalize(raw) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) throw new Error('TabInfo is not an object');
    const owner = S(raw.owner, 'owner', 64), agent = S(raw.agent, 'agent', 64);
    if (!ADDR_RE.test(owner)) throw new Error('TabInfo owner is not a g1 address');
    const info = {
      id: Num(raw.id, 'id'), owner, agent, token: S(raw.token, 'token', 160), symbol: S(raw.symbol, 'symbol', 24),
      decimals: Num(raw.decimals ?? 0, 'decimals'), balance: I(raw.balance, 'balance'), spentToday: I(raw.spentToday ?? 0, 'spentToday'),
      dailyCap: I(raw.dailyCap, 'dailyCap'), perPayment: I(raw.perPayment, 'perPayment'), payeeHoldSecs: Num(raw.payeeHoldSecs ?? 0, 'payeeHoldSecs'),
      expiresAt: Num(raw.expiresAt ?? 0, 'expiresAt'), frozen: raw.frozen === true, closed: raw.closed === true, now: Num(raw.now, 'now'),
    };
    info.unit = unitOf(info.token, info.symbol, info.decimals);
    info.payees = A(raw.payees, 'payees', 64).map((p, i) => ({
      name: S(p && p.name, 'payees[' + i + '].name', 32), addr: S(p && p.addr, 'payees[' + i + '].addr', 64), usableAt: Num(p && p.usableAt != null ? p.usableAt : 0, 'usableAt'),
    }));
    info.swapOuts = A(raw.swapOuts, 'swapOuts', 16).map((o, i) => ({
      token: S(o && o.token, 'swapOuts[' + i + '].token', 160), symbol: S(o && o.symbol, 'symbol', 24),
      decimals: Num(o && o.decimals != null ? o.decimals : 0, 'decimals'), maxSlipBps: Num(o && o.maxSlipBps != null ? o.maxSlipBps : 0, 'maxSlipBps'),
    }));
    info.pending = A(raw.pending, 'pending', 50).map((p, i) => ({
      id: Num(p && p.id, 'pending[' + i + '].id'), kind: S(p && p.kind, 'kind', 16), to: S(p && p.to, 'to', 64), payee: S(p && p.payee, 'payee', 32),
      amount: I(p && p.amount, 'amount'), outToken: S(p && p.outToken, 'outToken', 160), route: S(p && p.route, 'route', 1200),
      minOut: I(p && p.minOut != null ? p.minOut : 0, 'minOut'), reason: S(p && p.reason, 'reason', 64), memo: S(p && p.memo, 'memo', 80),
      created: Num(p && p.created != null ? p.created : 0, 'created'),
    }));
    info.ledger = A(raw.ledger, 'ledger', 50).map((e, i) => ({
      seq: Num(e && e.seq, 'ledger[' + i + '].seq'), time: Num(e && e.time != null ? e.time : 0, 'time'), actor: S(e && e.actor, 'actor', 64),
      action: S(e && e.action, 'action', 24), amount: I(e && e.amount != null ? e.amount : 0, 'amount'), to: S(e && e.to, 'to', 64),
      payee: S(e && e.payee, 'payee', 32), decision: S(e && e.decision, 'decision', 64), note: S(e && e.note, 'note', 200),
    }));
    return info;
  }

  // ---------- refresh / polling
  async function refresh() {
    if (inflight) return inflight;
    inflight = (async () => {
      try {
        const [count, tab] = await Promise.all([qeval(state.pkg, 'TabCount()'), qeval(state.pkg, 'TabInfo(' + state.tabId + ')')]);
        if (count.type !== 'int' || tab.type !== 'string') throw new Error('unexpected result types');
        if (tab.value.length > MAX_RESPONSE) throw new Error('TabInfo too large');
        let raw;
        try { raw = JSON.parse(tab.value, bigReviver); } catch { throw new Error('TabInfo is not valid JSON'); }
        const info = normalize(raw);
        state.tabCount = Number(count.value);
        state.info = info;
        state.raw = tab.value;
        state.fetchedAt = Math.floor(Date.now() / 1000);
        state.error = '';
      } catch (e) {
        const log = (e && e.chainLog) || '';
        if (/TabInfo/.test(log) && /(not declared|undefined|unknown|not found)/i.test(log)) state.error = 'This realm has no TabInfo. The app needs Bar Tab v5 or newer.';
        else if (/tab not found|no such tab|index out of range|invalid tab/i.test(log)) state.error = 'There is no tab ' + state.tabId + ' on this realm.';
        else state.error = 'Could not read the tab: ' + ((e && e.message) || 'unknown error');
      } finally {
        state.loading = false;
        inflight = null;
        render();
      }
    })();
    return inflight;
  }
  function schedule() {
    clearTimeout(pollTimer);
    if (document.hidden) return;
    pollTimer = setTimeout(async () => { await refresh(); schedule(); }, POLL_MS);
  }
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) clearTimeout(pollTimer);
    else refresh().then(schedule);
  });

  // ---------- wallet (Adena)
  function adena() { return window.adena && typeof window.adena === 'object' ? window.adena : null; }
  const ok = (r) => r && r.status === 'success' && Number(r.code) === 0;
  function walletError(r, fallback) {
    const t = r && r.type;
    const plain = {
      NOT_CONNECTED: 'Connect Adena first.', WALLET_LOCKED: 'Adena is locked. Unlock it and try again.',
      NO_ACCOUNT: 'Adena has no account yet.', ACCOUNT_MISMATCH: 'Adena’s selected account changed. Reconnect and try again.',
      UNRESOLVED_TRANSACTION_EXISTS: 'Adena already has a request open. Finish or close it first.',
      TRANSACTION_REJECTED: 'You cancelled it in Adena.', CONNECTION_REJECTED: 'You declined the connection.',
      SWITCH_NETWORK_REJECTED: 'You declined the switch to onyx-1.', ADD_NETWORK_REJECTED: 'You declined adding onyx-1.',
      NETWORK_TIMEOUT: 'The network timed out. Try again.', UNSUPPORTED_TYPE: 'Adena refused this request (a session account cannot do it).',
      INVALID_FORMAT: 'Adena rejected the request format.',
    };
    if (plain[t]) return plain[t];
    if (t === 'TRANSACTION_FAILED') {
      const d = r.data || {};
      const why = (d.error && (d.error.message || d.error.log)) || d.log || '';
      return 'The chain refused it' + (why ? ': ' + clip(String(why).replace(/\s+/g, ' '), 180) : '.');
    }
    return fallback + (r && r.message ? ' (' + clip(String(r.message), 120) + ')' : '');
  }
  async function connect() {
    const w = adena();
    if (!w) {
      showBanner('Adena wallet not found in this browser. Install it from adena.app, or use the gnokey commands instead.', 'warn', true);
      return;
    }
    try {
      const est = await w.AddEstablish('Bar Tab');
      if (!ok(est) && !(est && est.type === 'ALREADY_CONNECTED')) { showBanner(walletError(est, 'Could not connect.'), 'error'); return; }
      await loadAccount();
      if (w.On && !connect.hooked) {
        connect.hooked = true;
        try { w.On('changedAccount', () => loadAccount()); } catch { /* older Adena */ }
        try { w.On('changedNetwork', () => loadAccount()); } catch { /* older Adena */ }
      }
    } catch (e) {
      showBanner('Adena did not answer: ' + clip((e && e.message) || 'error', 120), 'error');
    }
  }
  async function loadAccount() {
    const w = adena();
    if (!w) return;
    const acc = await w.GetAccount();
    if (!ok(acc) || !acc.data || !ADDR_RE.test(String(acc.data.address || ''))) {
      state.account = null;
      showBanner(walletError(acc, 'Could not read the Adena account.'), 'error');
    } else {
      state.account = { address: acc.data.address };
      state.network = String(acc.data.chainId || '');
      state.gnokeyMode = false;
    }
    render(true);
  }
  function disconnect() { state.account = null; state.network = ''; state.confirm = ''; render(true); }
  // ensureNetwork switches Adena to onyx-1, adding the network first if Adena does not know it.
  async function ensureNetwork(w) {
    let chain = state.network;
    if (typeof w.GetNetwork === 'function') {
      try { const n = await w.GetNetwork(); if (ok(n) && n.data) chain = String(n.data.chainId || ''); } catch { /* fall back to GetAccount's chainId */ }
    }
    if (chain === CHAIN_ID) return true;
    let r = await w.SwitchNetwork(CHAIN_ID);
    if (r && r.type === 'UNADDED_NETWORK') {
      const add = await w.AddNetwork({ chainId: CHAIN_ID, chainName: CHAIN_NAME, rpcUrl: WALLET_RPC });
      if (!ok(add) && !(add && add.type === 'NETWORK_ALREADY_EXISTS')) { showBanner(walletError(add, 'Could not add onyx-1 to Adena.'), 'error'); return false; }
      r = await w.SwitchNetwork(CHAIN_ID);
    }
    if (!ok(r) && !(r && r.type === 'REDUNDANT_CHANGE_REQUEST')) { showBanner(walletError(r, 'Could not switch Adena to onyx-1.'), 'error'); return false; }
    state.network = CHAIN_ID;
    return true;
  }

  // ---------- actions
  // spec(): one realm call, with every argument already validated to a string.
  function spec(func, args, label, pkg = state.pkg) {
    if (!PKG_RE.test(pkg)) throw new Error('bad package path');
    for (const a of args) if (typeof a !== 'string' || !SAFE_ARG_RE.test(a) || a.length > 200) throw new Error('bad argument');
    const g = GAS[func] && pkg === state.pkg ? GAS[func] : GAS_DEFAULT;
    return { pkg, func, args, label, gasWanted: g.wanted, gasFee: g.fee, key: pkg + '|' + func + '|' + args.join(',') };
  }
  function gnokeyCommand(s) {
    const key = KEYNAME_RE.test(state.keyName) ? state.keyName : 'owner';
    const parts = ['gnokey maketx call', '-pkgpath', s.pkg, '-func', s.func];
    for (const a of s.args) parts.push('-args', a);
    parts.push('-gas-fee', s.gasFee + 'ugnot', '-gas-wanted', String(s.gasWanted), '-broadcast', '-chainid', CHAIN_ID, '-remote', WALLET_RPC, key);
    return parts.join(' ');
  }
  function doContractMsg(s, caller) {
    return {
      messages: [{ type: '/vm.m_call', value: { caller, send: '', pkg_path: s.pkg, func: s.func, args: s.args.slice() } }],
      gasFee: s.gasFee, gasWanted: s.gasWanted,
      networkInfo: { chainId: CHAIN_ID, rpcUrl: WALLET_RPC },
    };
  }
  async function send(s, { ownerOnly = true } = {}) {
    if (state.busy) return;
    const w = adena();
    if (!w || !state.account) { showBanner('Connect Adena first, or copy the gnokey command.', 'warn'); return; }
    if (ownerOnly && (!state.info || state.account.address !== state.info.owner)) { showBanner('Only the tab’s owner can do that.', 'error'); return; }
    state.busy = s.key;
    state.confirm = '';
    render(true);
    try {
      if (!(await ensureNetwork(w))) return;
      const r = await w.DoContract(doContractMsg(s, state.account.address));
      if (ok(r)) {
        toast(s.label + ': done' + (r.data && r.data.height ? ' in block ' + clip(String(r.data.height), 12) : '') + '.');
        refresh();
      } else showBanner(walletError(r, s.label + ' did not go through.'), 'error');
    } catch (e) {
      showBanner(s.label + ' failed: ' + clip((e && e.message) || 'error', 160), 'error');
    } finally {
      state.busy = '';
      render(true);
    }
  }
  async function copyCommand(s) {
    const cmd = gnokeyCommand(s);
    state.revealed.add(s.key);
    render(true);
    let copied = false;
    try { if (navigator.clipboard && navigator.clipboard.writeText) { await navigator.clipboard.writeText(cmd); copied = true; } } catch { copied = false; }
    toast(copied ? 'gnokey command copied. Replace “' + state.keyName + '” if your key has another name.' : 'Select the command below and copy it.');
  }

  // ---------- UI pieces
  function showBanner(text, kind = 'info', withAdenaLink = false) {
    const b = $('banner');
    b.replaceChildren(h('span', null, text), withAdenaLink ? h('a', { href: 'https://adena.app/', target: '_blank', rel: 'noopener noreferrer' }, 'adena.app') : null,
      h('button', { class: 'linkbtn', type: 'button', 'aria-label': 'Dismiss', onclick: () => { b.hidden = true; } }, 'Dismiss'));
    b.className = 'banner ' + kind;
    b.hidden = false;
  }
  let toastTimer = 0;
  function toast(text) {
    const t = $('toast');
    t.textContent = text;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, 4200);
  }

  function controlsMode() {
    const i = state.info;
    if (!i || i.closed) return '';
    if (state.account) return state.account.address === i.owner ? 'wallet' : '';
    return state.gnokeyMode ? 'cli' : '';
  }

  // actionRow: the send button (wallet mode) plus "Copy gnokey command", with an optional inline confirm.
  function actionRow(s, opts = {}) {
    const mode = opts.mode || controlsMode();
    const wrap = h('div', { class: 'actions', 'data-action': s.func });
    if (state.confirm === s.key) {
      wrap.classList.add('confirming');
      wrap.append(h('p', { class: 'confirm-q' }, opts.confirm),
        mode === 'wallet'
          ? h('button', { type: 'button', class: 'btn danger', 'data-confirm': s.func, onclick: () => send(s, opts) }, 'Yes, ' + s.label.toLowerCase())
          : h('button', { type: 'button', class: 'btn danger', 'data-confirm': s.func, onclick: () => { state.confirm = ''; copyCommand(s); } }, 'Copy gnokey command'),
        h('button', { type: 'button', class: 'btn ghost', onclick: () => { state.confirm = ''; render(true); } }, 'Cancel'));
    } else {
      const go = () => {
        if (opts.confirm) { state.confirm = s.key; render(true); return; }
        if (mode === 'wallet') send(s, opts); else copyCommand(s);
      };
      if (mode === 'wallet') {
        const busy = state.busy === s.key;
        wrap.append(h('button', { type: 'button', class: 'btn ' + (opts.cls || 'primary'), 'data-act': s.func, disabled: !!state.busy, onclick: go }, busy ? 'Waiting for Adena…' : s.label));
        wrap.append(h('button', { type: 'button', class: 'btn ghost small', 'data-copy': s.func, onclick: () => copyCommand(s), title: 'Copy the same action as a gnokey command' }, 'gnokey'));
      } else {
        wrap.append(h('button', { type: 'button', class: 'btn ' + (/danger/.test(opts.cls || '') ? 'danger-ghost' : 'ghost') + (/small/.test(opts.cls || '') ? ' small' : ''), 'data-copy': s.func, onclick: go }, 'Copy gnokey: ' + s.label));
      }
    }
    if (state.revealed.has(s.key)) wrap.append(h('pre', { class: 'cmd', tabindex: '0', 'data-cmd': s.func }, gnokeyCommand(s)));
    return wrap;
  }

  function pill(text, cls) { return h('span', { class: 'pill ' + cls }, text); }
  function statusOf(i) {
    if (i.closed) return ['Closed', 'gray'];
    if (i.frozen) return ['Frozen', 'blue'];
    if (i.expiresAt && i.expiresAt <= nowChain()) return ['Expired', 'gray'];
    return ['Open', 'green'];
  }
  function decisionView(d) {
    if (d === 'allow') return { label: 'Paid', cls: 'green', why: '' };
    const m = /^(hold|deny):(.*)$/.exec(d);
    if (m) {
      const why = REASONS[m[2]] || m[2].replace(/-/g, ' ');
      return m[1] === 'hold' ? { label: 'Held', cls: 'amber', why } : { label: 'Refused', cls: 'red', why };
    }
    const map = { ok: 'Done', rejected: 'Rejected', frozen: 'Frozen', added: 'Added', changed: 'Changed', removed: 'Removed', closed: 'Closed' };
    return { label: map[d] || d || '—', cls: d === 'rejected' ? 'red' : 'gray', why: '' };
  }
  function tokenUnit(path) {
    const i = state.info;
    if (!path) return i.unit;
    if (path === i.token) return i.unit;
    const o = i.swapOuts.find((x) => x.token === path);
    if (o) return unitOf(o.token, o.symbol, o.decimals);
    if (isWugnot(path)) return { sym: 'GNOT', dec: 6 };
    return null;
  }
  function routeView(route) {
    if (!route) return '';
    const pools = route.split('*POOL*');
    if (pools.length > 3) return 'route: ' + clip(route, 80);
    const names = [];
    const fees = [];
    const nameOf = (p) => {
      const i = state.info;
      if (i.token && i.token.startsWith(p + '.')) return i.unit.sym === 'GNOT' && isWugnot(i.token) ? 'wugnot' : i.unit.sym;
      const o = i.swapOuts.find((x) => x.token.startsWith(p + '.'));
      if (o) return o.symbol || symbolOf(o.token);
      return p.slice(p.lastIndexOf('/') + 1);
    };
    for (const p of pools) {
      const m = /^(.+):(.+):(\d{1,6})$/.exec(p);
      if (!m) return 'route: ' + clip(route, 80);
      if (!names.length) names.push(nameOf(m[1]));
      names.push(nameOf(m[2]));
      fees.push((Number(m[3]) / 10000).toString() + '%');
    }
    return names.join(' → ') + ' · ' + pools.length + (pools.length === 1 ? ' pool' : ' pools') + ' (' + fees.join(', ') + ')';
  }
  function addrNode(addr, cls = '') {
    const valid = ADDR_RE.test(addr);
    return h('span', { class: 'mono addr ' + cls, title: addr }, valid ? short(addr) : clip(addr || '—', 24));
  }
  function payeeLabel(name, addr) {
    if (name) return h('span', null, h('strong', null, name), ' ', addrNode(addr, 'dim'));
    const p = state.info.payees.find((x) => x.addr === addr);
    if (p) return h('span', null, h('strong', null, p.name), ' ', addrNode(addr, 'dim'));
    return addrNode(addr);
  }

  // ---------- render
  function render(force) {
    const sig = JSON.stringify([state.raw, state.error, state.loading, state.account, state.gnokeyMode, state.keyName, state.busy, state.confirm, [...state.revealed], state.tabCount]);
    renderWallet();
    renderFresh();
    if (!force && sig === state.renderedSig) return;
    state.renderedSig = sig;
    renderNav();
    renderReceipt();
    renderSide();
  }

  function renderWallet() {
    const el = $('wallet');
    const i = state.info;
    let kids;
    if (state.account) {
      const role = i ? (state.account.address === i.owner ? 'owner' : state.account.address === i.agent ? 'agent' : 'viewer') : '';
      kids = [
        h('span', { class: 'acct', title: state.account.address }, h('span', { class: 'dot ' + (role === 'owner' ? 'on' : '') }), short(state.account.address), role ? h('span', { class: 'role' }, role) : null),
        h('button', { type: 'button', class: 'btn ghost small', onclick: disconnect }, 'Disconnect'),
      ];
    } else {
      kids = [h('button', { type: 'button', class: 'btn primary small', id: 'connect', onclick: connect }, 'Connect Adena')];
    }
    const key = JSON.stringify([state.account, i && i.owner, i && i.agent]);
    if (el.dataset.key !== key) { el.dataset.key = key; el.replaceChildren(...kids); }
  }

  function renderFresh() {
    const el = document.querySelector('[data-fresh]');
    if (el && state.fetchedAt) el.textContent = 'updated ' + fmtDuration(Math.max(0, Math.floor(Date.now() / 1000) - state.fetchedAt)).replace(/^none$/, '0 s') + ' ago';
  }

  function renderNav() {
    const nav = $('tabnav');
    const n = state.tabCount;
    const go = (id) => { if (id < 1 || (n && id > n)) return; state.tabId = id; state.info = null; state.raw = ''; state.loading = true; state.confirm = ''; state.revealed.clear(); updateURL(); render(true); refresh(); };
    nav.replaceChildren(
      h('button', { type: 'button', class: 'navbtn', 'aria-label': 'Previous tab', disabled: state.tabId <= 1, onclick: () => go(state.tabId - 1) }, '‹'),
      h('span', { class: 'navlabel' }, 'Tab ' + state.tabId + (n ? ' of ' + n : '')),
      h('button', { type: 'button', class: 'navbtn', 'aria-label': 'Next tab', disabled: !n || state.tabId >= n, onclick: () => go(state.tabId + 1) }, '›'),
      h('a', { class: 'navlink', href: GNOWEB + state.pkg.slice('gno.land'.length) + ':tab/' + state.tabId, target: '_blank', rel: 'noopener noreferrer' }, 'Realm page ↗'));
  }

  function row(label, value, extra) { return h('div', { class: 'row' }, h('span', { class: 'k' }, label), h('span', { class: 'v' }, value), extra || null); }

  function renderReceipt() {
    const el = $('receipt');
    const i = state.info;
    if (!i) {
      el.replaceChildren(state.loading ? h('div', { class: 'loading' }, 'Reading the tab…') : h('div', { class: 'empty' }, h('h2', null, 'No tab to show'), h('p', null, state.error || 'Nothing came back.'),
        h('button', { type: 'button', class: 'btn ghost', onclick: manualRefresh }, 'Try again')));
      return;
    }
    const u = i.unit;
    const [st, stc] = statusOf(i);
    const kids = [];
    kids.push(h('div', { class: 'r-head' },
      h('div', { class: 'r-title' }, h('h1', { id: 'tab-title' }, 'Tab #' + i.id), pill(st, stc)),
      h('div', { class: 'r-meta' }, h('span', { 'data-fresh': '' }, ''), h('button', { type: 'button', class: 'linkbtn', onclick: manualRefresh }, 'Refresh'))));
    kids.push(h('p', { class: 'r-token' }, i.token ? (isWugnot(i.token) ? 'wugnot tab (1 wugnot = 1 ugnot), shown in GNOT' : u.sym + ' tab · ' + clip(i.token, 60)) : 'GNOT tab'));
    if (state.error) kids.push(h('p', { class: 'stale' }, 'Showing the last good read. ' + state.error));
    kids.push(h('div', { class: 'balance' }, h('span', { class: 'k' }, 'On the tab'), h('span', { class: 'big', 'data-balance': '' }, fmtUnits(i.balance, u.dec), h('small', null, ' ' + u.sym))));

    const cap = i.dailyCap > 0n ? i.dailyCap : 1n;
    const pct = Math.min(100, Number((i.spentToday * 10000n) / cap) / 100);
    const bar = h('div', { class: 'bar', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': String(Math.round(pct)), 'aria-label': 'Spent today against the daily cap' }, h('span', { class: 'fill' + (pct >= 100 ? ' full' : pct >= 75 ? ' high' : '') }));
    bar.firstChild.style.width = pct + '%';
    kids.push(h('div', { class: 'spent' },
      h('div', { class: 'spent-top' }, h('span', { class: 'k' }, 'Spent today'), h('span', { class: 'v mono' }, fmtUnits(i.spentToday, u.dec) + ' / ' + fmtAmt(i.dailyCap, u))),
      bar, h('p', { class: 'hint' }, 'The day resets at 00:00 UTC.')));

    kids.push(modeNote());

    // Waiting for you
    const mode = controlsMode();
    const wait = h('section', { class: 'block waiting', 'aria-labelledby': 'wait-h' }, h('h2', { id: 'wait-h' }, 'Waiting for you', h('span', { class: 'count' }, String(i.pending.length))));
    if (!i.pending.length) wait.append(h('p', { class: 'muted' }, 'Nothing waiting. Orders over a cap, or to a payee still on hold, land here.'));
    const list = h('ul', { class: 'holds' });
    for (const p of i.pending) {
      const li = h('li', { class: 'hold', 'data-hold': String(p.id) });
      const out = p.kind === 'swap' ? tokenUnit(p.outToken) : null;
      const what = p.kind === 'swap'
        ? h('p', { class: 'what' }, 'Swap ', h('strong', { class: 'mono' }, fmtAmt(p.amount, u)), ' for ', h('strong', null, out ? out.sym : symbolOf(p.outToken)))
        : h('p', { class: 'what' }, 'Pay ', h('strong', { class: 'mono' }, fmtAmt(p.amount, u)), ' to ', payeeLabel(p.payee, p.to));
      li.append(h('div', { class: 'hold-top' }, h('span', { class: 'hold-id' }, 'Hold #' + p.id), p.created ? h('span', { class: 'muted small', title: isoUTC(p.created) }, fmtAgo(p.created)) : null), what);
      if (p.kind === 'swap') {
        li.append(h('p', { class: 'detail' }, 'At least ', h('span', { class: 'mono' }, out ? fmtAmt(p.minOut, out) : p.minOut.toString() + ' base units'), p.route ? ' · ' + routeView(p.route) : ''));
      }
      li.append(h('p', { class: 'why' }, h('span', { class: 'pill amber' }, 'Held'), ' ', REASONS[p.reason] || p.reason.replace(/-/g, ' ') || 'needs your OK'));
      if (p.memo) li.append(h('p', { class: 'memo' }, '“', p.memo, '”'));
      if (mode) {
        const acts = h('div', { class: 'hold-acts' });
        acts.append(actionRow(spec('Approve', [String(i.id), String(p.id)], 'Approve'), { mode }));
        acts.append(actionRow(spec('Reject', [String(i.id), String(p.id)], 'Reject'), { mode, cls: 'danger', confirm: 'Reject hold #' + p.id + '? The agent’s order is dropped and nothing is paid.' }));
        li.append(acts);
      }
      list.append(li);
    }
    if (i.pending.length) wait.append(list);
    kids.push(wait);

    kids.push(h('section', { class: 'block', 'aria-labelledby': 'limits-h' }, h('h2', { id: 'limits-h' }, 'Limits'), h('div', { class: 'rows' },
      row('Per payment', h('span', { class: 'mono' }, fmtAmt(i.perPayment, u))),
      row('Daily cap', h('span', { class: 'mono' }, fmtAmt(i.dailyCap, u))),
      row('New payee hold', fmtDuration(i.payeeHoldSecs)),
      row('Expires', i.expiresAt ? h('span', { title: isoUTC(i.expiresAt) }, fmtTime(i.expiresAt)) : 'never'),
      row('Your agent', addrNode(i.agent)),
      row('Owner', h('span', null, addrNode(i.owner), state.account && state.account.address === i.owner ? h('span', { class: 'you' }, 'you') : null)))));

    // Payees
    const pay = h('section', { class: 'block', 'aria-labelledby': 'payees-h' }, h('h2', { id: 'payees-h' }, 'Payees', h('span', { class: 'count' }, String(i.payees.length))));
    if (!i.payees.length) pay.append(h('p', { class: 'muted' }, 'No payees yet. The agent can only pay names on this list.'));
    const pl = h('ul', { class: 'payees' });
    const now = nowChain();
    for (const p of i.payees) {
      const usable = p.usableAt <= now;
      const li = h('li', { class: 'payee', 'data-payee': p.name },
        h('div', { class: 'payee-main' }, h('strong', null, p.name), ' ', addrNode(p.addr, 'dim')),
        usable ? h('span', { class: 'pill green' }, 'usable now')
          : h('span', { class: 'pill amber', title: isoUTC(p.usableAt) }, 'on hold until ' + fmtTime(p.usableAt) + ' (in ' + fmtIn(p.usableAt) + ')'));
      if (mode && NAME_RE.test(p.name)) li.append(actionRow(spec('RemovePayee', [String(i.id), p.name], 'Remove'), { mode, cls: 'danger-ghost small', confirm: 'Remove payee ' + p.name + '? Waiting orders to it are refused when approved.' }));
      pl.append(li);
    }
    if (i.payees.length) pay.append(pl);
    kids.push(pay);

    // Swap list
    if (i.token) {
      const sw = h('section', { class: 'block', 'aria-labelledby': 'swap-h' }, h('h2', { id: 'swap-h' }, 'Swap list', h('span', { class: 'count' }, String(i.swapOuts.length))));
      if (!i.swapOuts.length) sw.append(h('p', { class: 'muted' }, 'No swaps allowed. The agent can only pay payees.'));
      const sl = h('ul', { class: 'swaps' });
      for (const o of i.swapOuts) {
        const ou = unitOf(o.token, o.symbol, o.decimals);
        sl.append(h('li', null, h('strong', null, ou.sym === 'GNOT' ? 'wugnot' : ou.sym), h('span', { class: 'mono dim small' }, clip(o.token, 60)),
          h('span', { class: 'slip' }, 'max ' + (o.maxSlipBps / 100).toFixed(2) + '% under quote')));
      }
      if (i.swapOuts.length) sw.append(sl);
      kids.push(sw);
    }
    kids.push(h('div', { class: 'tear', 'aria-hidden': 'true' }));
    el.replaceChildren(...kids);
    renderFresh();
  }

  function modeNote() {
    const i = state.info;
    const box = h('div', { class: 'mode-note', 'data-mode': controlsMode() || 'readonly' });
    if (i.closed) { box.append(h('p', null, 'This tab is closed. Nothing can be paid from it.')); return box; }
    if (state.account) {
      if (state.account.address === i.owner) box.append(h('p', null, h('strong', null, 'You own this tab.'), ' Actions open in Adena for you to sign.'));
      else box.append(h('p', null, h('strong', null, 'Read-only.'), ' Connected as ', addrNode(state.account.address), ', which is ' + (state.account.address === i.agent ? 'this tab’s agent' : 'not the owner') + '. Owner controls are hidden. Switch account in Adena to act.'));
      return box;
    }
    if (state.gnokeyMode) {
      box.append(h('p', null, h('strong', null, 'gnokey mode.'), ' Buttons copy the exact command; run it with the owner’s key. Key name: '),
        h('input', { class: 'keyname', id: 'keyname', value: state.keyName, maxlength: '64', 'aria-label': 'gnokey key name', spellcheck: 'false', autocapitalize: 'off',
          onchange: (e) => { const v = e.target.value.trim(); if (KEYNAME_RE.test(v)) { state.keyName = v; try { localStorage.setItem('bartab.key', v); } catch { /* storage off */ } render(true); } else { e.target.value = state.keyName; toast('Key names use letters, digits, dot, dash, underscore.'); } } }),
        h('button', { type: 'button', class: 'linkbtn', onclick: () => { state.gnokeyMode = false; render(true); } }, 'Leave gnokey mode'));
      return box;
    }
    box.append(h('p', null, h('strong', null, 'Read-only.'), ' Connect the owner’s Adena wallet to act, or '),
      h('button', { type: 'button', class: 'linkbtn', id: 'gnokey-mode', onclick: () => { state.gnokeyMode = true; render(true); } }, 'use gnokey commands'), '.');
    return box;
  }

  function renderSide() {
    const el = $('side');
    const i = state.info;
    if (!i) { el.replaceChildren(); return; }
    const kids = [];
    const mode = controlsMode();
    if (mode) kids.push(controlsCard(mode));
    kids.push(ledgerCard());
    el.replaceChildren(...kids);
  }

  // Owner controls. Form values survive re-renders: they are read from the live inputs, and prefilled only once.
  const formVals = {};
  function field(id, label, props, hint) {
    const val = id in formVals ? formVals[id] : (props.value || '');
    const input = h('input', Object.assign({}, props, { id, value: val, oninput: (e) => { formVals[id] = e.target.value; } }));
    return h('label', { class: 'field', for: id }, h('span', { class: 'lab' }, label), input, hint ? h('span', { class: 'hint' }, hint) : null);
  }
  function formAction(buildSpec, label, mode, extra = {}) {
    // Validates on click; on error shows the reason under the form instead of sending.
    const err = h('p', { class: 'form-err', role: 'alert' });
    const run = (how) => {
      let s;
      try { s = buildSpec(); } catch (e) { err.textContent = e.message; return; }
      err.textContent = '';
      if (how === 'send') send(s); else copyCommand(s);
    };
    const btns = h('div', { class: 'actions' });
    if (mode === 'wallet') {
      btns.append(h('button', { type: 'button', class: 'btn primary', 'data-act': extra.func || label, disabled: !!state.busy, onclick: () => run('send') }, label),
        h('button', { type: 'button', class: 'btn ghost small', 'data-copy': extra.func || label, onclick: () => run('copy') }, 'gnokey'));
    } else {
      btns.append(h('button', { type: 'button', class: 'btn ghost', 'data-copy': extra.func || label, onclick: () => run('copy') }, 'Copy gnokey: ' + label));
    }
    let revealed = null;
    try { const s = buildSpec(); if (state.revealed.has(s.key)) revealed = h('pre', { class: 'cmd', tabindex: '0', 'data-cmd': s.func }, gnokeyCommand(s)); } catch { /* invalid form */ }
    return [btns, err, revealed].filter(Boolean);
  }
  const openDetails = new Set();
  function fold(key, title, ...body) {
    const d = h('details', { class: 'ctl fold', open: openDetails.has(key), 'data-fold': key }, h('summary', null, title), ...body);
    d.addEventListener('toggle', () => { if (d.open) openDetails.add(key); else openDetails.delete(key); });
    return d;
  }
  function controlsCard(mode) {
    const i = state.info;
    const u = i.unit;
    const id = String(i.id);
    const card = h('section', { class: 'card controls', 'aria-labelledby': 'ctl-h' }, h('h2', { id: 'ctl-h' }, 'Owner controls'));

    // Freeze / unfreeze
    const fz = h('div', { class: 'ctl' });
    if (i.frozen) {
      fz.append(h('h3', null, 'The tab is frozen'), h('p', { class: 'hint' }, 'The agent cannot spend. Unfreeze to let it order again.'),
        actionRow(spec('Unfreeze', [id], 'Unfreeze'), { mode }));
    } else {
      fz.append(h('h3', null, 'Freeze'), h('p', { class: 'hint' }, 'Stops all spending at once and cancels the ' + i.pending.length + ' waiting order' + (i.pending.length === 1 ? '' : 's') + '.'),
        actionRow(spec('Freeze', [id], 'Freeze tab'), { mode, cls: 'danger', confirm: 'Freeze tab #' + id + '? The agent cannot spend until you unfreeze it.' }));
    }
    card.append(fz);

    // Caps
    const caps = fold('caps', 'Change caps',
      h('div', { class: 'grid2' },
        field('f-per', 'Per payment (' + u.sym + ')', { inputmode: 'decimal', autocomplete: 'off', value: plainUnits(i.perPayment, u.dec) }),
        field('f-daily', 'Daily cap (' + u.sym + ')', { inputmode: 'decimal', autocomplete: 'off', value: plainUnits(i.dailyCap, u.dec) })));
    caps.append(...formAction(() => {
      const per = parseUnits(val('f-per'), u.dec, 'Per payment');
      const daily = parseUnits(val('f-daily'), u.dec, 'Daily cap');
      if (per > daily) throw new Error('The per-payment cap cannot be above the daily cap.');
      return spec('SetCaps', [id, per.toString(), daily.toString()], 'Save caps');
    }, 'Save caps', mode, { func: 'SetCaps' }));
    card.append(caps);

    // Payee hold
    const hold = fold('hold', 'Change the new payee hold',
      h('p', { class: 'hint' }, 'How long a new or changed payee address waits before the agent can pay it without you. Now: ' + fmtDuration(i.payeeHoldSecs) + '.'),
      h('div', { class: 'grid2' },
        field('f-hold', 'Hours (0 to 720)', { inputmode: 'decimal', autocomplete: 'off', value: String(Math.round((i.payeeHoldSecs / 3600) * 100) / 100) })));
    hold.append(...formAction(() => {
      const hrs = val('f-hold').trim();
      if (!/^\d{1,3}(\.\d{1,2})?$/.test(hrs)) throw new Error('Hours: a number like 24 or 0.5');
      const secs = Math.round(Number(hrs) * 3600);
      if (secs < 0 || secs > MAX_HOLD_SECS) throw new Error('Hours: 0 to 720 (30 days)');
      return spec('SetPayeeHold', [id, String(secs)], 'Save hold');
    }, 'Save hold', mode, { func: 'SetPayeeHold' }));
    card.append(hold);

    // Payee
    const pay = fold('payee', 'Add or change a payee',
      h('p', { class: 'hint' }, 'A new or changed address waits ' + fmtDuration(i.payeeHoldSecs) + ' before the agent can pay it without you.'),
      h('div', { class: 'grid2' },
        field('f-pname', 'Name (a-z, 0-9, - _)', { autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', maxlength: '32', placeholder: 'coffee' }),
        field('f-paddr', 'Address', { autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', maxlength: '40', placeholder: 'g1…', class: 'mono' })));
    pay.append(...formAction(() => {
      const name = val('f-pname').trim();
      const addr = val('f-paddr').trim();
      if (!NAME_RE.test(name)) throw new Error('Name: 1 to 32 characters, a-z, 0-9, - and _ only.');
      if (!ADDR_RE.test(addr)) throw new Error('Address: a g1 address, 40 characters.');
      return spec('SetPayee', [id, name, addr], 'Save payee');
    }, 'Save payee', mode, { func: 'SetPayee' }));
    card.append(pay);
    return card;
  }
  function val(id) { const el = document.getElementById(id); const v = el ? el.value : (formVals[id] || ''); formVals[id] = v; return v; }

  function ledgerCard() {
    const i = state.info;
    const u = i.unit;
    const card = h('section', { class: 'card ledger', 'aria-labelledby': 'ledger-h' }, h('h2', { id: 'ledger-h' }, 'Ledger', h('span', { class: 'muted small' }, ' newest first')));
    if (!i.ledger.length) { card.append(h('p', { class: 'muted' }, 'No entries yet.')); return card; }
    const ol = h('ol', { class: 'entries' });
    for (const e of i.ledger) {
      const d = decisionView(e.decision);
      const head = h('div', { class: 'e-top' }, h('span', { class: 'e-act' }, ACTIONS[e.action] || e.action || 'entry'), h('span', { class: 'pill ' + d.cls }, d.label));
      const body = h('p', { class: 'e-body' });
      if (e.amount !== 0n) body.append(h('span', { class: 'mono amt' }, fmtAmt(e.amount, u)));
      if (e.to) {
        if (e.action === 'open') body.append(' for agent ', addrNode(e.to));
        else if (e.action !== 'payee' || !e.note) body.append(e.amount !== 0n ? ' → ' : '', payeeLabel(e.payee, e.to));
        else body.append(addrNode(e.to));
      }
      if (d.why) body.append(h('span', { class: 'why' }, (body.childNodes.length ? ' · ' : '') + d.why));
      let note = e.note;
      if (e.action === 'caps') { const m = /^(\d{1,19})\/(\d{1,19})$/.exec(note); if (m) note = 'per payment ' + fmtAmt(BigInt(m[1]), u) + ', daily ' + fmtAmt(BigInt(m[2]), u); }
      if (e.action === 'payeehold') { const m = /^(\d{1,9}) s\b/.exec(note); if (m) note = fmtDuration(Number(m[1])) + ' for new or changed payees'; }
      const li = h('li', { class: 'entry ' + d.cls, 'data-seq': String(e.seq) }, head, body.childNodes.length ? body : null,
        note ? h('p', { class: 'e-note' }, note) : null,
        h('p', { class: 'e-meta' }, h('span', { class: 'mono' }, '#' + e.seq), ' · ', h('span', { title: isoUTC(e.time) }, fmtTime(e.time)), ' · by ',
          e.actor === i.owner ? 'owner' : e.actor === i.agent ? 'agent' : addrNode(e.actor)));
      ol.append(li);
    }
    card.append(ol);
    return card;
  }

  // ---------- Open a tab
  const TOKENS = [
    { key: 'gno.land/r/gnoswap/gns.GNS', label: 'GNS', dec: 6 },
    { key: WUGNOT_KEY, label: 'GNOT (as wugnot)', dec: 6 },
  ];
  function renderOpenTab() {
    const el = $('open-tab');
    const tokSel = h('select', { id: 'o-token', 'aria-label': 'Token' }, TOKENS.map((t, n) => h('option', { value: String(n) }, t.label + ' · ' + t.key)), h('option', { value: 'custom' }, 'Another GRC20 token…'));
    const custom = h('div', { class: 'grid2', id: 'o-custom', hidden: true },
      h('label', { class: 'field', for: 'o-key' }, h('span', { class: 'lab' }, 'Token registry key'), h('input', { id: 'o-key', class: 'mono', autocomplete: 'off', spellcheck: 'false', autocapitalize: 'off', placeholder: 'gno.land/r/ns/token.SYM' })),
      h('label', { class: 'field', for: 'o-dec' }, h('span', { class: 'lab' }, 'Decimals'), h('input', { id: 'o-dec', inputmode: 'numeric', value: '6', autocomplete: 'off' })));
    const inp = (id, label, props = {}, hint) => h('label', { class: 'field', for: id }, h('span', { class: 'lab' }, label), h('input', Object.assign({ id, autocomplete: 'off' }, props)), hint ? h('span', { class: 'hint' }, hint) : null);
    const out = h('div', { class: 'open-out', id: 'o-out', 'aria-live': 'polite' });
    const form = h('div', { class: 'open-form' },
      h('label', { class: 'field', for: 'o-token' }, h('span', { class: 'lab' }, 'Token'), tokSel), custom,
      h('div', { class: 'grid2' },
        inp('o-amount', 'Amount to put on the tab', { inputmode: 'decimal', placeholder: 'e.g. 10' }),
        inp('o-agent', 'Your agent’s address', { class: 'mono', spellcheck: 'false', autocapitalize: 'off', maxlength: '40', placeholder: 'g1…' })),
      h('div', { class: 'grid2' },
        inp('o-per', 'Per-payment cap', { inputmode: 'decimal', placeholder: 'e.g. 1' }),
        inp('o-daily', 'Daily cap', { inputmode: 'decimal', placeholder: 'e.g. 3' })),
      h('div', { class: 'grid2' },
        inp('o-hold', 'New payee hold (hours)', { inputmode: 'decimal', value: '24' }),
        inp('o-exp', 'Expires (optional, your time)', { type: 'datetime-local' }, 'Leave empty for a tab that never expires.')),
      h('button', { type: 'button', class: 'btn primary', id: 'o-build', onclick: () => buildOpen() }, 'Prepare the two steps'), out);
    tokSel.addEventListener('change', () => { custom.hidden = tokSel.value !== 'custom'; out.replaceChildren(); });
    el.replaceChildren(
      h('h2', { id: 'open-title' }, 'Open a new tab'),
      h('p', { class: 'muted' }, 'Fund a tab with a GRC20 token and name the address your agent signs with. You become its owner. Amounts are in whole tokens; the page converts them to base units.'),
      form);
  }
  async function buildOpen() {
    const out = $('o-out');
    const v = (id) => ($(id) ? $(id).value : '');
    let token, dec;
    try {
      if (v('o-token') === 'custom') {
        token = v('o-key').trim();
        if (!TOKEN_KEY_RE.test(token)) throw new Error('Token key: like gno.land/r/ns/token.SYM');
        dec = Number(parseIntStrict(v('o-dec'), 'Decimals', 0, 18));
        if (isWugnot(token)) dec = 6;
      } else {
        const t = TOKENS[Number(v('o-token'))];
        if (!t) throw new Error('Pick a token');
        token = t.key; dec = t.dec;
      }
      const amount = parseUnits(v('o-amount'), dec, 'Amount', { allowZero: false });
      const agent = v('o-agent').trim();
      if (!ADDR_RE.test(agent)) throw new Error('Agent address: a g1 address, 40 characters.');
      if (state.account && agent === state.account.address) throw new Error('The agent must be a different address from yours.');
      const per = parseUnits(v('o-per'), dec, 'Per-payment cap');
      const daily = parseUnits(v('o-daily'), dec, 'Daily cap');
      if (per > daily) throw new Error('The per-payment cap cannot be above the daily cap.');
      const hrs = v('o-hold').trim();
      if (!/^\d{1,3}(\.\d{1,2})?$/.test(hrs) || Number(hrs) * 3600 > MAX_HOLD_SECS) throw new Error('Payee hold: 0 to 720 hours.');
      const holdSecs = Math.round(Number(hrs) * 3600);
      let exp = 0;
      if (v('o-exp')) {
        const t = Date.parse(v('o-exp'));
        if (!Number.isFinite(t)) throw new Error('Expiry: not a valid date.');
        exp = Math.floor(t / 1000);
        if (exp <= Math.floor(Date.now() / 1000)) throw new Error('Expiry: pick a time in the future.');
      }
      const realm = await realmAddress(state.pkg);
      if (!ADDR_RE.test(realm)) throw new Error('Could not work out the realm address in this browser.');
      const tokenRealm = token.slice(0, token.lastIndexOf('.'));
      const approve = spec('Approve', [realm, amount.toString()], 'Approve the realm', tokenRealm);
      const open = spec('OpenTokenTab', [token, amount.toString(), agent, per.toString(), daily.toString(), String(holdSecs), String(exp)], 'Open the tab');
      const step = (n, title, text, s) => {
        const box = h('div', { class: 'step' }, h('h3', null, h('span', { class: 'stepn' }, String(n)), title), h('p', { class: 'hint' }, text));
        const acts = h('div', { class: 'actions' });
        if (state.account && adena()) acts.append(h('button', { type: 'button', class: 'btn primary', 'data-act': s.func, onclick: () => send(s, { ownerOnly: false }) }, s.label + ' in Adena'));
        acts.append(h('button', { type: 'button', class: 'btn ghost', 'data-copy': s.func, onclick: async () => { let c = false; try { await navigator.clipboard.writeText(gnokeyCommand(s)); c = true; } catch { /* no clipboard */ } toast(c ? 'gnokey command copied.' : 'Select the command and copy it.'); } }, 'Copy gnokey command'));
        box.append(acts, h('pre', { class: 'cmd', tabindex: '0', 'data-cmd': s.func }, gnokeyCommand(s)));
        return box;
      };
      const kids = [
        step(1, 'Let the realm take the tokens', 'On the token’s own realm, approve the Bar Tab realm (' + realm + ') for ' + fmtUnits(amount, dec) + ' ' + (isWugnot(token) ? 'GNOT of wugnot' : symbolOf(token)) + '. The tab pulls exactly this amount when it opens.', approve),
        step(2, 'Open the tab', 'You become the owner. The agent can only order within the caps; anything else waits for you here.', open),
      ];
      if (isWugnot(token)) kids.unshift(h('p', { class: 'hint' }, 'No wugnot yet? Wrap GNOT first: gnokey maketx call -pkgpath gno.land/r/gnoland/wugnot -func Deposit -send ' + amount.toString() + 'ugnot …'));
      out.replaceChildren(...kids);
    } catch (e) {
      out.replaceChildren(h('p', { class: 'form-err', role: 'alert' }, e.message));
    }
  }

  // ---------- URL, init
  function updateURL() {
    const q = new URLSearchParams();
    if (state.pkg !== DEFAULT_PKG) q.set('pkg', state.pkg);
    q.set('tab', String(state.tabId));
    try { history.replaceState(null, '', '?' + q.toString()); } catch { /* file:// or sandbox */ }
  }
  function manualRefresh() {
    if (Date.now() - lastManual < 2000) return;
    lastManual = Date.now();
    refresh().then(schedule);
  }
  function init() {
    const q = new URLSearchParams(location.search);
    const pkg = (q.get('pkg') || '').trim();
    if (pkg) {
      if (PKG_RE.test(pkg) && pkg.length <= 200) state.pkg = pkg;
      else showBanner('The realm path in the link is not valid; showing the default Bar Tab realm.', 'warn');
    }
    const tab = (q.get('tab') || '').trim();
    if (tab) {
      if (/^\d{1,6}$/.test(tab) && Number(tab) >= 1) state.tabId = Number(tab);
      else showBanner('The tab number in the link is not valid; showing tab 1.', 'warn');
    }
    try { const k = localStorage.getItem('bartab.key'); if (k && KEYNAME_RE.test(k)) state.keyName = k; } catch { /* storage off */ }
    $('realm-line').textContent = 'Realm: ' + state.pkg;
    renderOpenTab();
    render(true);
    refresh().then(schedule);
    setInterval(() => { if (!document.hidden) renderFresh(); }, 5000);
    // Adena injects itself after load in some browsers: reconnect silently only if the site is already approved.
    setTimeout(async () => {
      const w = adena();
      if (!w || state.account) return;
      try { const r = await w.GetAccount(); if (ok(r) && r.data && ADDR_RE.test(String(r.data.address || ''))) { state.account = { address: r.data.address }; state.network = String(r.data.chainId || ''); render(true); } } catch { /* not connected */ }
    }, 400);
  }
  // Test hook: pure helpers and a read-only query, nothing that can act.
  window.__bartab = Object.freeze({ qeval: (pkg, expr) => (PKG_RE.test(pkg) && /^[A-Za-z]+\(\d{0,6}\)$/.test(expr) ? qeval(pkg, expr) : Promise.reject(new Error('read-only helper: bad input'))), parseGoResult, goUnquote, fmtUnits, parseUnits, realmAddress, bech32, gnokeyCommand: (s) => gnokeyCommand(s), spec });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
