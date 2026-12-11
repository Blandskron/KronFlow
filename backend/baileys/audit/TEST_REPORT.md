# TEST_REPORT — `backend/baileys`

Entorno: Windows 11, Node 24.15.0, Python 3.13, PostgreSQL 18 local (solo binarios, base desechable), 2026-12-11. Todos los resultados son de ejecuciones reales en esta máquina. No se envió ningún mensaje a WhatsApp ni a usuarios reales: los sockets de WhatsApp, Operational y agent-core se sustituyen por servidores HTTP locales o dobles en memoria, y el smoke usa un Operational inalcanzable.

## 1. Estado inicial (antes de cambios)

| Comando | Resultado |
| --- | --- |
| `cd backend/baileys-services && npm ci && npm test` | **33/33 pass** |
| `npm audit --omit=dev` | 0 vulnerabilidades |
| `cd backend/auth && python manage.py test` (worktree limpio en `HEAD`) | 101 pruebas, **20 errores**: todos `jwt.exceptions.InvalidKeyError: Could not parse the provided public key` en el login (clave JWT del entorno local; ajeno a este trabajo) |

## 2. Estado final

| Área | Comando | Resultado |
| --- | --- | --- |
| `backend/baileys` | `npm test` (`tsc` + `node --test test/*.test.mjs`) | **42/42 pass** (33 previas + 9 nuevas) |
| `backend/baileys` | `npx tsc --noEmit` | sin errores |
| `backend/baileys` | `npm audit --omit=dev --audit-level=high` | 0 vulnerabilidades |
| `backend/auth` | `python -m ruff check --select E9,F63,F7,F82 .` | All checks passed |
| `backend/auth` | `python manage.py check` | 0 issues |
| `backend/auth` | `python manage.py test apps.tenants.tests.WhatsAppDiagnosticsTests` | **6/6 OK** (4 previas + 2 nuevas) |
| `backend/auth` | `python manage.py test` | 103 pruebas, 20 errores: los mismos 20 `InvalidKeyError` del estado inicial; 0 fallos nuevos |
| `backend/operational` | `KRONFLOW_TEST_POSTGRES_BIN=… python -m unittest discover -s tests -p test_outbox_worker_and_unsubscribe.py` | **7/7 OK** (incluye despacho de respuesta humana y consentimiento retirado) |
| `backend/operational` | `… -p test_turn_recovery.py` | **19/19 OK** |
| `frontend/app` | `npm run lint` | sin hallazgos |
| `frontend/app` | `npm test` | **13 archivos, 44/44 pass** (incluye el nuevo `whatsapp-page.component.spec.ts`, 3) |
| `frontend/app` | `npm run build` | build de producción OK |
| `deploy/` | `docker compose --env-file .env.example config --quiet` | OK |
| `deploy/` | `docker compose -f compose.demo.yaml --env-file .env.example config --quiet` | OK |

`operational` no tiene cambios de código; se ejecutaron sus pruebas de contrato con el conector como regresión de integración. `agent-core` y `mail-service` no se modificaron ni se ejecutaron.

## 3. Pruebas nuevas

`backend/baileys/test/hardening.test.mjs`:

| Prueba | Casos cubiertos |
| --- | --- |
| a retried human reply with the same idempotency key is sent once | reintento concurrente durante el ACK, reintento tardío, aislamiento por tenant, conflicto de payload (`409 idempotency_key_reused`, nada enviado), compatibilidad sin clave |
| an idempotent reply may be retried only when the first attempt definitely did not send | `409 session_not_connected` libera la clave; `502` incierto no reenvía |
| human reply payloads are validated before any session is touched | 9 payloads inválidos → `422`, JSON malformado → `422`, 70 KB → `413`; el resolver nunca se llama |
| read-only calls never allocate a tenant session | `GET` y `/messages` sin sesión no crean estado; `POST` sí |
| routing ignores query strings, answers 405 with Allow and propagates a safe request id | `/health?probe=1`, `X-Request-ID` reflejado/reemplazado, 401 antes de 405, `Allow`, IDs inválidos → 404 |
| close keeps linked credentials for the next process while stop unlinks them | apagado espera la escritura de credenciales y conserva el directorio |
| pipeline failures carry the downstream status and every hop sends a request id | `PipelineHttpError.status = 503`, `X-Request-ID` UUID hacia Operational |
| the idempotency cache is bounded and expires entries | capacidad, expulsión del más antiguo, TTL |
| the WhatsApp Web revision is cached and falls back without blocking pairing | consulta compartida, caché, conserva la última conocida ante fallo, `undefined` (valor incluido) sin red |

`backend/auth/apps/tenants/tests.py`: `test_connector_workspace_inactive_is_reported_as_not_ready`, `test_other_connector_conflicts_remain_a_generic_unavailable_error` (sin filtrar el cuerpo del conector).

