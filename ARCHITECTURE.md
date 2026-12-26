# KronFlow architecture

> **KronFlow — Intelligent CRM** (*Smart conversations. Seamless automation.* · Open Source · By **BLANDSKRON**).

See the [Agents-First protocol](AGENTS.md) and [release readiness](RELEASE_READINESS.md) for current Community v2.0 (`tenant_schema_v22`) boundaries, invariants and verification.

[Topology](#service-topology--monorepo-boundaries) · [Contracts](#integration-contracts--service-boundaries) · in Spanish: [design and decisions](#diseño-y-decisiones), [routes](#rutas-del-gateway), [data and networks](#datos-y-redes) and [identity](#identidad-con-kroniam). Pending work is only in the [roadmap](ROADMAP.md).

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

## Diseño y decisiones

KronFlow está dividido en los servicios que necesita: no hay motivo medido para separar más. En esta parte, *Operations*, *Agents* y *Email* son `operational`, `agent` y `mail`.

### Qué merece ser un servicio

Se separa un proceso solo si cumple alguna de estas condiciones: otra frontera de confianza, estado o ciclo de vida incompatible, tecnología distinta, o una carga que perjudica a las demás. Tener muchas líneas no es motivo.

| Componente | Decisión | Motivo |
| --- | --- | --- |
| **NGINX** | Servicio propio, con imagen oficial y configuración versionada | Un solo sitio para TLS, límites y bloqueo de `/internal`. Los NGINX de las dos apps siguen sirviendo sus archivos |
| **BFF** | Proceso e imagen propios | Guarda tokens y secretos de cliente y no debe tener acceso a la base |
| **KronIAM** | Independiente, imagen oficial | Producto externo con contrato publicado |
| **Operations** (`backend/operational`) | Un servicio y un worker con la misma imagen. **Sin dividir** | Contacto, consentimiento, conversación, campaña y outbox comparten transacciones. Separarlos exigiría consistencia distribuida sin un beneficio medido |
| **Agent** | Independiente y sin estado | Llamadas lentas al modelo, datos que salen a un tercero y escalado propio |
| **Baileys** | Independiente. Se reducirá a adaptador ([A-12](ROADMAP.md#a-12--baileys-como-adaptador)) | Node, conexión permanente, credenciales en disco y una sola réplica |
| **Email** (`backend/mail`) | Independiente | Única pieza con la clave de Resend y receptor de sus webhooks. **No necesita cola propia**: los reintentos ya son del outbox |
| **Frontend** | CRM y landing separados, sin compartir proceso | El CRM habla solo con el BFF. La landing no tiene sesión y no lo necesita |
| Voz, campañas, integraciones, analítica | Dentro de Operations | Ninguna cumple las condiciones con lo medido hoy |

**Cuándo reconsiderar.** Voz, si sus conexiones largas degradan la API. Campañas, si su cola retrasa las respuestas de personas aun con dos workers. Analítica, si sus consultas compiten con la operación. En los tres casos se mide primero ([A-14](ROADMAP.md#a-14--capacidad-y-recuperación-conjunta)).

### Decisiones

| ID | Decisión | Alternativa descartada |
| --- | --- | --- |
| AD1 | Monolito modular en Operations más servicios satélite | Un servicio por dominio: multiplica fallos parciales y despliegues sin necesidad demostrada |
| AD2 | **KronIAM aporta identidad, sesión, factores y la condición de persona activa. Tenants, membresías, roles, permisos y planes siguen en Operations** | Delegarlos en KronIAM: su API es de solo lectura, el token lleva una sola organización, los roles valen por aplicación y no conoce planes. Reconsiderar cuando publique API de escritura |
| AD3 | El gateway no autentica ni autoriza personas. Encamina, termina TLS, limita y bloquea | Validar tokens en NGINX: duplicaría la regla y ocultaría fallos de la API |
| AD4 | El BFF no contiene reglas de negocio ni lee la base. Compone respuestas solo si una medición muestra que varias llamadas perjudican a una pantalla | Un endpoint por pantalla desde el principio: acopla dos despliegues |
| AD5 | Canales, webhooks, webchat, MCP y formularios van del gateway a Operations, **sin pasar por el BFF** | Una sola puerta para todo: una caída de sesiones pararía WhatsApp |
| AD6 | La cola sigue en PostgreSQL | Kafka, RabbitMQ o NATS: se pierde la transacción única entre dato y efecto. Reconsiderar si dos servicios distintos deben consumir el mismo evento, o si dos workers no cumplen el retraso acordado |
| AD7 | HTTP con contrato OpenAPI entre servicios | gRPC o malla de servicios: no hay volumen que lo justifique |
| AD8 | Una credencial por par de servicios, en archivo y rotable | mTLS desde el inicio. Se adopta si los servicios dejan de compartir una red privada |
| AD9 | Un clúster PostgreSQL para KronFlow, con un rol y un schema por propietario. KronIAM usa otro | Una base por servicio: Agent y Mail no guardan nada propio |
| AD10 | Quien publica una respuesta CORS es el servicio. El gateway no añade cabeceras CORS | CORS en NGINX: los orígenes del webchat dependen de cada widget y están en la base |

### Identidad con KronIAM

KronIAM es la única forma de entrar. Se sigue su [contrato 1.1.0](https://github.com/Blandskron/KronIAM/blob/v1.1.0/docs/guias/contrato.md), y la versión está fijada en [kroniam.yml](deploy/compose/kroniam.yml).

| ID | Decisión | Motivo |
| --- | --- | --- |
| D1 | KronIAM es un producto externo. Se consume su imagen, OIDC, introspección, directorio, manifiesto y órdenes documentadas. Nunca su base de datos ni su HTML | Es lo único que su contrato mantiene |
| D2 | Los tokens de acceso son opacos y se validan por introspección. El emisor lo determina el canal o la configuración, no el aspecto del token | Lo dice su contrato |
| D3 | La persona es `(iss, sub)`. El correo es un dato de contacto y nunca vincula | El correo puede coincidir o cambiar de dueño |
| D4 | **Una organización de KronIAM para KronFlow, no una por tenant.** El `organization` del token se compara con la esperada y no resuelve el tenant | Crear organizaciones y miembros no tiene API, el token lleva una sola y el registro abierto crea la cuenta en la inicial. Reconsiderar por cliente empresarial cuando exista API de escritura |
| D5 | Tenants, membresías, invitaciones, planes, roles y permisos quedan en Operational. Los `roles` de KronIAM no conceden nada | Son datos comerciales. El plan limita los permisos y cambia sin pasar por la identidad |
| D6 | El navegador entra por un BFF | Los tokens no llegan a Angular, y el BFF une las dos audiencias y resuelve renovación, CSRF y varias pestañas. La alternativa, un cliente público en Angular, expone tokens a XSS |
| D7 | Introspección en cada petición, sin caché. Si [F8-02](ROADMAP.md#f8-02--rendimiento-y-disponibilidad) obliga a usarla, 30 segundos como máximo | KronIAM admite 60. El margen cubre el resto del camino hasta el límite de 60 segundos |
| D8 | Tres fronteras separadas: personas por KronIAM, servicios por `X-Internal-Token` y canales por clave de ingesta o firma | Una caída de KronIAM no debe parar WhatsApp, webhooks, worker ni campañas |
| D9 | KronIAM tiene su propio SMTP. `backend/mail` conserva el correo del producto | KronIAM solo habla SMTP y Mail solo ofrece HTTP |
| D10 | Contraseñas, factores, sesiones, enlaces y claves de firma no se migran | KronIAM no los admite, y copiarlos ampliaría la exposición |

**Cómo entra una persona.** El BFF la envía a KronIAM con Authorization Code y PKCE S256, y comprueba `state`, `nonce`, firma del ID Token, issuer, audiencia y tiempo. Guarda los tokens cifrados y entrega una cookie opaca `HttpOnly`. Pide un token para cada API, porque KronIAM admite un recurso por aplicación: el de Operational nunca se reenvía a Agent.

**Cómo se autoriza.** Cada API pregunta a KronIAM si el token sigue activo y comprueba issuer, audiencia, vigencia y organización. Operational busca el vínculo `(iss, sub)`, la membresía activa, el rol y el plan, y aplica `schema_translate_map`. Agent obtiene ese contexto de Operational. `X-Tenant-ID` es una selección, nunca una prueba. Ante una respuesta ambigua o ausente, se deniega.

**Cómo se retira.** Suspender a la persona, quitarle el rol o cortar la empresa se nota en la petición siguiente. Cada pestaña abierta lo comprueba cada 20 segundos, y el límite total es de 60.

**Segundo factor.** Obligatorio para propietarios y administradores y para toda acción crítica, y lo exige la API. KronIAM no informa de él en la introspección: el BFF lo toma del ID Token y lo firma para Operational.

**Decisiones del propietario**, del 23 y 24 de diciembre de 2026: instancia dedicada con una sola organización, registro abierto con correo verificado, solo Google como proveedor externo al principio, SMTP propio, 24 horas de pérdida y 4 de parada como máximo. Se aceptó una sola réplica y la falta de revisión externa **mientras no haya usuarios reales**. Falta el [dominio](ROADMAP.md#f1-03--dominio-definitivo).

### Responsabilidades y límites

| Servicio | Responde de | No hace | Contrato |
| --- | --- | --- | --- |
| NGINX | TLS, encaminado por host y ruta, límites por IP, tamaños, `/internal` cerrado, identificador de petición | Autenticar personas, CORS, reglas de negocio | Tabla de rutas de esta sección |
| BFF | Sesión, OIDC, renovación, CSRF, proxy a dos API, composición medida | Decidir permisos, leer la base, atender canales | `/bff/*`. Conserva `ApiResponse` y los códigos de error de cada API |
| KronIAM | Credenciales, factores, federación, sesión de identidad, tokens | Tenants, planes, permisos del CRM | [Contrato 1.1.0](https://github.com/Blandskron/KronIAM/blob/v1.1.0/docs/guias/contrato.md) |
| Operations | Dominio, tenants, roles, planes, consentimiento, outbox, auditoría del producto, orquestación de turnos | Hablar con el modelo, con Resend o con el socket de WhatsApp | OpenAPI. `/api/v1`, `/api/v1/public`, `/api/v1/ingest`, `/internal` |
| Agents | Generar respuestas, extraer texto, recuperar contexto, depurar datos personales antes del modelo, **proponer** acciones | Ejecutar acciones, guardar datos, elegir tenant | OpenAPI. `/api/v1/agent` y su ruta interna |
| Baileys | Socket, QR, credenciales, normalizar mensajes, enviar y dar recibos | Guardar conversaciones. Hoy aún llama a Agents y redacta los textos de consentimiento: [A-12](ROADMAP.md#a-12--baileys-como-adaptador) | Rutas internas de [su README](backend/baileys/README.md) |
| Email | Remitentes autorizados, idempotencia, límites, reintento corto, eventos del proveedor | Decidir destinatarios, guardar contenido, plantillas de campaña | [`/api/v1/emails/send`](backend/mail/README.md) |

**Plantillas de correo.** Las de campaña son datos del tenant y siguen en Operations. Las de verificación y recuperación son de KronIAM. Las de producto, como invitaciones, viven junto a la regla que las envía. Email las recibe ya resueltas: moverlas allí solo se justifica con un segundo emisor.

### Rutas del gateway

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

Lista cerrada: lo que no figura responde 404. Los hosts definitivos dependen del [dominio](ROADMAP.md#f1-03--dominio-definitivo). Las direcciones de webhook ya registradas en proveedores mantienen su ruta.

### Datos y redes

| Dueño | Datos | Acceso |
| --- | --- | --- |
| Operations | `operational`, `product_admin`, `tenant_*`, adjuntos | Rol propio, sin superusuario, con permiso para crear schemas de tenant. El worker usa el mismo |
| Nadie, hasta [F9-05](ROADMAP.md#1-publicar-y-cerrar-auth) | `auth_` y volúmenes de Auth, solo en instalaciones anteriores | El rol de Auth ya no puede conectarse |
| KronIAM | Base y claves propias | Solo KronIAM. Nadie más conoce su contraseña |
| BFF | Sesiones cifradas en Redis | Usuario de Redis limitado a su prefijo |
| Email | Idempotencia en Redis | Usuario limitado a su prefijo |
| Baileys | Credenciales de WhatsApp | Volumen exclusivo y una réplica |
| Agents | Nada | Sin acceso a PostgreSQL |

Cada servicio entra solo en las redes que necesita, y la mayoría no tiene salida a Internet: [tabla de redes](deploy/README.md#redes). PostgreSQL y Redis están en redes distintas porque Email y el BFF necesitan Redis y no deben alcanzar la base. Agents y Baileys no alcanzan ninguna de las dos. `identity` reúne a KronIAM con quienes le preguntan: así Email y Baileys no lo alcanzan.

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

**Es el recorrido al que se quiere llegar** con [A-11](ROADMAP.md#a-11--webchat-durable) y [A-12](ROADMAP.md#a-12--baileys-como-adaptador). Hoy quien toma el turno y llama a Agents es Baileys, con las mismas garantías durables, y el webchat responde en la misma petición.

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
| Operations → Agents (webchat) | Síncrono, hasta [A-11](ROADMAP.md#a-11--webchat-durable) | Credencial del par | 8 s | Respuesta de reserva |
| Baileys → Operations | Síncrono sobre cola durable | Credencial del par | 5 a 70 s | Reintento acotado. `BAJA` siempre se reintenta |
| Worker → Email, Baileys y webhooks | Asíncrono por outbox | Credencial del par o firma HMAC | 15 s | Reintento o `unknown` |
| Email → Operations (eventos) | Síncrono dentro del webhook | Credencial del par | 10 s | 503 a Resend, que lo repite |

Reglas comunes:

- **Tenant.** Lo decide la membresía para personas, la clave de ingesta o la firma para canales, y el identificador de la ruta para servicios. El receptor comprueba siempre `TenantRuntime` activo. Nunca viaja `schema_name`.
- **Persona.** No se propaga en cabeceras de confianza. Quien necesita saber quién es valida su propio token.
- **Permisos.** Se comprueban en el servicio dueño del dato. El BFF y Angular solo ocultan opciones.
- **Tiempos.** Cada salto espera menos que quien lo llama. El webchat aún incumple esta regla.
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

**Métricas.** Latencia y errores por ruta, trabajos pendientes y antigüedad del más viejo por tipo, trabajos `unknown`, latido del worker y estado de los sockets de WhatsApp. Sin identificar personas, y el extremo no se publica. Las que faltan son de [F8-02](ROADMAP.md#f8-02--rendimiento-y-disponibilidad).

| Caída | Personas | Canales y worker |
| --- | --- | --- |
| KronIAM | 503 sin datos. Sesión conservada | Siguen |
| BFF o sus sesiones en Redis | Sin acceso, o entrar de nuevo | Siguen |
| Redis completo | 503 | Siguen, con límites en memoria. Email responde 503 y el outbox reintenta |
| Agents o el modelo | CRM disponible sin simulador | El turno espera. Webchat avisa |
| Email o Baileys | CRM disponible | El trabajo espera en el outbox |
| Worker | CRM disponible | Los efectos se acumulan sin perderse. Alerta por antigüedad |
| PostgreSQL | 503 | Los proveedores reintentan sus webhooks |

**Escalado.** BFF, Agents, Operations y worker admiten varias réplicas por diseño. Está sin probar en conjunto: [A-14](ROADMAP.md#a-14--capacidad-y-recuperación-conjunta). Baileys y KronIAM son de una sola réplica.
