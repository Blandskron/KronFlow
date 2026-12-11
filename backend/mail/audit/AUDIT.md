# AUDIT — `backend/mail` (antes `backend/mail-service`)

Auditoría integral del gateway de correo transaccional de KronFlow y de lo que depende de él: `auth` (`EmailGatewayBackend`), el worker de `operational` (`StdlibOutboxTransport`), Resend (API y webhooks), Redis y el despliegue Compose. Fecha: 2026-12-11. Commit base: `283ff85`.

Documentos: [ENDPOINTS](ENDPOINTS.md) · [INTEGRATIONS](INTEGRATIONS.md) · [ROADMAP](ROADMAP.md) · [TEST_REPORT](TEST_REPORT.md) · [IMPROVEMENTS](IMPROVEMENTS.md) · [FINAL_REPORT](FINAL_REPORT.md).

## 1. Responsabilidad y arquitectura

- **Función:** único punto de salida de correo. Autentica servicios internos (Bearer por cliente), limita cada cliente a sus `sender_key`, fija el remitente desde configuración y entrega por HTTPS a Resend. Recibe webhooks de Resend firmados con Svix.
- **Stack:** FastAPI, httpx, Redis (`redis.asyncio`), pydantic-settings; sin base de datos relacional ni modelos tenant. `passenger_wsgi.py` (a2wsgi) permite hosting WSGI.
- **Estado:** Redis DB 1 guarda idempotencia (`email-gateway:idempotency:<cliente>:<clave>`) y deduplicación de webhooks (`email-gateway:webhook:<svix-id>`). Sin Redis, ambos viven en memoria del proceso.
- **Módulos:** `config` (settings y validación), `security` (Bearer, autorización de remitente), `models` (contratos), `service` (idempotencia + envío), `idempotency` (memoria/Redis), `resend_provider` (HTTP con reintentos), `webhooks`, `rate_limit`, `errors` (nuevo: errores de dominio y su mapeo HTTP), `main` (app, middleware, handlers), `cli/test_email`.
- **Multi-tenant:** el servicio no conoce tenants; el aislamiento se apoya en que solo `auth` y `operational` (servicios de confianza en la red interna) tienen credencial, y en el ámbito de idempotencia por cliente. No recibe `schema_name` ni toca PostgreSQL.

## 2. Estado inicial (medido)

- 11/11 pruebas, `ruff --select E9,F63,F7,F82` limpio, 16 avisos con la configuración completa de ruff (imports sin usar/ordenar, código muerto).
- Latencia in-process de `POST /api/v1/emails/send` (proveedor simulado, 2000 envíos): p50 ≈ 0,98 ms, p95 ≈ 2,56 ms.
- Peor caso con Resend sin responder: la llamada bloqueaba **60,8 s** (3 intentos × 20 s).

## 3. Hallazgos

Severidad: **P0** crítico de seguridad/integridad/disponibilidad · **P1** funcional/integración · **P2** seguridad media/baja, robustez, mantenibilidad · **P3** evolución. Evidencia reproducida contra el código de `283ff85` salvo indicación.

