# ENDPOINTS — `backend/mail`

Inventario completo de rutas registradas en `app.main:app` (comprobado con `app.openapi()["paths"]` y `app.routes`). Sobre de error común: `{"detail": {"code", "message"}}`. Toda respuesta lleva `X-Request-ID` y `X-Correlation-ID`.

| # | Método | Ruta | Clasificación inicial | Estado final |
| --- | --- | --- | --- | --- |
| 1 | GET | `/health` | Correctamente implementado | Sin cambios de contrato |
| 2 | GET | `/ready` | Funcional con mejoras (no veía Redis) | Corregido |
| 3 | POST | `/api/v1/emails/send` | Defectuoso (MAIL-01…05, 07, 09, 12) | Corregido |
| 4 | POST | `/api/v1/webhooks/resend` | Funcional con mejoras (MAIL-10) | Corregido |
| 5 | POST | `/mail` | Obsoleto (deprecated, desactivado) | Se mantiene para transición |
| 6 | GET | `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc` | Infraestructura FastAPI | Sin cambios; el esquema documenta seguridad y errores |

## 1. `GET /health`

- **Propósito:** liveness. **Auth:** ninguna. **Respuesta:** `200 {"status": "ok"}`.
- **Consumidores:** `HEALTHCHECK` del Dockerfile y `healthcheck` de `deploy/compose/email.yml`.
- **Por qué no usa `/ready`:** el stack local arranca sin proveedor de correo; con `/ready` el contenedor quedaría *unhealthy* y `docker compose up --wait` fallaría.
- **Pruebas:** `test_health_and_ready`, contenedor real.

## 2. `GET /ready`

- **Propósito:** readiness para enviar. **Auth:** ninguna (servicio sin puertos publicados).
- **Respuestas:** `200 {"status": "ready", "provider": "resend", "senders_configured": n}`; `503 NOT_READY` sin `RESEND_API_KEY`, remitentes o clientes; `503 STORE_UNAVAILABLE` si Redis no responde (nuevo).
- **No expone** URLs, claves ni nombres de clientes.
- **Pruebas:** `test_ready_is_503_without_provider_or_store`; E2E con Redis pausado y recuperado; contenedor sin proveedor (`503`).

## 3. `POST /api/v1/emails/send`

- **Propósito:** enviar un correo transaccional. **Controlador:** `send_email_endpoint` → `send_email` → `EmailService.send` → `ResendEmailProvider.send`.
- **Cabeceras:** `Authorization: Bearer <api_key del cliente>` (obligatoria); `X-Request-ID`/`X-Correlation-ID` opcionales (validados).
- **Autorización:** `authenticate_client` (cliente activo) y `authorize_sender` (`sender_key ∈ allowed_senders`).
- **Solicitud (`EmailSendRequest`, `extra="forbid"`):** `sender_key` `^[a-z0-9][a-z0-9_-]*$` (2–80) · `to` 1–20 emails (deduplicados) · `subject` 1–240 sin control · `html`/`text` ≤ 200 000 (uno obligatorio) · `reply_to` email opcional · `idempotency_key` `^[A-Za-z0-9._:-]+$` (8–200).
- **Respuesta (`EmailSendResponse`):** `success`, `status="accepted"`, `message_id`, `recipients`, `provider="resend"`, `duplicate` (nuevo, aditivo).
- **Errores:** `401 AUTH_REQUIRED|AUTH_INVALID` · `403 SENDER_FORBIDDEN` · `409 IDEMPOTENCY_IN_PROGRESS` (`Retry-After: 2`) `|PROVIDER_IDEMPOTENCY_CONFLICT` · `413 PAYLOAD_TOO_LARGE` · `422 VALIDATION_ERROR|REPLY_TO_FORBIDDEN|IDEMPOTENCY_KEY_REUSED|PROVIDER_REQUEST_REJECTED` · `429 RATE_LIMITED` (`Retry-After`) · `502 PROVIDER_UNAVAILABLE` · `503 PROVIDER_NOT_CONFIGURED|PROVIDER_AUTH_FAILED|STORE_UNAVAILABLE|SENDER_NOT_CONFIGURED` · `500 INTERNAL_ERROR`.
- **Efectos:** reserva de idempotencia (Redis `SET NX`, 60 s) → `POST https://api.resend.com/emails` con `Idempotency-Key: <cliente>:<clave>` → resultado guardado 24 h; si falla, la reserva se libera (compare-and-delete). Log de auditoría sin PII.
- **Consumidores:** `auth` `apps/shared/email_backend.py` (registro, verificación de correo, recuperación de contraseña, invitaciones); `operational` `app/services/outbox_dispatcher.py` (`campaign.delivery.send`, `conversation.email.send`, `notification.external.send` por email).
- **Compatibilidad:** campos y sobre de error intactos; `duplicate` es aditivo; ningún consumidor depende de los códigos que cambiaron (`INVALID_CONFIGURATION` → códigos específicos). Comportamiento ante `reply_to` ampliado (MAIL-02).
- **Pruebas:** 27 en `test_api.py`, 12 en `test_provider.py`, 6 en `test_idempotency.py`; contratos de ambos consumidores; E2E con los clientes reales de auth y operational.

## 4. `POST /api/v1/webhooks/resend`

- **Propósito:** recibir eventos de entrega de Resend. **Auth:** firma Svix (`svix-id`, `svix-timestamp`, `svix-signature`) con `RESEND_WEBHOOK_SECRET`.
- **Respuestas:** `200 {"success": true, "duplicate": bool}` · `400 WEBHOOK_PAYLOAD_INVALID` · `401 WEBHOOK_SIGNATURE_INVALID` (firma, antigüedad > 5 min o `svix-id` inválido) · `413` · `503 WEBHOOK_NOT_CONFIGURED|STORE_UNAVAILABLE` (Resend reintenta).
- **Efectos:** deduplicación por `svix-id` (Redis 7 días) y log `event_type`/`message_id`. No reenvía eventos (MAIL-20, Presentar).
- **Consumidores:** Resend (externo). En Compose no se publica; requiere un proxy HTTPS propio.
- **Pruebas:** 9 en `test_webhooks.py` + 1 en `test_webhook_redis_cycle6.py`; E2E firmado con deduplicación que sobrevive a un reinicio.

## 5. `POST /mail` (deprecated)

- **Propósito:** forma camelCase (`senderKey`, `attachedHtml`, `replyTo`, `idempotencyKey`) del antiguo gateway SMTP, sin credenciales. **Auth:** igual que `/emails/send`.
- **Respuestas:** `404 LEGACY_DISABLED` salvo `ENABLE_LEGACY_MAIL_ENDPOINT=true` (Compose lo fija a `false`); si está activo, idéntico a `/emails/send`.
- **Consumidores:** ninguno en el repositorio; se mantiene para consumidores externos previos. Retiro propuesto (MAIL-22).
- **Pruebas:** desactivado por defecto; forma segura aceptada; campos SMTP rechazados (`422`).
