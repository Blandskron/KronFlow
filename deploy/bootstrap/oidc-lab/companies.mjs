// A company from nothing: who creates it, who administers the installation, who is invited and what each one may do.
import assert from 'node:assert/strict';
import { CRM, at, choosePassword, close, config, enter, failed, identify, invite, issuer, open, operator, person } from './crm.mjs';

const browser = await open();
let step = 'start';
setTimeout(() => { console.log('FAILED', step, 'took too long'); process.exit(1); }, 240000).unref();

try {
  const addresses = [];
  async function fresh() {
    const context = await browser.newContext();
    context.setDefaultTimeout(30000);
    context.on('request', r => addresses.push(r.url()));
    return context.newPage();
  }
  const post = (p, url, body) => p.evaluate(async ([u, b]) => {
    const { data } = await (await fetch('/bff/session')).json();
    const answer = await fetch(u, {
      method: 'POST', body: JSON.stringify(b),
      headers: { 'Content-Type': 'application/json', 'X-KronFlow-CSRF': data.csrf_token, 'X-Tenant-ID': String(data.tenant?.id ?? '') }
    });
    const found = await answer.json();
    return [answer.status, answer.ok ? found.data : (found.error_code ?? found.code).replace(/^OPERATIONAL_\d+_/, '')];
  }, [url, body]);
  const session = p => p.evaluate(async () => (await (await fetch('/bff/session')).json()).data);

  step = 'a new company';
  const owner = person(config.email, config.password);
  await operator('VERIFY ' + owner.email);
  const desk = await fresh();
  await desk.goto(CRM + '/login');
  // Auth has another person with this email, who owns two companies. It gives nothing.
  await enter(desk, owner, '/onboarding/company');
  await desk.getByLabel('Nombre de empresa').fill('Cafetería Ñandú');
  await desk.getByRole('button', { name: 'Crear empresa y continuar' }).click();
  await at(desk, '/second-factor');
  const account = await desk.context().newPage();
  await account.goto(await desk.getByRole('link', { name: 'Configurar en KronIAM' }).getAttribute('href'));
  await owner.protect(account);
  await account.close();
  const start = desk.url();
  await desk.getByRole('button', { name: 'Ya lo configuré, continuar' }).click();
  await identify(desk, owner, start);
  await at(desk, '/app/home');
  const company = await session(desk);
  assert.deepEqual([company.tenants.length, company.tenant.name, company.roles], [1, 'Cafetería Ñandú', ['TENANT_OWNER']]);
  assert.deepEqual(await post(desk, '/bff/companies', { name: 'Otra' }).then(([status, { tenant }]) => [status, tenant.id]), [200, company.tenant.id]);
  console.log('OK a new person creates one company, owns it and enters with a second factor');

  step = 'the company';
  await desk.goto(CRM + '/app/settings');
  await desk.getByLabel('Razón social').fill('Ñandú SpA');
  await desk.getByRole('button', { name: 'Guardar' }).click();
  await desk.getByText('Empresa actualizada.').waitFor();
  await desk.reload();
  await desk.waitForFunction(() => document.querySelector('[formcontrolname=legal_name]')?.value === 'Ñandú SpA');
  console.log('OK the owner edits the company');

  step = 'invitations';
  const team = () => desk.goto(CRM + '/app/settings?tab=team');
  async function offer(email, role) {
    await team();
    await desk.getByLabel('Correo de la persona invitada').fill(email);
    await desk.getByLabel('Rol de la persona invitada').selectOption(role);
    await desk.getByRole('button', { name: 'Invitar' }).click();
    return desk.getByLabel('Enlace de invitación').inputValue();
  }
  /** Opens the invitation with their own account, and comes back to it. */
  async function answer(email, link, verified, button) {
    const page = await fresh();
    await choosePassword(page, await invite(account2, email), config.password);
    if (verified) await operator('VERIFY ' + email);
    await page.goto(link);
    await page.waitForURL(CRM + '/invitation');
    await page.getByRole('button', { name: 'Continuar con KronIAM' }).click();
    const wanted = page.getByRole('button', { name: button });
    await Promise.any([page.waitForURL(u => u.origin === issuer), wanted.waitFor()]);
    await identify(page, person(email, config.password), '');
    await wanted.waitFor();
    return page;
  }
  const account2 = await desk.context().newPage();
  const link = await offer('guest@example.com', 'VENDEDOR');
  const guest = await answer('guest@example.com', link, true, 'Aceptar y entrar');
  await guest.getByRole('button', { name: 'Aceptar y entrar' }).click();
  await at(guest, '/app/home');
  assert.deepEqual(await session(guest).then(s => [s.tenant.id, s.roles, s.second_factor_required]), [company.tenant.id, ['VENDEDOR'], false]);
  await guest.goto(link);
  await guest.getByRole('heading', { name: 'Esta invitación ya no sirve' }).waitFor();
  console.log('OK who proves the invited email enters with that role, once');

  step = 'without a verified email';
  const other = await offer('other@example.com', 'VIEWER');
  const unknown = await answer('other@example.com', other, false, 'Pedir entrar');
  await unknown.getByRole('button', { name: 'Pedir entrar' }).click();
  await unknown.getByText('Ya pediste entrar').waitFor();
  assert.equal((await session(unknown)).tenants.length, 0);
  // Somebody else with the same link.
  assert.deepEqual(await post(guest, '/bff/invitations/accept', { token: other.split('token=')[1] }), [403, 'INVITATION_EMAIL_MISMATCH']);
  await team();
  await desk.getByRole('button', { name: 'Aprobar' }).click();
  // Their tab learns it by itself.
  await at(unknown, '/app/home');
  assert.deepEqual((await session(unknown)).roles, ['VIEWER']);
  await team();
  await desk.getByText('correo sin verificar').first().waitFor();
  console.log('OK who cannot prove it waits until the team approves them');

  step = 'roles';
  const row = desk.locator('.member').filter({ hasText: 'guest@example.com' });
  await row.getByLabel('Rol del miembro').selectOption('VIEWER');
  const learned = guest.waitForResponse(async r => r.url().endsWith('/session/watch') && r.ok() && (await r.json()).data.roles.join() === 'VIEWER');
  await row.getByRole('button', { name: 'Guardar rol' }).click();
  await desk.getByText('Rol actualizado.').waitFor();
  await learned;
  assert.deepEqual(await post(guest, '/bff/api/operational/company/invitations', { email: 'x@example.com' }).then(([status]) => status), 403);
  await row.getByRole('button', { name: 'Revocar miembro' }).click();
  await desk.getByText('Miembro revocado.').waitFor();
  await guest.waitForURL(u => ['/login', '/onboarding/company', '/app/home'].includes(u.pathname));
  assert.equal((await session(guest))?.tenants.length ?? 0, 0);
  console.log('OK a role and a removal reach an open tab');

  step = 'plan';
  const plan = `/bff/companies/${company.tenant.id}/plan`;
  assert.deepEqual(await post(unknown, plan, { plan: 'pro' }), [403, 'IDENTITY_DENIED']);
  assert.deepEqual(await post(desk, plan, { plan: 'pro' }), [200, { tenant_id: company.tenant.id, plan: 'pro', status: 'active' }]);
  assert.equal((await session(desk)).subscription.plan, 'pro');
  console.log('OK only the first administrator changes a plan');

  const tokens = [link, other].map(l => l.split('token=')[1]);
  assert(addresses.length && !addresses.some(url => tokens.some(token => url.split('#')[0].includes(token))));
  assert.equal(await guest.evaluate(() => sessionStorage.length), 0);
  console.log('OK no invitation token in an address or left in the browser');
} catch (error) {
  await failed(browser, step, error);
} finally {
  await close(browser);
}