| ID | Sev. | Hallazgo | Evidencia | Estado |
| --- | --- | --- | --- | --- |
| MAIL-01 | P1 | Un envío fallido dejaba su `idempotency_key` en `processing` para siempre (memoria) o 24 h (Redis). Cada reintento recibía `409`, que el worker de operational trata como reintentable: el correo quedaba bloqueado hasta expirar | Repro: `502` y después `409 IDEMPOTENCY_IN_PROGRESS` con la misma clave | Terminado |
| MAIL-02 | P1 | `reply_to` enviado por operational (dirección del tenant) se descartaba en silencio si el remitente no fijaba uno; si lo fijaba, cualquier otro valor devolvía `422` y el worker fallaba el trabajo para siempre | Repro: pedido `tenant@example.com`, enviado `None`; remitente con `reply_to`: `422 INVALID_CONFIGURATION` | Terminado |
| MAIL-03 | P1 | Sin presupuesto total de tiempo: hasta 60,8 s por envío frente a 10 s de timeout en auth y 15 s en el worker. El llamador abandonaba mientras el envío seguía: auth respondía `503` aunque el correo saliera, y el reintento del usuario (clave nueva) duplicaba el correo | Medido con un servidor TCP que no responde | Terminado |
| MAIL-04 | P1 | Rechazos de Resend (`400/422`, mensaje inválido) salían como `502`, así que el worker reintentaba sin fin algo que nunca iba a aceptarse; `401/403` (clave del gateway) era indistinguible; un `2xx` con cuerpo no JSON producía `500` | Lectura de `resend_provider.py` + pruebas nuevas | Terminado |
| MAIL-05 | P1 | Un cliente podía autorizar un `sender_key` sin configurar: el error aparecía al enviar como `422 INVALID_CONFIGURATION` (definitivo para el worker) en lugar de impedir el arranque | Repro: `422 'sender_key desconocido.'` | Terminado |
| MAIL-06 | P2 | Límite de tasa con clave por IP y `--forwarded-allow-ips='*'`: cambiar `X-Forwarded-For` abría una ventana nueva | Repro con uvicorn real y límite 1: `10.0.0.1 → 429`, `10.0.0.2 → 502` (pasa el límite) | Terminado |
| MAIL-07 | P2 | Un Bearer con caracteres no ASCII lanzaba `TypeError` en `secrets.compare_digest` → `500` | Repro: `500` | Terminado |
| MAIL-08 | P2 | `X-Correlation-ID` se reflejaba sin validar en cabecera y logs (falsificación de campos de log) | Lectura de `main.py` | Terminado |
| MAIL-09 | P2 | Los `422` de validación devolvían los valores enviados (destinatarios, cuerpos) | Repro: el destinatario aparecía en la respuesta | Terminado |
| MAIL-10 | P2 | Webhook: JSON inválido daba `500` tras marcar el evento como visto (el reintento de Resend se descartaba como duplicado); sin secreto respondía `401` (parecía firma inválida); `svix-id` sin validar entraba en la clave Redis | Repro: `401` sin secreto; lectura del orden marcar→parsear | Terminado |
| MAIL-11 | P2 | Sin límite de cuerpo HTTP (cuerpos *chunked* sin `Content-Length` se leían completos) | Lectura de código | Terminado |
| MAIL-12 | P2 | La idempotencia no estaba ligada al contenido: la misma clave con otro mensaje devolvía en silencio el resultado del primero | Repro: `200` con el `message_id` anterior | Terminado |
| MAIL-13 | P2 | Almacén de idempotencia en memoria sin expiración ni límite (crecimiento sin cota) y permitido en producción, mientras los webhooks sí exigían Redis | Lectura de `idempotency.py` / `main.py` | Terminado |
| MAIL-14 | P2 | Caída de Redis: `/ready` seguía en `200` y los envíos fallaban con `500` sin código | Lectura de código; verificado tras el cambio con `docker pause` | Terminado |
| MAIL-15 | P2 | Observabilidad: ningún registro de auditoría de envíos; mensajes de error de configuración genéricos sin indicar la variable | Lectura de código | Terminado |
| MAIL-16 | P2 | Imagen: `sh -c` sin `exec` (PID 1 dependía de la shell), confianza en todas las IP de proxy, dependencias de pruebas (`pytest`, `respx`) instaladas en producción | `Dockerfile`, `requirements.txt` | Terminado |
| MAIL-17 | P2 | Código muerto/duplicado: medición de tiempo sin uso en `service.py`, `senders.py` repetía validaciones de `config.py`, imports sin usar, `ErrorDetail` sin usar | ruff (16 avisos) | Terminado |
| MAIL-18 | P1 | Renombrado pedido: `backend/mail-service` → `backend/mail`, Compose `mail`, URL `http://mail:8000`; `flowkron` → `kronflow` | Petición del usuario | Terminado |
| MAIL-19 | P3 | auth no propagaba `X-Request-ID`/`X-Correlation-ID` al gateway | `apps/shared/email_backend.py` | Terminado |
| MAIL-20 | P3 | Los eventos de Resend (rebote, queja) solo se registran; no llegan a `operational` (`contact_suppressions`) | `webhooks.py` | Presentar |
| MAIL-21 | P3 | Límite de tasa y deduplicación de llamadas concurrentes por réplica (memoria) | `rate_limit.py` | Presentar |
| MAIL-22 | P3 | Retirar `/mail` legacy y los alias de red antiguos tras 2027-01-31 | `main.py`, `email.yml` | Presentar |

No se encontraron vulnerabilidades críticas ni altas, código sospechoso, conexiones externas distintas de Resend ni mecanismos de exfiltración. `pip-audit` sin vulnerabilidades conocidas; gitleaks sin fugas.

## 4. Revisión de seguridad (OWASP API Top 10 aplicable)

| Riesgo | Resultado |
| --- | --- |
| API1 BOLA / API5 autorización de funciones | Cada cliente solo usa sus `allowed_senders` (`403`); idempotencia con ámbito por cliente (probado: misma clave en dos clientes = dos envíos) |
| API2 autenticación | Bearer por cliente, comparación en tiempo constante sobre bytes y sin salida temprana; clientes inactivos rechazados; claves duplicadas entre clientes impiden el arranque |
| API3 propiedades / mass assignment | `extra="forbid"`: no se acepta `from`, host SMTP ni credenciales (probado también en `/mail`) |
| API4 consumo de recursos | Cuerpo ≤ 1 MiB (`413`), ≤ 20 destinatarios, cuerpos ≤ 200 000 caracteres, límite por cliente/remitente, presupuesto de 8 s hacia Resend |
| API6 flujos sensibles | El remitente siempre sale de configuración; `reply_to` bloqueable por remitente |
| API7 SSRF | La URL de Resend es configuración (`https://` obligatorio); ningún dato de la petición elige destino de red |
| API8 configuración | Validación al arrancar; producción exige Redis y credenciales; sin `--forwarded-allow-ips='*'` |
| API9 inventario | 5 rutas + documentación OpenAPI; `/mail` deprecated y desactivado por defecto |
| API10 consumo de APIs | Respuestas de Resend validadas; `2xx` sin JSON no provoca reenvío |
| Inyección de cabeceras | `subject` sin caracteres de control; `reply_to` validado como email; remitentes sin CR/LF |
| Webhooks | HMAC Svix, ventana de 5 min contra *replay*, deduplicación persistente, `svix-id` validado |
| Datos personales en logs | Verificado en E2E: logs sin destinatarios ni claves |
| Secretos | Solo por entorno; ningún valor real en código, pruebas o docs |
