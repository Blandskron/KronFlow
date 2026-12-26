import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { DOCUMENT, DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { EMPTY, NEVER, Observable, catchError, finalize, map, of, repeat, retry, switchMap, tap, throwError, timeout, timer } from 'rxjs';
import { BFF_BASE_URL, OPERATIONAL_API_BASE_URL } from '@core/config/api.config';
import { ApiErrorBody, ApiResponse } from '@shared/types/api.types';
import {
  AuthError,
  InvitationPreview,
  PersonProfile,
  ProfileUpdateRequest,
  Session,
  SubscriptionInfo,
  Tenant,
  TenantOnboardingRequest,
  User
} from '../domain/auth.model';

const SESSION_CHANNEL = 'kronflow.session';
const WATCH_RETRY_MS = 5000;
/** What the CRM stored before the server kept the session (remove after 2027-06-30). */
const OLD_KEYS = ['kronflow', 'flowkron'].flatMap((brand) => ['access_token', 'refresh_token', 'tenant_id'].map((key) => `${brand}.${key}`));

/** The session of KronIAM, which the server keeps. Here it is only in memory: a reload asks for it again. */
@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly http = inject(HttpClient);
  private readonly document = inject(DOCUMENT);
  private readonly destroyRef = inject(DestroyRef);
  private readonly channel = this.openChannel();

  readonly session = signal<Session | null>(null);
  readonly currentTenantId = signal<number | null>(null);
  readonly currentUser = signal<User | null>(null);
  readonly currentTenant = signal<Tenant | null>(null);
  readonly roles = signal<string[]>([]);
  readonly permissions = signal<string[]>([]);
  readonly subscription = signal<SubscriptionInfo | null>(null);
  readonly isLoading = signal(false);

  readonly isAuthenticated = computed(() => this.session() !== null);
  readonly isAdministrator = computed(() => this.session()?.administrator ?? false);
  readonly requiresSecondFactor = computed(() => this.session()?.second_factor_required ?? false);
  readonly displayName = computed(() => {
    const user = this.currentUser();
    return user?.profile?.display_name || user?.email?.split('@')[0] || 'Usuario';
  });

  constructor() {
    try {
      OLD_KEYS.forEach((key) => localStorage.removeItem(key));
    } catch {
      // Blocked by the browser: there is nothing to remove.
    }
  }

  getTenantId(): number | null {
    return this.currentTenantId();
  }

  setCurrentTenant(tenant: Tenant | null): void {
    this.currentTenant.set(tenant);
    this.currentTenantId.set(tenant?.id ?? null);
  }

  /** Runs before the first route. Without an answer the person sees the sign-in page. */
  restoreSession(): Observable<Session | null> {
    return this.http.get<ApiResponse<Session> | null>(`${BFF_BASE_URL}/session`).pipe(
      map((response) => response?.data ?? null),
      tap((session) => session && this.applySession(session)),
      timeout(5000),
      catchError(() => of(null))
    );
  }

  /** `again` asks for the credentials even when KronIAM still remembers the person. `create` opens its registration. */
  signIn(returnTo = '', mode?: 'again' | 'create'): void {
    const query = [returnTo && `return_to=${encodeURIComponent(returnTo)}`, mode && `${mode}=true`].filter(Boolean).join('&');
    this.document.location.assign(`${BFF_BASE_URL}/login${query && `?${query}`}`);
  }

  goToLogin(): void {
    this.document.location.assign('/login');
  }

  /**
   * Keeps one question open while there is a session. The server answers every few seconds with the
   * current access, or with 401, which the interceptor turns into leaving the CRM.
   * It is an answer and not a timer because the browser delays the timers of a background tab.
   */
  watchSession(): void {
    if (!this.session()) {
      return;
    }
    this.http
      .get<ApiResponse<Session>>(`${BFF_BASE_URL}/session/watch`)
      .pipe(
        tap((response) => this.followSession(response.data)),
        retry({ delay: () => (this.session() ? timer(WATCH_RETRY_MS) : EMPTY) }),
        repeat({ delay: () => (this.session() ? of(null) : EMPTY) }),
        takeUntilDestroyed(this.destroyRef)
      )
      .subscribe();
  }

  private followSession(next: Session): void {
    const current = this.session();
    if (!current) {
      return;
    }
    if (next.csrf_token !== current.csrf_token) {
      this.reload();
    } else if ((next.tenant?.id ?? null) !== this.currentTenantId()) {
      // This tab lost its tenant, or got its first one: nothing of the previous one stays in memory.
      this.document.location.assign('/app/home');
    } else if (JSON.stringify(next) !== JSON.stringify(current)) {
      this.applySession(next);
    }
  }

  /** Reloads the application: no data of the previous tenant stays in memory. */
  selectTenant(tenantId: number): Observable<never> {
    return this.call('tenant', { tenant_id: tenantId }).pipe(switchMap(() => this.openWorkspace()));
  }

  createCompany(request: TenantOnboardingRequest): Observable<never> {
    this.isLoading.set(true);
    return this.call('companies', request).pipe(
      switchMap(() => this.openWorkspace()),
      finalize(() => this.isLoading.set(false))
    );
  }

  private openWorkspace(): Observable<never> {
    this.document.location.assign('/app/home');
    return NEVER;
  }

  previewInvitation(token: string): Observable<InvitationPreview> {
    return this.answerInvitation<InvitationPreview>('preview', token);
  }

  /** Opens the company when it was accepted. Emits only when someone of the team still has to approve it. */
  acceptInvitation(token: string): Observable<void> {
    return this.answerInvitation<{ standing: string }>('accept', token).pipe(
      switchMap(({ standing }) => (standing === 'accepted' ? this.openWorkspace() : of(void 0)))
    );
  }

  rejectInvitation(token: string): Observable<void> {
    return this.answerInvitation('reject', token).pipe(map(() => void 0));
  }

  private answerInvitation<T>(action: 'preview' | 'accept' | 'reject', token: string): Observable<T> {
    return this.call<{ invitation: T }>(`invitations/${action}`, { token }).pipe(map(({ invitation }) => invitation));
  }

  /** What KronFlow keeps of the person. Their name, email and credentials belong to KronIAM. */
  getProfile(): Observable<PersonProfile> {
    return this.profile(this.http.get<ApiResponse<PersonProfile>>(`${OPERATIONAL_API_BASE_URL}/me`));
  }

  updateProfile(request: ProfileUpdateRequest): Observable<PersonProfile> {
    return this.profile(this.http.patch<ApiResponse<PersonProfile>>(`${OPERATIONAL_API_BASE_URL}/me`, request));
  }

  setAvatar(file: File | null): Observable<PersonProfile> {
    const url = `${OPERATIONAL_API_BASE_URL}/me/avatar`;
    if (!file) {
      return this.profile(this.http.delete<ApiResponse<PersonProfile>>(url));
    }
    const form = new FormData();
    form.append('image', file);
    return this.profile(this.http.put<ApiResponse<PersonProfile>>(url, form));
  }

  private profile(request: Observable<ApiResponse<PersonProfile>>): Observable<PersonProfile> {
    return request.pipe(
      map((response) => response.data),
      tap(({ avatar_url }) => this.currentUser.update((user) => user && { ...user, profile: { ...user.profile, avatar_url } }))
    );
  }

  exportMyData(): Observable<object> {
    return this.call<object>('me/export', {});
  }

  /** The server closes every session of the person in KronFlow. */
  eraseMyData(): Observable<void> {
    return this.call('me/erase', { confirmed: true }).pipe(map(() => this.leave()));
  }

  logout(): Observable<void> {
    return this.http.post<ApiResponse<{ end_session_url: string | null }>>(`${BFF_BASE_URL}/logout`, {}).pipe(
      map((response) => response.data.end_session_url),
      catchError((error) =>
        // 401 means it was already closed. Otherwise the session is still open: say so.
        error instanceof HttpErrorResponse && error.status === 401 ? of(null) : throwError(() => this.toAuthError(error))
      ),
      switchMap((url) => {
        this.leave();
        if (!url) {
          return of(void 0);
        }
        this.document.location.assign(url);
        return NEVER;
      })
    );
  }

  private leave(): void {
    this.clearLocalSession();
    this.channel?.postMessage('signed-out');
  }

  /** The cookie now belongs to another session, so nothing on screen can be trusted. */
  reload(): void {
    this.document.location.reload();
  }

  clearLocalSession(): void {
    this.session.set(null);
    this.currentUser.set(null);
    this.setCurrentTenant(null);
    this.roles.set([]);
    this.permissions.set([]);
    this.subscription.set(null);
  }

  hasRole(role: string): boolean {
    return this.roles().includes(role);
  }

  hasPermission(permission: string): boolean {
    return this.permissions().includes(permission);
  }

  private applySession(session: Session): void {
    this.session.set(session);
    this.currentUser.set(session.user);
    this.setCurrentTenant(session.tenant);
    this.roles.set(session.roles);
    this.permissions.set(session.permissions);
    this.subscription.set(session.subscription);
  }

  private openChannel(): BroadcastChannel | null {
    if (typeof BroadcastChannel === 'undefined') {
      return null;
    }
    const channel = new BroadcastChannel(SESSION_CHANNEL);
    channel.onmessage = () => {
      if (this.session()) {
        this.clearLocalSession();
        this.goToLogin();
      }
    };
    this.destroyRef.onDestroy(() => channel.close());
    return channel;
  }

  private call<T>(path: string, body: object): Observable<T> {
    return this.http.post<ApiResponse<T>>(`${BFF_BASE_URL}/${path}`, body).pipe(
      map((response) => response.data),
      catchError((error) => throwError(() => this.toAuthError(error)))
    );
  }

  private toAuthError(error: unknown): AuthError {
    const body: Partial<ApiErrorBody> | null = error instanceof HttpErrorResponse ? error.error : null;
    return {
      code: body?.error_code || body?.code || 'REQUEST_FAILED',
      message: body?.detail || body?.message || body?.title || 'No pudimos completar la solicitud.'
    };
  }
}
