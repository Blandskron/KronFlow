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

const PROFILE = {
  display_name: 'Yo', email: 'me@example.test', email_verified: true, avatar_url: '', phone: '', timezone: 'America/Santiago', locale: 'es-CL'
};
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
    updateCompany: vi.fn(),
    setLogo: vi.fn(),
    getWorkspace: vi.fn(),
    rotateIngestKey: vi.fn(),
    listMembers: vi.fn(),
    listInvitations: vi.fn(),
    updateMember: vi.fn(),
    approveInvitation: vi.fn(),
    revokeInvitation: vi.fn()
  };

  const account = { getProfile: vi.fn(), updateProfile: vi.fn(), setAvatar: vi.fn() };

  function render(tab: string, options: { role?: string } = {}) {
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
            ...account,
            session: signal({ user: USER, account_url: 'https://id.example.test/account/', second_factor_url: 'https://id.example.test/account/second-factor/' }),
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
    account.getProfile.mockReturnValue(of(PROFILE));
    tenants.getWorkspace.mockReturnValue(of({ tenant_code: 'cafe-3', status: 'active', plan: 'free', provisioned_at: null }));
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

  it('loads every field of the company and sends only those', () => {
    const { form, press } = render('company');
    expect(form.getRawValue().legal_name).toBe('Café SpA');
    tenants.updateCompany.mockReturnValueOnce(of({ name: 'Nuevo' }));
    press('Guardar');
    const [sent] = tenants.updateCompany.mock.calls[0];
    expect(sent).toMatchObject({ legal_name: 'Café SpA', tax_id: '1-9' });
    expect(sent).not.toHaveProperty('logo_url');
    // What the answer does not say stays as it was.
    expect(form.getRawValue()).toMatchObject({ name: 'Nuevo', legal_name: 'Café SpA' });
  });

  it('replaces and removes the logo', () => {
    const { page, press } = render('company');
    const choose = (name: string): void => {
      const input = page.querySelector<HTMLInputElement>('input[type=file]')!;
      Object.defineProperty(input, 'files', { configurable: true, value: [new File(['x'], name)] });
      input.dispatchEvent(new Event('change'));
      TestBed.tick();
    };
    tenants.setLogo.mockReturnValueOnce(throwError(() => new HttpErrorResponse({ status: 422, error: { detail: 'No es una imagen.' } })));
    choose('a.txt');
    expect(page.querySelector('.notice.error')?.textContent).toContain('No es una imagen.');
    tenants.setLogo.mockReturnValueOnce(of({ logo_url: '/media/a.webp' }));
    choose('a.png');
    expect(page.querySelector<HTMLImageElement>('.logo-preview img')?.src).toContain('/media/a.webp');
    tenants.setLogo.mockReturnValueOnce(of({ logo_url: '' }));
    press('Quitar logo');
    expect(tenants.setLogo).toHaveBeenLastCalledWith(null);
    expect(page.querySelector('.logo-preview img')).toBeNull();
  });

  it('edits what KronFlow keeps of the person, and sends them to KronIAM for the rest', () => {
    const { page, press } = render('profile');
    expect(page.querySelector<HTMLAnchorElement>('a[href="https://id.example.test/account/"]')).not.toBeNull();
    const phone = page.querySelector<HTMLInputElement>('[formcontrolname=phone]')!;
    phone.value = 'no es un teléfono';
    phone.dispatchEvent(new Event('input'));
    press('Guardar');
    expect(account.updateProfile).not.toHaveBeenCalled();
    phone.value = '+56 9 1111 2222';
    phone.dispatchEvent(new Event('input'));
    account.updateProfile.mockReturnValueOnce(of(PROFILE));
    press('Guardar');
    expect(account.updateProfile).toHaveBeenCalledWith({ phone: '+56 9 1111 2222', timezone: 'America/Santiago', locale: 'es-CL' });
  });

  it('changes the key of the channels after a second press, and shows it once', () => {
    const { page, press } = render('channels');
    expect(page.textContent).toContain('cafe-3');
    press('clave');
    expect(tenants.rotateIngestKey).not.toHaveBeenCalled();
    tenants.rotateIngestKey.mockReturnValueOnce(of({ ingest_key: 'synthetic-new-key' }));
    press('Confirmar');
    const shown = () => page.textContent + [...page.querySelectorAll('input')].map((item) => item.value).join();
    expect(shown()).toContain('synthetic-new-key');
    press('Empresa');
    press('Canales');
    expect(shown()).not.toContain('synthetic-new-key');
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
