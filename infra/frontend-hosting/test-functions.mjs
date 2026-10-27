// Runs the CloudFront Functions in template.yaml against the routes
// frontend/vercel.json handles, so the two cannot drift apart unnoticed.
//
//   node infra/frontend-hosting/test-functions.mjs
//
// The code is read straight out of the template (CloudFormation needs it
// inline), so this tests exactly what would be deployed. No dependencies.

import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const template = readFileSync(join(here, 'template.yaml'), 'utf8').split('\n');

/** The `FunctionCode: |` block scalar of one resource, by logical ID. */
function functionCode(logicalId) {
  const start = template.findIndex((line) => line === `  ${logicalId}:`);
  if (start === -1) throw new Error(`${logicalId} not found in template.yaml`);
  const codeLine = template.findIndex((line, i) => i > start && /^\s+FunctionCode: \|$/.test(line));
  if (codeLine === -1) throw new Error(`${logicalId} has no FunctionCode block`);
  const indent = template[codeLine].search(/\S/);
  const body = [];
  for (let i = codeLine + 1; i < template.length; i++) {
    const line = template[i];
    if (line.trim() !== '' && line.search(/\S/) <= indent) break;
    body.push(line);
  }
  return body.join('\n');
}

function load(logicalId) {
  return new Function(`${functionCode(logicalId)}\nreturn handler;`)();
}

/** A viewer-request event the way CloudFront delivers it. */
const event = (uri, method = 'GET', querystring = {}) => ({
  version: '1.0',
  context: { eventType: 'viewer-request' },
  viewer: { ip: '203.0.113.7' },
  request: { method, uri, querystring, headers: {}, cookies: {} },
});

let failures = 0;
function check(name, actual, expected) {
  const ok = JSON.stringify(actual) === JSON.stringify(expected);
  if (!ok) failures++;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${ok ? '' : `\n     expected ${JSON.stringify(expected)}\n     got      ${JSON.stringify(actual)}`}`);
}

// --- SPA catch-all: vercel.json "/((?!.*\\.).*)" -> "/index.html" ----------
const spa = load('SpaRewriteFunction');
for (const uri of ['/', '/app', '/app/report', '/guided/login', '/admin/ai-spend', '/aws-marketplace/link']) {
  check(`spa ${uri} -> /index.html`, spa(event(uri)).uri, '/index.html');
}
for (const uri of ['/index.html', '/assets/index-Bijtzapu.js', '/robots.txt', '/site.webmanifest',
  '/covers/dreamers.jpg', '/version.json', '/missing.png']) {
  check(`spa ${uri} unchanged`, spa(event(uri)).uri, uri);
}
const withQuery = spa(event('/guided/login', 'GET', { next: { value: '/app' } }));
check('spa keeps the query string', withQuery.querystring, { next: { value: '/app' } });

// --- /r/:token -> /api/v1/reports/shared/:token/view ------------------------
const shared = load('SharedReportRewriteFunction');
check('/r/abc123', shared(event('/r/abc123')).uri, '/api/v1/reports/shared/abc123/view');
check('/r/abc123/ (trailing slash)', shared(event('/r/abc123/')).uri, '/api/v1/reports/shared/abc123/view');
check('/r/tok.with-dots_and-dashes', shared(event('/r/tok.with-dots_and-dashes')).uri,
  '/api/v1/reports/shared/tok.with-dots_and-dashes/view');
check('/r/a%2Fb stays one encoded segment', shared(event('/r/a%2Fb')).uri, '/api/v1/reports/shared/a%2Fb/view');
check('/r/ (no token) -> 404', shared(event('/r/')).statusCode, 404);
check('/r/a/b (two segments) -> 404', shared(event('/r/a/b')).statusCode, 404);
const sharedQuery = shared(event('/r/abc', 'GET', { utm: { value: 'x' } }));
check('/r/ keeps the query string', sharedQuery.querystring, { utm: { value: 'x' } });

// --- /aws-marketplace/register -> /api/v1/aws-marketplace/register ----------
const marketplace = load('MarketplaceRewriteFunction');
for (const method of ['POST', 'GET']) {
  const out = marketplace(event('/aws-marketplace/register', method));
  check(`marketplace ${method}`, [out.method, out.uri], [method, '/api/v1/aws-marketplace/register']);
}

if (failures) {
  console.error(`\n${failures} check(s) failed`);
  process.exit(1);
}
console.log('\nall CloudFront function checks passed');
