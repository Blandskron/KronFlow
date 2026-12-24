<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/kronflow-horizontal-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/kronflow-horizontal-light.svg" />
    <img src="assets/brand/kronflow-horizontal-dark.svg" alt="KronFlow by Blandskron" width="404" />
  </picture>
</p>

<h1 align="center">KronFlow — Intelligent CRM</h1>

<p align="center">
  <strong>Smart conversations. Seamless automation.</strong><br />
  <sub><strong>KronFlow by Blandskron</strong> · Un producto open source de Blandskron · Apache License 2.0</sub>
</p>

---

**KronFlow** (anteriormente *Flowkron*) es una plataforma CRM inteligente, modular y multi-tenant open source de **Blandskron**, diseñada para centralizar conversaciones de WhatsApp, gestionar contactos y oportunidades comerciales, operar propuestas tipadas de IA con contexto empresarial verificable (RAG) y gobernanza Human-in-the-Loop (HITL).

- **Multi-tenant schema-per-tenant:** cada empresa opera en su propio esquema PostgreSQL 18 aislado (`tenant_schema_v22`) con auditoría encadenada por hash, retención automática multi-tabla, tombstones post-restore y flujos ARCOP-B (`export` / `rectify` / `restrict` / `erase`).
- **Frontend Angular 21 Zoneless:** 100% `OnPush`, [KronFlow Design System v1](frontend/design-system/DESIGN_SYSTEM.md) neutro (claro/oscuro según el sistema, acento teal, Inter + JetBrains Mono) compartido por CRM y landing, estados de carga/vacío/error/permiso/sin conexión en cada pantalla, `0` violaciones axe WCAG 2.2 AA en 52 combinaciones ruta × tema y Lighthouse Desktop `100/100/100/100` en la landing ([informes](frontend/audit/FINAL_REPORT.md)).
- **Orquestación RAG + HITL:** outbox transaccional durable, ledger de consentimientos, control humano CAS de conversaciones, simulador RAG con trazas de fuentes y aprobación `at-most-once` de acciones IA.

KronFlow es un proyecto independiente y no tiene afiliación ni respaldo de Meta o WhatsApp. Se distribuye bajo [Apache License 2.0](LICENSE). Consulta la [revisión de release](RELEASE_READINESS.md) y la [guía de despliegue y seguridad](deploy/README.md) antes de exponer una instancia.

## Capturas de la plataforma

