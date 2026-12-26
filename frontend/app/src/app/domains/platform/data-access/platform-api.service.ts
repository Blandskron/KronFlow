import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, map } from 'rxjs';
import { BFF_BASE_URL } from '@core/config/api.config';
import { Page, RecordedEvent } from '@domains/auth/domain/auth.model';
import { ApiResponse } from '@shared/types/api.types';

export type CompanyStatus = 'active' | 'suspended' | 'pending_purge';
export type MessageStatus = 'new' | 'reviewed' | 'archived';

export interface PlatformCompany {
  id: number;
  name: string;
  slug: string;
  country: string;
  status: CompanyStatus;
  plan: string;
  created_at: string;
  purge_after: string | null;
  people: number;
  workspace: string;
}

export interface PublicMessage {
  id: string;
  name: string;
  email: string;
  company: string;
  phone: string;
  message: string;
  status: MessageStatus;
  created_at: string;
}

/** Operational decides who administers the installation, and with which second factor. */
@Injectable({ providedIn: 'root' })
export class PlatformApiService {
  private readonly http = inject(HttpClient);

  companies(search: string, before?: number): Observable<Page<PlatformCompany>> {
    return this.ask('companies', { search, before });
  }

  changePlan(tenant_id: number, plan: string): Observable<unknown> {
    return this.ask('plan', { tenant_id, plan });
  }

  changeStatus(tenant_id: number, status: CompanyStatus): Observable<unknown> {
    return this.ask('status', { tenant_id, status });
  }

  purge(tenant_id: number, slug: string): Observable<unknown> {
    return this.ask('purge', { tenant_id, slug });
  }

  messages(status: MessageStatus | '', before?: string): Observable<Page<PublicMessage>> {
    return this.ask('messages', { status: status || undefined, before });
  }

  reviewMessage(message_id: string, status: MessageStatus): Observable<unknown> {
    return this.ask('review-message', { message_id, status });
  }

  exportContact(email: string): Observable<{ count: number }> {
    return this.ask('export-contact', { email });
  }

  eraseContact(email: string): Observable<{ deleted: number }> {
    return this.ask('erase-contact', { email });
  }

  events(before?: number): Observable<Page<RecordedEvent>> {
    return this.ask('audit', { before });
  }

  private ask<T>(action: string, input: Record<string, string | number | undefined>): Observable<T> {
    return this.http.post<ApiResponse<T>>(`${BFF_BASE_URL}/platform/${action}`, { input }).pipe(map((response) => response.data));
  }
}
