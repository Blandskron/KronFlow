# INTEGRATIONS — `backend/operational`

Mapa de comunicación del servicio operacional con el resto de KronFlow, verificado contra el código y contra el stack Compose desechable `kronflow-smoke-d`.

## Mapa general

```mermaid
flowchart LR
    CRM[frontend/app<br/>Angular · :8081] -- "Bearer JWT RS256<br/>78 operaciones" --> OPS
    WIDGET[Sitio del cliente<br/>webchat embebido] -- "Origin + X-Webchat-Session<br/>CORS propio sin credenciales" --> OPS
    EXT[Meta · Shopify · Mercado Pago · Twilio] -- "HMAC por ruta de webhook" --> OPS
    INTEG[Integraciones / MCP / formularios] -- "X-KronFlow-Key · form_token" --> OPS
    AUTH[auth<br/>Django · :8000] -- "X-Internal-Token<br/>/internal/tenants/*" --> OPS
    AGENT[agent-core<br/>FastAPI · :8002] -- "X-Internal-Token<br/>/internal/tenants/{id}/context/*" --> OPS
    BAILEYS[baileys-services<br/>Node · :3001] -- "X-Baileys-Token + X-KronFlow-Tenant<br/>/api/v1/ingest/whatsapp/*" --> OPS
    OPS[operational<br/>FastAPI · :8001]
    OPS --- PG[(PostgreSQL 18<br/>public + tenant_*)]
    OPS --- REDIS[(Redis<br/>revocación JWT · rate limit)]
    OPS --- VOL[(volumen<br/>kronflow-operational-attachments)]
    WORKER[operational-worker] --- PG
    WORKER --- VOL
    WORKER -- "HTTP interno" --> MAIL[mail-service]
    WORKER -- "HTTP interno" --> BAILEYS
    WORKER -- "HTTPS + firma HMAC<br/>guard SSRF" --> HOOKS[Receptores de webhooks salientes]
```

## Contratos por consumidor

| Consumidor | Autenticación | Rutas | Verificación |
| --- | --- | --- | --- |
| CRM Web App (`frontend/app`) | `Authorization: Bearer` vía `auth.interceptor.ts`; permisos `users.read`, `crm.manage`, `agents.create`, `audit.read` | 90 llamadas, 78 operaciones distintas | Cada URL construida con `OPERATIONAL_API_BASE_URL` se cruzó contra el OpenAPI real: 0 sin match |
| `auth` | `X-Internal-Token` | `provision`, `suspend`, `activate`, `rotate-ingest-key`, `runtime`, `demo-seed`, `purge` | 7 rutas, todas presentes; smoke estándar (onboarding → aprovisionamiento → lectura) |
| `agent-core` | `X-Internal-Token` | 18 rutas de contexto, reglas, trazas, agentes y política IA | 18 rutas, todas presentes; `agent-core /ready` sano en el smoke |
| `baileys-services` | `X-Baileys-Token` + `X-KronFlow-Tenant` (acepta `X-Flowkron-Tenant`) | mensajes, recibos, turnos (`turns/{id}/{acción}`), consentimiento, clientes | Rutas cruzadas contra el OpenAPI; `baileys-services` sano en el stack |
| Webhooks entrantes | HMAC por ruta (`PublicChannelWebhookRoute.app_secret`) | Meta, Shopify, Mercado Pago, Twilio | Pruebas de firma existentes + nuevas de JSON inválido (`400`) y límite (`413`) |
| Webchat embebido | `allowed_origins` del widget + token de sesión con hash | `sessions`, `messages` | Preflight real desde `https://shop.example` → `204` sin credenciales; `/api/v1/leads` mantiene la allowlist |
| Integraciones y MCP | credencial acotada `X-KronFlow-Key` (acepta `X-Flowkron-Key`) + `Idempotency-Key` | `/integrations/leads`, `/mcp`, WebSocket de voz | Pruebas existentes de MCP/voz; credencial del WebSocket redactada en logs (verificado en el contenedor) |

