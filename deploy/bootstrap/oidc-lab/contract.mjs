// What KronFlow will rely on beyond the basic sign-in: how the person signed in,
// their organization, access policies and sign-out by POST. Disposable issuer only.
import * as oidc from 'openid-client';
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

/** RFC 6238 code. `ahead` uses the next period: a code cannot be used twice. */
function totp(secret, ahead = 0) {
  const bits = [...secret].map(c => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(c).toString(2).padStart(5, '0')).join('');
  const key = Buffer.from(bits.match(/.{8}/g).map(byte => parseInt(byte, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000) + ahead));
  const mac = createHmac('sha1', key).update(counter).digest();
  return String((mac.readUInt32BE(mac[19] & 15) & 0x7fffffff) % 1e6).padStart(6, '0');
}

export async function checkContract({page, web, api, issuer, callback, logout, clients, authorize, mark}) {
  const introspect = token => oidc.tokenIntrospection(api, token);

  mark('sign-in claims');
  // acr_values asks for two factors, but this person has only a password.
  const first = await authorize({login: true, params: {acr_values: '2'}});
  const claims = first.claims();
  assert.deepEqual([claims.amr, claims.acr], [['pwd'], '1']);
  assert(Math.abs(Date.now() / 1000 - claims.auth_time) < 60);
  assert.match(claims.organization, UUID);
  const active = await introspect(first.access_token);
  const person = await oidc.fetchUserInfo(web, first.access_token, claims.sub);
  assert.deepEqual([active.organization, person.organization], [claims.organization, claims.organization]);
  // B3: an API cannot know how the person signed in. If this fails, the gap may be closed.
  for (const name of ['acr', 'amr', 'auth_time']) assert(!(name in active), name);
  // Since 1.1.0 it does know when the token was issued.
  assert(Math.abs(Date.now() / 1000 - active.iat) < 60);
  console.log('OK amr, acr, auth_time and organization; acr_values does not force a second factor');

  mark('recent sign-in');
  await new Promise(resolve => setTimeout(resolve, 1100));
  const again = await authorize({confirm: true, params: {prompt: 'login consent'}});
  assert(again.claims().auth_time > claims.auth_time);
  console.log('OK prompt=login asks for the password again and renews auth_time');

  mark('access policy');
  await page.goto(`${issuer}/console/organizations/${claims.organization}/policies/`);
  await page.getByLabel('Exigir segundo factor').check();
  await page.getByRole('button', {name: 'Guardar', exact: true}).click();
  await page.locator('[name=code]').waitFor();
  assert.equal((await introspect(again.access_token)).active, false);
  await assert.rejects(oidc.refreshTokenGrant(web, again.refresh_token), {error: 'invalid_grant'});
  console.log('OK a stricter policy closes open tokens at once');

  mark('second factor');
  const secret = (await page.locator('main code').first().innerText()).replace(/\s/g, '');
  await page.fill('[name=code]', totp(secret));
  await page.press('[name=code]', 'Enter');
  await page.getByRole('heading', {name: 'Guarda tus códigos de recuperación'}).waitFor();
  await page.context().clearCookies();
  const strong = await authorize({login: true, otp: () => totp(secret, 1)});
  assert.equal(strong.claims().acr, '2');
  assert(['pwd', 'otp', 'mfa'].every(value => strong.claims().amr.includes(value)));
  assert.equal(strong.claims().sub, claims.sub);
  assert.equal((await introspect(strong.access_token)).active, true);
  console.log('OK second factor gives acr 2 and keeps the same sub');

  mark('POST sign-out');
  const post = fields => page.evaluate(([action, values]) => {
    const form = Object.assign(document.createElement('form'), {method: 'post', action});
    for (const [name, value] of Object.entries(values)) {
      form.append(Object.assign(document.createElement('input'), {type: 'hidden', name, value}));
    }
    document.body.append(form);
    form.submit();
  }, [web.serverMetadata().end_session_endpoint, fields]);
  const back = page.url();
  const state = oidc.randomState();
  const fields = {id_token_hint: strong.id_token, client_id: clients.browser.id, state};
  await post({...fields, post_logout_redirect_uri: logout + '-other'});
  await page.waitForURL(url => url.origin === issuer);
  await page.waitForLoadState();
  assert.equal(new URL(page.url()).origin, issuer);
  assert.equal((await introspect(strong.access_token)).active, true);
  await page.goto(new URL(back).origin + new URL(callback).pathname);
  await post({...fields, post_logout_redirect_uri: logout});
  await page.getByRole('button', {name: 'Cerrar sesión', exact: true}).click();
  await page.waitForURL(url => url.origin + url.pathname === logout);
  assert.equal(new URL(page.url()).searchParams.get('state'), state);
  await page.goto(issuer + '/account/');
  await page.locator('[name=password]').waitFor();
  console.log('OK sign-out by POST; an unregistered return address is not followed');
}
