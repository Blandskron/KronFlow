import { DOCUMENT, DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject, signal, viewChild } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Observable, finalize } from 'rxjs';
import { downloadJson } from '@core/utils/download';
import { classifyHttpError, extractHttpErrorMessage } from '@core/utils/http-error';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { Page } from '@domains/auth/domain/auth.model';
import {
  CompanyStatus,
  MessageStatus,
  PlatformApiService,
  PlatformCompany,
  PublicMessage
} from '@domains/platform/data-access/platform-api.service';
import { RecordListComponent } from '@domains/settings/ui/record-list.component';
import { DialogComponent, PageHeaderComponent, StateViewComponent, TabItem, TabsComponent, ThemeToggleComponent, ViewState } from '@shared/ui';

/** For who administers the installation. Outside the frame of the CRM: they may belong to no company. */
@Component({
  selector: 'kronflow-platform-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DatePipe, RouterLink, DialogComponent, PageHeaderComponent, RecordListComponent, StateViewComponent, TabsComponent, ThemeToggleComponent],
  templateUrl: './platform-page.component.html',
  styles: `
    .top { display: flex; justify-content: space-between; align-items: center; padding: 12px clamp(16px, 4vw, 32px); border-bottom: 1px solid var(--kf-border); }
    .page { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; gap: 16px; max-width: 1080px; margin: 0 auto; padding: clamp(16px, 4vw, 32px); }
    .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    .row .field { width: auto; flex: 0 1 auto; }
    .row input.field { flex: 1 1 240px; }
    .list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; margin: 0; padding: 0; list-style: none; }
    .item { display: flex; flex-wrap: wrap; gap: 12px 24px; align-items: center; padding: 16px; }
    .item > div:first-child { flex: 1 1 280px; min-width: 0; overflow-wrap: anywhere; }
    .item > .field { width: auto; }
    .privacy { display: grid; gap: 12px; padding: 16px; }
    h2 { margin: 0; font-size: var(--kf-font-size-16); }
    p { margin: 4px 0 0; }
    .message { white-space: pre-wrap; }
    .error { color: var(--error-text); }
  `
})
export class PlatformPageComponent implements OnInit {
  private readonly api = inject(PlatformApiService);
  private readonly document = inject(DOCUMENT);
  private readonly dialog = viewChild.required(DialogComponent);
  readonly auth = inject(AuthService);

  readonly tabs: TabItem[] = [
    { id: 'companies', label: 'Empresas' },
    { id: 'messages', label: 'Mensajes del sitio' },
    { id: 'privacy', label: 'Datos de contacto' },
    { id: 'record', label: 'Registro' }
  ];
  readonly plans = ['free', 'starter', 'pro', 'enterprise'];
  readonly statusLabels: Record<CompanyStatus, string> = { active: 'Activa', suspended: 'Suspendida', pending_purge: 'Por eliminar' };
  readonly messageStates: MessageStatus[] = ['new', 'reviewed', 'archived'];
  readonly messageLabels: Record<MessageStatus, string> = { new: 'Nuevo', reviewed: 'Revisado', archived: 'Archivado' };

  readonly tab = signal('companies');
  readonly state = signal<ViewState>('loading');
  readonly more = signal(false);
  readonly busy = signal(false);
  readonly notice = signal('');
  readonly error = signal('');
  readonly companies = signal<PlatformCompany[]>([]);
  readonly messages = signal<PublicMessage[]>([]);
  readonly purging = signal<PlatformCompany | null>(null);
  readonly erasing = signal('');
  private search = '';
  private messageStatus: MessageStatus | '' = '';
  readonly loadEvents = (before?: number) => this.api.events(before);

  ngOnInit(): void {
    this.loadCompanies();
  }

  open(tab: string): void {
    this.tab.set(tab);
    this.notice.set('');
    this.error.set('');
    this.erasing.set('');
    if (tab === 'companies') {
      this.search = '';
      this.loadCompanies();
    } else if (tab === 'messages') {
      this.messageStatus = '';
      this.loadMessages();
    }
  }

