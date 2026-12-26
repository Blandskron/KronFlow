// What the two browser checks of the CRM share: the operator, the certificate and the pages of KronIAM.
import { chromium } from 'playwright';
import { execFileSync } from 'node:child_process';
import { createHmac } from 'node:crypto';
import { mkdirSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { createInterface } from 'node:readline';

export const CRM = 'https://127.0.0.1:8802';
const input = createInterface({ input: process.stdin });
const lines = input[Symbol.asyncIterator]();
const read = async () => JSON.parse((await lines.next()).value);
export const operator = async action => { console.log('@' + action); return read(); };
export const config = await read();
export const issuer = config.issuer;

export async function open() {
  // Chromium trusts the certificate of this run as it would any other: the check stays on.
  writeFileSync('/tmp/crm.crt', config.certificate);
  for (const dir of ['.pki/nssdb', '.local/share/pki/nssdb']) {
    const db = `${homedir()}/${dir}`;
    mkdirSync(db, { recursive: true });
    execFileSync('certutil', ['-N', '-d', 'sql:' + db, '--empty-password']);
    execFileSync('certutil', ['-A', '-d', 'sql:' + db, '-n', 'lab', '-t', 'C,,', '-i', '/tmp/crm.crt']);
  }
  return chromium.launch({ args: ['--no-proxy-server'] });
}

/** Addresses may carry codes and pages personal data: only the step, the kind of error and the titles are shown. */
export async function failed(browser, step, error) {
  console.log('FAILED', step, error.name, error.code ?? '', ...[...String(error.stack).matchAll(/(?:bff|companies|crm|withdrawal)\.mjs:\d+/g)].map(m => m[0]));
  for (const page of browser.contexts().flatMap(c => c.pages())) {
    const title = await page.locator('h1').first().innerText({ timeout: 2000 }).catch(() => 'no title');
    console.log('   ', new URL(page.url()).pathname.replace(/[0-9a-f-]{36}|[\w-]{20,}/g, '…'), '·', title.replace(/\S+@\S+/g, '…'));
  }
  process.exitCode = 1;
}

export async function close(browser) {
  await browser.close();
  input.close();
  process.stdin.destroy();
}

/** The code of an authenticator application (RFC 6238). */
function totp(secret, counter) {
  const bits = [...secret.replace(/\s/g, '')].map(c => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(c).toString(2).padStart(5, '0')).join('');
  const key = Buffer.from(bits.match(/.{8}/g).map(b => parseInt(b, 2)));
  const moment = Buffer.alloc(8);
  moment.writeBigUInt64BE(BigInt(counter));
  const digest = createHmac('sha1', key).update(moment).digest();
  return String((digest.readUInt32BE(digest[19] & 15) & 0x7fffffff) % 1e6).padStart(6, '0');
}

/** One person: what they know and what they have. */
export function person(email, password) {
  let secret, used = 0, recovery = [];
  return {
    email, password, given: [],
    /** Configures it in the account page of KronIAM. */
    async protect(page) {
      secret = await page.locator('#secret').innerText();
      used = Math.floor(Date.now() / 30000);
      await page.fill('[name=code]', totp(secret, used));
      await page.press('[name=code]', 'Enter');
      await page.getByText('Guarda tus códigos de recuperación').waitFor();
      recovery = await page.locator('li code').allInnerTexts();
    },
    /** KronIAM accepts each code once. While the application still shows the same one, a recovery code. */
    code() {
      const now = Math.floor(Date.now() / 30000);
      const fresh = now > used;
      this.given.push(fresh ? 'totp' : 'recovery');
      if (!fresh) return recovery.pop();
      used = now;
      return totp(secret, now);
    }
  };
}

/** Follows whatever the provider shows until the browser is back on the CRM. True if it asked for credentials. */
export async function identify(p, who, start = p.url()) {
  let asked = false;
  const back = u => u.origin === CRM && !u.pathname.startsWith('/bff') && u.href !== start;
  for (let i = 0; i < 8; i++) {
    await p.waitForURL(u => back(u) || u.origin === issuer);
    if (new URL(p.url()).origin === CRM) break;
    // KronIAM asks in one page to sign in, and in another to confirm who already did.
    const secret = p.locator('[name=password], [name=confirm_password]'), code = p.locator('[name=code], [name=confirm_code]');
    const fields = secret.or(code), allow = p.getByRole('button', { name: 'Permitir', exact: true });
    // The provider may only be passing through on its way back to the CRM.
    const arrived = p.waitForURL(back).then(() => true);
    if (await Promise.any([arrived, fields.or(allow).first().waitFor().then(() => false)])) break;
    // The page of the code has the same address when it repeats, so wait for the document instead.
    const left = p.waitForEvent('framenavigated', f => f === p.mainFrame());
    if (await fields.count()) {
      asked = true;
      if (await p.locator('[name=email]').count()) await p.fill('[name=email]', who.email);
      if (await secret.count()) await secret.fill(who.password);
      if (await code.count()) await code.fill(who.code());
      await fields.last().press('Enter');
    } else {
      await allow.click();
    }
    await left;
  }
  return asked;
}

export const at = (p, wanted) => p.waitForURL(u => u.origin === CRM && u.pathname === wanted);

export async function enter(p, who, expected) {
  const start = p.url();
  await p.getByRole('button', { name: 'Continuar con KronIAM' }).click();
  const asked = await identify(p, who, start);
  await at(p, expected);
  return asked;
}

/** Creates a person in the console and gives them a password in their own browser. */
export async function invite(admin, email) {
  await admin.goto(issuer + '/console/people/new/');
  await admin.fill('[name=email]', email);
  await admin.getByRole('button', { name: 'Añadir', exact: true }).click();
  return admin.locator('#link').innerText();
}

export async function choosePassword(page, link, password) {
  await page.goto(link);
  for (const field of await page.locator('[type=password]').all()) await field.fill(password);
  await page.locator('[type=password]').last().press('Enter');
  await page.waitForURL(u => u.href !== link);
}
