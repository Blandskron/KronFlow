# Auditoría — `backend/mail` (Correo transaccional)

> Informe consolidado de la auditoría de diciembre de 2026 (antes repartido en `audit/`). Refleja el estado en el momento de la auditoría. Los nombres `auth-service`, `operational-service`, `agent-core`, `mail-service` y `baileys-services` son los anteriores a los renombrados: hoy los servicios son `auth`, `operational`, `agent`, `mail` y `baileys` (los nombres previos siguen resolviendo como alias hasta 2027-01-31).

[Resumen ejecutivo](#1-resumen-ejecutivo) · [Hallazgos](#2-hallazgos) · [Plan de corrección y estado](#3-plan-de-corrección-y-estado) · [Endpoints](#4-endpoints) · [Integraciones](#5-integraciones) · [Pruebas](#6-pruebas) · [Mejoras y propuestas](#7-mejoras-y-propuestas)

## 1. Resumen ejecutivo

Fecha: 2026-12-11. Commit base: `283ff85`.

### 1.1 Resumen

| Indicador | Valor |
| --- | --- |
| Estado inicial | Envío feliz funcional, 11/11 pruebas. Defectos de integración: claves bloqueadas tras un fallo, `reply_to` del tenant perdido, sin presupuesto de tiempo (60,8 s frente a timeouts de 10–15 s), rechazos reintentados sin fin, configuración incoherente detectada al enviar, límite de tasa evitable |
| Estado final | 19 hallazgos P1/P2/P3 resueltos con pruebas; 3 P3 en **Presentar**; 69/69 pruebas; E2E 23/23 con Redis real; contenedor verificado |
| Endpoints identificados / analizados / probados | 5 / 5 / 5 (más las 4 rutas de documentación FastAPI, revisadas) |
| Endpoints corregidos | 3: `/ready`, `/api/v1/emails/send`, `/api/v1/webhooks/resend`; `/mail` hereda las correcciones del envío |
| Vulnerabilidades corregidas | Ninguna crítica ni alta. Medias/bajas: evasión del límite de tasa con `X-Forwarded-For`, `500` con Bearer no ASCII, IDs de traza sin validar, eco de datos en `422`, cuerpos sin límite, `svix-id` sin validar, memoria sin cota |
| Microservicios relacionados | `auth`, `operational` (worker), Redis, Resend, `frontend/app` (indirecto vía auth), `deploy/` |
| Microservicios modificados | `mail` (código, imagen, pruebas, docs); `auth` (propaga IDs de traza + 1 prueba); `operational` (docstring); Compose (`email.yml`, URL por defecto en `backend.yml`); CI; `.env.example` raíz y de `deploy/` |
| Componentes del frontend modificados | Ninguno: no consume `mail`; el registro ya muestra `SIGNUP_MAIL_UNAVAILABLE` con estado de carga y sin doble envío |
| Renombrado | `mail-service` → `mail` (alias `kronflow-mail`); `mail-service`, `kronflow-mail-service` y `flowkron-mail-service` resuelven hasta 2027-01-31. En este servicio no queda ningún valor `flowkron` emitido; el único es el alias de red heredado. Los demás `flowkron` del monorepo son valores heredados que se aceptan y nunca se emiten (AGENTS.md §2.3), fuera de este alcance |

### 1.2 Mejoras

- **Funcionales:** los reintentos del outbox vuelven a enviar tras un fallo; las respuestas a correos de campañas y conversaciones llegan a la dirección del tenant; los mensajes que Resend rechaza fallan una vez y no se reintentan para siempre.
- **UX/UI:** sin cambios de interfaz. El usuario que se registra recibe ahora una respuesta veraz en ≤ 8 s en lugar de un `503` por timeout mientras el correo seguía en curso (causa de correos duplicados al reintentar).
- **Rendimiento:** peor caso ante Resend lento 60,8 → 8,0 s. Latencia in-process +0,05 ms p50 (medida, aceptada).
- **Seguridad:** ver §1 y [AUDIT §4](#24-revisión-de-seguridad-owasp-api-top-10-aplicable).
- **Observabilidad:** auditoría de envíos sin PII, IDs correlacionados con auth, readiness real.

### 1.3 Pruebas

| Suite | Ejecutadas | OK | Fallidas |
| --- | --- | --- | --- |
| mail pytest | 69 | 69 | 0 |
| mail E2E (Redis real, auth y operational reales) | 23 | 23 | 0 (1 fallo del arnés en la primera ejecución, corregido) |
| auth `manage.py test` | 104 | 104 | 0 |
| operational outbox worker | 7 | 7 | 0 |
| Compose `config` | 3 | 3 | 0 |
| pip-audit / gitleaks | 1 / 3 | sin hallazgos | — |

### 1.4 Quality Gates

| Gate | Estado | Evidencia |
| --- | --- | --- |
| 1 — Cobertura funcional | **Aprobado** | 5/5 endpoints inventariados, analizados y probados ([ENDPOINTS](#4-endpoints)) |
| 2 — Integraciones | **Aprobado** | Contratos de auth y operational probados con su código real en E2E; sin cambios incompatibles; alias verificados |
| 3 — Frontend | **Aprobado** | Sin consumidores directos; flujo de error de registro revisado en código. Validación en navegador no ejecutada (ver §5) |
| 4 — Seguridad | **Aprobado** | Sin críticas/altas abiertas; gitleaks y pip-audit limpios; permisos en backend |
| 5 — Calidad técnica | **Aprobado** | ruff completo y de CI limpios; sin dependencias nuevas en tiempo de ejecución (se quitaron `pytest`, `pytest-asyncio`, `respx` de la imagen) |
| 6 — Testing | **Aprobado** | Regresión para cada corrección; resultados reproducibles (`pytest`, `scripts/e2e/run_e2e.py`) |
| 7 — Documentación | **Aprobado** | README del servicio, auditoría, CHANGELOG, AGENTS/ARCHITECTURE/README/skills/CI actualizados |

### 1.5 Riesgos, limitaciones y acciones del operador

- **R1 — acción del operador:** actualizar con `docker compose up --build --wait --remove-orphans`. Sin `--remove-orphans`, el contenedor antiguo `mail-service` sigue en la red con los alias `kronflow-mail-service`/`flowkron-mail-service`, que ahora también tiene el servicio nuevo: las peticiones a esos nombres se repartirían entre ambos.
- **R2 — cambio de comportamiento:** un `reply_to` enviado por un cliente ahora reemplaza el `reply_to` por defecto del remitente (antes `422`). Quien necesite fijarlo debe añadir `"lock_reply_to": true` al remitente en `EMAIL_SENDERS_JSON`.
- **R3 — configuración más estricta:** el servicio no arranca si un cliente autoriza un `sender_key` inexistente, si dos clientes comparten `api_key`, si `RESEND_WEBHOOK_SECRET` no es `whsec_<base64>`, o en `APP_ENV=production` sin `REDIS_URL`. Revisar los `.env` privados antes de actualizar.
- **R4:** `RESEND_TIMEOUT_SECONDS` por defecto baja de 20 a 5 s por intento; un valor mayor en `.env` queda acotado por `RESEND_TOTAL_TIMEOUT_SECONDS` (8 s).
- **Limitaciones:** no se ejecutó el stack completo ni una prueba de navegador (el frontend no se modificó y no consume `mail`); no se llamó a Resend real; el límite de tasa es por réplica; los eventos de rebote no alimentan supresiones (MAIL-20, Presentar).

### 1.6 Conclusión técnica

El gateway pasa de un camino feliz correcto a un comportamiento predecible ante fallos: cada error tiene un código y un estado HTTP que los dos consumidores interpretan bien (definitivo o reintentable), los reintentos no duplican ni bloquean correos, el tiempo de respuesta queda acotado por debajo de los timeouts de quien llama y el estado sobrevive a reinicios en Redis. Lo pendiente (supresiones por rebote, límite distribuido, retiro de compatibilidad) requiere decisiones de producto o de escalado y queda documentado.

## 2. Hallazgos

Auditoría integral del gateway de correo transaccional de KronFlow y de lo que depende de él: `auth` (`EmailGatewayBackend`), el worker de `operational` (`StdlibOutboxTransport`), Resend (API y webhooks), Redis y el despliegue Compose. Fecha: 2026-12-11. Commit base: `283ff85`.

### 2.1 Responsabilidad y arquitectura

- **Función:** único punto de salida de correo. Autentica servicios internos (Bearer por cliente), limita cada cliente a sus `sender_key`, fija el remitente desde configuración y entrega por HTTPS a Resend. Recibe webhooks de Resend firmados con Svix.
- **Stack:** FastAPI, httpx, Redis (`redis.asyncio`), pydantic-settings; sin base de datos relacional ni modelos tenant. `passenger_wsgi.py` (a2wsgi) permite hosting WSGI.
- **Estado:** Redis DB 1 guarda idempotencia (`email-gateway:idempotency:<cliente>:<clave>`) y deduplicación de webhooks (`email-gateway:webhook:<svix-id>`). Sin Redis, ambos viven en memoria del proceso.
- **Módulos:** `config` (settings y validación), `security` (Bearer, autorización de remitente), `models` (contratos), `service` (idempotencia + envío), `idempotency` (memoria/Redis), `resend_provider` (HTTP con reintentos), `webhooks`, `rate_limit`, `errors` (nuevo: errores de dominio y su mapeo HTTP), `main` (app, middleware, handlers), `cli/test_email`.
- **Multi-tenant:** el servicio no conoce tenants; el aislamiento se apoya en que solo `auth` y `operational` (servicios de confianza en la red interna) tienen credencial, y en el ámbito de idempotencia por cliente. No recibe `schema_name` ni toca PostgreSQL.

### 2.2 Estado inicial (medido)

- 11/11 pruebas, `ruff --select E9,F63,F7,F82` limpio, 16 avisos con la configuración completa de ruff (imports sin usar/ordenar, código muerto).
- Latencia in-process de `POST /api/v1/emails/send` (proveedor simulado, 2000 envíos): p50 ≈ 0,98 ms, p95 ≈ 2,56 ms.
- Peor caso con Resend sin responder: la llamada bloqueaba **60,8 s** (3 intentos × 20 s).

### 2.3 Hallazgos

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
| MAIL-20 | P3 | Los eventos de Resend (rebote, queja) solo se registraban; no llegaban a `operational` (`contact_suppressions`) | `webhooks.py` | Resuelto el 2026-12-23 (A-10) |
| MAIL-21 | P3 | Límite de tasa y deduplicación de llamadas concurrentes por réplica (memoria) | `rate_limit.py` | Presentar |
| MAIL-22 | P3 | Retirar `/mail` legacy y los alias de red antiguos tras 2027-01-31 | `main.py`, `email.yml` | Presentar |

No se encontraron vulnerabilidades críticas ni altas, código sospechoso, conexiones externas distintas de Resend ni mecanismos de exfiltración. `pip-audit` sin vulnerabilidades conocidas; gitleaks sin fugas.

### 2.4 Revisión de seguridad (OWASP API Top 10 aplicable)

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

## 3. Plan de corrección y estado

Estados: **Por hacer** · **En progreso** · **Presentar** (propuesta documentada que requiere decisión de producto o arquitectura) · **Terminado**. Hallazgos y evidencia en [AUDIT.md](#2-hallazgos).

| ID | P | Problema | Componentes | Solución | Depende de | Criterio de aceptación | Pruebas | Estado |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| MAIL-18 | P1 | Renombrado `mail-service` → `mail`; `flowkron` → `kronflow` | carpeta, Compose, CI, docs, skills, `.env.example` | `git mv`; servicio `mail`, alias `kronflow-mail`; alias previos hasta 2027-01-31; `MAIL_GATEWAY_URL=http://mail:8000` | — | Sin referencias vivas a `mail-service` salvo alias; nombres previos resuelven | `docker compose config`; `getent hosts` de 5 nombres en el contenedor | Terminado |
| MAIL-01 | P1 | Clave bloqueada tras envío fallido | `service.py`, `idempotency.py` | Bloqueo corto (60 s) + liberación compare-and-delete al fallar | — | Reintento con la misma clave tras `502` envía | `test_failed_send_releases_key…`, `test_unexpected_errors…`, E2E «failed send released its key» | Terminado |
| MAIL-12 | P2 | Clave reutilizada con otro contenido | `service.py`, `idempotency.py` | Huella SHA-256 del contenido guardada con la clave | MAIL-01 | `422 IDEMPOTENCY_KEY_REUSED`, sin envío | `test_reused_key…`, E2E | Terminado |
| MAIL-13 | P2 | Memoria sin límite; producción sin Redis | `idempotency.py`, `config.py` | TTL + máximo 10 000 entradas; `production` exige `REDIS_URL`; lectura de registros antiguos | — | Bloqueos caducan; tamaño acotado; arranque falla sin Redis en producción | `test_memory_store_expires…`, `test_redis_store_reads_records_written_before…`, `test_production_requires…` | Terminado |
| MAIL-02 | P1 | `reply_to` del tenant descartado o rechazado | `service.py`, `config.py` | `reply_to` del remitente es valor por defecto; `lock_reply_to` opcional | — | operational ve su `reply_to` en Resend | `test_reply_to_default_override_and_lock`, E2E «tenant reply_to forwarded» | Terminado |
| MAIL-03 | P1 | Sin presupuesto total de tiempo | `resend_provider.py`, `config.py` | `RESEND_TOTAL_TIMEOUT_SECONDS=8`, `RESEND_TIMEOUT_SECONDS=5`; `Retry-After` solo si cabe | — | Peor caso < 10 s | `test_per_attempt_timeout…`, `test_long_retry_after…`; medición 60,8 → 8,0 s | Terminado |
| MAIL-04 | P1 | Mapeo de errores de Resend | `resend_provider.py`, `errors.py` | `400/422→422`, `401/403→503`, `409→409`, `429/5xx/red→502`; `2xx` sin JSON = aceptado | — | El worker no reintenta rechazos y sí fallos transitorios | `test_provider.py` (12), E2E | Terminado |
| MAIL-05 | P1 | Configuración inconsistente detectada tarde | `config.py` | Validar remitentes autorizados, claves duplicadas, secreto webhook, timeouts; mensajes con el nombre de la variable sin valores | — | El servicio no arranca con configuración incoherente; nunca registra secretos | `test_config.py` (14) | Terminado |
| MAIL-06 | P2 | Evasión del límite con `X-Forwarded-For` | `rate_limit.py`, `Dockerfile` | Clave por cliente y remitente; sin `--proxy-headers`/`'*'` | — | Cambiar la cabecera no abre ventana | `test_rate_limit_is_per_client…` | Terminado |
| MAIL-07 | P2 | Bearer no ASCII → `500` | `security.py` | Comparación en bytes con `hmac.compare_digest`, sin salida temprana, `WWW-Authenticate` | — | `401` | `test_non_ascii_token…`, `test_inactive_client…` | Terminado |
| MAIL-08 | P2 | IDs de traza sin validar | `main.py` | Patrón `[A-Za-z0-9._:-]{1,128}`; `X-Request-ID` y `X-Correlation-ID` en toda respuesta | — | Valores inválidos se reemplazan | `test_request_and_correlation_ids…`, E2E | Terminado |
| MAIL-09 | P2 | `422` con eco de valores | `main.py` | Handler propio: `loc`, `msg`, `type` sin `input` | — | La respuesta no contiene destinatarios ni cuerpos | `test_validation_errors_do_not_echo…` | Terminado |
| MAIL-10 | P2 | Webhook: JSON inválido tras marcar, sin secreto = `401`, `svix-id` libre | `webhooks.py` | Parsear antes de marcar (`400`); `503 WEBHOOK_NOT_CONFIGURED`; validar `svix-id`; `503` si Redis cae; log sin destinatarios | — | Resend reintenta lo que no se procesó | `test_webhooks.py` (9), E2E | Terminado |
| MAIL-11 | P2 | Sin límite de cuerpo | `main.py` | Middleware ASGI `MAX_BODY_BYTES` (declarado y *chunked*) | — | `413` antes de parsear | `test_oversized_bodies_are_413` | Terminado |
| MAIL-14 | P2 | Caída de Redis invisible | `main.py`, `idempotency.py`, `webhooks.py` | `ping` en `/ready`; `StoreUnavailable → 503`; timeouts de socket 2 s | — | `/ready` y envíos en `503`, recuperación automática | `test_ready_is_503…`, E2E con `docker pause` | Terminado |
| MAIL-15 | P2 | Sin auditoría de envíos | `main.py`, `config.py` | Log `email_send_accepted/failed` con cliente, remitente, conteo, id, código, duración; httpx en WARNING | — | Logs útiles sin PII ni claves | E2E (búsqueda de emails y claves en el log) | Terminado |
| MAIL-16 | P2 | Imagen y dependencias | `Dockerfile`, `requirements*.txt`, `email.yml`, CI | `exec uvicorn`, apagado ordenado 20 s, sin confianza en proxies; `requirements-dev.txt`; healthcheck explícito en Compose | — | PID 1 uvicorn, usuario `app`, parada < 2 s | Contenedor real (`/proc/1/cmdline`, `id`, `docker compose stop`) | Terminado |
| MAIL-17 | P2 | Código muerto y estilo | `service.py`, `senders.py`, `models.py` | Eliminar `senders.py` (fusionado en `EmailService.resolve_sender`), no-ops e imports; `LegacyMailRequest.to_send_request` | — | ruff completo sin avisos | `ruff check .` | Terminado |
| MAIL-19 | P3 | Trazas no propagadas desde auth | `backend/auth/apps/shared/email_backend.py` | Enviar `X-Request-ID`/`X-Correlation-ID` de la petición en curso | MAIL-08 | Los logs de mail comparten ids con auth | `test_forwards_request_and_correlation_ids` (auth) | Terminado |
| MAIL-20 | P3 | Rebotes/quejas no llegan a supresiones | `mail`, `operational` | Ver propuesta en [IMPROVEMENTS.md](#7-mejoras-y-propuestas) §3 | — | `test_email_events.py` en ambos servicios | — | Resuelto (A-10) |
| MAIL-21 | P3 | Límite de tasa por réplica | `rate_limit.py` | Ventana en Redis si se despliega más de una réplica | Plan de escalado | — | — | Presentar |
| MAIL-22 | P3 | Rutas y alias heredados | `main.py`, `email.yml` | Retirar `/mail` y alias previos tras 2027-01-31 | Confirmar ausencia de consumidores externos | — | — | Presentar |

## 4. Endpoints

Inventario completo de rutas registradas en `app.main:app` (comprobado con `app.openapi()["paths"]` y `app.routes`). Sobre de error común: `{"detail": {"code", "message"}}`. Toda respuesta lleva `X-Request-ID` y `X-Correlation-ID`.

| # | Método | Ruta | Clasificación inicial | Estado final |
| --- | --- | --- | --- | --- |
| 1 | GET | `/health` | Correctamente implementado | Sin cambios de contrato |
| 2 | GET | `/ready` | Funcional con mejoras (no veía Redis) | Corregido |
| 3 | POST | `/api/v1/emails/send` | Defectuoso (MAIL-01…05, 07, 09, 12) | Corregido |
| 4 | POST | `/api/v1/webhooks/resend` | Funcional con mejoras (MAIL-10) | Corregido |
| 5 | POST | `/mail` | Obsoleto (deprecated, desactivado) | Se mantiene para transición |
| 6 | GET | `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc` | Infraestructura FastAPI | Sin cambios; el esquema documenta seguridad y errores |

### 4.1 `GET /health`

- **Propósito:** liveness. **Auth:** ninguna. **Respuesta:** `200 {"status": "ok"}`.
- **Consumidores:** `HEALTHCHECK` del Dockerfile y `healthcheck` de `deploy/compose/email.yml`.
- **Por qué no usa `/ready`:** el stack local arranca sin proveedor de correo; con `/ready` el contenedor quedaría *unhealthy* y `docker compose up --wait` fallaría.
- **Pruebas:** `test_health_and_ready`, contenedor real.

### 4.2 `GET /ready`

- **Propósito:** readiness para enviar. **Auth:** ninguna (servicio sin puertos publicados).
- **Respuestas:** `200 {"status": "ready", "provider": "resend", "senders_configured": n}`; `503 NOT_READY` sin `RESEND_API_KEY`, remitentes o clientes; `503 STORE_UNAVAILABLE` si Redis no responde (nuevo).
- **No expone** URLs, claves ni nombres de clientes.
- **Pruebas:** `test_ready_is_503_without_provider_or_store`; E2E con Redis pausado y recuperado; contenedor sin proveedor (`503`).

### 4.3 `POST /api/v1/emails/send`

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

### 4.4 `POST /api/v1/webhooks/resend`

- **Propósito:** recibir eventos de entrega de Resend. **Auth:** firma Svix (`svix-id`, `svix-timestamp`, `svix-signature`) con `RESEND_WEBHOOK_SECRET`.
- **Respuestas:** `200 {"success": true, "duplicate": bool}` · `400 WEBHOOK_PAYLOAD_INVALID` · `401 WEBHOOK_SIGNATURE_INVALID` (firma, antigüedad > 5 min o `svix-id` inválido) · `413` · `503 WEBHOOK_NOT_CONFIGURED|STORE_UNAVAILABLE` (Resend reintenta).
- **Efectos:** deduplicación por `svix-id` (Redis 7 días) y log `event_type`/`message_id`. Desde A-10 entrega rebotes y quejas a `operational` ([README](README.md#rebotes-y-quejas)).
- **Consumidores:** Resend (externo). En Compose lo publica el gateway, en el host de la API.
- **Pruebas:** 9 en `test_webhooks.py` + 1 en `test_webhook_redis_cycle6.py`; E2E firmado con deduplicación que sobrevive a un reinicio.

### 4.5 `POST /mail` (deprecated)

- **Propósito:** forma camelCase (`senderKey`, `attachedHtml`, `replyTo`, `idempotencyKey`) del antiguo gateway SMTP, sin credenciales. **Auth:** igual que `/emails/send`.
- **Respuestas:** `404 LEGACY_DISABLED` salvo `ENABLE_LEGACY_MAIL_ENDPOINT=true` (Compose lo fija a `false`); si está activo, idéntico a `/emails/send`.
- **Consumidores:** ninguno en el repositorio; se mantiene para consumidores externos previos. Retiro propuesto (MAIL-22).
- **Pruebas:** desactivado por defecto; forma segura aceptada; campos SMTP rechazados (`422`).

## 5. Integraciones

### 5.1 Mapa

```mermaid
flowchart LR
  subgraph browser[Navegador]
    APP[frontend/app · signup, verificación, recuperación]
  end
  subgraph net[kronflow-network]
    AUTH[auth · EmailGatewayBackend]
    WORKER[operational-worker · StdlibOutboxTransport]
    MAIL[mail :8000]
    REDIS[(Redis DB 1)]
  end
  RESEND[Resend API HTTPS]
  APP -- HTTPS JWT/público --> AUTH
  AUTH -- "POST /api/v1/emails/send · Bearer · X-Request-ID" --> MAIL
  WORKER -- "POST /api/v1/emails/send · Bearer" --> MAIL
  MAIL -- "idempotencia / dedup" --> REDIS
  MAIL -- "POST /emails · Idempotency-Key" --> RESEND
  RESEND -. "webhook Svix (requiere proxy HTTPS)" .-> MAIL
```

El frontend nunca llama a `mail`: los fallos de correo le llegan a través de auth (`503 SIGNUP_MAIL_UNAVAILABLE` en el registro).

### 5.2 Contratos por consumidor

| Consumidor | Código | Payload | Reacción a errores |
| --- | --- | --- | --- |
| `auth` | `backend/auth/apps/shared/email_backend.py` | `sender_key=MAIL_SENDER_KEY`, `to`, `subject`, `text`/`html`, `reply_to` opcional, `idempotency_key=kronflow-<uuid4>`; timeout `EMAIL_TIMEOUT` (10 s); sin redirecciones; ahora con `X-Request-ID`/`X-Correlation-ID` | Cualquier no-2xx o `success != true` → `EmailGatewayError`; el registro responde `503 SIGNUP_MAIL_UNAVAILABLE`; verificación/recuperación devuelven `False` y lo registran |
| `operational-worker` | `backend/operational/app/services/outbox_dispatcher.py` | `sender_key=MAIL_SENDER_KEY`, `to=[destino]`, `subject` sin CR/LF ≤ 240, `text`, `html` opcional, `reply_to=conn.sender_address`, `idempotency_key` estable por trabajo (`outbox:<job>:<sha>` si no cumple el patrón); timeout 15 s | `2xx` completa; `4xx` salvo 408/409/429 o redirección → fallo definitivo; resto (incluido timeout) → reintento con la misma clave |

Contrato verificado con `test_consumer_contracts_are_accepted_by_the_request_model` y en E2E con el código real de ambos consumidores.

### 5.3 Semántica de reintentos de extremo a extremo

| Situación | Antes | Ahora |
| --- | --- | --- |
| Resend caído en un envío del worker | `502`, la clave quedaba bloqueada → reintentos con `409` hasta 24 h | `502`, clave liberada → el siguiente reintento envía; Resend deduplica la misma `Idempotency-Key` |
| Resend rechaza el mensaje (`422`) | `502` → reintento sin fin | `422 PROVIDER_REQUEST_REJECTED` → fallo definitivo del trabajo |
| Clave de Resend inválida (`401`) | `502` | `503 PROVIDER_AUTH_FAILED` → reintento tras corregir la configuración |
| Resend lento / colgado | hasta 60,8 s; auth (10 s) y worker (15 s) abandonaban antes de la respuesta | máximo 8 s → el llamador siempre recibe el resultado |
| Redis caído | `500` sin código | `503 STORE_UNAVAILABLE` (reintentable) y `/ready` en `503` |
| Duplicado en curso | `409` | `409` con `Retry-After: 2`; si el primero termina en ≤ 0,5 s se devuelve su resultado con `duplicate: true` |
| Misma clave, otro contenido | `200` con el resultado anterior | `422 IDEMPOTENCY_KEY_REUSED` |

### 5.4 Secuencia de un envío del worker

```mermaid
sequenceDiagram
  participant W as operational-worker
  participant M as mail
  participant R as Redis DB 1
  participant S as Resend
  W->>M: POST /api/v1/emails/send (Bearer, idempotency_key)
  M->>M: autenticar, autorizar sender_key, límite por cliente
  M->>R: SET NX processing (60 s) + huella del contenido
  alt clave nueva
    M->>S: POST /emails (Idempotency-Key cliente:clave, ≤ 8 s)
    alt aceptado
      M->>R: SET completed (24 h)
      M-->>W: 200 {message_id, duplicate:false}
    else fallo
      M->>R: compare-and-delete de la reserva
      M-->>W: 422 definitivo / 502·503 reintentable
    end
  else clave existente
    M-->>W: 200 duplicate:true · 409 en curso · 422 reutilizada
  end
```

### 5.5 Infraestructura y configuración

| Elemento | Valor |
| --- | --- |
| Servicio Compose | `mail` (`deploy/compose/email.yml`), sin puertos publicados, healthcheck `/health` |
| Alias de red | `kronflow-mail`; heredados hasta 2027-01-31: `mail-service`, `kronflow-mail-service`, `flowkron-mail-service` (verificados con `getent hosts`) |
| URL de los consumidores | `MAIL_GATEWAY_URL` por defecto `http://mail:8000` (`.env.example`, `deploy/compose/backend.yml`); `deploy/.env.example` usa `http://kronflow-mail:8000` |
| Redis | `redis://redis:6379/1`; claves `email-gateway:*` conservadas para no perder estado al actualizar |
| Entorno | `MAIL_APP_ENV` (nuevo, por defecto `development`) → `APP_ENV` del contenedor |
| CI | `.github/workflows/validate.yml`: matriz `backend/mail` con `requirements-dev.txt`, ruff, pytest y pip-audit |

### 5.6 Resiliencia aplicada

- Reintentos con *backoff* exponencial y *jitter* solo para `429/5xx`/red, respetando `Retry-After` si cabe en el presupuesto.
- Presupuesto total por envío y timeout por intento; pool de conexiones httpx compartido.
- Sin *circuit breaker*: con un único proveedor, el presupuesto de 8 s y el reintento durable del outbox ya acotan el impacto; añadirlo no aportaría un camino alternativo.
- Sin llamadas circulares: `mail` no llama a ningún servicio interno.

## 6. Pruebas

Entorno: Windows 11, Python 3.13 local (CI usa 3.12), Docker 29.9.3, Redis 7, PostgreSQL 18 local para operational. Ningún correo real enviado: Resend se sustituye por dobles en memoria (unitarias) o por un servidor HTTPS local (`scripts/e2e/stub_resend.py`). Todas las credenciales usadas son sintéticas.

### 6.1 Estado inicial (commit `283ff85`)

| Comando | Resultado |
| --- | --- |
| `python -m pytest -q` (en `backend/mail-service`) | 11 passed |
| `ruff check --select E9,F63,F7,F82 .` | sin errores |
| `ruff check .` | 16 avisos |

### 6.2 Resultados finales

| Ámbito | Comando | Resultado |
| --- | --- | --- |
| mail · unitarias/integración | `python -m pytest -q` (en `backend/mail`) | **69 passed** (api 27, config 14, provider 12, webhooks 9+1, idempotency 6) |
| mail · lint CI | `ruff check --select E9,F63,F7,F82 .` | sin errores |
| mail · lint completo | `ruff check .` | sin errores |
| mail · dependencias | `pip-audit -r requirements-dev.txt` (contenedor `python:3.12-slim`) | No known vulnerabilities found |
| mail · secretos | `gitleaks dir` sobre `backend/mail`, `backend/auth/apps/shared`, `deploy/compose` | no leaks found |
| auth (consumidor) | `ruff --select E9,F63,F7,F82` · `manage.py check` · `manage.py test` con `DJANGO_DEBUG=True` | sin errores · sin issues · **104 OK** (1 prueba nueva) |
| operational (consumidor) | `ruff --select E9,F63,F7,F82` · `python -m unittest discover -s tests -p test_outbox_worker_and_unsubscribe.py` (PG 18) · OpenAPI | sin errores · **7 OK** · OK |
| Compose | `docker compose --env-file .env.example config --quiet`; demo; `deploy/` | OK ×3 |
| Contenedor | `docker compose -p kronflow-mail-check up --build --wait -d mail` | `mail` y `redis` *healthy*; `/health 200`; `/ready 503 NOT_READY` (sin proveedor, esperado); usuario `app`; PID 1 `uvicorn … --timeout-graceful-shutdown 20`; los 5 nombres de host resuelven; `docker compose stop` en 1,07 s con «shutdown complete» |
| E2E real | `python backend/mail/scripts/e2e/run_e2e.py . <dir>` | **23/23** (detalle abajo) |

#### 6.2.1 E2E (uvicorn real + Redis real en Docker + Resend HTTPS simulado, `APP_ENV=production`)

Clientes reales: `EmailGatewayBackend` de auth vía `manage.py shell` y `StdlibOutboxTransport` de operational.

| # | Verificación | Resultado |
| --- | --- | --- |
| 1 | `/ready` con Redis y configuración | PASS |
| 2–4 | auth entrega (`SENT 1`), rechazo `422` llega como `EmailGatewayError`, Resend recibe una sola llamada con clave `auth:kronflow-<uuid>` | PASS |
| 5–7 | operational: `200`, reintento devuelve el mismo `message_id` con `duplicate: true`, Resend llamado una vez con `reply_to` del tenant | PASS |
| 8 | Misma clave con otro texto → `422 IDEMPOTENCY_KEY_REUSED` (definitivo para el worker) | PASS |
| 9 | `503` transitorio de Resend reintentado dentro del gateway → `200` | PASS |
| 10 | `422` de Resend → `422` → definitivo para el worker | PASS |
| 11–13 | Registros en Redis DB 1; clave del envío rechazado liberada; TTL del resultado 86 399 s | PASS |
| 14–16 | Webhook firmado aceptado; tras reiniciar `mail`, deduplicación e idempotencia persisten | PASS |
| 17 | `X-Request-ID` reflejado | PASS |
| 18–21 | Redis pausado: `/ready 503`, envío `503 STORE_UNAVAILABLE`, sin llamada a Resend; recuperación al reanudar | PASS |
| 22–23 | Log sin direcciones de destinatarios ni claves | PASS |

Primera ejecución: 22/23. El fallo era del arnés (comparaba la cabecera con mayúsculas); corregido y repetido. Una ejecución desde la raíz falló al importar operational (su configuración buscaba un `.env` en el directorio actual); el arnés ahora trabaja desde el directorio temporal.

### 6.3 Rendimiento (antes/después medido)

| Medición | Antes | Después |
| --- | --- | --- |
| `POST /emails/send` in-process, 2000 envíos, 4 rondas alternadas (p50 / p95 / p99) | 0,95–1,01 / 2,54–2,58 / 2,90–3,17 ms | 1,02–1,06 / 2,67–2,71 / 3,16–3,39 ms |
| Bloqueo con Resend aceptando TCP sin responder | **60,8 s** | **8,0 s** |

El coste in-process sube unos 0,05 ms en p50 (huella SHA-256 y middleware de tamaño), despreciable frente a la latencia de red hacia Resend. Script: `bench.py`/`hang.py` usados desde el directorio temporal (no versionados); el escenario de bloqueo se reproduce con un socket que acepta y no responde.

### 6.4 Reproducción de defectos con el código anterior

Ejecutado contra un `git archive` de `283ff85`: `502 → 409` en reintento (MAIL-01), `reply_to` descartado y `422 INVALID_CONFIGURATION` (MAIL-02), `422 'sender_key desconocido.'` (MAIL-05), misma clave con otro asunto → `200` con el `message_id` anterior (MAIL-12), Bearer no ASCII → `500` (MAIL-07), eco del destinatario en el `422` (MAIL-09), webhook sin secreto → `401` (MAIL-10), y con uvicorn `--forwarded-allow-ips='*'` y límite 1: `10.0.0.1 → 429`, `10.0.0.2 → 502` (MAIL-06).

### 6.5 No ejecutado / pendiente

- **Stack completo** (`docker compose up --build --wait` de los 10 servicios) y `deploy/bootstrap/smoke.py`: no se ejecutaron. El smoke usa el backend de consola de auth y no pasa por `mail`; el cambio de Compose que afecta a otros servicios es solo el valor por defecto de `MAIL_GATEWAY_URL`, validado con `config` y con los alias resueltos en el contenedor.
- **Navegador:** el frontend no consume `mail` y no se modificó. El registro con correo vía gateway necesitaría un proveedor alcanzable desde el contenedor; queda cubierto por E2E del backend de auth, no por un flujo de navegador.
- **Resend real:** no se llamó a la API real (sin credenciales y sin envíos reales por política). El doble reproduce el contrato que ya implementaba el proveedor (`POST /emails`, `Idempotency-Key`, firma Svix); un cambio de contrato de Resend no se detectaría con estas pruebas.
- **Suite completa de operational:** solo la suite del worker de outbox (su único cambio es un docstring).

## 7. Mejoras y propuestas

### 7.1 Mejoras aplicadas

| Área | Mejora | Beneficio | Archivos |
| --- | --- | --- | --- |
| Integridad | Idempotencia en dos fases (bloqueo 60 s → resultado 24 h), liberación compare-and-delete al fallar, huella del contenido, lectura de registros previos | Reintentos que funcionan; sin envíos duplicados ni respuestas de otro mensaje; actualización sin perder estado | `app/idempotency.py`, `app/service.py` |
| Integración | `reply_to` del remitente como valor por defecto, `lock_reply_to` opcional | Las respuestas a campañas y conversaciones llegan al tenant | `app/service.py`, `app/config.py` |
| Disponibilidad | Presupuesto total de 8 s, timeout por intento 5 s, `Retry-After` dentro del presupuesto, pool httpx | Peor caso 60,8 → 8,0 s, por debajo de los timeouts de auth y del worker | `app/resend_provider.py` |
| Contrato | Errores de dominio con un único mapeo HTTP alineado con la política de reintentos del worker; `duplicate` en la respuesta; OpenAPI con todos los códigos | Los consumidores distinguen definitivo/reintentable; sin cambios incompatibles | `app/errors.py`, `app/main.py`, `app/models.py` |
| Configuración | Validación cruzada al arrancar con mensajes que nombran la variable y nunca el valor; `production` exige Redis | Fallos de despliegue visibles al arrancar | `app/config.py` |
| Seguridad | Límite por cliente (sin IP falsificable), comparación de credenciales en bytes, IDs de traza validados, `422` sin eco, límite de cuerpo 1 MiB, subject sin control, webhook robusto, imagen sin confianza en proxies | Cierra MAIL-06…11 | `app/security.py`, `app/rate_limit.py`, `app/main.py`, `app/models.py`, `app/webhooks.py`, `Dockerfile` |
| Observabilidad | Logs de auditoría de envíos y webhooks sin PII; `X-Correlation-ID`; auth propaga sus IDs; `/ready` comprueba Redis | Diagnóstico de punta a punta | `app/main.py`, `backend/auth/apps/shared/email_backend.py` |
| Operación | `exec uvicorn` (PID 1), apagado ordenado, healthcheck explícito en Compose, `requirements-dev.txt` | Imagen más pequeña sin herramientas de prueba; paradas limpias | `Dockerfile`, `deploy/compose/email.yml`, `requirements*.txt`, CI |
| Mantenibilidad | Fusión de `senders.py`, eliminación de código muerto, modelos compartidos, `LegacyMailRequest.to_send_request` | ruff limpio | `app/*` |
| Pruebas | 11 → 69 pruebas; arnés E2E reproducible con Redis real y Resend simulado por HTTPS | Evidencia más allá de mocks | `tests/*`, `scripts/e2e/*` |
| Nombres | `backend/mail`, servicio `mail`, título OpenAPI «KronFlow Mail», loggers `kronflow.mail.*` | Consistencia con el resto del monorepo | ver [FINAL_REPORT](#1-resumen-ejecutivo) |

### 7.2 Métricas

Ver [TEST_REPORT.md §3](#63-rendimiento-antesdespués-medido). No se declaran mejoras de latencia in-process: el p50 sube ~0,05 ms. La mejora medible es el peor caso ante un proveedor lento (−87 %).

### 7.3 Propuestas (Presentar)

#### MAIL-20 — Rebotes y quejas hacia supresiones

**Resuelto el 2026-12-23** con [A-10](../../ARCHITECTURE.md#a-10--rebotes-y-quejas-de-correo). La propuesta original:

Hoy el webhook verifica y registra `email.bounced`/`email.complained`, pero `operational` no se entera y puede seguir enviando campañas a direcciones que rebotan (riesgo de reputación del dominio).

Propuesta: al aceptar un evento de rebote permanente o queja, `mail` lo reenvía a una ruta interna nueva de operational (`POST /internal/email-events`, `X-Internal-Token`) con `message_id` y tipo; operational resuelve el tenant buscando `provider_message_id` en `campaign_recipients`/`messages` y registra la supresión con su flujo existente de `contact_suppressions`. Requiere decidir: qué eventos suprimen (rebote duro, queja), si `mail` debe persistir el evento cuando operational no responde (cola en Redis) y cómo exponerlo en el CRM. No se implementó porque cambia el modelo de datos de operational y una política de negocio.

#### MAIL-21 — Límite de tasa compartido

El límite vive en memoria por réplica. Con una sola réplica (Compose actual) es suficiente; si se escala horizontalmente, mover la ventana a Redis (`INCR` + `EXPIRE` por cliente/remitente).

#### MAIL-22 — Retiro de compatibilidad

Tras 2027-01-31: quitar `/mail`, `LegacyMailRequest`, `ENABLE_LEGACY_MAIL_ENDPOINT` y los alias `mail-service`, `kronflow-mail-service`, `flowkron-mail-service`, previa verificación de que ningún `.env` privado ni consumidor externo los usa.

#### Otras oportunidades

- Métricas (`/metrics` Prometheus: envíos por código, latencia de Resend) cuando el monorepo adopte un stack de métricas común.
- Exponer el webhook en el despliegue de referencia mediante el proxy HTTPS del frontend, una vez exista MAIL-20 que le dé utilidad.
