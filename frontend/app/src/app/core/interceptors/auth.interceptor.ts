import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { Router } from '@angular/router';
import { catchError, throwError } from 'rxjs';
import { BFF_BASE_URL, isWithin } from '@core/config/api.config';
import { AuthService } from '@domains/auth/data-access/auth-api.service';

/** The first closes a tenant to whoever manages it. The second, one critical action. */
const SECOND_FACTOR = /^([A-Z_]+_403_)?(RECENT_)?SECOND_FACTOR_REQUIRED$/;

/** The session cookie authenticates. The browser has no token to attach, refresh or leak. */
export const authInterceptor: HttpInterceptorFn = (request, next) => {
  if (!isWithin(request.url, BFF_BASE_URL)) {
    // Another origin receives neither credentials nor identifiers.
    return next(request);
  }
  const auth = inject(AuthService);
  const router = inject(Router);
  const session = auth.session();
  const tenantId = auth.getTenantId();
  let headers = request.headers.set('X-Correlation-ID', crypto.randomUUID());
  if (session) {
    headers = headers.set('X-KronFlow-CSRF', session.csrf_token);
    if (tenantId) {
      headers = headers.set('X-Tenant-ID', String(tenantId));
    }
  }

  return next(request.clone({ headers })).pipe(
    catchError((error: unknown) => {
      if (session && error instanceof HttpErrorResponse) {
        const here = router.url.split(/[?#]/)[0];
        if (error.status === 401 && auth.session()) {
          auth.clearLocalSession();
          void router.navigate(['/login'], { queryParams: { identity: 'expired', return_to: here } });
        } else if (error.status === 403 && SECOND_FACTOR.test(error.error?.error_code ?? error.error?.code ?? '')) {
          if (here !== '/second-factor') {
            void router.navigate(['/second-factor'], { queryParams: { return_to: here } });
          }
        } else if (error.status === 403 && error.error?.code === 'CSRF_FAILED') {
          auth.reload();
        }
      }
      return throwError(() => error);
    })
  );
};
