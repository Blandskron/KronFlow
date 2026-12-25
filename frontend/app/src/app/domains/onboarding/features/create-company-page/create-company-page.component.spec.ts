import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { of, throwError } from 'rxjs';
import { vi } from 'vitest';
import { WorkspaceStateService } from '@core/services/workspace-state.service';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { CreateCompanyPageComponent } from './create-company-page.component';

describe('CreateCompanyPageComponent', () => {
  let navigate: ReturnType<typeof vi.fn>;
  const logout = vi.fn();
  const createCompany = vi.fn();

  function render(administrator = false) {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        { provide: WorkspaceStateService, useValue: { logout: vi.fn() } },
        {
          provide: AuthService,
          useValue: {
            isAdministrator: signal(administrator),
            currentUser: signal({ email: 'person@example.test' }),
            isLoading: signal(false),
            logout,
            createCompany
          }
        }
      ]
    });
    navigate = vi.fn(() => Promise.resolve(true));
    TestBed.inject(Router).navigate = navigate as unknown as Router['navigate'];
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

  it('asks for the company, tells how to join another and leaves who administers the installation through', () => {
    expect(render(true).page.querySelector('a[href="/platform"]')).not.toBeNull();
    TestBed.resetTestingModule();
    const { page } = render();
    expect(page.querySelector('#company-name')).not.toBeNull();
    expect(page.textContent).toContain('person@example.test');
    expect(page.textContent).toContain('invitación');
    expect(page.querySelector('a[href="/platform"]')).toBeNull();
  });

  it('creates it once the form is valid and shows why it could not', () => {
    const { page, act, form } = render();
    const submit = () => act(() => page.querySelector('form')!.dispatchEvent(new Event('submit')));
    submit();
    expect(createCompany).not.toHaveBeenCalled();
    form.patchValue({ name: ' Café ', country: 'cl' });
    createCompany.mockReturnValueOnce(throwError(() => ({ code: 'COMPANY_LIMIT', message: 'Llegaste al máximo.' })));
    submit();
    expect(createCompany).toHaveBeenCalledWith({ name: 'Café', legal_name: undefined, tax_id: undefined, country: 'CL' });
    expect(page.querySelector('[role=alert]')?.textContent).toContain('Llegaste al máximo.');
  });

  it('lets them sign out, and says when it could not', () => {
    const { page, act } = render();
    const leave = () => act(() => [...page.querySelectorAll('button')].find((button) => button.textContent!.includes('Cerrar sesión'))!.click());
    logout.mockReturnValueOnce(throwError(() => ({ code: 'X', message: 'No pudimos cerrar tu sesión.' })));
    leave();
    expect(page.querySelector('[role=alert]')?.textContent).toContain('No pudimos cerrar tu sesión.');
    expect(navigate).not.toHaveBeenCalled();
    logout.mockReturnValueOnce(of(null));
    leave();
    expect(navigate).toHaveBeenCalledWith(['/login']);
  });
});
