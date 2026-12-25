import { environment } from '@env/environment';

/** The session backend, on this same origin. It is the only thing the CRM calls. */
export const BFF_BASE_URL = '/bff';
export const OPERATIONAL_API_BASE_URL = `${BFF_BASE_URL}/api/operational`;
export const AGENT_CORE_API_BASE_URL = `${BFF_BASE_URL}/api/agent`;

/** Host for providers, customers' sites and forms. Shown to people: the CRM never calls it. */
export const PUBLIC_API_URL = environment.publicApiUrl.replace(/\/$/, '');

/** True when `url` belongs to `base`. A plain prefix would also match `/bffx` or `//bff.example`. */
export function isWithin(url: string, base: string): boolean {
  return url === base || url.startsWith(`${base}/`) || url.startsWith(`${base}?`);
}
