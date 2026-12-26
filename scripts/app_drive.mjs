// Uses the real, packaged app as a person would, and photographs every screen.
// Runs on GitHub (.github/workflows/app-drive.yml), never on Dave's own Mac:
// opening the app there takes the keyboard away from whatever they are doing.
//
//   node scripts/app_drive.mjs <app binary> <documents folder> <screenshots folder>
//
// Each screen is also checked for accessibility faults (axe, which can measure
// real colours here), sideways scrolling and console errors. Exit 1 if anything
// failed. Documents come from scripts/app_drive_files.py and are made up.
import { spawn } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';

const [binary, docs, shots] = process.argv.slice(2).map((p) => resolve(p));
mkdirSync(shots, { recursive: true });
const AXE = readFileSync(new URL('../desktop/node_modules/axe-core/axe.min.js', import.meta.url), 'utf8');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const problems = [];
const report = (line) => { console.log(line); };
const fault = (line) => { problems.push(line); console.log(`PROBLEM ${line}`); };

const started = Date.now();
const app = spawn(binary, ['--remote-debugging-port=9333', '--disable-backgrounding-occluded-windows',
  '--disable-renderer-backgrounding'], { stdio: ['ignore', 'pipe', 'pipe'] });
app.stdout.on('data', (d) => process.stdout.write(`[app] ${d}`));
app.stderr.on('data', (d) => process.stdout.write(`[app] ${d}`));

async function pageTarget() {
  for (let i = 0; i < 120; i++) {
    try {
      const all = await (await fetch('http://127.0.0.1:9333/json')).json();
      const page = all.find((t) => t.type === 'page' && !t.url.startsWith('devtools://'));
      if (page) return page;
    } catch { /* not up yet */ }
    await sleep(500);
  }
  throw new Error('the app never opened a window');
}

const ws = new WebSocket((await pageTarget()).webSocketDebuggerUrl);
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
let id = 0;
const pending = new Map();
ws.onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.id) { pending.get(m.id)?.(m); pending.delete(m.id); return; }
  if (m.method === 'Runtime.exceptionThrown') fault(`page error: ${m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text}`);
  if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') fault(`console error: ${m.params.args.map((a) => a.value ?? a.description).join(' ')}`);
};
const send = (method, params = {}) => new Promise((ok, no) => {
  const n = ++id;
  pending.set(n, (m) => (m.error ? no(new Error(m.error.message)) : ok(m.result)));
  ws.send(JSON.stringify({ id: n, method, params }));
});
const run = async (expression) => {
  const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
  return r.result.value;
};
await send('Runtime.enable');

const text = () => run('document.body.innerText');
const size = (width, height) => send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });

async function waitFor(pattern, seconds = 180) {
  const until = Date.now() + seconds * 1000;
  while (Date.now() < until) {
    const seen = await text().catch(() => '');
    if (pattern.test(seen)) return seen;
    await sleep(400);
  }
  throw new Error(`waited ${seconds}s for ${pattern}. The screen says: ${(await text()).slice(0, 600)}`);
}

const hasButton = (label) => run(`!!(${finder(label)})`);
const finder = (label) => `[...(document.querySelector('dialog[open], [role=dialog]') ?? document).querySelectorAll('button, a, label, summary, input[type=radio]')]
  .find((b) => (b.innerText || b.getAttribute('aria-label') || document.getElementById(b.getAttribute('aria-labelledby'))?.innerText || '')
    .trim().toLowerCase().includes(${JSON.stringify(label.toLowerCase())}) && !b.disabled)`;
async function click(label, seconds = 60) {
  const until = Date.now() + seconds * 1000;
  while (Date.now() < until) {
    if (await run(`(() => { const el = ${finder(label)}; el?.click(); return !!el; })()`)) return;
    await sleep(300);
  }
  throw new Error(`no button "${label}". The screen says: ${(await text()).slice(0, 600)}`);
}
async function type(selector, value) {
  const ok = await run(`(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) return false;
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, ${JSON.stringify(value)});
    el.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  })()`);
  if (!ok) throw new Error(`no box ${selector}`);
}

