# ENDPOINTS — `backend/baileys`

Inventario del 100 % de las rutas registradas en `src/http.ts` (servidor `node:http` sin framework: no hay más mecanismos de registro). El conector no expone WebSockets ni colas; sus otros canales son el socket saliente a WhatsApp Web y las llamadas HTTP salientes de §3.

**Comunes a todas las rutas:** `Cache-Control: no-store`, `Content-Type: application/json; charset=utf-8`, `X-Request-ID` (refleja el recibido si cumple `[A-Za-z0-9._:-]{1,128}`, si no genera un UUID). La ruta se resuelve sobre `pathname` (se ignora la query). Salvo `/health`, exigen `Authorization: Bearer <BAILEYS_INTERNAL_TOKEN>` **antes** del enrutamiento: sin él → `401 {"error":"unauthorized"}` incluso para rutas o métodos inexistentes. Ruta desconocida autenticada → `404 {"error":"not_found"}`. Error inesperado → `503 {"error":"whatsapp_session_unavailable"}` (log con `tenant`, `request_id`, `err_type`). `{id}` = `^[1-9][0-9]{0,14}$` (ID de empresa en IAM); cualquier otro valor → `404`.

## 1. Resumen y clasificación

| # | Método | Ruta | Propósito | Consumidor | Auth | Pruebas | Clasificación inicial → final |
| --- | --- | --- | --- | --- | --- | --- | --- |
| E1 | `GET`, `HEAD` | `/health` | Liveness | `HEALTHCHECK` del Dockerfile | — | connector "protects QR…", hardening "routing…", smoke | Funcional con mejoras (query → 401) → **Correcto** |
| E2 | `GET` | `/internal/baileys/tenants/{id}/session` | Estado + QR + diagnóstico | `auth` `TenantViewSet.whatsapp` ← CRM | Bearer | connector "isolates tenant…", "discards a rendered QR…", hardening "read-only calls…", smoke | Funcional con mejoras (asignaba estado) → **Correcto** |
| E3 | `POST` | `/internal/baileys/tenants/{id}/session` | Iniciar/retomar vínculo | `auth` ← CRM "Generar código QR"/"Reintentar" | Bearer | connector "isolates…", "stop invalidates…", smoke | Funcional con mejoras (error de readiness ambiguo) → **Correcto** |
| E4 | `DELETE` | `/internal/baileys/tenants/{id}/session` | Desconectar y borrar credenciales | `auth` ← CRM "Desconectar"; `auth.services.disconnect_whatsapp` (suspensión de empresa) | Bearer | connector "isolates…", hardening "close keeps…/stop unlinks" | **Correcto** |
| E5 | `POST` | `/internal/baileys/tenants/{id}/messages` | Respuesta humana | worker de `operational` (`send_whatsapp_human_reply`) | Bearer | human-reply (1), hardening (4) | **Defectuoso** (ignoraba `idempotency_key`; validación laxa) → **Correcto** |
| E6 | `POST` | `/internal/baileys/session/start` | Iniciar sesión de laboratorio | ninguno en el repo | Bearer | connector "protects QR…", hardening "routing…" | Sin consumidores identificados (se conserva) |
| E7 | `GET` | `/internal/baileys/session` | Estado + QR de laboratorio | ninguno en el repo | Bearer | connector "protects QR…" | Sin consumidores identificados (se conserva) |

Totales: 7 rutas (8 combinaciones método/ruta contando `HEAD`), 7 analizadas, 7 con pruebas automatizadas, 6 ejercidas además contra el proceso real ([TEST_REPORT.md](TEST_REPORT.md) §3). Ninguna se eliminó: E6/E7 pueden tener consumidores externos (laboratorio documentado en README).

## 2. Contratos

### E1 `GET|HEAD /health`

- Respuesta `200 {"status":"ok","service":"kronflow-baileys"}` (antes `"kronflow-baileys-services"`; el único consumidor, el healthcheck, solo mira el código). Otro método → `405`, `Allow: GET, HEAD`.
- Sin efectos. No revela tenants ni versión.

### E2–E4 `/internal/baileys/tenants/{id}/session`

- Métodos: `GET`, `POST`, `DELETE`; otro → `405`, `Allow: GET, POST, DELETE`. Sin cuerpo.
- Respuesta `200`:
  ```json
  {"status":"disconnected|connecting|qr_pending|connected|pairing_required",
   "qr":"data:image/png;base64,…",
   "diagnostics":{"status_changed_at":"ISO","recent_transitions":[{"status":"…","changed_at":"ISO"}],
     "last_connected_at":"ISO","disconnect_cause":"signed_out|invalid_session|replaced_session|provider_denied|device_mismatch|temporary|startup_failed|workspace_unavailable|manual",
     "retry_attempts":0,"retry_limit":5,"next_retry_at":"ISO","retry_exhausted":false,
     "next_action":"connect|scan|wait|retry|relink|none","qr_issued_at":"ISO","qr_expires_at":"ISO"}}
  ```
  `qr` solo aparece en `qr_pending`, si no venció y si el estado no cambió mientras se renderizaba. `GET` de una empresa sin sesión en este proceso → `{"status":"disconnected"}` sin crear estado.
