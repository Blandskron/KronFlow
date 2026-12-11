import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { StateViewComponent, ViewState } from './state-view.component';

@Component({
  imports: [StateViewComponent],
  template: `<kronflow-state-view [state]="state()" (retry)="retries.set(retries() + 1)" />`
})
class HostComponent {
  readonly state = signal<ViewState>('loading');
  readonly retries = signal(0);
}

describe('StateViewComponent', () => {
  function render(state: ViewState) {
    const fixture = TestBed.createComponent(HostComponent);
    fixture.componentInstance.state.set(state);
    fixture.detectChanges();
    return fixture;
  }

  it('announces loading as busy status', () => {
    const el: HTMLElement = render('loading').nativeElement;
    expect(el.querySelector('[role="status"][aria-busy="true"]')).not.toBeNull();
  });

  it('shows a forbidden message without retry', () => {
    const el: HTMLElement = render('forbidden').nativeElement;
    expect(el.textContent).toContain('No tienes acceso');
    expect(el.querySelector('button')).toBeNull();
  });

  it('offers retry for errors and emits it', () => {
    const fixture = render('error');
    const el: HTMLElement = fixture.nativeElement;
    expect(el.querySelector('[role="alert"]')).not.toBeNull();
    el.querySelector<HTMLButtonElement>('button')!.click();
    expect(fixture.componentInstance.retries()).toBe(1);
  });

  it('renders nothing when ready', () => {
    const el: HTMLElement = render('ready').nativeElement;
    expect(el.textContent?.trim()).toBe('');
  });
});
