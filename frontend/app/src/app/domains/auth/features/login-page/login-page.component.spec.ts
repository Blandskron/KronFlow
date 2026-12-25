import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { vi } from 'vitest';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { LoginComponent } from './login-page.component';

describe('LoginComponent', () => {
  const signIn = vi.fn();

  function render(inputs: { return_to?: string; identity?: string } = {}) {
    TestBed.configureTestingModule({ providers: [provideRouter([]), { provide: AuthService, useValue: { session: signal(null), signIn } }] });
    const fixture = TestBed.createComponent(LoginComponent);
    Object.entries(inputs).forEach(([name, value]) => fixture.componentRef.setInput(name, value));
    fixture.detectChanges();
    return fixture.nativeElement as HTMLElement;
  }

  it('sends the person to KronIAM and never asks for a password', () => {
    const page = render({ return_to: '/app/leads' });
    expect(page.querySelector('input, form')).toBeNull();
    const press = (label: string) => [...page.querySelectorAll('button')].find((item) => item.textContent!.includes(label))!.click();
    press('Continuar con KronIAM');
    expect(signIn).toHaveBeenLastCalledWith('/app/leads');
    press('Crear cuenta');
    expect(signIn).toHaveBeenLastCalledWith('/app/leads', 'create');
  });

  it('explains only the outcomes that it knows', () => {
    expect(render({ identity: 'denied' }).querySelector('[role=alert]')?.textContent).toContain('no tiene acceso');
    for (const identity of ['<b>x</b>', 'constructor', '']) {
      TestBed.resetTestingModule();
      expect(render({ identity }).querySelector('[role=alert]')).toBeNull();
    }
  });
});
