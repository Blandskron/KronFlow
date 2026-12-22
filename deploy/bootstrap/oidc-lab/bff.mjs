// The person's side of task 23. The CRM (127.0.0.1) and the provider (localhost) are different sites.
import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';

const input = createInterface({ input: process.stdin });
const lines = input[Symbol.asyncIterator]();
const read = async () => JSON.parse((await lines.next()).value);
const operator = async action => { console.log('@' + action); return read(); };
const { issuer, email, password } = await read();
const CRM = 'http://127.0.0.1:8801';
const LEADS = '/bff/api/operational/leads';
const browser = await chromium.launch({ args: ['--no-proxy-server'] });
let step = 'start';
setTimeout(() => { console.log('FAILED', step, 'took too long'); process.exit(1); }, 240000).unref();

try {
  const context = await browser.newContext();
  context.setDefaultTimeout(12000);
  const calls = [], bodies = [];
  const callbacks = [];
  context.on('request', r => {
    calls.push({ url: r.url(), headers: r.headers(), method: r.method() });
    if (r.url().startsWith(CRM + '/bff/callback')) callbacks.push(r.url());
  });
  context.on('response', async r => {
    if (r.url().startsWith(CRM + '/bff/')) {
      bodies.push(JSON.stringify(r.headers()) + await r.text().catch(() => ''));
    }
  });
  const page = await context.newPage();
  const path = p => new URL(p.url()).pathname;
  const at = (p, wanted) => p.waitForURL(u => u.origin === CRM && u.pathname === wanted);

  // Follows whatever the provider shows until the browser is back on the CRM.
  async function enter(p, expected, credentials) {
    // The provider remembers consent, so it may come straight back.
    const start = p.url();
    await p.getByRole('button', { name: 'Continuar con KronIAM' }).click();
    let asked = false;
    for (let i = 0; i < 6; i++) {
      await p.waitForURL(u => (u.origin === CRM && !u.pathname.startsWith('/bff') && u.href !== start) || u.origin === issuer);
      if (new URL(p.url()).origin === CRM) break;
      const field = p.locator('[name=password]'), allow = p.getByRole('button', { name: 'Permitir', exact: true });
      await field.or(allow).first().waitFor();
      const before = p.url();
      if (await field.count()) {
        asked = true;
        await p.fill('[name=email]', email);
        await p.fill('[name=password]', password);
        await p.press('[name=password]', 'Enter');
      } else {
        await allow.click();
      }
      await p.waitForURL(u => u.href !== before);
    }
    await at(p, expected);
    if (credentials !== undefined) assert.equal(asked, credentials);
  }
  const ready = p => p.locator('#workspace-content').waitFor();
  const status = (p, url, init) => p.evaluate(async ([u, i]) => (await fetch(u, i)).status, [url, init]);
  const session = p => status(p, '/bff/session');

  step = 'outside the cohort';
  await page.goto(CRM + '/login');
  await enter(page, '/login', true);
  await page.getByText('aún no tiene acceso a KronFlow').waitFor();
  assert.equal(await session(page), 204);
  assert.equal(await operator('COUNT'), 0);
  console.log('OK a KronIAM account outside the cohort gets no session');

  step = 'sign-in with a malicious return';
  await operator('LINK');
  await page.goto(CRM + '/login?identity=%3Cimg%3E&return_to=https://evil.example/app');
  await enter(page, '/app/home');
  await ready(page);
  const spent = callbacks.slice(-2);
  const [cookie] = (await context.cookies(CRM)).filter(c => c.name === 'kronflow_session');
  assert(cookie.httpOnly && cookie.sameSite === 'Strict');
  assert.equal(await page.evaluate(() => document.cookie), '');
  console.log('OK sign-in with one session for both audiences, and a foreign return is ignored');

  step = 'navigation';
  for (const target of ['/app/leads', '/app/contacts', '/app/agents', '/app/business-context']) {
    await page.goto(CRM + target);
    await ready(page);
    await page.waitForLoadState('networkidle');
    assert.equal(path(page), target);
  }
  const answered = api => calls.filter(c => c.url.startsWith(`${CRM}/bff/api/${api}/`));
  assert(answered('operational').length && answered('agent').length);
  assert(calls.every(c => !/^http:\/\/127\.0\.0\.1:1809/.test(c.url) || /\/auth\/options\/$/.test(c.url)));
  assert(calls.every(c => !c.headers.authorization));
  console.log('OK Operational and Agent are only reached through the session backend');

  step = 'CSRF';
  assert.equal(await status(page, LEADS, { headers: { 'X-Tenant-ID': '1' } }), 403);
  assert.equal(await status(page, '/bff/logout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }), 403);
  const hostile = await context.newPage();
  await hostile.goto('http://localhost:8801/login');
  await hostile.evaluate(async url => {
    await fetch(url + '/bff/logout', { method: 'POST', mode: 'no-cors', credentials: 'include', body: '{}' }).catch(() => 0);
    const form = Object.assign(document.createElement('form'), { method: 'post', action: url + '/bff/logout', target: '_blank' });
    document.body.append(form);
    form.submit();
  }, CRM).catch(() => 0);
  await hostile.close();
  assert.equal(await session(page), 200);
  console.log('OK requests without the token or from another site are refused');

  step = 'replay';
  for (const url of spent) {
    const replay = await context.newPage();
    await replay.goto(url);
    // The session survives, so the sign-in page sends the person back to the CRM.
    await at(replay, '/app/home');
    await replay.close();
    const other = await browser.newContext();
    const thief = await other.newPage();
    await thief.goto(url);
    assert.equal(new URL(thief.url()).search, '?identity=expired');
    assert.equal(await session(thief), 204);
    await other.close();
  }
  console.log('OK a replayed callback opens nothing, here or in another browser');

  step = 'several tabs renewing';
  const tabs = [page, await context.newPage(), await context.newPage(), await context.newPage()];
  const before = await operator('TOKENS');
  await operator('EXPIRE');
  let bad = [];
  const watch = r => { if (r.url().startsWith(CRM + '/bff/') && [401, 502, 503].includes(r.status())) bad.push(r.status()); };
  context.on('response', watch);
  await Promise.all(tabs.map(async (tab, i) => {
    await tab.goto(CRM + ['/app/leads', '/app/contacts', '/app/business-context', '/app/business-context'][i]);
    await ready(tab);
    await tab.waitForLoadState('networkidle');
  }));
  const after = await operator('TOKENS');
  assert.deepEqual(bad, []);
  assert.equal(after.length, 4);
  assert(after.every(t => !before.includes(t)));
  assert.equal(await operator('COUNT'), 1);
  console.log('OK four tabs shared each renewal and nobody was signed out');

  step = 'tenant change';
  const selector = page.getByLabel('Espacio de trabajo');
  const current = await selector.inputValue();
  const [next] = (await selector.locator('option').evaluateAll(o => o.map(x => x.value))).filter(v => v !== current);
  const used = calls.length;
  await selector.selectOption(next);
  await at(page, '/app/home');
  await page.waitForFunction(v => document.querySelector('.tenant-select')?.value === v, next);
  await page.waitForLoadState('networkidle');
  const sent = calls.slice(used).filter(c => c.url.includes('/bff/api/'));
  assert(sent.length && sent.every(c => c.headers['x-tenant-id'] === next));
  const mark = calls.length;
  // Moving inside the application is not a page load, so wait for its data.
  const answer = tabs[1].waitForResponse(r => r.url().includes('/bff/api/'));
  await tabs[1].getByRole('link', { name: 'Leads', exact: true }).click();
  await answer;
  const old = calls.slice(mark).filter(c => c.url.includes('/bff/api/'));
  assert(old.length && old.every(c => c.headers['x-tenant-id'] === current));
  console.log('OK tenant change reloads its tab and other tabs keep their own tenant');

  step = 'offline';
  await context.setOffline(true);
  await page.getByText('Sin conexión.').waitFor();
  await page.getByRole('link', { name: 'Notificaciones' }).click().catch(() => 0);
  assert.notEqual(path(page), '/login');
  await context.setOffline(false);
  assert.equal(await session(page), 200);
  await page.goto(CRM + '/app/leads');
  await ready(page);
  console.log('OK being offline does not end the session');

  step = 'idle expiry';
  await operator('IDLE');
  await page.getByRole('link', { name: 'Contactos', exact: true }).click();
  await at(page, '/login');
  assert.equal(new URL(page.url()).searchParams.get('identity'), 'expired');
  await enter(page, new URL(page.url()).searchParams.get('return_to'));
  await ready(page);
  console.log('OK an expired session asks to enter again and returns to the same page');

  step = 'authority cut';
  await operator('CUT');
  await page.reload();
  await at(page, '/login');
  assert.equal(await operator('COUNT'), 0);
  await enter(page, '/app/home');
  console.log('OK a session from before the cut is closed and a new sign-in works');

  step = 'web storage';
  const held = await operator('TOKENS');
  const kept = JSON.stringify(await context.storageState()) + bodies.join('') + await page.content() +
    await page.evaluate(() => JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage)]));
  assert(held.length === 4 && [...held, ...before, ...after].every(t => !kept.includes(t)));
  assert.deepEqual(await page.evaluate(() => Object.keys(localStorage).filter(k => k !== 'theme')), []);
  console.log('OK no token in web storage, cookies, pages or answers');

  step = 'global sign-out';
  const second = tabs[1];
  await second.goto(CRM + '/app/leads');
  await ready(second);
  await page.getByRole('button', { name: 'Cerrar sesión' }).click();
  await page.waitForURL(u => u.origin === issuer);
  await page.getByRole('button', { name: 'Cerrar sesión', exact: true }).click();
  await at(page, '/login');
  await at(second, '/login');
  assert.equal(await operator('COUNT'), 0);
  await context.addCookies([cookie]);
  assert.equal(await session(page), 401);
  await enter(page, '/app/home', true);
  await ready(page);
  console.log('OK sign-out closes every tab, the provider session and the old cookie');

  step = 'provider outage';
  await page.goto(CRM + '/app/leads');
  await page.waitForLoadState('networkidle');
  await operator('PROVIDER_DOWN');
  bad = [];
  await page.reload();
  await ready(page);
  await page.waitForLoadState('networkidle');
  assert.equal(path(page), '/app/leads');
  assert(bad.length && bad.every(s => s === 503));
  console.log('OK a provider outage denies data without pretending the session ended');
} catch (error) {
  // Addresses may carry codes: only the step and the kind of error are shown.
  console.log('FAILED', step, error.name, error.code ?? '', String(error.stack).match(/bff\.mjs:\d+/)?.[0] ?? '');
  process.exitCode = 1;
} finally {
  await browser.close();
  input.close();
  process.stdin.destroy();
}
