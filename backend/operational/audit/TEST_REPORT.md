# TEST_REPORT — `backend/operational`

Fecha: 2026-12-10. Todos los resultados provienen de ejecuciones reales en esta máquina (Windows 11, Python 3.13 local, PostgreSQL 18 desechable por clase de prueba, Docker Desktop). Ningún envío real de correo, WhatsApp ni webhooks: el stack usa `.env.example` y datos sintéticos.

## Comandos

| Ámbito | Comando |
| --- | --- |
| Lint (paridad CI) | `python -m ruff check --select E9,F63,F7,F82 .` |
| Suite operational | `KRONFLOW_TEST_POSTGRES_BIN="C:/Program Files/PostgreSQL/18/bin" python -m unittest discover -s tests` |
| OpenAPI | `python -c "from app.main import app; assert app.openapi()['paths']"` |
| Cobertura de rutas | la misma suite con `APIRoute.handle` instrumentado (script de auditoría fuera del repositorio) |
| `auth` | `JWT_PRIVATE_KEY_PATH=keys/jwt_private.pem JWT_PUBLIC_KEY_PATH=keys/jwt_public.pem python manage.py test` (igual que `validate.yml`) |
| `agent-core` | `python -m pytest -q` |
| `baileys-services` | `npm test` |
| `frontend/app` | `npm run lint && npm test && npm run build` |
| Compose | `docker compose --env-file .env.example config --quiet` (raíz, demo y standalone de `operational` y `agent-core`) |
| Imagen | `docker build -t kronflow-operational:audit backend/operational` |
| Stack | `AUTH_PORT=18000 docker compose -p kronflow-smoke-d --env-file .env.example up --build --wait` + `python deploy/bootstrap/smoke.py kronflow-smoke-d --standard` |
| Dependencias | `pip-audit -r requirements.txt` (contenedor `python:3.12-slim` desechable) |
| Secretos | `gitleaks dir --redact=100` sobre `backend/operational`, `deploy` y `frontend/app/src/app/domains/leads` |

## Resultados

| Verificación | Resultado |
| --- | --- |
| Línea base operational (antes de cambios de código, solo renombrado) | **175 pruebas, OK, 1 omitida** (406 s) |
| Suite final operational (instrumentada) | **193 pruebas: 191 OK, 2 fallos, 1 omitida** (985 s) — ver "Errores detectados" |
| Re-ejecución de los módulos fallidos tras la corrección | `test_audit_event_feed` 1/1 OK · `test_turn_jobs` 13/13 OK · `test_operational_audit_hardening` 18/18 OK |
| Pruebas nuevas | `tests/test_operational_audit_hardening.py`: 18 (17 sin BD + 1 con PostgreSQL) · `workflow-error.spec.ts`: 3 |
| Lint operational | OK (`E9,F63,F7,F82`); `F401` limpio en los archivos tocados |
| OpenAPI | OK, 205 paths |
| `auth` | 101/101 OK |
| `agent-core` | 65 passed (ruff OK) |
| `baileys-services` | 33/33 |
| `frontend/app` | lint OK · 41/41 (38 previas + 3 nuevas) · build OK |
| Compose | raíz, demo, standalone `operational` y standalone `agent-core`: OK |
| Imagen | build OK; `id` → `uid=10001(kronflow)`; `import app.main, app.worker` OK |
| Stack desechable | 10/10 servicios sanos (`operational`, worker sin healthcheck por diseño); `smoke.py --standard` OK |
| E2E propio contra el stack | **15/15** (ver abajo) |
| Navegador | Studio de workflows: el banner muestra "Workflow graph must contain exactly one trigger node (found 0)"; red `POST …/publish → 422`; sin errores de consola de la aplicación |
| `pip-audit` | sin vulnerabilidades conocidas |
| gitleaks | 7 hallazgos = las 7 fixtures ya listadas en `.gitleaksignore`; los dos archivos se movieron como renombrado puro (`R100`), sin líneas nuevas en la historia |
| Contratos de consumidores | CRM: 90 llamadas → 78 operaciones, 0 sin match · `agent-core`: 18 rutas, 0 sin match · `auth`: 7 rutas, 0 sin match · `baileys`: rutas de ingesta presentes |

### E2E contra `kronflow-smoke-d`

| Comprobación | Resultado |
| --- | --- |
| Crear contacto sintético | PASS |
| Subir adjunto como usuario sin privilegios | PASS (201) |
| Descargar devuelve los mismos bytes | PASS |
| El worker ve los archivos del API (volumen compartido) | PASS |
| El API corre como uid 10001 | PASS |
| Publicar workflow inválido → 422 con `detail` legible y `errors[]` | PASS |
| JSON inválido → 400 en Shopify, Mercado Pago y Twilio | PASS ×3 |
| Cuerpo público > 1 MiB → 413 | PASS |
| Preflight del webchat desde `https://shop.example` → 204 sin credenciales | PASS |
| `/api/v1/leads` mantiene la allowlist CORS | PASS |
| `X-Request-ID` de 300 caracteres reemplazado | PASS |
| `operational`, `kronflow-operational` y los 3 alias heredados resuelven desde `agent-core` | PASS |
| `?api_key=` del WebSocket redactado en los logs del contenedor | PASS |

