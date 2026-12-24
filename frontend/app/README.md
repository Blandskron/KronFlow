# KronFlow CRM (`frontend/app`)

SPA privada de **KronFlow — Intelligent CRM** (*By BLANDSKRON*) construida con **Angular 21.2** standalone en modo **100% Zoneless (`provideZonelessChangeDetection`) + `ChangeDetectionStrategy.OnPush`**, [KronFlow Design System v1](../design-system/DESIGN_SYSTEM.md) neutro (Inter + JetBrains Mono, acento teal), temas claro/oscuro que siguen al sistema operativo y accesibilidad WCAG 2.2 AA.

## Capacidades implementadas

- **Autenticación y acceso multi-tenant:** login por correo/contraseña, Google Identity Services, registro/confirmación de correo, recuperación de contraseña y onboarding obligatorio de empresa (`authGuard` / `noAuthGuard`).
- **Workspace y administración (`/app/settings`):** edición de empresa y logo, perfil y avatar, MFA TOTP, gestión de equipo, invitaciones, roles RBAC y notificaciones.
- **Bandeja HITL y conversaciones (`/app/conversations`):** búsqueda y segmentación de hilos, toma/liberación de control humano (`CAS`), compositor de respuestas, handoff entre especialistas IA y cambio entre atención humana e IA.
- **Directorio de contactos (`/app/contacts`) y leads (`/app/leads`):** alta idempotente, búsqueda por origen/texto, consentimiento, fusión autorizada de contactos (`/app/contacts/:id`), eventos de dominio y fichas detalladas.
- **Pipeline de oportunidades y workflows DAG (`/app/opportunities`, `/app/workflows`):** etapas editables, control optimista de versión, editor/compilador/simulador de workflows declarativos versionados.
- **Agentes, Tool Hub y Contexto RAG (`/app/agents`, `/app/tools`, `/app/business-context`):** catálogo multi-agente con revisiones inmutables, Tool Hub + clientes MCP remotos, carga multipart de documentos, plantillas Word/PDF, asistente interactivo de setup y simulador RAG.
- **Propuestas IA (`/app/ai-proposals`):** bandeja de aprobación, rechazo y ejecución `at-most-once` con previsualización de argumentos.
- **Campañas y analítica (`/app/campaigns`, `/app/analytics`):** conexiones de correo delegadas, plantillas, preview de audiencia, métricas comerciales, ingresos por divisa, uso IA/workflows e indicadores consolidados.
- **Privacidad y auditoría (`/app/settings/privacy`, `/app/settings/audit-events`):** solicitudes de exportación/supresión y feed histórico filtrado.
- **Canal WhatsApp (`/app/whatsapp`):** vinculación QR multi-tenant, transiciones de estado y desconexión segura.

El frontend nunca invoca rutas `/internal/*` ni envía `schema_name`. Para Contexto Empresarial y Simulación consume `agent`; para CRM, pipeline, campañas y analítica consume `operational`; para identidad y sesión consume `auth`.

