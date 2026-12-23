// Independent relying party. No KronFlow database, JWT keys or provider SDK.
import './fetch.mjs';
import { checkContract } from './contract.mjs';
import * as oidc from 'openid-client';
import { chromium } from 'playwright';
import {createServer} from 'node:http';
import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { homedir } from 'node:os';

const input = createInterface({input: process.stdin});
const lines = input[Symbol.asyncIterator]();
let step = 'configuration';
let browser, receiver;

async function run() {
  const cfg = JSON.parse((await lines.next()).value);
  const {issuer, resource, callback, logout, clients, email, password} = cfg;
  const url = new URL(issuer);
  const rotate = process.argv.includes('--fixture') && cfg.rotate === true;
  const local = process.argv.includes('--loopback') && issuer === 'http://localhost:8000';
  assert.equal(url.origin, issuer);
  assert(local || url.protocol === 'https:');
  assert.equal(new Set(Object.values(clients).map(c => c.secret)).size, 3);
  for (const client of Object.values(clients)) assert(client.id && client.secret);
  const ca = process.env.NODE_EXTRA_CA_CERTS;
  if (ca) {
    for (const dir of ['.pki/nssdb', '.local/share/pki/nssdb']) {
      const db = homedir() + '/' + dir;
      mkdirSync(db, {recursive:true});
      execFileSync('certutil', ['-N', '-d', 'sql:'+db, '--empty-password']);
      execFileSync('certutil', ['-A','-d','sql:'+db,'-n','lab','-t','C,,','-i',ca]);
    }
  }

  step = 'discovery';
  async function discover(client) {
    const config = await oidc.discovery(url, client.id, client.secret,
      oidc.ClientSecretBasic(client.secret), local ? {execute:[oidc.allowInsecureRequests]} : undefined);
    const metadata = config.serverMetadata();
    assert.equal(metadata.issuer, issuer);
    for (const key of ['authorization_endpoint','token_endpoint','jwks_uri','introspection_endpoint',
      'revocation_endpoint','end_session_endpoint','userinfo_endpoint']) {
      assert.equal(new URL(metadata[key]).origin, issuer);
    }
    assert(metadata.code_challenge_methods_supported.includes('S256'));
    oidc.enableNonRepudiationChecks(config);
    return config;
  }
  let web = await discover(clients.browser);
  const api = await discover(clients.operational);
  const other = await discover(clients.agent);
  const meta = web.serverMetadata();
  async function keys() {
    const response = await fetch(meta.jwks_uri, {redirect:'error'});
    assert(response.ok);
    const {keys} = await response.json();
    assert(keys.length && keys.every(k => k.kid && !k.d));
    return keys.map(k => k.kid);
  }
  const before = await keys();
  console.log('OK discovery, issuer and JWKS');
  step = 'browser';
  browser = await chromium.launch({args:['--no-proxy-server']});
  const page = await browser.newPage();
  page.setDefaultTimeout(12000);
  const target = new URL(callback);
  assert.equal(target.hostname,'localhost');
  assert.equal(new URL(logout).origin,target.origin);
  receiver = createServer((req,res) => {
    const path = new URL(req.url,target).pathname;
    res.writeHead([target.pathname,new URL(logout).pathname].includes(path) ? 200 : 404,
      {'Cache-Control':'no-store','Referrer-Policy':'no-referrer','Content-Type':'text/html'});
    res.end('<!doctype html><title>Return</title>');
  });
  await new Promise((resolve,reject) => receiver.once('error',reject).listen(Number(target.port),'127.0.0.1',resolve));

  // Each one spoils a single value of an otherwise valid answer of the provider.
  const denied = (url,checks,expected) =>
    assert.rejects(oidc.authorizationCodeGrant(web,url,checks,{resource}),expected);
  const rejects = {
    async response(url,checks) {
      const forged = new URL(url);
      forged.searchParams.set('iss','https://other.example.test');
      await denied(forged,checks,{code:'OAUTH_INVALID_RESPONSE'});
      await denied(url,{...checks,expectedState:oidc.randomState()},{code:'OAUTH_INVALID_RESPONSE'});
    },
    nonce:(url,checks) => denied(url,{...checks,expectedNonce:oidc.randomNonce()},
      {code:'OAUTH_JWT_CLAIM_COMPARISON_FAILED'}),
    async signature(url,checks) {
      web[oidc.customFetch] = async (...request) => {
        const response = await fetch(...request);
        if (request[0] !== meta.token_endpoint) return response;
        const body = await response.json();
        const [header,payload,signature] = body.id_token.split('.');
        body.id_token = [header,payload,(signature[0] === 'A' ? 'B' : 'A') + signature.slice(1)].join('.');
        return Response.json(body);
      };
      try {
        await denied(url,checks,err => /signature/i.test(err.message + err.cause?.message));
      } finally { web[oidc.customFetch] = undefined; }
    },
    pkce:(url,checks) => denied(url,{...checks,pkceCodeVerifier:oidc.randomPKCECodeVerifier()},
      {error:'invalid_grant'}),
  };
  async function authorize({login = false, negative, confirm = false, otp, params = {}} = {}) {
    const verifier = oidc.randomPKCECodeVerifier();
    const nonce = oidc.randomNonce();
    const state = oidc.randomState();
    const auth = oidc.buildAuthorizationUrl(web, {
      redirect_uri:callback, scope:'openid profile email', resource, nonce, state,
      prompt:'consent', code_challenge_method:'S256',
      code_challenge:await oidc.calculatePKCECodeChallenge(verifier), ...params
    });
    step = 'authorize';
    await page.goto(auth.href);
    if (login) {
      step = 'sign-in';
      assert.equal(new URL(page.url()).origin, issuer);
      await page.fill('[name=email]',email);
      await page.fill('[name=password]',password);
      await page.press('[name=password]', 'Enter');
      if (otp) {
        step = 'second factor';
        await page.fill('[name=code]',otp());
        await page.press('[name=code]', 'Enter');
      }
    }
    if (confirm) {
      step = 'password again';
      await page.fill('[name=confirm_password]',password);
      await page.press('[name=confirm_password]', 'Enter');
    }
    step = 'consent';
    await page.getByRole('button', {name:'Permitir',exact:true}).click();
    step = 'callback';
    await page.waitForURL(u => u.origin + u.pathname === callback, {waitUntil:'commit'});
    step = 'authorization code and signed ID token';
    const returned = new URL(page.url());
    const checks = {pkceCodeVerifier:verifier, expectedState:state, expectedNonce:nonce, idTokenExpected:true};
    if (negative) {
      step = 'negative ' + negative;
      await rejects[negative](returned,checks);
      return;
    }
    const result = await oidc.authorizationCodeGrant(web,returned,checks,{resource});
    assert(result.claims().sub && result.refresh_token);
    assert.equal(result.claims().iss,issuer);
    return result;
  }
  const first = await authorize({login:true});
  step = 'introspection';
  const active = await oidc.tokenIntrospection(api, first.access_token);
  assert.equal(active.active,true);
  assert.equal(active.sub,first.claims().sub);
  assert.deepEqual([active.aud].flat(),[resource]);
  assert.equal((await oidc.tokenIntrospection(other,first.access_token)).active,false);
  console.log('OK Chromium login, PKCE S256, state, nonce, signature, audience and cross-API denial');

  if (rotate) {
    for (const negative of Object.keys(rejects)) await authorize({negative});
    console.log('OK wrong issuer, state, nonce, ID token signature and PKCE verifier rejected');
  }
  step = 'refresh rotation';
  const next = await oidc.refreshTokenGrant(web,first.refresh_token);
  assert(next.refresh_token && next.refresh_token !== first.refresh_token);
  assert.equal((await oidc.tokenIntrospection(api,next.access_token)).active,true);
  step = 'revocation';
  await oidc.tokenRevocation(web,next.access_token);
  assert.equal((await oidc.tokenIntrospection(api,next.access_token)).active,false);
  await oidc.tokenRevocation(web,next.refresh_token,{token_type_hint:'refresh_token'});
  await assert.rejects(oidc.refreshTokenGrant(web,next.refresh_token),{error:'invalid_grant'});
  console.log('OK refresh rotation and access revocation');
  if (rotate) {
    step = 'key rotation';
    console.log('ROTATE');
    assert.equal((await lines.next()).value,'rotated');
    const after = await keys();
    assert(after.some(k => !before.includes(k)) && before.every(k => after.includes(k)));
    console.log('OK JWKS overlap');
    // Planned activation is delayed by two hours by KronIAM. Exercise the
    // separate immediate-replacement policy only on this disposable issuer.
    console.log('REPLACE');
    assert.equal((await lines.next()).value,'rotated');
    const fresh = await keys();
    assert(before.every(k => !fresh.includes(k)));
    web = await discover(clients.browser);
  }
  const second = await authorize();
  if (rotate) {
    step = 'replacement signing key';
    const kid = JSON.parse(Buffer.from(second.id_token.split('.')[0],'base64url')).kid;
    assert(!before.includes(kid) && (await keys()).includes(kid));
    console.log('OK new signing key verified');
  }
  step = 'logout';
  const state = oidc.randomState();
  const end = oidc.buildEndSessionUrl(web,{client_id:clients.browser.id,
    post_logout_redirect_uri:logout,state});
  await page.goto(end.href);
  await page.getByRole('button', {name:'Cerrar sesión',exact:true}).click();
  await page.waitForURL(u => u.origin + u.pathname === logout);
  assert.equal(new URL(page.url()).searchParams.get('state'),state);
  step = 'session closed';
  const silent = oidc.buildAuthorizationUrl(web,{redirect_uri:callback,scope:'openid',
    prompt:'none',state,code_challenge_method:'S256',
    code_challenge:await oidc.calculatePKCECodeChallenge(oidc.randomPKCECodeVerifier())});
  await page.goto(silent.href);
  await page.waitForURL(u => u.origin + u.pathname === callback);
  assert.equal(new URL(page.url()).searchParams.get('error'),'login_required');
  assert.equal(new URL(page.url()).searchParams.get('state'),state);
  console.log('OK RP logout and login_required');
  if (rotate) {
    // It changes the access policy, so other consumers must have finished.
    console.log('CONTRACT');
    assert.equal((await lines.next()).value,'ready');
    await checkContract({page, web, api, issuer, callback, logout, clients, authorize,
      mark:name => { step = name; }});
  }
}

try { await run(); }
catch (err) {
  // Never print request URLs, token responses, browser traces or credentials.
  console.error('FAILED',step,err.name,err.code || '',err.cause?.code || '');
  process.exitCode = 1;
} finally { receiver?.close(); await browser?.close(); input.close(); process.stdin.destroy(); }