/** Photograph the screen at both window sizes and check it. */
async function screen(name, quick = false) {
  await sleep(quick ? 0 : 700);           // let the fade finish
  // A test build has no update file, so the app says it could not update.
  // The released app does not, and the banner would be in every picture.
  if (/Couldn.t update automatically/.test(await text()) && await hasButton('Dismiss')) await click('Dismiss');
  for (const [w, h] of quick ? [[1100, 750]] : [[1100, 750], [900, 600]]) {
    await size(w, h);
    await sleep(quick ? 0 : 200);
    const { data } = await send('Page.captureScreenshot', { format: 'png' });
    writeFileSync(join(shots, `${name}-${w}.png`), Buffer.from(data, 'base64'));
    if (await run('document.documentElement.scrollWidth > innerWidth + 1')) fault(`${name} at ${w}: scrolls sideways`);
  }
  if (!quick) {
    if (!(await run('!!window.axe'))) await run(`${AXE};0`);
    const found = await run(`axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'] })
      .then((r) => r.violations.map((v) => v.id + ': ' + v.nodes.slice(0, 3).map((n) => n.target.join(' ')).join(' | ')))`);
    // The two big choices are named by their title, which is what people see as
    // the button's label; the description is read out after it, on purpose.
    for (const f of found.filter((v) => !(name === '02-mode' && v.startsWith('label-content-name-mismatch')))) fault(`${name}: accessibility: ${f}`);
  }
  await size(1100, 750);
  report(`screen ${name}`);
}

async function begin() {
  await run('location.reload()').catch(() => {});
  await sleep(1500);
  await waitFor(/What would you like to do|Almost ready|all set/i, 120);
  if (await hasButton('Skip for now')) await click('Skip for now');
  await waitFor(/What would you like to do/i);
}
async function details(mode, folder) {
  await begin();
  await click(mode);
  await waitFor(/Choose documents and student details/i);
  await click('A whole folder');
  await type('input[placeholder^="/Users"], input[placeholder^="C:"]', join(docs, folder));
  await type('input[placeholder="e.g., John Smith"]', 'Mei Li');
  await type('input[placeholder="Jane Smith, Robert Smith"]', 'Grace Young');
  await sleep(1500);
}
async function throughReview(name, next) {
  for (let i = 0; i < 12 && !(await hasButton(next)); i++) {
    await click('Next document');
    await sleep(300);
  }
  await screen(`${name}-review-last`);
  await click(next);
}

