import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { NEVER, of, throwError } from 'rxjs';
import { vi } from 'vitest';
import { InvitationPreview } from '@domains/auth/domain/auth.model';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { InvitationPageComponent } from './invitation-page.component';

const TOKEN = 'a'.repeat(43);
const KEY = 'kronflow.invitation';

describe('InvitationPageComponent', () => {
  const calls = {
    startExternalLogin: vi.fn(),
    previewInvitation: vi.fn(),
    acceptInvitation: vi.fn(),
    rejectInvitation: vi.fn(),
    logout: vi.fn(() => of(void 0)),
    goToLogin: vi.fn()
  };

  function render(options: { signedIn?: boolean; standing?: InvitationPreview['standing']; enabled?: boolean } = {}) {
    calls.previewInvitation.mockReturnValue(
      of({ company: 'Café', role_code: 'VENDEDOR', email: 'p***@example.test', expires_at: '2027-01-01T00:00:00+00:00', standing: options.standing ?? 'accept' })
    );
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        {
          provide: AuthService,
          useValue: {
            ...calls,
            externalLoginEnabled: options.enabled ?? true,
            externalSession: signal(options.signedIn === false ? null : {}),
            currentUser: signal({ email: 'me@example.test' })
          }
        }
      ]
    });
    const fixture = TestBed.createComponent(InvitationPageComponent);
    fixture.detectChanges();
    const page: HTMLElement = fixture.nativeElement;
    const buttons = () => [...page.querySelectorAll('button')];
    const labels = () => buttons().map((button) => button.textContent!.trim()).filter((text) => !/tema/i.test(text) && text);
    const press = (label: string): void => {
      buttons().find((button) => button.textContent!.includes(label))!.click();
      fixture.detectChanges();
    };
    return { page, labels, press };
  }

  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
    history.replaceState(null, '', `/invitation#token=${TOKEN}`);
  });

  afterEach(() => {
    sessionStorage.clear();
    history.replaceState(null, '', '/');
  });

  it('takes the token out of the address and keeps it while the person signs in', () => {
    const { page, press } = render({ signedIn: false });
    expect(location.href).not.toContain(TOKEN);
    expect(page.innerHTML).not.toContain(TOKEN);
    expect(calls.previewInvitation).not.toHaveBeenCalled();
    press('Continuar con KronIAM');
    expect(calls.startExternalLogin).toHaveBeenCalledWith('/invitation');
    TestBed.resetTestingModule();
    render();
    expect(calls.previewInvitation).toHaveBeenCalledWith(TOKEN);
  });

  it('refuses a link without a valid token, or an installation without KronIAM', () => {
    for (const [hash, enabled] of [['', true], ['#token=short', true], [`#token=${TOKEN}`, false]] as const) {
      sessionStorage.clear();
      history.replaceState(null, '', `/invitation${hash}`);
      expect(render({ enabled }).page.textContent).toContain('Este enlace no sirve');
      expect(sessionStorage.length).toBe(0);
      TestBed.resetTestingModule();
    }
    expect(calls.previewInvitation).not.toHaveBeenCalled();
  });

  it('offers only what the account may do', () => {
    const expected: Record<InvitationPreview['standing'], string[]> = {
      accept: ['Aceptar y entrar', 'Rechazar invitación', 'Usar otra cuenta'],
      request: ['Pedir entrar', 'Usar otra cuenta'],
      waiting: ['Rechazar invitación', 'Usar otra cuenta'],
      taken: ['Usar otra cuenta'],
      mismatch: ['Usar otra cuenta']
    };
    for (const [standing, wanted] of Object.entries(expected)) {
      const { page, labels } = render({ standing: standing as InvitationPreview['standing'] });
      expect(labels()).toEqual(wanted);
      expect(page.textContent).toContain('Rol: Vendedor');
      TestBed.resetTestingModule();
    }
  });

  it('accepts once, and shows a refusal without losing the invitation', () => {
    const { page, press, labels } = render();
    calls.acceptInvitation.mockReturnValueOnce(throwError(() => ({ code: 'ALREADY_MEMBER', message: 'Ya está en el equipo.' })));
    press('Aceptar');
    expect(page.querySelector('[role=alert]')?.textContent).toContain('Ya está en el equipo.');
    calls.acceptInvitation.mockReturnValueOnce(NEVER);
    press('Aceptar');
    press('Aceptar');
    expect(calls.acceptInvitation).toHaveBeenCalledTimes(2);
    expect(labels().length).toBe(3);
  });

  it('waits for the team when the email is not verified', () => {
    const { page, press } = render({ standing: 'request' });
    calls.acceptInvitation.mockReturnValueOnce(of(void 0));
    press('Pedir entrar');
    expect(page.textContent).toContain('Ya pediste entrar');
    expect(sessionStorage.getItem(KEY)).toBe(TOKEN);
  });

  it('forgets the token when the invitation is over', () => {
    const { page, press } = render();
    calls.rejectInvitation.mockReturnValueOnce(of(void 0));
    press('Rechazar');
    expect(page.textContent).toContain('Invitación rechazada');
    expect(sessionStorage.length).toBe(0);
    TestBed.resetTestingModule();
    history.replaceState(null, '', `/invitation#token=${TOKEN}`);
    const other = render();
    calls.acceptInvitation.mockReturnValueOnce(throwError(() => ({ code: 'INVITATION_EXPIRED', message: 'La invitación venció.' })));
    other.press('Aceptar');
    expect(other.page.textContent).toContain('La invitación venció.');
    expect(sessionStorage.length).toBe(0);
  });
});