`frontend/app/.../whatsapp-page.component.spec.ts`: estado conservado y mensaje "se está preparando" tras un `POST` fallido con sondeo activo; sondeo detenido con `WHATSAPP_DISABLED`; mensaje genérico y recuperación con `WHATSAPP_UNAVAILABLE`.

## 4. Smoke del proceso real

`node dist/index.js` con token sintético, directorio de sesiones temporal, `PORT=3917` y `OPERATIONAL_SERVICE_URL=http://127.0.0.1:9` (inalcanzable), con `curl`:

| Solicitud | Resultado observado |
| --- | --- |
| `GET /health?x=1` | `200`, `X-Request-ID` generado, `{"status":"ok","service":"kronflow-baileys"}` |
| `GET …/tenants/4/session` sin bearer | `401` |
| `GET …/tenants/4/session` | `200 {"status":"disconnected"}` |
| `PUT …/tenants/4/session` | `405`, `Allow: GET, POST, DELETE` |
| `POST …/tenants/4/messages` sin sesión | `409 {"error":"session_not_connected","sent":false,"retryable":true}` |
| `POST …/messages` con `phone:"12"` | `422 invalid_message_payload` |
| `POST …/tenants/4/session` (Operational caído) | `503 whatsapp_session_unavailable`; diagnóstico posterior con transiciones `connecting → disconnected` |
| Directorio de sesiones tras arrancar | vacío (la sesión de laboratorio ya no escribe en la raíz) |
| Logs | JSON con `service`, `request_id`, `err_type`; sin teléfonos ni tokens |

## 5. Stack Compose y navegador (Docker 29.9.3)

Proyecto aislado `kronflow-smoke` (como CI) con `compose.demo.yaml` y `.env.example`; el stack privado `kronflow-stack` no se tocó. Al terminar: `docker compose … -p kronflow-smoke down` (sin `-v`).

| Validación | Resultado |
| --- | --- |
| `up --build --wait` | 11 servicios sanos, incluido `kronflow-smoke-baileys-1` con la imagen nueva y su healthcheck |
| `python deploy/bootstrap/smoke.py kronflow-smoke` | OK (dos veces, antes y después del arreglo P0-01): login, datos, `GET /tenants/{id}/whatsapp/` vía `auth → baileys`, suspensión/reactivación (que llama `DELETE` al conector) |
| Alias de red desde el worker | `baileys`, `kronflow-baileys`, `baileys-services`, `kronflow-baileys-services`, `flowkron-baileys-services` → `200` |
| Contrato desde el worker | `GET session` con `X-Request-ID` reflejado; `/messages` sin sesión → `409 sent:false retryable:true`; teléfono `12` → `422`; `PUT` → `405` |
| `docker compose stop baileys` | `node` es PID 1, log "Shutting down WhatsApp connector" con `SIGTERM`, salida `0` en ~1 s; vuelve a `healthy` |
| Navegador: login demo → `/app/whatsapp` | estado real "Sin conectar"; sondeo cada 2,5 s (`GET … 200`) |
| Navegador: "Generar código QR" (antes del arreglo) | "La conexión con WhatsApp se interrumpió"; log `provider_status: 405` → **hallazgo BLY-P0-01** |
| Navegador: "Generar código QR" (después) | "Esperando el escaneo", QR visible y hora de vencimiento; log `wa_version 2.3000.1058553056`. Nadie escaneó: ninguna cuenta se vinculó |
| Navegador: "Cancelar conexión" → "Confirmar desconexión" | `DELETE … 200`, "La cuenta se desconectó desde KronFlow."; `/app/sessions` vacío en el contenedor |
| Navegador: conector detenido | "Estado no disponible / No pudimos consultar el conector…", el sondeo continúa; al reiniciar vuelve solo a "Sin conectar" |
| Navegador: vista móvil 375×812 | layout correcto, botón principal visible |
| Consola | sin errores salvo un `503` de una carga durante la reconstrucción del contenedor |

## 6. Validaciones pendientes

| Validación | Estado | Causa | Para resolverlo |
| --- | --- | --- | --- |
| Smoke del modo estándar (`compose.yaml --standard`) | **No ejecutado localmente** | Solo se ejecutó el modo demo; CI ejecuta ambos | job `compose-startup` de CI |
| `gitleaks` | **No ejecutado** | — | `docker run … zricethezav/gitleaks:v8.30.1` (AGENTS.md §5) o CI |
| Escaneo del QR con una cuenta real (mensajes entrantes/salientes) | **Fuera de alcance** | Requiere una cuenta autorizada (FK-14 en `RELEASE_READINESS.md`); el QR real ya se genera | Homologación con cuenta de pruebas |
| `auth`: 20 pruebas de login | **Preexistente** | `InvalidKeyError` con la clave JWT pública del entorno local; idéntico en `HEAD` | Regenerar las claves locales de desarrollo |
| Rendimiento (P50/P95) | **No medido** | Sin cambios de rendimiento que medir: las rutas son proxies de un socket y la caché añade un `Map` acotado | — |