const flows = {
  async start() {
    await waitFor(/What would you like to do|Almost ready|all set|Protect student privacy/i, 180);
    report(`ready after ${((Date.now() - started) / 1000).toFixed(1)}s`);
    if (/Protect student privacy/i.test(await text())) await screen('00-welcome');
    await run("localStorage.setItem('walkthrough_dismissed', 'true')");
    await run('location.reload()').catch(() => {});
    await sleep(1500);
    if (/Almost ready/i.test(await waitFor(/What would you like to do|Almost ready/i))) await screen('01-setup');
    await begin();
    await screen('02-mode');
  },
  async redact() {
    await details('Redact documents', 'everyday');
    await screen('10-redact-details');
    await click('Start Processing');
    await waitFor(/Find personal information/i);
    await screen('11-redact-prepared');
    await click('Find personal information');
    await sleep(400);                     // the cover fades in
    await screen('12-redact-searching', true);
    await waitFor(/Next document|Continue to summary/i);
    await screen('13-redact-review');
    await throughReview('14-redact', 'Continue to summary');
    await waitFor(/Check, then save/i);
    await screen('15-redact-confirm');
    await click('Black out and save');
    await waitFor(/Blacking out finished/i, 300);
    await screen('16-redact-finished');
    await run('(document.querySelector("main") ?? document.scrollingElement).scrollTo(0, 1e6)');
    await screen('17-redact-finished-end');
  },
  async deidentify() {
    await details('De-identify for AI', 'everyday');
    await click('Start Processing');
    await click('Find personal information', 180);
    await waitFor(/Next document|Continue to who/i);
    await throughReview('20-deidentify', 'Continue to who’s who');
    await waitFor(/About the labels|Continue to summary/i);
    await screen('21-whos-who');
    await click('Continue to summary');
    await waitFor(/Check, then save/i);
    await screen('22-deidentify-confirm');
    await click('Replace names and save');
    await waitFor(/Replacing names finished/i, 300);
    await screen('23-deidentify-finished');
    await click('Put the names back');
    await waitFor(/Put names back/i);
    await screen('24-put-names-back');
  },
  async paste() {
    await begin();
    await click('De-identify for AI');
    await waitFor(/Choose documents and student details/i);
    await click('Paste text');
    await type('textarea', 'Mei Li read with Grace Young. Call 0412 345 678.');
    await type('input[placeholder="e.g., John Smith"]', 'Mei Li');
    await type('input[placeholder="Jane Smith, Robert Smith"]', 'Grace Young');
    await screen('30-paste-details');
    await click('Start Processing');
    await click('Continue to who’s who', 180);
    await click('Continue to summary');
    await waitFor(/Check, then save/i);
    await screen('31-paste-confirm');
    await click('Replace names');
    const seen = await waitFor(/Your de-identified text/i);
    if (!/\[Student\]/.test(seen + (await run('[...document.querySelectorAll("textarea, pre")].map((e) => e.value ?? e.innerText).join(" ")')))) fault('paste: no [Student] label on the finish screen');
    await screen('32-paste-finished');
  },
  async awkward() {
    await details('Redact documents', 'awkward');
    await click('Start Processing');
    await waitFor(/Password protected/i);
    await screen('40-awkward-prepared');
    await click('Find personal information');
    await waitFor(/Next document|Continue to summary/i);
    await screen('41-awkward-review');
    await throughReview('42-awkward', 'Continue to summary');
    await waitFor(/Check, then save/i);
    await screen('43-awkward-confirm');
    await click('Black out and save');
    await waitFor(/Blacking out finished/i, 300);
    await screen('44-awkward-finished');
  },
  async nothing() {
    await details('Redact documents', 'nothing');
    await click('Start Processing');
    await click('Find personal information', 180);
    await waitFor(/garden\.pdf|No personal|nothing/i);
    await sleep(3000);
    await screen('50-nothing-found');
  },
  async wrongFolder() {
    await details('Redact documents', 'does-not-exist');
    await screen('60-folder-not-found');
  },
};

for (const [name, flow] of Object.entries(flows)) {
  try {
    await flow();
    report(`flow ${name}: done`);
  } catch (e) {
    fault(`flow ${name}: ${e.message}`);
    await screen(`99-stuck-${name}`, true).catch(() => {});
  }
}

// Rule 92: with the app killed outright, its engine must not live on.
ws.close();
const engineUp = () => fetch('http://127.0.0.1:8765/api/health').then(() => true, () => false);
if (!(await engineUp())) fault('the engine was not answering at the end');
app.kill('SIGKILL');
const killed = Date.now();
while (Date.now() - killed < 20000 && await engineUp()) await sleep(200);
if (await engineUp()) fault('the engine was still running 20s after the app was killed');
else report(`engine gone ${((Date.now() - killed) / 1000).toFixed(1)}s after the app was killed`);

console.log(problems.length ? `\nFAILED\n- ${problems.join('\n- ')}` : '\nPASSED');
writeFileSync(join(shots, 'problems.txt'), problems.join('\n') || 'none');
process.exit(problems.length ? 1 : 0);