### Cobertura HTTP por ruta

La suite final ejercitó **48 de 240 operaciones** por HTTP/WebSocket, con códigos 101, 200, 201, 202, 400, 401, 403, 404, 409, 422 y 429. La mayoría de los módulos prueba la lógica llamando a los servicios directamente, por lo que esta cifra no mide la cobertura funcional total; [ENDPOINTS.md](ENDPOINTS.md) indica por fila qué rutas tienen prueba HTTP.

## Revocación JWT entre servicios (posterior al primer push)

CI falló en `compose-startup (demo, compose.demo.yaml)` sobre el commit de `auth`: tras suspender y reactivar el workspace, `operational` rechazaba con 401 un token que el smoke esperaba válido. La investigación en la pila local mostró que el fallo de fondo era el contrario: los servicios no veían la revocación (`operational` leía otra base Redis y `agent-core` no tenía cliente Redis). Corregido (OPS-P0-02) y verificado:

| Verificación | Resultado |
| --- | --- |
| `compose.demo.yaml` sin `.env` (igual que CI) + `smoke.py` | OK: token previo a la suspensión → 401 en `auth`, `operational` y `agent-core`; login durante la suspensión sin workspace → 401 en servicios; reactivación y nuevo login → 2xx |
| `compose.yaml` sin `.env` + `smoke.py --standard` | OK |
| `operational`: módulos con revocación/Redis (5) | 34 pruebas OK (incluye la nueva `RevocationRedisTests`) |
| `agent-core` | 66 passed (incluye la prueba que exige el paquete `redis`) |

## Errores detectados durante el trabajo y su corrección

| Error | Causa | Corrección |
| --- | --- | --- |
| `test_audit_event_feed` falló en la suite final | Regresión introducida por la validación de `X-Correlation-ID`: un valor inválido se reemplazaba por el `request_id` (UUID) y los eventos de auditoría quedaban correlacionados con él, en vez de usar su propio `event_id` | La correlación de auditoría vuelve a derivarse del valor recibido; la cabecera de respuesta sigue siendo segura. Módulo re-ejecutado: OK |
| `test_turn_jobs.test_prepared_turn_survives_termination_of_the_worker_process` falló | Timeout de 15 s esperando a un proceso hijo mientras corrían en paralelo el build de Docker, el navegador y otras suites; no toca código modificado | Re-ejecución aislada: 13/13 OK. Se registra como prueba sensible a la carga |
| `WebchatCorsTests` detectó `Access-Control-Allow-Credentials: true` junto al origen reflejado | El `CORSMiddleware` global añade esa cabecera a todas las respuestas | `PublicWebchatCorsMiddleware` la elimina en las rutas del webchat |
| `git mv` del directorio falló con "Permission denied" | Procesos de VS Code (servidor de lenguaje Python) del usuario mantenían abiertos `app/` y `tests/` | Se movió cada archivo versionado con `git mv` individual; no se detuvieron procesos del usuario |
| `.env.example` dejaba `ATTACHMENT_STORAGE_DIR=` vacío | Copiado a `.env.local`, anulaba la ruta de la imagen y la subida fallaría como no-root | Línea comentada; Compose standalone con volumen propio |
| `auth` mostró 20 errores en una ejecución | La ejecución local se lanzó sin `JWT_PRIVATE_KEY_PATH`/`JWT_PUBLIC_KEY_PATH` (no existe `.env` en `backend/auth`; CI los exporta) | Re-ejecución con las mismas variables que CI: 101/101 |
| El primer E2E falló en `signup/complete` y luego recibió 429 | Error del script (tomaba el último token del log) y throttling de registro de `auth` (comportamiento correcto) | El script espera un token nuevo y reutiliza la cuenta sintética ya creada |

## Validaciones pendientes

- Suite operational completa después de la corrección de correlación (solo se re-ejecutaron los módulos afectados y la suite de auditoría).
- Pruebas de carga y latencia (P50/P95/P99): no se ejecutaron; no se reportan mejoras medidas.
- Webchat embebido en una página real servida desde otro origen (solo se verificó el preflight y las cabeceras).
- gitleaks en modo `git` sobre la historia tras el commit (se ejecuta en CI).
- Integración con sandboxes reales de Mercado Pago y Twilio (OPS-P3-01/P3-02).
