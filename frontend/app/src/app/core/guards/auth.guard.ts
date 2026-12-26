import { inject } from '@angular/core';
import { CanActivateFn, Router, UrlTree } from '@angular/router';
import { AuthService } from '@domains/auth/data-access/auth-api.service';

/** Only guides the person: each API decides again with every request. */
export const authGuard: CanActivateFn = (_route, state): boolean | UrlTree => {
  const auth = inject(AuthService);
  const router = inject(Router);
  // The query may have personal data, and it would stay in the address of the sign-in.
  const path = state.url.split(/[?#]/)[0];
  const isOnboarding = path === '/onboarding/company';

  if (!auth.isAuthenticated()) {
    return router.createUrlTree(['/login'], { queryParams: { return_to: path } });
  }
  if (path === '/second-factor') {
    return true;
  }
  if (path === '/platform') {
    return auth.isAdministrator() || router.createUrlTree(['/app/home']);
  }
  if (!auth.currentTenant()) {
    return isOnboarding || router.createUrlTree(['/onboarding/company']);
  }
  if (isOnboarding) {
    return router.createUrlTree(['/app/home']);
  }
  return !auth.requiresSecondFactor() || router.createUrlTree(['/second-factor'], { queryParams: { return_to: path } });
};

/** The pages for who has not signed in. */
export const noAuthGuard: CanActivateFn = (): boolean | UrlTree =>
  !inject(AuthService).isAuthenticated() || inject(Router).createUrlTree(['/app/home']);

/** Accounts are created in KronIAM. This address is the one that the public site links to. */
export const signUpGuard: CanActivateFn = (): boolean => {
  inject(AuthService).signIn('', 'create');
  return false;
};
