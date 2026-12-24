import { DOCUMENT } from '@angular/core';
import { HttpClient, HttpErrorResponse, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';
import { vi } from 'vitest';
import {
  AGENT_CORE_API_BASE_URL,
  API_BASE_URL,
  BFF_BASE_URL,
  OPERATIONAL_API_BASE_URL,
  isWithin
} from '@core/config/api.config';
import { authInterceptor } from '@core/interceptors/auth.interceptor';
import { AuthService } from './auth-api.service';
import { TenantService } from './tenant.service';

const TENANT = { id: 3, slug: 'uno', name: 'Uno', status: 'active', plan: 'pro', subscription_status: 'active' };
const SESSION = {
  csrf_token: 'csrf-1',
  expires_at: 1,
  user: { id: 7, email: 'person@example.test', is_active: true, profile: { display_name: 'Persona', email_verified_at: null, mfa_enabled: false, mfa_confirmed_at: null } },
  tenant: TENANT,
  tenants: [{ id: 3, name: 'Uno' }, { id: 4, name: 'Dos' }],
  membership: null,
  roles: ['TENANT_OWNER'],
  permissions: ['crm.read'],
  subscription: null,
  onboarding_required: false,
  second_factor_required: false,
  second_factor_url: 'https://id.example.test/account/second-factor/',
  session: null
};

describe('KronIAM session', () => {
  let http: HttpClient;
  let mock: HttpTestingController;
  let auth: AuthService;
  const location = { assign: vi.fn(), reload: vi.fn() };
  const router = { navigate: vi.fn(() => Promise.resolve(true)), url: '/app/leads?q=private#x' };

  function setup(bff: string | null): void {
    // Only `location` is replaced: jsdom cannot navigate.
    const page = new Proxy(document, {
      get: (target, key) => {
        if (key === 'location') return location;
        const value = Reflect.get(target, key, target);
        return typeof value === 'function' ? value.bind(target) : value;
      }
    });
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
        { provide: BFF_BASE_URL, useValue: bff },
        { provide: Router, useValue: router },
        { provide: DOCUMENT, useValue: page }
      ]
    });
    http = TestBed.inject(HttpClient);
    mock = TestBed.inject(HttpTestingController);
    auth = TestBed.inject(AuthService);
  }

  function start(): void {
    auth.restoreExternalSession().subscribe();
    mock.expectOne('/bff/session').flush({ data: SESSION });
  }

  beforeEach(() => {
    localStorage.clear();
    vi.clearAllMocks();
  });

  afterEach(() => {
    mock.verify();
    localStorage.clear();
  });

  it('does nothing in a build without the option', () => {
    localStorage.setItem('kronflow.access_token', 'legacy');
    setup(null);
    let done = false;
    auth.restoreExternalSession().subscribe(() => (done = true));
    expect(done).toBe(true);
    expect(auth.externalLoginEnabled).toBe(false);
    expect(auth.isAuthenticated()).toBe(true);
  });

  it('keeps the Auth session when there is no KronIAM session or no answer', () => {
    localStorage.setItem('kronflow.access_token', 'legacy');
    localStorage.setItem('kronflow.tenant_id', '9');
    setup('/bff');
    auth.restoreExternalSession().subscribe();
    mock.expectOne('/bff/session').flush(null, { status: 204, statusText: 'No Content' });
    auth.restoreExternalSession().subscribe();
    mock.expectOne('/bff/session').error(new ProgressEvent('error'));
    http.get(`${OPERATIONAL_API_BASE_URL}/leads`).subscribe();
    const request = mock.expectOne(`${OPERATIONAL_API_BASE_URL}/leads`).request;
    expect(request.headers.get('Authorization')).toBe('Bearer legacy');
    expect(request.headers.get('X-Tenant-ID')).toBe('9');
  });

  it('routes both APIs through the session backend and stores nothing', () => {
    localStorage.setItem('kronflow.access_token', 'legacy');
    localStorage.setItem('kronflow.refresh_token', 'legacy');
    setup('/bff');
    start();
    http.get(`${OPERATIONAL_API_BASE_URL}/leads`, { params: { limit: 5 } }).subscribe();
    http.post(`${AGENT_CORE_API_BASE_URL}/context`, {}).subscribe();
    for (const [url, method] of [['/bff/api/operational/leads?limit=5', 'GET'], ['/bff/api/agent/context', 'POST']]) {
      const { request } = mock.expectOne({ url, method });
      expect(request.headers.get('X-KronFlow-CSRF')).toBe('csrf-1');
      expect(request.headers.get('X-Tenant-ID')).toBe('3');
      expect(request.headers.has('Authorization')).toBe(false);
    }
    expect(auth.isAuthenticated()).toBe(true);
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it('never calls Auth on behalf of a KronIAM account', () => {
    setup('/bff');
    start();
    let failure: HttpErrorResponse | undefined;
    http.get(`${API_BASE_URL}/tenants/3/members/`).subscribe({ error: (error) => (failure = error) });
    expect(failure?.status).toBe(403);
  });

  it('sends no credentials or identifiers to other origins', () => {
    localStorage.setItem('kronflow.access_token', 'legacy');
    setup('/bff');
    for (const url of ['https://other.example/x', `${API_BASE_URL}0/x`, '/bffx/session']) {
      http.get(url).subscribe();
      expect(mock.expectOne(url).request.headers.keys()).toEqual([]);
    }
    expect(isWithin('http://localhost:80001/x', 'http://localhost:8000')).toBe(false);
    expect(isWithin('http://localhost:8000?x', 'http://localhost:8000')).toBe(true);
  });

  it('returns to sign-in once when the session ends', () => {
    setup('/bff');
    start();
    for (const path of ['a', 'b']) {
      http.get(`${OPERATIONAL_API_BASE_URL}/${path}`).subscribe({ error: () => undefined });
    }
    for (const path of ['a', 'b']) {
      mock.expectOne(`/bff/api/operational/${path}`).flush({ code: 'SESSION_ENDED' }, { status: 401, statusText: '' });
    }
    expect(auth.isAuthenticated()).toBe(false);
    expect(router.navigate).toHaveBeenCalledTimes(1);
    expect(router.navigate).toHaveBeenCalledWith(['/login'], { queryParams: { identity: 'expired', return_to: '/app/leads' } });
  });

  it('keeps the session when offline or unavailable and reloads when the cookie changed', () => {
    setup('/bff');
    start();
    const url = `${OPERATIONAL_API_BASE_URL}/a`;
    http.get(url).subscribe({ error: () => undefined });
    mock.expectOne('/bff/api/operational/a').error(new ProgressEvent('error'));
    http.get(url).subscribe({ error: () => undefined });
    mock.expectOne('/bff/api/operational/a').flush({}, { status: 503, statusText: '' });
    http.get(url).subscribe({ error: () => undefined });
    mock.expectOne('/bff/api/operational/a').flush({ code: 'ROLE' }, { status: 403, statusText: '' });
    expect(auth.isAuthenticated()).toBe(true);
    expect(location.reload).not.toHaveBeenCalled();
    http.get(url).subscribe({ error: () => undefined });
    mock.expectOne('/bff/api/operational/a').flush({ code: 'CSRF_FAILED' }, { status: 403, statusText: '' });
    expect(location.reload).toHaveBeenCalledTimes(1);
  });

  it('signs out on the server before leaving, and says so when it could not', () => {
    setup('/bff');
    start();
    let failed = false;
    auth.logout().subscribe({ error: () => (failed = true) });
    mock.expectOne('/bff/logout').error(new ProgressEvent('error'));
    expect(failed).toBe(true);
    expect(auth.isAuthenticated()).toBe(true);
    auth.logout().subscribe();
    mock.expectOne('/bff/logout').flush({ data: { end_session_url: 'https://id.example.test/end' } });
    expect(auth.isAuthenticated()).toBe(false);
    expect(location.assign).toHaveBeenCalledWith('https://id.example.test/end');
  });

  it('follows the access of the session until it ends', () => {
    vi.useFakeTimers();
    setup('/bff');
    auth.watchExternalSession();
    start();
    auth.watchExternalSession();
    const watch = () => mock.expectOne('/bff/session/watch');
    const before = auth.externalSession();
    watch().flush({ data: SESSION });
    expect(auth.externalSession()).toBe(before);
    watch().flush({ data: { ...SESSION, roles: ['VIEWER'], permissions: [] } });
    expect(auth.hasPermission('crm.read')).toBe(false);
    // An outage is not the end of the session: it asks again after a pause.
    watch().flush({ code: 'IDENTITY_UNAVAILABLE' }, { status: 503, statusText: '' });
    mock.expectNone('/bff/session/watch');
    vi.advanceTimersByTime(5000);
    const last = watch();
    expect(last.request.headers.get('X-Tenant-ID')).toBe('3');
    last.flush({ code: 'SESSION_ENDED' }, { status: 401, statusText: '' });
    vi.advanceTimersByTime(60000);
    expect(auth.isAuthenticated()).toBe(false);
    expect(router.navigate).toHaveBeenCalledWith(['/login'], { queryParams: { identity: 'expired', return_to: '/app/leads' } });
    vi.useRealTimers();
  });

  it('reloads when the tab lost its tenant or the cookie belongs to another session', () => {
    setup('/bff');
    start();
    auth.watchExternalSession();
    mock.expectOne('/bff/session/watch').flush({ data: { ...SESSION, tenant: { ...TENANT, id: 4 } } });
    expect(location.assign).toHaveBeenCalledWith('/app/home');
    mock.expectOne('/bff/session/watch').flush({ data: { ...SESSION, csrf_token: 'csrf-2' } });
    expect(location.reload).toHaveBeenCalledTimes(1);
    auth.clearLocalSession();
    mock.expectOne('/bff/session/watch').flush({ data: SESSION });
  });

  it('offers to sign in again when an action needs a recent second factor', () => {
    setup('/bff');
    start();
    http.post(`${OPERATIONAL_API_BASE_URL}/retention/sweep`, {}).subscribe({ error: () => undefined });
    mock
      .expectOne('/bff/api/operational/retention/sweep')
      .flush({ error_code: 'OPERATIONAL_403_RECENT_SECOND_FACTOR_REQUIRED' }, { status: 403, statusText: '' });
    expect(auth.isAuthenticated()).toBe(true);
    expect(router.navigate).toHaveBeenCalledWith(['/second-factor'], { queryParams: { return_to: '/app/leads' } });
    auth.startExternalLogin('/app/leads', true);
    expect(location.assign).toHaveBeenLastCalledWith('/bff/login?return_to=%2Fapp%2Fleads&again=true');
  });

  it('creates a company and opens it with a full navigation', () => {
    setup('/bff');
    start();
    const request = { name: 'Café', country: 'CL' };
    let failure: { code: string; message: string } | undefined;
    auth.completeTenantOnboarding(request).subscribe({ error: (error) => (failure = error) });
    mock.expectOne('/bff/companies').flush({ code: 'COMPANY_LIMIT', message: 'Máximo.' }, { status: 409, statusText: '' });
    expect([failure?.code, auth.isLoading()]).toEqual(['COMPANY_LIMIT', false]);
    auth.completeTenantOnboarding(request).subscribe();
    const { request: sent } = mock.expectOne('/bff/companies');
    expect(sent.body).toEqual(request);
    expect(sent.headers.get('X-KronFlow-CSRF')).toBe('csrf-1');
    expect(location.assign).not.toHaveBeenCalled();
  });

  it('opens the company of an invitation only when it was accepted', () => {
    setup('/bff');
    start();
    const waiting = vi.fn();
    auth.acceptInvitation('token').subscribe(waiting);
    const first = mock.expectOne('/bff/invitations/accept');
    expect(first.request.body).toEqual({ token: 'token' });
    first.flush({ data: { invitation: { standing: 'waiting' }, session: null } });
    expect(waiting).toHaveBeenCalledTimes(1);
    expect(location.assign).not.toHaveBeenCalled();
    auth.acceptInvitation('token').subscribe(waiting);
    mock.expectOne('/bff/invitations/accept').flush({ data: { invitation: { standing: 'accepted' }, session: SESSION } });
    expect(waiting).toHaveBeenCalledTimes(1);
    expect(location.assign).toHaveBeenCalledWith('/app/home');
  });

  it('manages the team where the company lives', () => {
    setup('/bff');
    const tenants = TestBed.inject(TenantService);
    const calls: [() => { subscribe(): unknown }, string, string, string | null][] = [
      [() => tenants.updateTenant(3, { name: 'A' }), 'PATCH', '', ''],
      [() => tenants.listMembers(3), 'GET', '/members', 'members/'],
      [() => tenants.updateMember(3, 8, { role_codes: ['VIEWER'] }), 'PATCH', '/members/8', 'members/8/'],
      [() => tenants.removeMember(3, 8), 'DELETE', '/members/8', 'members/8/'],
      [() => tenants.listInvitations(3), 'GET', '/invitations', 'invitations/'],
      [() => tenants.inviteMember(3, { email: 'a@example.test', role_code: 'VIEWER' }), 'POST', '/invitations', 'invite/'],
      [() => tenants.getCompany(), 'GET', '', null],
      [() => tenants.approveInvitation(5), 'POST', '/invitations/5/approve', null],
      [() => tenants.revokeInvitation(5), 'POST', '/invitations/5/revoke', null]
    ];
    for (const [call, method, , authPath] of calls) {
      if (authPath !== null) {
        call().subscribe();
        mock.expectOne({ method, url: `${API_BASE_URL}/tenants/3/${authPath}` }).flush({ success: true, data: {} });
      }
    }
    start();
    for (const [call, method, path] of calls) {
      call().subscribe();
      mock.expectOne({ method, url: `/bff/api/operational/company${path}` }).flush({ success: true, data: {} });
    }
  });

  it('starts sign-in and changes tenant with a full navigation', () => {
    setup('/bff');
    auth.startExternalLogin('/app/leads');
    expect(location.assign).toHaveBeenCalledWith('/bff/login?return_to=%2Fapp%2Fleads');
    start();
    auth.selectTenant(4).subscribe();
    const change = mock.expectOne('/bff/tenant');
    expect(change.request.body).toEqual({ tenant_id: 4 });
    change.flush({ data: SESSION });
    expect(location.assign).toHaveBeenLastCalledWith('/app/home');
  });
});
