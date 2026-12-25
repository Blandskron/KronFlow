# KronFlow Mail (`backend/mail`)

Gateway interno de correo transaccional de KronFlow (FastAPI). Envía el correo del producto: invitaciones, campañas y avisos del formulario público. La verificación y la recuperación de las cuentas las envía [KronIAM por su propio SMTP](../../deploy/README.md#correo-de-kroniam). Recibe envíos autenticados, aplica el remitente autorizado y entrega mediante la API HTTPS de Resend. No acepta credenciales SMTP ni remitentes arbitrarios.

> Antes se llamaba `backend/mail-service`. En Compose el servicio es `mail` (alias `kronflow-mail`) y la URL interna `http://mail:8000`. Hasta el 2027-01-31 también resuelven `mail-service`, `kronflow-mail-service` y `flowkron-mail-service`. Se conservan los prefijos Redis `email-gateway:*` para no perder idempotencia ni deduplicación al actualizar.

```text
operational-worker (outbox) ── Bearer interno ─> mail ─ HTTPS ─> Resend ─> destinatarios
                                                  │
                                     Redis DB 1 (idempotencia, webhooks)
Resend ─ webhook firmado (Svix) ─> gateway ─> mail ─ rebotes y quejas ─> operational
```

## Endpoints

| Método | Ruta | Seguridad | Descripción |
| --- | --- | --- | --- |
| GET | `/health` | Pública | Proceso vivo (healthcheck del contenedor). |
| GET | `/ready` | Pública | `200` solo con Resend, remitentes, clientes y Redis disponibles; si no, `503`. |
| POST | `/api/v1/emails/send` | Bearer interno | Envío idempotente mediante Resend. |
| POST | `/api/v1/webhooks/resend` | Firma Svix | [Eventos de Resend](#rebotes-y-quejas), deduplicados por `svix-id`. |
| POST | `/mail` | Bearer interno | Legacy deprecated; `404` salvo `ENABLE_LEGACY_MAIL_ENDPOINT=true`. |

OpenAPI en `/docs` y `/openapi.json`. Inventario detallado en [AUDIT.md](AUDIT.md#4-endpoints).

### Contrato de envío

```json
{"sender_key": "kronflow", "to": ["persona@example.com"], "subject": "Asunto",
 "text": "Contenido", "html": "<p>Contenido</p>", "reply_to": "ventas@example.com",
 "idempotency_key": "operacion-001"}
```

Respuesta `200`: `{"success": true, "status": "accepted", "message_id": "…", "recipients": 1, "provider": "resend", "duplicate": false}`. `duplicate` es `true` cuando se reproduce el resultado de una solicitud anterior con la misma clave.

- `to`: 1–20 direcciones; se eliminan duplicados sin distinguir mayúsculas.
- `subject`: 1–240 caracteres, sin caracteres de control.
- `html`/`text`: al menos uno, cada uno ≤ 200 000 caracteres. Cuerpo HTTP ≤ `MAX_BODY_BYTES` (1 MiB).
- `idempotency_key`: 8–200 caracteres `[A-Za-z0-9._:-]`, con ámbito por cliente. La misma clave con otro contenido es `422 IDEMPOTENCY_KEY_REUSED`. Si el envío falla, la clave se libera y se puede reintentar; Resend recibe `<cliente>:<clave>` y también deduplica.
- `reply_to`: reemplaza el `reply_to` por defecto del remitente, salvo que el remitente tenga `lock_reply_to: true` (`422 REPLY_TO_FORBIDDEN`).

Errores con el sobre `{"detail": {"code", "message"}}`. Los consumidores reintentan `409`, `429` y `5xx`; el resto de `4xx` es definitivo:

| Estado | Códigos |
| --- | --- |
| 401 / 403 | `AUTH_REQUIRED`, `AUTH_INVALID` / `SENDER_FORBIDDEN` |
| 409 | `IDEMPOTENCY_IN_PROGRESS` (con `Retry-After`), `PROVIDER_IDEMPOTENCY_CONFLICT` |
| 413 | `PAYLOAD_TOO_LARGE` |
| 422 | `VALIDATION_ERROR` (sin eco de valores), `REPLY_TO_FORBIDDEN`, `IDEMPOTENCY_KEY_REUSED`, `PROVIDER_REQUEST_REJECTED` |
| 429 | `RATE_LIMITED` (por cliente y remitente, con `Retry-After`) |
| 502 | `PROVIDER_UNAVAILABLE` |
| 503 | `PROVIDER_NOT_CONFIGURED`, `PROVIDER_AUTH_FAILED`, `STORE_UNAVAILABLE`, `SENDER_NOT_CONFIGURED` |
| 500 | `INTERNAL_ERROR` |

Un envío nunca bloquea más de `RESEND_TOTAL_TIMEOUT_SECONDS` (8 s, reintentos incluidos), por debajo del timeout del worker de Operational (15 s).

## Configuración

Copia [.env.example](.env.example) a `.env` (nunca se versiona). Las piezas deben ser coherentes; el servicio no arranca si un cliente autoriza un `sender_key` inexistente, si dos clientes comparten `api_key` o si `RESEND_WEBHOOK_SECRET` no es `whsec_<base64>`:

```text
MAIL_INTERNAL_API_KEY (operational)         = INTERNAL_CLIENTS_JSON.<cliente>.api_key, un cliente por servicio
MAIL_SENDER_KEY (operational)               ∈ INTERNAL_CLIENTS_JSON.<cliente>.allowed_senders
                                            ∈ claves de EMAIL_SENDERS_JSON
RESEND_API_KEY                              = credencial de Resend con el dominio del remitente verificado
```

| Variable | Defecto | Uso |
| --- | --- | --- |
| `APP_ENV` | `development` | `production` exige `RESEND_API_KEY`, remitentes, clientes y `REDIS_URL`. En Compose: `MAIL_APP_ENV`. |
| `EMAIL_SENDERS_JSON` | `{}` | `{"kronflow": {"from": "KronFlow <no-reply@dominio>", "reply_to": null, "lock_reply_to": false}}` |
| `INTERNAL_CLIENTS_JSON` | `{}` | `{"operational": {"api_key": "…", "allowed_senders": ["kronflow"], "active": true}}` |
| `RESEND_TIMEOUT_SECONDS` / `RESEND_TOTAL_TIMEOUT_SECONDS` | `5` / `8` | Por intento / envío completo. |
| `REDIS_URL` | vacío | En Compose, [usuario propio](../../deploy/README.md#usuarios-de-redis) leído de `KRONFLOW_SETTINGS_DIR`. Sin Redis la idempotencia vive en memoria (una réplica, se pierde al reiniciar). |
| `IDEMPOTENCY_TTL_SECONDS` / `IDEMPOTENCY_LOCK_SECONDS` | `86400` / `60` | Resultado guardado / bloqueo de un envío en curso. |
| `WEBHOOK_DEDUP_TTL_SECONDS` | `604800` | Deduplicación de webhooks. |
| `RATE_LIMIT_REQUESTS` / `RATE_LIMIT_WINDOW_SECONDS` | `100` / `60` | Por cliente y remitente, por réplica. |
| `MAX_BODY_BYTES` | `1048576` | Tamaño máximo del cuerpo HTTP. |

## Desarrollo y pruebas

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m pytest -q
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Las pruebas no llaman a Resend. Cubren autenticación, autorización, validación, idempotencia (incluida concurrencia y Redis), proveedor (reintentos, presupuesto de tiempo, mapeo de errores), webhooks, configuración y el contrato con Operational. Resultados en [AUDIT.md](AUDIT.md#6-pruebas).

CLI de prueba con el mismo proveedor (envía un correo real; usa solo direcciones de prueba como `delivered@resend.dev`):

```powershell
python -m app.cli.test_email --sender-key kronflow --to delivered@resend.dev
```

## Docker

```powershell
docker build -t kronflow-mail .
```

La imagen corre como usuario sin privilegios, con `uvicorn` como PID 1 (apagado ordenado con `SIGTERM`) y healthcheck sobre `/health`. No confía en cabeceras `X-Forwarded-*`. En el stack integrado (`deploy/compose/email.yml`) no publica puertos, no alcanza PostgreSQL y usa Redis DB 1. El [gateway](../../deploy/README.md#gateway) publica su webhook en el host de la API.

## Observabilidad

Cada respuesta incluye `X-Request-ID` y `X-Correlation-ID` (se aceptan del llamador si cumplen `[A-Za-z0-9._:-]{1,128}` y no son solo 7 a 15 dígitos; el worker de Operational los propaga). Los logs usan el [formato JSON común](../operational/README.md#registros-latido-y-métricas). Los logs `kronflow.mail.audit` registran cliente, remitente, número de destinatarios, `message_id`, duplicado, código de error y duración; nunca direcciones, asuntos, contenidos ni claves.

## Rebotes y quejas

En Resend, registrar `https://<host de la API>/api/v1/webhooks/resend` con los eventos `email.delivered`, `email.bounced`, `email.complained` y `email.suppressed`, y poner su secreto en `RESEND_WEBHOOK_SECRET`.

| Evento | Efecto en Operational |
| --- | --- |
| Rebote `Permanent` o `email.suppressed` | Suprime esa dirección en el tenant que hizo el envío |
| `email.complained` | La suprime por queja |
| `email.delivered` | Marca el envío como entregado |
| Rebote `Transient` o `Undetermined`, y cualquier otro | Solo queda en el registro |

- Mail envía a `POST /internal/email-events` el identificador del evento, su tipo, el `message_id` y la fecha. Nunca la dirección.
- Si Operational no confirma, Mail responde `503 EVENT_NOT_DELIVERED` y Resend lo repite durante unas 27 horas. Repetirlo no tiene efecto.
- Un identificador desconocido se acepta sin efecto: es el caso de los avisos internos y del formulario de contacto. Si el correo salió hace menos de un minuto, se pide otro intento, porque puede que el envío aún no se haya anotado.
- **Desactivar:** `MAIL_OPERATIONAL_SERVICE_URL=` vacía en `.env` de Compose. Fuera de él, no indicar `OPERATIONAL_SERVICE_URL`. Si se indica, `OPERATIONAL_INTERNAL_TOKEN` es obligatorio.
