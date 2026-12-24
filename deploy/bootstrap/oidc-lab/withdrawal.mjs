// How long a withdrawn access survives. Every person has two tabs, one in the background, and an answer in progress.
// All of them lose it at about the same time, and the clock is monotonic. The worst value is what counts.
import assert from 'node:assert/strict';
import { CRM, at, choosePassword, close, config, enter, failed, invite, issuer, open, operator, person } from './crm.mjs';

const LIMIT = 60;
const browser = await open();
let step = 'start';
setTimeout(() => { console.log('FAILED', step, 'took too long'); process.exit(1); }, 240000).unref();
const now = () => performance.now() / 1000;

try {
  step = 'console';
  const owner = person(config.email, config.password);
  const desk = await browser.newContext();
  desk.setDefaultTimeout(15000);
  const admin = await desk.newPage();
  await admin.goto(issuer + '/login/?next=/console/people/');
  await admin.fill('[name=email]', owner.email);
  await admin.fill('[name=password]', owner.password);
  await admin.press('[name=password]', 'Enter');
  await admin.waitForURL(issuer + '/console/people/');

  step = 'people';
  const team = {};
  for (const name of config.cases) {
    const email = name + '@example.com';
    team[name] = { who: person(email, config.password), link: await invite(admin, email) };
    await admin.goto(issuer + '/console/people/?q=' + encodeURIComponent(email));
    team[name].page = await admin.getByRole('link', { name: email }).getAttribute('href');
  }
  const id = path => path.match(/[0-9a-f-]{36}/)[0];
  await operator('TEAM ' + JSON.stringify(Object.fromEntries(Object.entries(team).map(([name, one]) => [name, id(one.page)]))));

  step = 'sign-in';
  const ready = p => p.locator('#workspace-content').waitFor();
  async function browserOf(one) {
    const context = await browser.newContext();
    context.setDefaultTimeout(30000);
    const page = await context.newPage();
    return { context, page };
  }
  async function signIn([name, one]) {
    const { context, page } = await browserOf(one);
    await choosePassword(page, one.link, one.who.password);
    await page.goto(CRM + '/login?return_to=/app/leads');
    await enter(page, one.who, '/app/leads');
    one.tabs = [page, await context.newPage()];
    await one.tabs[1].goto(CRM + '/app/contacts');
    await Promise.all(one.tabs.map(ready));
    await page.bringToFront();
    if (name === 'everywhere') {
      const other = await browserOf(one);
      await other.page.goto(CRM + '/login');
      await enter(other.page, one.who, '/app/home');
      one.other = other.page;
    }
  }
  // Three at a time: they are different people in different browsers.
  const waiting = Object.entries(team);
  while (waiting.length) await Promise.all(waiting.splice(0, 3).map(signIn));
  console.log(`OK ${config.cases.length} people with two tabs each and no second factor, because they manage nobody`);

  step = 'answers in progress';
  for (const one of Object.values(team)) {
    await one.tabs[0].evaluate(async () => {
      const { data } = await (await fetch('/bff/session')).json();
      const answer = await fetch('/bff/api/agent/slow', { headers: { 'X-KronFlow-CSRF': data.csrf_token, 'X-Tenant-ID': String(data.tenant.id) } });
      const reader = answer.body.getReader();
      window.received = 0;
      const drain = async () => {
        for (;;) {
          const { done, value } = await reader.read();
          if (done) return 'complete';
          window.received += value.length;
        }
      };
      window.answer = answer.ok ? drain().catch(() => 'cut') : Promise.resolve('refused with ' + answer.status);
    });
  }

  step = 'withdrawal';
  const seen = {};
  // A tab leaves the CRM. One whose role or plan changed stays, and has to show the new one.
  const learned = (page, changed) => changed
    ? page.waitForResponse(async r => r.url().endsWith('/session/watch') && r.ok() && changed((await r.json()).data), { timeout: LIMIT * 1000 })
    : page.waitForURL(u => u.pathname === '/login', { timeout: LIMIT * 1000 });
  const changes = { role: d => d.roles.join() === 'VIEWER', plan: d => d.subscription.plan === 'enterprise' };
  const act = {
    suspended: async one => {
      await admin.goto(issuer + one.page);
      const start = now();
      await admin.getByRole('button', { name: 'Suspender' }).click();
      return start;
    },
    deleted: async one => {
      await admin.goto(issuer + one.page + 'delete/');
      await admin.check('[name=confirm]');
      const start = now();
      await admin.getByRole('button', { name: 'Dar de baja' }).click();
      return start;
    },
    everywhere: async one => {
      const start = now();
      assert.equal(await one.other.evaluate(async () => {
        const { data } = await (await fetch('/bff/session')).json();
        const headers = { 'Content-Type': 'application/json', 'X-KronFlow-CSRF': data.csrf_token };
        return (await fetch('/bff/logout', { method: 'POST', headers, body: '{"everywhere":true}' })).status;
      }), 200);
      return start;
    },
    default: async (one, name) => {
      const start = now();
      await operator('WITHDRAW ' + name);
      return start;
    }
  };
  const waits = [];
  for (const [name, one] of Object.entries(team)) {
    if (name === 'untouched') continue;
    const heard = one.tabs.map(tab => learned(tab, changes[name]).then(now));
    const cut = one.tabs[0].evaluate(() => window.answer).then(how => [how, now()], () => ['cut', now()]);
    heard.forEach(wait => wait.catch(() => 0));  // If the action below fails, that is the error to report.
    const start = await (act[name] ?? act.default)(one, name);
    waits.push(Promise.all([...heard, cut]).then(([first, second, [how, end]]) => {
      if (how !== 'cut') console.log(`   ${name}: the answer was ${how} after ${(end - start).toFixed(1)} s`);
      assert.equal(how, 'cut');
      seen[name] = [first, second, end].map(t => t - start);
    }));
  }
  await Promise.all(waits);
  for (const [name, [first, second, end]] of Object.entries(seen)) {
    console.log(`   ${name.padEnd(11)} tab ${first.toFixed(1)} s, background tab ${second.toFixed(1)} s, answer ${end.toFixed(1)} s`);
  }
  const worst = Math.max(...Object.values(seen).flat());
  assert(worst < LIMIT);
  console.log(`OK the worst of ${Object.values(seen).flat().length} withdrawals took ${worst.toFixed(1)} s`);

  step = 'afterwards';
  const { untouched, ...others } = team;
  const before = await untouched.tabs[0].evaluate(() => window.received);
  await untouched.tabs[0].waitForTimeout(1500);
  assert(await untouched.tabs[0].evaluate(() => window.received) > before);
  assert.equal(new URL(untouched.tabs[1].url()).pathname, '/app/contacts');
  const status = (p, url) => p.evaluate(async u => (await fetch(u)).status, url);
  for (const [name, one] of Object.entries(others)) assert((name in changes ? [200] : [204, 401]).includes(await status(one.tabs[0], '/bff/session')), name);
  await at(others.role.tabs[0], '/app/leads');
  console.log('OK who kept the access noticed nothing, and the closed sessions stay closed');
} catch (error) {
  await failed(browser, step, error);
} finally {
  await close(browser);
}
