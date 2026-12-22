// Signs the synthetic person in once per application. The JSON goes to the runner's
// pipe, never to a terminal: run_apis.py does not print it.
import './fetch.mjs';
import * as oidc from 'openid-client';
import { chromium } from 'playwright';
import { createServer } from 'node:http';
import { readFileSync } from 'node:fs';

const { issuer, email, password, applications } = JSON.parse(readFileSync(0, 'utf8'));
const callback = 'http://localhost:8801/callback';
const receiver = createServer((_, res) => res.end('<!doctype html><title>Return</title>'));
await new Promise(resolve => receiver.listen(8801, '127.0.0.1', resolve));
const browser = await chromium.launch({ args: ['--no-proxy-server'] });
let step = 'start';
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(12000);
  const result = {};
  for (const [name, { id, secret, resource }] of Object.entries(applications)) {
    step = `${name} authorization`;
    const config = await oidc.discovery(new URL(issuer), id, secret, oidc.ClientSecretBasic(secret),
      { execute: [oidc.allowInsecureRequests] });
    const verifier = oidc.randomPKCECodeVerifier();
    const [state, nonce] = [oidc.randomState(), oidc.randomNonce()];
    await page.goto(oidc.buildAuthorizationUrl(config, {
      redirect_uri: callback, scope: 'openid', resource, state, nonce, prompt: 'consent',
      code_challenge_method: 'S256', code_challenge: await oidc.calculatePKCECodeChallenge(verifier),
    }).href);
    if (await page.locator('[name=password]').count()) {
      await page.fill('[name=email]', email);
      await page.fill('[name=password]', password);
      await page.press('[name=password]', 'Enter');
    }
    await page.getByRole('button', { name: 'Permitir', exact: true }).click();
    await page.waitForURL(url => url.origin + url.pathname === callback, { waitUntil: 'commit' });
    step = `${name} token`;
    const tokens = await oidc.authorizationCodeGrant(config, new URL(page.url()),
      { pkceCodeVerifier: verifier, expectedState: state, expectedNonce: nonce, idTokenExpected: true }, { resource });
    result[name] = { access: tokens.access_token, refresh: tokens.refresh_token,
      id_token: tokens.id_token, sub: tokens.claims().sub };
  }
  process.stdout.write(JSON.stringify(result));
} catch (error) {
  console.error('FAILED', step, error.name, error.code || '', error.cause?.code || '');
  process.exitCode = 1;
} finally {
  receiver.close();
  await browser.close();
}
