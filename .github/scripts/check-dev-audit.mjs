import { readFileSync } from 'node:fs';

// Temporary development advisory exceptions (PRV-027). Each one requires explicit
// security review and an expiration date; expired entries fail CI again.
const reviewed = new Map();

// tar <8.0.2 (reviewed 2026-12-08): reachable only through dev tooling
// (@angular/cli -> pacote / node-gyp) and never shipped in the SPA bundles
// (`npm audit --omit=dev` is clean). The fix (tar 8) is blocked upstream:
// pacote 22 and node-gyp 13 still require tar ^7, and forcing tar 8 breaks
// pacote extraction (ng add / ng update). npm reports fixAvailable for tar
// anyway, so these entries are marked upstreamBlocked.
const tarAdvisories = [
  'GHSA-25mm-r35j-6hgm',
  'GHSA-mhqm-9wj8-w7r4',
  'GHSA-jmj2-9c5q-vw73',
  'GHSA-hqgx-p3r3-2cfg',
  'GHSA-gvrf-jx37-rjv5',
  'GHSA-6wwr-g865-f46r',
  'GHSA-4pf9-5fpx-xmr6',
  'GHSA-3wwj-8j6r-q339',
  'GHSA-98v3-7xjr-fg83',
  'GHSA-wpwg-r92p-fjjh',
  'GHSA-rgjp-p5j7-w36x',
  'GHSA-qv2w-fc3h-pm27',
  'GHSA-mpg7-vg3p-wc3m',
  'GHSA-ffhw-4r4q-5cwv',
  'GHSA-7c32-79xj-j3jp',
  'GHSA-72fp-85cc-g945',
  'GHSA-ph3c-p786-j4rp',
  'GHSA-xm6h-2993-3ch9',
  'GHSA-9hmx-4f52-v64x',
  'GHSA-9239-v992-p74f',
  'GHSA-5qxq-cgm8-6j7r',
  'GHSA-343g-5v7x-x325',
];
for (const id of tarAdvisories) {
  reviewed.set(`https://github.com/advisories/${id}`, {
    package: 'tar',
    expires: '2027-01-31',
    upstreamBlocked: true,
  });
}

const report = JSON.parse(readFileSync(0, 'utf8'));
if (report.error || report.auditReportVersion !== 2 || !report.vulnerabilities || !report.metadata?.vulnerabilities) {
  throw new Error('Expected a complete npm audit report.');
}

let blocked = false;
let highRoots = 0;
for (const [name, item] of Object.entries(report.vulnerabilities)) {
  for (const entry of item.via) {
    if (typeof entry === 'string' || !['high', 'critical'].includes(entry.severity)) continue;
    highRoots++;
    const exception = reviewed.get(entry.url);
    const expires = exception && new Date(`${exception.expires}T00:00:00Z`);
    const fixBlocked = item.fixAvailable !== true || exception?.upstreamBlocked === true;
    if (entry.severity === 'high' && name === exception?.package && Date.now() < expires && fixBlocked) {
      console.warn(`Reviewed development advisory: ${entry.url}, review before ${exception.expires}`);
    } else {
      blocked = true;
      console.error(`Unresolved ${entry.severity} advisory in ${name}: ${entry.url}`);
    }
  }
}
if (!highRoots && (report.metadata.vulnerabilities.high || report.metadata.vulnerabilities.critical)) {
  throw new Error('Audit reports high/critical findings without identifying their advisories.');
}
if (blocked) process.exitCode = 1;