**Sesión de KronIAM.** Con el argumento de build `BFF_PUBLIC_PATH=/bff` que Compose siempre pasa, aparece «Continuar con KronIAM». En esa sesión el navegador solo tiene una cookie `HttpOnly`: el interceptor envía Operational y Agent a `/bff/api/*`, sin bearer, y no guarda tokens ni tenant en `localStorage`. Empresa, equipo e invitaciones usan Operational. `/invitation` recibe el enlace, guarda su código en `sessionStorage` mientras la persona se identifica y lo borra al responder. Lo que aún sirve Auth (logo, perfil, MFA y WhatsApp) no está disponible. El CRM vigila la sesión en cada pestaña: si se retira el acceso, vuelve a la entrada, y si cambian el rol o el plan, los aplica sin recargar. `/second-factor` guía a quien debe configurar un segundo factor o volver a identificarse. Sin el argumento, la opción no existe y no se hace ninguna petición adicional. [Laboratorio](../../deploy/README.md#sesión-del-navegador-de-la-tarea-23).

## Interfaz

- **Estructura por capas:** `core/` (config, guards UX, interceptor, servicios transversales), `layouts/` (`app-shell`, `auth-layout`), `shared/ui/` (organismos) y `domains/<x>/{domain,application,data-access,features,ui}`. Detalle en [frontend/audit/FRONTEND_ARCHITECTURE.md](../audit/FRONTEND_ARCHITECTURE.md).
- **Estados de cada vista:** `loading`, `empty`, `error`, `forbidden`, `offline` y `ready` con `kronflow-state-view` y `classifyHttpError()`. Si la carga falla, no se muestra un estado vacío.
- **Shell:** sidebar agrupada con indicador activo no cromático, cajón móvil por debajo de 960 px y aviso sin conexión.
- **Catálogo vivo** del Design System en la ruta pública `/design-system`.
- **Idioma:** `LOCALE_ID = 'es-CL'` (fechas y números en español).
- **Design System sincronizado:** `src/styles/kronflow-ds/`, `public/theme-init.js`, `core/services/theme.service*.ts` y `shared/ui/theme-toggle.component.ts` son copias generadas. Edita `frontend/design-system/` y ejecuta `npm run ds:sync`; `npm run lint` falla si se desincronizan.

## Desarrollo local

```sh
npm ci
npm start
```

Angular sirve en `http://localhost:4200` y llama a los puertos directos de las API: ábrelos con el [archivo de diagnóstico](../../deploy/README.md#diagnóstico-y-vuelta-atrás). Validación y build de producción:

```sh
npm run lint      # ESLint + comprobación de sincronización del Design System
npm test          # Vitest
npm run build
npm run ds:sync   # tras editar frontend/design-system
```

`tests/visual/` contiene el smoke Playwright (`docker compose --profile visual up --build --abort-on-container-exit`) y `synthetic-api.mjs`, una API simulada con datos ficticios y los escenarios `data`, `empty`, `error` y `forbidden`, usada para capturas, axe y regresión visual sin backend.

Salida de producción: `dist/app/browser` (presupuestos CSS por componente: `8 kB` warning / `12 kB` error).

## Docker

```sh
docker compose --env-file .env.local up --build
```

Nginx endurecido sirve la SPA, en Compose detrás del gateway, con `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy` y cache inmutable para assets hasheados. Los literales de `src/environments/environment.ts` se inyectan en tiempo de build:

| Build arg | Default Docker | Uso |
| --- | --- | --- |
| `API_PUBLIC_URL` | `http://localhost:8000/api/v1` | API IAM / tenants |
| `OPERATIONAL_API_PUBLIC_URL` | `http://localhost:8001/api/v1` | API operacional |
| `AGENT_CORE_API_PUBLIC_URL` | `http://localhost:8002/api/v1` | Agent (contexto y RAG) |
| `PUBLIC_API_URL` | `http://localhost:8001` | Dirección pública del webchat que muestra el CRM |
| `LANDING_PUBLIC_URL` | `http://localhost:8080` | Retorno a portal público |
| `SALES_WHATSAPP_NUMBER` | `""` | Botón comercial opcional (oculto si está vacío) |

El stack integrado usa otros valores: rutas del mismo origen (`/auth/api/v1`, `/operational/api/v1` y `/agent/api/v1`) y las direcciones del [gateway](../../deploy/README.md#gateway).

## Protocolo y arquitectura

Las fronteras HTTP con backend están en [ARCHITECTURE.md](../../ARCHITECTURE.md). Las reglas agénticas y skills viven en [AGENTS.md](../../AGENTS.md), [.agents/skills/angular-frontend/SKILL.md](../../.agents/skills/angular-frontend/SKILL.md) y [.agents/skills/ui-ux-pro-max/SKILL.md](../../.agents/skills/ui-ux-pro-max/SKILL.md).
