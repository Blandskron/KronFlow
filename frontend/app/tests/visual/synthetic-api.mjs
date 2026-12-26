// Synthetic API for KronFlow visual QA: screenshots, visual regression and axe runs.
// Every name, address and number below is fictitious (example.test, +56 9 0000 xxxx).
// Scenarios: 'data' (populated), 'empty' (no records), 'error' (503) and 'forbidden' (403).

const now = new Date('2026-12-10T15:30:00Z');
const iso = (minutesAgo) => new Date(now.getTime() - minutesAgo * 60_000).toISOString();

const people = [
  ['Valentina Soto', 'hot', 'en_proceso', 'whatsapp'],
  ['Martín Fuentes', 'warm', 'contactado', 'webchat'],
  ['Isidora Reyes', 'hot', 'nuevo', 'whatsapp'],
  ['Tomás Araya', 'cold', 'ganado', 'whatsapp'],
  ['Florencia Díaz', 'warm', 'nuevo', 'email'],
  ['Benjamín Muñoz', 'cold', 'perdido', 'whatsapp'],
  ['Antonia Vargas', 'warm', 'en_proceso', 'whatsapp'],
  ['Joaquín Herrera', 'hot', 'contactado', 'webchat']
];

const slug = (name) => name.toLowerCase().normalize('NFD').replace(/[^a-z ]/g, '').replace(/ /g, '.');

export const contacts = people.map(([name], i) => ({
  id: i + 1,
  full_name: name,
  email: `${slug(name)}@example.test`,
  phone: `+56 9 0000 ${String(1000 + i * 37).padStart(4, '0')}`,
  source: i % 3 === 0 ? 'web' : 'whatsapp',
  created_at: iso(60 * 24 * (i + 2))
}));

export const leads = people.map(([name, temperature, stage, channel], i) => ({
  id: i + 1,
  contact_id: i + 1,
  full_name: name,
  phone: contacts[i].phone,
  email: contacts[i].email,
  source: channel,
  direction: 'inbound',
  temperature,
  lifecycle_status: stage,
  assigned_to_user_id: i % 2 ? 1 : null,
  score: [86, 64, 91, 42, 58, 23, 70, 88][i],
  tags: i % 2 ? ['demo'] : ['plan-pyme'],
  metadata: {},
  created_at: iso(60 * 24 * (i + 1)),
  updated_at: iso(30 * (i + 1))
}));

const lastMessages = [
  '¿Tienen disponibilidad para una demo el jueves?',
  'Gracias, reviso la propuesta con mi equipo.',
  'Necesito hablar con una persona, por favor.',
  'Perfecto, quedamos así.',
  '¿El plan incluye integración con mi web?',
  'Por ahora no nos interesa.',
  '¿Cuánto demora la implementación?',
  'Te envío los datos de facturación.'
];

export const conversations = people.slice(0, 7).map(([name, temperature, , channel], i) => ({
  id: i + 1,
  lead_id: i + 1,
  lead_name: name,
  lead_phone: contacts[i].phone,
  channel: channel === 'email' ? 'whatsapp' : channel,
  external_thread_id: `thread-${i + 1}`,
  status: i === 3 ? 'resolved' : 'open',
  requires_human: i === 2,
  last_message_at: iso(4 + i * 23),
  last_message: lastMessages[i],
  temperature,
  created_at: iso(60 * 24),
  updated_at: iso(4 + i * 23),
  no_leidos: [2, 0, 1, 0, 0, 0, 3][i]
}));

