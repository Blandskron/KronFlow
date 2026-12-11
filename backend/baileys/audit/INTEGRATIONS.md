# INTEGRATIONS — `backend/baileys`

## 1. Mapa

```mermaid
flowchart LR
  CRM["frontend/app<br/>WhatsAppPageComponent"] -- "Bearer JWT<br/>GET/POST/DELETE /api/v1/tenants/{id}/whatsapp/" --> AUTH["auth :8000"]
  AUTH -- "Bearer BAILEYS_INTERNAL_TOKEN<br/>/internal/baileys/tenants/{id}/session" --> BLY["baileys :3001 (interno)"]
  WORKER["operational-worker<br/>outbox_dispatcher"] -- "Bearer BAILEYS_INTERNAL_TOKEN<br/>POST …/tenants/{id}/messages + idempotency_key" --> BLY
  BLY -- "X-KronFlow-Tenant + X-Baileys-Token<br/>/api/v1/ingest/whatsapp/*" --> OPS["operational :8001"]
  BLY -- "X-Baileys-Token<br/>/api/v1/agent/internal/whatsapp/{id}" --> AGENT["agent-core :8002"]
  BLY <-- "WebSocket Baileys" --> WA(("WhatsApp Web"))
  BLY --- VOL[("volumen baileys-lab-sessions<br/>tenant-{id}/, legacy/")]
  OPS --- PG[("PostgreSQL<br/>schema por tenant")]
  INIT["init (bootstrap)"] -- "internal_token / baileys_internal_token" --> BLY & AUTH & OPS & AGENT
```

| Relación | Autenticación | Contrato | Resiliencia |
| --- | --- | --- | --- |
| CRM → auth | JWT RS256 + permiso `whatsapp.connect`, tenant del token | `ApiResponse<WhatsAppSession>`; errores `AUTH_403_*`, `AUTH_409_WORKSPACE_INACTIVE`, `AUTH_409_WHATSAPP_WORKSPACE_NOT_READY` (nuevo), `AUTH_503_WHATSAPP_DISABLED`, `AUTH_503_WHATSAPP_UNAVAILABLE` | Sondeo cada 2,5 s con `exhaustMap` (sin solicitudes duplicadas); se detiene ante 403/deshabilitado/inactivo |
| auth → baileys | Bearer compartido (archivo `baileys_internal_token`) | snapshot filtrado por `WhatsAppSessionSerializer` (lista blanca), QR descartado si venció | timeout 12 s, sin redirecciones, `select_for_update` del tenant |
| auth (suspensión) → baileys | idem | `DELETE …/session` tras suspender en Operational (orden: primero bloquear datos) | timeout 15 s |
| worker → baileys | idem | E5 ([ENDPOINTS.md](ENDPOINTS.md)) | outbox con `begin_outbox_execution`, timeout 15 s, `409 sent:false` = no enviado; **idempotencia en el conector** evita doble envío en reintentos |
| baileys → operational | `X-KronFlow-Tenant` + `X-Baileys-Token` (HMAC compare en `tenant_resolver.py`) | consentimiento, turnos, recibos, `runtime-ready` | timeouts 5/70 s, reintentos acotados con backoff exponencial solo en etapas seguras (bajas, completar, recibos), `X-Request-ID` |
| baileys → agent-core | `X-Baileys-Token` | `AgentMessageResponse` (`reply.content`, `requires_human`) | timeout 70 s; un fallo libera el turno y lo reintenta sin volver a llamar al modelo si ya estaba preparado |
| baileys ↔ WhatsApp | credenciales Baileys por empresa | mensajes directos de texto, recibos | reconexión exponencial (1–16 s, 5 intentos), causas permanentes → `pairing_required` |

## 2. Flujo: vincular una cuenta

```mermaid
sequenceDiagram
  actor U as Usuario
  participant C as CRM (Angular)
  participant A as auth
  participant B as baileys
  participant O as operational
  U->>C: "Generar código QR"
  C->>A: POST /tenants/{id}/whatsapp/ (JWT)
  A->>A: permiso + tenant activo + ensure_open_workspace
  A->>B: POST /internal/baileys/tenants/{id}/session
  B->>O: GET runtime-ready
  alt 403/404
    B-->>A: 409 workspace_inactive
    A-->>C: 409 WHATSAPP_WORKSPACE_NOT_READY
    C-->>U: "Tu espacio de trabajo todavía se está preparando…" (botón disponible)
  else listo
    B->>B: abre socket, espera QR
    B-->>A: 200 {status: qr_pending, qr, diagnostics}
    A-->>C: 200 (QR solo si vigente)
    C-->>U: QR + hora de vencimiento; sondeo cada 2,5 s
  end
```

## 3. Flujo: respuesta humana (outbox)

```mermaid
sequenceDiagram
  participant W as operational-worker
  participant B as baileys
  participant WA as WhatsApp
  W->>W: claim job, verificar consentimiento, begin_outbox_execution
  W->>B: POST …/messages {phone,text,idempotency_key}
  B->>B: IdempotencyCache(tenant:key)
  B->>WA: sendMessage (ACK ≤ 60 s)
  Note over W,B: si el worker vence (15 s) y reintenta con la misma clave,<br/>se une al intento en curso: un solo envío
  WA-->>B: ACK id
  B-->>W: 200 {status: sent, provider_message_id}
  W->>W: complete_outbox_action, Message.delivery_status = sent
  WA-->>B: recibos delivered/read
  B->>B: ReceiptBuffer (solo turnos durables)
```

## 4. Flujo: mensaje entrante

`messages.upsert` → `normalizeInbound` (solo directos de texto, E.164) → `InboundQueue` (una conversación y una escritura de consentimiento a la vez, bajas con prioridad) → `ACEPTO`/`BAJA` se guardan en Operational y se confirman al contacto; mensajes normales con consentimiento → `turns/enqueue` → recuperación `turns/next` → agent-core → `prepare` → `begin-send` → envío con ID reservado → `complete`. Detalle de garantías en [README](../README.md#durabilidad).

## 5. Datos y consistencia

- El conector no tiene base de datos. Operational es la fuente de verdad de consentimiento, turnos, mensajes y recibos (schema por tenant resuelto desde `auth_tenant_id`; el conector nunca envía `schema_name`).
- Estado efímero por proceso: QR, diagnóstico, colas, caché de idempotencia. Una sola réplica por volumen.
- Credenciales en `baileys-lab-sessions` (`0700`, usuario `node`). `DELETE` y la suspensión de la empresa las borran.

## 6. Configuración y nombres

| Elemento | Valor |
| --- | --- |
| Servicio Compose | `baileys` (`deploy/compose/whatsapp.yml`) |
| Alias de red | `kronflow-baileys`; heredados hasta 2027-01-31: `baileys-services`, `kronflow-baileys-services`, `flowkron-baileys-services` |
| URL usada por auth y el worker | `BAILEYS_SERVICE_URL=http://baileys:3001` |
| Secreto | `channel/internal_token` generado por `deploy/bootstrap/initialize.py` y copiado a `iam`, `operational`, `agent` como `baileys_internal_token` |
| Volumen | `baileys-lab-sessions` (sin cambios) |
