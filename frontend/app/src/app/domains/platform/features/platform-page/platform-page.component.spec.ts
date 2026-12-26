import { HttpErrorResponse } from '@angular/common/http';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of, throwError } from 'rxjs';
import { vi } from 'vitest';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { PlatformApiService } from '@domains/platform/data-access/platform-api.service';
import { PlatformPageComponent } from './platform-page.component';

const company = (id: number, extra: object = {}) => ({
  id, name: `Empresa ${id}`, slug: `empresa-${id}`, country: 'CL', status: 'active', plan: 'free',
  created_at: '2026-12-01T00:00:00Z', purge_after: null, people: 1, workspace: 'active', ...extra
});

describe('PlatformPageComponent', () => {
  const api = {
    companies: vi.fn(), changePlan: vi.fn(), changeStatus: vi.fn(), purge: vi.fn(), messages: vi.fn(),
    reviewMessage: vi.fn(), exportContact: vi.fn(), eraseContact: vi.fn(), events: vi.fn()
  };

  function render(...items: object[]) {
    api.companies.mockReturnValue(of({ items, more: false }));
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        { provide: PlatformApiService, useValue: api },
        { provide: AuthService, useValue: { currentTenant: signal(null) } }
      ]
    });
    const fixture = TestBed.createComponent(PlatformPageComponent);
    fixture.detectChanges();
    const page: HTMLElement = fixture.nativeElement;
    const button = (label: string) => [...page.querySelectorAll('button')].find((item) => item.textContent!.includes(label))!;
    const press = (label: string): void => {
      button(label).click();
      fixture.detectChanges();
    };
    const type = (selector: string, value: string): void => {
      page.querySelector<HTMLInputElement>(selector)!.value = value;
    };
    const choose = (selector: string, value: string): HTMLSelectElement => {
      const select = page.querySelector<HTMLSelectElement>(selector)!;
      select.value = value;
      select.dispatchEvent(new Event('change'));
      fixture.detectChanges();
      return select;
    };
    return { page, button, press, type, choose };
  }

  beforeEach(() => {
    vi.clearAllMocks();
    HTMLDialogElement.prototype.showModal = vi.fn();
    HTMLDialogElement.prototype.close = vi.fn();
  });

  it('shows the plan of the server until the change is accepted', () => {
    const { page, choose } = render(company(1));
    api.changePlan.mockReturnValueOnce(throwError(() => new HttpErrorResponse({ status: 403, error: { detail: 'Ingresa otra vez.' } })));
    expect(choose('li select', 'pro').value).toBe('free');
    expect(api.changePlan).toHaveBeenCalledWith(1, 'pro');
    expect(page.querySelector('[role=alert]')?.textContent).toContain('Ingresa otra vez.');
    expect(api.companies).toHaveBeenCalledTimes(1);
  });

  it('removes a company only after its term and with its address written', () => {
    const { button } = render(company(1, { status: 'pending_purge', purge_after: '2999-01-01T00:00:00Z' }));
    expect(button('Eliminar Empresa 1').disabled).toBe(true);
    TestBed.resetTestingModule();
    const due = render(company(2, { status: 'pending_purge', purge_after: '2020-01-01T00:00:00Z' }));
    due.press('Eliminar Empresa 2');
    expect(api.purge).not.toHaveBeenCalled();
    due.type('#purge-slug', ' empresa-2 ');
    api.purge.mockReturnValueOnce(of({}));
    due.press('Eliminar definitivamente');
    expect(api.purge).toHaveBeenCalledWith(2, 'empresa-2');
  });

  it('asks twice before erasing the messages of a person, and again for another address', () => {
    const { page, press, type } = render();
    expect(page.textContent).toContain('No hay empresas');
    press('Datos de contacto');
    type('input[type=email]', 'a@example.test');
    press('Eliminar sus mensajes');
    type('input[type=email]', 'b@example.test');
    press('Confirmar');
    expect(api.eraseContact).not.toHaveBeenCalled();
    api.eraseContact.mockReturnValueOnce(of({ deleted: 2 }));
    press('Confirmar');
    expect(api.eraseContact).toHaveBeenCalledWith('b@example.test');
    expect(page.querySelector('[role=status]')?.textContent).toContain('2');
  });
});
