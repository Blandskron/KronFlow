import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, map } from 'rxjs';
import { OPERATIONAL_API_BASE_URL } from '@core/config/api.config';
import { ApiResponse } from '@shared/types/api.types';
import {
  InviteMemberResponse,
  Page,
  RecordedEvent,
  Tenant,
  TenantInvitation,
  TenantMembership,
  TenantUpdateRequest,
  WorkspaceInfo
} from '../domain/auth.model';

/** The company of the session: Operational takes it from there, never from the address. */
@Injectable({ providedIn: 'root' })
export class TenantService {
  private readonly http = inject(HttpClient);

  /** Every field of the company. The session only carries what the frame of the CRM shows. */
  getCompany(): Observable<Partial<Tenant>> {
    return this.send('GET', '');
  }

  updateCompany(request: TenantUpdateRequest): Observable<Partial<Tenant>> {
    return this.send('PATCH', '', request);
  }

  setLogo(file: File | null): Observable<Partial<Tenant>> {
    if (!file) {
      return this.send('DELETE', '/logo');
    }
    const form = new FormData();
    form.append('image', file);
    return this.send('PUT', '/logo', form);
  }

  getWorkspace(): Observable<WorkspaceInfo> {
    return this.send('GET', '/workspace');
  }

  /** The previous key stops working at once. */
  rotateIngestKey(): Observable<{ ingest_key: string }> {
    return this.send('POST', '/ingest-key', {});
  }

  listEvents(before?: number): Observable<Page<RecordedEvent>> {
    return this.send('GET', `/audit${before ? `?before=${before}` : ''}`);
  }

  listMembers(): Observable<TenantMembership[]> {
    return this.send('GET', '/members');
  }

  updateMember(membershipId: number, request: { role_codes?: string[]; status?: string }): Observable<TenantMembership> {
    return this.send('PATCH', `/members/${membershipId}`, request);
  }

  removeMember(membershipId: number): Observable<TenantMembership> {
    return this.send('DELETE', `/members/${membershipId}`);
  }

  listInvitations(): Observable<TenantInvitation[]> {
    return this.send('GET', '/invitations');
  }

  inviteMember(request: { email: string; role_code: string; expires_in_days?: number }): Observable<InviteMemberResponse> {
    return this.send('POST', '/invitations', request);
  }

  approveInvitation(invitationId: number): Observable<TenantInvitation> {
    return this.send('POST', `/invitations/${invitationId}/approve`, {});
  }

  revokeInvitation(invitationId: number): Observable<TenantInvitation> {
    return this.send('POST', `/invitations/${invitationId}/revoke`, {});
  }

  private send<T>(method: string, path: string, body?: object): Observable<T> {
    return this.http
      .request<ApiResponse<T>>(method, `${OPERATIONAL_API_BASE_URL}/company${path}`, { body })
      .pipe(map((response) => response.data));
  }
}