const messages = [
  ['lead', 'Hola, vi su página. ¿KronFlow sirve para atender WhatsApp con varias personas del equipo?'],
  ['agent', 'Hola Valentina. Sí: la bandeja es compartida y cada conversación puede pasar del agente IA a una persona del equipo cuando lo necesites.'],
  ['lead', '¿Y el agente responde con información de mi negocio?'],
  ['agent', 'Responde con el contexto que cargues (catálogo, políticas, preguntas frecuentes) y muestra las fuentes que usó. Las acciones sensibles quedan como propuestas para revisión humana.'],
  ['lead', '¿Tienen disponibilidad para una demo el jueves?']
].map(([sender, body], i) => ({
  id: 100 + i,
  conversation_id: 1,
  external_message_id: `msg-${i}`,
  sender_type: sender,
  body,
  raw_payload: {},
  sent_at: iso(40 - i * 9),
  created_at: iso(40 - i * 9),
  delivery_status: sender === 'agent' ? 'read' : 'received'
}));

const stages = [
  { id: 1, slug: 'nuevo', name: 'Nuevo', position: 1, stage_kind: 'open', is_active: true },
  { id: 2, slug: 'calificado', name: 'Calificado', position: 2, stage_kind: 'open', is_active: true },
  { id: 3, slug: 'propuesta', name: 'Propuesta', position: 3, stage_kind: 'open', is_active: true },
  { id: 4, slug: 'ganado', name: 'Ganado', position: 4, stage_kind: 'won', is_active: true },
  { id: 5, slug: 'perdido', name: 'Perdido', position: 5, stage_kind: 'lost', is_active: true }
];

const opportunities = [
  [1, 3, 'Plan anual · 3 líneas WhatsApp', '1450000'],
  [3, 2, 'Implementación webchat', '480000'],
  [7, 2, 'Migración de CRM', '920000'],
  [8, 1, 'Piloto agente de ventas', '300000'],
  [4, 4, 'Plan pyme · 1 línea', '390000'],
  [2, 3, 'Integración e-commerce', '640000']
].map(([contact, stageId, title, amount], i) => {
  const stage = stages.find((s) => s.id === stageId);
  return {
    id: i + 1, contact_id: contact, lead_id: contact, conversation_id: null,
    stage_id: stage.id, stage_slug: stage.slug, stage_name: stage.name, stage_kind: stage.stage_kind,
    title, owner_user_id: '1', amount, currency: 'CLP',
    outcome: stage.stage_kind === 'open' ? 'open' : stage.stage_kind,
    close_reason: null, version: 1, closed_at: null, created_at: iso(60 * 24 * (i + 3)), updated_at: iso(60 * (i + 1))
  };
});

const proposals = [
  ['crm.lead.update_stage', 'lead', 1, { lifecycle_status: 'en_proceso' }, 'El cliente pidió una demo para el jueves.'],
  ['crm.contact.rename', 'contact', 5, { full_name: 'Florencia Díaz Rojas' }, 'El contacto indicó su segundo apellido.'],
  ['crm.opportunity.add_note', 'opportunity', 2, { note: 'Solicita integración con su web.' }, 'Resumen de la última conversación.'],
  ['crm.conversation.request_handoff', 'conversation', 3, { reason: 'Solicita hablar con una persona.' }, 'Intención explícita de atención humana.']
].map(([action_type, resource_type, resource_id, args, rationale], i) => ({
  id: i + 1, action_type, resource_type, resource_id, arguments: args,
  status: i < 3 ? 'pending' : 'executed', proposal_version: 1, proposed_by: 'agent:ventas',
  rationale, expires_at: iso(-60 * 24), reviewed_by: i < 3 ? null : 'operador@example.test',
  executed_by: i < 3 ? null : 'operador@example.test', created_at: iso(20 * (i + 1))
}));

const documents = [
  ['Catálogo de planes 2026', 'catalogo-planes.md', 'active', 1],
  ['Políticas de despacho y devoluciones', 'politicas.md', 'active', 2],
  ['Preguntas frecuentes', 'faq.md', 'active', 3],
  ['Guion de bienvenida', 'bienvenida.md', 'draft', 4]
].map(([title, filename, status, priority], i) => ({
  id: i + 1, tenant_id: '1', title, filename, content_type: 'text/markdown', status, priority, version: 1,
  source_type: 'upload', created_at: iso(60 * 24 * (6 - i)), updated_at: iso(60 * (i + 2)), error_message: null
}));

