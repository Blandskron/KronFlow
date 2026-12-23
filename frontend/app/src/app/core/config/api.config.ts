import { InjectionToken } from '@angular/core';
import { environment } from '@env/environment';

export const API_BASE_URL = environment.apiUrl.replace(/\/$/, '');
export const OPERATIONAL_API_BASE_URL = environment.operationalApiUrl.replace(/\/$/, '');
export const AGENT_CORE_API_BASE_URL = environment.agentCoreApiUrl.replace(/\/$/, '');

/** Host for providers, customers' sites and forms. Shown to people: the CRM never calls it. */
export const PUBLIC_API_URL = environment.publicApiUrl.replace(/\/$/, '');

/** `null` unless this build enables the KronIAM session. Only a path of this origin is accepted. */
export const BFF_BASE_URL = new InjectionToken<string | null>('BFF_BASE_URL', {
  providedIn: 'root',
  factory: () => (/^\/[a-z]+$/.test(environment.bffUrl) ? environment.bffUrl : null)
});

/** True when `url` belongs to `base`. A plain prefix would also match `http://api:80001` or `/api/v10`. */
export function isWithin(url: string, base: string): boolean {
  return url === base || url.startsWith(`${base}/`) || url.startsWith(`${base}?`);
}
