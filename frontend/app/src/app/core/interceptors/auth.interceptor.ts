import { HttpErrorResponse, HttpHandlerFn, HttpInterceptorFn, HttpRequest } from '@angular/common/http';
import { inject } from '@angular/core';
import { Router } from '@angular/router';
import { catchError, switchMap, throwError } from 'rxjs';
import {
  AGENT_CORE_API_BASE_URL,
  API_BASE_URL,
  BFF_BASE_URL,
  OPERATIONAL_API_BASE_URL,
  isWithin
} from '@core/config/api.config';
import { AuthService } from '@domains/auth/data-access/auth-api.service';

/** The first closes a tenant to whoever manages it. The second, one critical action. */
const SECOND_FACTOR = /^([A-Z_]+_403_)?(RECENT_)?SECOND_FACTOR_REQUIRED$/;

export const authInterceptor: HttpInterceptorFn = (request, next) => {
  const auth = inject(AuthService);
  const router = inject(Router);
  const bffUrl = inject(BFF_BASE_URL);
  const accessToken = auth.getAccessToken();
  const tenantId = auth.getTenantId();
  const isApiRequest = isWithin(request.url, API_BASE_URL);
  const isOperationalRequest = isWithin(request.url, OPERATIONAL_API_BASE_URL);
  const isAgentCoreRequest = isWithin(request.url, AGENT_CORE_API_BASE_URL);
  const shouldAttachAuth = isApiRequest || isOperationalRequest || isAgentCoreRequest;
  const isAuthRequest =
    request.url.includes('/auth/login/') ||
    request.url.includes('/auth/google/') ||
    request.url.includes('/auth/options/') ||
    request.url.includes('/auth/signup/') ||
    request.url.includes('/auth/password/forgot/') ||
    request.url.includes('/auth/password/reset/') ||
    request.url.includes('/auth/email/confirm/');
  const isRefreshRequest = request.url.includes('/auth/refresh/');

  const isBffRequest = bffUrl !== null && isWithin(request.url, bffUrl);
  if (!shouldAttachAuth && !isBffRequest) {
    // Another origin receives neither credentials nor identifiers.
    return next(request);
  }
  const external = bffUrl === null ? null : auth.externalSession();
  if (bffUrl !== null && (isBffRequest || (external && !isAuthRequest))) {
    return sendThroughBff(request, next, bffUrl, auth, router);
  }

  let headers = request.headers.set('X-Correlation-ID', crypto.randomUUID());

  if (shouldAttachAuth && accessToken && !isAuthRequest && !isRefreshRequest) {
    headers = headers.set('Authorization', `Bearer ${accessToken}`);
  }

  if (shouldAttachAuth && tenantId && !isAuthRequest && !isRefreshRequest) {
    headers = headers.set('X-Tenant-ID', String(tenantId));
  }

  const authRequest = request.clone({ headers });

  return next(authRequest).pipe(
    catchError((error: unknown) => {
      if (
        error instanceof HttpErrorResponse &&
            error.status === 401 &&
            shouldAttachAuth &&
            !isAuthRequest &&
            !isRefreshRequest
      ) {
        return auth.refreshSession().pipe(
          catchError((refreshError) => {
            auth.clearLocalSession();
            void router.navigate(['/login']);
            return throwError(() => refreshError);
          }),
          switchMap((tokens) => {
            const retryRequest = authRequest.clone({
              setHeaders: {
                Authorization: `Bearer ${tokens.access}`
              }
            });

            return next(retryRequest).pipe(
              catchError((retryError) => {
                if (!isOperationalRequest && !isAgentCoreRequest) {
                  auth.clearLocalSession();
                  void router.navigate(['/login']);
                }
                return throwError(() => retryError);
              })
            );
          })
        );
      }

      return throwError(() => error);
    })
  );
};

/** The session cookie authenticates. The browser has no token to attach, refresh or leak. */
function sendThroughBff(request: HttpRequest<unknown>, next: HttpHandlerFn, bffUrl: string, auth: AuthService, router: Router) {
  let url = request.url;
  if (isWithin(url, API_BASE_URL)) {
    // Auth does not serve people whose authority is KronIAM.
    return throwError(
      () =>
        new HttpErrorResponse({
          status: 403,
          url,
          error: { code: 'EXTERNAL_IDENTITY', message: 'Esta función aún no está disponible para cuentas de KronIAM.' }
        })
    );
  }
  if (isWithin(url, OPERATIONAL_API_BASE_URL)) {
    url = `${bffUrl}/api/operational${url.slice(OPERATIONAL_API_BASE_URL.length)}`;
  } else if (isWithin(url, AGENT_CORE_API_BASE_URL)) {
    url = `${bffUrl}/api/agent${url.slice(AGENT_CORE_API_BASE_URL.length)}`;
  }

  const session = auth.externalSession();
  const tenantId = auth.getTenantId();
  let headers = request.headers.set('X-Correlation-ID', crypto.randomUUID());
  if (session) {
    headers = headers.set('X-KronFlow-CSRF', session.csrf_token);
    if (tenantId) {
      headers = headers.set('X-Tenant-ID', String(tenantId));
    }
  }

  return next(request.clone({ url, headers })).pipe(
    catchError((error: unknown) => {
      if (session && error instanceof HttpErrorResponse) {
        if (error.status === 401 && auth.externalSession()) {
          const returnTo = router.url.split(/[?#]/)[0];
          auth.clearLocalSession();
          void router.navigate(['/login'], { queryParams: { identity: 'expired', return_to: returnTo } });
        } else if (error.status === 403 && SECOND_FACTOR.test(error.error?.error_code ?? error.error?.code ?? '')) {
          if (!router.url.startsWith('/second-factor')) {
            void router.navigate(['/second-factor'], { queryParams: { return_to: router.url.split(/[?#]/)[0] } });
          }
        } else if (error.status === 403 && error.error?.code === 'CSRF_FAILED') {
          auth.reload();
        }
      }
      return throwError(() => error);
    })
  );
}
