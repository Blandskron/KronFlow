import { DOCUMENT } from '@angular/core';
import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, TestRequest, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';
import { vi } from 'vitest';
import {
  AGENT_CORE_API_BASE_URL,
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
  user: { id: 7, email: 'person@example.test', is_active: true, profile: { display_name: 'Persona', email_verified: true, mfa_enabled: false } },
  tenant: TENANT,
  tenants: [{ id: 3, name: 'Uno' }, { id: 4, name: 'Dos' }],
  roles: ['TENANT_OWNER'],
  permissions: ['crm.read'],
  subscription: null,
  onboarding_required: false,
  second_factor_required: false,
  administrator: false,
  second_factor_url: 'https://id.example.test/account/second-factor/',
  account_url: 'https://id.example.test/account/'
};

describe('KronIAM session', () => {
  let http: HttpClient;
  let mock: HttpTestingController;
  let auth: AuthService;
  const location = { assign: vi.fn(), reload: vi.fn() };
  const router = { navigate: vi.fn(() => Promise.resolve(true)), url: '/app/leads?q=private#x' };

  function setup(): void {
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
        { provide: Router, useValue: router },
        { provide: DOCUMENT, useValue: page }
      ]
    });
    http = TestBed.inject(HttpClient);
    mock = TestBed.inject(HttpTestingController);
    auth = TestBed.inject(AuthService);
  }

  function start(): void {
    auth.restoreSession().subscribe();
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

  it('has no session without an answer, and removes what older versions stored', () => {
    localStorage.setItem('kronflow.access_token', 'old');
    localStorage.setItem('flowkron.refresh_token', 'old');
    localStorage.setItem('theme', 'dark');
    setup();
    expect(Object.keys(localStorage)).toEqual(['theme']);
    for (const answer of [
      (request: TestRequest) => request.flush(null, { status: 204, statusText: 'No Content' }),
      (request: TestRequest) => request.error(new ProgressEvent('error'))
    ]) {
      const done = vi.fn();
      auth.restoreSession().subscribe(done);
      answer(mock.expectOne('/bff/session'));
      expect(done).toHaveBeenCalledWith(null);
      expect(auth.isAuthenticated()).toBe(false);
    }
  });

  it('routes both APIs through the session backend and stores nothing', () => {
    setup();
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

  it('sends no credentials or identifiers to other origins', () => {
    setup();
    start();
    for (const url of ['https://other.example/x', '//bff.example/x', '/bffx/session']) {
      http.get(url).subscribe();
      expect(mock.expectOne(url).request.headers.keys()).toEqual([]);
    }
    expect(isWithin('/bffx/session', '/bff')).toBe(false);
    expect(isWithin('/bff?x', '/bff')).toBe(true);
  });

  it('returns to sign-in once when the session ends', () => {
    setup();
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
    setup();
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
    setup();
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
    setup();
    auth.watchSession();
    start();
    auth.watchSession();
    const watch = () => mock.expectOne('/bff/session/watch');
    const before = auth.session();
    watch().flush({ data: SESSION });
    expect(auth.session()).toBe(before);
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
    setup();
    start();
    auth.watchSession();
    mock.expectOne('/bff/session/watch').flush({ data: { ...SESSION, tenant: { ...TENANT, id: 4 } } });
    expect(location.assign).toHaveBeenCalledWith('/app/home');
    mock.expectOne('/bff/session/watch').flush({ data: { ...SESSION, csrf_token: 'csrf-2' } });
    expect(location.reload).toHaveBeenCalledTimes(1);
    auth.clearLocalSession();
    mock.expectOne('/bff/session/watch').flush({ data: SESSION });
  });

  it('offers to sign in again when an action needs a recent second factor', () => {
    setup();
    start();
    http.post(`${OPERATIONAL_API_BASE_URL}/retention/sweep`, {}).subscribe({ error: () => undefined });
    mock
      .expectOne('/bff/api/operational/retention/sweep')
      .flush({ error_code: 'OPERATIONAL_403_RECENT_SECOND_FACTOR_REQUIRED' }, { status: 403, statusText: '' });
    expect(auth.isAuthenticated()).toBe(true);
    expect(router.navigate).toHaveBeenCalledWith(['/second-factor'], { queryParams: { return_to: '/app/leads' } });
    auth.signIn('/app/leads', 'again');
    expect(location.assign).toHaveBeenLastCalledWith('/bff/login?return_to=%2Fapp%2Fleads&again=true');
  });

  it('creates a company and opens it with a full navigation', () => {
    setup();
    start();
    const request = { name: 'Café', country: 'CL' };
    let failure: { code: string; message: string } | undefined;
    auth.createCompany(request).subscribe({ error: (error) => (failure = error) });
    mock.expectOne('/bff/companies').flush({ code: 'COMPANY_LIMIT', message: 'Máximo.' }, { status: 409, statusText: '' });
    expect([failure?.code, auth.isLoading()]).toEqual(['COMPANY_LIMIT', false]);
    auth.createCompany(request).subscribe();
    const { request: sent } = mock.expectOne('/bff/companies');
    expect(sent.body).toEqual(request);
    expect(sent.headers.get('X-KronFlow-CSRF')).toBe('csrf-1');
    expect(location.assign).not.toHaveBeenCalled();
  });

  it('opens the company of an invitation only when it was accepted', () => {
    setup();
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

  it('keeps the profile of the person, and shows their new picture at once', () => {
    setup();
    start();
    const url = '/bff/api/operational/me';
    auth.updateProfile({ phone: '+56 9' }).subscribe();
    mock.expectOne({ method: 'PATCH', url }).flush({ data: { avatar_url: '' } });
    auth.setAvatar(new File(['x'], 'a.png')).subscribe();
    const upload = mock.expectOne({ method: 'PUT', url: url + '/avatar' });
    expect((upload.request.body as FormData).get('image')).toBeInstanceOf(File);
    upload.flush({ data: { avatar_url: '/media/a.webp' } });
    expect(auth.currentUser()?.profile.avatar_url).toBe('/media/a.webp');
    auth.setAvatar(null).subscribe();
    mock.expectOne({ method: 'DELETE', url: url + '/avatar' }).flush({ data: { avatar_url: '' } });
    expect(auth.currentUser()?.profile.avatar_url).toBe('');
  });

  it('ends here when the person removes their data, and not when it was refused', () => {
    setup();
    start();
    let failure: { code: string } | undefined;
    auth.eraseMyData().subscribe({ error: (error) => (failure = error) });
    mock.expectOne('/bff/me/erase').flush({ code: 'LAST_OWNER', message: 'x' }, { status: 409, statusText: '' });
    expect([failure?.code, auth.isAuthenticated()]).toEqual(['LAST_OWNER', true]);
    auth.eraseMyData().subscribe();
    const { request } = mock.expectOne('/bff/me/erase');
    expect(request.body).toEqual({ confirmed: true });
  });

  it('opens the registration of KronIAM', () => {
    setup();
    auth.signIn('', 'create');
    expect(location.assign).toHaveBeenCalledWith('/bff/login?create=true');
  });

  it('manages the company of the session', () => {
    setup();
    start();
    const tenants = TestBed.inject(TenantService);
    const calls: [() => { subscribe(): unknown }, string, string][] = [
      [() => tenants.getCompany(), 'GET', ''],
      [() => tenants.updateCompany({ name: 'A' }), 'PATCH', ''],
      [() => tenants.setLogo(new File(['x'], 'a.png')), 'PUT', '/logo'],
      [() => tenants.setLogo(null), 'DELETE', '/logo'],
      [() => tenants.getWorkspace(), 'GET', '/workspace'],
      [() => tenants.rotateIngestKey(), 'POST', '/ingest-key'],
      [() => tenants.listEvents(), 'GET', '/audit'],
      [() => tenants.listEvents(9), 'GET', '/audit?before=9'],
      [() => tenants.listMembers(), 'GET', '/members'],
      [() => tenants.updateMember(8, { role_codes: ['VIEWER'] }), 'PATCH', '/members/8'],
      [() => tenants.removeMember(8), 'DELETE', '/members/8'],
      [() => tenants.listInvitations(), 'GET', '/invitations'],
      [() => tenants.inviteMember({ email: 'a@example.test', role_code: 'VIEWER' }), 'POST', '/invitations'],
      [() => tenants.approveInvitation(5), 'POST', '/invitations/5/approve'],
      [() => tenants.revokeInvitation(5), 'POST', '/invitations/5/revoke']
    ];
    for (const [call, method, path] of calls) {
      call().subscribe();
      mock.expectOne({ method, url: `/bff/api/operational/company${path}` }).flush({ success: true, data: {} });
    }
  });
});