## Flujo: publicar un workflow (trazabilidad de punta a punta)

```mermaid
sequenceDiagram
  actor U as Usuario
  participant W as workflows-page (Angular)
  participant I as auth.interceptor
  participant O as operational
  participant S as workflow_service
  participant DB as tenant_<slug>
  U->>W: "Publicar revisión"
  W->>I: POST /api/v1/workflows/{id}/publish {expected_version}
  I->>O: + Authorization: Bearer
  O->>O: get_current_principal → crm.manage → TenantRuntime
  O->>S: publish_workflow(...)
  S->>DB: SELECT ... FOR UPDATE (bloqueo optimista por versión)
  alt grafo inválido
    S-->>O: HTTPException 422 {message, errors[]}
    O-->>W: 422 {detail, error_code, errors[{message}]}
    W-->>U: banner con cada hallazgo del compilador
  else grafo válido
    S->>DB: INSERT workflow_revisions + activar
    O-->>W: 200 {success, data: revision}
    W-->>U: aviso de éxito y recarga del Studio
  end
```

## Flujo: adjuntos privados y retención

```mermaid
sequenceDiagram
  participant C as CRM
  participant O as operational (uid 10001)
  participant V as volumen de adjuntos
  participant K as operational-worker
  C->>O: POST /api/v1/attachments/upload (multipart, ≤10 MB)
  O->>V: escribe <schema>/<recurso>/<id>/<uuid> (fuera del event loop)
  O-->>C: 201 metadatos
  Note over K: cada hora: run_due_retention_sweeps
  K->>V: unlink de adjuntos vencidos / borrados por ARCOP
```

Antes de esta auditoría el volumen no existía: el archivo vivía en la capa del contenedor API y el worker, en otro contenedor, no podía borrarlo.

## Compatibilidad del renombrado

| Elemento | Nuevo | Heredado aceptado hasta 2027-01-31 |
| --- | --- | --- |
| Carpeta | `backend/operational` | — (las rutas históricas de `.gitleaksignore` apuntan a commits anteriores) |
| Servicio Compose / host | `operational`, alias `kronflow-operational` | alias `operational-service`, `kronflow-operational-service`, `flowkron-operational-service` |
| `OPERATIONAL_SERVICE_URL` por defecto | `http://operational:8001` | los valores antiguos de `.env` privados siguen resolviendo por los alias |
| `meta.service` / `producer` | `operational` | — (ningún consumidor lee el valor; verificado por búsqueda) |
| Cabeceras entrantes | `X-KronFlow-Key`, `X-KronFlow-Tenant` | `X-Flowkron-Key`, `X-Flowkron-Tenant` |
| Cabeceras de webhooks salientes | `X-KronFlow-Signature`, `-Event-Id`, `-Event-Type` | se emiten también `X-Flowkron-*` para receptores existentes |
| JWT / Redis | issuer `kronflow-auth`, audiencia `kronflow`, prefijo `kronflow:jwt_revoked:` | `flowkron-auth-service`, `flowkron`, `flowkron:jwt_revoked:` |

La resolución de los cinco nombres de host (nuevo, alias y heredados) se verificó desde el contenedor `agent-core` del stack desechable.

## Resiliencia entre servicios

- **Llamadas salientes del worker:** cada envío pasa por `action_outbox_jobs` con lease, `claim_token` comparado en tiempo constante, reintentos acotados y `definitely_not_sent` para errores previos al envío; sin circuit breaker (no justificado: el outbox ya absorbe caídas del destino).
- **Timeouts:** `WORKER_HTTP_TIMEOUT_SECONDS` (15 s) para HTTP saliente; `statement_timeout` en pruebas.
- **Correlación:** `X-Request-ID`/`X-Correlation-ID` validados; la correlación se guarda en los eventos de auditoría (`audit_correlation`).
- **Fallos parciales:** `auth` traduce errores del operacional a `502` sin filtrar el host interno (prueba en `backend/auth`); `/readyz` → `503` saca la instancia de rotación.
