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

  function render(external: object | null): HTMLElement {
    TestBed.configureTestingModule({
      providers: [
        { provide: Router, useValue: router },
        { provide: WorkspaceStateService, useValue: { logout: vi.fn() } },
        {
          provide: AuthService,
          useValue: { externalSession: signal(external), currentUser: signal({ email: 'person@example.test' }), isLoading: signal(false), logout }
        }
      ]
    });
    const fixture = TestBed.createComponent(CreateCompanyPageComponent);
    fixture.detectChanges();
    click = (): void => {
      fixture.nativeElement.querySelector('.no-company button').click();
      fixture.detectChanges();
    };
    return fixture.nativeElement;
  }
  let click: () => void;

  beforeEach(() => vi.clearAllMocks());

  it('asks an Auth account for its company', () => {
    expect(render(null).querySelector('#company-name')).not.toBeNull();
  });

  it('only lets a KronIAM account without a company sign out', () => {
    const page = render({});
    expect(page.querySelector('form')).toBeNull();
    expect(page.textContent).toContain('person@example.test');
    expect(page.querySelectorAll('.no-company button').length).toBe(1);
    logout.mockReturnValueOnce(throwError(() => ({ code: 'X', message: 'No pudimos cerrar tu sesión.' })));
    click();
    expect(page.querySelector('[role=alert]')?.textContent).toContain('No pudimos cerrar tu sesión.');
    expect(router.navigate).not.toHaveBeenCalled();
    logout.mockReturnValueOnce(of(null));
    click();
    expect(router.navigate).toHaveBeenCalledWith(['/login']);
  });
});
