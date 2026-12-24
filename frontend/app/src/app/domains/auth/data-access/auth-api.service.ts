import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { DOCUMENT, DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import {
  EMPTY,
  NEVER,
  Observable,
  catchError,
  finalize,
  map,
  of,
  repeat,
  retry,
  shareReplay,
  switchMap,
  tap,
  throwError,
  timeout,
  timer
} from 'rxjs';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { API_BASE_URL, BFF_BASE_URL } from '@core/config/api.config';
import { ApiErrorBody, ApiResponse } from '@shared/types/api.types';
import {
  AuthError,
  AuthOptions,
  ExternalSession,
  GoogleLoginRequest,
  InvitationPreview,
  LoginRequest,
  LoginResponse,
  MeResponse,
  ProfileUpdateRequest,
  RefreshResponse,
  SubscriptionInfo,
  Tenant,
  TenantOnboardingRequest,
  TenantOnboardingResponse,
  User
} from '../domain/auth.model';
import {
  clearTokens,
  readAccessToken,
  readRefreshToken,
  readTenantId,
  writeTenantId,
  writeTokens
} from '@core/utils/token-storage';

const SESSION_CHANNEL = 'kronflow.session';
const WATCH_RETRY_MS = 5000;

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly http = inject(HttpClient);
  private readonly document = inject(DOCUMENT);
  private readonly bffUrl = inject(BFF_BASE_URL);
  private readonly destroyRef = inject(DestroyRef);
  private readonly channel = this.openChannel();
  private refreshRequest$: Observable<RefreshResponse> | null = null;

  readonly accessToken = signal<string | null>(readAccessToken());
  readonly refreshToken = signal<string | null>(readRefreshToken());
  /** In memory only: a reload asks the server for it again. */
  readonly externalSession = signal<ExternalSession | null>(null);
  readonly externalLoginEnabled = this.bffUrl !== null;
  readonly currentTenantId = signal<number | null>(readTenantId());
  readonly currentUser = signal<User | null>(null);
  readonly currentTenant = signal<Tenant | null>(null);
  readonly roles = signal<string[]>([]);
  readonly permissions = signal<string[]>([]);
  readonly subscription = signal<SubscriptionInfo | null>(null);
  readonly isLoading = signal(false);

  readonly isAuthenticated = computed(() => Boolean(this.externalSession() || this.accessToken()));
  readonly requiresSecondFactor = computed(() => this.externalSession()?.second_factor_required ?? false);
  readonly requiresTenantOnboarding = computed(() => this.isAuthenticated() && Boolean(this.currentUser()) && !this.currentTenant());
  readonly displayName = computed(() => {
    const user = this.currentUser();
    return user?.profile?.display_name || user?.email?.split('@')[0] || 'Usuario';
  });

  getAccessToken(): string | null {
    return this.accessToken();
  }

  getTenantId(): number | null {
    return this.currentTenantId();
  }

  setCurrentTenant(tenant: Tenant | null): void {
    this.currentTenant.set(tenant);
    this.currentTenantId.set(tenant?.id ?? null);
    this.rememberTenant();
  }

  authOptions(): Observable<AuthOptions> {
    return this.http.get<ApiResponse<AuthOptions>>(`${API_BASE_URL}/auth/options/`).pipe(
      map((response) => response.data)
    );
  }

  requestSignup(email: string): Observable<void> {
    return this.signup('signup', { email });
  }

  completeSignup(token: string, password: string): Observable<void> {
    return this.signup('signup/complete', { token, password });
  }

  private signup(path: string, body: Record<string, string>): Observable<void> {
    return this.http.post(`${API_BASE_URL}/auth/${path}/`, body).pipe(
      map(() => void 0),
      catchError((error) => throwError(() => this.toAuthError(error)))
    );
  }

  login(request: LoginRequest): Observable<MeResponse> {
    return this.startSession('login', request);
  }

  googleLogin(request: GoogleLoginRequest): Observable<MeResponse> {
    return this.startSession('google', request);
  }

  private startSession(path: 'login' | 'google', request: LoginRequest | GoogleLoginRequest): Observable<MeResponse> {
    this.isLoading.set(true);
    return this.http.post<ApiResponse<LoginResponse>>(`${API_BASE_URL}/auth/${path}/`, request).pipe(
      tap((response) => this.applyLoginResponse(response.data)),
      switchMap(() => this.fetchCurrentUser()),
      finalize(() => this.isLoading.set(false)),
      catchError((error) => throwError(() => this.toAuthError(error)))
    );
  }

  /**
   * Runs before the first route. Without a KronIAM session, Auth sessions continue untouched,
   * also when the session backend does not answer.
   */
  restoreExternalSession(): Observable<ExternalSession | null> {
    if (!this.bffUrl) {
      return of(null);
    }
    return this.fetchExternalSession().pipe(timeout(5000), catchError(() => of(null)));
  }

  /** `again` asks for the credentials even when the provider still remembers the person. */
  startExternalLogin(returnTo = '', again = false): void {
    const query = [returnTo && `return_to=${encodeURIComponent(returnTo)}`, again && 'again=true'].filter(Boolean).join('&');
    this.document.location.assign(`${this.bffUrl}/login${query && `?${query}`}`);
  }

  goToLogin(): void {
    this.document.location.assign('/login');
  }

  /**
   * Keeps one question open while there is a KronIAM session. The server answers every few seconds
   * with the current access, or with 401, which the interceptor turns into leaving the CRM.
   * It is an answer and not a timer because the browser delays the timers of a background tab.
   */
  watchExternalSession(): void {
    if (!this.externalSession()) {
      return;
    }
    this.http
      .get<ApiResponse<ExternalSession>>(`${this.bffUrl}/session/watch`)
      .pipe(
        tap((response) => this.followExternalSession(response.data)),
        retry({ delay: () => (this.externalSession() ? timer(WATCH_RETRY_MS) : EMPTY) }),
        repeat({ delay: () => (this.externalSession() ? of(null) : EMPTY) }),
        takeUntilDestroyed(this.destroyRef)
      )
      .subscribe();
  }

  private followExternalSession(next: ExternalSession): void {
    const current = this.externalSession();
    if (!current) {
      return;
    }
    if (next.csrf_token !== current.csrf_token) {
      this.reload();
    } else if ((next.tenant?.id ?? null) !== this.currentTenantId()) {
      // This tab lost its tenant, or got its first one: nothing of the previous one stays in memory.
      this.document.location.assign('/app/home');
    } else if (JSON.stringify(next) !== JSON.stringify(current)) {
      this.applyExternalSession(next);
    }
  }

  /** Reloads the application: no data of the previous tenant stays in memory. */
  selectTenant(tenantId: number): Observable<never> {
    return this.http.post(`${this.bffUrl}/tenant`, { tenant_id: tenantId }).pipe(
      catchError((error) => throwError(() => this.toAuthError(error))),
      switchMap(() => this.openWorkspace())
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
    return this.http.post<ApiResponse<{ invitation: T }>>(`${this.bffUrl}/invitations/${action}`, { token }).pipe(
      map((response) => response.data.invitation),
      catchError((error) => throwError(() => this.toAuthError(error)))
    );
  }

  /** The cookie now belongs to another session, so nothing on screen can be trusted. */
  reload(): void {
    this.document.location.reload();
  }

  private fetchExternalSession(): Observable<ExternalSession | null> {
    return this.http.get<ApiResponse<ExternalSession> | null>(`${this.bffUrl}/session`).pipe(
      map((response) => response?.data ?? null),
      tap((session) => {
        if (session) {
          this.applyExternalSession(session);
        }
      })
    );
  }

  private applyExternalSession(session: ExternalSession): void {
    // One authority per browser: an earlier Auth session must not come back after signing out.
    clearTokens();
    this.accessToken.set(null);
    this.refreshToken.set(null);
    this.externalSession.set(session);
    this.applyMeResponse(session);
  }

  private openChannel(): BroadcastChannel | null {
    if (!this.bffUrl || typeof BroadcastChannel === 'undefined') {
      return null;
    }
    const channel = new BroadcastChannel(SESSION_CHANNEL);
    channel.onmessage = () => {
      if (this.externalSession()) {
        this.clearLocalSession();
        this.document.location.assign('/login');
      }
    };
    this.destroyRef.onDestroy(() => channel.close());
    return channel;
  }

  loadCurrentUser(): Observable<MeResponse | null> {
    if (this.externalSession()) {
      return this.fetchExternalSession().pipe(catchError((error) => throwError(() => this.toAuthError(error))));
    }
    if (!this.accessToken()) {
      return of(null);
    }
    return this.http.get<ApiResponse<MeResponse>>(`${API_BASE_URL}/auth/me/`).pipe(
      map((response) => response.data),
      tap((me) => this.applyMeResponse(me)),
      catchError((error) => {
        this.clearLocalSession();
        return throwError(() => this.toAuthError(error));
      })
    );
  }

  refreshSession(): Observable<RefreshResponse> {
    const refresh = this.refreshToken();
    if (!refresh) {
      return throwError(() => ({ code: 'TOKEN_NOT_VALID', message: 'Sesion expirada.' } satisfies AuthError));
    }

    if (!this.refreshRequest$) {
      this.refreshRequest$ = this.http
        .post<ApiResponse<RefreshResponse>>(`${API_BASE_URL}/auth/refresh/`, { refresh })
        .pipe(
          map((response) => response.data),
          tap((tokens) => this.storeTokens(tokens, this.currentTenantId())),
          finalize(() => {
            this.refreshRequest$ = null;
          }),
          shareReplay({ bufferSize: 1, refCount: false })
        );
    }

    return this.refreshRequest$;
  }

  logout(): Observable<void> {
    if (this.externalSession()) {
      return this.http.post<ApiResponse<{ end_session_url: string | null }>>(`${this.bffUrl}/logout`, {}).pipe(
        map((response) => response.data.end_session_url),
        catchError((error) => {
          // 401 means it was already closed. Otherwise the session is still open: say so.
          return error instanceof HttpErrorResponse && error.status === 401 ? of(null) : throwError(() => this.toAuthError(error));
        }),
        switchMap((url) => {
          this.clearLocalSession();
          this.channel?.postMessage('signed-out');
          if (!url) {
            return of(void 0);
          }
          this.document.location.assign(url);
          return NEVER;
        })
      );
    }
    if (!this.accessToken()) {
      this.clearLocalSession();
      return of(void 0);
    }

    return this.http.post<ApiResponse<{ revoked: boolean }>>(`${API_BASE_URL}/auth/logout/`, {}).pipe(
      map(() => void 0),
      catchError(() => of(void 0)),
      tap(() => this.clearLocalSession())
    );
  }

  confirmEmail(token: string): Observable<void> {
    return this.http.post<ApiResponse<{ verified: boolean }>>(`${API_BASE_URL}/auth/email/confirm/`, { token }).pipe(
      map(() => void 0),
      catchError((error) => throwError(() => this.toAuthError(error)))
    );
  }

  requestPasswordReset(email: string): Observable<void> {
    return this.http.post<ApiResponse<{ sent: boolean }>>(`${API_BASE_URL}/auth/password/forgot/`, { email }).pipe(
      map(() => void 0),
      catchError((error) => throwError(() => this.toAuthError(error)))
    );
  }

  resetPassword(email: string, token: string, newPassword: string): Observable<void> {
    return this.http
      .post<ApiResponse<{ reset: boolean }>>(`${API_BASE_URL}/auth/password/reset/`, {
        email,
        token,
        new_password: newPassword
      })
      .pipe(
        map(() => void 0),
        catchError((error) => throwError(() => this.toAuthError(error)))
      );
  }

  updateProfile(request: ProfileUpdateRequest): Observable<User> {
    return this.http.patch<ApiResponse<User>>(`${API_BASE_URL}/auth/profile/`, request).pipe(
      map((response) => response.data),
      tap((user) => this.currentUser.set(user)),
      catchError((error) => throwError(() => this.toAuthError(error)))
    );
  }

  uploadAvatar(file: File): Observable<User> {
    const formData = new FormData();
    formData.append('image', file);
    return this.http.post<ApiResponse<User>>(`${API_BASE_URL}/auth/profile/avatar/`, formData).pipe(
      map((response) => response.data),
      tap((user) => this.currentUser.set(user)),
      catchError((error) => throwError(() => this.toAuthError(error)))
    );
  }

  setupMfa(): Observable<{ secret: string; otpauth_uri: string }> {
    return this.http.post<ApiResponse<{ secret: string; otpauth_uri: string }>>(`${API_BASE_URL}/auth/mfa/setup/`, {}).pipe(
      map((response) => response.data),
      catchError((error) => throwError(() => this.toAuthError(error)))
    );
  }

  confirmMfa(code: string): Observable<{ confirmed: boolean; recovery_codes: string[] }> {
    return this.http
      .post<ApiResponse<{ confirmed: boolean; recovery_codes: string[] }>>(`${API_BASE_URL}/auth/mfa/confirm/`, { code })
      .pipe(
        map((response) => response.data),
        tap((res) => {
          if (res.confirmed) {
            this.currentUser.update((user) =>
              user ? { ...user, profile: { ...user.profile, mfa_enabled: true, mfa_confirmed_at: new Date().toISOString() } } : user
            );
          }
        }),
        catchError((error) => throwError(() => this.toAuthError(error)))
      );
  }

  clearLocalSession(): void {
    clearTokens();
    this.externalSession.set(null);
    this.accessToken.set(null);
    this.refreshToken.set(null);
    this.currentTenantId.set(null);
    this.currentUser.set(null);
    this.currentTenant.set(null);
    this.roles.set([]);
    this.permissions.set([]);
    this.subscription.set(null);
  }

  completeTenantOnboarding(request: TenantOnboardingRequest): Observable<MeResponse> {
    this.isLoading.set(true);
    if (this.externalSession()) {
      return this.http.post(`${this.bffUrl}/companies`, request).pipe(
        switchMap(() => this.openWorkspace()),
        finalize(() => this.isLoading.set(false)),
        catchError((error) => throwError(() => this.toAuthError(error)))
      );
    }
    return this.http.post<ApiResponse<TenantOnboardingResponse>>(`${API_BASE_URL}/tenants/onboarding/`, request).pipe(
      tap((response) => this.applyOnboardingResponse(response.data)),
      switchMap(() => this.fetchCurrentUser()),
      finalize(() => this.isLoading.set(false)),
      catchError((error) => throwError(() => this.toAuthError(error)))
    );
  }

  hasRole(role: string): boolean {
    return this.roles().includes(role);
  }

  hasPermission(permission: string): boolean {
    return this.permissions().includes(permission);
  }

  private applyLoginResponse(data: LoginResponse): void {
    this.storeTokens({ access: data.access, refresh: data.refresh }, data.tenant_id);
    this.roles.set(data.roles);
    this.permissions.set(data.permissions);
    this.subscription.set(data.subscription);
  }

  private applyOnboardingResponse(data: TenantOnboardingResponse): void {
    this.storeTokens({ access: data.access, refresh: data.refresh }, data.tenant_id);
    this.currentTenant.set(data.tenant);
    this.currentTenantId.set(data.tenant_id);
    writeTenantId(data.tenant_id);
    this.roles.set(data.roles);
    this.permissions.set(data.permissions);
    this.subscription.set(data.tenant.subscription ?? null);
  }

  private fetchCurrentUser(): Observable<MeResponse> {
    return this.http.get<ApiResponse<MeResponse>>(`${API_BASE_URL}/auth/me/`).pipe(
      map((response) => response.data),
      tap((me) => this.applyMeResponse(me))
    );
  }

  private applyMeResponse(me: MeResponse): void {
    this.currentUser.set(me.user);
    this.currentTenant.set(me.tenant);
    this.currentTenantId.set(me.tenant?.id ?? null);
    this.rememberTenant();
    this.roles.set(me.roles);
    this.permissions.set(me.permissions);
    this.subscription.set(me.subscription);
  }

  private rememberTenant(): void {
    // With a KronIAM session each tab keeps its tenant in memory and the server remembers the last one.
    if (!this.externalSession()) {
      writeTenantId(this.currentTenantId());
    }
  }

  private storeTokens(tokens: RefreshResponse, tenantId?: number | null): void {
    writeTokens(tokens, tenantId);
    this.accessToken.set(tokens.access);
    this.refreshToken.set(tokens.refresh);
    if (tenantId) {
      this.currentTenantId.set(tenantId);
    }
  }

  private toAuthError(error: unknown): AuthError {
    if (error instanceof HttpErrorResponse) {
      const body = error.error as Partial<ApiErrorBody> | undefined;
      return {
        code: body?.error_code || body?.code || 'REQUEST_FAILED',
        message: body?.detail || body?.message || body?.title || 'No pudimos completar la solicitud.',
        details: body?.errors || body?.details || body
      };
    }

    return {
      code: 'REQUEST_FAILED',
      message: 'No pudimos completar la solicitud.',
      details: error
    };
  }
}
