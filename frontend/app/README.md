# KronFlow CRM (`frontend/app`)

SPA privada de **KronFlow — Intelligent CRM** (*By BLANDSKRON*) construida con **Angular 21.2** standalone en modo **100% Zoneless (`provideZonelessChangeDetection`) + `ChangeDetectionStrategy.OnPush`**, [KronFlow Design System v1](../design-system/DESIGN_SYSTEM.md) neutro (Inter + JetBrains Mono, acento teal), temas claro/oscuro que siguen al sistema operativo y accesibilidad WCAG 2.2 AA.

## Capacidades implementadas

- **Acceso con KronIAM:** entrada, alta y salida en sus páginas, onboarding de empresa, invitaciones y guía del segundo factor (`authGuard` / `noAuthGuard`).
- **Empresa y cuenta (`/app/settings`):** empresa y logo, preferencias y foto, equipo, invitaciones, roles y exportación o borrado de los datos propios. Contraseña, correo y segundo factor se cambian en KronIAM.
- **Administración de la instalación (`/platform`):** empresas, planes, suspensión y destrucción, mensajes del formulario público y registro de cambios. Solo para quien la administra.
- **Bandeja HITL y conversaciones (`/app/conversations`):** búsqueda y segmentación de hilos, toma/liberación de control humano (`CAS`), compositor de respuestas, handoff entre especialistas IA y cambio entre atención humana e IA.
- **Directorio de contactos (`/app/contacts`) y leads (`/app/leads`):** alta idempotente, búsqueda por origen/texto, consentimiento, fusión autorizada de contactos (`/app/contacts/:id`), eventos de dominio y fichas detalladas.
- **Pipeline de oportunidades y workflows DAG (`/app/opportunities`, `/app/workflows`):** etapas editables, control optimista de versión, editor/compilador/simulador de workflows declarativos versionados.
- **Agentes, Tool Hub y Contexto RAG (`/app/agents`, `/app/tools`, `/app/business-context`):** catálogo multi-agente con revisiones inmutables, Tool Hub + clientes MCP remotos, carga multipart de documentos, plantillas Word/PDF, asistente interactivo de setup y simulador RAG.
- **Propuestas IA (`/app/ai-proposals`):** bandeja de aprobación, rechazo y ejecución `at-most-once` con previsualización de argumentos.
- **Campañas y analítica (`/app/campaigns`, `/app/analytics`):** conexiones de correo delegadas, plantillas, preview de audiencia, métricas comerciales, ingresos por divisa, uso IA/workflows e indicadores consolidados.
- **Privacidad y auditoría (`/app/settings/privacy`, `/app/settings/audit-events`):** solicitudes de exportación/supresión y feed histórico filtrado.
- **Canal WhatsApp (`/app/whatsapp`):** vinculación QR multi-tenant, transiciones de estado y desconexión segura.

El frontend nunca invoca rutas `/internal/*` ni envía `schema_name`. Para Contexto Empresarial y Simulación consume `agent`; para lo demás, `operational`. Todo pasa por `/bff/`, en su mismo origen.

**Sesión.** El navegador solo tiene una cookie `HttpOnly`: el interceptor envía Operational y Agent a `/bff/api/*`, y no guarda tokens ni tenant en `localStorage`. La CSP solo permite llamadas al mismo origen, y fuera de él solo fuentes tipográficas. `/invitation` recibe el enlace, guarda su código en `sessionStorage` mientras la persona se identifica y lo borra al responder. El CRM vigila la sesión en cada pestaña: si se retira el acceso, vuelve a la entrada, y si cambian el rol o el plan, los aplica sin recargar. `/second-factor` guía a quien debe configurar un segundo factor o volver a identificarse. [Laboratorio](../../deploy/README.md#sesión-del-navegador).

## Interfaz

- **Estructura por capas:** `core/` (config, guards UX, interceptor, servicios transversales), `layouts/` (`app-shell`, `auth-layout`), `shared/ui/` (organismos) y `domains/<x>/{domain,application,data-access,features,ui}`. Ver [capas](#capas).
- **Estados de cada vista:** `loading`, `empty`, `error`, `forbidden`, `offline` y `ready` con `kronflow-state-view` y `classifyHttpError()`. Si la carga falla, no se muestra un estado vacío.
- **Shell:** sidebar agrupada con indicador activo no cromático, cajón móvil por debajo de 960 px y aviso sin conexión.
- **Catálogo vivo** del Design System en la ruta pública `/design-system`.
- **Idioma:** `LOCALE_ID = 'es-CL'` (fechas y números en español).
- **Design System sincronizado:** `src/styles/kronflow-ds/`, `public/theme-init.js`, `core/services/theme.service*.ts` y `shared/ui/theme-toggle.component.ts` son copias generadas. Edita `frontend/design-system/` y ejecuta `npm run ds:sync`; `npm run lint` falla si se desincronizan.

## Capas

| Desde | Puede importar |
| --- | --- |
| `features/` (páginas enrutadas) | `application/`, `data-access/`, `domain/` y `ui/` de su dominio; `shared/`, `core/` y `layouts/` |
| `application/` (stores de signals) | `data-access/` y `domain/` de cualquier dominio; `core/` |
| `data-access/` (único acceso HTTP) | `domain/`, `core/config` y `HttpClient` |
| `domain/` (tipos e invariantes) | nada: TypeScript puro |
| `shared/ui/` | `core/`, nunca dominios |

Alias: `@core/*`, `@shared/*`, `@domains/*`, `@layouts/*`. El estado usa signals, sin librerías, y RxJS solo para llamadas. Un store se provee en su componente, no de forma global. Si combina varias fuentes, cada una captura su error y se conservan los resultados parciales: el ejemplo es `domains/dashboard/application/workspace-overview.store.ts`.

## Desarrollo local

```sh
npm ci
npm start
```

Angular sirve en `http://localhost:4200`, sin sesión: `/bff/` solo existe detrás del gateway. Para ver pantallas con datos, usar la API simulada de `tests/visual/`, o `docker compose up --build app` y entrar por el gateway. Validación y build de producción:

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
| `PUBLIC_API_URL` | `https://api.kronflow.localhost:8443` | Dirección pública del webchat que muestra el CRM |
| `LANDING_PUBLIC_URL` | `https://kronflow.localhost:8443` | Retorno a portal público |
| `SALES_WHATSAPP_NUMBER` | `""` | Botón comercial opcional (oculto si está vacío) |

Las API no son configurables: el CRM siempre las busca en `/bff/` de su propia dirección.

## Protocolo y arquitectura

Las fronteras HTTP con backend están en [ARCHITECTURE.md](../../ARCHITECTURE.md). Las reglas agénticas y skills viven en [AGENTS.md](../../AGENTS.md), [.agents/skills/angular-frontend/SKILL.md](../../.agents/skills/angular-frontend/SKILL.md) y [.agents/skills/ui-ux-pro-max/SKILL.md](../../.agents/skills/ui-ux-pro-max/SKILL.md).
