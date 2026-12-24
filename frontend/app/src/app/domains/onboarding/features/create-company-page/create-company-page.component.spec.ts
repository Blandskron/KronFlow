import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';
import { of, throwError } from 'rxjs';
import { vi } from 'vitest';
import { WorkspaceStateService } from '@core/services/workspace-state.service';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { CreateCompanyPageComponent } from './create-company-page.component';

describe('CreateCompanyPageComponent', () => {
  const router = { navigate: vi.fn(() => Promise.resolve(true)) };
  const logout = vi.fn();
  const completeTenantOnboarding = vi.fn();

  function render(external: object | null) {
    TestBed.configureTestingModule({
      providers: [
        { provide: Router, useValue: router },
        { provide: WorkspaceStateService, useValue: { logout: vi.fn() } },
        {
          provide: AuthService,
          useValue: {
            externalSession: signal(external),
            currentUser: signal({ email: 'person@example.test' }),
            isLoading: signal(false),
            logout,
            completeTenantOnboarding
          }
        }
      ]
    });
    const fixture = TestBed.createComponent(CreateCompanyPageComponent);
    fixture.detectChanges();
    const page: HTMLElement = fixture.nativeElement;
    const act = (event: () => void): void => {
      event();
      fixture.detectChanges();
    };
    return { page, act, form: fixture.componentInstance.form };
  }

  beforeEach(() => vi.clearAllMocks());

  it('asks every account for its company, and tells a KronIAM one how to join another', () => {
    expect(render(null).page.textContent).not.toContain('KronIAM');
    TestBed.resetTestingModule();
    const { page } = render({});
    expect(page.querySelector('#company-name')).not.toBeNull();
    expect(page.textContent).toContain('person@example.test');
    expect(page.textContent).toContain('invitación');
  });

  it('creates it once the form is valid and shows why it could not', () => {
    const { page, act, form } = render({});
    const submit = () => act(() => page.querySelector('form')!.dispatchEvent(new Event('submit')));
    submit();
    expect(completeTenantOnboarding).not.toHaveBeenCalled();
    form.patchValue({ name: ' Café ', country: 'cl' });
    completeTenantOnboarding.mockReturnValueOnce(throwError(() => ({ code: 'COMPANY_LIMIT', message: 'Llegaste al máximo.' })));
    submit();
    expect(completeTenantOnboarding).toHaveBeenCalledWith({ name: 'Café', legal_name: undefined, tax_id: undefined, country: 'CL' });
    expect(page.querySelector('[role=alert]')?.textContent).toContain('Llegaste al máximo.');
  });

  it('lets them sign out, and says when it could not', () => {
    const { page, act } = render({});
    const leave = () => act(() => [...page.querySelectorAll('button')].find((button) => button.textContent!.includes('Cerrar sesión'))!.click());
    logout.mockReturnValueOnce(throwError(() => ({ code: 'X', message: 'No pudimos cerrar tu sesión.' })));
    leave();
    expect(page.querySelector('[role=alert]')?.textContent).toContain('No pudimos cerrar tu sesión.');
    expect(router.navigate).not.toHaveBeenCalled();
    logout.mockReturnValueOnce(of(null));
    leave();
    expect(router.navigate).toHaveBeenCalledWith(['/login']);
  });
});
