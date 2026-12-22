# KronFlow architecture

> **KronFlow — Intelligent CRM** (*Smart conversations. Seamless automation.* · Open Source · By **BLANDSKRON**).

See the [Agents-First protocol](AGENTS.md) and [release readiness](RELEASE_READINESS.md) for current Community v2.0 (`tenant_schema_v22`) boundaries, invariants and verification.

## Service topology & monorepo boundaries

| Boundary | Directory & docs | Responsibilities |
| --- | --- | --- |
| Browser (CRM) | [frontend/app](frontend/app/README.md) | Angular 21 Zoneless SPA (`core/`, `layouts/`, `shared/`, `domains/<x>/{domain,application,data-access,features,ui}`): auth and tenant context, HITL inbox, contacts, opportunities pipeline, AI proposals review, campaigns, consolidated KPIs, privacy workflows, agent setup |
| Browser (Landing) | [frontend/landing](frontend/landing/README.md) | Angular 21 Zoneless SPA: public portal that describes verified capabilities with real screenshots, and a CSRF-protected contact form |
| Design System | [frontend/design-system](frontend/design-system/DESIGN_SYSTEM.md) | `--kf-*` tokens (light/dark), base styles and shared Angular pieces, copied into both SPAs by `npm run ds:sync`; no runtime coupling between apps |
| IAM | [backend/auth](backend/auth/README.md) | Django/DRF: identity, tenant membership, plan state, RBAC data, RS256 JWT issuance, account email |
| Operational | [backend/operational](backend/operational/README.md) | FastAPI + PostgreSQL 18: tenant provisioning (`tenant_schema_v22`, repeatable `v3–v22`), durable action outbox + worker, consent ledger (ISO/IEC TS 27560), HITL control, opportunities, AI proposals, multi-agent platform, DAG workflows, Tool Hub + bidirectional MCP, webchat, Meta/Shopify/Mercado Pago/Twilio + outbound connectors, contact points/forms/credentials, domain events, campaigns/channels, KPIs, ARCOP-B privacy/retention/tombstones, subprocessor governance, hash-chained audit logs, security incidents (3h/72h SLAs), webhooks, private attachments and scheduling |
| Agent | [backend/agent](backend/agent/README.md) | FastAPI: channel-agnostic conversational runtime, business context extraction/RAG, simulation and optional Groq LLM calls |
| Email | [backend/mail](backend/mail/README.md) | FastAPI + Redis: Bearer authentication, scoped sender keys, idempotency using Redis and delivery through Resend |
| WhatsApp lab | [backend/baileys](backend/baileys/README.md) | Node/TypeScript: optional private QR pairing per tenant, consent-gated text ingestion with durable turn handoff, and idempotent human replies for the outbox worker |
| Deployment | [deploy](deploy/README.md) | Modular Docker Compose stacks (`infrastructure`, `bootstrap`, `backend`, `frontend`, `email`, `whatsapp`), credential init and smoke verification |

```mermaid
flowchart LR
  Landing[frontend/landing] --> IAM[backend/auth :8000]
  CRM[frontend/app] --> IAM
  CRM --> Operational[backend/operational :8001]
  CRM --> Agent[backend/agent :8002]
  IAM -->|Provisioning| Operational
  IAM -->|Transactional email| Gateway[backend/mail]
  Gateway --> Resend
  Gateway --> Redis
  Agent -->|Context persistence| Operational
  Operational -->|Webchat turns| Agent
  Adapter[backend/baileys / WhatsApp] -->|Normalized events| Operational
  Adapter -->|WhatsApp turns| Agent
  IAM --> PostgreSQL
  Operational --> PostgreSQL
```

## Integration contracts & service boundaries

Services never share internal ORM models, SQL queries or domain repositories; every cross-service boundary communicates over explicit HTTP contracts exposed under `/api/v1/` (and runtime `/openapi.json`):

1. **Tenant resolution without trusting `schema_name`:** Public and dashboard contracts never accept a physical database `schema_name`. `operational` resolves `schema_name` internally from the authenticated tenant context.
2. **Three strict authentication boundaries:**
   - **Dashboard Angular (`frontend/app`) → `auth` / `operational` / `agent`:** `Authorization: Bearer <JWT RS256>` issued by IAM with `tenant_id`, `roles`, `permissions` and `subscription` claims. Refresh tokens are rejected for API resource access.
   - **Channel adapters (`baileys` / external WhatsApp) → `operational` ingest:** Rotatable `X-Tenant-Code` + `X-Ingest-Key` (never end-user JWTs).
   - **Service-to-service internal routes (`/internal/*`):** Shared `X-Internal-Token` (`auth` → `operational` runtime provisioning; `agent` → `operational` context persistence); never exposed to public clients.
3. **Standard response & error semantics:** Responses follow standard JSON envelopes (`success`, `data`, optional `meta`/`links` and stable pagination), `snake_case` backend payloads, ISO 8601 UTC timestamps and domain-prefixed error codes (`AUTH_*`, `OPERATIONAL_*`, `AI_*`, `TENANT_*`, `WHATSAPP_*`, `PLATFORM_*`).
4. **AI metadata & versioned events:** Conversational AI responses expose model confidence, retrieval `sources`, prepared typed `actions` and `requires_human` handoff state for HITL approval (`at-most-once` execution). Domain events and webhook envelopes carry `event_id`, `event_type`, `event_version`, `occurred_at`, `producer`, `tenant_id` and `correlation_id`.
5. **Backward-compatible cryptographic defaults:** Existing JWT issuer (`JWT_ISSUER=kronflow-auth`), audience (`JWT_AUDIENCE=kronflow`), encryption salt (`SIGNING_KEY_ENCRYPTION_SALT=kronflow-auth`), `/run/kronflow` container secret mounts and browser storage keys remain preserved to protect existing deployments and session continuity. Values from before the *Flowkron* → *KronFlow* rename (issuer `flowkron-auth-service`, audience `flowkron`, the `flowkron:jwt_revoked:` Redis prefix, `X-Flowkron-*` headers and `flowkron.*` storage keys) are accepted during a bounded transition window but never emitted; `backend/auth/apps/shared/legacy.py` records the removal plan.

IAM issues signing keys at bootstrap and shares the public key with validation services over a read-only mount. PostgreSQL hosts IAM and Operational schemas in one cluster, while Redis handles local cache and mail idempotency. Only local development use is documented for the included Compose configuration.

See [AGENTS.md](AGENTS.md) for invariants/skills and [deploy/README.md](deploy/README.md) for local and smoke deployment notes.

## Roadmap de migración a KronIAM

**Objetivo.** Adoptar KronIAM 1.0.0 (`blandskron/kroniam:1.0.0`) como proveedor de identidad y retirar `backend/auth` por completo, sin perder capacidades de KronFlow y usando solo interfaces públicas y documentadas de KronIAM.

**Diagnóstico del 22 de diciembre de 2026, KronFlow `e8b9212`.** Sustituye al del 21 de diciembre (`658c839`), hecho sobre versiones de desarrollo. **El cambio de autoridad sigue bloqueado** y Auth es el único emisor operativo. No se ha encontrado una carencia documentada de KronIAM 1.0.0 que impida retirar Auth. Faltan pruebas con esa versión y trabajo propio de KronFlow. De las tareas F2 a F9 solo está hecha F4-04, en laboratorio. F1-02 está en curso.

