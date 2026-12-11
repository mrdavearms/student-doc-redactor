// Tiny Chrome DevTools Protocol client for driving the desktop app in the
// `verify` skill (.claude/skills/verify/SKILL.md). Node 22+ (global WebSocket).
//
// Start the app with a debug port first (see the skill), then:
//   node scripts/cdp.mjs [--port 9333] eval '<js expression>'
//   node scripts/cdp.mjs [--port 9333] shot <file.png>
//   node scripts/cdp.mjs [--port 9333] text            (visible page text)
//   node scripts/cdp.mjs [--port 9333] click '<button or link text>'
//   node scripts/cdp.mjs [--port 9333] type '<css selector>' '<text>'
//   node scripts/cdp.mjs [--port 9333] size <width> <height>   (0 0 resets)
//
// It attaches to the first page target that is the app (not DevTools).
import { writeFileSync } from 'node:fs';

const args = process.argv.slice(2);
let port = 9333;
if (args[0] === '--port') { port = Number(args[1]); args.splice(0, 2); }
const [cmd, ...rest] = args;

const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const page = targets.find((t) => t.type === 'page' && !t.url.startsWith('devtools://'));
if (!page) { console.error('No app page found on port', port); process.exit(2); }

const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
let id = 0;
const pending = new Map();
ws.onmessage = (e) => {
  const msg = JSON.parse(e.data);
  if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); }
};
const send = (method, params = {}) => new Promise((resolve, reject) => {
  const n = ++id;
  pending.set(n, (m) => (m.error ? reject(new Error(m.error.message)) : resolve(m.result)));
  ws.send(JSON.stringify({ id: n, method, params }));
});
const evaluate = async (expression) => {
  const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
  return r.result.value;
};

try {
  if (cmd === 'eval') {
    console.log(JSON.stringify(await evaluate(rest.join(' ')), null, 1));
  } else if (cmd === 'shot') {
    const { data } = await send('Page.captureScreenshot', { format: 'png' });
    writeFileSync(rest[0], Buffer.from(data, 'base64'));
    console.log('saved', rest[0]);
  } else if (cmd === 'text') {
    console.log(await evaluate('document.body.innerText'));
  } else if (cmd === 'click') {
    const label = JSON.stringify(rest.join(' '));
    const ok = await evaluate(`(() => {
      const want = ${label}.toLowerCase();
      const el = [...document.querySelectorAll('button, a, [role=button], label')]
        .find((b) => b.innerText.trim().toLowerCase().includes(want) && !b.disabled);
      if (!el) return false;
      el.click();
      return true;
    })()`);
    if (!ok) { console.error('No enabled button or link containing', label); process.exit(1); }
    console.log('clicked', label);
  } else if (cmd === 'type') {
    // React ignores a plain .value assignment: use the native setter, then
    // fire an input event so the component's onChange runs.
    const [selector, ...words] = rest;
    const ok = await evaluate(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return false;
      const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, ${JSON.stringify(words.join(' '))});
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    })()`);
    if (!ok) { console.error('No element matches', selector); process.exit(1); }
    console.log('typed into', selector);
  } else if (cmd === 'size') {
    const [w, h] = rest.map(Number);
    if (!w) await send('Emulation.clearDeviceMetricsOverride');
    else await send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: false });
    console.log(w ? `size ${w}x${h}` : 'size reset');
  } else {
    console.error('commands: eval | shot | text | click | type | size');
    process.exit(2);
  }
} finally {
  ws.close();
}
