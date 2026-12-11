import { DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  afterNextRender,
  inject,
  input,
  output,
  signal,
  viewChild
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { LucideInfo, LucideMessageSquare, LucideSend } from '@lucide/angular';
import { AgentCoreService, agentErrorMessage } from '@domains/agents/data-access';
import { AgentActionItem, AgentSource } from '@domains/agents/domain';
import { BadgeComponent, DialogComponent, EmptyStateComponent } from '@shared/ui';

export interface SimulatorMessage {
  id: string;
  sender: 'user' | 'bot';
  text: string;
  confidence?: number;
  requiresHuman?: boolean;
  sources?: AgentSource[];
  actions?: AgentActionItem[];
  /** A failed simulation: shown as a notice, never as an agent reply with 0% confidence. */
  isError?: boolean;
}

/** Keeps the correction title inside the rule name limit (160). */
const MAX_PROMPT_IN_RULE_NAME = 120;

@Component({
  selector: 'kronflow-agent-simulator-panel',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    DecimalPipe,
    ReactiveFormsModule,
    LucideInfo,
    LucideMessageSquare,
    LucideSend,
    BadgeComponent,
    DialogComponent,
    EmptyStateComponent
  ],
  templateUrl: './agent-simulator-panel.component.html',
  styleUrl: './agent-simulator-panel.component.css'
})
export class AgentSimulatorPanelComponent {
  private readonly agentService = inject(AgentCoreService);
  private readonly fb = inject(FormBuilder);
  private readonly destroyRef = inject(DestroyRef);
  private readonly injector = inject(Injector);

  readonly hasDraftDocuments = input(false);
  readonly publishDrafts = output<void>();
  readonly errorOccurred = output<string>();

  private readonly correctionDialog = viewChild.required<DialogComponent>('correctionDialog');
  private readonly chatScroller = viewChild<ElementRef<HTMLElement>>('chatScroller');

  readonly simMessages = signal<SimulatorMessage[]>([]);
  readonly simLoading = signal(false);
  readonly selectedMessage = signal<SimulatorMessage | null>(null);
  readonly ruleSaving = signal(false);
  readonly ruleError = signal('');
  readonly ruleSaved = signal('');

  /** One simulated conversation per panel, so traces never mix with other users' simulations. */
  private readonly conversationId = `sim-${crypto.randomUUID()}`;

  readonly simForm = this.fb.nonNullable.group({
    prompt: ['', [Validators.required, Validators.maxLength(2000)]]
  });

  readonly ruleForm = this.fb.nonNullable.group({
    name: ['', [Validators.required, Validators.maxLength(160)]],
    content: ['', [Validators.required, Validators.maxLength(2000)]]
  });

  sendSimMessage(): void {
    if (this.simForm.invalid || this.simLoading()) return;
    const text = this.simForm.controls.prompt.value.trim();
    if (!text) return;

    this.simMessages.update((list) => [...list, { id: crypto.randomUUID(), sender: 'user', text }]);
    this.simForm.reset({ prompt: '' });
    this.simLoading.set(true);
    this.scrollToLatest();

    this.agentService
      .simulate({
        channel: 'webchat',
        conversation_id: this.conversationId,
        customer: { external_id: 'sim-user' },
        message: { type: 'text', content: text, attachments: [] },
        metadata: { raw_payload: {} }
      })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (res) => {
          const botMsg: SimulatorMessage = {
            id: crypto.randomUUID(),
            sender: 'bot',
            text: res.reply.content,
            confidence: res.confidence,
            requiresHuman: res.requires_human,
            sources: res.sources,
            actions: res.actions
          };
          this.simMessages.update((list) => [...list, botMsg]);
          this.selectedMessage.set(botMsg);
          this.simLoading.set(false);
          this.scrollToLatest();
        },
        error: (error: unknown) => {
          this.simMessages.update((list) => [
            ...list,
            {
              id: crypto.randomUUID(),
              sender: 'bot',
              isError: true,
              text: agentErrorMessage(error, 'No pudimos simular la respuesta. Intenta nuevamente.', {
                422: 'La pregunta no es válida para el simulador. Revisa el texto e intenta nuevamente.'
              })
            }
          ]);
          this.simLoading.set(false);
          this.scrollToLatest();
        }
      });
  }

  /** Keeps the newest turn in view; the chat has a fixed height and scrolls on its own. */
  private scrollToLatest(): void {
    afterNextRender(
      () => {
        const scroller = this.chatScroller()?.nativeElement;
        if (scroller) {
          scroller.scrollTop = scroller.scrollHeight;
        }
      },
      { injector: this.injector }
    );
  }

  selectMessage(msg: SimulatorMessage): void {
    if (msg.sender === 'bot' && !msg.isError) {
      this.selectedMessage.set(msg);
    }
  }

  openCorrectionModal(): void {
    const selected = this.selectedMessage();
    if (!selected) return;
    const msgs = this.simMessages();
    const index = msgs.findIndex((msg) => msg.id === selected.id);
    const prompt = msgs.slice(0, Math.max(index, 0)).reverse().find((msg) => msg.sender === 'user')?.text || 'pregunta';
    const shortPrompt = prompt.length > MAX_PROMPT_IN_RULE_NAME ? `${prompt.slice(0, MAX_PROMPT_IN_RULE_NAME - 1)}…` : prompt;
    this.ruleForm.setValue({
      name: `Corrección para: "${shortPrompt}"`,
      content: ''
    });
    this.ruleError.set('');
    this.correctionDialog().open();
  }

  saveCorrection(): void {
    if (this.ruleForm.invalid || this.ruleSaving()) return;
    const { name, content } = this.ruleForm.getRawValue();
    this.ruleSaving.set(true);
    this.ruleError.set('');
    this.agentService
      .createRule({
        name: name.trim(),
        rule_type: 'correction',
        content: content.trim(),
        priority: 10,
        is_active: true
      })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => {
          this.ruleSaving.set(false);
          this.ruleForm.reset({ name: '', content: '' });
          this.correctionDialog().close();
          this.ruleSaved.set('Regla guardada. Se aplicará en las próximas respuestas generadas con IA.');
        },
        error: (error: unknown) => {
          this.ruleSaving.set(false);
          const message = agentErrorMessage(error, 'No pudimos guardar la regla. Intenta nuevamente.', {
            422: 'Revisa la regla: el nombre admite hasta 160 caracteres y el contenido hasta 2000.'
          });
          this.ruleError.set(message);
          this.errorOccurred.emit(message);
        }
      });
  }
}
