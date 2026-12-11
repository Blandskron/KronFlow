import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { API_BASE_URL } from '@core/config/api.config';
import { vi } from 'vitest';
import { WhatsAppPageComponent } from './whatsapp-page.component';

describe('WhatsAppPageComponent', () => {
  const url = `${API_BASE_URL}/tenants/5/whatsapp/`;
  const disconnected = {
    status: 'disconnected',
    diagnostics: {
      status_changed_at: '2026-12-11T10:00:00Z',
      retry_attempts: 0,
      retry_limit: 5,
      retry_exhausted: false,
      next_action: 'connect'
    }
  };

  function problem(status: number, errorCode: string) {
    return { status, statusText: 'Error', body: { error_code: errorCode, detail: 'x' } };
  }

  function setup() {
    localStorage.setItem('kronflow.tenant_id', '5');
    TestBed.configureTestingModule({
      imports: [WhatsAppPageComponent],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()]
    });
    const fixture = TestBed.createComponent(WhatsAppPageComponent);
    return { fixture, component: fixture.componentInstance, httpMock: TestBed.inject(HttpTestingController) };
  }

  afterEach(() => {
    vi.useRealTimers();
    localStorage.clear();
  });

  it('keeps the last state and explains a workspace that is not ready when linking fails', () => {
    const { fixture, component, httpMock } = setup();
    vi.useFakeTimers();
    fixture.detectChanges();
    vi.advanceTimersByTime(0);
    httpMock.expectOne({ method: 'GET', url }).flush({ success: true, data: disconnected });
    expect(component.nextAction()).toBe('connect');

    component.update('POST');
    const { status, statusText, body } = problem(409, 'AUTH_409_WHATSAPP_WORKSPACE_NOT_READY');
    httpMock.expectOne({ method: 'POST', url }).flush(body, { status, statusText });

    expect(component.error()).toContain('todavía se está preparando');
    expect(component.session()?.status).toBe('disconnected');
    expect(component.nextAction()).toBe('connect');
    expect(component.busy()).toBe(false);

    // Polling continues: the workspace may become ready.
    vi.advanceTimersByTime(2500);
    httpMock.expectOne({ method: 'GET', url }).flush({ success: true, data: disconnected });
    expect(component.error()).toBe('');
    httpMock.verify();
  });

  it('stops polling when WhatsApp is disabled for the installation', () => {
    const { fixture, component, httpMock } = setup();
    vi.useFakeTimers();
    fixture.detectChanges();
    vi.advanceTimersByTime(0);
    const { status, statusText, body } = problem(503, 'AUTH_503_WHATSAPP_DISABLED');
    httpMock.expectOne({ method: 'GET', url }).flush(body, { status, statusText });

    expect(component.error()).toContain('no está habilitado');
    expect(component.session()).toBeNull();
    vi.advanceTimersByTime(10_000);
    httpMock.expectNone({ method: 'GET', url });
    httpMock.verify();
  });

  it('keeps retrying with a generic message when the connector is briefly unavailable', () => {
    const { fixture, component, httpMock } = setup();
    vi.useFakeTimers();
    fixture.detectChanges();
    vi.advanceTimersByTime(0);
    const { status, statusText, body } = problem(503, 'AUTH_503_WHATSAPP_UNAVAILABLE');
    httpMock.expectOne({ method: 'GET', url }).flush(body, { status, statusText });

    expect(component.error()).toBe('No pudimos consultar el conector. Reintenta en unos segundos.');
    vi.advanceTimersByTime(2500);
    httpMock.expectOne({ method: 'GET', url }).flush({ success: true, data: disconnected });
    expect(component.session()?.status).toBe('disconnected');
    httpMock.verify();
  });
});
