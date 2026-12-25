import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { ActivatedRouteSnapshot, CanActivateFn, Router, RouterStateSnapshot, UrlTree, provideRouter } from '@angular/router';
import { vi } from 'vitest';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { authGuard, noAuthGuard, signUpGuard } from './auth.guard';

describe('guards of the session', () => {
  const signIn = vi.fn();

  function setup(session: { signedIn?: boolean; company?: boolean; administrator?: boolean; secondFactor?: boolean } = {}) {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        {
          provide: AuthService,
          useValue: {
            isAuthenticated: signal(session.signedIn ?? true),
            isAdministrator: signal(session.administrator ?? false),
            currentTenant: signal(session.company === false ? null : { id: 10, name: 'Acme' }),
            requiresSecondFactor: signal(session.secondFactor ?? false),
            signIn
          }
        }
      ]
    });
    /** Where the guard sends the person, or whether they stay. */
    return (url: string, guard: CanActivateFn = authGuard) => {
      const result = TestBed.runInInjectionContext(() => guard({} as ActivatedRouteSnapshot, { url } as RouterStateSnapshot));
      return result instanceof UrlTree ? TestBed.inject(Router).serializeUrl(result) : result;
    };
  }

  beforeEach(() => vi.clearAllMocks());

  it('asks to sign in and remembers the page, without its query', () => {
    const visit = setup({ signedIn: false });
    expect(visit('/app/leads?q=private#x')).toBe('/login?return_to=%2Fapp%2Fleads');
    expect(visit('/platform')).toBe('/login?return_to=%2Fplatform');
    expect(visit('/login', noAuthGuard)).toBe(true);
  });

  it('opens the CRM to who has a company, and the onboarding to who has none', () => {
    let visit = setup();
    expect(visit('/app/home')).toBe(true);
    expect(visit('/onboarding/company')).toBe('/app/home');
    expect(visit('/login', noAuthGuard)).toBe('/app/home');
    TestBed.resetTestingModule();
    visit = setup({ company: false });
    expect(visit('/app/home')).toBe('/onboarding/company');
    expect(visit('/onboarding/company')).toBe(true);
  });

  it('keeps who manages a company on the second factor page until they have one', () => {
    const visit = setup({ secondFactor: true });
    expect(visit('/app/leads?q=private')).toBe('/second-factor?return_to=%2Fapp%2Fleads');
    expect(visit('/second-factor')).toBe(true);
  });

  it('opens the administration only to who has it, even without a company', () => {
    expect(setup()('/platform')).toBe('/app/home');
    TestBed.resetTestingModule();
    expect(setup({ administrator: true, company: false })('/platform')).toBe(true);
  });

  it('sends a new person to the registration of KronIAM', () => {
    expect(setup({ signedIn: false })('/registrarse', signUpGuard)).toBe(false);
    expect(signIn).toHaveBeenCalledWith('', 'create');
  });
});
