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

**Diagnóstico del 21 de diciembre de 2026, KronFlow `658c839`.** Actualización de imagen y piloto del 22 de diciembre de 2026. **Bloqueado el cambio de autoridad**. Se puede desacoplar el dominio y ensayar en laboratorio. Auth sigue siendo el único emisor operativo hasta cumplir las puertas de cada fase.

### Evidencia y límites

- Imagen oficial de [Docker Hub](https://hub.docker.com/r/blandskron/kroniam/tags) fijada en [Compose de laboratorio](deploy/compose/kroniam-lab.yml) como `blandskron/kroniam:0.5.0.dev2@sha256:54cb363e46db7f017afe38f2a9e861ea31954a735308f3d4b0974c0d6006b387`. El pull confirmó el digest y la etiqueta OCI señaló la [revisión 809e197](https://github.com/Blandskron/KronIAM/tree/809e197b176a1c383aded2004f37e571d493ba46).
- En un contenedor sin red externa, con /data efímero y propietario sintético, live y ready devolvieron 200. El descubrimiento OIDC publicó issuer `http://localhost:8090`, PKCE S256 y extremos de autorización, token, userinfo, introspección, revocación y salida. JWKS devolvió una clave. El ensayo posterior figura en la [tarea 21](#tarea-21-oidc-con-kroniam-dev2).
- El [estado de esta revisión](https://github.com/Blandskron/KronIAM/blob/809e197b176a1c383aded2004f37e571d493ba46/docs/ESTADO.md) declara E3 y parte de E5, organizaciones y grupos. El [OpenAPI](https://github.com/Blandskron/KronIAM/blob/809e197b176a1c383aded2004f37e571d493ba46/docs/api/openapi-v1.json) contiene seis rutas de lectura para cuenta, personas, miembros de organización y auditoría. No demuestra escritura SCIM, exportación integral ni borrado por API. La revisión identifica correo como paquete sin publicar y Google y MFA como siguientes. No asumir equivalencia con Auth ni importar contraseñas, factores, sesiones o claves.

### Inventario y destino

Rutas actuales relativas a `/api/v1/`. Las decisiones de destino describen la propuesta.

| Superficie actual | Destino y condición de paridad |
| --- | --- |
| [Auth](backend/auth/README.md) · `auth/options, signup, signup/complete, login, google, email/*, password/*, mfa/*` | KronIAM controla credenciales, verificación, recuperación, federación y factores. Dev2 cubre parte del ciclo. Separar el registro personal del onboarding comercial. Mantener los flujos habilitados hasta probar E4, incluidos códigos de recuperación. |
| `auth/refresh, verify, introspect, jwks, logout, logout-all`, `sessions/`, `security/signing-keys/` | KronIAM gestiona sesiones de identidad y claves propias. E3 y la validación en las API están probadas en laboratorio ([tarea 22](#tarea-22-validación-por-perfil-y-autoridad-única)), sin habilitar. KronFlow conserva invalidación de acceso al producto. No transferir SigningKey, UserSession, refresh, enlaces de verificación/reset ni semillas MFA. |
| `auth/me, profile, profile/avatar, me/export, me/erase`, `audit/` | Identidad personal y auditoría IAM en el proveedor. Preferencias CRM, medios de UserProfile, AuditLog histórico, derechos sobre datos del producto y evidencias de borrado en KronFlow. Coordinar solicitudes por ámbito sin borrar una identidad compartida al salir de un tenant. |
| [Tenants](backend/auth/apps/tenants/models.py) · `tenants/`, onboarding, invitaciones, perfil público de privacidad, `rbac/permissions, roles, membership-roles` | Módulo de administración de KronFlow en Operational. Preservar Tenant, plan, estado y referencias de suscripción, TenantMembership, TenantInvitation, TenantRole, Permission, RolePermission y MembershipRole. Una organización IAM no implica pertenencia a un tenant. |
| [Servicios de tenant](backend/auth/apps/tenants/services.py), TenantOperationalRuntime | Reconciliar con TenantRuntime de Operational. Trasladar provisión, ciclo de vida, rotación de ingesta, purga, semilla demo y gestión de sesión [Baileys](backend/baileys/README.md). Conservar contratos internos y efectos durables. |
| `auth/client-credentials`, `security/service-accounts, api-keys` | E6 para principales técnicos y credenciales universales. KronFlow conserva permisos, propietario, restricciones por tenant, claves de ingesta y firmas de canales. Inventariar uso efectivo de cada clave antes de decidir reemplazo. |
| [Landing](frontend/landing/README.md) · `contact/csrf, messages, messages/dsar` | ContactMessage, consentimiento, retención y atención de derechos pasan al producto. Conservar cookie CSRF, X-CSRFToken, límites y protección frente a abuso. [Mail](backend/mail/README.md) mantiene envíos de producto e idempotencia. El IAM configura su correo independientemente. |
| [Angular](frontend/app/src/app/core/interceptors/auth.interceptor.ts) | Actualmente bearer, X-Tenant-ID y reintento de refresh en 401. Mantener ApiResponse/ApiError y almacenamiento heredado solo para sesiones antiguas. Adaptar guards, perfil, administración, selector y mocks visuales. |
| [Operational](backend/operational/app/core/security.py) y [Agent](backend/agent/app/core/security.py) | Hoy verifican RS256, tenant y revocación Redis. El contexto incluye user_id/sub, roles y permisos, y Operational usa membership_id y subscription. El proveedor externo no tiene que emitirlos. Worker conserva outbox, consentimiento y HITL. |
| [Compose](deploy/compose/backend.yml), [smoke](deploy/bootstrap/smoke.py) y [CI](.github/workflows/validate.yml) | Dependencias en esquema auth_, Redis, PEM compartido de lectura, media, bootstrap, alias, healthchecks y URLs. El smoke llama a Django y extrae un enlace del log de Auth. Reemplazar esas comprobaciones y la cobertura de privacidad antes de retirar Django. |

### Contrato objetivo y coexistencia

Propuesta de integración mediante un backend para Angular (BFF) en el origen del CRM. No emite JWT de identidad. Redirige al proveedor por Authorization Code con PKCE S256, valida state, nonce, retorno exacto, firma del ID token, issuer, audiencia y tiempo. Guarda tokens cifrados del lado servidor y entrega una cookie de sesión opaca HttpOnly, Secure en HTTPS, SameSite y protección CSRF para mutaciones. El navegador nunca recibe secretos de cliente. Cambiar el contrato de almacenamiento solo tras aprobación de la transición.

El BFF presenta access tokens destinados a cada API. Ambos validadores exigen prueba de actividad y audiencia del recurso mediante introspección autenticada documentada. Para JWT comprobar además firma, algoritmo permitido, kid, emisor, vigencia y tipo según perfil publicado. Para opacos exigir metadatos equivalentes por introspección. Rechazar ID y refresh tokens como acceso. Si falta una audiencia válida para Agent, bloquear su acceso directo hasta disponer de un contrato compatible. No reenviar tokens de Operational a Agent.

Operational resuelve el vínculo único `(iss, sub) → actor_id` estable, la autoridad vigente y la membresía activa. Agent consulta el contexto por interfaz interna autenticada tras validar su token. Tratar X-Tenant-ID como selección, nunca como prueba. Verificar permisos, plan y runtime activo en servidor antes de aplicar `schema_translate_map`. Sin schema del cliente. Denegar ante vínculo ambiguo, revocación, proveedor o contexto indisponible. Mantener separadas las fronteras de ingesta y X-Internal-Token.

Migrar por persona en todos sus tenants. Estados propuestos `legacy → vinculando → externo`. Mientras se vincula solo autoriza Auth. Exigir reautenticación reciente en ambos lados o recuperación supervisada con prueba de titularidad y auditoría. Nunca unir por correo. En una transacción exclusiva cambiar autoridad e incrementar generación, invalidar sesiones anteriores y exigir nueva entrada. Todos los caminos de acceso, renovación, reset, alta y vinculación consultan la autoridad vigente. Desactivar mecanismos heredados para cuentas cambiadas. Sin fallback al otro emisor ante error. Separar perfiles de validación y claves por configuración de confianza, sin descubrir URLs desde tokens. Mantener compatibilidad Flowkron solo en el perfil antiguo y sin emitir valores heredados.

**Regla de reversión R.** Detener altas y cortes, bloquear temporalmente al actor, revocar sesiones nuevas y antiguas, comprobar estado actual, bajas y MFA, incrementar generación y restablecer una sola autoridad mediante recuperación verificada y nueva autenticación. Si no puede garantizarse paridad, mantener el bloqueo y recuperar el proveedor. Nunca reactivar contraseñas obsoletas, restaurar revocaciones caducadas ni perder cambios posteriores al corte. Registrar decisiones sin tokens ni PII.

### Fases y tareas

P0 protege datos y contratos, P1 habilita adopción, P2 retira infraestructura. Los IDs entre paréntesis son dependencias. Cada fila requiere evidencia de la prueba y del ensayo de reversión en un entorno descartable.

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
| 24 P0 · Identidad y soporte (15,23) | Probar alta, enlace, recuperación, correo, Google, MFA y privacidad contra versión publicada. Exigir reinscripción de factores antes del corte y tratamiento de cuentas sin acceso. | Probar correo coincidente hostil, factor perdido, usuario suspendido, cuenta multi-tenant y borrado parcial. Sin degradar garantías ni duplicar actores. | Cancelar vínculos pendientes y revocar autorizaciones de prueba. |
| 25 P1 · Integraciones (22) | Registrar máquinas con E6 publicado, mapear permisos y entregar credenciales nuevas por canal seguro. Cambiar un cliente por vez. | Probar client_credentials, expiración, revocación, scopes y audiencia. Cero acceso fuera del tenant. Canales y servicios internos pasan pruebas sin cambios de confianza. | Revocar credencial nueva y reprovisionar una única anterior con secreto nuevo. |
| **3 · Corte gradual** | | | |
| 31 P0 · Operaciones (13,14,24,25) | Ensayar corte y R con datos sintéticos, luego piloto autorizado de personas completas. Instrumentar errores, latencia, revocación y decisiones por proveedor. | Sin diferencias de autorización ni pérdida de datos. Probar caída de IAM, recuperación y bloqueo de tokens previos en ambas APIs. Acordar umbrales de disponibilidad antes del piloto. | Detener piloto ante cualquier acceso indebido, pérdida o umbral excedido y ejecutar R. |
| 32 P1 · Soporte y operaciones (31) | Ampliar por lotes, dirigir altas nuevas al IAM, resolver inactivos y excepciones, cerrar emisión y refresh antiguos. | Todo actor habilitado tiene vínculo probado. Inactivos bloqueados y recuperables. Cero clientes antiguos y cero uso durante la mayor vigencia residual de sesiones, tokens y enlaces más margen de reloj. | Congelar lotes y aplicar R solo a afectados, conciliando altas nuevas. |
| **4 · Retirada** | | | |
| 41 P2 · Plataforma y QA (32) | Ensayar arranque sin Auth. Sustituir bootstrap Django, smoke por logs, dependencias y healthchecks por instalación documentada y E2E externo. | Checkout limpio estándar y demo, perfil remoto, recuperación de propietario y pruebas de regresión completas sin Auth ni superusuario predeterminado. | Restaurar manifiesto anterior con emisor antiguo bloqueado. |
| 42 P2 · Mantenedores (41) | Retirar backend/auth, adaptadores legacy, jobs, dependencias exclusivas, alias, montajes, configuraciones, mocks y claves web obsoletas. Actualizar AGENTS, README, auditorías, CI y release gates. | Búsqueda de referencias activas vacía, cobertura equivalente de privacidad, CI y smoke verdes. Redis, Mail, claves internas y volúmenes aún usados intactos. | Revertir versión de aplicación e infraestructura conservando autoridad externa. |
| 43 P2 · Datos y seguridad (42) | Tras ventana de reversión, retención y aprobación explícita, retirar esquema auth_, claves, medios duplicados y marcadores exclusivos. | Inventario sin dependencias, copia restaurable autorizada, acta de destrucción y prueba final de recuperación sin Auth. | Cancelar antes de destruir. Después solo restauración aislada de datos permitidos. Destrucción de claves irreversible. |

**Validación por cambio.** Seguir [AGENTS.md](AGENTS.md) y [validate.yml](.github/workflows/validate.yml). En backend ejecutar Ruff y suites del servicio, checks Django mientras exista y generación OpenAPI de Operational. En ambas apps afectadas ejecutar lint, test y build, además de E2E. Validar ambos Compose con `config --quiet` y `.env.example`, smoke en proyectos desechables y gitleaks con redacción al cambiar secretos o historia. Mantener [RELEASE_READINESS.md](RELEASE_READINESS.md) como puerta de producción. Aprobar por separado cambios incompatibles, despliegues y destrucción.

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

### Mini-prompts independientes para KronIAM

Ejecutar cada solicitud en el repositorio de KronIAM. Una capacidad presente solo en desarrollo sigue pendiente para consumidores de la imagen publicada.

1. **Conformidad OIDC.** Lee AGENTS.md y contrasta dev2, código y evidencias de E3 ya publicado. Comprueba registro de clientes, PKCE S256, discovery, JWKS, rotación, audiencias por recurso, introspección autenticada, renovación, revocación y logout. Si falta cobertura, completa o planifica el primer bloque genérico pendiente. Entrega versión, contratos y pruebas positivas y negativas con dos APIs y cliente en Docker y remoto.
2. **Migración de personas.** Revisa AGENTS.md, versión publicada, alta administrativa y E8 T8-05. Comprueba si existe importación documentada e idempotente con identificador externo, resultados por registro, suspensión y activación segura sin trasladar secretos. Si falta, diseña o implementa el mínimo genérico según roadmap. Prueba reintentos, colisiones de correo, bajas y recuperación sin vinculación automática.
3. **Cuenta y factores.** Contrasta AGENTS.md, imagen y E4 con alta verificada, recuperación, TOTP obligatorio, códigos de respaldo de un uso, Google por sujeto estable y revocación global. Comprueba cómo demuestra una aplicación autenticación reciente y MFA. Para cada brecha indica tarea existente o incorpora una solución estándar genérica, con pruebas de pérdida de factor, replay y suspensión.
4. **Privacidad personal.** Revisa AGENTS.md, imagen, API de auditoría y T4-10. Verifica exportación, anonimización, sesiones revocadas y protección del último propietario. Completa o programa solo lo ausente para cualquier usuario de la instancia. Documenta límites de retención y prueba aislamiento entre cuentas.
5. **Identidades técnicas.** Consulta AGENTS.md, versión publicada y E6 T6-01 a T6-03. Comprueba client_credentials, claves de API, límites de audiencia y alcance, caducidad, rotación y revocación inmediata. Si hay brechas, sigue el bloque genérico correspondiente o propón la tarea faltante. Entrega ejemplos documentados y pruebas de denegación entre recursos.
