import { HttpClient, HttpHeaders } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { map, Observable, switchMap, tap } from 'rxjs';
import { environment } from '@env/environment';

export interface ContactPayload {
  name: string;
  email: string;
  company: string;
  phone: string;
  message: string;
  accept_terms: boolean;
}

interface ApiEnvelope<T> {
  success: boolean;
  data: T;
}

interface CsrfResponse {
  csrfToken: string;
}

interface ContactResponse {
  id: number;
  created_at: string;
}

@Injectable({ providedIn: 'root' })
export class ContactService {
  private readonly http = inject(HttpClient);
  private readonly baseUrl = environment.contactApiBaseUrl.replace(/\/$/, '');

  private pending?: ContactPayload & { submission_id: string };

  send(payload: ContactPayload): Observable<ContactResponse> {
    const previous = this.pending;
    const unchanged = previous && (Object.keys(payload) as (keyof ContactPayload)[])
      .every((field) => previous[field] === payload[field]);
    const submission = unchanged ? previous : {
      ...payload,
      submission_id: Array.from(crypto.getRandomValues(new Uint8Array(16)),
        (byte) => byte.toString(16).padStart(2, '0')).join('')
    };
    this.pending = submission;
    return this.csrfToken().pipe(
      switchMap((csrfToken) =>
        this.http
          .post<ApiEnvelope<ContactResponse>>(`${this.baseUrl}/api/v1/contact/messages/`, submission, {
            headers: new HttpHeaders({ 'X-CSRFToken': csrfToken }),
            withCredentials: true
          })
          .pipe(map((response) => response.data))
      ),
      tap(() => {
        if (this.pending === submission) this.pending = undefined;
      })
    );
  }

  private csrfToken(): Observable<string> {
    return this.http
      .get<ApiEnvelope<CsrfResponse>>(`${this.baseUrl}/api/v1/contact/csrf/`, { withCredentials: true })
      .pipe(map((response) => response.data.csrfToken));
  }
}
