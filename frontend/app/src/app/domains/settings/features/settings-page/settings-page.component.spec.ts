import { HttpErrorResponse } from '@angular/common/http';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap, provideRouter } from '@angular/router';
import { of, throwError } from 'rxjs';
import { vi } from 'vitest';
import { WorkspaceStateService } from '@core/services/workspace-state.service';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { TenantService } from '@domains/auth/data-access/tenant.service';
import { SettingsPageComponent } from './settings-page.component';

const USER = { id: 1, email: 'me@example.test', profile: { display_name: 'Yo', mfa_enabled: true } };
const member = (id: number, role: string, extra: object = {}) => ({
  id, tenant: 3, user: id, user_email: `p${id}@example.test`, role_codes: [role], status: 'active', ...extra
});
const invitation = (id: number, extra: object = {}) => ({
  id, email: `i${id}@example.test`, role_code: 'VIEWER', status: 'pending', request: null, ...extra
});

describe('SettingsPageComponent', () => {
  const tenants = {
    getCompany: vi.fn(),
    updateTenant: vi.fn(),
    listMembers: vi.fn(),
    listInvitations: vi.fn(),
    updateMember: vi.fn(),
    approveInvitation: vi.fn(),
    revokeInvitation: vi.fn()
  };

  function render(tab: string, options: { external?: boolean; role?: string } = {}) {
    const currentTenant = signal<object>({ id: 3, name: 'Café', plan: 'free', country: 'CL', status: 'active' });
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        { provide: ActivatedRoute, useValue: { snapshot: { queryParamMap: convertToParamMap({ tab }) } } },
        { provide: WorkspaceStateService, useValue: { company: signal(null) } },
        { provide: TenantService, useValue: tenants },
        {
          provide: AuthService,
          useValue: {
            externalSession: signal(options.external === false ? null : { user: USER, second_factor_url: 'https://id.example.test/account/second-factor/' }),
            currentUser: signal(USER),
            currentTenant,
            setCurrentTenant: (next: object) => currentTenant.set(next),
            displayName: signal('Yo'),
            getTenantId: () => 3,
            hasPermission: () => true,
            hasRole: (role: string) => role === (options.role ?? 'TENANT_OWNER')
          }
        }
      ]
    });
    const fixture = TestBed.createComponent(SettingsPageComponent);
    fixture.detectChanges();
    const page: HTMLElement = fixture.nativeElement;
    const button = (label: string) =>
      [...page.querySelectorAll('button')].find((item) => (item.textContent + (item.getAttribute('aria-label') ?? '')).includes(label));
    const press = (label: string): void => {
      button(label)!.click();
      fixture.detectChanges();
    };
    return { page, button, press, form: fixture.componentInstance.companyForm };
  }

  beforeEach(() => {
    vi.clearAllMocks();
    tenants.getCompany.mockReturnValue(of({ name: 'Café', legal_name: 'Café SpA', tax_id: '1-9' }));
    tenants.listMembers.mockReturnValue(of([member(1, 'TENANT_OWNER'), member(2, 'VENDEDOR', { email_verified: false })]));
    tenants.listInvitations.mockReturnValue(of([invitation(5), invitation(6, { request: { email: 'x@example.test', display_name: 'Ana' } })]));
  });

  it('never saves a company that it could not read', () => {
    tenants.getCompany.mockReturnValueOnce(throwError(() => new HttpErrorResponse({ status: 503 })));
    const { page, button } = render('company');
    expect(page.querySelector('.notice.error')).not.toBeNull();
    expect(button('Guardar')?.disabled).toBe(true);
  });

  it('loads every field of the company and sends no logo', () => {
    const { form, press, page } = render('company');
    expect(form.getRawValue().legal_name).toBe('Café SpA');
    expect(page.querySelector('input[type=file]')).toBeNull();
    tenants.updateTenant.mockReturnValueOnce(of({ name: 'Nuevo' }));
    press('Guardar');
    const [id, sent] = tenants.updateTenant.mock.calls[0];
    expect(id).toBe(3);
    expect(sent).toMatchObject({ legal_name: 'Café SpA', tax_id: '1-9' });
    expect(sent).not.toHaveProperty('logo_url');
    // What the answer does not say stays as it was.
    expect(form.getRawValue()).toMatchObject({ name: 'Nuevo', legal_name: 'Café SpA' });
  });

  it('keeps the page of Auth accounts as it was', () => {
    const { page } = render('company', { external: false });
    expect(tenants.getCompany).not.toHaveBeenCalled();
    expect(page.querySelector('input[type=file]')).not.toBeNull();
  });

  it('sends a KronIAM account to KronIAM for its profile', () => {
    const { page } = render('profile');
    expect(page.querySelector('form')).toBeNull();
    expect(page.querySelector<HTMLAnchorElement>('a[target=_blank]')?.href).toContain('/account/second-factor/');
  });

  it('approves only who asked to enter, and closes any pending invitation', () => {
    const { page, press } = render('team');
    const rows = [...page.querySelectorAll('.invitation')];
    expect(rows.map((row) => row.textContent!.includes('Aprobar'))).toEqual([false, true]);
    expect(rows[1].textContent).toContain('Ana pide entrar con la cuenta x@example.test');
    expect(page.textContent).toContain('correo sin verificar');
    tenants.approveInvitation.mockReturnValueOnce(of({}));
    press('Aprobar');
    expect(tenants.approveInvitation).toHaveBeenCalledWith(6);
    expect(tenants.listMembers).toHaveBeenCalledTimes(2);
    tenants.revokeInvitation.mockReturnValueOnce(of({}));
    press('Anular');
    expect(tenants.revokeInvitation).toHaveBeenCalledWith(5);
  });

  it('explains a refusal of the server', () => {
    const { page } = render('team');
    const detail = 'La empresa necesita al menos una persona propietaria.';
    tenants.updateMember.mockReturnValueOnce(throwError(() => new HttpErrorResponse({ status: 409, error: { detail } })));
    const save = [...page.querySelectorAll<HTMLButtonElement>('[aria-label="Guardar rol"]')];
    expect(save.map((item) => item.disabled)).toEqual([true, false]);
    save[1].click();
    TestBed.tick();
    expect(page.querySelector('.notice.error')?.textContent).toContain(detail);
  });

  it('does not let an administrator touch an owner', () => {
    tenants.listMembers.mockReturnValueOnce(of([member(7, 'TENANT_OWNER'), member(8, 'VIEWER')]));
    const { page } = render('team', { role: 'TENANT_ADMIN' });
    const selects = [...page.querySelectorAll<HTMLSelectElement>('.role-select')];
    expect(selects.map((item) => [item.value, item.disabled])).toEqual([['TENANT_OWNER', true], ['VIEWER', false]]);
    expect(selects[1].querySelector<HTMLOptionElement>('[value=TENANT_OWNER]')?.disabled).toBe(true);
  });
});
