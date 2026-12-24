// Step S5.4: the extension must leave the existing dashboard unchanged.
//
//   node frontend/scripts/check-existing-ui.mjs diff     compares the files with the commit below
//   node frontend/scripts/check-existing-ui.mjs routes   opens every existing route in a browser
//
// "routes" needs a running API (API_URL) and dashboard (DASHBOARD_URL). It drives Chrome or Edge
// (CHROME_PATH) over the DevTools protocol with Node 22's own WebSocket, so it adds no package.
import { execFileSync, spawn } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const PRE_EXTENSION = 'f80299e';

// The only existing files that may change, and the lines each may gain (rule 4 of the guide).
const ALLOWED = {
  'frontend/src/components/Layout.tsx': [/^  \{ to: '\/test-model', label: 'Test a model' \},$/],
  'frontend/src/App.tsx': [
    /^import \{ (TestModelPage|ScanResultPage) \} from '\.\/pages\/\1';$/,
    /^ {10}<Route path="\/test-model(\/:id)?" element=\{<(TestModelPage|ScanResultPage) \/>\} \/>$/,
  ],
  'frontend/src/api.ts': 'appended',
  'frontend/src/types.ts': 'appended',
};
const API_IMPORTS = /^  Scan(Episode|State),$/;

const git = (...args) => execFileSync('git', args, { encoding: 'utf8' });

function checkDiff() {
  const root = git('rev-parse', '--show-toplevel').trim();
  process.chdir(root);
  const problems = [];
  const changed = git('diff', '--no-renames', '--name-status', PRE_EXTENSION, '--', 'frontend')
    .trim()
    .split('\n')
    .filter(Boolean)
    .map((line) => line.split('\t'));
  for (const [status, file] of changed) {
    if (status === 'A') continue; // a new file
    const rule = ALLOWED[file];
    if (!rule || status !== 'M') {
      problems.push(`${file}: existing file changed (${status})`);
      continue;
    }
    const diff = git('diff', '--unified=0', PRE_EXTENSION, '--', file).split('\n');
    const body = diff.slice(diff.findIndex((line) => line.startsWith('@@')));
    if (body.some((line) => line.startsWith('-'))) problems.push(`${file}: an existing line changed`);
    if (rule === 'appended') {
      const oldLines = git('show', `${PRE_EXTENSION}:${file}`).trimEnd().split('\n').length;
      let start = 0;
      for (const line of body) {
        const hunk = line.match(/^@@ -(\d+)/);
        if (hunk) start = Number(hunk[1]);
        else if (line.startsWith('+') && start < oldLines && !API_IMPORTS.test(line.slice(1))) {
          problems.push(`${file}: a line was added before the end: ${line.slice(1)}`);
        }
      }
    } else {
      for (const line of body.filter((l) => l.startsWith('+'))) {
        if (!rule.some((allowed) => allowed.test(line.slice(1).replace(/\r$/, '')))) {
          problems.push(`${file}: line not allowed: ${line.slice(1)}`);
        }
      }
    }
  }
  return problems;
}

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
    '/': 'Run Ledger',
    [`/runs/${runs[0].id}`]: 'Outcome Code Breakdown',
    [`/compare?a=${runs[0].id}&b=${runs[1].id}`]: 'Compare',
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

const checks = { diff: checkDiff, routes: checkRoutes };
const check = checks[process.argv[2]];
if (!check) {
  console.error('Usage: check-existing-ui.mjs diff | routes');
  process.exit(2);
}
const problems = await check();
problems.forEach((p) => console.error(p));
console.log(problems.length ? `${problems.length} problem(s)` : `${process.argv[2]}: unchanged`);
process.exit(problems.length ? 1 : 0);
