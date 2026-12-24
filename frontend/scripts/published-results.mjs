// The live dashboard serves the run list and the charts as files, so they never wait for the free API.
//
//   node frontend/scripts/published-results.mjs write   saves the API's answers in public/results
//   node frontend/scripts/published-results.mjs check   fails if a saved file differs from the API
//
// Both need a read-only API that serves results/canarylab_seed.db (API_URL).
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const API = process.env.API_URL ?? 'http://127.0.0.1:8000';
const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', 'public', 'results');

const mode = process.argv[2];
if (mode !== 'write' && mode !== 'check') {
  console.error('Usage: published-results.mjs write | check');
  process.exit(2);
}

async function getText(path) {
  const response = await fetch(API + path);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.text();
}

const files = {
  'runs.json': '/runs',
  'ablation-held-out.json': '/charts/ablation?split=held-out',
  'ablation-dev.json': '/charts/ablation?split=dev',
};

if (mode === 'write') {
  rmSync(OUT, { recursive: true, force: true });
  mkdirSync(OUT, { recursive: true });
}

const problems = [];
for (const [file, path] of Object.entries(files)) {
  const target = join(OUT, file);
  const fresh = await getText(path);
  if (mode === 'write') writeFileSync(target, fresh);
  else if (!existsSync(target)) problems.push(`${file}: missing`);
  else if (readFileSync(target, 'utf8') !== fresh) problems.push(`${file}: differs from the API`);
}
if (mode === 'check' && existsSync(OUT)) {
  for (const file of readdirSync(OUT)) {
    if (!files[file]) problems.push(`${file}: not in the API`);
  }
}

problems.forEach((p) => console.error(p));
console.log(`${Object.keys(files).length} files, ${problems.length} problem(s)`);
process.exit(problems.length ? 1 : 0);
