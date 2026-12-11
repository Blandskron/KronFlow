# TEST_REPORT — `backend/mail`

Entorno: Windows 11, Python 3.13 local (CI usa 3.12), Docker 29.9.3, Redis 7, PostgreSQL 18 local para operational. Ningún correo real enviado: Resend se sustituye por dobles en memoria (unitarias) o por un servidor HTTPS local (`scripts/e2e/stub_resend.py`). Todas las credenciales usadas son sintéticas.

## 1. Estado inicial (commit `283ff85`)

| Comando | Resultado |
| --- | --- |
| `python -m pytest -q` (en `backend/mail-service`) | 11 passed |
| `ruff check --select E9,F63,F7,F82 .` | sin errores |
| `ruff check .` | 16 avisos |

## 2. Resultados finales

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

### 2.1 E2E (uvicorn real + Redis real en Docker + Resend HTTPS simulado, `APP_ENV=production`)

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

## 3. Rendimiento (antes/después medido)

| Medición | Antes | Después |
| --- | --- | --- |
| `POST /emails/send` in-process, 2000 envíos, 4 rondas alternadas (p50 / p95 / p99) | 0,95–1,01 / 2,54–2,58 / 2,90–3,17 ms | 1,02–1,06 / 2,67–2,71 / 3,16–3,39 ms |
| Bloqueo con Resend aceptando TCP sin responder | **60,8 s** | **8,0 s** |

El coste in-process sube unos 0,05 ms en p50 (huella SHA-256 y middleware de tamaño), despreciable frente a la latencia de red hacia Resend. Script: `bench.py`/`hang.py` usados desde el directorio temporal (no versionados); el escenario de bloqueo se reproduce con un socket que acepta y no responde.

## 4. Reproducción de defectos con el código anterior

Ejecutado contra un `git archive` de `283ff85`: `502 → 409` en reintento (MAIL-01), `reply_to` descartado y `422 INVALID_CONFIGURATION` (MAIL-02), `422 'sender_key desconocido.'` (MAIL-05), misma clave con otro asunto → `200` con el `message_id` anterior (MAIL-12), Bearer no ASCII → `500` (MAIL-07), eco del destinatario en el `422` (MAIL-09), webhook sin secreto → `401` (MAIL-10), y con uvicorn `--forwarded-allow-ips='*'` y límite 1: `10.0.0.1 → 429`, `10.0.0.2 → 502` (MAIL-06).

## 5. No ejecutado / pendiente

- **Stack completo** (`docker compose up --build --wait` de los 10 servicios) y `deploy/bootstrap/smoke.py`: no se ejecutaron. El smoke usa el backend de consola de auth y no pasa por `mail`; el cambio de Compose que afecta a otros servicios es solo el valor por defecto de `MAIL_GATEWAY_URL`, validado con `config` y con los alias resueltos en el contenedor.
- **Navegador:** el frontend no consume `mail` y no se modificó. El registro con correo vía gateway necesitaría un proveedor alcanzable desde el contenedor; queda cubierto por E2E del backend de auth, no por un flujo de navegador.
- **Resend real:** no se llamó a la API real (sin credenciales y sin envíos reales por política). El doble reproduce el contrato que ya implementaba el proveedor (`POST /emails`, `Idempotency-Key`, firma Svix); un cambio de contrato de Resend no se detectaría con estas pruebas.
- **Suite completa de operational:** solo la suite del worker de outbox (su único cambio es un docstring).
