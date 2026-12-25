// One person with two companies. The CRM (127.0.0.1, with TLS) and the provider (localhost) are different sites.
import assert from 'node:assert/strict';
import { CRM, at, choosePassword, close, config, enter as signIn, failed, identify, invite, issuer, open, operator, person } from './crm.mjs';

const { email, second } = config;
const COOKIE = '__Host-kronflow_session';
const LEADS = '/bff/api/operational/leads';
const owner = person(email, config.password), colleague = person(second, config.password);
const browser = await open();
let step = 'start';
setTimeout(() => { console.log('FAILED', step, 'took too long'); process.exit(1); }, 240000).unref();

try {
  const context = await browser.newContext();
  context.setDefaultTimeout(12000);
  const calls = [], bodies = [];
  const callbacks = [];
  context.on('request', r => {
    calls.push({ url: r.url(), headers: r.headers(), method: r.method() });
    if (!r.serviceWorker() && !r.url().endsWith('/session/watch') && !r.isNavigationRequest()) {
      const page = r.frame().page();
      pending.set(page, (pending.get(page) ?? new Set()).add(r));
    }
    if (r.url().startsWith(CRM + '/bff/callback')) callbacks.push(r.url());
  });
  context.on('response', async r => {
    if (r.url().startsWith(CRM + '/bff/')) {
      bodies.push(JSON.stringify(r.headers()) + await r.text().catch(() => ''));
    }
  });
  const page = await context.newPage();
  const path = p => new URL(p.url()).pathname;

  // `networkidle` never comes: every tab of a session keeps one question open.
  const pending = new Map();
  const ended = r => pending.get(r.frame().page())?.delete(r);
  context.on('requestfinished', ended);
  context.on('requestfailed', ended);
  async function settled(p) {
    for (let quiet = 0; quiet < 5; quiet++) {
      if (pending.get(p)?.size) quiet = -1;
      await p.waitForTimeout(100);
    }
  }
  async function enter(p, expected, credentials, who = owner) {
    const asked = await signIn(p, who, expected);
    if (credentials !== undefined) assert.equal(asked, credentials);
  }
  const ready = p => p.locator('#workspace-content').waitFor();
  const status = (p, url, init) => p.evaluate(async ([u, i]) => (await fetch(u, i)).status, [url, init]);
  const session = p => status(p, '/bff/session');

  // Everything the CRM would load, with the token of the session: refused without reaching an API.
  const denied = p => p.evaluate(async () => {
    const { data } = await (await fetch('/bff/session')).json();
    const headers = { 'X-KronFlow-CSRF': data.csrf_token, 'X-Tenant-ID': '1' };
    const answers = await Promise.all(['operational/leads', 'agent/context/status'].map(u => fetch('/bff/api/' + u, { headers })));
    return [data.tenant, data.tenants.length, ...await Promise.all(answers.map(async a => `${a.status} ${(await a.json()).code}`))];
  });
  const NOTHING = [null, 0, '403 COMPANY_REQUIRED', '403 COMPANY_REQUIRED'];

  step = 'without a company';
  await page.goto(CRM + '/login');
  await enter(page, '/onboarding/company', true);
  await page.getByRole('heading', { name: 'Crea tu empresa' }).waitFor();
  await page.goto(CRM + '/app/leads');
  await at(page, '/onboarding/company');
  assert.deepEqual(await denied(page), NOTHING);
  assert.equal(await operator('COUNT'), 1);
  console.log('OK a KronIAM account without a company can only create one or sign out');

  // What an API answers in the first tenant of the session. An empty body never runs the action.
  const ask = (p, url, method = 'GET') => p.evaluate(async ([u, m]) => {
    const { data } = await (await fetch('/bff/session')).json();
    const answer = await fetch('/bff/api/' + u, {
      method: m, body: m === 'POST' ? '{}' : undefined,
      headers: { 'Content-Type': 'application/json', 'X-KronFlow-CSRF': data.csrf_token, 'X-Tenant-ID': String(data.tenant.id) }
    });
    const body = await answer.json();
    return `${answer.status} ${answer.ok ? '' : body.error_code ?? body.code}`.trim();
  }, [url, method]);
  const critical = p => ask(p, 'operational/operational/retention/sweep', 'POST');

  step = 'an owner without a second factor';
  await operator('LINK');
  // The session that is open learns its companies, without signing in again.
  await page.goto(CRM + '/app/leads');
  await at(page, '/second-factor');
  await page.getByRole('heading', { name: 'Protege tu cuenta con un segundo factor' }).waitFor();
  for (const url of ['operational/leads', 'agent/context/status']) assert.equal(await ask(page, url), '403 SECOND_FACTOR_REQUIRED');
  await page.goto(CRM + '/app/leads');
  await at(page, '/second-factor');
  const account = await context.newPage();
  await account.goto(await page.getByRole('link', { name: 'Configurar en KronIAM' }).getAttribute('href'));
  await owner.protect(account);
  await account.close();
  // Having it is not enough: this session did not prove it.
  assert.equal(await ask(page, 'operational/leads'), '403 SECOND_FACTOR_REQUIRED');
  const continued = page.url();
  await page.getByRole('button', { name: 'Ya lo configuré, continuar' }).click();
  assert.equal(await identify(page, owner, continued), true);
  await at(page, '/app/leads');
  await ready(page);
  assert.equal(await ask(page, 'operational/leads'), '200');
  assert.equal(await operator('COUNT'), 1);
  console.log('OK an owner enters only after configuring a second factor and proving it');

  step = 'critical action';
  // Allowed: what is refused is the empty body.
  assert.equal((await critical(page)).split(' ')[0], '422');
  await operator('AGE');
  assert.equal(await ask(page, 'operational/leads'), '200');
  assert.equal(await critical(page), '403 OPERATIONAL_403_RECENT_SECOND_FACTOR_REQUIRED');
  await page.goto(CRM + '/second-factor?return_to=/app/contacts');
  const before2 = page.url();
  await page.getByRole('button', { name: 'Identificarme de nuevo' }).click();
  assert.equal(await identify(page, owner, before2), true);
  await at(page, '/app/contacts');
  assert.equal((await critical(page)).split(' ')[0], '422');
  assert(owner.given.includes('recovery'));
  console.log('OK a critical action needs a recent second factor, also with a recovery code');

  step = 'sign-in with a malicious return';
  await page.getByRole('button', { name: 'Cerrar sesión' }).click();
  await page.waitForURL(u => u.origin === issuer);
  await page.goto(CRM + '/login?identity=%3Cimg%3E&return_to=https://evil.example/app');
  await enter(page, '/app/home');
  await ready(page);
  const spent = callbacks.slice(-2);
  const [cookie] = (await context.cookies(CRM)).filter(c => c.name === COOKIE);
  assert(cookie.httpOnly && cookie.secure && cookie.path === '/' && cookie.sameSite === 'Strict');
  assert.equal(await page.evaluate(() => document.cookie), '');
  console.log('OK sign-in with one session for both audiences, and a foreign return is ignored');

  step = 'navigation';
  for (const target of ['/app/leads', '/app/contacts', '/app/agents', '/app/business-context']) {
    await page.goto(CRM + target);
    await ready(page);
    await settled(page);
    assert.equal(path(page), target);
  }
  const answered = api => calls.filter(c => c.url.startsWith(`${CRM}/bff/api/${api}/`));
  assert(answered('operational').length && answered('agent').length);
  assert(calls.every(c => !/^http:\/\/127\.0\.0\.1:1809/.test(c.url)));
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

  step = 'second person';
  const admin = await context.newPage();
  const link = await invite(admin, second);
  await admin.close();
  const elsewhere = await browser.newContext();
  elsewhere.setDefaultTimeout(12000);
  const guest = await elsewhere.newPage();
  await choosePassword(guest, link, colleague.password);
  await guest.goto(CRM + '/login');
  await enter(guest, '/onboarding/company', undefined, colleague);
  // Both at the same time, in both processes of the backend: nobody receives the session of the other.
  const shown = p => p.evaluate(async () => {
    const all = await Promise.all(Array.from({ length: 12 }, async () => (await (await fetch('/bff/session')).json()).data));
    return [...new Set(all.map(d => `${d.user.email} ${d.tenants.length}`))];
  });
  assert.deepEqual(await Promise.all([shown(page), shown(guest)]), [[email + ' 2'], [second + ' 0']]);
  assert.deepEqual(await denied(guest), NOTHING);
  assert.equal(await operator('COUNT'), 2);
  await guest.getByRole('button', { name: 'Cerrar sesión' }).click();
  await guest.waitForURL(u => u.origin === issuer);
  assert.equal(await operator('COUNT'), 1);
  await elsewhere.close();
  console.log('OK two people at the same time, each with their own session');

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
    await settled(tab);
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
  await settled(page);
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
  await page.getByRole('link', { name: 'Contactos', exact: true }).click().catch(() => 0);
  await at(page, '/login');
  assert.equal(new URL(page.url()).searchParams.get('identity'), 'expired');
  await enter(page, new URL(page.url()).searchParams.get('return_to'));
  await ready(page);
  console.log('OK an expired session asks to enter again and returns to the same page');

  step = 'a block';
  await operator('CUT');
  await page.reload();
  await at(page, '/login');
  assert.equal(await operator('COUNT'), 0);
  await enter(page, new URL(page.url()).searchParams.get('return_to'));
  console.log('OK a session from before a block is closed and a new sign-in works');

  step = 'web storage';
  const held = await operator('TOKENS');
  const kept = JSON.stringify(await context.storageState()) + bodies.join('') + await page.content() +
    await page.evaluate(() => JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage)]));
  assert(held.length === 4 && [...held, ...before, ...after].every(t => !kept.includes(t)));
  assert.deepEqual(await page.evaluate(() => Object.keys(localStorage).filter(k => k !== 'theme')), []);
  console.log('OK no token in web storage, cookies, pages or answers');

  step = 'global sign-out';
  const other = tabs[1];
  await other.goto(CRM + '/app/leads');
  await ready(other);
  await page.getByRole('button', { name: 'Cerrar sesión' }).click();
  await page.waitForURL(u => u.origin === issuer);
  await page.getByRole('button', { name: 'Cerrar sesión', exact: true }).click();
  await at(page, '/login');
  await at(other, '/login');
  assert.equal(await operator('COUNT'), 0);
  await context.addCookies([cookie]);
  assert.equal(await session(page), 401);
  await enter(page, '/app/home', true);
  await ready(page);
  console.log('OK sign-out closes every tab, the provider session and the old cookie');

  step = 'passkey';
  const device = await context.newCDPSession(page);
  await device.send('WebAuthn.enable');
  await device.send('WebAuthn.addVirtualAuthenticator', {
    options: { protocol: 'ctap2', transport: 'internal', hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true }
  });
  await page.goto(issuer + '/account/passkeys/');
  await page.fill('[name=name]', 'Lab');
  await page.getByRole('button', { name: 'Crear passkey' }).click();
  await page.waitForURL(issuer + '/account/');
  await page.goto(CRM + '/app/home');
  await ready(page);
  await page.getByRole('button', { name: 'Cerrar sesión' }).click();
  await page.waitForURL(u => u.origin === issuer);
  await page.getByRole('button', { name: 'Cerrar sesión', exact: true }).click();
  await at(page, '/login');
  await page.getByRole('button', { name: 'Continuar con KronIAM' }).click();
  await page.getByRole('link', { name: 'Entrar con una passkey' }).click();
  await page.getByRole('button', { name: 'Continuar', exact: true }).click();
  await at(page, '/app/home');
  assert.equal(await ask(page, 'operational/leads'), '200');
  assert.equal((await critical(page)).split(' ')[0], '422');
  console.log('OK a passkey counts as both factors');

  step = 'sign-in limit';
  const ways = new Set();
  for (let i = 0; i < 70 && !ways.has('/login?identity=limited'); i++) {
    const answer = await context.request.get(CRM + '/bff/login', { maxRedirects: 0, ignoreHTTPSErrors: true });
    ways.add(answer.headers().location.replace(/^http:.*/, 'provider'));
  }
  assert.deepEqual([...ways], ['provider', '/login?identity=limited']);
  await page.goto(CRM + '/login?identity=limited');
  await at(page, '/app/home');
  console.log('OK too many sign-ins from one address wait, and open sessions do not');

  step = 'provider outage';
  await page.goto(CRM + '/app/leads');
  await settled(page);
  await operator('PROVIDER_DOWN');
  bad = [];
  await page.reload();
  await ready(page);
  await settled(page);
  assert.equal(path(page), '/app/leads');
  assert(bad.length && bad.every(s => s === 503));
  console.log('OK a provider outage denies data without pretending the session ended');
} catch (error) {
  await failed(browser, step, error);
} finally {
  await close(browser);
}
