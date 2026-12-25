import { HttpErrorResponse } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { vi } from 'vitest';
import { RecordListComponent } from './record-list.component';

const line = (id: number, event: string) => ({ id, event, company_id: 3, created_at: '2026-12-24T10:00:00Z', actor: 'Ana', details: {} });

describe('RecordListComponent', () => {
  function render(load: ReturnType<typeof vi.fn>, showCompany = false) {
    const fixture = TestBed.createComponent(RecordListComponent);
    fixture.componentRef.setInput('load', load);
    fixture.componentRef.setInput('showCompany', showCompany);
    fixture.detectChanges();
    const page: HTMLElement = fixture.nativeElement;
    const press = (label: string): void => {
      [...page.querySelectorAll('button')].find((item) => item.textContent!.includes(label))!.click();
      fixture.detectChanges();
    };
    return { page, press };
  }

  it('adds the previous ones below, asking from the last one', () => {
    const load = vi.fn();
    load.mockReturnValueOnce(of({ items: [line(9, 'company.created'), line(8, 'something.new')], more: true }));
    load.mockReturnValueOnce(of({ items: [line(2, 'company.updated')], more: false }));
    const { page, press } = render(load, true);
    press('Ver anteriores');
    expect(load.mock.calls).toEqual([[undefined], [8]]);
    expect([...page.querySelectorAll('li strong')].map((item) => item.textContent)).toEqual(['Empresa creada', 'something.new', 'Datos de la empresa editados']);
    expect(page.querySelector('li')?.textContent).toContain('empresa 3');
    expect(page.querySelector('button')).toBeNull();
  });

  it('keeps what it has when the next part fails, and offers to retry', () => {
    const load = vi.fn();
    load.mockReturnValueOnce(of({ items: [line(9, 'company.created')], more: true }));
    load.mockReturnValueOnce(throwError(() => new HttpErrorResponse({ status: 500 })));
    load.mockReturnValueOnce(of({ items: [], more: false }));
    const { page, press } = render(load);
    press('Ver anteriores');
    expect(page.querySelectorAll('li').length).toBe(1);
    press('Reintentar');
    expect(load).toHaveBeenLastCalledWith(9);
  });
});
