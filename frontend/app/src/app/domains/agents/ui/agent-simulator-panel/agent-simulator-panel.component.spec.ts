import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { AGENT_CORE_API_BASE_URL } from '@core/config/api.config';
import { AgentSimulatorPanelComponent } from './agent-simulator-panel.component';

describe('AgentSimulatorPanelComponent', () => {
  const simulateUrl = `${AGENT_CORE_API_BASE_URL}/agent/simulate`;
  const rulesUrl = `${AGENT_CORE_API_BASE_URL}/agent/rules`;

  beforeAll(() => {
    // jsdom has no modal dialogs; the panel only needs open/close to be callable.
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
      this.open = true;
    };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
      this.open = false;
    };
  });

  function setup() {
    TestBed.configureTestingModule({
      imports: [AgentSimulatorPanelComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()]
    });
    const fixture = TestBed.createComponent(AgentSimulatorPanelComponent);
    fixture.detectChanges();
    return { fixture, component: fixture.componentInstance, httpMock: TestBed.inject(HttpTestingController) };
  }

  function ask(component: AgentSimulatorPanelComponent, text: string): void {
    component.simForm.setValue({ prompt: text });
    component.sendSimMessage();
  }

  function reply(content: string) {
    return {
      success: true,
      data: {
        tenant_id: '1',
        conversation_id: 'x',
        reply: { type: 'text', content },
        actions: [{ type: 'none', payload: {} }],
        requires_human: false,
        confidence: 0.8,
        sources: [],
        next_step: 'continue_conversation'
      }
    };
  }

  it('keeps one private simulated conversation per panel', () => {
    const { component, httpMock } = setup();
    ask(component, 'Hola');
    const first = httpMock.expectOne(simulateUrl);
    first.flush(reply('¡Hola!'));
    ask(component, '¿Horario?');
    const second = httpMock.expectOne(simulateUrl);
    second.flush(reply('De 9 a 18.'));

    const conversationId = first.request.body.conversation_id as string;
    expect(conversationId).toMatch(/^sim-[0-9a-f-]{36}$/);
    expect(second.request.body.conversation_id).toBe(conversationId);
    expect(conversationId).not.toBe('sim-session-1');
    httpMock.verify();
  });

  it('shows a failed simulation as a notice, not as an agent reply', () => {
    const { fixture, component, httpMock } = setup();
    ask(component, '¿Precio?');
    httpMock.expectOne(simulateUrl).flush({ detail: 'Operational context request failed' }, { status: 502, statusText: 'Bad Gateway' });
    fixture.detectChanges();

    const failure = component.simMessages().at(-1)!;
    expect(failure.isError).toBe(true);
    expect(failure.text).toContain('no está disponible');
    expect(failure.text).not.toContain('8002');
    component.selectMessage(failure);
    expect(component.selectedMessage()).toBeNull();
    const alert = (fixture.nativeElement as HTMLElement).querySelector('.chat-bubble.error[role="alert"]');
    expect(alert?.textContent).toContain('no está disponible');
    expect((fixture.nativeElement as HTMLElement).textContent).not.toContain('Confianza: 0%');
  });

  it('titles a correction after the question that produced the selected reply and stays within limits', () => {
    const { component, httpMock } = setup();
    const longQuestion = 'a'.repeat(300);
    ask(component, longQuestion);
    httpMock.expectOne(simulateUrl).flush(reply('Respuesta larga'));
    ask(component, 'Segunda pregunta');
    httpMock.expectOne(simulateUrl).flush(reply('Respuesta corta'));

    component.selectMessage(component.simMessages()[1]);
    component.openCorrectionModal();
    const name = component.ruleForm.controls.name.value;
    expect(name.startsWith('Corrección para: "aaa')).toBe(true);
    expect(name.length).toBeLessThanOrEqual(160);
    expect(component.ruleForm.controls.name.valid).toBe(true);

    component.ruleForm.controls.content.setValue('Responde con el horario oficial.');
    component.saveCorrection();
    component.saveCorrection();
    const create = httpMock.expectOne(rulesUrl);
    expect(create.request.body).toMatchObject({ rule_type: 'correction', is_active: true });
    create.flush({ success: true, data: { id: 1 } });
    expect(component.ruleSaved()).toContain('Regla guardada');
    httpMock.verify();
  });
});
