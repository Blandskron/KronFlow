import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { vi } from 'vitest';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { AccountDataComponent } from './account-data.component';

describe('AccountDataComponent', () => {
  const auth = { session: signal({}), exportMyData: vi.fn(), eraseMyData: vi.fn(), goToLogin: vi.fn() };

  function render() {
    TestBed.configureTestingModule({ providers: [{ provide: AuthService, useValue: auth }] });
    const fixture = TestBed.createComponent(AccountDataComponent);
    fixture.detectChanges();
    const page: HTMLElement = fixture.nativeElement;
    const press = (label: string): void => {
      [...page.querySelectorAll('button')].find((item) => item.textContent!.includes(label))!.click();
      fixture.detectChanges();
    };
    return { page, press };
  }

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.clearAllMocks();
    // jsdom has no modal dialogs.
    HTMLDialogElement.prototype.showModal = vi.fn();
    HTMLDialogElement.prototype.close = vi.fn();
  });

  it('downloads the copy of the server', () => {
    // jsdom has neither object addresses nor downloads.
    const save = vi.fn((_file: Blob) => 'blob:x');
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: save, revokeObjectURL: vi.fn() }));
    const names: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      names.push(this.download);
    });
    const { page, press } = render();
    auth.exportMyData.mockReturnValueOnce(throwError(() => ({ code: 'X', message: 'Intenta más tarde.' })));
    press('Descargar mis datos');
    expect(page.querySelector('[role=alert]')?.textContent).toContain('Intenta más tarde.');
    auth.exportMyData.mockReturnValueOnce(of({ profile: {} }));
    press('Descargar mis datos');
    expect(names).toEqual(['kronflow-mis-datos.json']);
    expect(save.mock.calls[0][0].type).toBe('application/json');
    expect(page.querySelector('[role=alert]')).toBeNull();
  });

  it('removes nothing until the person confirms, and explains a refusal', () => {
    const { page, press } = render();
    press('Eliminar mis datos');
    expect(HTMLDialogElement.prototype.showModal).toHaveBeenCalledTimes(1);
    expect(auth.eraseMyData).not.toHaveBeenCalled();
    auth.eraseMyData.mockReturnValueOnce(throwError(() => ({ code: 'LAST_OWNER', message: 'Nombra antes a otra persona.' })));
    press('Eliminar definitivamente');
    expect(page.querySelector('dialog [role=alert]')?.textContent).toContain('Nombra antes a otra persona.');
    expect(auth.goToLogin).not.toHaveBeenCalled();
    auth.eraseMyData.mockReturnValueOnce(of(void 0));
    press('Eliminar definitivamente');
    expect(auth.goToLogin).toHaveBeenCalledTimes(1);
  });
});