  searchCompanies(search: string): void {
    this.search = search.trim();
    this.loadCompanies();
  }

  loadCompanies(next = false): void {
    this.fill(this.companies, next, (last) => this.api.companies(this.search, last?.id));
  }

  filterMessages(event: Event): void {
    this.messageStatus = (event.target as HTMLSelectElement).value as MessageStatus | '';
    this.loadMessages();
  }

  loadMessages(next = false): void {
    this.fill(this.messages, next, (last) => this.api.messages(this.messageStatus, last?.created_at));
  }

  changePlan(company: PlatformCompany, event: Event): void {
    const select = event.target as HTMLSelectElement;
    const { value } = select;
    // Until the server says yes, the page shows the plan that the company has.
    select.value = company.plan;
    this.run(this.api.changePlan(company.id, value), `${company.name} ahora tiene el plan ${value}.`, () => this.loadCompanies());
  }

  changeStatus(company: PlatformCompany, status: CompanyStatus): void {
    this.run(this.api.changeStatus(company.id, status), `${company.name}: ${this.statusLabels[status].toLowerCase()}.`, () => this.loadCompanies());
  }

  canPurge(company: PlatformCompany): boolean {
    return company.purge_after !== null && Date.parse(company.purge_after) <= Date.now();
  }

  askPurge(company: PlatformCompany): void {
    this.error.set('');
    this.purging.set(company);
    this.dialog().open();
  }

  purge(company: PlatformCompany, slug: string): void {
    this.run(this.api.purge(company.id, slug.trim()), `Se eliminaron los datos de ${company.name}.`, () => {
      this.dialog().close();
      this.loadCompanies();
    });
  }

  review(item: PublicMessage, event: Event): void {
    const select = event.target as HTMLSelectElement;
    const status = select.value as MessageStatus;
    select.value = item.status;
    this.run(this.api.reviewMessage(item.id, status), 'Mensaje actualizado.', () => this.loadMessages());
  }

  exportContact(email: string): void {
    this.erasing.set('');
    this.run(this.api.exportContact(email.trim()), '', (found) => {
      this.notice.set(found.count ? `Se descargaron ${found.count} mensajes.` : 'Esa persona no tiene mensajes.');
      if (found.count) {
        downloadJson(this.document, found, 'kronflow-datos-de-contacto.json');
      }
    });
  }

  /** The second press on the same address confirms. */
  eraseContact(email: string): void {
    const address = email.trim();
    if (!address || this.erasing() !== address) {
      this.erasing.set(address);
      return;
    }
    this.erasing.set('');
    this.run(this.api.eraseContact(address), '', (done) => this.notice.set(`Mensajes eliminados: ${done.deleted}.`));
  }

  private fill<T>(list: { (): T[]; set(value: T[]): void }, next: boolean, ask: (last?: T) => Observable<Page<T>>): void {
    const before = next ? list() : [];
    list.set(before);
    this.more.set(false);
    this.state.set('loading');
    ask(before.at(-1)).subscribe({
      next: (page) => {
        list.set([...before, ...page.items]);
        this.more.set(page.more);
        this.state.set(list().length ? 'ready' : 'empty');
      },
      error: (error) => {
        const kind = classifyHttpError(error);
        this.state.set(kind === 'offline' || kind === 'forbidden' ? kind : 'error');
      }
    });
  }

  private run<T>(request: Observable<T>, notice: string, done: (value: T) => void): void {
    this.busy.set(true);
    this.notice.set('');
    this.error.set('');
    request.pipe(finalize(() => this.busy.set(false))).subscribe({
      next: (value) => {
        this.notice.set(notice);
        done(value);
      },
      error: (error) => this.error.set(extractHttpErrorMessage(error, 'No pudimos completar la acción.'))
    });
  }
}
