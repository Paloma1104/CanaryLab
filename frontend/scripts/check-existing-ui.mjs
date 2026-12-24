// Opens every dashboard route in a browser and fails on missing content or console errors.
//
//   node frontend/scripts/check-existing-ui.mjs
//
// It needs a running API (API_URL) and dashboard (DASHBOARD_URL). It drives Chrome or Edge
// (CHROME_PATH) over the DevTools protocol with Node 22's own WebSocket, so it adds no package.
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function retry(action, seconds) {
  const end = Date.now() + seconds * 1000;
  for (;;) {
    try {
      return await action();
    } catch (error) {
      if (Date.now() > end) throw error;
      await sleep(250);
    }
  }
}

async function getJson(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url}: ${response.status}`);
  return response.json();
}

function browserPath() {
  const found = [
    process.env.CHROME_PATH,
    '/usr/bin/google-chrome',
    '/opt/pw-browsers/chromium',
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  ].find((path) => path && existsSync(path));
  if (!found) throw new Error('No Chrome or Edge found. Set CHROME_PATH.');
  return found;
}

async function checkRoutes() {
  const api = process.env.API_URL ?? 'http://127.0.0.1:8000';
  const dashboard = process.env.DASHBOARD_URL ?? 'http://localhost:4173';
  const runs = await getJson(`${api}/runs`);
  const sample = await getJson(`${api}/review-queue?sample=true`);
  const routes = {
    '/runs': 'Run Ledger',
    '/test-model': 'Test Your Model',
    [`/runs/${runs[0].id}`]: 'Outcome Code Breakdown',
    '/charts': 'Trade-off',
    [`/transcripts/${sample[0].episode_key}`]: 'VERDICT',
    '/review': 'Review Queue',
    '/method': 'Methodology',
  };

  const profile = mkdtempSync(join(tmpdir(), 'canarylab-ui-'));
  const port = 9333;
  const browser = spawn(
    browserPath(),
    ['--headless=new', '--no-sandbox', '--no-first-run', `--remote-debugging-port=${port}`,
      `--user-data-dir=${profile}`, 'about:blank'],
    { stdio: 'ignore' }
  );
  const problems = [];
  try {
    const pages = await retry(() => getJson(`http://127.0.0.1:${port}/json/list`), 20);
    const socket = new WebSocket(pages.find((p) => p.type === 'page').webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      socket.onopen = resolve;
      socket.onerror = () => reject(new Error('Could not connect to the browser.'));
    });
    const waiting = new Map();
    let nextId = 0;
    let errors = [];
    socket.onmessage = ({ data }) => {
      const { id, result, method, params } = JSON.parse(data);
      if (id) waiting.get(id)(result);
      if (method === 'Runtime.exceptionThrown') {
        const { text, exception } = params.exceptionDetails;
        errors.push(exception?.description ?? text);
      }
      if (method === 'Runtime.consoleAPICalled' && params.type === 'error') {
        errors.push(params.args.map((a) => a.value ?? a.description).join(' '));
      }
      // The dashboard has never had a favicon, so the browser's own request for one gets a 404.
      if (
        method === 'Log.entryAdded' &&
        params.entry.level === 'error' &&
        !params.entry.url?.endsWith('/favicon.ico')
      ) {
        errors.push(`${params.entry.text} ${params.entry.url ?? ''}`);
      }
    };
    const send = (method, params = {}) =>
      new Promise((resolve) => {
        nextId += 1;
        waiting.set(nextId, resolve);
        socket.send(JSON.stringify({ id: nextId, method, params }));
      });
    for (const domain of ['Page', 'Runtime', 'Log']) await send(`${domain}.enable`);

    for (const [route, expected] of Object.entries(routes)) {
      errors = [];
      await send('Page.navigate', { url: dashboard + route });
      const rendered = await retry(async () => {
        const { result } = await send('Runtime.evaluate', {
          expression: `location.href === ${JSON.stringify(dashboard + route)} &&
            document.querySelector('main')?.textContent || ''`,
          returnByValue: true,
        });
        const text = result.value || '';
        if (!text.includes(expected) || /Loading/.test(text)) throw new Error('not ready');
        return true;
      }, 30).catch(() => false);
      await sleep(300); // late console messages
      if (!rendered) problems.push(`${route}: "${expected}" did not appear`);
      problems.push(...errors.map((e) => `${route}: console error: ${e}`));
      console.log(`${rendered && !errors.length ? 'ok  ' : 'FAIL'} ${route}`);
    }
    await Promise.race([send('Browser.close'), sleep(2000)]);
    socket.close();
  } finally {
    browser.kill();
    await sleep(500);
    rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 });
  }
  return problems;
}

const problems = await checkRoutes();
problems.forEach((p) => console.error(p));
console.log(`${problems.length} problem(s)`);
process.exit(problems.length ? 1 : 0);