const agents = [
  { id: 1, name: 'Agente de ventas', role: 'sales', status: 'active', tone: 'cercano', language: 'es',
    instructions: 'Califica la necesidad, responde con el catálogo y deriva a una persona cuando lo pidan.',
    allowed_tools: ['crm.lead.update_stage'], allowed_document_ids: [1, 2, 3], limits: {}, prompt_config: {},
    is_default: true, version: 3, active_revision_id: 3, active_revision_number: 3, created_at: iso(60 * 24 * 20), updated_at: iso(60 * 5) },
  { id: 2, name: 'Agente de soporte', role: 'support', status: 'draft', tone: 'formal', language: 'es',
    instructions: 'Resuelve dudas de despacho y devoluciones usando las políticas vigentes.',
    allowed_tools: [], allowed_document_ids: [2, 3], limits: {}, prompt_config: {},
    is_default: false, version: 1, active_revision_id: null, active_revision_number: null, created_at: iso(60 * 24 * 4), updated_at: iso(60 * 26) }
];

const campaigns = [
  { id: 1, name: 'Reactivación clientes Q4', channel: 'whatsapp', purpose: 'marketing', status: 'draft', version: 1, recipient_counts: { pending: 0 } },
  { id: 2, name: 'Recordatorio de renovación', channel: 'email', purpose: 'transactional', status: 'approved', version: 2, recipient_counts: { accepted: 42, delivered: 40, suppressed: 3 } }
];

const connections = [
  { id: 1, channel: 'email', provider: 'resend', sender_address: 'ventas@example.test', display_name: 'Ventas', status: 'active', verified: true, sandbox_only: true, credential_version: 1 }
];

const session = {
  csrf_token: 'synthetic', expires_at: 4102444800, administrator: true, onboarding_required: false,
  second_factor_required: false, second_factor_url: 'https://id.example.test/account/second-factor/', account_url: 'https://id.example.test/account/',
  user: { id: 1, email: 'operador@example.test', is_active: true, profile: { display_name: 'Camila', email_verified: true, mfa_enabled: true, avatar_url: '' } },
  tenant: { id: 1, slug: 'comercial-andes', name: 'Comercial Andes', status: 'active', plan: 'pro', subscription_status: 'active', country: 'CL', privacy_jurisdiction: 'CL', logo_url: '' },
  tenants: [{ id: 1, name: 'Comercial Andes' }, { id: 2, name: 'Comercial Pacífico' }],
  roles: ['TENANT_OWNER'],
  permissions: ['users.read', 'users.manage', 'crm.manage', 'tenants.manage', 'members.manage', 'whatsapp.connect', 'agents.manage', 'campaigns.manage', 'audit.read', 'privacy.manage'],
  subscription: { plan: 'pro', status: 'active', entitlements: [], current_period_end: null, requires_paid_plan: false }
};
const members = [
  { id: 1, tenant: 1, user: 1, user_email: 'operador@example.test', email_verified: true, display_name: 'Camila', role_codes: ['TENANT_OWNER'], status: 'active', joined_at: iso(60 * 24 * 30), revoked_at: null },
  { id: 2, tenant: 1, user: 2, user_email: 'ventas@example.test', email_verified: false, display_name: 'Diego', role_codes: ['VENDEDOR'], status: 'active', joined_at: iso(60 * 24 * 9), revoked_at: null }
];
const record = [
  { id: 41, event: 'team.member.changed', company_id: 1, created_at: iso(90), actor: 'Camila', details: {} },
  { id: 40, event: 'company.created', company_id: 1, created_at: iso(60 * 24 * 30), actor: 'Camila', details: {} }
];
/** What the administration of the installation answers, by action. */
const platform = {
  companies: [
    { id: 1, name: 'Comercial Andes', slug: 'comercial-andes', country: 'CL', status: 'active', plan: 'pro', created_at: iso(60 * 24 * 30), purge_after: null, people: 2, workspace: 'active' },
    { id: 2, name: 'Comercial Pacífico', slug: 'comercial-pacifico', country: 'CL', status: 'pending_purge', plan: 'free', created_at: iso(60 * 24 * 60), purge_after: iso(-60 * 24 * 12), people: 1, workspace: 'suspended' }
  ],
  messages: [{ id: 'm-1', name: 'Antonia Vargas', email: 'antonia.vargas@example.test', company: 'Taller Sur', phone: '', message: 'Quiero saber cómo conectar WhatsApp.', status: 'new', created_at: iso(200) }],
  audit: record
};

