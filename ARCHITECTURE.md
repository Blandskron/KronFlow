# KronFlow architecture

> **KronFlow — Intelligent CRM** (*Smart conversations. Seamless automation.* · Open Source · By **BLANDSKRON**).

See the [Agents-First protocol](AGENTS.md) and [release readiness](RELEASE_READINESS.md) for current Community v2.0 (`tenant_schema_v22`) boundaries, invariants and verification.

**Current state:** [topology](#service-topology--monorepo-boundaries) · [contracts](#integration-contracts--service-boundaries). **Planned, in Spanish:** [target architecture](#arquitectura-objetivo) · [evolution roadmap](#roadmap-de-evolución) · [KronIAM migration](#roadmap-de-migración-a-kroniam).

## Service topology & monorepo boundaries

| Boundary | Directory & docs | Responsibilities |
| --- | --- | --- |
| Browser (CRM) | [frontend/app](frontend/app/README.md) | Angular 21 Zoneless SPA (`core/`, `layouts/`, `shared/`, `domains/<x>/{domain,application,data-access,features,ui}`): auth and tenant context, HITL inbox, contacts, opportunities pipeline, AI proposals review, campaigns, consolidated KPIs, privacy workflows, agent setup, company and team, administration of the installation. Only talks to the BFF |
| Browser (Landing) | [frontend/landing](frontend/landing/README.md) | Angular 21 Zoneless SPA: public portal that describes verified capabilities with real screenshots, and a CSRF-protected contact form |
| Design System | [frontend/design-system](frontend/design-system/DESIGN_SYSTEM.md) | `--kf-*` tokens (light/dark), base styles and shared Angular pieces, copied into both SPAs by `npm run ds:sync`; no runtime coupling between apps |
| Operational | [backend/operational](backend/operational/README.md) | FastAPI + PostgreSQL 18: companies, teams, roles, invitations, plans and the administration of the installation, tenant provisioning (`tenant_schema_v22`, repeatable `v3–v22`), durable action outbox + worker, consent ledger (ISO/IEC TS 27560), HITL control, opportunities, AI proposals, multi-agent platform, DAG workflows, Tool Hub + bidirectional MCP, webchat, Meta/Shopify/Mercado Pago/Twilio + outbound connectors, contact points/forms/credentials, domain events, campaigns/channels, KPIs, ARCOP-B privacy/retention/tombstones, subprocessor governance, hash-chained audit logs, security incidents (3h/72h SLAs), webhooks, private attachments and scheduling |
| Agent | [backend/agent](backend/agent/README.md) | FastAPI: channel-agnostic conversational runtime, business context extraction/RAG, simulation and optional Groq LLM calls |
| Email | [backend/mail](backend/mail/README.md) | FastAPI + Redis, for the email of the product: Bearer authentication, scoped sender keys, idempotency using Redis, delivery through Resend, and bounces and complaints handed to Operational |
| WhatsApp lab | [backend/baileys](backend/baileys/README.md) | Node/TypeScript: optional private QR pairing per tenant, consent-gated text ingestion with durable turn handoff, and idempotent human replies for the outbox worker |
| Identity provider | [KronIAM](deploy/compose/kroniam.yml) | External image `blandskron/kroniam:1.1.0`, started with the stack behind the gateway, with its own PostgreSQL, networks and SMTP. The only way for a person to enter. It knows nothing about companies, roles or plans |
| Browser session | [backend/bff](backend/bff/README.md) | FastAPI + Redis: opaque cookie, encrypted tokens and a proxy to Operational and Agent. No database |
| Gateway | [deploy/gateway](deploy/README.md#gateway) | Unprivileged NGINX, the single entry: TLS, one host per surface and a closed list of routes. No other KronFlow service publishes a port |
| Deployment | [deploy](deploy/README.md) | Modular Docker Compose stacks (`networks`, `infrastructure`, `bootstrap`, `backend`, `frontend`, `email`, `whatsapp`, `kroniam`, `bff`, `gateway`), credential init and smoke verification |

```mermaid
flowchart LR
  Browser --> Gateway[deploy/gateway :8443]
  Providers[Webhooks, webchat, forms, MCP] --> Gateway
  Gateway --> Landing[frontend/landing]
  Gateway --> CRM[frontend/app]
  Gateway -->|/bff/| BFF[backend/bff]
  Gateway --> KronIAM
  Gateway --> Operational[backend/operational]
  BFF -->|Sign-in and renewal| KronIAM
  BFF --> Operational
  BFF --> Agent[backend/agent]
  Operational -->|Introspection| KronIAM
  Agent -->|Introspection| KronIAM
  Operational -->|Outbox email| Mail[backend/mail]
  Mail --> Resend
  Resend -->|Signed webhook| Gateway
  Gateway --> Mail
  Mail -->|Bounces and complaints| Operational
  Mail --> Redis
  BFF -->|Encrypted sessions| Redis
  Agent -->|Context persistence| Operational
  Operational -->|Webchat turns| Agent
  Operational -->|Sessions and replies| Adapter[backend/baileys / WhatsApp]
  Adapter -->|Normalized events| Operational
  Adapter -->|WhatsApp turns| Agent
  Operational --> PostgreSQL
```

## Integration contracts & service boundaries

Services never share internal ORM models, SQL queries or domain repositories; every cross-service boundary communicates over explicit HTTP contracts exposed under `/api/v1/` (and runtime `/openapi.json`):

1. **Tenant resolution without trusting `schema_name`:** Public and dashboard contracts never accept a physical database `schema_name`. `operational` resolves `schema_name` internally from the authenticated tenant context.
2. **Three strict authentication boundaries:**
   - **Dashboard Angular (`frontend/app`) → `bff` → `operational` / `agent`:** an opaque `HttpOnly` cookie in the same origin, with CSRF. The BFF adds the KronIAM access token of each audience and `X-KronFlow-Identity`. Each API introspects its token, and roles, permissions and plan come from the membership in `operational`, never from the token.
   - **Channel adapters (`baileys` / external WhatsApp) → `operational` ingest:** Rotatable `X-Tenant-Code` + `X-Ingest-Key` (never end-user JWTs).
   - **Service-to-service internal routes (`/internal/*`):** One `X-Internal-Token` per pair of services (`bff` → `operational` identity and companies; `agent` → `operational` context persistence; `mail` → `operational` email events); never exposed to public clients.
3. **Standard response & error semantics:** Responses follow standard JSON envelopes (`success`, `data`, optional `meta`/`links` and stable pagination), `snake_case` backend payloads, ISO 8601 UTC timestamps and domain-prefixed error codes (`AUTH_*`, `OPERATIONAL_*`, `AI_*`, `TENANT_*`, `WHATSAPP_*`, `PLATFORM_*`).
4. **AI metadata & versioned events:** Conversational AI responses expose model confidence, retrieval `sources`, prepared typed `actions` and `requires_human` handoff state for HITL approval (`at-most-once` execution). Domain events and webhook envelopes carry `event_id`, `event_type`, `event_version`, `occurred_at`, `producer`, `tenant_id` and `correlation_id`.
5. **One issuer:** KronIAM. `operational` and `agent` only accept what the session backend sends, and check every token with KronIAM. They validate no JWT of their own. The `/run/kronflow` mounts are kept.

KronFlow signs no identity token. PostgreSQL hosts the schemas of `operational` and KronIAM has its own cluster, while Redis keeps encrypted sessions, limits and mail idempotency. Only local development use is documented for the included Compose configuration.

See [AGENTS.md](AGENTS.md) for invariants/skills and [deploy/README.md](deploy/README.md) for local and smoke deployment notes.

## Arquitectura objetivo

Análisis del 22 de diciembre de 2026 sobre el código de `develop`. Describe a dónde va KronFlow y por qué. **Nada de esta sección está implementado salvo donde se dice.** El orden de trabajo está en el [roadmap de evolución](#roadmap-de-evolución) y el detalle de identidad en el [roadmap de KronIAM](#roadmap-de-migración-a-kroniam).

**Conclusión.** KronFlow ya está dividido en los servicios adecuados. Lo que falta no es dividir más, sino una entrada única, redes y credenciales separadas, sesiones fuera del navegador y límites internos claros en Operational. Solo se añaden dos piezas: un gateway NGINX y el BFF como proceso propio.

### Situación actual (AS-IS)

La [topología](#service-topology--monorepo-boundaries) muestra las piezas y sus llamadas. Medidas del código:

| Servicio | Tamaño y superficie | Estado propio | Quién lo llama |
| --- | --- | --- | --- |
| Auth | 6.900 líneas, 75 operaciones, 20 modelos | Schema `auth_` y volúmenes de versiones anteriores, sin uso | Nadie: Compose no lo arranca |
| Operational | 33.200 líneas, 240 operaciones: 171 de panel, 32 internas, 25 de ingesta, 9 públicas y 3 de salud. 80 tablas por tenant y 16 comunes | Schemas `operational` y `tenant_*`, adjuntos, Redis 2 | BFF, Agent, Baileys, Mail, landing, webhooks, webchat, MCP, formularios |
| Worker | Mismo código que Operational. Un proceso que recorre los tenants cada 2 s | Ninguno: usa la cola en PostgreSQL | Nadie: consulta la base |
| Agent | 29 operaciones y 3 de salud | Ninguno en producción: delega en Operational | BFF, Baileys, Operational (webchat) |
| Mail | 5 operaciones | Redis 1: idempotencia y webhooks vistos | Worker, Resend |
| Baileys | 7 operaciones, una réplica | Credenciales de WhatsApp en volumen | Operational, worker |
| BFF | 13 operaciones. Una sesión por navegador | Redis 3: sesiones cifradas | CRM |
| KronIAM | Imagen oficial 1.1.0, detrás del gateway | PostgreSQL y volumen propios | Navegador, BFF, Operational, Agent |

**Acceso.** Angular solo tiene una cookie `HttpOnly` y llama a `/bff/`, en su mismo origen. El [BFF](backend/bff/README.md) guarda los tokens cifrados y añade a cada API el suyo. Operational y Agent lo comprueban en KronIAM en cada petición, y la empresa, el rol y el plan salen de Operational.

**Lo que ya está bien y se conserva.** Aislamiento por schema con `schema_translate_map`, [outbox](backend/operational/app/services/action_outbox_service.py) transaccional con arrendamiento y estado `unknown` que nunca se reenvía a ciegas, turnos de WhatsApp durables, firmas de webhook, consentimiento comprobado antes de enviar, contenedores sin root y validación por contrato en CI.

| ID | Hallazgo | Evidencia | Efecto | Tarea |
| --- | --- | --- | --- | --- |
| H1 | No había entrada única: PostgreSQL, Redis y tres API publicaban puerto en loopback. **Resuelto** | [gateway.yml](deploy/compose/gateway.yml) | Sin sitio común para TLS, límites ni bloqueo de `/internal`, que comparte puerto con la API pública | A-05, A-07 |
| H2 | Había una sola red para todos menos KronIAM. **Resuelto** | [networks.yml](deploy/compose/networks.yml) | Un compromiso de Mail o Baileys alcanzaba la base | A-07 |
| H3 | Auth y Operational entraban a PostgreSQL con el mismo usuario, que era el superusuario creado por la imagen. **Resuelto** | [database_roles.sql](deploy/bootstrap/database_roles.sql) | La propiedad de los datos era una convención, no un permiso | A-03 |
| H4 | Redis no tenía contraseña y todos los servicios compartían acceso. **Resuelto** | [initialize.py](deploy/bootstrap/initialize.py) | Cualquier servicio podía borrar marcas de revocación o sesiones | A-04 |
| H5 | Un `X-Internal-Token` era común para Auth, Operational y Agent, y cuatro servicios conocían el de Baileys. **Resuelto**. Baileys sigue eligiendo el tenant en una cabecera, ahora con una credencial solo suya | [initialize.py](deploy/bootstrap/initialize.py), [tenant_resolver.py](backend/operational/app/core/tenant_resolver.py) | No se sabía quién llamaba ni se podía limitar a cada uno | F7-02 |
| H6 | Operational contaba la ingesta por IP de conexión y en memoria. **Resuelto**: la cuota se comparte en Redis y la IP del cliente llega por el gateway | [admission.py](backend/operational/app/core/admission.py) | Tras un proxy, todos los clientes parecían uno | A-06 |
| H7 | El CRM guardaba los tokens en `localStorage`, con una CSP que permitía `connect-src https:`. **Resuelto** | [nginx.conf](frontend/app/nginx.conf) | Un XSS podía robar la sesión y enviarla fuera | F3-03, A-13 |
| H8 | Auth mezclaba identidad, administración comercial, contacto, privacidad y control de WhatsApp. **Resuelto**: lo primero es de KronIAM y lo demás de Operational | [Inventario](#inventario-y-destino) | No se podía retirar de una vez | F5 |
| H9 | Operational reúne CRM, canales, campañas, comercio, voz, flujos, IA y privacidad. 24 de los 52 módulos de servicio dependen del de aprovisionamiento de tenants, y 35 lanzan `HTTPException`. No hay ciclos entre ellos | `app/services` | El dominio conoce el protocolo HTTP. La falta de ciclos permite ordenar sin separar | A-09 |
| H10 | Baileys llama a Agent, guarda la respuesta en Operational y decide textos de consentimiento | [ingest.ts](backend/baileys/src/ingest.ts), [turn-pipeline.ts](backend/baileys/src/turn-pipeline.ts) | Lógica de negocio en el adaptador, y otra copia si llega otro canal | A-12 |
| H11 | El webchat espera a Agent 8 s en la misma petición. Agent espera al modelo hasta 60 s | [webchat_service.py](backend/operational/app/services/webchat_service.py), [config.py](backend/agent/app/core/config.py) | Respuesta de reserva para el visitante mientras el modelo sigue trabajando y consumiendo | A-11 |
| H12 | Mail registraba rebotes y quejas, pero no los comunicaba. **Resuelto** | [email_event_service.py](backend/operational/app/services/email_event_service.py) | Se podía seguir escribiendo a direcciones que fallan | A-10 |
| H13 | Baileys generaba un `X-Request-ID` nuevo por salto. El webchat y el worker no enviaban ninguno. No había métricas y el worker no tenía sonda. **Resuelto** | [json_logs.py](backend/operational/app/core/json_logs.py), [metrics_service.py](backend/operational/app/services/metrics_service.py) | Un mensaje no se podía seguir de punta a punta y un worker parado no se notaba | A-02 |
| H14 | Cada integración saliente tenía su propio cliente HTTP y sus comprobaciones. **Resuelto** | [outbound.py](backend/operational/app/core/outbound.py) | Políticas de destino, tiempo y tamaño desiguales | A-01 |
| H15 | Celery está configurado en Auth sin ninguna tarea | [celery.py](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/config/celery.py) | Dependencia sin uso. Se va con Auth | F9-04 |

### Qué merece ser un servicio

Se separa un proceso solo si cumple alguna de estas condiciones: otra frontera de confianza, estado o ciclo de vida incompatible, tecnología distinta, o una carga que perjudica a las demás. Tener muchas líneas no es motivo.

| Componente | Decisión | Motivo | Cuándo |
| --- | --- | --- | --- |
| **NGINX** | Servicio nuevo, con imagen oficial y configuración versionada | Resuelve H1. Los NGINX de las dos apps siguen sirviendo sus archivos | Hecho en A-07 |
| **BFF** | Proceso e imagen propios | Guarda tokens y secretos de cliente y no debe tener acceso a la base | Hecho en A-08 y activo |
| **KronIAM** | Independiente, imagen oficial | Producto externo con contrato publicado | Única autoridad desde el bloque 5 |
| **Operations** (`backend/operational`) | Un servicio y un worker con la misma imagen. **Sin dividir** | Contacto, consentimiento, conversación, campaña y outbox comparten transacciones. Separarlos exigiría consistencia distribuida sin un beneficio medido | Límites internos en la etapa 4 |
| **Agent** | Se mantiene independiente y sin estado | Llamadas lentas al modelo, datos que salen a un tercero y escalado propio | Ya lo es |
| **Baileys** | Se mantiene independiente. Se reduce a adaptador | Node, conexión permanente, credenciales en disco y una sola réplica | Etapa 8 |
| **Email** (`backend/mail`) | Se mantiene independiente | Única pieza con la clave de Resend y receptor de sus webhooks. **No necesita cola propia**: los reintentos ya son del outbox | Eventos hechos en A-10 |
| **Frontend** | CRM y landing separados, como hoy | El CRM habla solo con el BFF. La landing no tiene sesión y no lo necesita | Hecho en F6-02 |
| Voz, campañas, integraciones, analítica | Dentro de Operations | Ninguna cumple las condiciones con lo medido hoy | Revisar con los datos de A-14 |

**Cuándo reconsiderar.** Voz, si sus conexiones largas degradan la API. Campañas, si su cola retrasa las respuestas de personas aun con dos workers. Analítica, si sus consultas compiten con la operación. En los tres casos se mide primero.

### Decisiones

Complementan las [D1 a D10](#decisiones-de-arquitectura) de identidad. Las marcadas con † necesitan al propietario.

| ID | Decisión | Alternativa descartada |
| --- | --- | --- |
| AD1 | Monolito modular en Operations más servicios satélite | Un servicio por dominio: multiplica fallos parciales y despliegues sin necesidad demostrada |
| AD2 † | **KronIAM aporta identidad, sesión, factores y la condición de persona activa. Tenants, membresías, roles, permisos y planes siguen en Operations** | Delegarlos en KronIAM 1.0.0: su API es de solo lectura (B2), el token lleva una sola organización, los roles valen por aplicación y no conoce planes. Reconsiderar cuando publique API de escritura |
| AD3 | El gateway no autentica ni autoriza personas. Encamina, termina TLS, limita y bloquea | Validar tokens en NGINX: duplicaría la regla y ocultaría fallos de la API |
| AD4 | El BFF no contiene reglas de negocio ni lee la base. Compone respuestas solo si una medición muestra que varias llamadas perjudican a una pantalla | Un endpoint por pantalla desde el principio: acopla dos despliegues |
| AD5 | Canales, webhooks, webchat, MCP y formularios van del gateway a Operations, **sin pasar por el BFF** | Una sola puerta para todo: una caída de sesiones pararía WhatsApp |
| AD6 | La cola sigue en PostgreSQL | Kafka, RabbitMQ o NATS: se pierde la transacción única entre dato y efecto. Reconsiderar si dos servicios distintos deben consumir el mismo evento, o si dos workers no cumplen el retraso acordado |
| AD7 | HTTP con contrato OpenAPI entre servicios | gRPC o malla de servicios: no hay volumen que lo justifique |
| AD8 | Una credencial por par de servicios, en archivo y rotable | mTLS desde el inicio. Se adopta si los servicios dejan de compartir una red privada |
| AD9 | Un clúster PostgreSQL para KronFlow, con un rol y un schema por propietario. KronIAM usa otro | Una base por servicio: Agent y Mail no guardan nada propio |
| AD10 | Quien publica una respuesta CORS es el servicio. El gateway no añade cabeceras CORS | CORS en NGINX: los orígenes del webchat dependen de cada widget y están en la base |

### Arquitectura objetivo (TO-BE)

```mermaid
flowchart TB
  P[Persona] --> G
  X["WhatsApp externo, Meta, Shopify, Mercado Pago, Twilio, webchat, MCP, formularios"] --> G
  RS[Resend] -->|webhook firmado| G
  subgraph borde[Red edge]
    G["NGINX · 443"]
    CRM[CRM Angular]
    L[Landing]
  end
  G --> CRM
  G --> L
  G -->|/bff/| BFF[BFF]
  G -->|host de identidad| K[KronIAM 1.1.0]
  G -->|rutas públicas y de canal| O[Operations]
  G -->|solo su webhook| M[Email]
  BFF -->|código, renovación, revocación| K
  BFF -->|token de Operations| O
  BFF -->|token de Agent| A[Agents]
  O -->|introspección| K
  A -->|introspección| K
  O <-->|turno, contexto| A
  W[Worker de Operations] --> M
  W --> B[Baileys]
  B -->|eventos y recibos| O
  M -->|rebotes y quejas| O
  subgraph datos[Red data, sin salida]
    PG[("PostgreSQL: Operations")]
    R[("Redis: sesiones, límites, idempotencia")]
  end
  O --> PG
  W --> PG
  O --> R
  BFF --> R
  M --> R
  K --> KP[("PostgreSQL de KronIAM, red propia")]
```

Auth no aparece: [se borró](#fase-9-cambio-de-autoridad-y-retirada-de-auth) el 26 de diciembre de 2026.

#### Responsabilidades y límites

| Servicio | Responde de | No hace | Contrato |
| --- | --- | --- | --- |
| NGINX | TLS, encaminado por host y ruta, límites por IP, tamaños, `/internal` cerrado, identificador de petición | Autenticar personas, CORS, reglas de negocio | Tabla de rutas de esta sección |
| BFF | Sesión, OIDC, renovación, CSRF, proxy a dos API, composición medida | Decidir permisos, leer la base, atender canales | `/bff/*`. Conserva `ApiResponse` y los códigos de error de cada API |
| KronIAM | Credenciales, factores, federación, sesión de identidad, tokens | Tenants, planes, permisos del CRM | [Contrato 1.1.0](https://github.com/Blandskron/KronIAM/blob/v1.1.0/docs/guias/contrato.md) |
| Operations | Dominio, tenants, roles, planes, consentimiento, outbox, auditoría del producto, orquestación de turnos | Hablar con el modelo, con Resend o con el socket de WhatsApp | OpenAPI. `/api/v1`, `/api/v1/public`, `/api/v1/ingest`, `/internal` |
| Agents | Generar respuestas, extraer texto, recuperar contexto, depurar datos personales antes del modelo, **proponer** acciones | Ejecutar acciones, guardar datos, elegir tenant | OpenAPI. `/api/v1/agent` y su ruta interna |
| Baileys | Socket, QR, credenciales, normalizar mensajes, enviar y dar recibos | Decidir consentimiento, llamar a Agents, redactar textos | Rutas internas de [su README](backend/baileys/README.md) |
| Email | Remitentes autorizados, idempotencia, límites, reintento corto, eventos del proveedor | Decidir destinatarios, guardar contenido, plantillas de campaña | [`/api/v1/emails/send`](backend/mail/README.md) |

**Plantillas de correo.** Las de campaña son datos del tenant y siguen en Operations. Las de verificación y recuperación son de KronIAM. Las de producto, como invitaciones, viven junto a la regla que las envía. Email las recibe ya resueltas: moverlas allí solo se justifica con un segundo emisor.

#### Rutas del gateway

| Host | Ruta | Destino | Protección propia del destino |
| --- | --- | --- | --- |
| CRM | `/` | CRM Angular | Ninguna: archivos |
| CRM | `/bff/*` | BFF | Cookie, CSRF y origen |
| CRM | `GET /media/*` | Fotos y logos en Operations | Ninguna: nombres no adivinables |
| CRM | `/auth/*`, `/operational/*`, `/agent/*` | 404. Existían para las sesiones de Auth | — |
| API | `/api/v1/public/*`, `/api/v1/forms/{token}/submissions`, `/api/v1/integrations/leads`, `/api/v1/mcp` | Operations | Firma, credencial con alcance o token de formulario |
| API | `/api/v1/ingest/whatsapp/*` | Operations | Clave de ingesta. Rechazar aquí `X-Baileys-Token` y `X-KronFlow-Tenant`, que son internas |
| API | `/api/v1/voice/media-stream/*` | Operations | Credencial con alcance. WebSocket |
| API | `/api/v1/webhooks/resend` | Email | Firma Svix |
| Identidad | `/` | KronIAM | La suya. Host propio: su URL pública no admite ruta |
| Landing | `/` y `/product/api/v1/contact/*` | Landing y contacto en Operations | CSRF y límites |
| Todos | `/internal/*`, `/api/v1/agent/internal/*`, `/docs`, `/openapi.json` | 404 en el gateway | `X-Internal-Token` como segunda barrera |

Lista cerrada: lo que no figura responde 404. Los hosts definitivos se fijan en F1-03. Las direcciones de webhook ya registradas en proveedores mantienen su ruta.

#### Datos y redes

| Dueño | Datos | Acceso |
| --- | --- | --- |
| Operations | `operational`, `product_admin`, `tenant_*`, adjuntos | Rol propio, sin superusuario, con permiso para crear schemas de tenant. El worker usa el mismo |
| Nadie, hasta F9-05 | `auth_` y volúmenes de Auth, solo en instalaciones anteriores | El rol de Auth ya no puede conectarse |
| KronIAM | Base y claves propias | Solo KronIAM. Nadie más conoce su contraseña |
| BFF | Sesiones cifradas en Redis | Usuario de Redis limitado a su prefijo |
| Email | Idempotencia en Redis | Usuario limitado a su prefijo |
| Baileys | Credenciales de WhatsApp | Volumen exclusivo y una réplica |
| Agents | Nada | Sin acceso a PostgreSQL |

Redes en vigor desde A-07. [Matriz completa](deploy/README.md#redes).

| Red | Miembros | Salida a Internet |
| --- | --- | --- |
| `public` | Gateway | La usa solo para publicar su puerto |
| `edge` | Gateway, CRM, landing, BFF, Operations y Email | No |
| `services` | BFF, Operations, worker, Agents, Baileys y Email | No |
| `data` | PostgreSQL, Operations y worker | No |
| `cache` | Redis y quienes lo usan: todos los anteriores menos Baileys, CRM y landing | No |
| `egress` | Operations, worker, Agents, Baileys, Email y BFF | Sí |
| `kroniam-network` | KronIAM y gateway | Sí |
| `identity` | KronIAM, Operations, Agents y BFF | No |
| `identity-data` | KronIAM, su PostgreSQL y su mantenimiento | No |

Cambios sobre el diseño inicial: Redis tiene red propia, porque Email, Agents y BFF lo necesitan y no deben alcanzar PostgreSQL. Agents ya no está en `edge`: solo lo alcanzan los servicios. KronIAM se separa de su base (`identity-data`) y tiene una red `identity` con quienes le preguntan, en lugar de entrar en `services`: así Email y Baileys no lo alcanzan.

Solo se publica el gateway. Un [archivo opcional](deploy/README.md#diagnóstico) abre puertos de diagnóstico. KronFlow debe seguir arrancando con un único comando.

### Flujos principales

#### Entrada y petición con tenant

```mermaid
sequenceDiagram
  actor P as Persona
  participant G as NGINX
  participant F as BFF
  participant K as KronIAM
  participant O as Operations
  P->>G: GET /bff/login
  G->>F: petición con identificador
  F-->>P: redirección con PKCE, state y nonce
  P->>K: credenciales y segundo factor
  K-->>P: código
  P->>F: /bff/callback
  F->>K: canje del código
  F->>O: contexto de (iss, sub), ruta interna
  O-->>F: actor y tenants activos
  F-->>P: cookie opaca HttpOnly y token CSRF
  P->>F: GET /bff/api/operational/... con X-Tenant-ID
  F->>F: sesión, origen, CSRF y renovación única
  F->>O: token de Operations y X-Tenant-ID
  O->>K: introspección
  O->>O: vínculo, membresía, plan, permiso y schema
  O-->>P: ApiResponse
```

El tenant viaja como selección. Operations lo contrasta con la membresía en cada petición, y ni el gateway ni el BFF pueden concederlo. Para el recorrido hacia Agents, el BFF usa otro token y Agents pide el contexto a Operations.

#### Mensaje de WhatsApp

```mermaid
sequenceDiagram
  participant B as Baileys
  participant O as Operations
  participant W as Worker
  participant A as Agents
  B->>O: mensaje normalizado, identidad del proveedor
  O->>O: deduplica, comprueba consentimiento y guarda el turno
  O-->>B: 202 aceptado
  W->>O: toma el turno con arrendamiento
  W->>A: genera respuesta, credencial del par y tenant
  A->>O: contexto y reglas
  A-->>W: texto, fuentes y propuesta
  W->>O: guarda respuesta preparada
  W->>O: comprueba baja y toma humana
  W->>B: envío con clave de idempotencia
  B-->>O: recibos enviado, entregado, leído o fallido
```

Es el objetivo de A-12. Hoy quien toma el turno y llama a Agents es Baileys, con las mismas garantías durables. El webchat pasa a usar el mismo recorrido en A-11.

#### Correo y rebote

```mermaid
sequenceDiagram
  participant O as Operations
  participant W as Worker
  participant M as Email
  participant R as Resend
  O->>O: dato y trabajo en la misma transacción
  W->>O: reclama y revalida consentimiento
  W->>M: envío con clave de idempotencia
  M->>R: HTTPS
  R-->>M: aceptado
  M-->>W: message_id
  W->>O: completado
  R->>M: rebote o queja, firmado
  M->>O: evento interno por message_id
  O->>O: localiza el tenant y registra la supresión
```

### Comunicación y contexto

| Origen → destino | Modo | Autenticación | Tiempo máximo hoy | Si falla |
| --- | --- | --- | --- | --- |
| BFF → Operations y Agents | Síncrono | Token de la audiencia | 120 s | 503 sin cerrar la sesión |
| Operations y Agents → KronIAM | Síncrono | Cliente de introspección | 3 s | 503 a personas. Los canales siguen |
| Agents → Operations | Síncrono | Credencial del par y tenant en la ruta | 15 s | No responde sin contexto |
| Operations → Agents (webchat) | Síncrono, pasa a durable en A-11 | Credencial del par | 8 s | Respuesta de reserva |
| Baileys → Operations | Síncrono sobre cola durable | Credencial del par | 5 a 70 s | Reintento acotado. `BAJA` siempre se reintenta |
| Worker → Email, Baileys y webhooks | Asíncrono por outbox | Credencial del par o firma HMAC | 15 s | Reintento o `unknown` |
| Email → Operations (eventos) | Síncrono dentro del webhook | Credencial del par | 10 s | 503 a Resend, que lo repite |

Reglas comunes:

- **Tenant.** Lo decide la membresía para personas, la clave de ingesta o la firma para canales, y el identificador de la ruta para servicios. El receptor comprueba siempre `TenantRuntime` activo. Nunca viaja `schema_name`.
- **Persona.** No se propaga en cabeceras de confianza. Quien necesita saber quién es valida su propio token.
- **Permisos.** Se comprueban en el servicio dueño del dato. El BFF y Angular solo ocultan opciones.
- **Tiempos.** Cada salto espera menos que quien lo llama. H11 incumple esta regla.
- **Contratos.** Se añade sin romper. Un cambio incompatible convive con el anterior y requiere aprobación.

#### Eventos, colas e idempotencia

| Efecto | Mecanismo | Clave | Garantía |
| --- | --- | --- | --- |
| Campañas, correo, respuestas humanas, webhooks y avisos | `action_outbox_jobs`, `SKIP LOCKED`, arrendamiento de 120 s, 5 intentos | `idempotency_key` y huella del contenido | Un envío iniciado sin respuesta queda `unknown` y no se repite a ciegas |
| Turnos de WhatsApp | Cola de turnos en el schema del tenant | Identidad del mensaje del proveedor | Reanuda solo etapas seguras |
| Propuestas de IA | Aprobación humana | Una ejecución por propuesta | Como máximo una vez |
| Webhooks entrantes | Firma por ruta y registro del evento | `(provider, external_event_id)` | Repetirlos no duplica |
| Webhooks salientes | Outbox y HMAC | `event_id` | Al menos una vez: el receptor deduplica |
| Ciclo de vida del tenant | `tenant_lifecycle_jobs` | Generación del trabajo | Reanudable |
| Eventos de dominio | Tabla por tenant con cursor y repetición | `event_id` | Orden por tenant |

Un trabajo agotado o `unknown` debe verse en métricas y resolverse con una acción registrada, no solo en la base.

### Operación

**Salud.** `live` dice que el proceso responde y no consulta a nadie. `ready` comprueba solo lo imprescindible para atender. KronIAM no forma parte del `ready` de Operations: su caída no debe sacar los canales de servicio. El worker publica un latido con la hora del último ciclo.

**Registros.** JSON por salida estándar con `service`, `request_id`, `correlation_id` y, si procede, identificador de tenant. Sin tokens, correos, teléfonos ni contenido, como ya exigen los filtros actuales. El gateway no registra la consulta de `/bff/callback`, que lleva códigos.

**Métricas mínimas.** Latencia y errores por ruta, espera de introspección, trabajos pendientes y antigüedad del más viejo por tipo, trabajos `unknown`, renovaciones y sesiones, estado de los sockets de WhatsApp, consumo del modelo y 429 por límite. Sin identificar personas. El extremo de métricas no se publica.

| Caída | Personas | Canales y worker |
| --- | --- | --- |
| KronIAM | 503 sin datos. Sesión conservada | Siguen |
| BFF o sus sesiones en Redis | Sin acceso, o entrar de nuevo | Siguen |
| Redis completo | 503 | Siguen, con límites en memoria. Email responde 503 y el outbox reintenta |
| Agents o el modelo | CRM disponible sin simulador | El turno espera. Webchat avisa |
| Email o Baileys | CRM disponible | El trabajo espera en el outbox |
| Worker | CRM disponible | Los efectos se acumulan sin perderse. Alerta por antigüedad |
| PostgreSQL | 503 | Los proveedores reintentan sus webhooks |

**Escalado.** BFF, Agents, Operations y worker admiten varias réplicas por diseño. Hay que probarlo en A-14. Baileys y KronIAM son de una sola réplica (B9).

### Estrategia de migración

1. **Añadir, mover, retirar.** La pieza nueva arranca al lado, recibe tráfico después y la antigua se quita al final, en cambios distintos.
2. **Un interruptor por cambio**, desactivado por defecto hasta que pase su validación. Una sola autoridad y un solo escritor en todo momento.
3. **Rutas y datos compatibles.** Los contratos públicos, `v3–v22`, y los volúmenes se conservan.
4. **Volver atrás sin perder datos.** El gateway se revierte cambiando la dirección pública. Las credenciales admiten la anterior y la nueva durante la rotación. La identidad usa la [regla R](#contrato-objetivo-y-coexistencia).
5. **Primero medir.** Sin una línea base de latencia y errores no se puede decir si una etapa empeoró algo.

## Roadmap de evolución

Integra las tareas de identidad (`F`), que conservan identificador, alcance y evidencia en el [roadmap de KronIAM](#roadmap-de-migración-a-kroniam), con las de arquitectura (`A`), definidas aquí. **Manda el orden de las etapas.** Dentro de una etapa mandan las dependencias de cada tarea.

```mermaid
flowchart LR
  E1[1 Cimientos] --> E2[2 Entrada única]
  E2 --> E3[3 Identidad y BFF]
  E1 --> E4[4 Operations]
  E3 --> E4
  E3 --> E5[5 Frontend]
  E4 --> E5
  E5 --> E6[6 Validación]
  E6 --> E7[7 Corte y retirada]
  E4 --> E8[8 Mejoras posteriores]
```

**Qué cambia en las prioridades y por qué**

- **F7-02 pasa de la fase 7 a la etapa 1.** Esperaba a F5-03, pero separar credenciales no necesita mover el ciclo de vida, y todo lo posterior se apoya en saber qué servicio llama. El par de Auth se retiró en F9-03.
- **El gateway va antes que KronIAM en producción.** F2-02 necesita un proxy con TLS y es mejor construirlo una vez para todos.
- **El BFF se extrae antes de completarlo** (A-08 antes de F3-03), para no llevar secretos de cliente a la imagen de Operations.
- **F5-03, F5-04 y A-09** pueden avanzar sin esperar decisiones sobre identidad.
- **A-09 a A-12 pasan al final.** Mejoran canales y código, pero Auth se puede retirar sin ellas. F6-04 pasa a la etapa 4.

#### Sin usuarios reales

El 22 de diciembre de 2026 el propietario confirmó que ninguna instalación suya tiene usuarios reales. Cambia lo siguiente:

- **F4-01, F4-02 y F9-01 no son necesarias.** No hay personas que importar, activar ni pasar por un piloto. Se conservan aquí por si aparecen.
- **F9-02 es un corte único**, sin lotes ni 14 días de espera: se invalidan todas las sesiones y claves de Auth a la vez.
- **F7-01 no espera 30 días** de observación.
- **De F1-03 solo falta el dominio definitivo.** Se elige antes de la primera persona real.

**Condición.** Si alguna instalación recibe usuarios reales antes de F9-02, estas tareas vuelven. KronFlow es público: quien tenga una instalación propia con usuarios no podrá conservar sus accesos al actualizar a la versión sin Auth, y las notas de esa versión deben decirlo.

#### Solo KronIAM, sin convivencia

El 24 de diciembre de 2026 el propietario pidió hacer lo mismo que en KronDocs: retirar Auth del todo y usar solo KronIAM. **Este orden manda sobre el de las etapas 4 a 7.** Cada bloque se prueba completo antes de empezar el siguiente.

| Bloque | Tareas | Resultado |
| --- | --- | --- |
| 1. Sesión (hecho) | F3-04, F3-05 | Un acceso retirado se corta en menos de 60 segundos y quien administra usa segundo factor |
| 2. Empresa y equipo (hecho) | F4-03, F5-01, F5-02 | Operational crea empresas, invita y reparte roles. Sirve él mismo el contexto de identidad, con el perfil de KronIAM activo en Compose |
| 3. Resto del producto (hecho) | F5-03, F5-04, F5-05 | WhatsApp, contacto, privacidad, auditoría y administración de plataforma sin Django |
| 4. Interfaces (hecho) | F6-01 a F6-04, A-13 | CRM y landing sin rutas de Auth. Un solo botón de entrada |
| 5. Retirada (hecho) | F9-02, F9-03, F9-04 | Instalación limpia, CI y smoke solo con KronIAM. El código de Auth ya no existe. Falta publicar una versión mayor |

- **Qué se simplifica:** las tareas F5 no conservan la fachada de Auth ni ensayan la vuelta a ella. Su reversión es la versión anterior con su copia. F8-04 se reduce a instalar desde cero, actualizar y volver a la versión anterior.
- **Qué no se simplifica:** F8-01, F8-02, F8-03 y A-14 siguen siendo obligatorias antes de la primera persona real.
- **Diferencia con KronDocs:** allí la web guarda los tokens. Aquí se mantiene el BFF y el navegador nunca los recibe (D6).
- **Datos anteriores:** el código se retira en el bloque 5, pero las tablas `auth_*`, sus volúmenes y sus claves se conservan. Destruirlos es F9-05 y necesita aprobación propia.

### Etapas

**Definición de terminado, común a todas.** Un cambio por tarea y revisable. Suites, lint, build, OpenAPI y ambos Compose en verde según [AGENTS.md](AGENTS.md#5-validación-proporcional-paridad-con-ci). Smoke estándar y demo desde cero con un solo comando. Reversión ensayada. Sin secretos ni datos personales en Git o registros. Evidencia y límites anotados aquí, y README del servicio al día. A esto se suma lo propio de cada etapa.

Complejidad: **B** baja, **M** media, **A** alta.

#### Etapa 1. Cimientos seguros

- **Objetivo y alcance:** Reducir lo que un fallo puede alcanzar y poder medir, sin cambiar el comportamiento del producto.
- **Tareas:** F1-01 (hecha), F2-01 (hecha), F4-04 (hecha), A-01 (hecha), A-02 (hecha), A-03 (hecha), A-04 (hecha), F7-02 (hecha), F1-02 (hecha), F2-03 (hecha) · F1-03 B
- **Orden:** Solo queda el dominio definitivo de F1-03.
- **Prioridad:** P0
- **Riesgos:** Perder el acceso a la base al cambiar de rol, o cortar un servicio al rotar. Se ensaya sobre una copia y con doble credencial.
- **Validación funcional:** El CRM, WhatsApp simulado, campañas y correo dan el mismo resultado que antes.
- **Validación técnica:** Actualización desde la versión publicada con volúmenes existentes. Línea base de latencia y errores guardada.
- **Validación de seguridad:** Matriz de cada servicio contra cada base, prefijo de Redis y ruta interna: solo pasa lo previsto.
- **Puerta de salida y terminado:** Ningún servicio usa el superusuario de PostgreSQL, Redis exige credencial, cada par tiene la suya y un mensaje se sigue de punta a punta por su identificador.

#### Etapa 2. Entrada única

- **Objetivo y alcance:** Un solo punto público con TLS, límites y rutas internas cerradas. KronIAM en perfil de producción detrás de él.
- **Tareas:** A-05 (hecha), A-06 (hecha), A-07 (hecha) · F2-02 (hecha) · F2-04 M
- **Orden:** F2-04, que ya puede empezar.
- **Dependencias:** Etapa 1. El dominio de F1-03, solo para abrirlo a personas reales.
- **Prioridad:** P0
- **Riesgos:** Contar a todos los clientes como uno (H6), romper webhooks registrados o cortar cargas grandes y WebSocket.
- **Validación funcional:** Webchat, formularios, webhooks firmados, voz, subida de adjuntos y recorrido completo del CRM por el gateway.
- **Validación técnica:** Comparación con la línea base. Recarga de configuración sin cortar conexiones.
- **Validación de seguridad:** Barrido de puertos y rutas desde fuera, cabeceras de IP falsificadas y `/internal` inalcanzable.
- **Puerta de salida y terminado:** Solo el gateway publica puerto en el perfil de producción y volver a la entrada anterior está ensayado.

#### Etapa 3. Identidad y BFF

- **Objetivo y alcance:** Acceso completo con KronIAM a través del BFF, con datos sintéticos y desactivado por defecto.
- **Tareas:** A-08 (hecha) · F3-01 (hecha) · F3-02 (hecha) · F3-03 (hecha) · F3-04 (hecha) · F3-05 (hecha)
- **Orden:** Terminada.
- **Dependencias:** Etapa 2.
- **Prioridad:** P0
- **Riesgos:** Mezclar autoridades, perder MFA en acciones críticas o cerrar sesiones por una renovación repetida.
- **Validación funcional:** Entrada, varias pestañas, cambio de tenant, expiración y salida.
- **Validación técnica:** Dos procesos del BFF y caída de Redis o KronIAM.
- **Validación de seguridad:** Confusión de emisor, audiencia cruzada, CSRF, fijación y repetición del código. Ningún token en el navegador.
- **Puerta de salida y terminado:** Retirada de acceso en 60 segundos o menos en todos los casos medidos y MFA exigido en la API.

#### Etapa 4. Operations dueño del dominio

- **Objetivo y alcance:** Que ningún proceso comercial necesite Django.
- **Tareas:** F4-03 (hecha) · F5-01 (hecha) · F5-02 (hecha) · F5-03 (hecha) · F5-04 (hecha) · F5-05 (hecha) · F6-04 (hecha) · F7-01 (hecha)
- **Orden:** Terminada.
- **Dependencias:** F4-04, hecha. Etapa 3 para F4-03, F5-01, F5-02 y F5-05.
- **Prioridad:** P0. F6-04 es P1
- **Riesgos:** Dos escritores, efectos duplicados al cambiar de coordinador o una reorganización demasiado grande.
- **Validación funcional:** Alta, invitación, planes, suspensión, purga, contacto y derechos de la persona, iguales que con Auth.
- **Validación técnica:** Matriz `v3–v22` y comparación en sombra sin diferencias.
- **Validación de seguridad:** Aislamiento A/B, último propietario y administrador de plataforma con MFA.
- **Puerta de salida y terminado:** Ningún efecto de producto pasa por Django.

#### Etapa 5. Frontend desacoplado

- **Objetivo y alcance:** Que el CRM conozca una sola interfaz y no guarde tokens.
- **Tareas:** F6-01 (hecha) · F6-02 (hecha) · F6-03 (hecha) · A-13 (hecha)
- **Orden:** Terminada.
- **Dependencias:** Etapas 3 y 4, y A-07.
- **Prioridad:** P1
- **Riesgos:** Pantallas sin equivalente al dejar Auth. Se inventarían antes las 75 operaciones.
- **Validación funcional:** Recorrido completo por rol y todos los estados de `kronflow-state-view`.
- **Validación técnica:** Lint, unitarias, build y número de llamadas por pantalla frente a la línea base.
- **Validación de seguridad:** CSP limitada al propio origen y almacenamiento del navegador sin tokens.
- **Puerta de salida y terminado:** Con sesión de KronIAM, cero llamadas fuera de `/bff/` y axe sin infracciones en claro y oscuro.

#### Etapa 6. Validación conjunta

- **Objetivo y alcance:** Probar todo junto, con datos sintéticos, y ensayar el corte.
- **Tareas:** A-14 A · F8-01 A · F8-02 A · F8-03 M · F8-04 M
- **Orden:** A-14. F8-01, F8-02 y F8-03. F8-04 al final.
- **Dependencias:** Etapas 1 a 5.
- **Prioridad:** P0
- **Riesgos:** Dar por probado con datos sintéticos lo que solo falle con uso real.
- **Validación funcional:** Regresión completa por rol y por canal.
- **Validación técnica:** Carga, caídas, dos réplicas y restauración cronometrada.
- **Validación de seguridad:** Modelo de amenazas del conjunto y, si es posible, revisión externa.
- **Puerta de salida y terminado:** Ensayo general sin diferencias y aprobación escrita del propietario.

#### Etapa 7. Corte y retirada

- **Objetivo y alcance:** Cambiar de autoridad de una vez y retirar Auth.
- **Tareas:** F9-02 (hecha) · F9-03 (hecha) · F9-04 (hecha) · F9-05 M
- **Orden:** El de su numeración. F9-05 necesita aprobación propia.
- **Dependencias:** Los [bloques 3 y 4](#solo-kroniam-sin-convivencia). La etapa 6 sigue siendo obligatoria antes de la primera persona real.
- **Prioridad:** P0. F9-03 es P1, y F9-04 y F9-05, P2
- **Riesgos:** La destrucción final es irreversible. Si antes del corte aparecen usuarios reales, vuelven las tareas de migración.
- **Validación funcional:** Recorrido completo por rol, entrando solo con KronIAM.
- **Validación técnica:** Instalación limpia y actualización sin Auth.
- **Validación de seguridad:** Ningún JWT de Auth anterior al corte da acceso.
- **Puerta de salida y terminado:** KronIAM es la única autoridad, no queda ninguna ruta de transición en el gateway y los datos de Auth se destruyen con acta.

#### Etapa 8. Mejoras que no condicionan la retirada

- **Objetivo y alcance:** Que cada canal sea un adaptador, que ninguna respuesta dependa de una espera larga y que Operations tenga límites internos comprobables.
- **Tareas:** A-10 (hecha) · A-09 A · A-11 M · A-12 A
- **Orden:** A-09 puede empezar cuando convenga. A-11 y después A-12.
- **Dependencias:** A-07, F5-03 y F7-02. Ninguna tarea de las etapas anteriores espera a esta.
- **Prioridad:** P1
- **Riesgos:** Respuestas duplicadas durante el cambio de quien toma los turnos. Solo uno los toma en cada momento.
- **Validación funcional:** WhatsApp y webchat con toma humana, baja durante la generación y reinicio a mitad.
- **Validación técnica:** Caída de Agents, Email y Baileys con recuperación sin intervención.
- **Validación de seguridad:** Firmas inválidas, repetición de eventos y supresión aplicada en el tenant correcto.
- **Puerta de salida y terminado:** Cero duplicados en los ensayos de interrupción, supresión automática tras un rebote permanente y CI que rechaza una dependencia no permitida entre módulos.

**Fuera de las etapas:** F7-03 (P2), que no condiciona nada, y F4-01, F4-02 y F9-01, que [no hacen falta sin usuarios reales](#sin-usuarios-reales).

### Tareas de arquitectura

##### A-01 · Salida HTTP única

- **Prioridad y estado:** P0 · `Hecha` el 22 de diciembre de 2026
- **Objetivo y alcance:** Un solo cliente, [outbound.py](backend/operational/app/core/outbound.py), para las llamadas de Operational a direcciones externas, con la misma política de destino, redirecciones, tiempo y tamaño (H14).
- **Dependencias:** Ninguna.
- **Componentes:** Worker, conectores, MCP y webchat de `backend/operational`.
- **Riesgos y mitigación:** Bloquear un destino legítimo: cada rechazo lleva un código propio (`outbound_*`). El cliente ignora las variables de proxy: una instalación que salga a Internet solo por proxy necesita una excepción antes de actualizar.
- **Aceptación:** Cumplida. Solo HTTPS a direcciones públicas, conectando a la dirección comprobada. Sin seguir redirecciones, con tiempo total y tamaño limitados. Los servicios internos usan otra función, que solo admite direcciones de configuración.
- **Pruebas:** [test_outbound.py](backend/operational/tests/test_outbound.py), con un servidor TLS real: destinos no permitidos, cambio de DNS, certificado ajeno, redirección, respuesta grande y lenta. En Windows y Linux, más una llamada real a Google y las suites de Auth, Operational y Agent. Una prueba impide abrir conexiones desde otro módulo.
- **Reversión:** Revertir la integración afectada, no la política común.
- **Límites:** No se probó con cuentas reales de Meta, HubSpot o MCP, ni con el stack Compose. El tiempo máximo no incluye la resolución DNS. KronIAM, el BFF y el control de sesión de Baileys conservan sus clientes, que solo llaman a direcciones de configuración.

##### A-02 · Trazabilidad y señales

- **Prioridad y estado:** P1 · `Hecha` el 22 de diciembre de 2026
- **Objetivo y alcance:** Seguir una operación entre servicios y detectar un proceso parado o una cola atrasada (H13).
- **Dependencias:** Ninguna.
- **Componentes:** Auth, Operational (API y worker), Agent, Mail, Baileys y el healthcheck del worker en Compose.
- **Cómo funciona:**
  - `X-Correlation-ID` identifica la operación y `X-Request-ID` cada salto. Viajan solo entre servicios propios, nunca a terceros.
  - Baileys deriva el identificador de la clave aleatoria del mensaje, sin el teléfono. Por eso se conserva tras un reinicio o una reentrega, sin migración de tenants.
  - Los trabajos del outbox guardan el identificador de la petición que los creó, y el worker lo recupera al ejecutarlos.
  - Registros JSON con una lista cerrada de campos: [json_logs.py](backend/operational/app/core/json_logs.py). El registro de accesos anterior desaparece porque escribía la URL completa, que puede llevar un teléfono.
  - El worker deja un latido antes de cada trabajo: [worker_heartbeat.py](backend/operational/app/services/worker_heartbeat.py).
  - Métricas en `GET /internal/metrics` de Operational y Agent, y en `GET /internal/baileys/metrics`, siempre con credencial interna.
- **Riesgos y mitigación:** Datos personales en registros o etiquetas: las etiquetas salen de listas cerradas y de la plantilla de la ruta. Un identificador formado solo por 7 a 15 dígitos se sustituye, porque puede ser un teléfono.
- **Aceptación:** Cumplida en una pila Compose aparte. Un mensaje de WhatsApp sintético se reconstruyó con un solo identificador: 13 líneas de Baileys, Operational y Agent. Con el worker colgado, el contenedor pasó a `unhealthy` a los 42 s y la métrica a 0 a los 40 s. Con el worker parado, la métrica cambió a los 41 s.
- **Pruebas:** [test_trace_and_signals.py](backend/operational/tests/test_trace_and_signals.py), [trace.test.mjs](backend/baileys/test/trace.test.mjs) y una por cada uno de los demás servicios: recorrido por WhatsApp, webchat y worker, trabajo `unknown` y atrasado visibles, identificadores malformados y búsqueda de correos, teléfonos y tokens. Smoke de demo correcto. Ningún dato personal en las 302 líneas JSON que produjo.
- **Línea base:** 19 mensajes seguidos en un portátil compartido con otras cargas, con el modelo local y sin errores. Sirve para comparar, no como objetivo.

| Paso | Mediana | Máximo |
| --- | --- | --- |
| Turno completo en Agent | 65 ms | 206 ms |
| Admitir el mensaje (`turns/enqueue`) | 49 ms | 141 ms |
| Reclamar el turno (`turns/next`) | 36 ms | 112 ms |
| Autorizar el envío (`begin-send`) | 34 ms | 94 ms |
| Guardar la respuesta (`prepare`) | 28 ms | 53 ms |
| Consultar consentimiento | 13 ms | 39 ms |

- **Reversión:** `METRICS_ENABLED=false`. Las cabeceras y la tabla `worker_heartbeats` son compatibles con la versión anterior.
- **Límites:**
  - Son señales, no avisos: nada las recoge ni alerta todavía. Compose marca el worker como `unhealthy`, pero no lo reinicia.
  - Sin conexión real a WhatsApp, a un modelo externo ni a Resend.
  - Los acuses de entrega de WhatsApp no llevan el identificador del mensaje original.
  - Faltan como métricas la espera de introspección, las renovaciones, las sesiones y el consumo del modelo. Auth y Mail solo tienen registros.
  - Los contadores HTTP son de cada proceso y se pierden al reiniciar. Con varias réplicas del worker, el latido compartido solo falla cuando paran todas; el healthcheck sí es de cada una.
  - Un barrido de retención de más de 40 s en un solo tenant puede marcar el worker como `unhealthy` sin estarlo.
  - El arranque de gunicorn, las migraciones, nginx, PostgreSQL, Redis y KronIAM no usan este formato.

##### A-03 · Roles por servicio en PostgreSQL

- **Prioridad y estado:** P0 · `Hecha` el 22 de diciembre de 2026
- **Objetivo y alcance:** Que cada servicio entre con su rol y solo alcance sus schemas (H3).
- **Dependencias:** Ninguna.
- **Componentes:** [database_roles.sql](deploy/bootstrap/database_roles.sql), [initialize.py](deploy/bootstrap/initialize.py), `postgres-roles` en [infrastructure.yml](deploy/compose/infrastructure.yml) y el arranque de Auth.
- **Diseño:** Un paso repetible, previo a los servicios, crea los dos roles y traspasa schemas, tablas, vistas, secuencias, funciones y tipos. Reconoce los tenants por el prefijo `tenant_`, que Operational impone, sin leer ninguna tabla. En `public` solo mueve lo que era del operador. [Permisos, actualización y base propia](deploy/README.md#roles-de-postgresql).
- **Riesgos y mitigación:** Una tabla en uso puede bloquear el traspaso: todo va en una transacción con 60 s de espera, así que se completa o no cambia nada.
- **Aceptación:** Cumplida. Auth no lee `operational`, `public` ni los tenants, y Operational no lee `auth_`. Aprovisionar, actualizar y purgar funcionan sin superusuario.
- **Pruebas:** [test_database_roles.py](backend/operational/tests/test_database_roles.py): matriz de permisos, tenants `v3–v22` del superusuario y de otro propietario, purga, vuelta al superusuario y base nueva. En Compose, con datos sintéticos: arranque estándar y demo desde cero, actualización de un volumen *Flowkron* con 235 objetos, vuelta a la versión anterior, rotación de ambas contraseñas y restauración de una copia. El smoke comprueba ahora los permisos en cada ejecución de la CI.
- **Reversión:** Desplegar la versión anterior, que usa el superusuario. Lo que cree entretanto se traspasa al volver a actualizar.
- **Límites:**
  - Un `.env` privado con `DATABASE_URL` u `OPERATIONAL_DATABASE_URL` conserva su credencial.
  - API y worker comparten rol, y ese rol alcanza todos los tenants: el aislamiento entre ellos sigue siendo de la aplicación.
  - Falta probarlo en un PostgreSQL gestionado, donde el operador no es superusuario.

##### A-04 · Redis por servicio

- **Prioridad y estado:** P1 · `Hecha` el 22 de diciembre de 2026
- **Objetivo y alcance:** Credencial y prefijo propios para cada servicio (H4), y sitio reservado para las sesiones del BFF.
- **Dependencias:** Ninguna.
- **Componentes:** [initialize.py](deploy/bootstrap/initialize.py), `redis` en [infrastructure.yml](deploy/compose/infrastructure.yml) y la dirección de Redis de cada servicio, que ahora se lee de su volumen de configuración.
- **Diseño:** Un usuario por servicio, limitado por prefijo y por comando. Operational y Agent solo leen las revocaciones. Los prefijos no cambian, así que no hay datos que migrar. [Claves, caducidades y operación](deploy/README.md#usuarios-de-redis).
- **Riesgos y mitigación:** El `.env.example` anterior traía una dirección sin contraseña que habría dejado fuera a quien lo copió: `init` la ignora.
- **Aceptación:** Cumplida. Un servicio no puede leer ni borrar claves de otro, y sin credencial no hay acceso.
- **Pruebas:** El smoke evalúa la matriz de usuario, prefijo y comando en cada ejecución de la CI. [test_bootstrap_credentials.py](backend/operational/tests/test_bootstrap_credentials.py) cubre las direcciones antiguas y externas. En Compose, con datos sintéticos, una sesión cerrada siguió cerrada en los tres servicios tras actualizar, agotar la memoria, cortar Redis de golpe y volver a la versión anterior.
- **Reversión:** Desplegar la versión anterior, con los mismos datos.
- **Límites:**
  - Un corte brusco puede perder el último minuto de cambios.
  - No hay tope de memoria. Si se agotara, Redis rechaza escrituras: las revocaciones existentes se respetan, pero Auth responde 500 y no puede registrar otras nuevas.
  - Con un Redis propio, todos los servicios menos Mail usan la credencial que indique el operador.
  - El tráfico va sin cifrar dentro de las redes de Compose.

##### A-05 · Gateway NGINX en paralelo

- **Prioridad y estado:** P0 · `Hecha` el 23 de diciembre de 2026
- **Objetivo y alcance:** Añadir el gateway con la [tabla de rutas](#rutas-del-gateway), sin mover todavía el tráfico (H1).
- **Dependencias:** A-02.
- **Componentes:** [nginx.conf.template](deploy/gateway/nginx.conf.template), [gateway.yml](deploy/compose/gateway.yml), los hosts permitidos de Auth y la CI.
- **Diseño:**
  - Imagen oficial fijada por digest, sin privilegios ni disco escribible. Un host por superficie, con nombres `*.kronflow.localhost` hasta F1-03. [Uso y certificado](deploy/README.md#gateway).
  - Una ruta sale del gateway ya normalizada, así que `..`, `//` o `%2f` no alcanzan una interna.
  - Sobrescribe `X-Forwarded-For` y `X-Forwarded-Proto`, y elimina las credenciales entre servicios que lleguen de fuera.
  - Nunca repite una petición, ni siquiera por una conexión reutilizada que se cierra: abre una nueva cada vez.
  - Es el único que envía `Strict-Transport-Security`. Las demás cabeceras son de cada servicio.
  - El formulario de contacto va directo a Auth, no a través de la landing, para no perder la dirección del cliente. La solicitud de datos (`dsar`) no se publica.
  - En el host del CRM, `/operational` no da acceso a `ingest` ni a `public`: entran por el de la API.
- **Riesgos y mitigación:** Un `.env` que fije `DJANGO_ALLOWED_HOSTS` rechaza los hosts nuevos con 400: está avisado en la guía y en el CHANGELOG.
- **Aceptación:** Cumplida, salvo `/bff/*`, que quedó para A-08. El stack arranca con el mismo comando.
- **Pruebas:** [gateway_smoke.py](deploy/bootstrap/gateway_smoke.py), dentro del smoke estándar y del de demo en cada ejecución de la CI:
  - 14 direcciones que cubren las rutas de la tabla, y 47 no publicadas o disfrazadas, que responden 404.
  - Contacto con CSRF, adjunto de 10 MB idéntico al bajar, uno mayor rechazado y voz por WebSocket.
  - Servicio parado y de vuelta sin reiniciar el gateway, y registros sin credenciales, rutas ni direcciones.
  - Aparte, con servidores de eco: cabeceras falsificadas, escritura fallida sin repetir, HTTP/2 y recuperación en 3 s tras cambiar la IP de un servicio.
- **Reversión:** Retirar `gateway.yml`. Nadie depende de él aún.
- **Límites:**
  - KronIAM recibe las peticiones, pero solo contesta en sus rutas de salud: rechaza un host que no es su dirección pública. Resuelto en F2-02.
  - Sin puerto 80 y sin comparar la latencia con la línea base.
  - No se probó con webhooks reales de Meta, Twilio, Shopify, Mercado Pago ni Resend.

##### A-06 · Identidad de red y límites

- **Prioridad y estado:** P0 · `Hecha` el 23 de diciembre de 2026
- **Objetivo y alcance:** Que cada servicio conozca la IP real solo a través del gateway y que los límites funcionen con varias réplicas (H6).
- **Dependencias:** A-04, A-05.
- **Componentes:** [network.py](backend/operational/app/core/network.py), [admission.py](backend/operational/app/core/admission.py), [rate_limit.py](backend/operational/app/core/rate_limit.py) y el [gateway](deploy/gateway/nginx.conf.template).
- **Diseño:**
  - `TRUSTED_PROXY_COUNT` vale ahora para Auth y Operational, con la misma regla. Vale `1` desde A-07, que cerró los puertos directos: con ellos abiertos, cualquiera podría falsificar la dirección.
  - La cuota de ingesta por origen, 600 por minuto, se comparte en Redis. El tope de 3.000 sigue siendo de cada proceso, porque lo protege a él.
  - El gateway corta a 50 peticiones por segundo y cliente, con ráfagas de 200. No limita webhooks ni ingesta: los proveedores envían mucho desde pocas direcciones.
  - Cada credencial de integración (leads, MCP y voz) admite 600 peticiones por minuto. Antes no tenían límite.
  - **Corregido de paso:** con Redis caído, la pausa entre intentos vencía antes de empezar y cada petición volvía a esperar. El aviso escribía además la clave, que puede llevar una IP.
- **Riesgos y mitigación:** Una integración que supere las 600 por minuto recibe ahora `429` con `Retry-After`. Se ajusta con `CREDENTIAL_RATE_LIMIT_PER_MINUTE`.
- **Aceptación:** Cumplida con `TRUSTED_PROXY_COUNT=1`. Dos clientes tras el gateway tienen cuotas separadas y una cabecera falsa no cambia la cuota.
- **Pruebas:** [test_network_limits.py](backend/operational/tests/test_network_limits.py). En Compose, con Redis real y dos réplicas de Operational tras el gateway:

| Caso | Resultado |
| --- | --- |
| Un cliente envía 700 | 601 admitidas y 99 con `429`, repartidas entre las dos réplicas |
| El mismo, con una dirección falsa | `429` en las 20 |
| Otro cliente a la vez | Las 20 admitidas |
| Redis caído, 50 peticiones | 4,1 s en total la primera vez, antes 19,5 s. Después, 300 en 0,7 s |
| Límite del gateway, 800 peticiones a un servidor de prueba | Webhooks sin ningún `429`. En webchat, `429` a más de la mitad |

- **Reversión:** `TRUSTED_PROXY_COUNT=0` y acceso directo.
- **Límites:**
  - Dos réplicas pueden admitir alguna petición de más cuando coinciden en el último hueco.
  - `KRONIAM_TRUSTED_PROXIES` quedó para F2-02, ya hecha.
  - Los webhooks de proveedores solo tienen la firma: no hay un límite por credencial.

##### A-07 · Traslado del tráfico y redes separadas

- **Prioridad y estado:** P0 · `Hecha` el 23 de diciembre de 2026
- **Objetivo y alcance:** Pasar todo el tráfico por el gateway y aplicar las [redes objetivo](#datos-y-redes) (H1, H2).
- **Dependencias:** A-05, A-06.
- **Componentes:** [networks.yml](deploy/compose/networks.yml), [diagnostics.yml](deploy/compose/diagnostics.yml), los argumentos de build de las apps y [network_smoke.py](deploy/bootstrap/network_smoke.py).
- **Diseño:**
  - El CRM llama a las tres API en su propio origen. Ya no hay CORS entre ellos.
  - Las imágenes salen por `/media/` del CRM. Las direcciones antiguas guardadas en la base se traducen al leerlas, sin migrar datos.
  - `TRUSTED_PROXY_COUNT` vale `1` en Compose.
  - Siete redes, cuatro de ellas sin salida a Internet. Los nombres antiguos de los servicios siguen resolviendo.
  - Los puertos directos quedan en un archivo opcional, solo en loopback.
  - **Corregido de paso:** los correos de campaña salían sin enlace de baja en Compose, porque faltaba su dirección pública. El CRM ofrecía un script de webchat que no existe. La landing se veía casi sin estilos, porque su política de contenido bloqueaba la hoja.
- **Riesgos y mitigación:** Hay que iniciar sesión otra vez, porque el navegador la guarda por origen. Un `.env` con las direcciones anteriores necesita un cambio previo. Ambos avisos están en la [guía](https://github.com/Blandskron/KronFlow/blob/a5148f6/deploy/README.md#actualizar-desde-los-puertos-directos) y en el CHANGELOG.
- **Aceptación:** Cumplida. Desde fuera solo responden el gateway y KronIAM en loopback. Email, Agents y Baileys no alcanzan PostgreSQL. Los dos smokes pasan por la nueva entrada.
- **Pruebas:** El smoke comprueba en cada ejecución de la CI los puertos publicados y qué alcanza cada contenedor: PostgreSQL, Redis, Operational e Internet. Además, en local:

| Caso | Resultado |
| --- | --- |
| Actualizar una instalación con datos | 47 s. Contacto y avatar intactos, y puertos anteriores cerrados |
| Sesión abierta antes del cambio | Su token sigue sirviendo por el gateway y se renueva |
| Recorrido del CRM en Chromium | Entrada, recarga y seis pantallas. Solo llama al gateway y a las fuentes de Google. Ninguna respuesta de error |
| Vuelta a los puertos directos con el archivo de diagnóstico | 45 s, mismos datos |
| Vuelta a la versión anterior, y otra vez a esta | 43 y 44 s, mismos datos |

- **Reversión:** [Archivo de diagnóstico y direcciones anteriores](deploy/README.md#diagnóstico), o la versión anterior. Ambas ensayadas.
- **Límites:**
  - Sin puerto 80 ni certificado público: dependen de F1-03.
  - Los webhooks usan la dirección nueva solo cuando se registran en cada proveedor. No se probó con proveedores reales.
  - Google no acepta `*.localhost`: el acceso con Google en local necesita `localhost` como host del CRM o un dominio.
  - Auth, Agents y Email comparten `edge` con el gateway y podrían llamarse entre sí. Lo limita la credencial por pareja.
  - `egress` no restringe destinos. No se comparó la latencia con la línea base.

##### A-08 · BFF como servicio propio

- **Prioridad y estado:** P0 · `Hecha` el 23 de diciembre de 2026. Desactivado por defecto
- **Objetivo y alcance:** Mover el piloto a su propia imagen, sin código ni credenciales de Operational, conservando su comportamiento.
- **Dependencias:** A-04, A-05, F7-02.
- **Componentes:** [backend/bff](backend/bff/README.md), [bff.yml](deploy/compose/bff.yml), el gateway y la CI.
- **Diseño:**
  - Nació apagado, tras un perfil de Compose. Desde F4-03 arranca con el resto.
  - Usuario de Redis propio, limitado a `kronflow:bff:*`, y clave de cifrado generada por `init`. Sin red hacia PostgreSQL.
  - Un lector de cuerpos, un cliente HTTP y unos registros propios sustituyen lo que importaba de Operational.
  - **Corregido de paso, en ambas copias:** elegir empresa fallaba con el usuario limitado de Redis, porque el comando nombraba una clave fuera de su prefijo.
- **Riesgos y mitigación:** Las dos copias podían divergir: una prueba exigió que coincidieran hasta que F3-03 retiró la anterior.
- **Aceptación:** Cumplida. La imagen no contiene el dominio ni la contraseña de PostgreSQL, y `run_bff.py` da el mismo resultado que antes.
- **Pruebas:** 29 unitarias, con rotación de claves. El laboratorio completo en Chromium con KronIAM 1.0.0 y dos procesos. El smoke estándar lo arranca, comprueba su usuario de Redis y sus redes, y lo vuelve a apagar.
- **Reversión:** Volver a la versión anterior. Desde F4-03 arranca siempre y no tiene perfil.
- **Límites:** Los que tenía los resolvió [F3-03](#f3-03--bff-listo-para-producción).

##### A-09 · Límites internos de Operations

- **Prioridad y estado:** P1 · `Lista`
- **Objetivo y alcance:** Ordenar el monolito por dominios con dependencias permitidas, sin cambiar rutas, tablas ni comportamiento (H9).
- **Subtareas:** Asignar cada módulo a un dominio: administración, contactos y consentimiento, conversaciones, ventas, campañas, automatización e IA, integraciones, privacidad y núcleo. Escribir las dependencias permitidas y comprobarlas en CI con la situación actual como punto de partida. Separar el arranque de schemas de las utilidades que usan 24 módulos. Cambiar `HTTPException` por errores de dominio, empezando por lo que ejecuta el worker.
- **Dependencias:** Ninguna.
- **Componentes:** `backend/operational/app`.
- **Riesgos y mitigación:** Un cambio enorme e imposible de revisar: un dominio por cambio y sin mezclar funcionalidad.
- **Aceptación:** La CI falla ante una dependencia nueva no permitida. El worker no depende de FastAPI. OpenAPI idéntico.
- **Pruebas:** Suite completa por cambio, comparación de OpenAPI y matriz `v3–v22`.
- **Reversión:** Revertir el dominio afectado.

##### A-10 · Rebotes y quejas de correo

- **Prioridad y estado:** P1 · `Hecha` el 23 de diciembre de 2026
- **Objetivo y alcance:** Que un rebote permanente o una queja suprima el contacto en su tenant (H12). Retoma MAIL-20.
- **Dependencias:** A-07, F7-02.
- **Componentes:** [webhooks.py](backend/mail/app/webhooks.py) y [email_event_service.py](backend/operational/app/services/email_event_service.py).
- **Diseño:**
  - Email entrega el evento con el identificador del envío, nunca con la dirección, y no lo da por visto hasta que Operations confirma.
  - `email_deliveries` relaciona ese identificador con su tenant durante 90 días. Es una tabla común, sin direcciones y sin migración de tenant.
  - El evento actualiza la campaña o el mensaje, y registra supresión y auditoría en la misma transacción.
  - Un evento que llega antes de que el worker anote el envío se pide de nuevo, así que no se pierde.
- **Aceptación:** Cumplida. Tras un rebote permanente, la siguiente campaña excluye al contacto. Uno temporal no lo suprime.
- **Pruebas:** [Operational](backend/operational/tests/test_email_events.py) y [Mail](backend/mail/tests/test_email_events.py): firma inválida, repetido, desconocido, adelantado, misma dirección en dos tenants, tenant suspendido y caducidad. En Compose, con eventos firmados por el gateway: con Operations parado respondió 503, el reintento suprimió, el repetido no hizo nada, la campaña siguiente envió un correo menos y ningún registro contenía la dirección.
- **Reversión:** `MAIL_OPERATIONAL_SERVICE_URL=` vacía. El registro anterior continúa y las supresiones guardadas se conservan.
- **Límites:**
  - Solo cubre campañas y conversaciones. Los avisos internos, el contacto y los correos de Auth no se relacionan con ningún envío.
  - Tampoco los correos enviados antes de actualizar, ni los que quedaron sin respuesta (`unknown`).
  - En una conversación, un rebote se ve como «fallido», sin distinguir el motivo.
  - Eventos sintéticos: no se probó con Resend real.

##### A-11 · Webchat durable

- **Prioridad y estado:** P1 · `Pendiente`
- **Objetivo y alcance:** Aceptar el mensaje, generar la respuesta fuera de la petición y entregarla después (H11).
- **Subtareas:** Generalizar la cola de turnos a varios canales de forma aditiva. Ejecutar la llamada a Agents en el worker, con cupo propio para no frenar otros efectos. Entregar por la consulta de mensajes existente. Cancelar o descartar una respuesta que llega tarde.
- **Dependencias:** A-02.
- **Componentes:** `webchat_service.py`, turnos, worker, `backend/agent`.
- **Riesgos y mitigación:** El widget ya instalado espera la respuesta en la misma llamada: mantener ese modo y ofrecer el nuevo por versión. Una migración de tenant nueva exige subir versión y probar la matriz.
- **Aceptación:** Un modelo lento no bloquea la petición ni produce respuesta doble. La toma humana detiene la automática.
- **Pruebas:** Agente lento, caído y duplicado, reinicio del worker y widget anterior.
- **Reversión:** Volver al modo síncrono por widget.

##### A-12 · Baileys como adaptador

- **Prioridad y estado:** P1 · `Pendiente`
- **Objetivo y alcance:** Que Operations decida consentimiento, textos y llamada a Agents, y Baileys solo conecte, envíe y dé recibos (H10).
- **Subtareas:** Mover a Operations los comandos `ACEPTO` y `BAJA` y sus textos. Hacer que el worker tome los turnos de WhatsApp. Enviar por la ruta de mensajes existente. Retirar la credencial de Baileys en Agents. Quitar las rutas de laboratorio sin consumidor, previa confirmación.
- **Dependencias:** A-11, F5-03, F7-02.
- **Componentes:** `backend/baileys`, turnos, worker, `backend/agent`.
- **Riesgos y mitigación:** Dos consumidores del mismo turno: selector por tenant y drenaje antes de cambiar. Una `BAJA` debe bloquear también lo ya generado: se comprueba justo antes de enviar.
- **Aceptación:** Baileys no conoce la dirección de Agents. Sin nuevo QR. Mismo resultado en todos los casos de turnos.
- **Pruebas:** Interrupción en cada etapa, `BAJA` durante la generación, envío incierto, reinicio y cuenta autorizada al final.
- **Reversión:** Devolver el tenant al modo anterior tras drenar.

##### A-13 · BFF como única interfaz del CRM

- **Prioridad y estado:** P1 · `Hecha` el 24 de diciembre de 2026
- **Objetivo y alcance:** Que el CRM solo hable con el BFF y que la CSP impida cualquier otra dirección (H7).
- **Componentes:** [auth.interceptor.ts](frontend/app/src/app/core/interceptors/auth.interceptor.ts), [nginx.conf](frontend/app/nginx.conf), [nginx.conf.template](deploy/gateway/nginx.conf.template).
- **Diseño:** El CRM no recibe direcciones de API al construirse. Su CSP limita `connect-src` a `'self'`. El gateway responde 404 en `/auth`, `/operational` y `/agent`.
- **Aceptación:** Cumplida. Ningún dato sale del origen y ningún token llega al navegador. Fuera de él solo se piden las fuentes tipográficas de Google.
- **Pruebas:** El laboratorio de navegador captura cada petición y falla si alguna llama a otra API. El smoke comprueba los 404.
- **Límites:** WhatsApp sigue preguntando cada 2,5 s mientras muestra un QR, y la bandeja cada 10 s. Su coste se mide en F8-02, y con él se decide si componer respuestas.
- **Reversión:** Volver a la versión anterior con su copia.

##### A-14 · Capacidad y recuperación conjunta

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Demostrar que el conjunto escala y se recupera, con el RPO y el RTO de F1-03, y proponer los umbrales de carga y disponibilidad.
- **Subtareas:** Dos réplicas de Operations, Agents, BFF y worker. Reparto justo entre tenants y cupo por tipo de efecto. Límite de conexiones a PostgreSQL. Copia coordinada de bases, adjuntos, claves y credenciales de WhatsApp. Guía de restauración en orden, con las bajas reaplicadas.
- **Dependencias:** A-02, A-07, F1-03, F2-04.
- **Componentes:** Todos, `deploy/README.md`, `RELEASE_READINESS.md`.
- **Riesgos y mitigación:** Copias tomadas en momentos distintos: definir qué se reconcilia y cómo. Un tenant con una campaña grande retrasa a los demás: medirlo antes de cambiar el reparto.
- **Aceptación:** Sin duplicados con dos workers. Una campaña grande no retrasa las respuestas humanas más del límite acordado. Restauración completa dentro del RTO y el RPO.
- **Pruebas:** Carga creciente, réplica eliminada a mitad, restauración en un equipo limpio y comprobación de bajas.
- **Reversión:** Volver a una réplica. No cambia datos.

## Roadmap de migración a KronIAM

**Objetivo.** Adoptar KronIAM (`blandskron/kroniam:1.1.0`) como proveedor de identidad y retirar `backend/auth` por completo, sin perder capacidades de KronFlow y usando solo interfaces públicas y documentadas de KronIAM.

**Estado del 26 de diciembre de 2026.** KronIAM 1.1.0 es el único emisor y `backend/auth` ya no existe: el propietario aprobó F9-04. Queda F9-05, los datos y claves que Auth dejó en instalaciones anteriores, y necesita su propia aprobación. El [diagnóstico inicial](#fase-1-auditoría-y-diagnóstico) es del 22 de diciembre, sobre `e8b9212`.

**Cómo leerlo.** [Capacidades y brechas](#kroniam-100-capacidades-y-brechas) · [Inventario de Auth](#inventario-y-destino) · [Decisiones](#decisiones-de-arquitectura) · [Contrato objetivo](#contrato-objetivo-y-coexistencia) · [Fases](#fases-y-tareas) · [Criterios obligatorios](#criterios-obligatorios-y-dónde-se-validan) · [Historial](#historial-tareas-01-a-23)

### KronIAM 1.0.0: capacidades y brechas

Fuente: documentación de la etiqueta [`v1.0.0`](https://github.com/Blandskron/KronIAM/tree/v1.0.0), commit `7d62434`. Índice de la imagen en Docker Hub: `sha256:ed891092c202f29339f5c445661fee2bd3cf5195a5e9b549771a83d5cca75c7e`, para `amd64` y `arm64`. **Descargada y ejecutada en KronFlow el 22 de diciembre de 2026** en `amd64`, con ese digest, ese commit en su etiqueta OCI y SBOM adjunto. No lleva procedencia (B10).

**Imagen en uso.** `blandskron/kroniam:1.1.0`, fijada en [kroniam.yml](deploy/compose/kroniam.yml) el 24 de diciembre de 2026. Commit `9bda1ab`, índice `sha256:e330b80cc0d1c13a98dff80e30de6b070529bd4e477794b6deb729dfccbbfbbb`. Antes se seguía `latest`. La tabla siguiente describe 1.0.0; lo que cambia en 1.1.0 está debajo.

- **Documentado:** lo afirma KronIAM en 1.0.0.
- **Verificado:** KronFlow lo probó con la imagen 1.0.0 y datos sintéticos ([tareas 21 a 23](#historial-tareas-01-a-23) y F2-01).

| Capacidad | Documentado en 1.0.0 | Verificado en KronFlow |
| --- | --- | --- |
| Código con PKCE S256, descubrimiento, JWKS, `iss` en la respuesta | Sí, PKCE obligatorio para todo cliente | 1.0.0 |
| Tokens de acceso | [Opacos](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/contrato.md), 10 minutos. Su forma no es contrato | 1.0.0 |
| Renovación, revocación, introspección y salida | Sí. Renovación de 30 días con rotación. La salida también por `POST`, nuevo en 1.0 | 1.0.0. Salida por `POST` con `latest` |
| Rotación de la clave de firma | Sí, con solapamiento y `--compromised` | 1.0.0 |
| Correo SMTP, verificación, recuperación, registro abierto y código | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/correo.md), desactivados por defecto. KronIAM los probó con un servidor simulado | No |
| TOTP, códigos de recuperación, passkeys, Google, Microsoft, GitHub y OIDC | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/acceso.md). Los proveedores se probaron con simulaciones | Solo TOTP, con `latest` |
| Organizaciones, grupos, invitaciones y políticas de acceso | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/organizaciones.md), desde la consola | Solo `organization` y la política de segundo factor, con `latest` |
| Importación de personas | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/importar.md): repetible, con ensayo y correspondencia de `sub`. Sin contraseñas, roles ni factores | No |
| Exportar y borrar la propia cuenta | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/personas.md#tus-datos), por la persona en su cuenta | No |
| PostgreSQL, TLS, copia y actualización | [Sí](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/produccion.md), con Compose de producción | PostgreSQL y TLS, con `latest` (1.0.1). Copia y restauración, solo con SQLite |
| `client_credentials` | [Solo para leer el directorio de miembros](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/organizaciones.md#directorio-de-miembros-para-una-aplicación) | No |

**Qué aporta 1.1.0.** [Cambios](https://github.com/Blandskron/KronIAM/blob/v1.1.0/CHANGELOG.md).

| Novedad | Uso en KronFlow |
| --- | --- |
| Alta directa con `prompt=create` | «Crear cuenta» del CRM y de la landing, si KronIAM la anuncia |
| `kroniam config apply` | [Correo y registro](deploy/README.md#correo-de-kroniam) con un archivo repetible |
| La introspección devuelve `iat` | Comprobado en el laboratorio. Todavía sin uso: el momento de emisión se deduce de `exp` (B3) |
| Cambiar el correo de la propia cuenta | Cierra B8. KronFlow lo actualiza en la entrada siguiente |
| Servicios y agentes con identidad propia | Cierra B1. No hace falta para retirar Auth: se evalúa en F7-03 |
| Cambiar un secreto sin parar | La rotación de clientes de KronFlow aún no lo usa |

**Brechas reevaluadas.** Un bloqueo se cierra solo con la evidencia indicada en su tarea.

| ID | Brecha en 1.0.0 | Efecto en KronFlow | Estado y tarea |
| --- | --- | --- | --- |
| B1 | [Sin cuentas de servicio, claves de API ni identidades de agente](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/13-roadmap.md) (E6 y E7 sin hacer) | KronIAM no puede sustituir credenciales de máquina | **Cerrada en 1.1.0**, sin probar aquí. Las de Auth no tenían consumidor y F7-01 las retiró. F7-03 |
| B2 | API [solo de lectura](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/12-interfaces-y-documentacion.md#api). Sin SCIM ni webhooks | KronFlow no puede crear, invitar ni suspender personas en KronIAM, ni recibe aviso de bajas | Persiste. Se diseña sin ello. F4-01, F5-02, F5-04 |
| B3 | La introspección no da `acr` ni `auth_time`. `iat`, desde 1.1.0 | Las API no saben si hubo MFA. El momento de emisión se deduce de `exp` | Persiste. F3-05 |
| B4 | La salida [no avisa a las demás aplicaciones](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/contrato.md#salir) | Cerrar sesión en KronIAM no cierra la del CRM | Persiste. F3-04 |
| B5 | Un recurso por aplicación | Dos autorizaciones encadenadas, una para Operational y otra para Agent | Persiste. Resuelto en el BFF y verificado con 1.0.0 |
| B6 | No se importan contraseñas ni factores | Cada persona fija contraseña (15 caracteres o más) y reinscribe su MFA | Persiste por diseño. Sin efecto mientras no haya usuarios reales |
| B7 | Activar a cada persona importada exige un enlace creado en la consola | Coste manual. No se documenta una activación por lotes | Persiste. Sin efecto mientras no haya usuarios reales |
| B8 | [El correo de una cuenta no se puede cambiar](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/guias/personas.md#sesiones-y-contraseña) | Hay que corregirlo antes de importar | **Cerrada en 1.1.0**: cada persona cambia el suyo si KronIAM tiene correo |
| B9 | [Una sola réplica](https://github.com/Blandskron/KronIAM/blob/v1.0.0/CHANGELOG.md) | KronIAM es punto único de fallo del acceso humano | Persiste. Aceptado en F1-03, prueba en F8-02 |
| B10 | [Sin revisión de seguridad externa](https://github.com/Blandskron/KronIAM/blob/v1.0.0/SECURITY.md), sin plazo de respuesta, un solo mantenedor, imagen sin firma ni procedencia | Riesgo para datos reales | Persiste. Aceptado en F1-03 mientras no haya usuarios reales. F8-01 |
| B11 | [Conformidad OIDC](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/conformidad/README.md): 2 módulos pasan, 30 fallan y 3 se omiten, medida con una versión anterior a la 1.0. KronIAM atribuye 27 fallos a exigir PKCE | No afecta a clientes con PKCE, pero no hay resultado de 1.0.0 | Persiste. F2-03 cubre nuestro uso |
| B12 | Latencia de introspección sin medir con red y TLS | Se consulta en cada petición | Persiste. F8-02 |
| B13 | [El issuer no se puede cambiar](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/09-imagen-y-operacion.md#cambios-en-una-instalación-en-uso) sin migrar cada cliente. Las passkeys dependen del dominio | El dominio definitivo se elige antes de la primera persona real | Decisión. F1-03 |
| — | Falta de versión estable, correo, MFA, Google, importación y privacidad personal en las versiones previas | Eran los bloqueos de las antiguas tareas 21 y 24 | Documentado, y verificado solo el segundo factor. El SMTP y los proveedores externos necesitan cuentas reales. F8-03 |

**Brechas propias de KronFlow**, halladas al auditar el código de las tareas 12 a 23.

| ID | Hallazgo | Tarea |
| --- | --- | --- |
| K1 | Las API distinguen el emisor por [la forma del token](backend/operational/app/core/external_identity.py) (`is_opaque`), que KronIAM excluye de su contrato. **Resuelta:** lo decide el canal | F3-02 |
| K2 | Operational no sabía cómo había entrado la persona ni comprobaba MFA. **Resuelta:** el BFF lo firma y Operational lo verifica | F3-05 |
| K3 | Una persona sin tenant activo no obtenía sesión en el BFF. **Resuelta:** recibe una limitada, desde la que crea su empresa o responde a una invitación | F3-03, F5-01 |
| K4 | La configuración del BFF y de las API solo admite HTTPS o loopback. Rechazaría la [dirección interna](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/06-decisiones.md#adr-16) `http://kroniam:8000`. **Resuelta:** HTTP solo hacia los nombres configurados | F2-02 |
| K5 | Si KronIAM no respondía, las API contestaban 401, igual que con un token inválido. **Resuelta:** 503 | F3-02 |
| K6 | Una sesión anterior al corte podía seguir abierta hasta 10 minutos, y una respuesta en curso hasta 120 segundos. **Resuelta:** se comprueban cada 20 segundos | F3-04 |
| K7 | Las tareas 13 a 15 eran pilotos, con un tope de 500 mensajes de contacto. **Resuelta**. La base desechable, el bloqueo global y la copia completa de las tareas 12 y 22 quedaron resueltos en F4-04 | F5-03, F5-04 |
| K8 | Django Admin y el superusuario eran la administración de plataforma. **Resuelta** | F5-05 |

### Inventario y destino

Rutas de Auth relativas a `/api/v1/`, antes de retirarlo: 62 rutas, 75 operaciones y 20 modelos ([inventario](https://github.com/Blandskron/KronFlow/blob/5067af1/deploy/bootstrap/iam_baseline.json)). El destino final de cada una está en F6-01. La tabla es el plan con el que se empezó y describe el código de entonces.

| Superficie de entonces | Destino y condición de paridad |
| --- | --- |
| [Auth](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/README.md) · `auth/options, signup, signup/complete, login, google, email/*, password/*, mfa/*` | KronIAM controla credenciales, verificación, recuperación, federación y factores. La 1.0.0 documenta todo el ciclo, sin verificar aquí. Separar el registro personal del onboarding comercial. Mantener los flujos de Auth hasta F9-02. **F3, F4-02, F5-01** |
| `auth/refresh, verify, jwks, logout, logout-all`, `sessions/`, `security/signing-keys/` | KronIAM gestiona sesiones de identidad y claves propias. Probado en laboratorio ([tarea 22](#tarea-22-validación-por-perfil-y-autoridad-única)), sin habilitar. KronFlow conserva invalidación de acceso al producto. No transferir SigningKey, UserSession, refresh, enlaces de verificación/reset ni semillas MFA. **F3-02 a F3-04** |
| `auth/me, profile, profile/avatar, me/export, me/erase`, `audit/` | Identidad personal y auditoría IAM en el proveedor. Preferencias CRM, medios de UserProfile, AuditLog histórico, derechos sobre datos del producto y evidencias de borrado en KronFlow. Coordinar solicitudes por ámbito sin borrar una identidad compartida al salir de un tenant. **F5-04** |
| [Tenants](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/apps/tenants/models.py) · `tenants/`, onboarding, invitaciones, perfil público de privacidad, `rbac/permissions, roles, membership-roles` | Módulo de administración de KronFlow en Operational. Preservar Tenant, plan, estado y referencias de suscripción, TenantMembership, TenantInvitation, TenantRole, Permission, RolePermission y MembershipRole. Una organización IAM no implica pertenencia a un tenant. **F4-03, F4-04, F5-01, F5-02** |
| [Servicios de tenant](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/apps/tenants/services.py), TenantOperationalRuntime | Reconciliar con TenantRuntime de Operational. Trasladar provisión, ciclo de vida, rotación de ingesta, purga, semilla demo y gestión de sesión [Baileys](backend/baileys/README.md). Conservar contratos internos y efectos durables. **F5-03** |
| `auth/client-credentials, introspect`, `security/service-accounts, api-keys` | **Retiradas**, sin sustituto: ningún servicio las aceptaba. KronFlow conserva claves de ingesta, credenciales con alcance de Operational y firmas de canales. **F7-01, F7-02** |
| [Landing](frontend/landing/README.md) · `contact/csrf, messages, messages/dsar` | ContactMessage, consentimiento, retención y atención de derechos pasan al producto. Conservar cookie CSRF, X-CSRFToken, límites y protección frente a abuso. [Mail](backend/mail/README.md) mantiene envíos de producto e idempotencia. El IAM configura su correo independientemente. **F5-04, F6-03, F6-04** |
| [Angular](frontend/app/src/app/core/interceptors/auth.interceptor.ts) | Usaba bearer, X-Tenant-ID y reintento de refresh en 401. Mantener ApiResponse/ApiError y almacenamiento heredado solo para sesiones antiguas. Adaptar guards, perfil, administración, selector y mocks visuales. **F6-02** |
| [Operational](backend/operational/app/core/security.py) y [Agent](backend/agent/app/core/security.py) | Verificaban RS256, tenant y revocación Redis. El contexto incluye user_id/sub, roles y permisos, y Operational usa membership_id y subscription. El proveedor externo no tiene que emitirlos. Worker conserva outbox, consentimiento y HITL. **F3-02, F6-01** |
| [Compose](deploy/compose/backend.yml), [smoke](deploy/bootstrap/smoke.py) y [CI](.github/workflows/validate.yml) | Dependencias en esquema auth_, Redis, PEM compartido de lectura, media, bootstrap, alias, healthchecks y URLs. El smoke llama a Django y extrae un enlace del log de Auth. Reemplazar esas comprobaciones y la cobertura de privacidad antes de retirar Django. **F9-03, F9-04** |
| Django Admin, `ensure_superuser` y rol de plataforma | Administración de plataforma propia en Operational, con MFA. Ser propietario de KronIAM no concede acceso a KronFlow. **F5-05** |

### Decisiones de arquitectura

Propuestas de este roadmap. El propietario confirmó D4 y D9 en [F1-03](#f1-03--decisiones-del-propietario).

| ID | Decisión | Motivo |
| --- | --- | --- |
| D1 | KronIAM es un producto externo. Se consume su imagen, OIDC, introspección, directorio, manifiesto y órdenes documentadas. Nunca su base de datos ni su HTML | Es lo único que su contrato mantiene |
| D2 | Los tokens de acceso son opacos y se validan por introspección. El emisor lo determina el canal o la configuración, no el aspecto del token | Contrato 1.0.0 |
| D3 | La persona es `(iss, sub)`. El correo es un dato de contacto y nunca vincula | El correo puede coincidir o cambiar de dueño |
| D4 | **Una organización de KronIAM para KronFlow, no una por tenant.** El `organization` del token se compara con la esperada y no resuelve el tenant | Crear organizaciones y miembros no tiene API, el token lleva una sola y el registro abierto crea la cuenta en la inicial. Reconsiderar por cliente empresarial cuando exista API de escritura |
| D5 | Tenants, membresías, invitaciones, planes, roles y permisos quedan en Operational. Los `roles` de KronIAM no conceden nada | Son datos comerciales. El plan limita los permisos y cambia sin pasar por la identidad |
| D6 | Se mantiene el BFF de la tarea 23 para el navegador | Los tokens no llegan a Angular, une las dos audiencias y ya resolvió renovación, CSRF y varias pestañas. La alternativa, un cliente público en Angular, expone tokens a XSS |
| D7 | Introspección en cada petición, sin caché. Si F8-02 obliga a usarla, 30 segundos como máximo | KronIAM admite 60. El margen cubre el resto del camino hasta el límite de 60 segundos |
| D8 | Tres fronteras separadas: personas por KronIAM, servicios por `X-Internal-Token` y canales por clave de ingesta o firma | Una caída de KronIAM no debe parar WhatsApp, webhooks, worker ni campañas |
| D9 | KronIAM tiene su propio SMTP. `backend/mail` conserva el correo del producto | KronIAM solo habla SMTP y Mail solo ofrece HTTP |
| D10 | Contraseñas, factores, sesiones, enlaces y claves de firma no se migran | KronIAM no los admite, y copiarlos ampliaría la exposición |

### Contrato objetivo y coexistencia

```mermaid
flowchart LR
  P[Persona en el CRM] -->|cookie opaca| BFF["BFF en /bff/"]
  P -->|acceso, MFA y salida| K[KronIAM 1.1.0]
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

**Solo si hay usuarios reales** ([hoy no los hay](#sin-usuarios-reales)). Migrar por persona en todos sus tenants. Estados `legacy → linking → external → blocked`, ya probados en la tarea 22. Mientras se vincula solo autoriza Auth. Exigir reautenticación reciente en ambos lados o recuperación supervisada con prueba de titularidad y auditoría. Nunca unir por correo. En una transacción exclusiva cambiar autoridad e incrementar generación, invalidar sesiones anteriores y exigir nueva entrada. Todos los caminos de acceso, renovación, reset, alta y vinculación consultan la autoridad vigente. Desactivar mecanismos heredados para cuentas cambiadas. Sin fallback al otro emisor ante error. Separar perfiles de validación y claves por configuración de confianza, sin descubrir URLs desde tokens. Mantener compatibilidad Flowkron solo en el perfil antiguo y sin emitir valores heredados.

**Regla de reversión R.** Detener altas y cortes, bloquear temporalmente al actor, revocar sesiones nuevas y antiguas, comprobar estado actual, bajas y MFA, incrementar generación y restablecer una sola autoridad mediante recuperación verificada y nueva autenticación. Si no puede garantizarse paridad, mantener el bloqueo y recuperar el proveedor. Nunca reactivar contraseñas obsoletas, restaurar revocaciones caducadas ni perder cambios posteriores al corte. Registrar decisiones sin tokens ni PII.

### Criterios obligatorios y dónde se validan

| Criterio | Condición verificable | Tareas |
| --- | --- | --- |
| Código con PKCE S256, `state`, `nonce`, issuer, firma y audiencia | Cada valor alterado se rechaza, con 1.0.0 | F2-03, F3-03 |
| Identidad por `(iss, sub)` | Un correo coincidente hostil no accede ni vincula | F5-01, F5-02 |
| Introspección, renovación, revocación y cierre | Token revocado inactivo en la petición siguiente. Renovación única entre pestañas y procesos | F2-03, F3-03 |
| Retirada de acceso en 60 segundos como máximo | Medido de extremo a extremo para suspensión, baja, rol, tenant y autoridad | F3-04, F8-01 |
| KronIAM no disponible | Las personas reciben 503 sin datos. Canales, worker y webhooks siguen | F3-02, F8-02 |
| MFA y permisos efectivos en backend | Sin segundo factor, una acción crítica se deniega en la API, no solo en Angular | F3-05 |
| Aislamiento multi-tenant | El tenant sale de la membresía. Ni `organization` ni `X-Tenant-ID` autorizan. `schema_translate_map` sin cambios | F4-03, F8-01 |
| Planes, suscripciones, onboarding y permisos del CRM | Paridad con Auth, sin diferencias | F4-04, F5-01 |
| WhatsApp, webhooks, correo, agentes, campañas, consentimiento y HITL | Mismos resultados antes, durante y después del corte | F5-03, F6-04, F7-02, F8-03 |
| Copia y reversión | Ensayo cronometrado con conteos y huellas iguales | F2-04, F8-04 |
| Retirada de residuos de Auth | Ninguna referencia activa a JWT heredados, claves, variables, endpoints o volúmenes | F9-03 a F9-05 |

### Fases y tareas

**Prioridad.** P0 protege datos, acceso o contratos. P1 habilita la adopción. P2 retira infraestructura.
**Estado.** `Hecha`, `En curso`, `Lista` (puede empezar), `Pendiente` (espera sus dependencias), `Decisión` (espera al propietario), `Bloqueada` o `No necesaria`.
**Reglas comunes.** Un cambio por tarea. La entrada con KronIAM es la única [desde el 24 de diciembre](#solo-kroniam-sin-convivencia). Solo datos sintéticos hasta F9-02. Una única autoridad por persona en todo momento. Cada tarea ejecuta la [validación proporcional](AGENTS.md#5-validación-proporcional-paridad-con-ci) y registra aquí su evidencia y el ensayo de su reversión. «R» es la [regla de reversión](#contrato-objetivo-y-coexistencia).

```mermaid
flowchart LR
  F1[F1 Diagnóstico] --> F2[F2 KronIAM 1.0.0]
  F2 --> F3[F3 OIDC y sesiones]
  F1 --> F5[F5 Desacoplar dominio]
  F3 --> F4[F4 Administración propia]
  F5 --> F6[F6 Servicios y Angular]
  F3 --> F6
  F1 --> F7[F7 Identidades técnicas]
  F4 --> F8[F8 Validación]
  F6 --> F8
  F7 --> F8
  F8 --> F9[F9 Corte y retirada]
```

Las fases agrupan por tema. **El orden de ejecución, los riesgos por etapa y la definición de terminado están en el [roadmap de evolución](#roadmap-de-evolución)**, que intercala estas tareas con las de arquitectura (`A`).

| Fase | Resultado | Puerta de salida |
| --- | --- | --- |
| F1 | Diagnóstico y decisiones | Decisiones † firmadas y uso real medido |
| F2 | KronIAM 1.0.0 reproducible, aislado y recuperable | Contrato completo verificado en CI y restauración ensayada |
| F3 | Acceso completo con OIDC, sin datos reales | Revocación en 60 segundos o menos y MFA exigido en las API |
| F4 | Administración en el producto | Paridad sin diferencias y cero vínculos por correo |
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

- **Prioridad y estado:** P0 · `Hecha` el 22 de diciembre de 2026. El propietario confirmó que no hay usuarios reales, así que no hay instalación que medir
- **Objetivo y alcance:** Medir, con recuentos y sin datos personales, qué usa cada instalación: personas activas, inactivas, sin correo verificado, con Google, con MFA y en varios tenants. También correos duplicados o erróneos, cuentas de servicio y claves de API usadas, y tokens *Flowkron* recientes.
- **Dependencias:** F1-01.
- **Componentes:** `backend/auth`, `deploy/bootstrap/iam_baseline.py`.
- **Riesgos y mitigación:** Exponer datos personales: el informe solo da totales y se ejecuta en la instalación del operador.
- **Aceptación:** Informe repetible. Consta el último uso de cada credencial de máquina y cuántas personas necesitan trato manual.
- **Pruebas:** Fixture sintético con cada caso. Dos ejecuciones iguales y sin escrituras.
- **Reversión:** No cambia datos. Retirar la orden.
- **Evidencia, 22 de diciembre de 2026:** la orden [`auth_usage_report`](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/README.md#informe-de-uso-antes-de-migrar) no escribe y solo da totales, más el identificador interno y el último uso de cada credencial. En PostgreSQL 18 corre en una transacción de solo lectura, que rechazó una escritura de prueba. [Seis pruebas](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/apps/security/test_usage_report.py) cubren cada caso, dos ejecuciones iguales y la ausencia de datos personales. Auth pasó 119 pruebas en SQLite, con una omitida por ser exclusiva de PostgreSQL. La referencia mantiene 70 rutas, 91 operaciones y 20 modelos, y suma esta orden.
- **Límite:** La confirmación es del propietario, no de una medición. Si hay dudas sobre una instalación, ejecutar la orden en ella. Auth no registra el uso de las claves de API.

##### F1-03 · Decisiones del propietario

- **Prioridad y estado:** P0 · `Decisión`: **solo falta el dominio**. El resto lo aceptó el propietario el 23 de diciembre de 2026
- **Objetivo y alcance:** Confirmar D4 y D9. Fijar dominio e issuer definitivos, instancia dedicada o compartida con otros productos, MFA obligatorio u opcional, registro abierto o no, proveedores externos, y objetivos de disponibilidad, pérdida (RPO) y recuperación (RTO). Aceptar o no los riesgos B9 y B10.
- **Dependencias:** F1-01. F1-02 para dimensionar.
- **Componentes:** Gobierno, `RELEASE_READINESS.md`.
- **Riesgos y mitigación:** Elegir un issuer provisional obligaría a migrar clientes y perder passkeys (B13): sin decisión no hay personas reales. En una instancia compartida, el registro abierto da entrada a todas las aplicaciones de la organización inicial.
- **Decisiones aceptadas:**

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Instancia | Dedicada a KronFlow, con una sola organización (D4) | El registro abierto no da entrada a otros productos |
| MFA | Obligatorio para propietarios y administradores. Opcional para el resto | Protege a quien más puede hacer sin frenar al equipo |
| Registro | Abierto, con el correo verificado | Igual que el alta actual |
| Proveedores externos | Solo Google al principio | Es el único que ofrece Auth |
| Correo de identidad | SMTP propio de KronIAM (D9) | KronIAM solo habla SMTP |
| Recuperación | Perder como máximo 24 h de datos (RPO) y volver en 4 h (RTO) | Basta con una copia diaria |
| B9, una sola réplica | Aceptado | Sin usuarios reales, una parada no afecta a nadie |
| B10, sin revisión externa | Aceptado mientras no haya usuarios reales | Se decide de nuevo antes de la primera persona real |

- **Pendiente:** el dominio definitivo, del que salen el issuer y los hosts del gateway. **No frena la construcción:** la dirección es un valor de configuración y hasta entonces se usa `id.kronflow.localhost`. Sí impide dar acceso a personas reales (B13).
- **Consecuencias:**
  - La política de KronIAM exige el segundo factor a toda la organización o a nadie. La diferencia por rol la aplica KronFlow, que conoce los roles (F3-05).
  - Las acciones críticas siguen pidiendo MFA a cualquier persona, como hoy.
  - Los umbrales de disponibilidad, latencia y carga no se han fijado. Se proponen con las medidas de A-14, antes de F8-02.
- **Aceptación:** Cada decisión queda anotada aquí con fecha, responsable y motivo.
- **Pruebas:** Revisión de coherencia con F2 a F9.
- **Reversión:** Se puede revisar libremente hasta la primera persona real.

#### Fase 2. KronIAM 1.0.0 como microservicio

##### F2-01 · KronIAM 1.0.0 en el stack

- **Prioridad y estado:** P0 · `Hecha`
- **Objetivo y alcance:** Una sola imagen de KronIAM en el proyecto, indicada en `kroniam.yml` (entonces `1.0.0` por digest, ahora `latest`), que arranca con `docker compose up --build --wait`, en el stack normal y en la demo. Por decisión del propietario deja de ser un perfil opcional.
- **Dependencias:** F1-01.
- **Componentes:** [kroniam.yml](deploy/compose/kroniam.yml), [smoke.py](deploy/bootstrap/smoke.py), [oidc-lab](deploy/bootstrap/oidc-lab/run.py) y [validate.yml](.github/workflows/validate.yml).
- **Diseño:** `kroniam-init` crea la instancia y su propietario sin red, con una contraseña al azar que nadie ve. Después arranca `kroniam`, así que nunca se publica una instancia sin inicializar. Puerto solo en loopback, volumen y red propios, sistema de solo lectura y sin capacidades. Ningún servicio de KronFlow depende de él.
- **Evidencia del 22 de diciembre de 2026**, desde una exportación limpia, sin `.env` y con volúmenes nuevos:
  - El stack normal y la demo arrancaron con un solo comando y pasaron su smoke, que ahora comprueba `/health/live`, `/health/ready`, issuer y PKCE. Un segundo arranque no cambió nada.
  - Desde KronIAM no se alcanzan PostgreSQL, Redis ni Operational.
  - Copia cifrada y restauración en otro volumen: misma instancia, misma clave de firma y segunda inicialización rechazada.
- **Límites:** HTTP y SQLite, solo para desarrollo. El perfil de producción es F2-02. No se ejecutó en `arm64` y falta la ejecución en CI.
- **Reversión:** Quitar `kroniam.yml` de los dos Compose y conservar el volumen. Auth no cambia.

##### F2-02 · Topología de servicio

- **Prioridad y estado:** P0 · `Hecha` el 23 de diciembre de 2026. La dirección es provisional hasta elegir el dominio de F1-03
- **Objetivo y alcance:** Definir KronIAM como microservicio de KronFlow con perfil de producción: PostgreSQL propio, TLS en el proxy, secretos en archivos, sistema de solo lectura, dirección interna y mantenimiento diario. Admitir también un KronIAM remoto.
- **Dependencias:** F2-01, F1-03, A-05.
- **Componentes:** [kroniam.yml](deploy/compose/kroniam.yml), [initialize.py](deploy/bootstrap/initialize.py), configuración del BFF y de las API, [identity_smoke.py](deploy/bootstrap/identity_smoke.py). [Guía](deploy/README.md#kroniam).
- **Diseño:**
  - Issuer `https://id.kronflow.localhost:8443`, detrás del gateway. El puerto 8090 desaparece.
  - KronIAM es dueño de su base, sin ser superusuario. La clave del servidor no sale de él.
  - Red `identity` propia para quienes preguntan a KronIAM, en vez de `services`: Auth, Email y Baileys no la necesitan.
  - KronIAM calcula al arrancar la red que comparte con el gateway y solo confía en ella. Una subred fija chocaría entre instalaciones.
  - HTTP solo hacia nombres configurados, sin dominio ni direcciones IP. El issuer y el origen del CRM siguen exigiendo HTTPS o loopback (K4).
  - El BFF comprueba por separado las direcciones que abre el navegador, públicas, y las que llama él, internas.
- **Evidencia**, con `latest` (1.0.1), en `amd64` y con datos sintéticos:
  - Los dos smokes pasan desde cero y comprueban el issuer por ambas direcciones, la matriz de redes, el rol de la base, el rechazo de HTTP y SQLite y que una IP falsificada no llega a KronIAM.
  - Con KronIAM y su base parados, el CRM, las tres API y un canal contestan, y Agent se recrea sin esperarlo.
  - Entrada en Chromium por el gateway: el BFF canjea y revoca los códigos por la dirección interna.
  - KronIAM remoto: un segundo KronFlow, sin instancia propia, usó la del primero por HTTPS. Sin confiar en su certificado, la conexión se rechaza.
  - Actualización desde `4ea5cec` con datos, vuelta atrás a la instancia de `8090` y nueva actualización. No se perdió ninguna.
- **Límites:** Sin ensayar en `arm64`, con dominio y certificado públicos ni con correo saliente. La copia y la restauración con PostgreSQL son F2-04. Los tokens viajan sin cifrar dentro de la red `identity`.
- **Reversión:** Desplegar la versión anterior: recupera la instancia de antes y conserva los volúmenes nuevos. Ensayada. Auth no cambia.

##### F2-03 · Contrato verificado con 1.0.0

- **Prioridad y estado:** P0 · `Hecha`
- **Objetivo y alcance:** Repetir con 1.0.0 los ensayos de las tareas 21, 22 y 23, y añadir lo nuevo: salida por `POST`, claim `organization`, `amr` y `acr`, y políticas de acceso.
- **Dependencias:** F2-01.
- **Evidencia del 22 de diciembre de 2026**, con `latest` (commit `58c456b`), por HTTP local y por HTTPS, en [contract.mjs](deploy/bootstrap/oidc-lab/contract.mjs) y [client.mjs](deploy/bootstrap/oidc-lab/client.mjs):
  - `run.py`, `run_apis.py` y `run_bff.py` completos. Se rechazan issuer, `state`, `nonce`, firma del ID Token, verificador PKCE y audiencia incorrectos.
  - Solo con contraseña, `amr` es `["pwd"]` y `acr`, `"1"`. Con TOTP, `amr` incluye `otp` y `mfa`, `acr` es `"2"` y el `sub` no cambia.
  - Pedir `acr_values=2` no exige el segundo factor. `prompt=login` vuelve a pedir la contraseña y renueva `auth_time`.
  - `organization` coincide en el ID Token, `userinfo` y la introspección. Esta última sigue sin dar `iat`, `amr`, `acr` ni `auth_time` (B3).
  - Exigir segundo factor en la organización deja inactivos en el acto los tokens abiertos y rechaza su renovación.
  - La salida por `POST` pide confirmación y vuelve con su `state`. Un retorno no registrado no se sigue ni cierra la sesión.
- **Límites:** Sin probar passkeys, códigos de recuperación, antigüedad máxima del acceso ni varias organizaciones. La CI ejecuta los tres laboratorios en cada push. Las comprobaciones nuevas aún no han pasado por ella. El laboratorio usa textos de la consola de KronIAM, que no son contrato y pueden cambiar con `latest`.
- **Componentes:** `deploy/bootstrap/oidc-lab`, CI `oidc-lab`.
- **Riesgos y mitigación:** Dar por buenas pruebas de otra versión. Un fallo del proveedor se anota y se comunica: no se compensa con interfaces internas.
- **Aceptación:** Pasan todas las comprobaciones de `run.py`, `run_apis.py` y `run_bff.py`. Cada diferencia con la tabla de capacidades abre una brecha.
- **Pruebas:** Los tres ejecutores en local y en CI, con casos negativos de issuer, audiencia, firma, `state`, `nonce` y PKCE.
- **Reversión:** Desactivar el piloto afectado. Auth no cambia.

##### F2-04 · Copia, restauración y actualización

- **Prioridad y estado:** P0 · `Lista`
- **Objetivo y alcance:** Operar KronIAM: copia de PostgreSQL y de sus claves, restauración aislada, paso a una versión posterior, rotación de la clave de firma y recuperación del propietario.
- **Dependencias:** F2-02.
- **Componentes:** `deploy/README.md`, tareas del operador.
- **Riesgos y mitigación:** La copia de PostgreSQL y las claves salen sin cifrar: cifrarlas y guardar la clave maestra aparte. Restaurar recupera bajas y claves filtradas: reaplicar el diario y rotar.
- **Aceptación:** Restauración dentro del RTO de F1-03, mismo `sub`, mismos clientes y ninguna sesión previa válida.
- **Pruebas:** Ensayo cronometrado en volumen y base nuevos, con baja posterior a la copia y clave comprometida.
- **Reversión:** Restaurar la copia con la versión anterior. KronIAM no ofrece migraciones inversas.

#### Fase 3. OpenID Connect, sesiones y tokens

##### F3-01 · Registro declarativo de clientes

- **Prioridad y estado:** P0 · `Hecha` el 23 de diciembre de 2026
- **Objetivo y alcance:** Registrar KronFlow con manifiestos repetibles: una aplicación y un recurso para Operational, otra para Agent, un cliente web del BFF en cada una y un cliente de introspección por API.
- **Dependencias:** F2-03, F1-03.
- **Componentes:** [initialize.py](deploy/bootstrap/initialize.py) escribe manifiestos y secretos, [register_clients.py](deploy/bootstrap/register_clients.py) los aplica dentro de la imagen de KronIAM. [Guía](deploy/README.md#clientes-de-kronflow).
- **Diseño:** Se aplica en cada arranque. Un secreto por cliente, que solo reciben KronIAM y quien lo usa. Las aplicaciones se declaran propias (`first_party`), así que la persona ve «KronFlow» y no se le pide permiso. Compose entrega a cada servicio su audiencia y su cliente, con el perfil apagado.
- **Evidencia**, con `latest` (1.0.1) y tokens reales:
  - Alta en el primer arranque. Repetir responde «Sin cambios».
  - Un retorno con una barra, una consulta u otro dominio de más recibe 400, sin redirección.
  - Cada API acepta su token y rechaza el de la otra, el de renovación y el ID Token.
  - Rotar `operational-api`: el secreto anterior deja de valer en el acto y el token abierto sigue activo. Operational tardó 7,9 segundos en reiniciarse con el nuevo. Rotar `agent-web`: el token de renovación anterior sirve con el secreto nuevo.
  - Ningún secreto ni token en los registros.
- **Límites:** KronIAM no admite dos secretos a la vez, así que cada rotación tiene ese corte. Los códigos y audiencias son únicos: una instancia de KronIAM sirve a un KronFlow. Los identificadores se leen de la salida de su CLI, que podría cambiar con `latest`: si falta uno, el arranque falla.
- **Reversión:** Desactivar los clientes en la consola. No afecta a Auth.

##### F3-02 · Validación en Operational y Agent

- **Prioridad y estado:** P0 · `Hecha` el 23 de diciembre de 2026. Desactivado por defecto
- **Objetivo y alcance:** Llevar el perfil de la tarea 22 a calidad de producción. Elegir emisor por canal o configuración (K1), comprobar `organization` esperada y separar «token inválido» de «proveedor caído» (K5).
- **Dependencias:** F2-02, F2-03.
- **Componentes:** `external_identity.py` y `security.py` en `backend/operational` y `backend/agent`.
- **Diseño:**
  - El emisor lo decide el canal: el BFF añade `X-KronFlow-Identity: kroniam` y el gateway borra esa cabecera si llega de fuera. Sin ella solo vale Auth. Repetida, con otro valor o con el perfil apagado, 401.
  - No concede nada por sí sola: solo elige quién valida el token. Nunca hay segundo intento.
  - KronIAM y el contexto tienen 3 segundos en total cada uno. Si fallan o responden algo inesperado, 503.
- **Aceptación:** Cumplida. 401 ante token inactivo, de otra audiencia u organización, ID token o renovación. 503 sin datos si falta KronIAM o el contexto. Un token opaco con puntos se valida igual.
- **Pruebas:** Unitarias con respuestas malformadas, lentas y truncadas por un servidor HTTP real. `run_apis.py` con KronIAM y ambos emisores, 86 segundos. El archivo es idéntico en las dos API y una prueba lo exige.
- **Límites:** Cada petición consulta a KronIAM y al contexto, sin caché. La carga se mide en F8-02.
- **Reversión:** Desactivar el perfil. Después de F9-02, volver a la versión anterior.

##### F3-03 · BFF listo para producción

- **Prioridad y estado:** P0 · `Hecha` el 23 de diciembre de 2026. Desactivado por defecto
- **Objetivo y alcance:** Completar la tarea 23 sobre el servicio extraído en A-08: límite de peticiones en `/bff/login`, cookies `__Host-` probadas con TLS, conservar `acr`, `amr` y `auth_time`, y sesión limitada para quien aún no tiene empresa (K3).
- **Dependencias:** F3-01, F3-02, A-08.
- **Componentes:** [backend/bff](backend/bff/README.md), [identity.py](backend/operational/app/api/internal/identity.py) en Operational, `deploy/gateway`, `deploy/compose` y dos pantallas de Angular. Retirados el módulo anterior de Operational y su prueba de igualdad.
- **Diseño:**
  - Operational responde quién es la persona en una ruta interna propia, con una credencial solo del BFF. No hace falta el piloto administrativo.
  - Quien no tiene empresa recibe una sesión limitada: el BFF no reenvía con ella ninguna llamada a las API.
  - 30 entradas por minuto y dirección, contadas en Redis para todas las réplicas.
  - Solo entra una organización de KronIAM, `KRONIAM_ORGANIZATION`. Desde F4-03 su identificador lo escribe Compose.
- **Riesgos y mitigación:** La sesión sin tenant podría dar más de lo debido: hoy solo permite salir. Perder Redis cierra sesiones, sin alternativa insegura.
- **Aceptación:** Cumplida. Entrada, renovación única, cambio de tenant y salida por HTTPS. Sin tokens en el navegador, en Redis en claro ni en los registros.
- **Pruebas:** 35 unitarias. `run_bff.py` en Chromium con KronIAM, TLS, cookies `__Host-`, dos procesos y dos personas a la vez: CSRF, código repetido, retorno a otro sitio, límite agotado, cuatro pestañas y caída del proveedor, 99 segundos. El smoke estándar comprueba la credencial, el límite y el contexto con las imágenes finales.
- **Límites:** Los que tenía los resolvieron F3-05, F4-03, F5-01 y F5-02.
- **Reversión:** Publicar Angular sin `BFF_PUBLIC_PATH` y cerrar las sesiones del BFF.

##### F3-04 · Retirada de acceso en 60 segundos

- **Prioridad y estado:** P0 · `Hecha` el 24 de diciembre de 2026. Desactivado por defecto
- **Objetivo y alcance:** Garantizar y medir el límite para suspensión o baja en KronIAM, membresía, rol, plan, tenant, salida global y cambio de autoridad. Cerrar también la sesión del navegador y las respuestas largas (K6).
- **Dependencias:** F3-02, F3-03.
- **Componentes:** [BFF](backend/bff/app/main.py), [CRM](frontend/app/src/app/domains/auth/data-access/auth-api.service.ts).
- **Diseño:** Cada petición pregunta a Operational antes de reenviarse. Cada pestaña mantiene abierta `/bff/session/watch`, que cada 20 segundos vuelve a comprobar a la persona en KronIAM y en Operational. Las respuestas largas se comprueban con el mismo ritmo y se cortan. Esperar no cuenta como actividad ni ocupa un hilo.
- **Aceptación:** Cumplida. Un rol o un plan distintos también cortan la respuesta en curso, y el CRM aplica los nuevos sin recargar.
- **Pruebas:** Unitarias del BFF y del CRM, y [withdrawal.mjs](deploy/bootstrap/oidc-lab/withdrawal.mjs) con KronIAM real, en CI: ocho formas de perder el acceso, cada una con dos pestañas y una respuesta en curso. **Peor valor: 34,7 segundos** en tres medidas de 24 casos, en un portátil cargado. Quien conserva el acceso no nota nada. Los ensayos descubrieron y dejaron con prueba dos fallos: una respuesta cortada llegaba al navegador como completa, y al identificarse de nuevo la sesión anterior quedaba abierta en el servidor.
- **Límites:** Cerrar la sesión desde la página de cuenta o la consola de KronIAM no retira los tokens ya emitidos (B2, B4): el CRM sigue abierto hasta que caduque o se cierre en él. Cada pestaña añade una comprobación cada 20 segundos: medir la carga en F8-02.
- **Reversión:** Volver a la versión anterior.

##### F3-05 · MFA y autenticación reciente

- **Prioridad y estado:** P0 · `Hecha` el 24 de diciembre de 2026. Desactivado por defecto
- **Objetivo y alcance:** Mantener el MFA que Auth exigía en acciones críticas y de plataforma (K2).
- **Dependencias:** F3-03, F1-03.
- **Componentes:** BFF, [identity_authority.py](backend/operational/app/services/identity_authority.py), [security.py](backend/operational/app/core/security.py), contexto en Agent, pantalla `/second-factor` del CRM y gateway.
- **Diseño:** El BFF firma cómo y cuándo entró la persona, atado a su token, y solo Operational lo verifica. Es una cabecera entre servicios, no una consulta al BFF: así las API no dependen de él. El navegador no puede enviarla.
- **Aceptación:** Cumplida. Quien administra la empresa, el equipo o los roles no entra sin segundo factor. Exportar o borrar los datos de una persona, aplicar la retención y cambiar su política exigen haberlo usado en los últimos 15 minutos, con cualquier rol. Si no, la API responde `403` y el CRM ofrece identificarse de nuevo.
- **Pruebas:** Matriz por nivel y antigüedad, firma ausente, ajena o de otro token, y lista cerrada de acciones críticas. `run_bff.py` recorre TOTP, código de recuperación y passkey con KronIAM real.
- **Límites:** A quien entró con passkey, KronIAM le vuelve a pedir solo la contraseña y conserva el nivel de esa sesión. Las sesiones de Auth conservan sus reglas hasta que se retire. Las acciones de equipo y de plataforma se añaden a la lista al llegar a Operational (F5-02, F5-05).
- **Reversión:** Volver a la versión anterior.

#### Fase 4. Migración de personas, organizaciones y permisos

##### F4-01 · Importación de personas

- **Prioridad y estado:** `No necesaria` desde el 22 de diciembre de 2026: [sin usuarios reales](#sin-usuarios-reales)
- **Objetivo y alcance:** Exportar de Auth el identificador, correo, nombre, estado y `google_subject`, e importarlos con `kroniam import-users`. Guardar la correspondencia entre `user_id` y `sub` como vínculo preparado, sin dar acceso.
- **Dependencias:** F1-02, F2-04, F3-01, F4-04.
- **Componentes:** Exportador en `backend/auth`, mapa de actores en `backend/operational`.
- **Riesgos y mitigación:** Un correo ya existente en KronIAM es conflicto y se resuelve a mano, nunca se une. El archivo contiene datos personales: cifrado, con caducidad y borrado. Corregir correos antes (B8).
- **Aceptación:** El ensayo no escribe. Dos importaciones dan los mismos `sub`. Recuentos iguales por estado. Los suspendidos siguen suspendidos. Ninguna contraseña, factor ni rol en el archivo.
- **Pruebas:** Duplicados, bajas, Google, correo coincidente hostil, archivo alterado e interrupción.
- **Reversión:** Restaurar la copia de KronIAM previa y descartar los vínculos preparados. Auth no cambia.

##### F4-02 · Activación, vínculo y factores

- **Prioridad y estado:** `No necesaria` desde el 22 de diciembre de 2026: [sin usuarios reales](#sin-usuarios-reales)
- **Objetivo y alcance:** Llevar a cada persona a su cuenta de KronIAM: enlace de contraseña, verificación de correo, Google y reinscripción de MFA. El vínculo pasa a `linking` y solo cambia de autoridad con prueba de titularidad. Continúa la antigua tarea 24.
- **Dependencias:** F4-01, F3-05. F1-03 para el correo y los proveedores.
- **Componentes:** Mapa de actores, BFF, Angular, guía de soporte.
- **Riesgos y mitigación:** Toma de cuenta: exigir acceso reciente en Auth y en KronIAM, o recuperación supervisada y auditada. Coste manual (B7): lotes pequeños y comprobar si la recuperación por correo activa a importados. Nadie pierde MFA: quien lo tenía no pasa sin él.
- **Aceptación:** Cada actor tiene un único `(iss, sub)`. Un correo coincidente hostil no vincula. Hay salida probada para factor perdido, buzón perdido, persona suspendida y persona en varios tenants.
- **Pruebas:** Esos casos con SMTP simulado y Google simulado, y después con cuentas de prueba autorizadas.
- **Reversión:** Cancelar vínculos en `linking`. Auth sigue siendo la autoridad.

##### F4-03 · Organización y tenants

- **Prioridad y estado:** P0 · `Hecha` el 24 de diciembre de 2026. Activa en Compose, junto a Auth
- **Objetivo y alcance:** Aplicar D4: una organización de KronIAM para KronFlow y correspondencia explícita en configuración.
- **Dependencias:** F1-03, F3-02, F4-04.
- **Componentes:** [identity.py](backend/operational/app/api/internal/identity.py) y el perfil externo de ambas API, [initialize.py](deploy/bootstrap/initialize.py), [register_clients.py](deploy/bootstrap/register_clients.py).
- **Diseño:** Operational resuelve el contexto en su propia base y lo ofrece a Agent por una ruta interna. El proceso aparte ya solo sirve al piloto de la tarea 12. El registro de clientes entrega también el identificador de la organización predeterminada, así que no hay nada que copiar.
- **Riesgos y mitigación:** Confundir organización con tenant cruzaría datos de clientes. El tenant sale siempre de la membresía activa y el UUID de la organización nunca se guarda como `tenant_id`.
- **Aceptación:** Cumplida. Otra organización, ausente o alterada: `403` en ambas API, antes de mirar la membresía. Con la correcta y sin membresía, `403`. Un `X-Tenant-ID` ajeno, `403`. Cambiar de empresa no pide entrar otra vez. KronIAM da por inactivos los tokens de una organización suspendida, igual que los de una persona suspendida, y eso se corta en menos de 60 segundos (F3-04).
- **Un cliente empresarial con organización propia** exigiría una lista de organizaciones en vez de una, guardar en su empresa cuál le corresponde y exigir que coincida en cada petición, además de invitar solo dentro de ella. Mientras no exista esa correspondencia, no admitir una segunda.
- **Límites:** Las API y el BFF esperan al registro en KronIAM para arrancar: si falla, el CRM no arranca. Con KronIAM apagado después, las personas reciben `503` y los canales siguen. KronIAM no deja suspender su organización predeterminada, que es la que usa Compose: para cortar a todos a la vez se desactiva el perfil. La suspensión de otra se probó con respuestas simuladas, no con KronIAM real.
- **Reversión:** Desactivar el perfil externo. Desde F9-02 ya no existe: se vuelve a la versión anterior, [ensayado en F9-03](#fase-9-cambio-de-autoridad-y-retirada-de-auth).

##### F4-04 · Membresías, roles y permisos en el producto

- **Prioridad y estado:** P0 · `Hecha` en laboratorio. Desactivada por defecto: Auth sigue siendo el escritor hasta la fase 9
- **Objetivo y alcance:** Convertir los pilotos 11, 12 y 22 en el almacén definitivo de actores, vínculos, tenants, membresías, roles y permisos en Operational, con escrituras por fila y migraciones propias, fuera de los schemas de tenant.
- **Dependencias:** Tareas 11, 12 y 22. No depende de KronIAM.
- **Componentes:** `admin_snapshot.py`, `admin_writer.py`, `identity_authority.py`, `admin_facade.py` en Auth.
- **Riesgos y mitigación:** Dos escritores: barrera y revisión única, como en la tarea 12. El bloqueo global y la copia completa no escalan (K7). No alterar `v3–v22`.
- **Aceptación:** Mismos ID. Cero diferencias de permisos efectivos frente a Auth. Retirar un rol rige en la petición siguiente. Siempre queda un propietario por tenant.
- **Pruebas:** Comparación en sombra, concurrencia, interrupción, volumen definido con F1-02 y matriz de actualización.
- **Reversión:** Congelar, conciliar el delta inverso y devolver la escritura a Auth.
- **Resultado:** schema `product_admin` con [migraciones propias](backend/operational/app/services/admin_migrations.py) y [escritor por filas](backend/operational/app/services/admin_writer.py). Cada cambio compara la versión anterior de sus filas y reserva solo sus tenants y personas. La [fachada de Auth](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/apps/tenants/admin_facade.py) ya no copia ni compara todo en cada petición.
- **Evidencia, 22 de diciembre de 2026:**
  - El [ensayo de corte](https://github.com/Blandskron/KronFlow/blob/5067af1/deploy/bootstrap/admin_cutover_smoke.py) terminó con paridad completa en ida y vuelta. Cubre pérdida de respuesta, confirmación perdida, un tenant lento que no frena a otro, dos propietarios que se degradan a la vez, alta de empresa, purga y borrado de una persona.
  - Las variantes de privacidad y contacto y los laboratorios de [APIs](deploy/bootstrap/oidc-lab/apis_smoke.py) y de [navegador](deploy/bootstrap/oidc-lab/bff_smoke.py) siguen pasando sobre el nuevo almacén.
  - Volumen sintético en un portátil, con 1.000 tenants, 10.000 personas y 14.990 membresías, una empresa con unas 5.000: consulta de 10 ms y cambio confirmado de 27 ms de mediana en Operational, sin contar la red ni Auth. Quitar un permiso a un rol de esa empresa tardó 0,5 s. La comparación completa del operador, 2,2 s.
- **Límites:** el volumen se eligió sin medidas reales: repetir la prueba si F1-02 da cifras mayores. Compose no incluye el proceso privado. Las tablas de `product_admin` guardan correos de invitación y figuran en el inventario de datos desde F5-04.

#### Fase 5. Desacoplar el dominio comercial y operativo

##### F5-01 · Alta comercial, planes y suscripciones

- **Prioridad y estado:** P0 · `Hecha` el 24 de diciembre de 2026
- **Objetivo y alcance:** Separar crear una cuenta (KronIAM) de crear una empresa (KronFlow). Llevar a Operational el alta, los planes y el primer administrador.
- **Dependencias:** F4-04, F3-03.
- **Componentes:** [companies.py](backend/operational/app/services/companies.py), [company_store.py](backend/operational/app/services/company_store.py), rutas `/bff/companies` y pantalla de alta del CRM.
- **Diseño:** Empresa, roles, propietario y schema se confirman en una sola transacción de PostgreSQL. La identidad es `(iss, sub)`: un correo igual al de una cuenta de Auth no hereda nada.
- **Aceptación:** Cumplida. Quien crea la empresa queda como `TENANT_OWNER` con runtime activo, y repetir devuelve la misma. Permisos y derechos por plan iguales a los de Auth. Tres empresas como máximo por persona y diez altas por hora y dirección.
- **Primera instalación:** quien entra con el correo verificado de `KRONIAM_OWNER_EMAIL` administra la instalación, una sola vez.
- **Pruebas:** [test_companies.py](backend/operational/tests/test_companies.py) sobre PostgreSQL: correo coincidente hostil, repetición, dos altas a la vez, fallo a medias y paridad de permisos. [companies.mjs](deploy/bootstrap/oidc-lab/companies.mjs), en CI, recorre el alta y el plan en Chromium con KronIAM real. El smoke estándar y el de la demo crean una empresa con los permisos reales de cada servicio.
- **Límites:** El propietario local de KronIAM nace sin correo verificado: necesita configurar allí el correo antes de poder ser administrador. Auth nunca limitó por plan el número de personas ni de registros, y aquí tampoco se hace. Las empresas de Auth no se trasladan.
- **Reversión:** Volver a la versión anterior con su copia.

##### F5-02 · Invitaciones y equipo

- **Prioridad y estado:** P0 · `Hecha` el 24 de diciembre de 2026
- **Objetivo y alcance:** Mantener las invitaciones de KronFlow, que dan membresía y rol. La persona crea o usa su cuenta de KronIAM y acepta dentro del CRM. No se usan las invitaciones de KronIAM, que solo dan entrada a una organización.
- **Dependencias:** F4-04, F5-01.
- **Componentes:** [team.py](backend/operational/app/services/team.py), [company.py](backend/operational/app/api/v1/company.py), worker y `backend/mail`, rutas `/bff/invitations` y pantallas de invitación y de equipo.
- **Diseño:** El correo verificado del ID Token solo es condición para aceptar, nunca un vínculo. Si falta, la persona pide entrar y alguien del equipo lo aprueba. El enlace lleva su código detrás de `#`, que el navegador no envía a ningún servidor. De la invitación se guarda solo la huella.
- **Aceptación:** Cumplida. Un uso, con caducidad de 7 días por defecto. Otra persona no puede aceptarla, un segundo intento falla y aceptar no cambia otras membresías. Nadie reparte un rol con más permisos que el suyo y siempre queda una persona propietaria. Cambiar el equipo exige segundo factor reciente.
- **Pruebas:** Unitarias de cada negativa y del correo, sobre PostgreSQL. En Chromium con KronIAM real: aceptar con el correo verificado, repetir, usar el enlace de otra persona, pedir entrar y aprobar, cambiar un rol y retirar a alguien con su pestaña abierta.
- **Límites:** No se pueden crear roles a medida, y el CRM no tiene botón para suspender, que la API sí admite. A quien espera aprobación no se le envía correo: su pestaña entra sola. Mientras se envía, el enlace está en la cola del worker, cifrado solo si se define `APP_ENCRYPTION_KEYS`, y después se borra.
- **Reversión:** Volver a la versión anterior con su copia.

##### F5-03 · Ciclo de vida y WhatsApp

- **Prioridad y estado:** P0 · `Hecha` el 24 de diciembre de 2026
- **Objetivo y alcance:** Alta, suspensión, rotación de la clave de ingesta, demo, purga y sesión de WhatsApp coordinadas por Operational.
- **Componentes:** [tenant_lifecycle.py](backend/operational/app/services/tenant_lifecycle.py), [whatsapp_session.py](backend/operational/app/services/whatsapp_session.py), rutas `/api/v1/company/whatsapp` e `/ingest-key`, worker y `backend/baileys`.
- **Diseño:** El cambio de empresa y su trabajo se confirman en la misma transacción. Baileys solo acepta la credencial de Operational. Suspender desconecta WhatsApp.
- **Aceptación:** Cumplida. Repetir una petición no duplica efectos ni cambia otra vez la clave, que se muestra una sola vez.
- **Pruebas:** `test_tenant_lifecycle.py` y [test_platform.py](backend/operational/tests/test_platform.py) sobre PostgreSQL, y las de Baileys con una sesión simulada.
- **Límites:** No se probó con una cuenta real de WhatsApp. Los conectores ya emparejados con versiones anteriores pertenecen a empresas de Auth, que no se trasladan.
- **Reversión:** Volver a la versión anterior con su copia.

##### F5-04 · Contacto, privacidad y auditoría

- **Prioridad y estado:** P0 · `Hecha` el 24 de diciembre de 2026
- **Objetivo y alcance:** Formulario público, perfil, fotos, logo, derechos de la persona y auditoría en Operational.
- **Componentes:** [contact.py](backend/operational/app/api/v1/contact.py), [me.py](backend/operational/app/api/v1/me.py), [account.py](backend/operational/app/services/account.py), [product_media.py](backend/operational/app/services/product_media.py), [data_inventory.yaml](compliance/data_inventory.yaml).
- **Diseño:** Las imágenes se vuelven a codificar y se guardan en PostgreSQL, así entran en su copia. Exportar entrega lo que guarda KronFlow y avisa de pedir el resto a KronIAM. Borrar retira a la persona de sus empresas y anula su vínculo, sin tocar su cuenta.
- **Aceptación:** Cumplida. También quien ya no tiene empresa ejerce sus derechos. La única propietaria debe nombrar antes a otra. Tras restaurar una copia, el diario de bajas vuelve a borrar a quien lo había pedido.
- **Pruebas:** `test_platform.py` sobre PostgreSQL, con imágenes hostiles y restauración de una baja, y el inventario de datos personales.
- **Límites:** KronIAM no avisa cuando alguien borra su cuenta (B2). Esa persona deja de entrar, pero sus datos en KronFlow siguen hasta que su equipo la retira o el operador los borra. No hay conciliación periódica con su directorio: se decide antes de la primera persona real (F8-01). Los datos de contacto y la auditoría de Auth no se trasladan, porque no hay usuarios reales.
- **Reversión:** Volver a la versión anterior con su copia.

##### F5-05 · Administración de plataforma

- **Prioridad y estado:** P0 · `Hecha` el 24 de diciembre de 2026
- **Objetivo y alcance:** Sustituir Django Admin y el superusuario por un rol propio de KronFlow, con segundo factor.
- **Componentes:** [platform_admin.py](backend/operational/app/services/platform_admin.py), [installation_admin.py](backend/operational/scripts/installation_admin.py), `/bff/platform/*` y la pantalla `/platform` del CRM.
- **Diseño:** Empresas y planes, suspensión, destrucción con 30 días de espera, mensajes del formulario, derechos de quien escribió y registro. [Acciones](backend/operational/README.md#administración-de-la-instalación).
- **Aceptación:** Cumplida. Sin segundo factor se deniega, y cambiar algo pide haberlo usado en los últimos 15 minutos. Ningún rol de KronIAM da este acceso. No abre los datos de ninguna empresa.
- **Uso de Django Admin retirado sin sustituto:** editar a mano usuarios, permisos y claves de firma. Los usuarios se gestionan en KronIAM, los permisos están en el código y KronFlow ya no firma tokens.
- **Pruebas:** `test_platform.py`: cada acción sin permiso, sin factor y con factor antiguo, última persona administradora y purga antes de tiempo. En Chromium, cambio de plan con KronIAM real.
- **Recuperación:** el operador designa a alguien con una orden en el servidor, que queda registrada.
- **Reversión:** Volver a la versión anterior con su copia.

#### Fase 6. Servicios y aplicaciones Angular

##### F6-01 · Rutas del producto en Operational

- **Prioridad y estado:** P1 · `Hecha` el 24 de diciembre de 2026
- **Objetivo y alcance:** Que cada operación de Auth tenga sustituto o una retirada justificada.
- **Aceptación:** Cumplida para las 75 del [inventario](https://github.com/Blandskron/KronFlow/blob/5067af1/deploy/bootstrap/iam_baseline.json):

| Operaciones de Auth | Cuántas | Destino |
| --- | --- | --- |
| `auth/login, google, signup, email/*, password/*, mfa/*, options` | 14 | KronIAM: sus páginas de acceso, registro y cuenta |
| `auth/refresh, verify, jwks, logout, logout-all`, `sessions/*`, `security/signing-keys/*` | 12 | KronIAM y la sesión del BFF. Nadie fuera de KronIAM ve ni rota claves |
| `auth/me`, `profile`, `profile/avatar`, `me/export`, `me/erase` | 5 | `/bff/session`, `/api/v1/me`, `/bff/me/*` |
| `tenants/`, alta, lectura y edición, logo y perfil de privacidad | 8 | `/bff/companies`, `/api/v1/company` y `/api/v1/public/privacy-profile` |
| `tenants/{id}/members`, invitaciones y asignación de roles | 11 | `/api/v1/company/members`, `/company/invitations` y `/bff/invitations/*`. Añadir a alguien sin invitarlo **se retira**: no se puede crear una cuenta en KronIAM en nombre de otra persona |
| `tenants/{id}/runtime`, clave de ingesta y WhatsApp | 6 | `/api/v1/company/workspace`, `/ingest-key` y `/whatsapp`. Aprovisionar a mano **se retira**: ocurre con el alta |
| `subscription/activate`, `activate`, `suspend` y borrar una empresa | 4 | `/bff/platform/*` |
| `rbac/permissions`, `rbac/roles` | 9 | Los cuatro roles salen en el equipo. Crear roles a medida **se retira**: el CRM nunca tuvo pantalla para hacerlo |
| `audit/` | 2 | `/api/v1/company/audit` |
| `contact/*` | 4 | `/api/v1/contact/*` y, los derechos, `/bff/platform/*` |

- **Pruebas:** Contratos y permisos en `test_companies.py`, `test_platform.py` y `test_identity_bff.py`. El smoke recorre las rutas públicas y comprueba que las antiguas no existen.
- **Reversión:** Volver a la versión anterior con su copia.

##### F6-02 · CRM Angular

- **Prioridad y estado:** P1 · `Hecha` el 24 de diciembre de 2026
- **Objetivo y alcance:** CRM solo con KronIAM: entrada, alta, empresa, equipo, cuenta, WhatsApp y administración.
- **Componentes:** `frontend/app`: [auth-api.service.ts](frontend/app/src/app/domains/auth/data-access/auth-api.service.ts), interceptor, guards, ajustes, `/platform` y API simulada para pruebas visuales.
- **Diseño:** Un solo botón de entrada, que avisa de que se pasa a otra página. Se borran los formularios de contraseña, registro y recuperación, el acceso con Google y el almacenamiento de tokens. Al caducar la sesión se vuelve a la misma página.
- **Aceptación:** Cumplida. Ningún token en el navegador, y cada pantalla con sus estados de carga, vacío, error y sin permiso.
- **Pruebas:** 84 unitarias, lint y build. Barrido en Chromium con API simulada: las 26 páginas en claro y oscuro, y las de acceso, ajustes y administración también a 360 px, sin datos, con error y sin permiso. Cero infracciones de axe (WCAG 2.2 AA) y ningún desplazamiento horizontal. Laboratorios de sesión, empresas y retirada con KronIAM 1.1.0 real.
- **Límites:** «Crear cuenta» solo abre el registro si KronIAM lo tiene activo. Si no, muestra su página de acceso.
- **Reversión:** Volver a la versión anterior con su copia.

##### F6-03 · Landing

- **Prioridad y estado:** P1 · `Hecha` el 24 de diciembre de 2026
- **Objetivo y alcance:** Contacto de la landing en Operational y textos sin capacidades de Auth.
- **Componentes:** `frontend/landing`, su [nginx.conf](frontend/landing/nginx.conf) y [contact.py](backend/operational/app/api/v1/contact.py).
- **Aceptación:** Cumplida. Un mensaje repetido devuelve el mismo recibo, y sin CSRF válido se rechaza.
- **Pruebas:** Lint, 14 unitarias y build. El smoke envía un mensaje por el gateway y lo encuentra una sola vez.
- **Reversión:** Volver a la versión anterior con su copia.

##### F6-04 · Correo de identidad y de producto

- **Prioridad y estado:** P1 · `Hecha` el 24 de diciembre de 2026
- **Objetivo y alcance:** Un solo emisor por tipo de mensaje: `backend/mail` para invitaciones, avisos y campañas, y el SMTP de KronIAM para verificación y recuperación.
- **Componentes:** `backend/mail`, [guía del correo de KronIAM](deploy/README.md#correo-de-kroniam).
- **Aceptación:** Cumplida. Auth ya no envía nada. Un fallo del SMTP de KronIAM no afecta al correo del producto, que usa otro servicio y otra cola.
- **Pruebas:** Suite de Mail e invitaciones con envío simulado.
- **Límites:** El SMTP de KronIAM lo configura el operador y no se probó aquí con un proveedor real. Ambos remitentes necesitan SPF, DKIM y DMARC. KronIAM envía como máximo 5 mensajes por hora y dirección.
- **Reversión:** Volver a la versión anterior con su copia.

#### Fase 7. Identidades técnicas e integraciones

##### F7-01 · Credenciales de máquina de Auth

- **Prioridad y estado:** P1 · `Hecha` el 23 de diciembre de 2026
- **Objetivo y alcance:** Retirar `client-credentials`, `introspect`, `service-accounts` y `api-keys`. No autenticaban ninguna petición en Operational ni Agent.
- **Dependencias:** F1-02.
- **Componentes:** `backend/auth/apps/security`, `apps/rbac`, `seed_iam_advanced` y la lista de permisos de Operational.
- **Diseño:** Se borran 8 rutas con 16 operaciones y los permisos `api_keys.manage` y `service_accounts.manage`. Una migración desactiva las credenciales que hubiera. Las tablas quedan como historial hasta F9-04.
- **Riesgos y mitigación:** Un consumidor externo no visible en el repositorio: comprobar antes el último uso con la orden de F1-02. Si aparece uno, usa las credenciales con alcance de Operational.
- **Aceptación:** Cumplida. Ninguna credencial activa ni ruta que las emita.
- **Pruebas:** Búsqueda de consumidores en el repositorio, sin resultados. Ensayo sobre una instalación de la versión anterior: al actualizar se desactivan sus dos cuentas y su clave, los demás permisos no cambian y la sesión abierta sigue. Volver atrás devuelve los permisos, las credenciales siguen desactivadas y una cuenta vuelve a servir con un secreto nuevo. Al actualizar otra vez, esa cuenta y los dos permisos siguen en la base, sin ruta que los use, hasta [repetir la limpieza](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/README.md#capacidades-implementadas).
- **Límites:** Una instalación ajena podría usarlas sin que el repositorio lo muestre: antes de actualizar, [la orden de F1-02](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/README.md) indica el último uso.
- **Reversión:** Reactivar la cuenta concreta con un secreto nuevo.

##### F7-02 · Comunicación entre servicios y canales

- **Prioridad y estado:** P0 · `Hecha` el 22 de diciembre de 2026
- **Objetivo y alcance:** Conservar `X-Internal-Token` y la ingesta fuera de KronIAM (D8), con una credencial por pareja de servicios y quien llama identificado en los registros. La de Auth abre solo sus rutas y se retira en F9-03.
- **Dependencias:** Ninguna.
- **Componentes:** [initialize.py](deploy/bootstrap/initialize.py), `internal_caller` en [security.py](backend/operational/app/core/security.py), las rutas internas de Agent y [http.ts](backend/baileys/src/http.ts) de Baileys.
- **Diseño:** Siete parejas y una credencial de operador por servicio. [Quién llama a quién y cómo rotar](deploy/README.md#credenciales-entre-servicios). Las firmas de Meta, Twilio, Shopify y Mercado Pago y las claves de ingesta no cambian.
- **Riesgos y mitigación:** Cortar WhatsApp al rotar: el receptor admite la credencial nueva y la anterior hasta que se retira.
- **Aceptación:** Cumplida. La credencial de una pareja no sirve en otra, y cada llamada interna registra su origen en `caller`. Con KronIAM apagado, un mensaje sintético de WhatsApp obtuvo respuesta a través de Operational y Agent. Webhooks, worker y campañas no dependen de KronIAM y pasan en sus pruebas, que no lo arrancan.
- **Pruebas:** Todas las rutas internas de Operational contra cada credencial en [test_internal_callers.py](backend/operational/tests/test_internal_callers.py), y equivalentes en Agent y Baileys. [test_bootstrap_credentials.py](backend/operational/tests/test_bootstrap_credentials.py) cubre la actualización, la vuelta atrás y la rotación. El smoke repite la matriz entre contenedores en cada ejecución de la CI. En Compose se rotó la pareja de WhatsApp en marcha: Operational aceptó a Baileys en cada paso.
- **Reversión:** Desplegar la versión anterior, que vuelve a compartir las credenciales. Ensayada, y también la actualización posterior.
- **Límites:**
  - El worker y la API de Operational comparten credenciales y figuran como `operational`.
  - Auth y el worker usan la misma clave de Mail hasta que el operador cree un segundo cliente.
  - Quien tenga la credencial de Baileys puede elegir el tenant.
  - El tráfico va sin cifrar dentro de las redes de Compose.

##### F7-03 · Agentes, MCP e integraciones con KronIAM

- **Prioridad y estado:** P2 · `Lista`. KronIAM 1.1.0 publica servicios y agentes
- **Objetivo y alcance:** Evaluar las cuentas de servicio, agentes y MCP que KronIAM publica desde 1.1.0. Mientras tanto, agentes IA, Tool Hub y MCP conservan sus credenciales y el control HITL de KronFlow.
- **Dependencias:** Ninguna.
- **Componentes:** `backend/agent`, Tool Hub, MCP.
- **Riesgos y mitigación:** Usar `client_credentials` para otro fin que el directorio: KronIAM no lo admite y la introspección responde inactivo.
- **Aceptación:** Informe que compare lo publicado con las necesidades y decida adoptar o no. **No condiciona la retirada de Auth.**
- **Pruebas:** Prueba de concepto en laboratorio.
- **Reversión:** No aplica: no cambia el producto.

#### Fase 8. Validación integral

##### F8-01 · Seguridad y aislamiento

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Revisar el conjunto con modelo de amenazas: sesión, tokens, vínculo, tenants, revocación, secretos y dependencias. Buscar una revisión externa del recorrido de acceso.
- **Dependencias:** F3-05, F4-03, F5-02, F6-02, F7-02, A-01, A-03, A-04, A-07.
- **Componentes:** Todos los servicios, KronIAM, `SECURITY.md`, `compliance/`.
- **Riesgos y mitigación:** B10. Sin revisión externa, la aceptación del riesgo es explícita y consta en `RELEASE_READINESS.md`. Vigilar avisos y nuevas versiones de KronIAM: solo la última recibe correcciones.
- **Aceptación:** Ningún hallazgo crítico o alto abierto. Ningún cruce entre tenants. Límite de 60 segundos cumplido en todos los casos.
- **Pruebas:** Matriz de ataque: confusión de emisor, audiencia cruzada, repetición, CSRF, fijación, correo hostil, `schema_name` y tenant ajeno. Gitleaks, `pip-audit`, `npm audit` y análisis de la imagen.
- **Reversión:** No habilitar F9.

##### F8-02 · Rendimiento y disponibilidad

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Medir la introspección y el contexto en cada petición, con TLS y red, y el comportamiento ante caídas. Decidir con datos si hace falta caché (D7).
- **Dependencias:** F3-04, F2-02, A-14.
- **Componentes:** Operational, Agent, BFF, Redis, KronIAM.
- **Riesgos y mitigación:** Una réplica con 2 procesos de 8 hilos (B9, B12): puede saturarse. Límite de espera, corte rápido y reserva para canales. Más caché nunca a costa de los 60 segundos.
- **Aceptación:** Latencia, errores y carga dentro de los umbrales que se fijen con las medidas de A-14. Con KronIAM o Redis caídos, 503 rápido, canales activos y recuperación sin intervención.
- **Pruebas:** Carga creciente, caída y vuelta de cada pieza, respuesta lenta y renovación masiva simultánea.
- **Reversión:** Mantener a las personas en Auth.

##### F8-03 · Regresión funcional y accesibilidad

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Demostrar que el CRM hace lo mismo con KronIAM: bandeja, contactos, oportunidades, propuestas, campañas, consentimiento, HITL, WhatsApp, webhooks y correo.
- **Dependencias:** F6-01 a F6-04, F7-02, A-13.
- **Componentes:** Todos, `deploy/bootstrap/smoke.py`, `frontend/app/tests`.
- **Riesgos y mitigación:** Accesibilidad de páginas ajenas: KronIAM no declara conformidad WCAG ni las probó con lector de pantalla. Revisar el recorrido de acceso y comunicar los fallos.
- **Aceptación:** Suites completas sin nuevas exclusiones. Cero infracciones de axe en el CRM. Recorrido de acceso completo con teclado y lector de pantalla, con resultado anotado.
- **Pruebas:** CI completa, smoke estándar y demo con KronIAM, y recorrido manual por rol. Cuenta nueva, contraseña olvidada, factor perdido y proveedores externos elegidos en F1-03, con correo simulado.
- **Reversión:** Corregir y repetir. No habilitar F9.

##### F8-04 · Ensayo general de corte y reversión

- **Prioridad y estado:** P0 · `Pendiente`
- **Objetivo y alcance:** Ejecutar F9-02 y F9-03 de principio a fin con datos sintéticos: cortar, fallar a propósito, volver a la versión anterior y cortar de nuevo.
- **Dependencias:** F8-01 a F8-03, F2-04.
- **Componentes:** Todos, guía de operación en `deploy/README.md`.
- **Riesgos y mitigación:** Un paso que solo conozca quien lo escribió: lo ejecuta otra persona siguiendo la guía.
- **Aceptación:** Cero diferencias de permisos y cero datos de CRM perdidos. Tiempos dentro de RTO y RPO. El propietario aprueba F9 por escrito.
- **Pruebas:** Un ensayo completo con vuelta atrás y otro con caída de KronIAM durante el corte.
- **Reversión:** Es un entorno desechable: descartarlo.

#### Fase 9. Cambio de autoridad y retirada de Auth

##### F9-01 · Piloto autorizado

- **Prioridad y estado:** `No necesaria` desde el 22 de diciembre de 2026: [sin usuarios reales](#sin-usuarios-reales)
- **Objetivo y alcance:** Cambiar de autoridad a un grupo pequeño de personas completas, con todos sus tenants. Es el primer uso de datos reales.
- **Dependencias:** F8-04 y aprobación explícita.
- **Componentes:** Producción, soporte.
- **Riesgos y mitigación:** Fijar antes los umbrales de parada. No hay vuelta automática a Auth: solo R por persona.
- **Aceptación:** Durante el periodo acordado, cero accesos indebidos, cero pérdidas y métricas dentro de umbral. Cada persona entra solo por KronIAM.
- **Pruebas:** Seguimiento de errores, latencia, revocación y decisiones por emisor. Copia previa verificada.
- **Reversión:** Detener y aplicar R a las personas afectadas.

##### F9-02 · Ampliación y cierre de Auth como emisor

- **Prioridad y estado:** P0 · `Hecha` el 24 de diciembre de 2026, sin publicar en `main`
- **Objetivo y alcance:** Solo KronIAM da acceso. Auth deja de emitir y renovar.
- **Diseño:** Compose no arranca Auth ni configura su clave pública. Sin ella, Operational y Agent rechazan todo JWT, también los emitidos antes y los de *Flowkron*. El rol de PostgreSQL de Auth pierde el permiso de conectarse.
- **Aceptación:** Cumplida. `401` a un JWT con cualquiera de los dos emisores anteriores, en ambas API.
- **Pruebas:** Unitarias de Agent y Operational, laboratorio de APIs y smoke.
- **Nota:** el propietario [cambió el orden](#solo-kroniam-sin-convivencia) y este corte no espera a F8-04. F8-01, F8-02 y F8-03 siguen siendo obligatorias antes de la primera persona real.
- **Reversión:** Volver a la versión anterior con la copia previa. No hay personas que conciliar.

##### F9-03 · Arranque sin Auth

- **Prioridad y estado:** P1 · `Hecha` el 24 de diciembre de 2026, sin publicar en `main`
- **Objetivo y alcance:** Instalar y operar KronFlow sin Auth.
- **Componentes:** `deploy/compose/`, [initialize.py](deploy/bootstrap/initialize.py), [database_roles.sql](deploy/bootstrap/database_roles.sql), [smoke.py](deploy/bootstrap/smoke.py), [person_smoke.py](deploy/bootstrap/person_smoke.py).
- **Aceptación:** Cumplida. El stack estándar y la demo arrancan desde cero sin Auth, sin su rol, sin claves JWT y sin ninguna de sus variables.
- **Pruebas:** Los dos stacks completos y sanos en 4 minutos, y su smoke entero: redes, credenciales, alta de una empresa por una persona real de KronIAM con segundo factor, CRM, agente, administración y caída de KronIAM. Medido en un equipo muy cargado.
- **Actualización y vuelta atrás:** Ensayo del 24 de diciembre con datos sintéticos: la versión de `main` con Auth, esta, otra vez `main` y otra vez esta, sin restaurar copias. Entre 55 y 90 segundos cada una. La cuenta antigua y las 35 tablas de `auth_` siguen intactas, su rol solo puede entrar con la versión anterior, y la empresa creada con KronIAM sobrevive a la ida y la vuelta. El primer ensayo falló al volver: el alta de clientes dejaba un archivo que `main` no admite. Corregido y con prueba.
- **Límites:** No se probó con un KronIAM remoto ni con el correo real de KronIAM: las dos cosas son de F8-03.
- **Reversión:** [Volver a la versión anterior](deploy/README.md#actualizar-desde-una-versión-con-auth).

##### F9-04 · Retirada del código y la configuración

- **Prioridad y estado:** P2 · `Hecha` el 26 de diciembre de 2026, con la aprobación del propietario y sin publicar en `main`
- **Objetivo y alcance:** Eliminar `backend/auth` y todo lo que solo existía por él.
- **Retirado:** la validación de JWT y de *Flowkron* en las dos API, las marcas de revocación y el usuario de Redis de Agent, las rutas `/internal/tenants` (salvo `runtime` y `context`), `/internal/landing`, `/internal/product-privacy` e `/internal/identity/v1/auth`, el servicio administrativo privado y el importador, los guiones `iam_baseline`, `export_admin_v1` y los tres `*_cutover_smoke`, la parte de Auth del E2E de Mail, sus tablas del inventario PII y sus pasos de CI.
- **Lo que cambia de regla:** una operación crítica se deniega si la sesión no trae segundo factor. Antes, una sesión de Auth quedaba exenta.
- **Pruebas retiradas y su sustituta:**

  | Retirada | Sustituta |
  | --- | --- |
  | Suite de Auth: registro, claves, MFA y sesiones | Son de KronIAM. `person_smoke.py` y los laboratorios recorren entrada, segundo factor y salida reales |
  | Suite de Auth: empresas, equipo, roles y administración | `test_companies.py`, `test_platform.py` |
  | Importación y cambio de escritor, con sus tres ensayos de corte | `test_admin_store.py`: schema propio, límites entre empresas, migración repetible y rechazo de datos cambiados |
  | Validación y revocación de JWT | `test_external_identity.py` de Operational y de Agent: canal, audiencia, organización, bloqueo y caída |
  | Paridad PII de Auth | Ninguna: sus tablas ya no tienen código. Quien las conserve las tiene descritas en [`5067af1`](https://github.com/Blandskron/KronFlow/blob/5067af1/compliance/data_inventory.yaml) |

- **Se conserva, porque no es de Auth o porque avisa del pasado:** los alias `flowkron` de red, cabeceras y webhooks, aceptados hasta el 31 de enero de 2027; el nombre de la base `kronflow_auth`; `flowkron_admin` en volúmenes antiguos; la limpieza de claves antiguas del navegador; y el paso que impide conectarse al rol de Auth.
- **Aceptación:** Cumplida. Sin referencias activas a `JWT_*`, `jwt_public`, `SIGNING_KEY_*`, `auth:8000` ni `backend/auth`, salvo historial, avisos de actualización y las excepciones anteriores.
- **Pruebas**, el 26 de diciembre de 2026 y con datos sintéticos:
  - Operational 342 (una omitida), Agent 75, Mail 96, BFF 56, CRM 84 y landing 14. En la tanda completa falló una de Operational por su servidor falso, que cerraba la conexión sin leer la petición. Corregido, pasó tres veces seguidas; la tanda completa no se repitió en local.
  - Correo de extremo a extremo, 20 de 20. Los cinco laboratorios con KronIAM 1.1.0: la peor retirada de acceso tardó 33,7 segundos.
  - Smoke estándar y de demo desde cero.
  - Actualizar desde la versión con Auth, volver a ella y actualizar otra vez: la cuenta antigua, las 35 tablas de `auth_` y la empresa nueva se conservan, y el rol de Auth ya no puede entrar.
- **Reversión:** Volver a la versión anterior con KronIAM como autoridad.

##### F9-05 · Destrucción de datos y claves de Auth

- **Prioridad y estado:** P2 · `Pendiente`
- **Objetivo y alcance:** Eliminar el schema `auth_`, los volúmenes `kronflow-jwt-keys`, `kronflow-jwt-public`, `kronflow-auth-media` y `kronflow-iam-config`, y las claves de firma. Confirmar antes que no guardan datos reales sujetos a retención.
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

Donde la evidencia histórica dice «no activar antes de la tarea 31», léase F9-02. «Tarea 24» equivale a F4-02 y «tarea 25» a F7-01.

### Historial: tareas 01 a 23

Las tareas 21 a 23 se probaron primero con una versión previa de KronIAM. Sus ensayos se repitieron completos con la 1.0.0 el 22 de diciembre de 2026, con el mismo resultado. Las cifras de regresión son las de cada tarea en su momento. Los pilotos eran optativos y ya no existen: los sustituyó lo que describen F3 a F6.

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
| 21 P0 · Plataforma y seguridad (03) · [Validada en laboratorio](#tarea-21-oidc-con-kroniam) | Elegir nueva imagen apta para el uso previsto. Configurar externamente issuer, clientes, recursos, redirecciones y secretos separados. Probar también proveedor remoto sin contenedor local. | E3 publicado y probado con biblioteca estándar, discovery, JWKS, PKCE, rotación, introspección, revocación y salida. Mismo issuer alcanzable por navegador y servicios. TLS remoto. | Retirar clientes de prueba y volver al laboratorio aislado. |
| 22 P0 · APIs (12,21) · [Validada en laboratorio](#tarea-22-validación-por-perfil-y-autoridad-única) | Implementar validación por perfil y resolución común de contexto en ambas APIs. Aplicar control de autoridad también a Auth. | Casos 401/403 para token incorrecto, audiencia cruzada, firma inválida, suspensión, Redis o introspección caídos y tenant ajeno. Probar rotación y compatibilidad legacy. | Desactivar perfil nuevo antes del piloto. Después aplicar R. |
| 23 P1 · BFF y Angular (22) · [Validada en laboratorio](#tarea-23-sesión-del-navegador-con-bff) | Añadir entrada, callback, sesión, renovación serializada, logout y cambio de tenant detrás de selector de cohorte. Mantener HttpClient y restringir cabeceras por origen. | E2E de varias pestañas, expiración, CSRF, replay, offline, salida global y retorno malicioso. Sin tokens externos en almacenamiento web ni logs. | Cerrar sesiones BFF y desactivar ruta nueva según R. |

### Evidencias de fase 0

21 de diciembre de 2026. Base `658c839`, exportación de Git, cuentas ficticias y proyectos Docker separados. [Procedimiento repetible](https://github.com/Blandskron/KronFlow/blob/a5148f6/deploy/README.md#referencia-de-auth-y-restauración). El ensayo no habilita el cambio de autoridad.

| Tarea | Resultado y evidencia de ejecución |
| --- | --- |
| 01 · Verificada | Django check sin incidencias y 104 pruebas OK. Operational registró 197 pruebas, una omitida y ningún fallo. Agent 91, Mail 69, Baileys 42, Angular CRM 59 y Landing 14 pasaron. Ruff pasó en el script nuevo. Las suites se ejecutaron en copias limpias con dependencias de prueba y claves sintéticas. |
| 02 · Verificada | Restauración de Auth y dos pruebas FK-15 de Operational dentro del objetivo acordado. Se descartaron las bases de prueba. |
| 03 · Verificada | Compose estándar, demo y laboratorio pasaron config --quiet. Sin perfil IAM, los dos stacks arrancaron y pasaron deploy/bootstrap/smoke.py. El demo `kfzerodemoa71` reutilizó las imágenes del build estándar con sus propios volúmenes y verificó login, administración, datos de tenant, simulación, contacto, rechazo de renovación y suspensión/reactivación. Ambos proyectos se desmontaron sin borrar volúmenes. |

**01 · Contratos.** El [inventario generado](https://github.com/Blandskron/KronFlow/blob/5067af1/deploy/bootstrap/iam_baseline.json) conserva la huella SHA-256 de OpenAPI (70 paths), 91 operaciones DRF, 13 campos del access token antes de firmar, 7 roles con permisos, 8 comandos y 20 modelos con columnas y relaciones. Cada operación indica dominio de destino, consumidor previsto y vista actual. El [ensayo](https://github.com/Blandskron/KronFlow/blob/5067af1/deploy/bootstrap/iam_baseline.py) resolvió las rutas con parámetros sintéticos, comprobó los métodos declarados y la ausencia de TRACE y contrastó una segunda generación con la referencia. Prueba HTTP de `auth/me/` anónima y autenticada. Son comprobaciones de contrato por ruta, no cobertura funcional individual de cada combinación de permisos. El generador advierte sobre SessionBoundJWTAuthentication y colisiones de nombres de enums. Conservar la matriz de rutas junto al esquema.

Cada operación pasó también una prueba de despacho DRF. El método esperado figura en Allow y TRACE se rechaza con 401, 403 o 405. El smoke estándar de `kfzeroa71` pasó sin superusuario, con registro, verificación, alta de workspace, rol propietario y lectura de datos de Operational. Ambos entornos mantienen RS256, issuer y audiencia actuales. Google, proveedores externos de correo y WhatsApp real quedan fuera de los ensayos sintéticos. La retención de auditoría y cuentas sigue bajo `run_iam_retention` y el [inventario de privacidad](compliance/data_inventory.yaml).

**02 · Datos verificados en laboratorio.** Objetivos acordados para el ensayo con diario disponible, cero cambios perdidos y recuperación en 900 segundos como máximo. En SQLite descartable, dos usuarios (uno inactivo), dos tenants, membresías, roles, permisos y sesión. Copia Fernet en memoria con clave efímera, comparación de filas por ID, comprobación de FK y SHA-256 de un avatar sintético vinculado a UserProfile. Baja posterior registrada en diario y aplicada dos veces. Cero diferencias, 0,047 s en la repetición. El ensayo descarta copia, clave y base al salir. No certifica el tiempo de una base de producción ni copia los archivos de usuarios.

Las dos [pruebas FK-15](backend/operational/tests/test_operational_restore.py) pasaron en 30,468 s en conjunto con PostgreSQL 17 descartable y Docker con `--init` (el primer intento sin init agotó el tiempo de cierre de pg_ctl). Validaron pg_dump cifrado y pg_restore, referencias, aislamiento de dos schemas, consentimiento, deduplicación y reaplicación de tombstones sin resurrección de PII. El tiempo incluye preparación y cierre. Los smoke usan PostgreSQL 18. Repetir con el motor y volumen de datos del entorno destino antes de un corte real.

**03 · Laboratorio.** Instancia aislada con propietario sintético creado por CLI, copia cifrada, reinicio y restauración en otro volumen. Se hizo con una versión previa y la sustituye el ensayo de F2-01 con la 1.0.0.

### Evidencias de fase 1

**11 · Administración en preparación, 21 de diciembre de 2026.** [Procedimiento y reversión](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/operational/README.md#ensayo-administrativo-de-migración-tarea-11). La [exportación Django](https://github.com/Blandskron/KronFlow/blob/5067af1/deploy/bootstrap/export_admin_v1.py) genera `kronflow-admin/v1` con campos explícitos. El [importador de Operational](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/operational/scripts/import_admin_v1.py) trabaja sin conexión al origen. Sus [tablas de preparación](backend/operational/app/services/admin_snapshot.py) tienen metadatos independientes, ocho tablas de datos y un manifiesto. Sin ejecución durante el arranque, sin cambios en Auth, JWT, runtime, schemas tenant ni consultas de autorización. El mapa conserva el ID de usuario como ID de actor y vincula únicamente al emisor canónico de Auth.

| Verificación | Resultado |
| --- | --- |
| Origen sintético | Django en SQLite en memoria, dos tenants, un usuario activo y otro inactivo. Se comprobó la exclusión de contraseña, nombre de usuario y hash de invitación. |
| Dos cargas consecutivas del mismo archivo | PostgreSQL 18 descartable, informes idénticos y comparación de todas las columnas por ID. Dos actores y 15 permisos globales. Por tenant, dos membresías (una revocada), una invitación, siete roles, dos asignaciones de rol y 33 relaciones rol-permiso. |
| Reanudación y errores | [Pruebas del importador](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/operational/tests/test_admin_snapshot.py) con interrupción durante el segundo tenant, repetición desde el primero confirmado, duplicados, referencias inexistentes, claves ajenas, estados de baja, archivo cambiado y divergencia en destino. |
| Regresión | Ruff sin errores en los archivos nuevos y selección de CI en Operational. OpenAPI generado con 205 rutas. Suite de Operational con PostgreSQL 17 descartable, 202 pruebas en 374,018 s, 201 aprobadas y una omitida (benchmark opcional del inbox). Pasaron las cinco pruebas nuevas, incluida la FK compuesta que deniega asignar un rol de otro tenant directamente en SQL. |
| Reversión | La interrupción del segundo tenant revirtió sus escrituras y dejó intacto el primero. Reanudación y repetición sin diferencias. Se detuvo el PostgreSQL 18 descartable tras el ensayo. Ningún servicio depende del importador. |
| Límites | Ensayo de una copia completa, con fechas y referencias originales. El manifiesto no acepta una actualización incremental distinta. La reconciliación de deltas, el canje de invitaciones y el cambio de escritor quedan para la tarea 12. Auth sigue siendo la única autoridad. |

#### Tarea 12. Corte administrativo

**Piloto optativo validado el 21 de diciembre de 2026.** Auth conserva la identidad, las sesiones, MFA y la firma de JWT en todos los estados. La [fachada DRF](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/README.md#piloto-administrativo-de-la-tarea-12) mantiene el contrato del navegador y una proyección local. En product, el [escritor de Operational](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/operational/README.md#escritor-administrativo-aislado) valida y aplica el delta administrativo con revisión exclusiva. La proyección se confirma solo tras aceptar la propuesta. El servicio privado no se monta en la aplicación pública. Sin configuración de piloto, Auth sigue siendo también el escritor administrativo.

| Evidencia del [ensayo aislado](https://github.com/Blandskron/KronFlow/blob/5067af1/deploy/bootstrap/admin_cutover_smoke.py) | Resultado |
| --- | --- |
| Dos clústeres PostgreSQL 17, Redis y HTTP interno en loopback, sin red externa | Comparación inicial idéntica. Una modificación en sombra produjo una discrepancia detectable. La barrera rechazó SQL ajeno a la fachada y la pausa devolvió 503 ante escritura. |
| Delta, cambio de escritor y pérdida de confirmación | Cero diferencias en filas, permisos y planes antes de activar product (revisión 3). Al simular pérdida de la respuesta después de preparar un cambio, el siguiente acceso compensó la operación y recuperó la igualdad (revisión 5). |
| Acceso e invitaciones | Se rechazó degradar al único TENANT_OWNER. Un JWT del primer tenant no permitió actuar en el segundo. Un nuevo login en el segundo sí permitió el acceso. El token anterior a la retirada del rol recibió 401. La invitación se aceptó una vez y el segundo intento recibió 400. |
| Plan y reversión | Se denegó el cambio de plan al propietario sin autoridad de plataforma. Con administrador y MFA simulados se aceptó pro. La proyección inversa conservó el plan, el rol reducido y la invitación consumida. Pausa en revisión 14, retorno a Auth en revisión 15 con igualdad completa y barrera retirada. |
| Regresión | Django check y 104 pruebas de Auth aprobadas. Operational generó 205 rutas públicas y registró 206 pruebas, 205 aprobadas y un benchmark opcional omitido. Agent pasó 92 pruebas. Ruff y configuración Compose estándar y demo sin errores. El [inventario](https://github.com/Blandskron/KronFlow/blob/5067af1/deploy/bootstrap/iam_baseline.json) añade el comando admin_writer y conserva las huellas previas de OpenAPI por plataforma, que difieren solo en prefijos de operationId y una etiqueta. |

**Límites del ensayo.** Transferencia completa para una instalación pequeña, con serialización global y dos copias de datos administrativos. El piloto requiere un destino exclusivo, red privada y revocación estricta. No se hizo un corte real ni se conectó KronIAM. El envío de correo y la provisión del runtime al cambiar de plan se simularon. La tarea 13 conserva la responsabilidad de trasladar estos efectos de runtime y probar sus reintentos.

#### Tarea 13. Ciclo de vida

**Piloto validado el 22 de diciembre de 2026, desactivado por defecto.** Auth conserva identidad, MFA, sesiones, JWT y la [fachada](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/README.md#fachada-de-ciclo-de-vida). Operational coordina las operaciones del producto. Los recibos SQL se confirman en la transacción del efecto. La cola de Baileys queda fuera de los schemas CRM para sobrevivir a una suspensión. No se requiere una función nueva de KronIAM.

| Evidencia reproducible | Resultado |
| --- | --- |
| [Pruebas del módulo](backend/operational/tests/test_tenant_lifecycle.py) en PostgreSQL 17 temporal | Seis casos. Dos provisiones concurrentes con la misma clave entregaron una sola clave de ingesta. Un fallo antes de confirmar revirtió el runtime y el recibo. Se rechazaron un schema entrante, un comando sin autorización y las mutaciones antiguas durante el piloto. |
| Demo, aislamiento y retención | Repetir la demo no duplicó la siembra. Suspender bloqueó inicio, rotación y demo. Se rechazó la purga anticipada. La purga sintética repetida eliminó solo A, conservó el schema B e impidió recrear A. La [fachada](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/apps/tenants/test_lifecycle.py) conservó el expediente ante un recibo de otro tenant. |
| Baileys simulado | Tras perder la respuesta de inicio, el worker consultó el estado sin repetir el POST. Una suspensión anuló un inicio pendiente. La pausa evitó despachos y al reanudar se emitió una sola desconexión. |
| [Ensayo HTTP](https://github.com/Blandskron/KronFlow/blob/5067af1/deploy/bootstrap/admin_cutover_smoke.py) sin red externa | Tres clústeres PostgreSQL, Redis y dos procesos Operational. En modo product, el plan pro creó el runtime activo. La rotación devolvió 200 sin caché y 409 al repetir. La reversión devolvió la administración a Auth con paridad en revisión 15. |
| Regresión | Operational ejecutó 212 pruebas, 211 aprobadas y una prueba opcional de volumen omitida. Pasaron la [matriz v3–v22](backend/operational/tests/test_tenant_upgrade_matrix.py), el inventario de datos y OpenAPI con 207 rutas. Auth pasó el chequeo Django y 107 pruebas. Ruff y Compose estándar y demo sin errores. |

**Límite y reversión.** El piloto exige conservar la misma clave entre reintentos. Las confirmaciones de Auth, Operational y el conector son independientes. Congelar entradas, pausar, conciliar recibos y drenar antes de devolver la coordinación según el [procedimiento operativo](https://github.com/Blandskron/KronFlow/blob/a5148f6/backend/operational/README.md#pausa-y-reversión). Una purga física es irreversible. Sin datos reales, conexión a WhatsApp, despliegue de KronIAM ni cambio de autoridad.

#### Tarea 14. Contacto y DSAR

**Piloto optativo validado el 22 de diciembre de 2026.** Auth sigue siendo la única autoridad de identidad. La [fachada](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/README.md#piloto-de-contacto-y-dsar) conserva permisos de personal, rutas, consentimiento y CSRF. En modo product [Operational](backend/operational/README.md#contacto-de-la-landing) guarda las consultas fuera de los schemas CRM y ejecuta exportación, borrado y retención. El modo predeterminado sigue siendo auth. No se necesitan cambios en KronIAM.

| Evidencia | Resultado |
| --- | --- |
| [Ensayo HTTP de ida y vuelta](https://github.com/Blandskron/KronFlow/blob/5067af1/deploy/bootstrap/contact_cutover_smoke.py) con PostgreSQL 17 aislado | Dos filas transferidas con igualdad de campos. Una nueva solicitud repetida conservó el recibo. Se rechazaron cambios de contenido para la misma clave, falta de consentimiento, exceso de longitud y el sexto intento por minuto. Durante la pausa el alta devolvió 503. |
| Privacidad y reversión | Se rechazaron el acceso anónimo, el borrado sin permisos y la consulta interna sin autorización adicional. La exportación por correo devolvió dos filas sin IP ni agente de usuario. Retención retiró una y DSAR la otra. Al revertir se recuperó exclusivamente el mensaje ajeno a ambas bajas, con su ID original. |
| Landing y correo | Nginx 1.27 y Django en red interna descartable devolvieron 200 al pedir CSRF, 403 sin token y 201 con token. El [worker con transporte simulado](backend/operational/tests/test_landing.py) emitió un solo aviso ante duplicados y dejó una respuesta incierta para conciliación. No hubo correo real. |
| Regresión | Auth pasó 110 pruebas y la referencia de 70 rutas, 91 operaciones y 20 modelos. Operational pasó 212 pruebas con una de volumen opcional omitida, inventario PII y OpenAPI de 207 rutas. Landing pasó lint, 14 pruebas y build. Ruff y Compose estándar y demo conformes. |

**Límites.** El [procedimiento de pausa y retorno](https://github.com/Blandskron/KronFlow/blob/a5148f6/deploy/README.md#traslado-de-contacto) requiere que el conjunto completo quepa en 500 filas y en el límite HTTP, también al volver. Antes de superar esa capacidad se requiere traslado por lotes. No hay cambio de escritor en una instalación real. El proxy de Compose comparte el límite por IP si no se configura una cadena de confianza. La edición administrativa de estados sigue disponible solo en el modo anterior.

#### Tarea 15. Privacidad de producto

**Piloto optativo validado el 22 de diciembre de 2026.** Auth continúa como única autoridad de identidad. La [fachada](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/README.md#privacidad-de-producto) mantiene las rutas, autorizaciones y una proyección local. En product, [Operational](backend/operational/README.md#privacidad-de-producto) conserva alias, teléfono de contacto, zona horaria, idioma, avatar WebP y auditoría de administración del producto. La auditoría de seguridad y las sesiones permanecen en Auth. No se cruzan credenciales, claves ni bases de datos con KronIAM.

| Evidencia | Resultado |
| --- | --- |
| [Ensayo aislado](https://github.com/Blandskron/KronFlow/blob/5067af1/deploy/bootstrap/privacy_cutover_smoke.py) con tres clústeres PostgreSQL, Redis y HTTP interno | Tres perfiles verificados. Pausa con 503 y exportación anónima con 401. Se actualizaron preferencias y avatar, se comparó SHA-256 de la imagen exportada y se comprobó igualdad de bytes al reconstruir el archivo. |
| Alcance y retención | Auditoría de otro tenant rechazada con 403. La vista autorizada omitió correo e IP y conservó la acción. Se retiró un evento sintético de 366 días. La baja del último propietario devolvió 409. La del miembro eliminó el avatar y desvinculó sus eventos. |
| [Restauración y fallos](backend/operational/tests/test_product_privacy.py) | Tras reintroducir un teléfono obsoleto se ejecutó la reversión dos veces. En ambas se verificaron dos perfiles supervivientes. La baja impidió reimportar los datos anteriores. Se rechazaron huellas incorrectas, revisiones obsoletas, campos de identidad y credenciales internas insuficientes. |
| Regresión | Auth pasó 110 pruebas. Operational ejecutó 216, con 215 aprobadas y una de volumen opcional omitida. Pasaron inventario PII, Ruff, OpenAPI de Operational con 207 rutas, referencia de Auth con 70 rutas, 91 operaciones y 20 modelos, y configuración Compose estándar, demo y laboratorio. |

**Condiciones del retorno.** Seguir el [procedimiento de pausa, conciliación y reversión](https://github.com/Blandskron/KronFlow/blob/a5148f6/deploy/README.md#piloto-de-privacidad-de-producto). La recuperación exige conservar el diario posterior al respaldo, verificar bajas de identidad y evitar reutilización de IDs. El ensayo introdujo datos antiguos deliberadamente en una base descartable. No certifica recuperación ante pérdida simultánea de ambos orígenes ni capacidad de producción.

#### Tarea 21. OIDC con KronIAM

Ensayo del 2026-12-22 con `blandskron/kroniam:1.0.0` y repetido ese día con [`latest`](deploy/compose/kroniam.yml). [Instrucciones y reversión](deploy/README.md#laboratorio-oidc-de-la-tarea-21) · [Ejecutor](deploy/bootstrap/oidc-lab/run.py) · [Cliente](deploy/bootstrap/oidc-lab/client.mjs) · [CI oidc-lab](.github/workflows/validate.yml).

| Prueba | Resultado observado |
| --- | --- |
| Registro externo | Dos manifiestos aplicados dos veces, tres credenciales independientes y dos recursos. Auth sigue como única autoridad del CRM. |
| Conectividad | Chromium y Node usaron el mismo issuer en cada topología, localhost por HTTP e id.example.test por HTTPS con confianza efímera. Un segundo consumidor con configuración externa completó el flujo sin iniciar ni administrar el proveedor. Se simuló el remoto en otra dirección del mismo motor Docker. Queda por comprobar la red de un host externo antes del piloto. |
| Código de autorización | openid-client y Chromium completaron login y consentimiento con PKCE S256, state, nonce, firma y audiencia. El servidor rechazó el verificador incorrecto y denegó la introspección cruzada entre recursos. |
| Sesiones | Refresh rotado, acceso revocado inactivo en introspección, refresh revocado rechazado y salida RP seguida de login_required sin interacción. |
| Claves | Discovery y JWKS válidos. Se observó solapamiento programado. Sin esperar las dos horas, se ensayó por separado el reemplazo inmediato en datos desechables, retirada de la clave anterior y verificación con la nueva tras redescubrimiento. |

La validación habilita el trabajo de integración posterior. No se habilitó confianza en tokens externos en las API reales. Para revertir, retirar el laboratorio y sus clientes sintéticos. No hay cambios de datos ni de claves de KronFlow que restaurar.

#### Tarea 22. Validación por perfil y autoridad única

**Piloto optativo validado el 22 de diciembre de 2026 con `blandskron/kroniam:1.0.0`, desactivado por defecto.** Auth sigue siendo la única autoridad del CRM. Compose no expone ninguna variable del perfil y una prueba lo comprueba. No se usaron datos, cuentas ni claves reales. [Instrucciones y reversión](deploy/README.md#laboratorio-de-apis-de-la-tarea-22) · [Ejecutor](deploy/bootstrap/oidc-lab/run_apis.py) · [Ensayo](deploy/bootstrap/oidc-lab/apis_smoke.py) · [CI oidc-lab](.github/workflows/validate.yml).

| Pieza | Decisión |
| --- | --- |
| [Perfil externo](backend/operational/app/core/external_identity.py), idéntico en Operational y Agent | KronIAM emite access tokens opacos. Cada API los valida por introspección con su propio cliente y exige `active`, emisor, audiencia exacta, sujeto y vigencia. Las URL salen de la configuración, nunca del token. Los JWT siguen el perfil de Auth. Un fallo no prueba el otro emisor. Sin caché, la revocación rige en la petición siguiente. |
| [Contexto común](backend/operational/app/services/identity_authority.py) | El proceso privado de la tarea 12 resuelve `(iss, sub) → actor_id`, autoridad y membresía activa. X-Tenant-ID solo selecciona. Roles, permisos y plan salen del producto. Se ignoran `roles` y `organization` del proveedor. |
| Autoridad por persona | Estados `legacy → linking → external → blocked`, con generación comparada en cada cambio y vínculo único. Los tokens anteriores al último corte no se recuperan. Los cambios de estado no tienen ruta HTTP. |
| [Control en Auth](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/apps/shared/authority.py) | Con `IDENTITY_AUTHORITY_ENFORCED`, una persona externa no puede usar tokens ni sesiones de Auth, entrar, renovar ni restablecer su contraseña. Sin respuesta de la autoridad, se deniega. |

| Prueba con KronIAM real y HTTP entre servicios | Resultado observado |
| --- | --- |
| Antes del corte | Token de Auth 200 y token externo 403 en ambas API, también durante la vinculación. |
| Después del corte | Externo 200 y Auth 401 en ambas API para la misma persona. En Auth, acceso 401, entrada 403 y renovación 401. Otra persona siguió con Auth sin cambios. El token externo emitido antes del corte recibió 403. |
| Token incorrecto | 401 para audiencia cruzada entre Operational y Agent, ID token, refresh token, firma alterada y token desconocido. |
| Tenant | 403 para tenant ajeno, sin selección y con membresía suspendida. Al bajar el rol, Agent respondió 403 y Operational mantuvo la lectura. |
| Rotación y revocación | Acceso válido tras renovar y reemplazar la clave de firma. Un token revocado recibió 401 en la petición siguiente. KronIAM invalidó también su renovación. |
| Caídas | Sin Redis, token de Auth 401 y externo 200. Sin KronIAM, externo 401 y Auth 200. |
| Reversión R | Bloqueo de ambos emisores y vuelta a Auth. La sesión antigua siguió en 401 y solo sirvió una entrada nueva. |

**Regresión.** Operational ejecutó 233 pruebas, con 232 aprobadas y una de volumen opcional omitida. Auth pasó 113 y Agent 98. Se conservan 207 rutas en Operational y la referencia de Auth, sin migraciones nuevas. Se repitieron los ensayos de las tareas 12 a 15 y 21.

**Corrección en la tarea 12.** Cada cambio administrativo quedaba pendiente hasta la siguiente petición a Auth, lo que habría bloqueado a quien ya no lo usa. La [fachada](https://github.com/Blandskron/KronFlow/blob/5067af1/backend/auth/apps/tenants/admin_facade.py) confirma ahora tras el commit.

**Límites.** Laboratorio en un único motor Docker, por HTTP en loopback. Falta medir la latencia de introspección con carga. No cubre la vinculación con reautenticación (24) ni máquinas (25). El BFF se validó en la tarea 23. `auth/verify` solo comprueba firma y vigencia, igual que antes. No activar con datos reales antes de la tarea 31.

#### Tarea 23. Sesión del navegador con BFF

**Piloto optativo validado el 22 de diciembre de 2026 con `blandskron/kroniam:1.0.0`, desactivado por defecto.** Auth sigue siendo la única autoridad del CRM. Desde A-08 es un [servicio propio](backend/bff/README.md) que Compose no arranca por defecto. La build normal de Angular no muestra la opción y una prueba comprueba ambas cosas. Solo se usaron datos sintéticos. [Instrucciones y reversión](deploy/README.md#sesión-del-navegador-de-la-tarea-23) · [Ejecutor](deploy/bootstrap/oidc-lab/run_bff.py) · [Recorrido](deploy/bootstrap/oidc-lab/bff.mjs) · [CI oidc-lab](.github/workflows/validate.yml).

| Pieza | Decisión |
| --- | --- |
| [Proceso BFF](backend/bff/app/main.py) | Se publica en `/bff/` del origen del CRM. Code con PKCE S256, state de un solo uso ligado al navegador, nonce y [validación completa del ID token](backend/bff/app/oidc.py). KronIAM asigna un recurso por aplicación, así que encadena dos autorizaciones y exige el mismo sujeto. Cada API recibe solo su token. |
| [Sesión](backend/bff/app/store.py) | Cookie opaca `HttpOnly`, `SameSite=Strict` y, con HTTPS, `Secure` con prefijo `__Host-`. Tokens cifrados en Redis. Una hora de inactividad y ocho como máximo. |
| Renovación | Un bloqueo por sesión y API la comparte entre pestañas y procesos. Se consulta la autoridad antes y después. Una salida simultánea no revive la sesión. |
| CSRF y proxy | Token por sesión en todas las llamadas, incluidas las lecturas, y control de origen. Listas cerradas de cabeceras, solo rutas `/api/v1` y ninguna redirección. |
| Cohorte | La build ofrece la entrada y el servidor decide: solo obtiene sesión quien tiene autoridad `external`. |
| [Angular](frontend/app/src/app/core/interceptors/auth.interceptor.ts) | Mantiene HttpClient. No guarda tokens ni tenant de KronIAM. Cada pestaña conserva su tenant y cambiarlo recarga la aplicación. Bearer, tenant y correlación ya no se envían a otros orígenes. |

| Prueba en Chromium con KronIAM, Angular y servicios reales | Resultado observado |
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
| `iat`, `auth_time` y `acr` en la introspección | B3 | El BFF los guarda desde el ID Token y los firma para Operational (F3-05) |
| Activación por lotes de personas importadas | B7 | Enlaces por lotes pequeños (F4-02) |
| Cambio de correo por la persona | B8 | Corregir antes de importar (F1-02) |
| Resultado de conformidad con 1.0.0 | B11 | Pruebas propias del flujo usado (F2-03) |
| Imagen firmada y con procedencia | B10 | Digest, commit OCI y SBOM (F2-01) |

KronIAM espera además un informe de integración de KronFlow (T1-18 de su [plan](https://github.com/Blandskron/KronIAM/blob/v1.0.0/docs/13-roadmap.md)). Lo aporta F2-03.
