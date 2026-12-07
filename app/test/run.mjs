// End-to-end test of the Bar Tab owner app with a stubbed RPC and a stubbed Adena wallet.
// Run: node app/test/run.mjs   (needs the playwright package on NODE_PATH; set PLAYWRIGHT_BROWSERS_PATH if your browsers live elsewhere)
// Serves app/ on 127.0.0.1:8891 (or the next free port up to 8899 if 8891 is busy).
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const HERE = path.dirname(fileURLToPath(import.meta.url));
const APP = path.resolve(HERE, '..');
const SHOTS = path.join(HERE, 'shots');
const FIXTURE = JSON.parse(fs.readFileSync(path.join(HERE, 'fixture-tabinfo.json'), 'utf8'));
const PKG = 'gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv5';
const OWNER = FIXTURE.owner;
const VIEWER = 'g1c2a78wrk0lqln7u0zvz6xs6jevxehgygcz8ha5';
const RPC_HOST = 'rpc.onyx.testnets.gno.land';
const TAIL = '-broadcast -chainid onyx-1 -remote https://rpc.onyx.testnets.gno.land:443';

// ---------- static server (app/ only, no traversal)
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.png': 'image/png' };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x');
  let p = decodeURIComponent(u.pathname);
  if (p.endsWith('/')) p += 'index.html';
  const file = path.resolve(APP, '.' + p);
  if (!file.startsWith(APP + path.sep) || !fs.existsSync(file) || fs.lstatSync(file).isSymbolicLink() || !fs.statSync(file).isFile()) {
    res.writeHead(404); res.end('not found'); return;
  }
  res.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream', 'cache-control': 'no-store' });
  fs.createReadStream(file).pipe(res);
});
async function listen() {
  for (let port = 8891; port <= 8899; port++) {
    if (port === 8787 || port === 5901) continue;
    const okPort = await new Promise((resolve) => {
      server.once('error', () => resolve(false));
      server.listen(port, '127.0.0.1', () => resolve(true));
    });
    if (okPort) return port;
  }
  throw new Error('no free port in 8891..8899');
}

// ---------- helpers
const goQuote = (s) => JSON.stringify(s); // Go and JSON share the escapes the realm output uses (\" \\ \n \t \uXXXX)
function bech32(hrp, bytes) {
  const CH = 'qpzry9x8gf2tvdw0s3jn54khce6mua7l', G = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3];
  const pm = (v) => { let c = 1; for (const x of v) { const b = c >>> 25; c = ((c & 0x1ffffff) << 5) ^ x; for (let i = 0; i < 5; i++) if ((b >>> i) & 1) c ^= G[i]; } return c >>> 0; };
  const d = []; let acc = 0, bits = 0;
  for (const b of bytes) { acc = ((acc << 8) | b) & 0xffff; bits += 8; while (bits >= 5) { bits -= 5; d.push((acc >>> bits) & 31); } }
  if (bits) d.push((acc << (5 - bits)) & 31);
  const e = [...hrp].map((c) => c.charCodeAt(0) >> 5).concat([0], [...hrp].map((c) => c.charCodeAt(0) & 31));
  const p = (pm(e.concat(d, [0, 0, 0, 0, 0, 0])) ^ 1) >>> 0;
  return hrp + '1' + d.concat([0, 1, 2, 3, 4, 5].map((i) => Math.floor(p / 2 ** (5 * (5 - i))) & 31)).map((x) => CH[x]).join('');
}
const realmAddr = (pkg) => bech32('g', crypto.createHash('sha256').update('pkgPath:' + pkg).digest().subarray(0, 20));
assert.equal(realmAddr('gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv4'), 'g14lv3p6u6tf0vh77wrvarct8luadcchzf425tqz', 'node realm-address helper matches the address the live v4 realm prints');