const days = Array.from({ length: 14 }, (_, i) => {
  const day = new Date(now.getTime() - (13 - i) * 86_400_000).toISOString().slice(0, 10);
  const wave = [3, 5, 4, 7, 6, 2, 1, 6, 8, 7, 9, 5, 3, 8][i];
  return { day, contacts_created: Math.round(wave / 2), leads_created: Math.round(wave / 3), inbound_messages: wave * 9, outbound_messages: wave * 7 };
});
const sum = (key) => days.reduce((total, d) => total + d[key], 0);

const page = (items) => ({ items, total: items.length, limit: 50, offset: 0 });

/** Returns the JSON `data` for a GET in the populated scenario, or undefined for unknown routes. */
function populated(path, url) {
  const p = path.replace(/\/+$/, '');
  const routes = [
    [/\/company\/whatsapp$/, () => ({ status: 'connected', diagnostics: { status_changed_at: iso(60 * 30), last_connected_at: iso(60 * 30), retry_attempts: 0, retry_limit: 5, retry_exhausted: false, next_action: 'none', recent_transitions: [] } })],
    [/\/company\/members$/, () => members],
    [/\/company\/invitations$/, () => []],
    [/\/company\/workspace$/, () => ({ tenant_code: 'comercial-andes-1', status: 'active', plan: 'pro', provisioned_at: iso(60 * 24 * 30) })],
    [/\/company\/audit$/, () => ({ items: record, more: false })],
    [/\/company$/, () => session.tenant],
    [/\/operational\/me$/, () => ({ display_name: 'Camila', email: 'operador@example.test', email_verified: true, avatar_url: '', phone: '+56 9 0000 1000', timezone: 'America/Santiago', locale: 'es-CL' })],
    [/\/analytics\/summary$/, () => ({ total_leads: 128, cold_leads: 41, warm_leads: 52, hot_leads: 35, open_conversations: 23, requires_human: 4, messages_today: 87, messages_last_7_days: 612 })],
    [/\/analytics\/kpis$/, () => ({ as_of: iso(1), pipeline: { open_opportunities: 18, won_opportunities: 9, lost_opportunities: 4, won_amount_by_currency: { CLP: '6420000' }, win_rate: 0.69 }, campaigns: { total_campaigns: 2, recipients_accepted: 42, recipients_delivered: 40, recipients_suppressed: 3, delivery_rate: 0.95 }, events: { total_domain_events: 3184, last_event_id: 3184 }, governance: { open_privacy_cases: 1, pending_ai_proposals: 3, executed_ai_proposals: 27 } })],
    [/\/analytics\/activity$/, () => ({ start_date: days[0].day, end_date: days.at(-1).day, time_zone: url.searchParams.get('time_zone') || 'America/Santiago', as_of: iso(1), partial_day: days.at(-1).day, totals: { contacts_created: sum('contacts_created'), leads_created: sum('leads_created'), inbound_messages: sum('inbound_messages'), outbound_messages: sum('outbound_messages') }, days })],
    [/\/contacts\/sources$/, () => ['web', 'whatsapp']],
    [/\/contacts\/(\d+)\/whatsapp-consent$/, () => ({ channel: 'whatsapp', state: 'granted', decision_at: iso(60 * 24 * 3), authorized_from: iso(60 * 24 * 3), policy_version: '2026-01', items: [], next_before_id: null })],
    [/\/contacts\/(\d+)$/, (m) => contacts.find((c) => c.id === Number(m[1])) ?? contacts[0]],
    [/\/contacts$/, () => page(contacts)],
    [/\/leads\/(\d+)\/activity$/, () => [{ id: 1, kind: 'created', created_at: iso(60 * 24), previous: null, value: 'nuevo' }, { id: 2, kind: 'stage', created_at: iso(60 * 3), previous: 'nuevo', value: 'en_proceso' }]],
    [/\/leads\/(\d+)$/, (m) => leads.find((l) => l.id === Number(m[1])) ?? leads[0]],
    [/\/leads$/, () => page(leads)],
    [/\/conversations\/handoff-history$/, () => ({ items: [], next_before_id: null })],
    [/\/conversations\/(\d+)\/messages$/, () => ({ ...page([...messages].reverse()), pending_replies: [] })],
    [/\/conversations\/(\d+)\/control$/, (m) => ({ conversation_id: Number(m[1]), mode: 'ai_active', owner_user_id: null, ai_enabled: true, tenant_ai_enabled: true, control_version: 1, handoff_reason: null, resolution_reason: null, updated_by: null, updated_at: iso(10) })],
    [/\/conversations\/(\d+)\/agent-handoffs$/, () => page([])],
    [/\/conversations\/(\d+)$/, (m) => conversations.find((c) => c.id === Number(m[1])) ?? conversations[0]],
    [/\/conversations$/, () => ({ ...page(url.searchParams.get('requires_human') === 'true' ? conversations.filter((c) => c.requires_human) : conversations), next_cursor: null })],
    [/\/opportunities\/stages$/, () => ({ items: stages })],
    [/\/opportunities$/, () => page(opportunities)],
    [/\/ai-proposals$/, () => {
      const status = url.searchParams.get('status');
      return page(status ? proposals.filter((p) => p.status === status) : proposals);
    }],
    [/\/agents$/, () => agents],
    [/\/agents\/(\d+)\/revisions$/, () => []],
    [/\/agent\/rules$/, () => []],
    [/\/context\/status$/, () => ({ progress_percent: 75, agent_status: 'trained', last_updated_at: iso(60 * 2), active_documents_count: 3, documents, document_actions: { delete: true, patch: true, replace: true, retry_processing: true } })],
    [/\/context\/documents$/, () => documents],
    [/\/context\/templates$/, () => []],
    [/\/campaigns$/, () => campaigns],
    [/\/templates$/, () => []],
    [/\/channels\/connections$/, () => connections],
    [/\/workflows\/templates$/, () => []],
    // Endpoints whose real contract is a bare array (see data-access services)
    [/\/(workflows|tools|tool-invocations|webchat\/widgets|integrations\/webhook-routes|integrations\/mappings|mcp-clients|commerce\/orders|voice\/calls|agent\/rules|context\/templates|members\/|invitations\/|handoffs)$/, () => []],
    [/\/operational\/audit-events$/, () => ({ items: [{ event_id: 'evt-3184', event_type: 'lead.stage_changed', occurred_at: iso(12), correlation_id: 'c0ffee00-0000-4000-8000-000000000001', data: { lead_id: 1, previous_stage: 'nuevo', stage: 'en_proceso' } }, { event_id: 'evt-3183', event_type: 'conversation.human_takeover', occurred_at: iso(30), correlation_id: 'c0ffee00-0000-4000-8000-000000000002', data: { conversation_id: 3 } }], next_before_id: null })],
    [/\/operational\/privacy-cases$/, () => page([])]
  ];
  for (const [pattern, build] of routes) {
    const match = p.match(pattern);
    if (match) return build(match);
  }
  return undefined;
}

