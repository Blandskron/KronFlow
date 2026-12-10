import {
  clearTokens,
  readAccessToken,
  readRefreshToken,
  readTenantId,
  resetLegacyMigrationForTests,
  writeTenantId,
  writeTokens
} from './token-storage';

describe('token-storage', () => {
  beforeEach(() => {
    localStorage.clear();
    resetLegacyMigrationForTests();
  });

  it('moves sessions stored under the pre-rename keys to the kronflow keys', () => {
    localStorage.setItem('flowkron.access_token', 'legacy-acc');
    localStorage.setItem('flowkron.refresh_token', 'legacy-ref');
    localStorage.setItem('flowkron.tenant_id', '5');

    expect(readAccessToken()).toBe('legacy-acc');
    expect(readRefreshToken()).toBe('legacy-ref');
    expect(readTenantId()).toBe(5);
    expect(localStorage.getItem('kronflow.access_token')).toBe('legacy-acc');
    expect(localStorage.getItem('flowkron.access_token')).toBeNull();
    expect(localStorage.getItem('flowkron.refresh_token')).toBeNull();
  });

  it('keeps the current session when both key generations exist', () => {
    localStorage.setItem('kronflow.access_token', 'current-acc');
    localStorage.setItem('flowkron.access_token', 'legacy-acc');

    expect(readAccessToken()).toBe('current-acc');
    expect(localStorage.getItem('flowkron.access_token')).toBeNull();
  });

  it('stores and reads access, refresh, and tenant id', () => {
    writeTokens({ access: 'acc-1', refresh: 'ref-1' }, 42);

    expect(readAccessToken()).toBe('acc-1');
    expect(readRefreshToken()).toBe('ref-1');
    expect(readTenantId()).toBe(42);
  });

  it('removes tenant id when set to null', () => {
    writeTenantId(99);
    expect(readTenantId()).toBe(99);

    writeTenantId(null);
    expect(readTenantId()).toBeNull();
  });

  it('clears all stored auth keys', () => {
    writeTokens({ access: 'acc-2', refresh: 'ref-2' }, 7);
    clearTokens();

    expect(readAccessToken()).toBeNull();
    expect(readRefreshToken()).toBeNull();
    expect(readTenantId()).toBeNull();
  });
});
