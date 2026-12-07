// One real, read-only query against onyx-1 through the app's own RPC + Go-literal decoding, in a real browser.
// Run: node app/test/live.mjs   (needs the playwright package on NODE_PATH; set PLAYWRIGHT_BROWSERS_PATH if your browsers live elsewhere)
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const APP = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const V4 = 'gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv4';
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css' };
const server = http.createServer((req, res) => {
  let p = new URL(req.url, 'http://x').pathname; if (p.endsWith('/')) p += 'index.html';
  const f = path.resolve(APP, '.' + decodeURIComponent(p));
  if (!f.startsWith(APP + path.sep) || !fs.existsSync(f) || !fs.statSync(f).isFile()) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { 'content-type': TYPES[path.extname(f)] || 'application/octet-stream' }); fs.createReadStream(f).pipe(res);
});
let port = 8891;
for (; port <= 8899; port++) { const ok = await new Promise((r) => { server.once('error', () => r(false)); server.listen(port, '127.0.0.1', () => r(true)); }); if (ok) break; }
const browser = await chromium.launch();
let code = 1;
try {
  const page = await browser.newPage();
  const errs = [];
  page.on('console', (m) => { if (/Content Security Policy|Refused/.test(m.text())) errs.push(m.text()); });
  await page.goto(`http://127.0.0.1:${port}/?pkg=${encodeURIComponent(V4)}&tab=2`);
  await page.waitForSelector('.empty', { timeout: 30000 });
  const shown = await page.locator('.empty').innerText();
  const r = await page.evaluate(async (pkg) => { const v = await window.__bartab.qeval(pkg, 'TabCount()'); return { type: v.type, value: v.value.toString() }; }, V4);
  console.log('live TabCount on bartabv4:', JSON.stringify(r));
  console.log('v4 page (no TabInfo there yet) shows:', JSON.stringify(shown.replace(/\s+/g, ' ').trim()));
  if (errs.length) console.log('CSP errors:', errs);
  code = r.type === 'int' && Number(r.value) >= 1 && !errs.length ? 0 : 1;
} finally { await browser.close(); server.close(); }
console.log(code === 0 ? 'LIVE PASS' : 'LIVE FAIL');
process.exitCode = code;