function emptyFor(path) {
  const p = path.replace(/\/+$/, '');
  if (/\/company\/whatsapp$/.test(p)) return { status: 'disconnected', diagnostics: { status_changed_at: iso(5), retry_attempts: 0, retry_limit: 5, retry_exhausted: false, next_action: 'connect' } };
  if (/\/company\/audit$/.test(p)) return { items: [], more: false };
  if (/\/analytics\/summary$/.test(p)) return { total_leads: 0, cold_leads: 0, warm_leads: 0, hot_leads: 0, open_conversations: 0, requires_human: 0, messages_today: 0, messages_last_7_days: 0 };
  if (/\/context\/status$/.test(p)) return { progress_percent: 0, agent_status: 'not_configured', last_updated_at: null, active_documents_count: 0, documents: [] };
  if (/\/opportunities\/stages$/.test(p)) return { items: stages };
  if (/\/conversations\/handoff-history$/.test(p) || /\/audit-events$/.test(p)) return { items: [], next_before_id: null };
  if (/\/(agents|campaigns|templates|channels\/connections|context\/documents|context\/templates|agent\/rules|company\/members|company\/invitations|contacts\/sources)$/.test(p)) return [];
  const populatedValue = populated(path, new URL('http://x' + path));
  if (populatedValue && typeof populatedValue === 'object' && 'items' in populatedValue) return { ...populatedValue, items: [], total: 0 };
  return populatedValue === undefined ? undefined : populatedValue;
}