**Cómo leerlo.** [Capacidades y brechas](#kroniam-100-capacidades-y-brechas) · [Inventario de Auth](#inventario-y-destino) · [Decisiones](#decisiones-de-arquitectura) · [Contrato objetivo](#contrato-objetivo-y-coexistencia) · [Fases](#fases-y-tareas) · [Criterios obligatorios](#criterios-obligatorios-y-dónde-se-validan) · [Historial](#historial-tareas-01-a-23)

### KronIAM 1.0.0: capacidades y brechas

Fuente: documentación de la etiqueta [`v1.0.0`](https://github.com/Blandskron/KronIAM/tree/v1.0.0), commit `7d62434`. Índice de la imagen en Docker Hub: `sha256:ed891092c202f29339f5c445661fee2bd3cf5195a5e9b549771a83d5cca75c7e`, para `amd64` y `arm64`. Solo se consultaron metadatos: **la imagen 1.0.0 no se ha descargado ni ejecutado en KronFlow**.

- **Documentado:** lo afirma KronIAM en 1.0.0.
- **Verificado en dev2:** KronFlow lo probó con `0.5.0.dev2` ([tareas 21 a 23](#historial-tareas-01-a-23)). Hay que repetirlo, porque el [contrato](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/contrato.md) solo es estable desde la 1.0.

| Capacidad | Documentado en 1.0.0 | Verificado en KronFlow |
| --- | --- | --- |
| Código con PKCE S256, descubrimiento, JWKS, `iss` en la respuesta | Sí, PKCE obligatorio para todo cliente | dev2 |
| Tokens de acceso | [Opacos](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/contrato.md), 10 minutos. Su forma no es contrato | dev2 |
| Renovación, revocación, introspección y salida | Sí. Renovación de 30 días con rotación. La salida también por `POST`, nuevo en 1.0 | dev2, sin la salida por `POST` |
| Rotación de la clave de firma | Sí, con solapamiento y `--compromised` | dev2 |
| Correo SMTP, verificación, recuperación, registro abierto y código | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/correo.md), desactivados por defecto. KronIAM los probó con un servidor simulado | No |
| TOTP, códigos de recuperación, passkeys, Google, Microsoft, GitHub y OIDC | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/acceso.md). Los proveedores se probaron con simulaciones | No |
| Organizaciones, grupos, invitaciones y políticas de acceso | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/organizaciones.md), desde la consola | No |
| Importación de personas | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/importar.md): repetible, con ensayo y correspondencia de `sub`. Sin contraseñas, roles ni factores | No |
| Exportar y borrar la propia cuenta | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/personas.md#tus-datos), por la persona en su cuenta | No |
| PostgreSQL, TLS, copia y actualización | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/produccion.md), con Compose de producción | Solo copia y restauración con SQLite, en una versión de desarrollo |
| `client_credentials` | [Solo para leer el directorio de miembros](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/organizaciones.md#directorio-de-miembros-para-una-aplicación) | No |

**Brechas reevaluadas.** Un bloqueo se cierra solo con la evidencia indicada en su tarea.

| ID | Brecha en 1.0.0 | Efecto en KronFlow | Estado y tarea |
| --- | --- | --- | --- |
| B1 | [Sin cuentas de servicio, claves de API ni identidades de agente](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/13-roadmap.md) (E6 y E7 sin hacer) | KronIAM no puede sustituir credenciales de máquina | Persiste. No bloquea: no se halló consumidor de las de Auth en el repositorio. F7-01, F7-03 |
| B2 | API [solo de lectura](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/12-interfaces-y-documentacion.md#api). Sin SCIM ni webhooks | KronFlow no puede crear, invitar ni suspender personas en KronIAM, ni recibe aviso de bajas | Persiste. Se diseña sin ello. F4-01, F5-02, F5-04 |
| B3 | La introspección no da `iat`, `acr` ni `auth_time` | Las API no saben si hubo MFA. El momento de emisión se deduce de `exp` | Persiste. F3-05 |
| B4 | La salida [no avisa a las demás aplicaciones](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/contrato.md#salir) | Cerrar sesión en KronIAM no cierra la del CRM | Persiste. F3-04 |
| B5 | Un recurso por aplicación | Dos autorizaciones encadenadas, una para Operational y otra para Agent | Persiste. Resuelto en el BFF con dev2. F2-03 |
| B6 | No se importan contraseñas ni factores | Cada persona fija contraseña (15 caracteres o más) y reinscribe su MFA | Persiste por diseño. F4-02 |
| B7 | Activar a cada persona importada exige un enlace creado en la consola | Coste manual. No se documenta una activación por lotes | Persiste. F4-02 |
| B8 | [El correo de una cuenta no se puede cambiar](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/personas.md#sesiones-y-contraseña) | Hay que corregirlo antes de importar | Persiste. F1-02, F4-01 |
| B9 | [Una sola réplica](https://github.com/Blandskron/KronIAM/blob/v1.0.0/CHANGELOG.md) | KronIAM es punto único de fallo del acceso humano | Persiste. Umbral en F1-03, prueba en F8-02 |
| B10 | [Sin revisión de seguridad externa](https://github.com/Blandskron/KronIAM/blob/v1.0.0/SECURITY.md), sin plazo de respuesta, un solo mantenedor, imagen sin firma ni procedencia | Riesgo para datos reales | Persiste. Lo acepta o no el propietario. F1-03, F8-01 |
| B11 | [Conformidad OIDC](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/conformidad/README.md): 2 módulos pasan, 30 fallan y 3 se omiten, medida con `0.3.0.dev2`. KronIAM atribuye 27 fallos a exigir PKCE | No afecta a clientes con PKCE, pero no hay resultado de 1.0.0 | Persiste. F2-03 cubre nuestro uso |
| B12 | Latencia de introspección sin medir con red y TLS | Se consulta en cada petición | Persiste. F8-02 |
| B13 | [El issuer no se puede cambiar](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/09-imagen-y-operacion.md#cambios-en-una-instalación-en-uso) sin migrar cada cliente. Las passkeys dependen del dominio | El dominio definitivo se elige antes de la primera persona real | Decisión. F1-03 |
| — | Falta de versión estable, correo, MFA, Google, importación y privacidad personal en dev2 | Eran los bloqueos de las antiguas tareas 21 y 24 | Documentado en 1.0.0, **sin verificar**. F2-03, F4-02, F5-04 |

**Brechas propias de KronFlow**, halladas al auditar el código de las tareas 12 a 23.

| ID | Hallazgo | Tarea |
| --- | --- | --- |
| K1 | Las API distinguen el emisor por [la forma del token](backend/operational/app/core/external_identity.py) (`is_opaque`), que KronIAM excluye de su contrato | F3-02 |
| K2 | El [BFF](backend/operational/app/identity_bff.py) descarta `acr`, `amr` y `auth_time`, y Operational no comprueba MFA. Hoy solo [Auth](backend/auth/apps/shared/permissions.py) lo exige en acciones críticas | F3-05 |
| K3 | Una persona sin tenant activo no obtiene sesión en el BFF, así que no podría crear su empresa | F3-03, F5-01 |
| K4 | La configuración del BFF y de las API solo admite HTTPS o loopback. Rechazaría la [dirección interna](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/06-decisiones.md#adr-16) `http://kroniam:8000` | F2-02 |
| K5 | Si KronIAM no responde, las API contestan 401, igual que con un token inválido | F3-02 |
| K6 | Una sesión anterior al corte puede seguir abierta hasta 10 minutos, y una respuesta en curso hasta 120 segundos | F3-04 |
| K7 | Las tareas 13 a 15 son pilotos, con un tope de 500 mensajes de contacto. La base desechable, el bloqueo global y la copia completa de las tareas 12 y 22 quedaron resueltos en F4-04 | F5-03, F5-04 |
| K8 | Django Admin y el superusuario son hoy la administración de plataforma | F5-05 |

### Inventario y destino

Rutas actuales relativas a `/api/v1/`. Referencia verificada: 70 rutas, 91 operaciones y 20 modelos ([inventario](deploy/bootstrap/iam_baseline.json)). El destino es la propuesta de este roadmap.

| Superficie actual | Destino y condición de paridad |
| --- | --- |
| [Auth](backend/auth/README.md) · `auth/options, signup, signup/complete, login, google, email/*, password/*, mfa/*` | KronIAM controla credenciales, verificación, recuperación, federación y factores. La 1.0.0 documenta todo el ciclo, sin verificar aquí. Separar el registro personal del onboarding comercial. Mantener los flujos de Auth hasta F9-02. **F3, F4-02, F5-01** |
| `auth/refresh, verify, introspect, jwks, logout, logout-all`, `sessions/`, `security/signing-keys/` | KronIAM gestiona sesiones de identidad y claves propias. Probado en laboratorio con dev2 ([tarea 22](#tarea-22-validación-por-perfil-y-autoridad-única)), sin habilitar. KronFlow conserva invalidación de acceso al producto. No transferir SigningKey, UserSession, refresh, enlaces de verificación/reset ni semillas MFA. **F3-02 a F3-04** |
| `auth/me, profile, profile/avatar, me/export, me/erase`, `audit/` | Identidad personal y auditoría IAM en el proveedor. Preferencias CRM, medios de UserProfile, AuditLog histórico, derechos sobre datos del producto y evidencias de borrado en KronFlow. Coordinar solicitudes por ámbito sin borrar una identidad compartida al salir de un tenant. **F5-04** |
| [Tenants](backend/auth/apps/tenants/models.py) · `tenants/`, onboarding, invitaciones, perfil público de privacidad, `rbac/permissions, roles, membership-roles` | Módulo de administración de KronFlow en Operational. Preservar Tenant, plan, estado y referencias de suscripción, TenantMembership, TenantInvitation, TenantRole, Permission, RolePermission y MembershipRole. Una organización IAM no implica pertenencia a un tenant. **F4-03, F4-04, F5-01, F5-02** |
| [Servicios de tenant](backend/auth/apps/tenants/services.py), TenantOperationalRuntime | Reconciliar con TenantRuntime de Operational. Trasladar provisión, ciclo de vida, rotación de ingesta, purga, semilla demo y gestión de sesión [Baileys](backend/baileys/README.md). Conservar contratos internos y efectos durables. **F5-03** |
| `auth/client-credentials`, `security/service-accounts, api-keys` | Retirar, no sustituir: KronIAM 1.0.0 no ofrece equivalente (B1) y no se halló consumidor en el repositorio. Medir antes el uso real. KronFlow conserva claves de ingesta, credenciales con alcance de Operational y firmas de canales. **F7-01, F7-02** |
| [Landing](frontend/landing/README.md) · `contact/csrf, messages, messages/dsar` | ContactMessage, consentimiento, retención y atención de derechos pasan al producto. Conservar cookie CSRF, X-CSRFToken, límites y protección frente a abuso. [Mail](backend/mail/README.md) mantiene envíos de producto e idempotencia. El IAM configura su correo independientemente. **F5-04, F6-03, F6-04** |
| [Angular](frontend/app/src/app/core/interceptors/auth.interceptor.ts) | Actualmente bearer, X-Tenant-ID y reintento de refresh en 401. Mantener ApiResponse/ApiError y almacenamiento heredado solo para sesiones antiguas. Adaptar guards, perfil, administración, selector y mocks visuales. **F6-02** |
| [Operational](backend/operational/app/core/security.py) y [Agent](backend/agent/app/core/security.py) | Hoy verifican RS256, tenant y revocación Redis. El contexto incluye user_id/sub, roles y permisos, y Operational usa membership_id y subscription. El proveedor externo no tiene que emitirlos. Worker conserva outbox, consentimiento y HITL. **F3-02, F6-01** |
| [Compose](deploy/compose/backend.yml), [smoke](deploy/bootstrap/smoke.py) y [CI](.github/workflows/validate.yml) | Dependencias en esquema auth_, Redis, PEM compartido de lectura, media, bootstrap, alias, healthchecks y URLs. El smoke llama a Django y extrae un enlace del log de Auth. Reemplazar esas comprobaciones y la cobertura de privacidad antes de retirar Django. **F9-03, F9-04** |
| Django Admin, `ensure_superuser` y rol de plataforma | Administración de plataforma propia en Operational, con MFA. Ser propietario de KronIAM no concede acceso a KronFlow. **F5-05** |

### Decisiones de arquitectura

Propuestas de este roadmap. Las marcadas con † necesitan la confirmación del propietario en F1-03.

| ID | Decisión | Motivo |
| --- | --- | --- |
| D1 | KronIAM es un producto externo. Se consume su imagen, OIDC, introspección, directorio, manifiesto y órdenes documentadas. Nunca su base de datos ni su HTML | Es lo único que su contrato mantiene |
| D2 | Los tokens de acceso son opacos y se validan por introspección. El emisor lo determina el canal o la configuración, no el aspecto del token | Contrato 1.0.0 |
| D3 | La persona es `(iss, sub)`. El correo es un dato de contacto y nunca vincula | El correo puede coincidir o cambiar de dueño |
| D4 † | **Una organización de KronIAM para KronFlow, no una por tenant.** El `organization` del token se compara con la esperada y no resuelve el tenant | Crear organizaciones y miembros no tiene API, el token lleva una sola y el registro abierto crea la cuenta en la inicial. Reconsiderar por cliente empresarial cuando exista API de escritura |
| D5 | Tenants, membresías, invitaciones, planes, roles y permisos quedan en Operational. Los `roles` de KronIAM no conceden nada | Son datos comerciales. El plan limita los permisos y cambia sin pasar por la identidad |
| D6 | Se mantiene el BFF de la tarea 23 para el navegador | Los tokens no llegan a Angular, une las dos audiencias y ya resolvió renovación, CSRF y varias pestañas. La alternativa, un cliente público en Angular, expone tokens a XSS |
| D7 | Introspección en cada petición, sin caché. Si F8-02 obliga a usarla, 30 segundos como máximo | KronIAM admite 60. El margen cubre el resto del camino hasta el límite de 60 segundos |
| D8 | Tres fronteras separadas: personas por KronIAM, servicios por `X-Internal-Token` y canales por clave de ingesta o firma | Una caída de KronIAM no debe parar WhatsApp, webhooks, worker ni campañas |
| D9 † | KronIAM tiene su propio SMTP. `backend/mail` conserva el correo del producto | KronIAM solo habla SMTP y Mail solo ofrece HTTP |
| D10 | Contraseñas, factores, sesiones, enlaces y claves de firma no se migran | KronIAM no los admite, y copiarlos ampliaría la exposición |

### Contrato objetivo y coexistencia

```mermaid
flowchart LR
  P[Persona en el CRM] -->|cookie opaca| BFF["BFF en /bff/"]
  P -->|acceso, MFA y salida| K[KronIAM 1.0.0]
  BFF -->|código, renovación y revocación| K
  BFF -->|token de Operational| O[Operational]
  BFF -->|token de Agent| A[Agent]
  O -->|introspección| K
  A -->|introspección| K
  A -->|contexto interno| O
  O -->|tenant, roles, plan| DB[("Administración y schemas de tenant")]
  C["WhatsApp, webhooks y formularios"] -->|clave de ingesta o firma| O
  O -->|X-Internal-Token| A
  O --> M[Mail]
```

Propuesta de integración mediante un backend para Angular (BFF) en el origen del CRM. No emite JWT de identidad. Redirige al proveedor por Authorization Code con PKCE S256, valida state, nonce, retorno exacto, firma del ID token, issuer, audiencia y tiempo. Guarda tokens cifrados del lado servidor y entrega una cookie de sesión opaca HttpOnly, Secure en HTTPS, SameSite y protección CSRF para mutaciones. El navegador nunca recibe secretos de cliente. Cambiar el contrato de almacenamiento solo tras aprobación de la transición.

El BFF presenta access tokens destinados a cada API. Ambos validadores exigen prueba de actividad y audiencia del recurso mediante introspección autenticada documentada. KronIAM 1.0.0 emite tokens de acceso opacos: se exige `active`, issuer, audiencia, sujeto, vigencia y organización esperada por introspección, sin deducir nada de su forma. Solo el ID Token es un JWT, y lo valida el BFF. Rechazar ID y refresh tokens como acceso. Si falta una audiencia válida para Agent, bloquear su acceso directo hasta disponer de un contrato compatible. No reenviar tokens de Operational a Agent.

Operational resuelve el vínculo único `(iss, sub) → actor_id` estable, la autoridad vigente y la membresía activa. Agent consulta el contexto por interfaz interna autenticada tras validar su token. Tratar X-Tenant-ID como selección, nunca como prueba. Verificar permisos, plan y runtime activo en servidor antes de aplicar `schema_translate_map`. Sin schema del cliente. Denegar ante vínculo ambiguo, revocación, proveedor o contexto indisponible. Mantener separadas las fronteras de ingesta y X-Internal-Token.

Migrar por persona en todos sus tenants. Estados `legacy → linking → external → blocked`, ya probados en la tarea 22. Mientras se vincula solo autoriza Auth. Exigir reautenticación reciente en ambos lados o recuperación supervisada con prueba de titularidad y auditoría. Nunca unir por correo. En una transacción exclusiva cambiar autoridad e incrementar generación, invalidar sesiones anteriores y exigir nueva entrada. Todos los caminos de acceso, renovación, reset, alta y vinculación consultan la autoridad vigente. Desactivar mecanismos heredados para cuentas cambiadas. Sin fallback al otro emisor ante error. Separar perfiles de validación y claves por configuración de confianza, sin descubrir URLs desde tokens. Mantener compatibilidad Flowkron solo en el perfil antiguo y sin emitir valores heredados.

**Regla de reversión R.** Detener altas y cortes, bloquear temporalmente al actor, revocar sesiones nuevas y antiguas, comprobar estado actual, bajas y MFA, incrementar generación y restablecer una sola autoridad mediante recuperación verificada y nueva autenticación. Si no puede garantizarse paridad, mantener el bloqueo y recuperar el proveedor. Nunca reactivar contraseñas obsoletas, restaurar revocaciones caducadas ni perder cambios posteriores al corte. Registrar decisiones sin tokens ni PII.

### Criterios obligatorios y dónde se validan

| Criterio | Condición verificable | Tareas |
| --- | --- | --- |
| Código con PKCE S256, `state`, `nonce`, issuer, firma y audiencia | Cada valor alterado se rechaza, con 1.0.0 | F2-03, F3-03 |
| Identidad por `(iss, sub)` | Un correo coincidente hostil no accede ni vincula | F4-01, F4-02 |
| Introspección, renovación, revocación y cierre | Token revocado inactivo en la petición siguiente. Renovación única entre pestañas y procesos | F2-03, F3-03 |
| Retirada de acceso en 60 segundos como máximo | Medido de extremo a extremo para suspensión, baja, rol, tenant y autoridad | F3-04, F8-01 |
| KronIAM no disponible | Las personas reciben 503 sin datos. Canales, worker y webhooks siguen | F3-02, F8-02 |
| MFA y permisos efectivos en backend | Sin segundo factor, una acción crítica se deniega en la API, no solo en Angular | F3-05 |
| Aislamiento multi-tenant | El tenant sale de la membresía. Ni `organization` ni `X-Tenant-ID` autorizan. `schema_translate_map` sin cambios | F4-03, F8-01 |
| Planes, suscripciones, onboarding y permisos del CRM | Paridad con Auth, sin diferencias | F4-04, F5-01 |
| WhatsApp, webhooks, correo, agentes, campañas, consentimiento y HITL | Mismos resultados antes, durante y después del corte | F5-03, F6-04, F7-02, F8-03 |
| Migración, copia y reversión | Ensayo cronometrado con conteos y huellas iguales | F2-04, F4-01, F8-04 |
| Retirada de residuos de Auth | Ninguna referencia activa a JWT heredados, claves, variables, endpoints o volúmenes | F9-03 a F9-05 |

### Fases y tareas

**Prioridad.** P0 protege datos, acceso o contratos. P1 habilita la adopción. P2 retira infraestructura.
**Estado.** `Hecha`, `En curso`, `Lista` (puede empezar), `Pendiente` (espera sus dependencias), `Decisión` (espera al propietario) o `Bloqueada`.
**Reglas comunes.** Un cambio por tarea, desactivado por defecto hasta F9. Solo datos sintéticos hasta F9-01. Una única autoridad por persona en todo momento. Cada tarea ejecuta la [validación proporcional](AGENTS.md#5-validación-proporcional-paridad-con-ci) y registra aquí su evidencia y el ensayo de su reversión. «R» es la [regla de reversión](#contrato-objetivo-y-coexistencia).

```mermaid
flowchart LR
  F1[F1 Diagnóstico] --> F2[F2 KronIAM 1.0.0]
  F2 --> F3[F3 OIDC y sesiones]
  F1 --> F5[F5 Desacoplar dominio]
  F3 --> F4[F4 Migrar datos]
  F5 --> F6[F6 Servicios y Angular]
  F3 --> F6
  F1 --> F7[F7 Identidades técnicas]
  F4 --> F8[F8 Validación]
  F6 --> F8
  F7 --> F8
  F8 --> F9[F9 Corte y retirada]
```

El orden exacto lo fijan las dependencias de cada tarea. F4-04 abrió la fase 5: F5-03 y F5-04 no dependen de KronIAM y pueden avanzar en paralelo con F2.

| Fase | Resultado | Puerta de salida |
| --- | --- | --- |
| F1 | Diagnóstico y decisiones | Decisiones † firmadas y uso real medido |
| F2 | KronIAM 1.0.0 reproducible, aislado y recuperable | Los ensayos 21 a 23 pasan con 1.0.0 |
| F3 | Acceso completo con OIDC, sin datos reales | Revocación en 60 segundos o menos y MFA exigido en las API |
| F4 | Personas vinculadas y administración en el producto | Paridad sin diferencias y cero vínculos por correo |
| F5 | El dominio comercial no necesita Auth | Ningún efecto de producto pasa por Django |
| F6 | CRM y landing funcionan sin rutas de Auth | Cero llamadas a Auth en el recorrido completo |
| F7 | Cada identidad técnica tiene dueño y destino | Cero credenciales de máquina de Auth en uso |
| F8 | Evidencia conjunta y ensayo general | Aprobación explícita del propietario |
| F9 | KronIAM es la única autoridad y Auth no existe | Instalación limpia, CI y smoke sin Auth |

#### Fase 1. Auditoría y diagnóstico

##### F1-01 · Diagnóstico con KronIAM 1.0.0

- **Prioridad y estado:** P0 · `Hecha` el 22 de diciembre de 2026
- **Objetivo y alcance:** Auditar Auth y sus consumidores, leer el contrato 1.0.0 y reevaluar los bloqueos. Solo documentación.
- **Dependencias:** Tareas 01 a 23.
- **Componentes:** `ARCHITECTURE.md`.
- **Riesgos y mitigación:** Tomar por probado lo documentado. Las tablas separan ambas cosas.
- **Aceptación:** Cada superficie de Auth tiene destino y cada brecha tiene tarea.
- **Pruebas:** Lectura del código en `e8b9212` y de la documentación en `v1.0.0`. Comprobación de enlaces.
- **Reversión:** Revertir el cambio de documentación.

##### F1-02 · Uso real por instalación

- **Prioridad y estado:** P0 · `En curso`. La orden está validada con datos sintéticos. Falta ejecutarla en cada instalación
- **Objetivo y alcance:** Medir, con recuentos y sin datos personales, qué usa cada instalación: personas activas, inactivas, sin correo verificado, con Google, con MFA y en varios tenants. También correos duplicados o erróneos, cuentas de servicio y claves de API usadas, y tokens *Flowkron* recientes.
- **Dependencias:** F1-01.
- **Componentes:** `backend/auth`, `deploy/bootstrap/iam_baseline.py`.
- **Riesgos y mitigación:** Exponer datos personales: el informe solo da totales y se ejecuta en la instalación del operador.
- **Aceptación:** Informe repetible. Consta el último uso de cada credencial de máquina y cuántas personas necesitan trato manual.
- **Pruebas:** Fixture sintético con cada caso. Dos ejecuciones iguales y sin escrituras.
- **Reversión:** No cambia datos. Retirar la orden.
- **Evidencia, 22 de diciembre de 2026:** la orden [`auth_usage_report`](backend/auth/README.md#informe-de-uso-antes-de-migrar) no escribe y solo da totales, más el identificador interno y el último uso de cada credencial. En PostgreSQL 18 corre en una transacción de solo lectura, que rechazó una escritura de prueba. [Seis pruebas](backend/auth/apps/security/test_usage_report.py) cubren cada caso, dos ejecuciones iguales y la ausencia de datos personales. Auth pasó 119 pruebas en SQLite, con una omitida por ser exclusiva de PostgreSQL. La referencia mantiene 70 rutas, 91 operaciones y 20 modelos, y suma esta orden.
- **Límite:** Auth no registra el uso de las claves de API, así que el informe no puede probar que estén sin usar. F7-01 debe confirmarlo con sus titulares.

##### F1-03 · Decisiones del propietario

- **Prioridad y estado:** P0 · `Decisión`
- **Objetivo y alcance:** Confirmar D4 y D9. Fijar dominio e issuer definitivos, instancia dedicada o compartida con otros productos, MFA obligatorio u opcional, registro abierto o no, proveedores externos, y objetivos de disponibilidad, pérdida (RPO) y recuperación (RTO). Aceptar o no los riesgos B9 y B10.
- **Dependencias:** F1-01. F1-02 para dimensionar.
- **Componentes:** Gobierno, `RELEASE_READINESS.md`.
- **Riesgos y mitigación:** Elegir un issuer provisional obligaría a migrar clientes y perder passkeys (B13): sin decisión no hay personas reales. En una instancia compartida, el registro abierto da entrada a todas las aplicaciones de la organización inicial.
- **Aceptación:** Cada decisión queda anotada aquí con fecha, responsable y motivo.
- **Pruebas:** Revisión de coherencia con F2 a F9.
- **Reversión:** Se puede revisar libremente hasta F9-01.

#### Fase 2. KronIAM 1.0.0 como microservicio

##### F2-01 · Laboratorio con la imagen 1.0.0

- **Prioridad y estado:** P0 · `Lista`
- **Objetivo y alcance:** Pasar el perfil de laboratorio de `0.5.0.dev2` a `1.0.0`, por etiqueta y digest, con volumen nuevo. Sigue siendo opcional y ajeno al stack normal.
- **Dependencias:** F1-01. Autorización para descargar la imagen.
- **Componentes:** `deploy/compose/kroniam-lab.yml`, `deploy/bootstrap/oidc-lab`, `validate.yml`.
- **Riesgos y mitigación:** Reutilizar datos de desarrollo: volumen distinto y sin migrar. Imagen sin firma: comprobar digest, commit OCI `7d62434` y SBOM.
- **Aceptación:** `/health/live` y `/health/ready` responden 200. La instalación se completa con las órdenes documentadas (`setup-code`, `create-owner`). Los Compose normal y demo no cambian.
- **Pruebas:** `config --quiet` de los tres Compose, arranque, reinicio y smoke estándar y demo sin el perfil.
- **Reversión:** Volver al digest de dev2 con su volumen.

##### F2-02 · Topología de servicio

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Definir KronIAM como microservicio de KronFlow con perfil de producción: PostgreSQL propio, TLS en el proxy, secretos en archivos, sistema de solo lectura, dirección interna y mantenimiento diario. Admitir también un KronIAM remoto.
- **Dependencias:** F2-01, F1-03.
- **Componentes:** `deploy/compose`, `deploy/bootstrap/initialize.py`, configuración del BFF y de las API.
- **Riesgos y mitigación:** Compartir base o red ampliaría un compromiso: base, credenciales y red propias. Por HTTP interno los tokens viajan sin cifrar: admitirlo solo para el nombre configurado en una red privada, o usar TLS (K4). Sin `KRONIAM_TRUSTED_PROXIES`, los límites de acceso contarían a todos como un cliente.
- **Aceptación:** Navegador y servicios ven el mismo issuer. PostgreSQL y el puerto interno no se publican. KronFlow arranca y atiende canales aunque KronIAM esté apagado.
- **Pruebas:** Topología local y remota con TLS. Intento de acceso desde redes no autorizadas. Perfil de producción que rechaza HTTP y SQLite.
- **Reversión:** Retirar el servicio y conservar su volumen. Auth no cambia.

##### F2-03 · Contrato verificado con 1.0.0

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Repetir con 1.0.0 los ensayos de las tareas 21, 22 y 23, y añadir lo nuevo: salida por `POST`, claim `organization`, `amr` y `acr`, y políticas de acceso.
- **Dependencias:** F2-01.
- **Componentes:** `deploy/bootstrap/oidc-lab`, CI `oidc-lab`.
- **Riesgos y mitigación:** Dar por buenas las pruebas de dev2. Un fallo del proveedor se anota y se comunica: no se compensa con interfaces internas.
- **Aceptación:** Pasan todas las comprobaciones de `run.py`, `run_apis.py` y `run_bff.py`. Cada fila «dev2» de la tabla de capacidades cambia a «1.0.0» o abre una brecha.
- **Pruebas:** Los tres ejecutores en local y en CI, con casos negativos de issuer, audiencia, firma, `state`, `nonce` y PKCE.
- **Reversión:** Mantener dev2 en CI hasta que 1.0.0 pase completo.

##### F2-04 · Copia, restauración y actualización

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Operar KronIAM: copia de PostgreSQL y de sus claves, restauración aislada, paso a una versión posterior, rotación de la clave de firma y recuperación del propietario.
- **Dependencias:** F2-02.
- **Componentes:** `deploy/README.md`, tareas del operador.
- **Riesgos y mitigación:** La copia de PostgreSQL y las claves salen sin cifrar: cifrarlas y guardar la clave maestra aparte. Restaurar recupera bajas y claves filtradas: reaplicar el diario y rotar.
- **Aceptación:** Restauración dentro del RTO de F1-03, mismo `sub`, mismos clientes y ninguna sesión previa válida.
- **Pruebas:** Ensayo cronometrado en volumen y base nuevos, con baja posterior a la copia y clave comprometida.
- **Reversión:** Restaurar la copia con la versión anterior. KronIAM no ofrece migraciones inversas.

#### Fase 3. OpenID Connect, sesiones y tokens

##### F3-01 · Registro declarativo de clientes

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Registrar KronFlow con manifiestos repetibles: una aplicación y un recurso para Operational, otra para Agent, un cliente web del BFF en cada una y un cliente de introspección por API.
- **Dependencias:** F2-03, F1-03.
- **Componentes:** `deploy/bootstrap`, secretos del operador.
- **Riesgos y mitigación:** Un secreto compartido uniría audiencias: uno por cliente, en archivo y rotable. Retornos exactos, sin comodines.
- **Aceptación:** Repetir el manifiesto responde sin cambios. Un cliente no puede introspeccionar el recurso de otro. Rotar un secreto no corta sesiones más allá de lo medido.
- **Pruebas:** Alta, repetición, rotación, retorno alterado y audiencia cruzada.
- **Reversión:** Desactivar los clientes. No afecta a Auth.

##### F3-02 · Validación en Operational y Agent

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Llevar el perfil de la tarea 22 a calidad de producción. Elegir emisor por canal o configuración (K1), comprobar `organization` esperada y separar «token inválido» de «proveedor caído» (K5).
- **Dependencias:** F2-02, F2-03.
- **Componentes:** `external_identity.py` y `security.py` en `backend/operational` y `backend/agent`.
- **Riesgos y mitigación:** Probar un emisor tras fallar el otro abriría un desvío: nunca hay segundo intento. Un cambio de forma del token no debe afectar.
- **Aceptación:** 401 ante token inactivo, de otra audiencia, ID token o renovación. 503 sin datos si falta KronIAM o el contexto. Un token opaco con puntos se valida igual.
- **Pruebas:** Unitarias con respuestas malformadas, lentas y truncadas. Ensayo HTTP con ambos emisores. Archivo idéntico en ambas API.
- **Reversión:** Desactivar el perfil. Después de F9-01, aplicar R.

##### F3-03 · BFF listo para producción

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Completar la tarea 23: proceso en Compose, límite de peticiones en `/bff/login`, cookies `__Host-` probadas con TLS, conservar `acr`, `amr` y `auth_time`, y sesión limitada para quien aún no tiene empresa (K3).
- **Dependencias:** F3-01, F3-02.
- **Componentes:** `identity_bff.py`, `bff_oidc.py`, `bff_store.py`, `nginx.conf`, `deploy/compose`.
- **Riesgos y mitigación:** La sesión sin tenant podría dar más de lo debido: solo permite crear empresa, aceptar invitación o salir. Perder Redis cierra sesiones, sin alternativa insegura.
- **Aceptación:** Entrada, renovación única, cambio de tenant y salida por HTTPS. Sin tokens en el navegador ni en los registros. Una persona sin empresa solo alcanza esas tres acciones.
- **Pruebas:** Recorrido de la tarea 23 con TLS, dos procesos y varias personas. CSRF, repetición, retorno malicioso y agotamiento del límite.
- **Reversión:** Publicar Angular sin `BFF_PUBLIC_PATH` y cerrar las sesiones del BFF.

##### F3-04 · Retirada de acceso en 60 segundos

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Garantizar y medir el límite para suspensión o baja en KronIAM, membresía, rol, plan, tenant, salida global y cambio de autoridad. Cerrar también la sesión del navegador y las respuestas largas (K6).
- **Dependencias:** F3-02, F3-03.
- **Componentes:** BFF, Operational, Agent, Angular.
- **Riesgos y mitigación:** KronIAM no avisa (B2, B4): el BFF vuelve a comprobar cada sesión activa antes de 60 segundos. Más consultas cargan al proveedor: medir en F8-02.
- **Aceptación:** En cada caso, ningún dato nuevo pasados 60 segundos y sesión cerrada en ese plazo, también en una pestaña inactiva y en una descarga en curso.
- **Pruebas:** Prueba cronometrada por caso con reloj monotónico, dos pestañas y dos procesos. Informa del peor valor, no de la media.
- **Reversión:** Volver a comprobar en cada petición, sin caché.

##### F3-05 · MFA y autenticación reciente

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Mantener el MFA que Auth exige hoy en acciones críticas y de plataforma (K2). El BFF guarda en servidor cómo y cuándo entró la persona, y las API lo consultan por la frontera interna.
- **Dependencias:** F3-03, F1-03.
- **Componentes:** BFF, contexto de identidad, permisos de Operational, Angular.
- **Riesgos y mitigación:** La introspección no da `acr` (B3) y `acr_values` no obliga: se comprueba el `acr` recibido. Nunca se acepta una cabecera del navegador. La política de segundo factor de la organización es una segunda barrera.
- **Aceptación:** Con `acr` 1 la acción crítica devuelve un error propio y ofrece volver a entrar. Con `acr` 2 y acceso reciente, se permite. Una llamada directa a la API sin esa prueba se deniega.
- **Pruebas:** Matriz acción por nivel. TOTP, código de recuperación y passkey. `acr` ausente o falsificado y acceso antiguo.
- **Reversión:** Bloquear las acciones críticas para sesiones de KronIAM.

#### Fase 4. Migración de personas, organizaciones y permisos

##### F4-01 · Importación de personas

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Exportar de Auth el identificador, correo, nombre, estado y `google_subject`, e importarlos con `kroniam import-users`. Guardar la correspondencia entre `user_id` y `sub` como vínculo preparado, sin dar acceso.
- **Dependencias:** F1-02, F2-04, F3-01, F4-04.
- **Componentes:** Exportador en `backend/auth`, mapa de actores en `backend/operational`.
- **Riesgos y mitigación:** Un correo ya existente en KronIAM es conflicto y se resuelve a mano, nunca se une. El archivo contiene datos personales: cifrado, con caducidad y borrado. Corregir correos antes (B8).
- **Aceptación:** El ensayo no escribe. Dos importaciones dan los mismos `sub`. Recuentos iguales por estado. Los suspendidos siguen suspendidos. Ninguna contraseña, factor ni rol en el archivo.
- **Pruebas:** Duplicados, bajas, Google, correo coincidente hostil, archivo alterado e interrupción.
- **Reversión:** Restaurar la copia de KronIAM previa y descartar los vínculos preparados. Auth no cambia.

##### F4-02 · Activación, vínculo y factores

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Llevar a cada persona a su cuenta de KronIAM: enlace de contraseña, verificación de correo, Google y reinscripción de MFA. El vínculo pasa a `linking` y solo cambia de autoridad con prueba de titularidad. Continúa la antigua tarea 24.
- **Dependencias:** F4-01, F3-05. F1-03 para el correo y los proveedores.
- **Componentes:** Mapa de actores, BFF, Angular, guía de soporte.
- **Riesgos y mitigación:** Toma de cuenta: exigir acceso reciente en Auth y en KronIAM, o recuperación supervisada y auditada. Coste manual (B7): lotes pequeños y comprobar si la recuperación por correo activa a importados. Nadie pierde MFA: quien lo tenía no pasa sin él.
- **Aceptación:** Cada actor tiene un único `(iss, sub)`. Un correo coincidente hostil no vincula. Hay salida probada para factor perdido, buzón perdido, persona suspendida y persona en varios tenants.
- **Pruebas:** Esos casos con SMTP simulado y Google simulado, y después con cuentas de prueba autorizadas.
- **Reversión:** Cancelar vínculos en `linking`. Auth sigue siendo la autoridad.

##### F4-03 · Organización y tenants

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Aplicar D4: una organización de KronIAM para KronFlow y correspondencia explícita en configuración. Documentar qué cambiaría para dar una organización propia a un cliente empresarial.
- **Dependencias:** F1-03, F3-02, F4-04.
- **Componentes:** Contexto de identidad, configuración de las API.
- **Riesgos y mitigación:** Confundir organización con tenant cruzaría datos de clientes. El tenant sale siempre de la membresía activa y nunca se guarda el UUID de la organización como `tenant_id`.
- **Aceptación:** Con otra `organization`, 403. Con la esperada y sin membresía, 403. Cambiar de tenant no exige otro acceso. Suspender la organización corta a todos en 60 segundos.
- **Pruebas:** Aislamiento A/B en ambas API, organización ajena, ausente y suspendida, y `X-Tenant-ID` manipulado.
- **Reversión:** Desactivar el perfil externo.

##### F4-04 · Membresías, roles y permisos en el producto

- **Prioridad y estado:** P0 · `Hecha` en laboratorio. Desactivada por defecto: Auth sigue siendo el escritor hasta la fase 9
- **Objetivo y alcance:** Convertir los pilotos 11, 12 y 22 en el almacén definitivo de actores, vínculos, tenants, membresías, roles y permisos en Operational, con escrituras por fila y migraciones propias, fuera de los schemas de tenant.
- **Dependencias:** Tareas 11, 12 y 22. No depende de KronIAM.
- **Componentes:** `admin_snapshot.py`, `admin_writer.py`, `identity_authority.py`, `admin_facade.py` en Auth.
- **Riesgos y mitigación:** Dos escritores: barrera y revisión única, como en la tarea 12. El bloqueo global y la copia completa no escalan (K7). No alterar `v3–v22`.
- **Aceptación:** Mismos ID. Cero diferencias de permisos efectivos frente a Auth. Retirar un rol rige en la petición siguiente. Siempre queda un propietario por tenant.
- **Pruebas:** Comparación en sombra, concurrencia, interrupción, volumen definido con F1-02 y matriz de actualización.
- **Reversión:** Congelar, conciliar el delta inverso y devolver la escritura a Auth.
- **Resultado:** schema `product_admin` con [migraciones propias](backend/operational/app/services/admin_migrations.py) y [escritor por filas](backend/operational/app/services/admin_writer.py). Cada cambio compara la versión anterior de sus filas y reserva solo sus tenants y personas. La [fachada de Auth](backend/auth/apps/tenants/admin_facade.py) ya no copia ni compara todo en cada petición.
- **Evidencia, 22 de diciembre de 2026:**
  - El [ensayo de corte](deploy/bootstrap/admin_cutover_smoke.py) terminó con paridad completa en ida y vuelta. Cubre pérdida de respuesta, confirmación perdida, un tenant lento que no frena a otro, dos propietarios que se degradan a la vez, alta de empresa, purga y borrado de una persona.
  - Las variantes de privacidad y contacto y los laboratorios de [APIs](deploy/bootstrap/oidc-lab/apis_smoke.py) y de [navegador](deploy/bootstrap/oidc-lab/bff_smoke.py) con dev2 siguen pasando sobre el nuevo almacén.
  - Volumen sintético en un portátil, con 1.000 tenants, 10.000 personas y 14.990 membresías, una empresa con unas 5.000: consulta de 10 ms y cambio confirmado de 27 ms de mediana en Operational, sin contar la red ni Auth. Quitar un permiso a un rol de esa empresa tardó 0,5 s. La comparación completa del operador, 2,2 s.
- **Límites:** el volumen se eligió sin medidas reales: repetir la prueba si F1-02 da cifras mayores. Compose no incluye el proceso privado. Las tablas de `product_admin` guardan correos de invitación y aún no figuran en el inventario de datos: añadirlas en F5-04 antes de usar datos reales.

#### Fase 5. Desacoplar el dominio comercial y operativo

##### F5-01 · Alta comercial, planes y suscripciones

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Separar crear una cuenta (KronIAM) de crear una empresa (KronFlow). Llevar a Operational el onboarding, los planes, los límites y el cambio de plan.
- **Dependencias:** F4-04, F3-03.
- **Componentes:** `tenants/onboarding`, `entitlements.py`, Operational, Angular.
- **Riesgos y mitigación:** El registro abierto da cuenta a cualquiera: sin empresa ni invitación no hay acceso a datos. Límite de altas por persona y por origen.
- **Aceptación:** Una persona nueva crea empresa y queda como `TENANT_OWNER` con runtime activo. Repetir no duplica. Plan y estado iguales a los de Auth para los tenants existentes.
- **Pruebas:** Alta completa, repetición, fallo a medias, plan suspendido y paridad de límites por plan.
- **Reversión:** Devolver el onboarding a la fachada de Auth.

##### F5-02 · Invitaciones y equipo

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Mantener las invitaciones de KronFlow, que dan membresía y rol. La persona crea o usa su cuenta de KronIAM y acepta dentro del CRM. No usar las invitaciones de KronIAM, que solo dan entrada a una organización.
- **Dependencias:** F4-04, F5-01.
- **Componentes:** Invitaciones y miembros, `backend/mail`, Angular.
- **Riesgos y mitigación:** Un enlace reenviado daría acceso a otra persona: exigir que el `email` verificado del ID Token coincida con el invitado, solo como condición de aceptación y no como vínculo. Si no está verificado, aprobación de quien invita.
- **Aceptación:** Un uso, con caducidad. Otra persona no puede aceptarla. Un segundo intento falla. Aceptar no cambia otras membresías.
- **Pruebas:** Con y sin cuenta previa, correo distinto o sin verificar, repetición, anulación y último propietario.
- **Reversión:** Pausar invitaciones y volver a la fachada de Auth.

##### F5-03 · Ciclo de vida y WhatsApp

- **Prioridad y estado:** P0 · `Lista`
- **Objetivo y alcance:** Activar de forma permanente la tarea 13: provisión, suspensión, rotación de ingesta, demo, purga y sesiones de Baileys coordinadas por Operational, con rutas propias en vez de la fachada de Django.
- **Dependencias:** F4-04.
- **Componentes:** `tenants/{id}/runtime`, `tenants/{id}/whatsapp`, Operational, worker, `backend/baileys`.
- **Riesgos y mitigación:** Duplicar efectos o cerrar sesiones de WhatsApp: claves idempotentes y cola durable. La purga es irreversible: conserva espera y autorización.
- **Aceptación:** Sin duplicados al reintentar. Las sesiones emparejadas siguen sin nuevo QR. La clave de ingesta no cambia salvo rotación pedida.
- **Pruebas:** Pruebas de la tarea 13, cambio de coordinador con sesión simulada activa y después cuenta autorizada.
- **Reversión:** Pausar, drenar y devolver la coordinación según el [procedimiento](backend/operational/README.md#pausa-y-reversión).

##### F5-04 · Contacto, privacidad y auditoría

- **Prioridad y estado:** P0 · `Lista`
- **Objetivo y alcance:** Activar de forma permanente las tareas 14 y 15 y conservar el histórico de auditoría de Auth. Coordinar los derechos de la persona entre los dos productos.
- **Dependencias:** F4-04.
- **Componentes:** `contact/*`, `me/export`, `me/erase`, avatares, `audit/`, retención, `compliance/data_inventory.yaml`.
- **Riesgos y mitigación:** KronIAM no avisa cuando alguien borra su cuenta (B2). Se detecta al fallar el acceso y con una conciliación periódica del directorio, que sí lee `client_credentials`. Que falte en el directorio abre un caso y nunca borra datos sola.
- **Aceptación:** Traslado por lotes sin el tope de 500 filas. Exportación con la parte de KronFlow y aviso de pedir la suya a KronIAM. Salir de un tenant no borra la identidad. Restaurar no resucita bajas.
- **Pruebas:** Ensayos 14 y 15 con volumen, baja en KronIAM, baja solo en KronFlow, directorio caído e inventario PII.
- **Reversión:** Pausar, conciliar y devolver según el [procedimiento](deploy/README.md#piloto-de-privacidad-de-producto).

##### F5-05 · Administración de plataforma

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Sustituir Django Admin y el superusuario: rol de plataforma propio en KronFlow, con MFA, para activar planes, suspender tenants, atender mensajes y revisar auditoría.
- **Dependencias:** F4-04, F3-05.
- **Componentes:** Django Admin, `ensure_superuser`, `IsPlatformAdminWithMfa`, Operational.
- **Riesgos y mitigación:** Equiparar propietario de KronIAM con administrador de KronFlow concentraría poder: son roles distintos. Quedarse sin administrador: orden local auditada para designar uno.
- **Aceptación:** Cada uso actual de Django Admin tiene sustituto o retirada justificada. Sin MFA se deniega. Ningún rol de KronIAM da acceso de plataforma.
- **Pruebas:** Matriz de permisos, primera instalación, último administrador y recuperación.
- **Reversión:** Mantener Django Admin hasta F9-03.

#### Fase 6. Servicios y aplicaciones Angular

##### F6-01 · Rutas del producto en Operational

- **Prioridad y estado:** P1 · `Pendiente`
- **Objetivo y alcance:** Publicar en Operational el reemplazo de las rutas de `tenants/`, `rbac/`, `audit/` y perfil que usa el CRM. Mantener `ApiResponse` y códigos de error, y documentar cualquier diferencia.
- **Dependencias:** F5-01 a F5-05.
- **Componentes:** `backend/operational`, OpenAPI, `iam_baseline.json`.
- **Riesgos y mitigación:** Romper clientes externos: las rutas de Auth siguen durante la convivencia y su retirada se anuncia. Un cambio incompatible requiere aprobación.
- **Aceptación:** Cada una de las 91 operaciones de Auth consta como sustituida, cubierta por KronIAM o retirada.
- **Pruebas:** Contratos por operación, permisos positivos y negativos, y aislamiento A/B.
- **Reversión:** Volver a dirigir el tráfico a Auth.

##### F6-02 · CRM Angular

- **Prioridad y estado:** P1 · `Pendiente`
- **Objetivo y alcance:** Dirigir entrada, alta, recuperación, MFA y contraseña a KronIAM. Conectar perfil, equipo, empresa y WhatsApp a Operational, hoy no disponibles en una sesión de KronIAM. Retirar al final formularios y almacenamiento heredados.
- **Dependencias:** F3-03 a F3-05, F6-01.
- **Componentes:** `frontend/app`: `auth-api.service.ts`, `tenant.service.ts`, interceptor, guards, login, ajustes, mocks visuales.
- **Riesgos y mitigación:** Perder trabajo al caducar la sesión: volver a la misma página. El acceso ocurre en páginas de KronIAM, con otra marca: explicarlo antes de salir.
- **Aceptación:** Todas las pantallas funcionan con sesión de KronIAM y con cada estado de `kronflow-state-view`. Ningún token en el navegador.
- **Pruebas:** Lint, unitarias, build, recorrido completo por rol, y axe en claro y oscuro.
- **Reversión:** Compilar sin `BFF_PUBLIC_PATH`: vuelve el acceso de Auth para quien siga en él.

##### F6-03 · Landing

- **Prioridad y estado:** P1 · `Pendiente`
- **Objetivo y alcance:** Dirigir contacto y derechos a Operational y revisar los enlaces de alta y acceso.
- **Dependencias:** F5-04.
- **Componentes:** `frontend/landing`, `nginx.conf`, `CONTACT_API_BASE_URL`.
- **Riesgos y mitigación:** Perder mensajes al cambiar: pausa breve con 503 y conciliación. Conservar CSRF, consentimiento y límites.
- **Aceptación:** Mensaje único, con recibo. CSRF inválido rechazado. Los textos solo describen lo que existe.
- **Pruebas:** Ensayo de la tarea 14 a través del Nginx real, lint, pruebas y build.
- **Reversión:** Restaurar la URL anterior y sincronizar el delta.

##### F6-04 · Correo de identidad y de producto

- **Prioridad y estado:** P1 · `Pendiente`
- **Objetivo y alcance:** Dejar en `backend/mail` invitaciones, avisos y campañas. Verificación y recuperación pasan al SMTP de KronIAM. Retirar la clave de remitente que usa Auth.
- **Dependencias:** F1-03, F5-02.
- **Componentes:** `backend/mail`, SMTP de KronIAM, plantillas.
- **Riesgos y mitigación:** Dos remitentes confunden y afectan a la entrega: SPF, DKIM y DMARC para ambos, y textos coherentes. KronIAM envía 5 mensajes por hora y dirección como máximo.
- **Aceptación:** Cada tipo de mensaje tiene un solo emisor. Un fallo del SMTP de KronIAM no detiene el correo del producto.
- **Pruebas:** Captura en servidor simulado y, después, cuenta autorizada. Idempotencia de Mail sin cambios.
- **Reversión:** Restaurar la clave de remitente de Auth.

#### Fase 7. Identidades técnicas e integraciones

##### F7-01 · Credenciales de máquina de Auth

- **Prioridad y estado:** P1 · `Pendiente`
- **Objetivo y alcance:** Retirar `client-credentials`, `introspect`, `service-accounts` y `api-keys`. Hoy no autentican ninguna petición en Operational ni Agent, y Auth [solo administra](backend/auth/README.md) sus claves de API.
- **Dependencias:** F1-02.
- **Componentes:** `backend/auth/apps/security`, `seed_iam_advanced`.
- **Riesgos y mitigación:** Un consumidor externo no visible en el repositorio: comprobar el último uso y avisar antes. Si aparece uno, usa las credenciales con alcance de Operational.
- **Aceptación:** Cero usos durante al menos 30 días de observación. Ninguna credencial activa. Ningún permiso `api_keys.manage` sin función.
- **Pruebas:** Búsqueda de consumidores, desactivación reversible en laboratorio y suites completas.
- **Reversión:** Reactivar la cuenta concreta con un secreto nuevo.

##### F7-02 · Comunicación entre servicios y canales

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Conservar `X-Internal-Token` y la ingesta fuera de KronIAM (D8). Sustituir la credencial interna compartida por una por par de servicios y retirar la de Auth.
- **Dependencias:** F5-03.
- **Componentes:** `/internal/*`, `initialize.py`, `kronflow-*-config`, Baileys, Meta, Twilio, Shopify, Mercado Pago.
- **Riesgos y mitigación:** Cortar canales al rotar: admitir la anterior y la nueva durante la ventana. No publicar rutas internas.
- **Aceptación:** La credencial de un par no sirve en otro. WhatsApp, webhooks, worker y campañas pasan sin KronIAM y sin Auth.
- **Pruebas:** Matriz origen por destino, rotación en marcha y firmas de webhook inválidas.
- **Reversión:** Restaurar la credencial anterior de ese par.

##### F7-03 · Agentes, MCP e integraciones con KronIAM

- **Prioridad y estado:** P2 · `Bloqueada` por B1
- **Objetivo y alcance:** Evaluar cuentas de servicio, agentes y MCP cuando KronIAM los publique en una versión estable. Hasta entonces, agentes IA, Tool Hub y MCP conservan sus credenciales y el control HITL de KronFlow.
- **Dependencias:** Publicación de E6 de KronIAM.
- **Componentes:** `backend/agent`, Tool Hub, MCP.
- **Riesgos y mitigación:** Usar `client_credentials` para otro fin que el directorio: KronIAM no lo admite y la introspección responde inactivo.
- **Aceptación:** Informe que compare lo publicado con las necesidades y decida adoptar o no. **No condiciona la retirada de Auth.**
- **Pruebas:** Prueba de concepto en laboratorio al publicarse.
- **Reversión:** No aplica: no cambia el producto.

#### Fase 8. Validación integral

##### F8-01 · Seguridad y aislamiento

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Revisar el conjunto con modelo de amenazas: sesión, tokens, vínculo, tenants, revocación, secretos y dependencias. Buscar una revisión externa del recorrido de acceso.
- **Dependencias:** F4-02, F4-03, F6-02, F7-02.
- **Componentes:** Todos los servicios, KronIAM, `SECURITY.md`, `compliance/`.
- **Riesgos y mitigación:** B10. Sin revisión externa, la aceptación del riesgo es explícita y consta en `RELEASE_READINESS.md`. Vigilar avisos y nuevas versiones de KronIAM: solo la última recibe correcciones.
- **Aceptación:** Ningún hallazgo crítico o alto abierto. Ningún cruce entre tenants. Límite de 60 segundos cumplido en todos los casos.
- **Pruebas:** Matriz de ataque: confusión de emisor, audiencia cruzada, repetición, CSRF, fijación, correo hostil, `schema_name` y tenant ajeno. Gitleaks, `pip-audit`, `npm audit` y análisis de la imagen.
- **Reversión:** No habilitar F9.

##### F8-02 · Rendimiento y disponibilidad

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Medir la introspección y el contexto en cada petición, con TLS y red, y el comportamiento ante caídas. Decidir con datos si hace falta caché (D7).
- **Dependencias:** F3-04, F2-02.
- **Componentes:** Operational, Agent, BFF, Redis, KronIAM.
- **Riesgos y mitigación:** Una réplica con 2 procesos de 8 hilos (B9, B12): puede saturarse. Límite de espera, corte rápido y reserva para canales. Más caché nunca a costa de los 60 segundos.
- **Aceptación:** Latencia y errores dentro de los umbrales de F1-03 con la carga de F1-02. Con KronIAM o Redis caídos, 503 rápido, canales activos y recuperación sin intervención.
- **Pruebas:** Carga creciente, caída y vuelta de cada pieza, respuesta lenta y renovación masiva simultánea.
- **Reversión:** Mantener a las personas en Auth.

##### F8-03 · Regresión funcional y accesibilidad

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Demostrar que el CRM hace lo mismo con KronIAM: bandeja, contactos, oportunidades, propuestas, campañas, consentimiento, HITL, WhatsApp, webhooks y correo.
- **Dependencias:** F6-01 a F6-04, F7-02.
- **Componentes:** Todos, `deploy/bootstrap/smoke.py`, `frontend/app/tests`.
- **Riesgos y mitigación:** Accesibilidad de páginas ajenas: KronIAM no declara conformidad WCAG ni las probó con lector de pantalla. Revisar el recorrido de acceso y comunicar los fallos.
- **Aceptación:** Suites completas sin nuevas exclusiones. Cero infracciones de axe en el CRM. Recorrido de acceso completo con teclado y lector de pantalla, con resultado anotado.
- **Pruebas:** CI completa, smoke estándar y demo con KronIAM, y recorrido manual por rol.
- **Reversión:** Corregir y repetir. No habilitar F9.

##### F8-04 · Ensayo general de corte y reversión

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Ejecutar F9 de principio a fin con datos sintéticos de volumen real: importar, activar, cortar por lotes, fallar a propósito, aplicar R y volver a cortar.
- **Dependencias:** F8-01 a F8-03, F2-04.
- **Componentes:** Todos, guía de operación en `deploy/README.md`.
- **Riesgos y mitigación:** Revertir después del corte puede perder altas o cambios de MFA: diario y conciliación. Si no hay paridad, mantener el bloqueo.
- **Aceptación:** Cero diferencias de permisos y cero datos perdidos. Tiempos dentro de RTO y RPO. Otra persona puede seguir la guía sin ayuda. El propietario aprueba F9 por escrito.
- **Pruebas:** Dos ensayos completos consecutivos, uno con caída de KronIAM durante un lote.
- **Reversión:** Es un entorno desechable: descartarlo.

#### Fase 9. Cambio de autoridad y retirada de Auth

##### F9-01 · Piloto autorizado

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Cambiar de autoridad a un grupo pequeño de personas completas, con todos sus tenants. Es el primer uso de datos reales.
- **Dependencias:** F8-04 y aprobación explícita.
- **Componentes:** Producción, soporte.
- **Riesgos y mitigación:** Fijar antes los umbrales de parada. No hay vuelta automática a Auth: solo R por persona.
- **Aceptación:** Durante el periodo acordado, cero accesos indebidos, cero pérdidas y métricas dentro de umbral. Cada persona entra solo por KronIAM.
- **Pruebas:** Seguimiento de errores, latencia, revocación y decisiones por emisor. Copia previa verificada.
- **Reversión:** Detener y aplicar R a las personas afectadas.

##### F9-02 · Ampliación y cierre de Auth como emisor

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Ampliar por lotes, dirigir las altas nuevas a KronIAM, resolver inactivos y excepciones, y dejar de emitir y renovar JWT. Cerrar la ventana *Flowkron*, prevista para el 31 de enero de 2027.
- **Dependencias:** F9-01, F4-02.
- **Componentes:** Auth, soporte, configuración de las API.
- **Riesgos y mitigación:** Personas olvidadas: todas acaban vinculadas o bloqueadas con recuperación. Clientes antiguos: medir uso antes de cerrar.
- **Aceptación:** Toda persona activa tiene autoridad `external`. Cero emisiones, renovaciones y usos de JWT durante 14 días, la vida de su renovación, más margen de reloj.
- **Pruebas:** Informe por lote, intento de acceso heredado y revisión de excepciones.
- **Reversión:** Congelar lotes y aplicar R solo a los afectados.

##### F9-03 · Arranque sin Auth

- **Prioridad y estado:** P1 · `Pendiente`
- **Objetivo y alcance:** Instalar y operar KronFlow con Auth apagado. Reescribir bootstrap, smoke, demo, healthchecks, dependencias de Compose y CI para KronIAM.
- **Dependencias:** F9-02, F5-05, F6-01 a F6-04, F7-01.
- **Componentes:** `deploy/`, `smoke.py`, `initialize.py`, `validate.yml`.
- **Riesgos y mitigación:** El smoke lee hoy un enlace en el registro de Django y Agent espera a `auth`. Sustituir la comprobación, no eliminarla.
- **Aceptación:** Instalación limpia estándar y demo, y con KronIAM remoto, sin Auth ni superusuario por defecto. Periodo de observación superado con Auth apagado.
- **Pruebas:** Smoke de ambos stacks, actualización desde la versión publicada y recuperación del administrador.
- **Reversión:** Arrancar el manifiesto anterior con la emisión de Auth bloqueada.

##### F9-04 · Retirada del código y la configuración

- **Prioridad y estado:** P2 · `Pendiente`
- **Objetivo y alcance:** Eliminar `backend/auth` y todo lo exclusivo: validación JWT y *Flowkron* en las API, marcadores de revocación, `/run/kronflow` de Auth, variables, alias, montajes, rutas y pantallas antiguas. Actualizar las invariantes 2 y 3 de `AGENTS.md`, documentos, inventario PII y CI. Publicar como versión mayor.
- **Dependencias:** F9-03 y aprobación del cambio incompatible.
- **Componentes:** Todo el repositorio.
- **Riesgos y mitigación:** Borrar algo compartido: Redis, Mail, credenciales internas y volúmenes aún usados se conservan. Reducir cobertura: cada prueba retirada consta con su sustituta.
- **Aceptación:** Búsqueda sin referencias activas a `JWT_*`, `jwt_public`, `jwt_revoked`, `flowkron`, `SIGNING_KEY_*`, `auth:8000` ni `backend/auth`, salvo historial. CI y smoke verdes.
- **Pruebas:** CI completa, instalación limpia, actualización y comprobación de enlaces.
- **Reversión:** Volver a la versión anterior con KronIAM como autoridad.

##### F9-05 · Destrucción de datos y claves de Auth

- **Prioridad y estado:** P2 · `Pendiente`
- **Objetivo y alcance:** Eliminar el schema `auth_`, los volúmenes `kronflow-jwt-keys`, `kronflow-jwt-public`, `kronflow-auth-media` y `kronflow-iam-config`, y las claves de firma, tras la retención legal.
- **Dependencias:** F9-04, fin de la ventana de reversión y aprobación explícita.
- **Componentes:** PostgreSQL, volúmenes, copias, Redis.
- **Riesgos y mitigación:** Es irreversible. Antes, comprobar que auditoría, avatares y pruebas de borrado están en su destino, y que ninguna copia vigente depende de las claves.
- **Aceptación:** Inventario sin dependencias, copia final autorizada y restaurable, y acta de destrucción sin datos personales.
- **Pruebas:** Restauración aislada y arranque completo sin los recursos retirados.
- **Reversión:** Posible solo antes de destruir. Después, únicamente restauración aislada de lo permitido.

**Validación por cambio.** Seguir [AGENTS.md](AGENTS.md) y [validate.yml](.github/workflows/validate.yml). En backend ejecutar Ruff y suites del servicio, checks Django mientras exista y generación OpenAPI de Operational. En ambas apps afectadas ejecutar lint, test y build, además de E2E. Validar ambos Compose con `config --quiet` y `.env.example`, smoke en proyectos desechables y gitleaks con redacción al cambiar secretos o historia. Mantener [RELEASE_READINESS.md](RELEASE_READINESS.md) como puerta de producción. Aprobar por separado cambios incompatibles, despliegues y destrucción.

### Trazabilidad con el plan anterior

Las tareas 01 a 23 conservan su número y su evidencia. Las pendientes se reparten así y dejan de usarse:

| Antes | Ahora | Cambio |
| --- | --- | --- |
| 24 · Identidad y soporte | F3-05, F4-01, F4-02, F5-04 | Separa importar, activar, MFA y privacidad |
| 25 · Integraciones | F7-01 a F7-03 | Ya no espera a E6 de KronIAM: Auth se retira sin sustituir sus credenciales de máquina |
| 31 · Ensayo y piloto | F8-04, F9-01 | Separa ensayo sintético y primer uso con datos reales |
| 32 · Ampliación | F9-02 | Añade el cierre de la ventana *Flowkron* |
| 41, 42 y 43 · Retirada | F9-03, F9-04, F9-05 | Mismo alcance |
| Pilotos 11 a 15, 22 y 23 | F3-02, F3-03, F4-04, F5-03, F5-04 | Lo validado en laboratorio pasa a calidad de producción, sin repetir el diseño |

Donde la evidencia histórica dice «no activar antes de la tarea 31», léase F9-01. «Tarea 24» equivale a F4-02 y «tarea 25» a F7-01.

### Historial: tareas 01 a 23

Evidencia conservada tal como se obtuvo, con las versiones de desarrollo de KronIAM. No acredita la 1.0.0. Los pilotos siguen desactivados por defecto.

| ID y responsable | Objetivo y cambio | Aceptación y validación esencial | Rollback |
| --- | --- | --- | --- |
| **0 · Línea base validada con datos sintéticos** | [Evidencias 01–03](#evidencias-de-fase-0) | | |
| 01 P0 · QA y Auth (inicio) | Congelar OpenAPI, rutas reales, claims, consumidores, comandos, roles y flujos opcionales por entorno. | Cada ruta tiene dueño, cliente y prueba positiva y negativa. Ejecutar suites actuales y smoke estándar y demo. | Descartar fixtures y conservar contratos vigentes. |
| 02 P0 · Datos (01) | Inventariar IDs, FK, históricos, archivos, cuentas inactivas y retención. Tomar copia cifrada y diario de cambios. | Restauración FK-15 aislada con conteos, integridad, hashes de medios y tombstones reconciliados. Medir tiempos y acordar límites de pérdida y recuperación. | Aislar copia fallida y repetir desde origen intacto. |
| 03 P0 · Plataforma (01) | Añadir perfil opcional con la referencia OCI anterior, sin build, puerto sugerido 127.0.0.1:8090 hacia 8000 y volumen exclusivo /data. | Probar instalación privada, /health/live, /health/ready, reinicio y restauración con datos sintéticos. Compose normal y demo arrancan sin depender del perfil. | Desactivar perfil conservando volumen aislado. |
| **1 · Extraer dominio con Auth vigente** | | | |
| 11 P0 · Operational (02) · [Validada en laboratorio](#evidencias-de-fase-1) | Crear tablas de administración propias y mapa de actores. Importador temporal por exportación versionada, reanudable, sin credenciales ni acceso cruzado a BD. | Dos ejecuciones producen los mismos IDs, relaciones y recuentos por tenant. Detectar huérfanos, duplicados y bajas. | Desactivar importador y aislar tablas nuevas. |
| 12 P0 · Producto (11) · [Validada en laboratorio](#tarea-12-corte-administrativo) | Mover membresías, invitaciones, planes y RBAC tras fachada compatible. Comparar lecturas en sombra, pausar escrituras, aplicar delta y cambiar escritor único. | Cero diferencias de permisos y planes. Probar último administrador, invitación repetida, cambio de tenant y retirada inmediata de rol. | Congelar, reconciliar delta inverso y devolver escritura a Auth. |
| 13 P0 · Operational (12) · [Validada en laboratorio](#tarea-13-ciclo-de-vida) | Transferir tareas de provisión, suspensión, rotación, demo, Baileys y purga al módulo propio con outbox e idempotencia. | Reintentos sin duplicados, runtime y schema correctos. Probar matriz v3–v22, aislamiento A/B y operaciones suspendidas. | Pausar consumidor, conciliar trabajos y devolver coordinación sin repetir efectos. |
| 14 P0 · Landing y producto (11) · [Validada en laboratorio](#tarea-14-contacto-y-dsar) | Migrar contacto y DSAR con rutas compatibles y cambiar CONTACT_API_BASE_URL. | Conteos iguales, envío único, CSRF inválido rechazado, límites, correo y DSAR probados. | Pausar entradas, sincronizar delta y revertir proxy y URL. |
| 15 P0 · Privacidad (12) · [Validada en laboratorio](#tarea-15-privacidad-de-producto) | Migrar preferencias, avatares, auditoría, exportación, anonimización y retención. Separar datos de cuenta y CRM. | Verificar inventario PII de CI, integridad de ficheros, acceso restringido y restauración sin resucitar borrados. | Revertir lecturas tras sincronizar cambios y reaplicar bajas. |
| **2 · Integración condicionada a publicación** | | | |
| 21 P0 · Plataforma y seguridad (03) · [Validada en laboratorio](#tarea-21-oidc-con-kroniam-dev2) | Elegir nueva imagen apta para el uso previsto. Configurar externamente issuer, clientes, recursos, redirecciones y secretos separados. Probar también proveedor remoto sin contenedor local. | E3 publicado y probado con biblioteca estándar, discovery, JWKS, PKCE, rotación, introspección, revocación y salida. Mismo issuer alcanzable por navegador y servicios. TLS remoto. | Retirar clientes de prueba y volver al laboratorio aislado. |
| 22 P0 · APIs (12,21) · [Validada en laboratorio](#tarea-22-validación-por-perfil-y-autoridad-única) | Implementar validación por perfil y resolución común de contexto en ambas APIs. Aplicar control de autoridad también a Auth. | Casos 401/403 para token incorrecto, audiencia cruzada, firma inválida, suspensión, Redis o introspección caídos y tenant ajeno. Probar rotación y compatibilidad legacy. | Desactivar perfil nuevo antes del piloto. Después aplicar R. |
| 23 P1 · BFF y Angular (22) · [Validada en laboratorio](#tarea-23-sesión-del-navegador-con-bff) | Añadir entrada, callback, sesión, renovación serializada, logout y cambio de tenant detrás de selector de cohorte. Mantener HttpClient y restringir cabeceras por origen. | E2E de varias pestañas, expiración, CSRF, replay, offline, salida global y retorno malicioso. Sin tokens externos en almacenamiento web ni logs. | Cerrar sesiones BFF y desactivar ruta nueva según R. |

#### Límites observados con las versiones de desarrollo

- Imagen oficial de [Docker Hub](https://hub.docker.com/r/blandskron/kroniam/tags) fijada en [Compose de laboratorio](deploy/compose/kroniam-lab.yml) como `blandskron/kroniam:0.5.0.dev2@sha256:54cb363e46db7f017afe38f2a9e861ea31954a735308f3d4b0974c0d6006b387`. El pull confirmó el digest y la etiqueta OCI señaló la [revisión 809e197](https://github.com/Blandskron/KronIAM/tree/809e197b176a1c383aded2004f37e571d493ba46).
- En un contenedor sin red externa, con /data efímero y propietario sintético, live y ready devolvieron 200. El descubrimiento OIDC publicó issuer `http://localhost:8090`, PKCE S256 y extremos de autorización, token, userinfo, introspección, revocación y salida. JWKS devolvió una clave. El ensayo posterior figura en la [tarea 21](#tarea-21-oidc-con-kroniam-dev2).
- **Superado por la [tabla de 1.0.0](#kroniam-100-capacidades-y-brechas).** El [estado de esta revisión](https://github.com/Blandskron/KronIAM/blob/809e197b176a1c383aded2004f37e571d493ba46/docs/ESTADO.md) declara E3 y parte de E5, organizaciones y grupos. El [OpenAPI](https://github.com/Blandskron/KronIAM/blob/809e197b176a1c383aded2004f37e571d493ba46/docs/api/openapi-v1.json) contiene seis rutas de lectura para cuenta, personas, miembros de organización y auditoría. No demuestra escritura SCIM, exportación integral ni borrado por API. La revisión identifica correo como paquete sin publicar y Google y MFA como siguientes. No asumir equivalencia con Auth ni importar contraseñas, factores, sesiones o claves.

### Evidencias de fase 0

21 de diciembre de 2026. Base `658c839`, exportación de Git, cuentas ficticias y proyectos Docker separados. [Procedimiento repetible](deploy/README.md#ensayo-de-fase-0-de-kroniam). El ensayo no habilita el cambio de autoridad.

| Tarea | Resultado y evidencia de ejecución |
| --- | --- |
| 01 · Verificada | Django check sin incidencias y 104 pruebas OK. Operational registró 197 pruebas, una omitida y ningún fallo. Agent 91, Mail 69, Baileys 42, Angular CRM 59 y Landing 14 pasaron. Ruff pasó en el script nuevo. Las suites se ejecutaron en copias limpias con dependencias de prueba y claves sintéticas. |
| 02 · Verificada | Restauración de Auth y dos pruebas FK-15 de Operational dentro del objetivo acordado. Se descartaron las bases de prueba. |
| 03 · Verificada | Compose estándar, demo y laboratorio pasaron config --quiet. Sin perfil IAM, los dos stacks arrancaron y pasaron deploy/bootstrap/smoke.py. El demo `kfzerodemoa71` reutilizó las imágenes del build estándar con sus propios volúmenes y verificó login, administración, datos de tenant, simulación, contacto, rechazo de renovación y suspensión/reactivación. Ambos proyectos se desmontaron sin borrar volúmenes. |

**01 · Contratos.** El [inventario generado](deploy/bootstrap/iam_baseline.json) conserva la huella SHA-256 de OpenAPI (70 paths), 91 operaciones DRF, 13 campos del access token antes de firmar, 7 roles con permisos, 8 comandos y 20 modelos con columnas y relaciones. Cada operación indica dominio de destino, consumidor previsto y vista actual. El [ensayo](deploy/bootstrap/iam_baseline.py) resolvió las rutas con parámetros sintéticos, comprobó los métodos declarados y la ausencia de TRACE y contrastó una segunda generación con la referencia. Prueba HTTP de `auth/me/` anónima y autenticada. Son comprobaciones de contrato por ruta, no cobertura funcional individual de cada combinación de permisos. El generador advierte sobre SessionBoundJWTAuthentication y colisiones de nombres de enums. Conservar la matriz de rutas junto al esquema.

Cada operación pasó también una prueba de despacho DRF. El método esperado figura en Allow y TRACE se rechaza con 401, 403 o 405. El smoke estándar de `kfzeroa71` pasó sin superusuario, con registro, verificación, alta de workspace, rol propietario y lectura de datos de Operational. Ambos entornos mantienen RS256, issuer y audiencia actuales. Google, proveedores externos de correo y WhatsApp real quedan fuera de los ensayos sintéticos. La retención de auditoría y cuentas sigue bajo `run_iam_retention` y el [inventario de privacidad](compliance/data_inventory.yaml).

**02 · Datos verificados en laboratorio.** Objetivos acordados para el ensayo con diario disponible, cero cambios perdidos y recuperación en 900 segundos como máximo. En SQLite descartable, dos usuarios (uno inactivo), dos tenants, membresías, roles, permisos y sesión. Copia Fernet en memoria con clave efímera, comparación de filas por ID, comprobación de FK y SHA-256 de un avatar sintético vinculado a UserProfile. Baja posterior registrada en diario y aplicada dos veces. Cero diferencias, 0,047 s en la repetición. El ensayo descarta copia, clave y base al salir. No certifica el tiempo de una base de producción ni copia los archivos de usuarios.

Las dos [pruebas FK-15](backend/operational/tests/test_operational_restore.py) pasaron en 30,468 s en conjunto con PostgreSQL 17 descartable y Docker con `--init` (el primer intento sin init agotó el tiempo de cierre de pg_ctl). Validaron pg_dump cifrado y pg_restore, referencias, aislamiento de dos schemas, consentimiento, deduplicación y reaplicación de tombstones sin resurrección de PII. El tiempo incluye preparación y cierre. Los smoke usan PostgreSQL 18. Repetir con el motor y volumen de datos del entorno destino antes de un corte real.

**03 · Laboratorio.** [Perfil independiente](deploy/compose/kroniam-lab.yml) validado con Compose, imagen oficial fijada por digest, bind 127.0.0.1:8090, red y volumen propios. Proyecto `kfiamzeroa71` con propietario de prueba creado por CLI. Copia cifrada creada y comprobada por KronIAM. Tras reiniciar, live y ready devolvieron HTTP 200. Se detuvo el origen y se restauró en otro volumen. Coincidió el ID de instancia, ready devolvió 200 y la CLI rechazó una segunda inicialización. Destino detenido, proyecto desmontado sin borrar volúmenes y archivos de copia y contraseña de prueba retirados. Sin cambios en servicios ni configuración de Auth.

### Evidencias de fase 1

**11 · Administración en preparación, 21 de diciembre de 2026.** [Procedimiento y reversión](backend/operational/README.md#ensayo-administrativo-de-migración-tarea-11). La [exportación Django](deploy/bootstrap/export_admin_v1.py) genera `kronflow-admin/v1` con campos explícitos. El [importador de Operational](backend/operational/scripts/import_admin_v1.py) trabaja sin conexión al origen. Sus [tablas de preparación](backend/operational/app/services/admin_snapshot.py) tienen metadatos independientes, ocho tablas de datos y un manifiesto. Sin ejecución durante el arranque, sin cambios en Auth, JWT, runtime, schemas tenant ni consultas de autorización. El mapa conserva el ID de usuario como ID de actor y vincula únicamente al emisor canónico de Auth.

| Verificación | Resultado |
| --- | --- |
| Origen sintético | Django en SQLite en memoria, dos tenants, un usuario activo y otro inactivo. Se comprobó la exclusión de contraseña, nombre de usuario y hash de invitación. |
| Dos cargas consecutivas del mismo archivo | PostgreSQL 18 descartable, informes idénticos y comparación de todas las columnas por ID. Dos actores y 15 permisos globales. Por tenant, dos membresías (una revocada), una invitación, siete roles, dos asignaciones de rol y 33 relaciones rol-permiso. |
| Reanudación y errores | [Pruebas del importador](backend/operational/tests/test_admin_snapshot.py) con interrupción durante el segundo tenant, repetición desde el primero confirmado, duplicados, referencias inexistentes, claves ajenas, estados de baja, archivo cambiado y divergencia en destino. |
| Regresión | Ruff sin errores en los archivos nuevos y selección de CI en Operational. OpenAPI generado con 205 rutas. Suite de Operational con PostgreSQL 17 descartable, 202 pruebas en 374,018 s, 201 aprobadas y una omitida (benchmark opcional del inbox). Pasaron las cinco pruebas nuevas, incluida la FK compuesta que deniega asignar un rol de otro tenant directamente en SQL. |
| Reversión | La interrupción del segundo tenant revirtió sus escrituras y dejó intacto el primero. Reanudación y repetición sin diferencias. Se detuvo el PostgreSQL 18 descartable tras el ensayo. Ningún servicio depende del importador. |
| Límites | Ensayo de una copia completa, con fechas y referencias originales. El manifiesto no acepta una actualización incremental distinta. La reconciliación de deltas, el canje de invitaciones y el cambio de escritor quedan para la tarea 12. Auth sigue siendo la única autoridad. |

#### Tarea 12. Corte administrativo

**Piloto optativo validado el 21 de diciembre de 2026.** Auth conserva la identidad, las sesiones, MFA y la firma de JWT en todos los estados. La [fachada DRF](backend/auth/README.md#piloto-administrativo-de-la-tarea-12) mantiene el contrato del navegador y una proyección local. En product, el [escritor de Operational](backend/operational/README.md#escritor-administrativo-aislado) valida y aplica el delta administrativo con revisión exclusiva. La proyección se confirma solo tras aceptar la propuesta. El servicio privado no se monta en la aplicación pública. Sin configuración de piloto, Auth sigue siendo también el escritor administrativo.

| Evidencia del [ensayo aislado](deploy/bootstrap/admin_cutover_smoke.py) | Resultado |
| --- | --- |
| Dos clústeres PostgreSQL 17, Redis y HTTP interno en loopback, sin red externa | Comparación inicial idéntica. Una modificación en sombra produjo una discrepancia detectable. La barrera rechazó SQL ajeno a la fachada y la pausa devolvió 503 ante escritura. |
| Delta, cambio de escritor y pérdida de confirmación | Cero diferencias en filas, permisos y planes antes de activar product (revisión 3). Al simular pérdida de la respuesta después de preparar un cambio, el siguiente acceso compensó la operación y recuperó la igualdad (revisión 5). |
| Acceso e invitaciones | Se rechazó degradar al único TENANT_OWNER. Un JWT del primer tenant no permitió actuar en el segundo. Un nuevo login en el segundo sí permitió el acceso. El token anterior a la retirada del rol recibió 401. La invitación se aceptó una vez y el segundo intento recibió 400. |
| Plan y reversión | Se denegó el cambio de plan al propietario sin autoridad de plataforma. Con administrador y MFA simulados se aceptó pro. La proyección inversa conservó el plan, el rol reducido y la invitación consumida. Pausa en revisión 14, retorno a Auth en revisión 15 con igualdad completa y barrera retirada. |
| Regresión | Django check y 104 pruebas de Auth aprobadas. Operational generó 205 rutas públicas y registró 206 pruebas, 205 aprobadas y un benchmark opcional omitido. Agent pasó 92 pruebas. Ruff y configuración Compose estándar y demo sin errores. El [inventario](deploy/bootstrap/iam_baseline.json) añade el comando admin_writer y conserva las huellas previas de OpenAPI por plataforma, que difieren solo en prefijos de operationId y una etiqueta. |

**Límites del ensayo.** Transferencia completa para una instalación pequeña, con serialización global y dos copias de datos administrativos. El piloto requiere un destino exclusivo, red privada y revocación estricta. No se hizo un corte real ni se conectó KronIAM. El envío de correo y la provisión del runtime al cambiar de plan se simularon. La tarea 13 conserva la responsabilidad de trasladar estos efectos de runtime y probar sus reintentos.

#### Tarea 13. Ciclo de vida

**Piloto validado el 22 de diciembre de 2026, desactivado por defecto.** Auth conserva identidad, MFA, sesiones, JWT y la [fachada](backend/auth/README.md#fachada-de-ciclo-de-vida). Operational coordina las operaciones del producto. Los recibos SQL se confirman en la transacción del efecto. La cola de Baileys queda fuera de los schemas CRM para sobrevivir a una suspensión. No se requiere una función nueva de KronIAM.

| Evidencia reproducible | Resultado |
| --- | --- |
| [Pruebas del módulo](backend/operational/tests/test_tenant_lifecycle.py) en PostgreSQL 17 temporal | Seis casos. Dos provisiones concurrentes con la misma clave entregaron una sola clave de ingesta. Un fallo antes de confirmar revirtió el runtime y el recibo. Se rechazaron un schema entrante, un comando sin autorización y las mutaciones antiguas durante el piloto. |
| Demo, aislamiento y retención | Repetir la demo no duplicó la siembra. Suspender bloqueó inicio, rotación y demo. Se rechazó la purga anticipada. La purga sintética repetida eliminó solo A, conservó el schema B e impidió recrear A. La [fachada](backend/auth/apps/tenants/test_lifecycle.py) conservó el expediente ante un recibo de otro tenant. |
| Baileys simulado | Tras perder la respuesta de inicio, el worker consultó el estado sin repetir el POST. Una suspensión anuló un inicio pendiente. La pausa evitó despachos y al reanudar se emitió una sola desconexión. |
| [Ensayo HTTP](deploy/bootstrap/admin_cutover_smoke.py) sin red externa | Tres clústeres PostgreSQL, Redis y dos procesos Operational. En modo product, el plan pro creó el runtime activo. La rotación devolvió 200 sin caché y 409 al repetir. La reversión devolvió la administración a Auth con paridad en revisión 15. |
| Regresión | Operational ejecutó 212 pruebas, 211 aprobadas y una prueba opcional de volumen omitida. Pasaron la [matriz v3–v22](backend/operational/tests/test_tenant_upgrade_matrix.py), el inventario de datos y OpenAPI con 207 rutas. Auth pasó el chequeo Django y 107 pruebas. Ruff y Compose estándar y demo sin errores. |

**Límite y reversión.** El piloto exige conservar la misma clave entre reintentos. Las confirmaciones de Auth, Operational y el conector son independientes. Congelar entradas, pausar, conciliar recibos y drenar antes de devolver la coordinación según el [procedimiento operativo](backend/operational/README.md#pausa-y-reversión). Una purga física es irreversible. Sin datos reales, conexión a WhatsApp, despliegue de KronIAM ni cambio de autoridad.

#### Tarea 14. Contacto y DSAR

**Piloto optativo validado el 22 de diciembre de 2026.** Auth sigue siendo la única autoridad de identidad. La [fachada](backend/auth/README.md#piloto-de-contacto-y-dsar) conserva permisos de personal, rutas, consentimiento y CSRF. En modo product [Operational](backend/operational/README.md#contacto-de-la-landing) guarda las consultas fuera de los schemas CRM y ejecuta exportación, borrado y retención. El modo predeterminado sigue siendo auth. No se necesitan cambios en KronIAM.

| Evidencia | Resultado |
| --- | --- |
| [Ensayo HTTP de ida y vuelta](deploy/bootstrap/contact_cutover_smoke.py) con PostgreSQL 17 aislado | Dos filas transferidas con igualdad de campos. Una nueva solicitud repetida conservó el recibo. Se rechazaron cambios de contenido para la misma clave, falta de consentimiento, exceso de longitud y el sexto intento por minuto. Durante la pausa el alta devolvió 503. |
| Privacidad y reversión | Se rechazaron el acceso anónimo, el borrado sin permisos y la consulta interna sin autorización adicional. La exportación por correo devolvió dos filas sin IP ni agente de usuario. Retención retiró una y DSAR la otra. Al revertir se recuperó exclusivamente el mensaje ajeno a ambas bajas, con su ID original. |
| Landing y correo | Nginx 1.27 y Django en red interna descartable devolvieron 200 al pedir CSRF, 403 sin token y 201 con token. El [worker con transporte simulado](backend/operational/tests/test_landing.py) emitió un solo aviso ante duplicados y dejó una respuesta incierta para conciliación. No hubo correo real. |
| Regresión | Auth pasó 110 pruebas y la referencia de 70 rutas, 91 operaciones y 20 modelos. Operational pasó 212 pruebas con una de volumen opcional omitida, inventario PII y OpenAPI de 207 rutas. Landing pasó lint, 14 pruebas y build. Ruff y Compose estándar y demo conformes. |

**Límites.** El [procedimiento de pausa y retorno](deploy/README.md#traslado-de-contacto) requiere que el conjunto completo quepa en 500 filas y en el límite HTTP, también al volver. Antes de superar esa capacidad se requiere traslado por lotes. No hay cambio de escritor en una instalación real. El proxy de Compose comparte el límite por IP si no se configura una cadena de confianza. La edición administrativa de estados sigue disponible solo en el modo anterior.

#### Tarea 15. Privacidad de producto

**Piloto optativo validado el 22 de diciembre de 2026.** Auth continúa como única autoridad de identidad. La [fachada](backend/auth/README.md#privacidad-de-producto) mantiene las rutas, autorizaciones y una proyección local. En product, [Operational](backend/operational/README.md#privacidad-de-producto) conserva alias, teléfono de contacto, zona horaria, idioma, avatar WebP y auditoría de administración del producto. La auditoría de seguridad y las sesiones permanecen en Auth. No se cruzan credenciales, claves ni bases de datos con KronIAM.

| Evidencia | Resultado |
| --- | --- |
| [Ensayo aislado](deploy/bootstrap/privacy_cutover_smoke.py) con tres clústeres PostgreSQL, Redis y HTTP interno | Tres perfiles verificados. Pausa con 503 y exportación anónima con 401. Se actualizaron preferencias y avatar, se comparó SHA-256 de la imagen exportada y se comprobó igualdad de bytes al reconstruir el archivo. |
| Alcance y retención | Auditoría de otro tenant rechazada con 403. La vista autorizada omitió correo e IP y conservó la acción. Se retiró un evento sintético de 366 días. La baja del último propietario devolvió 409. La del miembro eliminó el avatar y desvinculó sus eventos. |
| [Restauración y fallos](backend/operational/tests/test_product_privacy.py) | Tras reintroducir un teléfono obsoleto se ejecutó la reversión dos veces. En ambas se verificaron dos perfiles supervivientes. La baja impidió reimportar los datos anteriores. Se rechazaron huellas incorrectas, revisiones obsoletas, campos de identidad y credenciales internas insuficientes. |
| Regresión | Auth pasó 110 pruebas. Operational ejecutó 216, con 215 aprobadas y una de volumen opcional omitida. Pasaron inventario PII, Ruff, OpenAPI de Operational con 207 rutas, referencia de Auth con 70 rutas, 91 operaciones y 20 modelos, y configuración Compose estándar, demo y laboratorio dev2. |

**Condiciones del retorno.** Seguir el [procedimiento de pausa, conciliación y reversión](deploy/README.md#piloto-de-privacidad-de-producto). La recuperación exige conservar el diario posterior al respaldo, verificar bajas de identidad y evitar reutilización de IDs. El ensayo introdujo datos antiguos deliberadamente en una base descartable. No certifica recuperación ante pérdida simultánea de ambos orígenes ni capacidad de producción.

#### Tarea 21. OIDC con KronIAM dev2

Ensayo del 2026-12-22 con `blandskron/kroniam:0.5.0.dev2` fijada por [digest](deploy/compose/kroniam-lab.yml). [Instrucciones y reversión](deploy/README.md#laboratorio-oidc-de-la-tarea-21) · [Ejecutor](deploy/bootstrap/oidc-lab/run.py) · [Cliente](deploy/bootstrap/oidc-lab/client.mjs) · [CI oidc-lab](.github/workflows/validate.yml).

| Prueba | Resultado observado |
| --- | --- |
| Registro externo | Dos manifiestos aplicados dos veces, tres credenciales independientes y dos recursos. Auth sigue como única autoridad del CRM. |
| Conectividad | Chromium y Node usaron el mismo issuer en cada topología, localhost por HTTP e id.example.test por HTTPS con confianza efímera. Un segundo consumidor con configuración externa completó el flujo sin iniciar ni administrar el proveedor. Se simuló el remoto en otra dirección del mismo motor Docker. Queda por comprobar la red de un host externo antes del piloto. |
| Código de autorización | openid-client y Chromium completaron login y consentimiento con PKCE S256, state, nonce, firma y audiencia. El servidor rechazó el verificador incorrecto y denegó la introspección cruzada entre recursos. |
| Sesiones | Refresh rotado, acceso revocado inactivo en introspección, refresh revocado rechazado y salida RP seguida de login_required sin interacción. |
| Claves | Discovery y JWKS válidos. Se observó solapamiento programado. Sin esperar las dos horas, se ensayó por separado el reemplazo inmediato en datos desechables, retirada de la clave anterior y verificación con la nueva tras redescubrimiento. |

La validación habilita el trabajo de integración posterior. No se habilitó confianza en tokens externos en las API reales. Para revertir, retirar el laboratorio y sus clientes sintéticos. No hay cambios de datos ni de claves de KronFlow que restaurar.

#### Tarea 22. Validación por perfil y autoridad única

**Piloto optativo validado el 22 de diciembre de 2026 con `blandskron/kroniam:0.5.0.dev2`, desactivado por defecto.** Auth sigue siendo la única autoridad del CRM. Compose no expone ninguna variable del perfil y una prueba lo comprueba. No se usaron datos, cuentas ni claves reales. [Instrucciones y reversión](deploy/README.md#laboratorio-de-apis-de-la-tarea-22) · [Ejecutor](deploy/bootstrap/oidc-lab/run_apis.py) · [Ensayo](deploy/bootstrap/oidc-lab/apis_smoke.py) · [CI oidc-lab](.github/workflows/validate.yml).

| Pieza | Decisión |
| --- | --- |
| [Perfil externo](backend/operational/app/core/external_identity.py), idéntico en Operational y Agent | Dev2 emite access tokens opacos. Cada API los valida por introspección con su propio cliente y exige `active`, emisor, audiencia exacta, sujeto y vigencia. Las URL salen de la configuración, nunca del token. Los JWT siguen el perfil de Auth. Un fallo no prueba el otro emisor. Sin caché, la revocación rige en la petición siguiente. |
| [Contexto común](backend/operational/app/services/identity_authority.py) | El proceso privado de la tarea 12 resuelve `(iss, sub) → actor_id`, autoridad y membresía activa. X-Tenant-ID solo selecciona. Roles, permisos y plan salen del producto. Se ignoran `roles` y `organization` del proveedor. |
| Autoridad por persona | Estados `legacy → linking → external → blocked`, con generación comparada en cada cambio y vínculo único. Los tokens anteriores al último corte no se recuperan. Los cambios de estado no tienen ruta HTTP. |
| [Control en Auth](backend/auth/apps/shared/authority.py) | Con `IDENTITY_AUTHORITY_ENFORCED`, una persona externa no puede usar tokens ni sesiones de Auth, entrar, renovar ni restablecer su contraseña. Sin respuesta de la autoridad, se deniega. |

| Prueba con dev2 real y HTTP entre servicios | Resultado observado |
| --- | --- |
| Antes del corte | Token de Auth 200 y token externo 403 en ambas API, también durante la vinculación. |
| Después del corte | Externo 200 y Auth 401 en ambas API para la misma persona. En Auth, acceso 401, entrada 403 y renovación 401. Otra persona siguió con Auth sin cambios. El token externo emitido antes del corte recibió 403. |
| Token incorrecto | 401 para audiencia cruzada entre Operational y Agent, ID token, refresh token, firma alterada y token desconocido. |
| Tenant | 403 para tenant ajeno, sin selección y con membresía suspendida. Al bajar el rol, Agent respondió 403 y Operational mantuvo la lectura. |
| Rotación y revocación | Acceso válido tras renovar y reemplazar la clave de firma. Un token revocado recibió 401 en la petición siguiente. Dev2 invalidó también su renovación. |
| Caídas | Sin Redis, token de Auth 401 y externo 200. Sin KronIAM, externo 401 y Auth 200. |
| Reversión R | Bloqueo de ambos emisores y vuelta a Auth. La sesión antigua siguió en 401 y solo sirvió una entrada nueva. |

**Regresión.** Operational ejecutó 233 pruebas, con 232 aprobadas y una de volumen opcional omitida. Auth pasó 113 y Agent 98. Se conservan 207 rutas en Operational y la referencia de Auth, sin migraciones nuevas. Se repitieron los ensayos de las tareas 12 a 15 y 21.

**Corrección en la tarea 12.** Cada cambio administrativo quedaba pendiente hasta la siguiente petición a Auth, lo que habría bloqueado a quien ya no lo usa. La [fachada](backend/auth/apps/tenants/admin_facade.py) confirma ahora tras el commit.

**Límites.** Laboratorio en un único motor Docker, por HTTP en loopback. Falta medir la latencia de introspección con carga. No cubre la vinculación con reautenticación (24) ni máquinas (25). El BFF se validó en la tarea 23. `auth/verify` solo comprueba firma y vigencia, igual que antes. No activar con datos reales antes de la tarea 31.

#### Tarea 23. Sesión del navegador con BFF

**Piloto optativo validado el 22 de diciembre de 2026 con `blandskron/kroniam:0.5.0.dev2`, desactivado por defecto.** Auth sigue siendo la única autoridad del CRM. Compose no incluye el proceso, la build normal de Angular no muestra la opción y una prueba comprueba ambas cosas. Solo se usaron datos sintéticos. [Instrucciones y reversión](deploy/README.md#sesión-del-navegador-de-la-tarea-23) · [Ejecutor](deploy/bootstrap/oidc-lab/run_bff.py) · [Recorrido](deploy/bootstrap/oidc-lab/bff.mjs) · [CI oidc-lab](.github/workflows/validate.yml).

| Pieza | Decisión |
| --- | --- |
| [Proceso BFF](backend/operational/app/identity_bff.py) | Se publica en `/bff/` del origen del CRM. Code con PKCE S256, state de un solo uso ligado al navegador, nonce y [validación completa del ID token](backend/operational/app/services/bff_oidc.py). Dev2 asigna un recurso por aplicación, así que encadena dos autorizaciones y exige el mismo sujeto. Cada API recibe solo su token. |
| [Sesión](backend/operational/app/services/bff_store.py) | Cookie opaca `HttpOnly`, `SameSite=Strict` y, con HTTPS, `Secure` con prefijo `__Host-`. Tokens cifrados en Redis. Una hora de inactividad y ocho como máximo. |
| Renovación | Un bloqueo por sesión y API la comparte entre pestañas y procesos. Se consulta la autoridad antes y después. Una salida simultánea no revive la sesión. |
| CSRF y proxy | Token por sesión en todas las llamadas, incluidas las lecturas, y control de origen. Listas cerradas de cabeceras, solo rutas `/api/v1` y ninguna redirección. |
| Cohorte | La build ofrece la entrada y el servidor decide: solo obtiene sesión quien tiene autoridad `external`. |
| [Angular](frontend/app/src/app/core/interceptors/auth.interceptor.ts) | Mantiene HttpClient. No guarda tokens ni tenant de KronIAM. Cada pestaña conserva su tenant y cambiarlo recarga la aplicación. Bearer, tenant y correlación ya no se envían a otros orígenes. |

| Prueba en Chromium con dev2, Angular y servicios reales | Resultado observado |
| --- | --- |
| Fuera de la cohorte | Entrada válida en KronIAM sin sesión en el CRM. |
| Retorno malicioso y replay | Un retorno externo termina en `/app/home`. Los dos callbacks repetidos no abrieron nada, ni en el mismo navegador ni en otro. |
| CSRF | 403 sin token. Una petición y un formulario desde otro sitio no cerraron la sesión. |
| Varias pestañas | Cuatro pestañas con los tokens vencidos, contra dos procesos: todos los tokens renovados, ningún 401 y una sola sesión. |
| Tenant | La pestaña que cambia usa el nuevo y las demás mantienen el suyo. |
| Offline y expiración | Sin red la sesión se conserva. Al expirar pide entrar y vuelve a la misma página. |
| Corte de autoridad | La sesión anterior al corte se cerró y solo sirvió una entrada nueva. |
| Salida global | Se cerraron la sesión del CRM, la otra pestaña y la de KronIAM. La cookie antigua recibió 401 y volver a entrar exigió contraseña. |
| Caída de KronIAM | 503 sin datos y sin cerrar la sesión. |
| Fugas | Ningún token en almacenamiento web, cookies, páginas ni respuestas. Ni tokens, códigos, correo o sujeto en Redis ni en los logs del BFF y Nginx. |

**Regresión.** Operational ejecutó 260 pruebas, 27 de ellas nuevas, con una de volumen opcional omitida. Una prueba de concurrencia agotó sus 15 segundos con el equipo saturado y pasó al repetir su módulo completo sin esa carga. Auth pasó 113, Agent 98 y Angular 68. Se conservan 207 rutas en Operational y la referencia de Auth, sin migraciones nuevas. Se repitieron los ensayos de las tareas 12 a 15, 21 y 22.

**Límites.** Un único motor Docker y HTTP en loopback: las cookies `Secure` con `__Host-` solo tienen prueba unitaria. Las funciones que sirve Auth, como perfil, MFA, equipo, empresa y WhatsApp, no están disponibles en una sesión de KronIAM. Falta un límite de peticiones en `/bff/login`, medir la latencia con carga y probar con varios usuarios. Tras un corte, las API deniegan al instante, pero la sesión antigua se cierra al recargar o renovar, en 10 minutos como máximo. No activar con datos reales antes de la tarea 31.

### Solicitudes para KronIAM

Para que las valore su propietario en el repositorio de KronIAM. Ninguna se da por hecha ni condiciona este plan, que tiene alternativa para todas. Las cinco solicitudes del plan anterior quedan así: OIDC, importación, factores y privacidad están documentadas en 1.0.0, y las identidades técnicas siguen en su etapa E6.

| Solicitud genérica | Brecha | Alternativa en este plan |
| --- | --- | --- |
| Aviso firmado de suspensión o baja, o salida por canal trasero | B2, B4 | Comprobación periódica y directorio (F3-04, F5-04) |
| `iat`, `auth_time` y `acr` en la introspección | B3 | El BFF los guarda desde el ID Token (F3-05) |
| Activación por lotes de personas importadas | B7 | Enlaces por lotes pequeños (F4-02) |
| Cambio de correo por la persona | B8 | Corregir antes de importar (F1-02) |
| Resultado de conformidad con 1.0.0 | B11 | Pruebas propias del flujo usado (F2-03) |
| Imagen firmada y con procedencia | B10 | Digest, commit OCI y SBOM (F2-01) |

KronIAM espera además un informe de integración de KronFlow (T1-18 de su [plan](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/13-roadmap.md)). Lo aporta F2-03.
