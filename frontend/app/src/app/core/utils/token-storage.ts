import { AuthTokenResponse } from '@domains/auth/domain/auth.model';

const ACCESS_TOKEN_KEY = 'kronflow.access_token';
const REFRESH_TOKEN_KEY = 'kronflow.refresh_token';
const TENANT_ID_KEY = 'kronflow.tenant_id';

// Sessions created before the KronFlow rename used these keys. They are moved to the
// current keys on first read and never written again (remove after 2027-01-31).
const LEGACY_KEYS: ReadonlyArray<readonly [legacy: string, current: string]> = [
  ['flowkron.access_token', ACCESS_TOKEN_KEY],
  ['flowkron.refresh_token', REFRESH_TOKEN_KEY],
  ['flowkron.tenant_id', TENANT_ID_KEY]
];

let legacyMigrated = false;

export function migrateLegacyTokenKeys(): void {
  if (legacyMigrated) {
    return;
  }
  legacyMigrated = true;
  for (const [legacy, current] of LEGACY_KEYS) {
    const value = rawGet(legacy);
    if (value !== null && rawGet(current) === null) {
      safeSet(current, value);
    }
    safeRemove(legacy);
  }
}

function safeGet(key: string): string | null {
  migrateLegacyTokenKeys();
  return rawGet(key);
}

function rawGet(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeSet(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Storage no disponible o cuota excedida
  }
}

function safeRemove(key: string): void {
  try {
    localStorage.removeItem(key);
  } catch {
    // Storage no disponible
  }
}

export function readAccessToken(): string | null {
  return safeGet(ACCESS_TOKEN_KEY);
}

export function readRefreshToken(): string | null {
  return safeGet(REFRESH_TOKEN_KEY);
}

export function readTenantId(): number | null {
  const raw = safeGet(TENANT_ID_KEY);
  return raw ? Number(raw) : null;
}

export function writeTokens(tokens: AuthTokenResponse, tenantId?: number | null): void {
  safeSet(ACCESS_TOKEN_KEY, tokens.access);
  safeSet(REFRESH_TOKEN_KEY, tokens.refresh);
  writeTenantId(tenantId ?? null);
}

export function writeTenantId(tenantId: number | null): void {
  if (tenantId) {
    safeSet(TENANT_ID_KEY, String(tenantId));
    return;
  }
  safeRemove(TENANT_ID_KEY);
}

export function clearTokens(): void {
  safeRemove(ACCESS_TOKEN_KEY);
  safeRemove(REFRESH_TOKEN_KEY);
  safeRemove(TENANT_ID_KEY);
  for (const [legacy] of LEGACY_KEYS) {
    safeRemove(legacy);
  }
}

/** Test hook: lets a spec exercise the one-time migration again. */
export function resetLegacyMigrationForTests(): void {
  legacyMigrated = false;
}