/**
 * Installs the synthetic API on a Playwright page.
 * @param {import('playwright').Page} target
 * @param {{ scenario?: 'data'|'empty'|'error'|'forbidden', signedIn?: boolean }} options
 */
export async function installSyntheticApi(target, { scenario = 'data', signedIn = true } = {}) {
  await target.route((url) => url.pathname.startsWith('/bff/'), async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === '/bff/session/watch') return undefined; // The server keeps it open.
    if (url.pathname === '/bff/session') {
      return signedIn ? route.fulfill({ json: { success: true, data: session } }) : route.fulfill({ status: 204 });
    }
    const list = url.pathname.startsWith('/bff/platform/') ? platform[url.pathname.split('/').pop()] : undefined;
    if ((list || request.method() === 'GET') && (scenario === 'error' || scenario === 'forbidden')) {
      const status = scenario === 'error' ? 503 : 403;
      return route.fulfill({ status, json: { success: false, code: status === 403 ? 'FORBIDDEN' : 'SERVICE_UNAVAILABLE', message: 'synthetic' } });
    }
    if (list) return route.fulfill({ json: { success: true, data: { items: scenario === 'empty' ? [] : list, more: false } } });
    if (request.method() !== 'GET') {
      return route.fulfill({ json: { success: true, data: {} } });
    }
    const data = scenario === 'empty' ? emptyFor(url.pathname) : populated(url.pathname, url);
    if (data === undefined) return route.fulfill({ json: { success: true, data: page([]) } });
    return route.fulfill({ json: { success: true, data } });
  });
}

/** Routes covered by the visual QA sweep (path, short id). */
export const appRoutes = [
  ['/login', 'login'],
  ['/app/home', 'home'],
  ['/app/conversations', 'conversations'],
  ['/app/contacts', 'contacts'],
  ['/app/contacts/1', 'contact-detail'],
  ['/app/contacts/new', 'contact-new'],
  ['/app/leads', 'leads'],
  ['/app/leads/1', 'lead-detail'],
  ['/app/opportunities', 'opportunities'],
  ['/app/workflows', 'workflows'],
  ['/app/ai-proposals', 'ai-proposals'],
  ['/app/campaigns', 'campaigns'],
  ['/app/whatsapp', 'whatsapp'],
  ['/app/business-context', 'business-context'],
  ['/app/agents', 'agents'],
  ['/app/tools', 'tools'],
  ['/app/analytics', 'analytics'],
  ['/app/notifications', 'notifications'],
  ['/app/settings', 'settings'],
  ['/app/settings?tab=profile', 'settings-profile'],
  ['/app/settings?tab=team', 'settings-team'],
  ['/app/settings?tab=channels', 'settings-channels'],
  ['/platform', 'platform'],
  ['/second-factor', 'second-factor'],
  ['/app/settings/audit-events', 'audit-events'],
  ['/app/settings/privacy', 'privacy']
];