let passed = 0;
const results = [];
async function test(name, fn) {
  try { await fn(); passed++; results.push('PASS ' + name); console.log('PASS', name); }
  catch (e) { results.push('FAIL ' + name + ': ' + e.message); console.log('FAIL', name, '\n', e.stack); process.exitCode = 1; }
}

// newPage: a fresh context with the RPC stubbed, all other outside traffic blocked, Adena + clipboard stubbed.
async function newPage(browser, base, { info = FIXTURE, adena = null, tabInfoError = null, viewport = { width: 390, height: 844 } } = {}) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: viewport.width < 500 ? 2 : 1, locale: 'en-GB', timezoneId: 'UTC' });
  const page = await ctx.newPage();
  const log = { rpc: [], blocked: [], console: [], dialogs: 0, tabInfoCalls: 0 };
  page.on('console', (m) => { if (m.type() === 'error' || /Content Security Policy|Refused to/i.test(m.text())) log.console.push(m.text()); });
  page.on('pageerror', (e) => log.console.push('pageerror: ' + e.message));
  page.on('dialog', (d) => { log.dialogs++; d.dismiss(); });
  await ctx.route('**/*', async (route) => {
    const u = new URL(route.request().url());
    if (u.hostname === '127.0.0.1') return route.continue();
    if (u.hostname === RPC_HOST && u.pathname === '/abci_query') {
      const pathParam = u.searchParams.get('path');
      const data = (u.searchParams.get('data') || '').replace(/^"|"$/g, '');
      const expr = Buffer.from(data, 'base64').toString('utf8');
      log.rpc.push({ path: pathParam, expr });
      const respond = (b64, err = null, logText = '') => route.fulfill({
        status: 200, headers: { 'content-type': 'application/json', 'access-control-allow-origin': '*' },
        body: JSON.stringify({ jsonrpc: '2.0', id: '', result: { response: { ResponseBase: { Error: err, Data: b64, Events: null, Log: logText, Info: '' }, Key: null, Value: null, Proof: null, Height: '0' } } }),
      });
      if (pathParam !== '"vm/qeval"' || !expr.startsWith(PKG + '.')) return respond(null, { msg: 'unknown' }, 'unexpected query ' + expr);
      const call = expr.slice(PKG.length + 1);
      if (call === 'TabCount()') return respond(Buffer.from('(3 int)').toString('base64'));
      if (/^TabInfo\(\d+\)$/.test(call)) {
        log.tabInfoCalls++;
        if (tabInfoError) return respond(null, { '@type': '/std.InternalError' }, tabInfoError);
        return respond(Buffer.from('(' + goQuote(JSON.stringify(info)) + ' string)', 'utf8').toString('base64'));
      }
      return respond(null, { msg: 'unknown' }, 'unknown expr ' + call);
    }
    log.blocked.push(u.href);
    return route.abort();
  });
  await page.addInitScript(({ adena }) => {
    window.__rec = { calls: [], clip: [] };
    try {
      Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (t) => { window.__rec.clip.push(String(t)); } } });
    } catch (e) { /* ignore */ }
    window.alert = () => { window.__rec.alerted = true; };
    if (adena) {
      let chain = adena.chainId || 'onyx-1';
      let switchFails = adena.unaddedFirst ? 1 : 0;
      const r = (type, data = {}) => ({ code: 0, status: 'success', type, message: '', data });
      const rec = (name, args) => window.__rec.calls.push({ name, args: JSON.parse(JSON.stringify(args)) });
      window.adena = {
        version: 'stub',
        AddEstablish: async (...a) => { rec('AddEstablish', a); return r('CONNECTION_SUCCESS'); },
        GetAccount: async () => { rec('GetAccount', []); return r('GET_ACCOUNT', { address: adena.address, chainId: chain, status: 'ACTIVE', coins: '1ugnot' }); },
        GetNetwork: async () => { rec('GetNetwork', []); return r('GET_NETWORK', { chainId: chain }); },
        SwitchNetwork: async (...a) => {
          rec('SwitchNetwork', a);
          if (switchFails > 0) { switchFails--; return { code: 4001, status: 'failure', type: 'UNADDED_NETWORK', message: 'The network has not been added on Adena.', data: {} }; }
          chain = a[0]; return r('SWITCH_NETWORK_SUCCESS', { chainId: a[0] });
        },
        AddNetwork: async (...a) => { rec('AddNetwork', a); return r('ADD_NETWORK_SUCCESS', a[0]); },
        DoContract: async (...a) => { rec('DoContract', a); return r('TRANSACTION_SUCCESS', { height: '4027', hash: 'x' }); },
        On: (...a) => { rec('On', [a[0]]); },
      };
    }
  }, { adena });
  return { ctx, page, log };
}
const calls = (page, name) => page.evaluate((n) => window.__rec.calls.filter((c) => c.name === n).map((c) => c.args), name);
const visible = (page) => page.evaluate(() => document.body.innerText);
function rawLeaks(text) {
  // raw base-unit amounts from the fixture that must never be visible as such
  return ['10428515', '4000000', '2500000', '2000000', '14928515', '3940000', '6000000', '3000000', '4500000', '500000'].filter((n) => new RegExp('(^|[^0-9.,])' + n + '([^0-9]|$)').test(text));
}
function expectedMsg(func, args, gasWanted, gasFee, caller = OWNER, pkg = PKG) {
  return [{ messages: [{ type: '/vm.m_call', value: { caller, send: '', pkg_path: pkg, func, args } }], gasFee, gasWanted, networkInfo: { chainId: 'onyx-1', rpcUrl: 'https://rpc.onyx.testnets.gno.land:443' } }];
}