- `POST`: arranca el socket tras consultar `runtime-ready` en Operational. `403/404` allí → `409 {"error":"workspace_inactive"}` (causa `workspace_unavailable`); otro fallo → `503` (causa `startup_failed`). Idempotente: con un socket abierto o un arranque en curso no abre otro.
- `DELETE`: invalida arranques en curso, cierra el socket, descarta mensajes no críticos (conserva bajas) y borra `tenant-{id}/`. Idempotente.
- Modelos: `WhatsAppConnection` en memoria + archivos Baileys en el volumen.

### E5 `POST /internal/baileys/tenants/{id}/messages`

- Solicitud (≤ 64 KiB, `Content-Length` mayor → `413` sin leer):
  `{"phone": string, "text": string, "idempotency_key"?: string|null}`. `phone` se normaliza a dígitos y debe cumplir `^[1-9]\d{6,14}$`; `text` se recorta y debe tener 1–4096 caracteres; `idempotency_key` 1–200 caracteres ASCII visibles.
- Respuestas:

| Código | Cuerpo | Significado para el worker |
| --- | --- | --- |
| `200` | `{"status":"sent","provider_message_id":"…"\|null}` | Completar el job con la referencia |
| `409` | `{"error":"session_not_connected","sent":false,"retryable":true}` | No se envió; reintentar más tarde |
| `409` | `{"error":"consent_withdrawn","sent":false,"retryable":false}` | No se envió; cancelar |
| `409` | `{"error":"idempotency_key_reused","sent":false,"retryable":false}` | **Nuevo.** Misma clave con otro contenido; esta petición no se envió |
| `413` | `{"error":"payload_too_large"}` | Fallo definitivo |
| `422` | `{"error":"invalid_payload"}` / `{"error":"invalid_message_payload"}` | Fallo definitivo |
| `502` | `{"error":"whatsapp_send_failed","sent":null,"retryable":true}` | Resultado desconocido |
| `503` | `{"error":"whatsapp_session_unavailable"}` | Sesión sin capacidad de envío |

- Idempotencia: la clave se agrupa por empresa (`{id}:{key}`) con huella SHA-256 de `phone\ntext`. Un reintento se une al intento original; solo un fallo `409 sent:false` libera la clave. Sin clave, el comportamiento anterior se mantiene (compatibilidad).
- Efecto: `socket.sendMessage` con ID generado por Baileys y espera de ACK ≤ 60 s. Bloquea si hay una `BAJA` pendiente del contacto.
- Compatibilidad: el worker ya enviaba `idempotency_key` y ya interpreta `409 sent:false retryable:false` como fallo definitivo (`outbox_dispatcher.py`), así que el código nuevo no requiere cambios en Operational.

### E6 `POST /internal/baileys/session/start` y E7 `GET /internal/baileys/session`

- Sesión única de laboratorio con ingesta por `X-Tenant-Code` + `X-Ingest-Key`. E6 → `202 {"status"}` o `409` si requiere revincular; E7 → `200 {"status","qr"?}` sin diagnóstico. Métodos erróneos → `405` (`Allow: POST` / `Allow: GET`).
- Credenciales ahora en `sessions/legacy/` (la raíz si ya contenía `creds.json`).

## 3. Llamadas salientes (el conector como cliente)

Todas con `redirect: "error"`, timeout y, desde esta auditoría, `X-Request-ID` propio. Cabeceras de puente: `X-KronFlow-Tenant: {id}` + `X-Baileys-Token` (nunca `X-Flowkron-Tenant`, que Operational solo acepta por compatibilidad).

| Destino | Método y ruta | Cuándo | Timeout |
| --- | --- | --- | --- |
| Operational | `GET /api/v1/ingest/whatsapp/runtime-ready` | antes de abrir un socket de empresa | 5 s |
| Operational | `GET\|POST /api/v1/ingest/whatsapp/consent` | cada mensaje / `ACEPTO` / `BAJA` (3 intentos para `BAJA`) | 5 s |
| Operational | `POST /api/v1/ingest/whatsapp/turns/enqueue`, `turns/next`, `turns/claim` | admisión y recuperación de turnos | 5 s / 70 s |
| Operational | `POST /api/v1/ingest/whatsapp/turns/{id}/prepare\|begin-send\|complete\|release` | máquina de estados del turno | 70 s |
| Operational | `POST /api/v1/ingest/whatsapp/receipts` | lotes ≤ 32 recibos, 3 intentos | 5 s |
| agent-core | `POST /api/v1/agent/internal/whatsapp/{id}` | generación de la respuesta | 70 s |
| Operational (laboratorio) | `GET consent`, `POST message` con `X-Tenant-Code` + `X-Ingest-Key` | sesión única | 5 s |