Capturas reales de los builds de producción con datos sintéticos (1440 × 900). El tema sigue al sistema operativo y se puede fijar desde la interfaz; ambos temas cumplen WCAG 2.2 AA (axe: 0 violaciones). La [página del proyecto](https://blandskron.github.io/KronFlow/) muestra la galería completa.

| Landing Pública · Modo Oscuro | Cambio de Tema · Modo Claro |
| :---: | :---: |
| ![Landing Pública de KronFlow en modo oscuro](docs/screenshots/01-landing-dark.png) | ![Landing Pública de KronFlow en modo claro](docs/screenshots/02-landing-light.png) |
| **Inicio de Sesión · Auth IAM (JWT RS256)** | **Inicio del Workspace** |
| ![Inicio de sesión de KronFlow CRM](docs/screenshots/03-crm-login.png) | ![Inicio del workspace de KronFlow CRM](docs/screenshots/04-crm-home.png) |
| **Directorio de Contactos y Consentimiento** | **Pipeline de Oportunidades** |
| ![Directorio de contactos en KronFlow CRM](docs/screenshots/05-crm-contacts.png) | ![Pipeline de oportunidades en KronFlow CRM](docs/screenshots/06-crm-pipeline.png) |
| **Contexto Empresarial (RAG)** | **Simulador IA + Trazas de Fuentes** |
| ![Contexto empresarial RAG en KronFlow CRM](docs/screenshots/07-crm-business-context.png) | ![Simulador IA e inspector RAG en KronFlow CRM](docs/screenshots/08-crm-ai-simulator.png) |
| **Campañas y Canales Delegados** | **Métricas Comerciales y KPIs** |
| ![Campañas y canales en KronFlow CRM](docs/screenshots/09-crm-campaigns.png) | ![Métricas comerciales y KPIs en KronFlow CRM](docs/screenshots/10-crm-analytics.png) |
| **Plataforma Multi-Agente IA** | **Workflows Declarativos DAG** |
| ![Plataforma multi-agente en KronFlow CRM](docs/screenshots/11-crm-agents.png) | ![Workflows declarativos DAG en KronFlow CRM](docs/screenshots/12-crm-workflows.png) |
| **Tool Hub, Webchat y MCP** | **Bandeja HITL y Conversaciones** |
| ![Tool Hub, Webchat y MCP en KronFlow CRM](docs/screenshots/13-crm-tools-hub.png) | ![Bandeja HITL y conversaciones en KronFlow CRM](docs/screenshots/14-crm-conversations.png) |
| **Bandeja · Modo Oscuro** | **Pipeline · Modo Oscuro** |
| ![Bandeja de conversaciones de KronFlow CRM en modo oscuro](docs/screenshots/16-crm-conversations-dark.png) | ![Pipeline de oportunidades de KronFlow CRM en modo oscuro](docs/screenshots/17-crm-pipeline-dark.png) |

## Estructura del repositorio

```text
KronFlow/
├── backend/
│   ├── auth/                  # IAM, JWT RS256, tenants, membresías y RBAC (Django)
│   ├── operational/           # CRM multi-schema PG18, inbox HITL, pipeline, campañas y privacidad (FastAPI)
│   ├── agent/                 # Runtime conversacional omnicanal, RAG y simulador IA (FastAPI)
│   ├── mail/                  # Gateway HTTP de correo transaccional e idempotencia Redis (FastAPI)
│   └── baileys/               # Conector WhatsApp QR por tenant con ingestión de consentimiento (Node/TS)
├── frontend/
│   ├── app/                   # KronFlow CRM Web App (Angular 21 Zoneless · OnPush)
│   ├── landing/               # Portal público y formulario CSRF (Angular 21 Zoneless · OnPush)
│   ├── design-system/         # KronFlow Design System: tokens, base, componentes y guías
│   └── audit/                 # Auditoría, arquitectura e informes de calidad del frontend
├── deploy/                    # Stack Docker Compose modular, bootstrap y smoke E2E
├── compliance/                # Inventario declarativo PII (YAML) y plantilla DPIA ISO/IEC 29134
├── assets/brand/              # Logotipos, isotipos, OG card y diagramas SVG oficiales
├── .agents/skills/            # Skills operativas del protocolo Agents-First
├── docs/screenshots/          # Capturas reales embebidas en README e index.html
└── index.html                 # Página del proyecto en GitHub Pages (usa el Design System)
```

## Inicio rápido local

Usa Docker Desktop o Docker Engine con el plugin Docker Compose. Desde la raíz del repositorio:

```sh
docker compose up --build --wait
```

Un checkout limpio arranca sin `.env`: el servicio `init` genera credenciales persistentes en volúmenes Docker. Agrega un `.env` privado a partir de [la plantilla](.env.example) únicamente para sobreescribir puertos o configurar proveedores externos. En Windows, clona en una ruta corta para evitar límites de longitud de ruta al construir las fuentes Angular.

| Superficie | Dirección local |
| --- | --- |
| Landing pública y contacto | https://kronflow.localhost:8443 |
| KronFlow CRM | https://crm.kronflow.localhost:8443 |
| Webhooks, formularios, webchat y MCP | https://api.kronflow.localhost:8443 |
| Consola de KronIAM, las cuentas con las que se entra al CRM | https://id.kronflow.localhost:8443 |

Todo entra por un [gateway HTTPS](deploy/README.md#gateway) con un certificado propio de tu equipo: el navegador avisará la primera vez en cada dirección. Los demás servicios no publican puertos. Para depurar, [ábrelos en tu equipo](deploy/README.md#diagnóstico-y-vuelta-atrás) con un archivo opcional. Si ya usabas `localhost:8081`, lee [cómo actualizar](deploy/README.md#actualizar-desde-los-puertos-directos).

### Arranque estándar (desde cero)

Abre la landing o el CRM, registra y verifica tu cuenta y crea tu empresa. KronFlow provisiona el esquema PostgreSQL aislado de la empresa durante el onboarding sin exigir selección de plan. Este modo arranca limpio, sin superusuario ni empresa demo precargada.

### Arranque demo

Ejecútalo de forma independiente al despliegue estándar (comparten puertos locales por defecto):

```sh
docker compose -f compose.demo.yaml up --build --wait
```

En el primer inicio, la demo crea el superusuario verificado `admin@example.com` como propietario de **BLANDSKRON** y carga un contexto empresarial genérico para el agente. Inicia sesión en [KronFlow CRM](https://crm.kronflow.localhost:8443/login) y consulta la contraseña generada desde tu terminal privada:

```sh
docker compose -f compose.demo.yaml exec -T auth cat /run/kronflow/bootstrap_admin_password
```

El correo de consola en desarrollo, las respuestas locales del agente y el conector de WhatsApp operan sin credenciales externas. Consulta la [guía de despliegue](deploy/README.md) para puertos, persistencia y diagnóstico.

## Registro de cuentas y Google Sign-In

KronFlow CRM admite registro por correo electrónico y acceso con Google Identity Services:

- Configura `GOOGLE_OAUTH_CLIENT_ID` en tu `.env` privado con el Client ID de una **aplicación web** de Google OAuth (vacío oculta el botón).
- En Google Cloud, registra el origen HTTPS exacto del CRM en **Authorized JavaScript origins**. Google no admite `*.localhost`: para probarlo en tu equipo, usa `GATEWAY_CRM_HOST=localhost` y registra `https://localhost:8443`. Deja **Authorized redirect URIs** vacío para el callback popup dedicado.
- Define `AUTH_SELF_SIGNUP_ENABLED=False` si la instancia debe aceptar solo usuarios existentes e invitaciones.
- Para dominios propios, configura los [hosts del gateway](deploy/README.md#gateway) y su certificado.

## Correo transaccional

El servicio incluido [KronFlow Mail Service](backend/mail/README.md) envía mediante la API HTTPS de Resend. Configura tu `.env` privado con:

```dotenv
EMAIL_BACKEND=apps.shared.email_backend.EmailGatewayBackend
MAIL_GATEWAY_URL=http://mail:8000
MAIL_INTERNAL_API_KEY=replace-with-a-generated-client-secret
OPERATIONAL_MAIL_INTERNAL_API_KEY=replace-with-another-generated-client-secret
MAIL_SENDER_KEY=kronflow
EMAIL_TIMEOUT=25
RESEND_API_KEY=
EMAIL_SENDERS_JSON='{"kronflow":{"from":"KronFlow <no-reply@example.com>"}}'
INTERNAL_CLIENTS_JSON='{"iam":{"api_key":"replace-with-a-generated-client-secret","allowed_senders":["kronflow"]},"operational":{"api_key":"replace-with-another-generated-client-secret","allowed_senders":["kronflow"]}}'
```

Consulta `/health` para liveness y `/ready` para verificar configuración completa del proveedor y remitentes. También puede utilizarse un backend SMTP Django explícito o una URL HTTPS externa en `MAIL_GATEWAY_URL`.

## Canales y proveedor IA

- **WhatsApp:** empareja una cuenta por empresa escaneando el QR desde el CRM. El [conector Baileys](backend/baileys/README.md) registra consentimientos (`ACEPTO` / `BAJA`), ingesta texto con durabilidad y reenvía respuestas del agente.
- **IA / RAG:** configura `GROQ_API_KEY` en tu `.env` privado y recrea `agent` para usar Groq con `CHAT_PROVIDER=auto`. Revisa [backend/agent/README.md](backend/agent/README.md) para seleccionar modelo u operar en modo local.

## Centro de documentación

| Documento | Contenido |
| --- | --- |
| [Protocolo Agents-First](AGENTS.md) | Mapa operativo del monorepo, invariantes, comandos de validación y skills (`.agents/skills/`) |
| [Arquitectura e integración](ARCHITECTURE.md) | Topología de servicios, diagrama de flujo, fronteras de contratos HTTP/eventos y [roadmap de migración a KronIAM](ARCHITECTURE.md#roadmap-de-migración-a-kroniam) |
| [Despliegue y operaciones](deploy/README.md) | Stacks Compose modulares, volúmenes persistentes, seguridad y validación smoke |
| [Microservicios backend](backend/operational/README.md) | Guías por servicio: [auth](backend/auth/README.md) · [operational](backend/operational/README.md) · [agent](backend/agent/README.md) · [mail](backend/mail/README.md) · [baileys](backend/baileys/README.md) |
| Auditorías backend | Un informe por servicio (hallazgos, endpoints, integraciones, pruebas y pendientes): [auth](backend/auth/AUDIT.md) · [operational](backend/operational/AUDIT.md) · [agent](backend/agent/AUDIT.md) · [mail](backend/mail/AUDIT.md) · [baileys](backend/baileys/AUDIT.md) |
| [Frontends Angular 21](frontend/app/README.md) | Guías por SPA: [CRM App](frontend/app/README.md) · [Landing Pública](frontend/landing/README.md) |
| [Design System](frontend/design-system/DESIGN_SYSTEM.md) | [Tokens](frontend/design-system/DESIGN_TOKENS.md) · [Atomic Design](frontend/design-system/ATOMIC_DESIGN.md) · [Catálogo](frontend/design-system/COMPONENT_CATALOG.md) · [Marca](frontend/design-system/BRAND_GUIDELINES.md) · [UX/UI](frontend/design-system/UX_UI_GUIDELINES.md) |
| [Auditoría frontend](frontend/audit/FINAL_REPORT.md) | [Auditoría](frontend/audit/FRONTEND_AUDIT.md) · [Arquitectura](frontend/audit/FRONTEND_ARCHITECTURE.md) · [Landing](frontend/audit/LANDING_STRATEGY.md) · [Accesibilidad](frontend/audit/ACCESSIBILITY_REPORT.md) · [Rendimiento](frontend/audit/PERFORMANCE_REPORT.md) · [Pruebas](frontend/audit/TEST_REPORT.md) · [Roadmap](frontend/audit/ROADMAP.md) |
| [Contribución y pruebas](CONTRIBUTING.md) | Comandos locales para Angular 21, Python 3.12, Node 24 y Compose |
| [Release readiness](RELEASE_READINESS.md) | Criterios de liberación RC/producción y checklist operativo |
| [Historial de cambios](CHANGELOG.md) | Cambios por versión (v1.0.0, v2.0.0) y acciones del operador al actualizar |
| [Política de seguridad](SECURITY.md) | Canal privado de divulgación, superficie crítica y runbook de incidentes (3h CSIRT / 72h GDPR) |
| [Privacidad y cumplimiento](compliance/DPIA_TEMPLATE_ISO29134.md) | [Inventario PII](compliance/data_inventory.yaml) validado en CI y plantilla DPIA ISO/IEC 29134 / PIMS ISO/IEC 27701 |
| [Terceros y licencias](THIRD_PARTY.md) | Dependencias clave, SBOM CycloneDX automatizado y obligaciones de redistribución |
| [Kit de marca SVG](assets/brand/README.md) | Logotipos, isotipos y reglas de uso (paleta de interfaz en el Design System) |