const port = await listen();
const BASE = `http://127.0.0.1:${port}/`;
console.log('serving app/ at', BASE);
fs.mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();

try {
  await test('positive controls: the XSS and raw-unit detectors fire on a planted bad case', async () => {
    const { ctx, page } = await newPage(browser, BASE);
    await page.setContent('<div id="x"></div>');
    const fired = await page.evaluate((note) => { document.getElementById('x').innerHTML = note; return document.querySelectorAll('img').length; }, FIXTURE.ledger[1].note);
    assert.equal(fired, 1, 'innerHTML with the planted note creates an <img>: the detector can see an injection');
    assert.deepEqual(rawLeaks('Balance 10428515 GNS'), ['10428515'], 'raw-unit detector flags a raw amount');
    assert.deepEqual(rawLeaks('Balance 10.428515 GNS'), [], 'raw-unit detector passes the formatted amount');
    await ctx.close();
  });

  await test('Go string literal decoding (escapes, \\x, octal, \\u, UTF-8) and result shapes', async () => {
    const { ctx, page, log } = await newPage(browser, BASE);
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('[data-balance]');
    const r = await page.evaluate(() => {
      const B = window.__bartab;
      const s = String.raw`("a\"b\\c\n\té\x41\101 ☕" string)`;
      return { s: B.parseGoResult(s).value, n: B.parseGoResult('(2 int)').value.toString(), bad: (() => { try { B.parseGoResult('("oops'); return 'no error'; } catch (e) { return 'error'; } })() };
    });
    assert.equal(r.s, 'a"b\\c\n\téAA ☕');
    assert.equal(r.n, '2');
    assert.equal(r.bad, 'error');
    assert.equal(log.console.length, 0, 'console errors: ' + log.console.join(' | '));
    await ctx.close();
  });

  await test('read-only view: human units, pending list, payees, swap list, ledger, no controls, note escaped', async () => {
    const { ctx, page, log } = await newPage(browser, BASE);
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('[data-balance]');
    const text = await visible(page);
    assert.match(text, /10\.428515 GNS/);
    assert.deepEqual(rawLeaks(text), [], 'raw base units visible: ' + rawLeaks(text));
    assert.match(text, /4\.5 \/ 6 GNS/);
    assert.match(text, /Per payment\s+3 GNS/);
    assert.match(text, /New payee hold\s+24 h/);
    assert.equal(await page.locator('li.hold').count(), 2);
    const h1 = await page.locator('li.hold[data-hold="1"]').innerText();
    assert.match(h1, /Swap 4 GNS for tUSD/);
    assert.match(h1, /At least 3\.94 tUSD/);
    assert.match(h1, /GNS → wugnot → tUSD · 2 pools \(0\.3%, 0\.05%\)/);
    assert.match(h1, /over the per-payment cap/);
    const h2 = await page.locator('li.hold[data-hold="2"]').innerText();
    assert.match(h2, /Pay 2 GNS to bakery/);
    assert.match(h2, /over the daily cap/);
    assert.match(h2, /café ☕/);
    assert.match(await page.locator('li.payee[data-payee="gnoswap"]').innerText(), /usable now/);
    assert.match(await page.locator('li.payee[data-payee="coffee"]').innerText(), /on hold until .+\(in 23 h/);
    assert.match(text, /tUSD/);
    assert.match(text, /max 1\.00% under quote/);
    assert.equal(await page.locator('li.entry').count(), 9);
    const e8 = await page.locator('li.entry[data-seq="8"]').innerText();
    assert.match(e8, /Refused/);
    assert.match(e8, /not a payee/);
    assert.ok(e8.includes('<img src=x onerror=alert(1)>'), 'malicious note shown as text');
    assert.equal(await page.locator('img').count(), 0, 'no <img> element was created');
    assert.equal(log.dialogs, 0);
    assert.equal(await page.evaluate(() => !!window.__rec.alerted), false);
    assert.match(await page.locator('li.entry[data-seq="2"]').innerText(), /per payment 3 GNS, daily 6 GNS/);
    assert.match(await page.locator('li.entry[data-seq="4"]').innerText(), /Paid/);
    assert.equal(await page.locator('[data-act]').count(), 0, 'no action buttons without the owner');
    assert.equal(await page.locator('#receipt [data-copy], #side [data-copy]').count(), 0, 'no gnokey buttons by default');
    assert.match(text, /Read-only\./);
    assert.deepEqual(log.blocked, [], 'no request outside the app and the RPC');
    assert.equal(log.console.length, 0, 'console errors: ' + log.console.join(' | '));
    assert.ok(log.rpc.every((q) => q.path === '"vm/qeval"'));
    await page.screenshot({ path: path.join(SHOTS, 'readonly-390.png'), fullPage: true });
    await ctx.close();
  });

  await test('owner: Approve sends exactly the expected DoContract message', async () => {
    const { ctx, page, log } = await newPage(browser, BASE, { adena: { address: OWNER } });
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('li.hold[data-hold="1"] [data-act="Approve"]');
    assert.equal(await page.locator('[data-act="Approve"]').count(), 2);
    await page.locator('li.hold[data-hold="1"] [data-act="Approve"]').click();
    await page.waitForFunction(() => window.__rec.calls.some((c) => c.name === 'DoContract'));
    const dc = await calls(page, 'DoContract');
    assert.equal(dc.length, 1);
    assert.deepEqual(dc[0], expectedMsg('Approve', ['1', '1'], 250000000, 500000));
    assert.equal((await calls(page, 'SwitchNetwork')).length, 0, 'already on onyx-1: no switch');
    assert.equal(log.console.length, 0, 'console errors: ' + log.console.join(' | '));
    await ctx.close();
  });

  await test('owner: Reject, Freeze and RemovePayee need an inline confirm; then send the right call', async () => {
    const { ctx, page } = await newPage(browser, BASE, { adena: { address: OWNER } });
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('li.hold[data-hold="2"] [data-act="Reject"]');
    await page.locator('li.hold[data-hold="2"] [data-act="Reject"]').click();
    assert.equal((await calls(page, 'DoContract')).length, 0, 'first click only asks');
    assert.match(await page.locator('li.hold[data-hold="2"] .confirming').innerText(), /Reject hold #2\?/);
    await page.locator('li.hold[data-hold="2"] [data-confirm="Reject"]').click();
    await page.waitForFunction(() => window.__rec.calls.filter((c) => c.name === 'DoContract').length === 1);
    assert.deepEqual((await calls(page, 'DoContract'))[0], expectedMsg('Reject', ['1', '2'], 20000000, 100000));

    await page.locator('[data-act="Freeze"]').click();
    assert.equal((await calls(page, 'DoContract')).length, 1);
    await page.locator('.confirming button', { hasText: 'Cancel' }).click();
    assert.equal(await page.locator('.confirming').count(), 0, 'cancel closes the confirm');
    await page.locator('[data-act="Freeze"]').click();
    await page.locator('[data-confirm="Freeze"]').click();
    await page.waitForFunction(() => window.__rec.calls.filter((c) => c.name === 'DoContract').length === 2);
    assert.deepEqual((await calls(page, 'DoContract'))[1], expectedMsg('Freeze', ['1'], 20000000, 100000));

    await page.locator('li.payee[data-payee="coffee"] [data-act="RemovePayee"]').click();
    await page.locator('li.payee[data-payee="coffee"] [data-confirm="RemovePayee"]').click();
    await page.waitForFunction(() => window.__rec.calls.filter((c) => c.name === 'DoContract').length === 3);
    assert.deepEqual((await calls(page, 'DoContract'))[2], expectedMsg('RemovePayee', ['1', 'coffee'], 20000000, 100000));
    await ctx.close();
  });

  await test('owner: SetCaps / SetPayeeHold / SetPayee validate input and send base units', async () => {
    const { ctx, page } = await newPage(browser, BASE, { adena: { address: OWNER }, viewport: { width: 1280, height: 800 } });
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('.controls');
    assert.equal(await page.locator('#f-per').isVisible(), false, 'forms start folded');
    for (const k of ['caps', 'hold', 'payee']) await page.locator(`[data-fold="${k}"] summary`).click();
    assert.equal(await page.inputValue('#f-per'), '3');
    await page.fill('#f-per', '8');
    await page.fill('#f-daily', '7');
    await page.locator('[data-act="SetCaps"]').click();
    assert.match(await page.locator('.controls .form-err').first().innerText(), /above the daily cap/);
    await page.fill('#f-per', '2.5');
    await page.fill('#f-daily', 'abc');
    await page.locator('[data-act="SetCaps"]').click();
    assert.match(await page.locator('.controls .form-err').first().innerText(), /digits/);
    assert.equal((await calls(page, 'DoContract')).length, 0, 'bad input sends nothing');
    await page.fill('#f-daily', '7.000001');
    await page.locator('[data-act="SetCaps"]').click();
    await page.waitForFunction(() => window.__rec.calls.some((c) => c.name === 'DoContract'));
    assert.deepEqual((await calls(page, 'DoContract'))[0], expectedMsg('SetCaps', ['1', '2500000', '7000001'], 20000000, 100000));

    await page.fill('#f-hold', '1.5');
    await page.locator('[data-act="SetPayeeHold"]').click();
    await page.waitForFunction(() => window.__rec.calls.filter((c) => c.name === 'DoContract').length === 2);
    assert.deepEqual((await calls(page, 'DoContract'))[1], expectedMsg('SetPayeeHold', ['1', '5400'], 20000000, 100000));

    await page.fill('#f-pname', 'Tea Shop');
    await page.fill('#f-paddr', 'g1notanaddress');
    await page.locator('[data-act="SetPayee"]').click();
    assert.match(await page.locator('.controls .form-err').nth(2).innerText(), /Name/);
    await page.fill('#f-pname', 'tea-shop');
    await page.locator('[data-act="SetPayee"]').click();
    assert.match(await page.locator('.controls .form-err').nth(2).innerText(), /Address/);
    await page.fill('#f-paddr', VIEWER);
    await page.locator('[data-act="SetPayee"]').click();
    await page.waitForFunction(() => window.__rec.calls.filter((c) => c.name === 'DoContract').length === 3);
    assert.deepEqual((await calls(page, 'DoContract'))[2], expectedMsg('SetPayee', ['1', 'tea-shop', VIEWER], 20000000, 100000));
    await ctx.close();
  });

  await test('gnokey copy text is exact (Approve with its own gas, SetCaps)', async () => {
    const { ctx, page } = await newPage(browser, BASE, { adena: { address: OWNER } });
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('li.hold[data-hold="1"] [data-copy="Approve"]');
    await page.locator('li.hold[data-hold="1"] [data-copy="Approve"]').click();
    const want = `gnokey maketx call -pkgpath ${PKG} -func Approve -args 1 -args 1 -gas-fee 500000ugnot -gas-wanted 250000000 ${TAIL} owner`;
    await page.waitForFunction(() => window.__rec.clip.length === 1);
    assert.equal((await page.evaluate(() => window.__rec.clip))[0], want);
    assert.equal(await page.locator('li.hold[data-hold="1"] pre[data-cmd="Approve"]').innerText(), want);
    assert.equal((await calls(page, 'DoContract')).length, 0, 'copy never sends');
    await ctx.close();
  });

  await test('non-owner wallet sees no controls', async () => {
    const { ctx, page } = await newPage(browser, BASE, { adena: { address: VIEWER } });
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('[data-balance]');
    await page.waitForFunction(() => /Connected as/.test(document.body.innerText));
    assert.equal(await page.locator('[data-act]').count(), 0);
    assert.equal(await page.locator('#receipt [data-copy], #side [data-copy]').count(), 0);
    assert.equal(await page.locator('.controls').count(), 0);
    assert.equal(await page.locator('#gnokey-mode').count(), 0);
    assert.match(await visible(page), /Owner controls are hidden/);
    await page.screenshot({ path: path.join(SHOTS, 'viewer-390.png') });
    await ctx.close();
  });

  await test('positive control for the owner gate: the same page with the owner address does show controls', async () => {
    const { ctx, page } = await newPage(browser, BASE, { adena: { address: OWNER } });
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('.controls');
    assert.ok((await page.locator('[data-act]').count()) >= 6);
    await ctx.close();
  });

  await test('gnokey mode without a wallet: copy-only controls, exact command', async () => {
    const { ctx, page } = await newPage(browser, BASE);
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('#gnokey-mode');
    await page.locator('#gnokey-mode').click();
    assert.equal(await page.locator('[data-act]').count(), 0);
    await page.fill('#keyname', 'barkeep');
    await page.locator('#keyname').press('Enter');
    await page.locator('#keyname').blur();
    await page.locator('li.hold[data-hold="2"] [data-copy="Reject"]').click(); // asks first (destructive)
    await page.locator('li.hold[data-hold="2"] [data-confirm="Reject"]').click();
    await page.waitForFunction(() => window.__rec.clip.length === 1);
    assert.equal((await page.evaluate(() => window.__rec.clip))[0], `gnokey maketx call -pkgpath ${PKG} -func Reject -args 1 -args 2 -gas-fee 100000ugnot -gas-wanted 20000000 ${TAIL} barkeep`);
    await page.screenshot({ path: path.join(SHOTS, 'gnokey-390.png'), fullPage: true });
    await ctx.close();
  });

  await test('network: wallet on another chain gets AddNetwork + SwitchNetwork before DoContract', async () => {
    const { ctx, page } = await newPage(browser, BASE, { adena: { address: OWNER, chainId: 'test5', unaddedFirst: true } });
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('li.hold[data-hold="1"] [data-act="Approve"]');
    await page.locator('li.hold[data-hold="1"] [data-act="Approve"]').click();
    await page.waitForFunction(() => window.__rec.calls.some((c) => c.name === 'DoContract'));
    const order = await page.evaluate(() => window.__rec.calls.map((c) => c.name).filter((n) => /Switch|Add|DoContract/.test(n)));
    assert.deepEqual(order, ['SwitchNetwork', 'AddNetwork', 'SwitchNetwork', 'DoContract']);
    assert.deepEqual((await calls(page, 'AddNetwork'))[0], [{ chainId: 'onyx-1', chainName: 'Gno.land testnet (onyx-1)', rpcUrl: 'https://rpc.onyx.testnets.gno.land:443' }]);
    await ctx.close();
  });

  await test('connect button: AddEstablish("Bar Tab") then GetAccount', async () => {
    const { ctx, page } = await newPage(browser, BASE, { adena: { address: OWNER } });
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('.controls');
    await page.locator('button', { hasText: 'Disconnect' }).click();
    await page.locator('#connect').click();
    await page.waitForSelector('.controls');
    assert.deepEqual((await calls(page, 'AddEstablish'))[0], ['Bar Tab']);
    await ctx.close();
  });

  await test('open a tab: approve + OpenTokenTab commands, realm address derived correctly', async () => {
    const { ctx, page } = await newPage(browser, BASE, { adena: { address: OWNER }, viewport: { width: 1280, height: 800 } });
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('.controls'); // wallet connected (the agent-equals-you check needs the account)
    const v4 = await page.evaluate(() => window.__bartab.realmAddress('gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv4'));
    assert.equal(v4, 'g14lv3p6u6tf0vh77wrvarct8luadcchzf425tqz', 'in-page realm address = the one the live v4 realm prints');
    await page.fill('#o-amount', '10');
    await page.fill('#o-agent', OWNER);
    await page.fill('#o-per', '1');
    await page.fill('#o-daily', '3');
    await page.locator('#o-build').click();
    assert.match(await page.locator('#o-out').innerText(), /different address/);
    await page.fill('#o-agent', FIXTURE.agent);
    await page.fill('#o-per', '4');
    await page.locator('#o-build').click();
    assert.match(await page.locator('#o-out').innerText(), /above the daily cap/);
    await page.fill('#o-per', '1');
    await page.locator('#o-build').click();
    const realm = realmAddr(PKG);
    assert.equal(await page.locator('#o-out pre[data-cmd="Approve"]').innerText(), `gnokey maketx call -pkgpath gno.land/r/gnoswap/gns -func Approve -args ${realm} -args 10000000 -gas-fee 100000ugnot -gas-wanted 20000000 ${TAIL} owner`);
    assert.equal(await page.locator('#o-out pre[data-cmd="OpenTokenTab"]').innerText(), `gnokey maketx call -pkgpath ${PKG} -func OpenTokenTab -args gno.land/r/gnoswap/gns.GNS -args 10000000 -args ${FIXTURE.agent} -args 1000000 -args 3000000 -args 86400 -args 0 -gas-fee 100000ugnot -gas-wanted 20000000 ${TAIL} owner`);
    await page.locator('#o-out [data-act="OpenTokenTab"]').click();
    await page.waitForFunction(() => window.__rec.calls.some((c) => c.name === 'DoContract'));
    assert.deepEqual((await calls(page, 'DoContract'))[0], expectedMsg('OpenTokenTab', ['gno.land/r/gnoswap/gns.GNS', '10000000', FIXTURE.agent, '1000000', '3000000', '86400', '0'], 20000000, 100000));
    await page.locator('#open-tab').scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(SHOTS, 'open-tab-1280.png'), fullPage: true });
    await ctx.close();
  });

  await test('wugnot tab shows GNOT with 6 decimals; frozen tab offers Unfreeze', async () => {
    const info = JSON.parse(JSON.stringify(FIXTURE));
    Object.assign(info, { token: 'gno.land/r/gnoland/wugnot.wugnot', symbol: 'wugnot', decimals: 0, frozen: true, pending: [] });
    const { ctx, page } = await newPage(browser, BASE, { info, adena: { address: OWNER } });
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('[data-balance]');
    assert.match(await visible(page), /10\.428515 GNOT/);
    assert.match(await page.locator('.r-title').innerText(), /Frozen/);
    await page.locator('[data-act="Unfreeze"]').click();
    await page.waitForFunction(() => window.__rec.calls.some((c) => c.name === 'DoContract'));
    assert.deepEqual((await calls(page, 'DoContract'))[0], expectedMsg('Unfreeze', ['1'], 20000000, 100000));
    await ctx.close();
  });

  await test('a realm without TabInfo shows a plain error, not a crash', async () => {
    const { ctx, page, log } = await newPage(browser, BASE, { tabInfoError: 'name TabInfo not declared' });
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('.empty');
    assert.match(await page.locator('.empty').innerText(), /needs Bar Tab v5/);
    assert.equal(log.console.filter((c) => !/Failed to load resource/.test(c)).length, 0, log.console.join(' | '));
    await ctx.close();
  });

  await test('bad URL params fall back safely', async () => {
    const { ctx, page, log } = await newPage(browser, BASE);
    await page.goto(BASE + '?pkg=' + encodeURIComponent('https://evil.example/x') + '&tab=' + encodeURIComponent('1);alert(1'));
    await page.waitForSelector('[data-balance]');
    assert.match(await page.locator('#banner').innerText(), /not valid/);
    assert.ok(log.rpc.every((q) => q.expr.startsWith(PKG + '.')), 'only the default realm was queried');
    assert.ok(log.rpc.some((q) => q.expr === PKG + '.TabInfo(1)'));
    await ctx.close();
  });

  await test('polls every 10 s while visible and pauses while hidden', async () => {
    const { ctx, page, log } = await newPage(browser, BASE);
    await page.clock.install();
    await page.goto(BASE + '?tab=1');
    await page.waitForSelector('[data-balance]');
    const n0 = log.tabInfoCalls;
    await page.clock.runFor(10500);
    await page.waitForFunction(() => true);
    await new Promise((r) => setTimeout(r, 300));
    assert.equal(log.tabInfoCalls, n0 + 1, 'one poll after 10 s');
    await page.evaluate(() => { Object.defineProperty(document, 'hidden', { configurable: true, get: () => true }); document.dispatchEvent(new Event('visibilitychange')); });
    await page.clock.runFor(35000);
    await new Promise((r) => setTimeout(r, 300));
    assert.equal(log.tabInfoCalls, n0 + 1, 'no polls while hidden');
    await page.evaluate(() => { Object.defineProperty(document, 'hidden', { configurable: true, get: () => false }); document.dispatchEvent(new Event('visibilitychange')); });
    await new Promise((r) => setTimeout(r, 500));
    assert.equal(log.tabInfoCalls, n0 + 2, 'reads at once when visible again');
    await ctx.close();
  });

  await test('screenshots 390x844 and 1280x800 (owner view)', async () => {
    for (const vp of [{ width: 390, height: 844 }, { width: 1280, height: 800 }]) {
      const { ctx, page } = await newPage(browser, BASE, { adena: { address: OWNER }, viewport: vp });
      await page.goto(BASE + '?tab=1');
      await page.waitForSelector('.controls');
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(overflow <= 0, 'horizontal overflow ' + overflow + 'px at ' + vp.width);
      await page.screenshot({ path: path.join(SHOTS, `owner-${vp.width}.png`) });
      await page.screenshot({ path: path.join(SHOTS, `owner-${vp.width}-full.png`), fullPage: true });
      await ctx.close();
    }
  });
} finally {
  await browser.close();
  server.close();
}
console.log(`\n${passed}/${results.length} passed`);
if (passed !== results.length || results.length === 0) process.exitCode = 1;
