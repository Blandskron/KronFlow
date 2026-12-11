# Auditoría — `backend/operational` (CRM & Operaciones)

> Informe consolidado de la auditoría de diciembre de 2026 (antes repartido en `audit/`). Refleja el estado en el momento de la auditoría. Los nombres `auth-service`, `operational-service`, `agent-core`, `mail-service` y `baileys-services` son los anteriores a los renombrados: hoy los servicios son `auth`, `operational`, `agent`, `mail` y `baileys` (los nombres previos siguen resolviendo como alias hasta 2027-01-31).

[Resumen ejecutivo](#1-resumen-ejecutivo) · [Hallazgos](#2-hallazgos) · [Plan de corrección y estado](#3-plan-de-corrección-y-estado) · [Endpoints](#4-endpoints) · [Integraciones](#5-integraciones) · [Pruebas](#6-pruebas) · [Mejoras y propuestas](#7-mejoras-y-propuestas)

## 1. Resumen ejecutivo

Informe consolidado de la auditoría del microservicio operacional de KronFlow (2026-12-10). Detalle en [AUDIT.md](#2-hallazgos), [ENDPOINTS.md](#4-endpoints), [INTEGRATIONS.md](#5-integraciones), [ROADMAP.md](#3-plan-de-corrección-y-estado), [TEST_REPORT.md](#6-pruebas) e [IMPROVEMENTS.md](#7-mejoras-y-propuestas).

### Estado inicial

Servicio maduro y bien aislado (schema por tenant, RBAC en todas las rutas JWT, webhooks con HMAC, outbox durable, 175 pruebas en verde), con problemas concretos: adjuntos privados guardados dentro del contenedor (perdidos al recrear y fuera del alcance de los barridos de retención del worker), `500` ante JSON inválido en webhooks, rutas anónimas sin límite de cuerpo, formularios públicos sin rate limit, errores estructurados devueltos como *repr* de Python, webchat no embebible por CORS, credencial del WebSocket en logs, imagen como root y README desactualizado.

### Estado final

| Indicador | Valor |
| --- | --- |
| Endpoints identificados | 240 (239 HTTP + 1 WebSocket) |
| Endpoints analizados | 240 |
| Endpoints ejercitados por pruebas HTTP/WS | 48 (el resto, con pruebas de servicio o sin prueba; ver ENDPOINTS.md) |
| Endpoints corregidos | 16 específicos + 3 cambios transversales a todas las rutas (500 controlado, cabeceras de error, IDs de correlación) |
| Vulnerabilidades / riesgos corregidos | OPS-P0-01, OPS-P0-02 (revocación JWT entre servicios), OPS-P1-02, P1-05, P1-07, P1-08, P2-03, P2-05 (y CORS del webchat sin credenciales) |
| Microservicios relacionados | `auth`, `agent-core`, `baileys-services`, `mail-service`, `frontend/app` |
| Microservicios modificados | `agent-core` (URL por defecto, fixture), `auth` (docstrings, cadena de prueba), `baileys-services` (URL por defecto), Compose |
| Componentes del frontend modificados | `workflows-page.component.ts`, nuevo `domains/leads/domain/workflow-error.ts` (+ spec) |
| Mejoras funcionales | webchat embebible; errores del compilador visibles por hallazgo; adjuntos persistentes y borrables por retención |
| Mejoras UX/UI | banner del Studio con hallazgos legibles en vez de texto interno |
| Mejoras de rendimiento | 5 endpoints fuera del event loop (estructural, **no medido**) |
| Pruebas ejecutadas | operational 193 (+ re-ejecuciones), auth 101, agent-core 65, baileys 33, frontend 41, E2E 15, smoke estándar, navegador |
| Pruebas exitosas | todas tras correcciones (ver TEST_REPORT) |
| Pruebas fallidas | 2 en la suite final: una regresión propia (corregida y re-verificada) y un timeout bajo carga (13/13 al re-ejecutar) |

### Quality Gates

| Gate | Estado | Evidencia |
| --- | --- | --- |
| 1 — Cobertura funcional | **Aprobado** | 240/240 endpoints inventariados y clasificados; casos relevantes probados (unitarios, PostgreSQL, E2E, navegador); sin errores críticos abiertos |
| 2 — Integraciones | **Aprobado** | Consumidores cruzados contra OpenAPI (CRM 78 ops, agent-core 18, auth 7, baileys); alias heredados verificados; smoke estándar OK |
| 3 — Frontend | **Aprobado** | Contratos coherentes (0 llamadas sin match); estado de error del Studio validado en navegador; lint/test/build OK |
| 4 — Seguridad | **Aprobado** | P0/P1 de seguridad resueltos; `pip-audit` limpio; gitleaks sin secretos nuevos; permisos verificados en backend; riesgos P3 documentados |
| 5 — Calidad técnica | **Aprobado** | ruff (CI) OK; OpenAPI OK; build Angular (tipado estricto) OK; imagen Docker OK; sin dependencias nuevas |
| 6 — Testing | **Aprobado con observación** | 21 pruebas nuevas; regresión detectada y corregida; la suite completa no se re-ejecutó entera tras la última corrección (solo los módulos afectados) |
| 7 — Documentación | **Aprobado** | README, CHANGELOG, deploy/README, AGENTS/ARCHITECTURE/skills actualizados; roadmap con estados reales; 0 enlaces rotos |

### Riesgos pendientes

- **Actualización de stacks existentes:** requiere `--remove-orphans` y copiar adjuntos desde el contenedor anterior (documentado en CHANGELOG y deploy/README).
- **OPS-P2-10:** `WORKER_ALLOW_STUB_DISPATCH=true` por defecto (decisión de producto).
- **OPS-P3-01/P3-02:** Mercado Pago confía en campos no firmados; el webhook "Twilio" no es compatible con la firma real de Twilio.
- **OPS-P2-08/P2-09:** WebSocket de media aún síncrono; listados por entidad sin paginación.
- **Prueba sensible a carga:** `test_prepared_turn_survives_termination_of_the_worker_process` (timeout de 15 s).

### Limitaciones

Sin pruebas de carga ni métricas de latencia; sin sandboxes reales de proveedores; webchat embebido verificado a nivel de cabeceras, no desde una página de otro origen; gitleaks en modo historia queda para CI tras el commit.

### Conclusión técnica

El servicio queda renombrado a `operational` sin romper consumidores (alias heredados hasta 2027-01-31), con los riesgos de integridad y privacidad de adjuntos resueltos, superficie anónima acotada (tamaño y tasa), errores consistentes y legibles de punta a punta y una imagen endurecida. Los pendientes son decisiones de producto o mejoras sin impacto demostrado, registrados con criterios de aceptación en el roadmap.

## 2. Hallazgos

Auditoría integral del microservicio CRM/operaciones de KronFlow y de lo que depende de él: CRM Web App (`frontend/app`), `auth` (aprovisionamiento por `/internal/tenants/*`), `agent-core` (contexto RAG por `/internal/*`), `baileys-services` (ingesta WhatsApp), `mail-service` y `baileys-services` como destinos del worker, y el despliegue Compose. Fecha: 2026-12-10. Commit base: `374e560`.

Las afirmaciones de este documento se contrastaron con el código, con la suite automatizada contra PostgreSQL 18 desechable y con un stack Compose desechable (`kronflow-smoke-d`, `.env.example`). Las evidencias completas están en [TEST_REPORT.md](#6-pruebas).

### 2.1 Responsabilidad y arquitectura

- **Responsabilidad:** datos operacionales por tenant (schema `tenant_<slug>`, `tenant_schema_v22`): contactos, leads, pipeline, bandeja HITL, campañas, consentimiento, privacidad ARCOP-B, workflows DAG, plataforma multi-agente, Tool Hub/MCP, webchat, comercio y voz, adjuntos privados, eventos de dominio y outbox durable.
- **Stack:** FastAPI 0.163 + SQLAlchemy 2 (`schema_translate_map`) + psycopg 3 + Redis (revocación JWT, rate limit) + worker (`app/worker.py`, `outbox_dispatcher.py`).
- **Tamaño:** 29 290 líneas en `app/`, 26 routers, 205 paths, **239 operaciones HTTP + 1 WebSocket**.
- **Fronteras de autenticación (verificadas por introspección de dependencias, no por la documentación):**

| Mecanismo | Operaciones | Dependencia |
| --- | --- | --- |
| JWT RS256 + permiso RBAC | 168 | `get_current_principal` → `require_permission(...)` / `tenant_with_permission(...)` |
| `X-Internal-Token` | 30 | `require_internal_token` (`hmac.compare_digest`) |
| Ingesta (`X-Tenant-Code` + `X-Ingest-Key`, o `X-Baileys-Token` + `X-KronFlow-Tenant`) | 26 | `resolve_tenant_from_ingest_headers` + admisión por IP |
| Públicas firmadas o con credencial propia | 13 + WS | HMAC Meta/Shopify/Mercado Pago/Twilio, token de formulario, widget webchat + `Origin`, credencial acotada (`X-KronFlow-Key`) |
| Salud | 3 | sin autenticación (`/healthz`, `/health`, `/readyz`) |

Todas las rutas JWT exigen un permiso explícito; ninguna mutación se protege solo con `users.read` (la única POST con `users.read` es `scheduling/simulate`, que no persiste). El schema físico se resuelve siempre desde `TenantRuntime` (JWT, ingest key o ruta de webhook); ningún request público acepta `schema_name`. Todo el DDL dinámico pasa por `quote_identifier` (sin inyección SQL). Los secretos (ingest key, credenciales acotadas, `signing_secret`, `form_token`, `session_token`) solo se devuelven al crear o rotar.

### 2.2 Hallazgos

Severidad según el roadmap: P0 crítico (seguridad, integridad, disponibilidad), P1 funcional/integración, P2 rendimiento/arquitectura/UX, P3 complementario.

| ID | Sev. | Hallazgo | Evidencia | Estado |
| --- | --- | --- | --- | --- |
| OPS-P0-01 | P0 | Los adjuntos privados se escribían en `/app/.kronflow_attachments` **dentro del contenedor API**: se perdían en cada recreación y el worker, que ejecuta los barridos de retención/borrado, no podía eliminarlos (residuo de datos personales) | `post_v1_service._resolve_attachment_path` (default `Path.cwd()`), `worker.py` → `run_due_retention_sweeps` → `privacy_case_service` `unlink`, Compose sin volumen | Terminado |
| OPS-P0-02 | P0 | La revocación rápida de JWT (logout, suspensión de workspace, cambio de contraseña) no llegaba a los servicios: en Compose `operational` leía los marcadores en Redis DB 2 mientras `auth` los escribe en DB 0, y `agent-core` no tenía `REDIS_URL` ni el paquete `redis`, por lo que la comprobación pasaba siempre. Detectado por el smoke de la pila demo en CI (`compose-startup (demo)`). | `JWT_REVOCATION_REDIS_URL` en `operational` (cae a `REDIS_URL`), Compose apunta `operational`, worker y `agent-core` al Redis de `auth`; `redis` añadido a `agent-core`; smoke ampliado: el token previo a la suspensión recibe 401 en los tres servicios. |
| OPS-P1-01 | P1 | JSON inválido en webhooks Shopify, Mercado Pago y Twilio → `500` (`await request.json()` sin control) | `api/v1/commerce.py`, `api/v1/voice.py` | Terminado |
| OPS-P1-02 | P1 | Rutas no autenticadas sin límite de cuerpo (webhooks, formularios, webchat, captura, MCP): un cliente anónimo podía forzar lecturas de cuerpos arbitrarios a memoria | solo `/api/v1/ingest/whatsapp/*` tenía límite (`admission.py`) | Terminado |
| OPS-P1-03 | P1 | `HTTPException` con `detail` dict (publicar workflow inválido) devolvía el *repr* de Python en `detail` y un `error_code` construido con todo ese texto; el Studio mostraba ese texto al usuario | `contracts.http_exception_handler` (`str(exc.detail)`), `workflow_service.publish_workflow`, `workflows-page.component.ts` | Terminado |
| OPS-P1-04 | P1 | El webchat público no podía usarse embebido: el preflight CORS desde el sitio del cliente era rechazado por el `CORSMiddleware` global, y la única salida era abrir toda la API a ese origen (`allow_credentials=True`) | `main.py` (CORS global), cabecera `X-Webchat-Session` fuerza preflight | Terminado |
| OPS-P1-05 | P1 | La credencial acotada del WebSocket de media (`?api_key=`) quedaba en los logs de uvicorn | `api/v1/voice.py`, línea `"WebSocket /…?api_key=…" [accepted]` de uvicorn | Terminado |
| OPS-P1-06 | P1 | Un error no controlado respondía `500` en texto plano, sin sobre estándar, sin `X-Request-ID` y sin log correlacionable | sin handler para `Exception` en `main.py` | Terminado |
| OPS-P1-07 | P1 | Envíos anónimos de formularios públicos sin límite de tasa: cambiando `Idempotency-Key` se creaban leads/contactos sin cota | `api/v1/capture.py` (solo honeypot + idempotencia) | Terminado |
| OPS-P1-08 | P1 | Imagen Docker como `root`, sin `HEALTHCHECK` y con `sh -c` sin `exec` (SIGTERM no llegaba a uvicorn: sin apagado ordenado) | `Dockerfile` | Terminado |
| OPS-P1-09 | P1 | Renombrado pedido `operational-service` → `operational` y restos `flowkron` | carpeta, Compose, URLs por defecto, docs, `meta.service` | Terminado (con alias heredados) |
| OPS-P2-01 | P2 | Endpoints `async def` llamando servicios síncronos de SQLAlchemy (4 webhooks + subida de adjuntos): bloqueaban el event loop durante toda la transacción | `commerce.py`, `integrations.py`, `voice.py`, `post_v1.py` | Terminado |
| OPS-P2-02 | P2 | El handler de errores descartaba las cabeceras de `HTTPException` (`Retry-After`, `WWW-Authenticate`) | `contracts.http_exception_handler` | Terminado |
| OPS-P2-03 | P2 | `X-Request-ID`/`X-Correlation-ID` del cliente se reflejaban sin validar en cabeceras, sobre y logs | `contracts.api_contract_middleware` | Terminado |
| OPS-P2-04 | P2 | `.env.example` fijaba `TENANT_MIGRATION_VERSION=tenant_schema_v8` (el código aplica v22): quien lo copiara registraba migraciones con versión falsa | `.env.example`, `register_migration` | Terminado |
| OPS-P2-05 | P2 | `.kronflow_attachments/` (adjuntos con datos personales en ejecuciones locales) no estaba en `.gitignore` ni `.dockerignore` | `.gitignore` | Terminado |
| OPS-P2-06 | P2 | README desactualizado: afirmaba que `/readyz` podía responder 500 (ya respondía 503) y no documentaba límites ni nuevas variables | `README.md` vs `main.readyz` | Terminado |
| OPS-P2-07 | P2 | Actualizar un stack existente tras renombrar servicios deja contenedores huérfanos con los puertos 8000/8001 tomados | semántica de Compose | Terminado (documentado `--remove-orphans`) |
| OPS-P2-08 | P2 | El WebSocket de media ejecuta consultas síncronas en el event loop | `voice.twilio_media_stream_websocket` | Por hacer |
| OPS-P2-09 | P2 | Listados acotados por entidad pero sin paginación (`agent-handoffs`, `orders/{id}/events`, `/internal/.../traces`, `security-incidents`) | inventario OpenAPI sin `limit` | Presentar |
| OPS-P2-10 | P2 | `WORKER_ALLOW_STUB_DISPATCH=true` por defecto: conexiones `provider="stub"` registran envíos simulados (marcados `stub: true`) | `config.py`, `outbox_dispatcher.py` | Presentar |
| OPS-P3-01 | P3 | Webhook Mercado Pago: la firma solo cubre `data.id`, `request-id` y `ts`; `status`/importe salen del cuerpo sin firmar y no hay tolerancia de `ts` | `commerce_service.ingest_mercadopago_webhook` | Presentar |
| OPS-P3-02 | P3 | El webhook "Twilio" usa un esquema propio (`X-Twilio-Signature-256`, HMAC-SHA256 del cuerpo JSON); Twilio real firma con `X-Twilio-Signature` (HMAC-SHA1 de URL + parámetros, form-encoded) | `voice_service.ingest_twilio_voice_webhook` | Presentar |
| OPS-P3-03 | P3 | 6 imports sin uso (`F401`) preexistentes en servicios y schemas | `ruff --select F401` | Por hacer |
| OPS-P3-04 | P3 | El preflight del webchat refleja cualquier `Origin`; la autorización real ocurre en el endpoint (403) | `webchat_cors.py` | Presentar |
| OPS-P3-05 | P3 | La admisión de ingesta (por IP) es por proceso; el rate limit por tenant sí usa Redis | `admission.py` (ya documentado en README) | Presentar |
| OPS-P3-06 | P3 | Los hallazgos del compilador de workflows llegan en inglés a una UI en español | validación en navegador del Studio | Por hacer |

#### Verificado sin hallazgos

- **BOLA/IDOR:** todos los recursos se leen dentro del schema del tenant del token; un ID de otro tenant no existe en ese schema (`schema_translate_map`).
- **Webhooks:** Meta, Shopify, Mercado Pago y Twilio verifican HMAC con `hmac.compare_digest` antes de tocar datos; deduplicación por ID externo del evento.
- **Webchat:** `Origin` contra `allowed_origins` del widget, tokens de sesión guardados como hash SHA-256, sesión ligada al origen, rate limit por widget e IP.
- **Webhooks salientes:** guard SSRF con resolución DNS, `allow_redirects=False`, firma HMAC.
- **Internos:** `X-Internal-Token` con comparación de tiempo constante; Angular no invoca `/internal/*` (verificado por búsqueda).
- **Compatibilidad del renombrado:** se aceptan `X-Flowkron-Key`, `X-Flowkron-Tenant`, issuer/audiencia `flowkron*` y el prefijo Redis heredado; los webhooks salientes envían `X-KronFlow-*` y, durante la ventana, también `X-Flowkron-*` para no romper receptores externos (excepción deliberada a "nunca emitir", documentada en el código).
- **Salud:** `/readyz` responde `503` si PostgreSQL falla (el README decía lo contrario).

### 2.3 Estado final

Los diez hallazgos P0/P1 y siete de los P2 quedaron resueltos, con pruebas de regresión. Los pendientes (P2-08..10, P3) se registran en [ROADMAP.md](#3-plan-de-corrección-y-estado) con su motivo: dependen de decisiones de producto (stub dispatch, esquemas Twilio/Mercado Pago reales) o son mejoras sin evidencia de impacto actual.

## 3. Plan de corrección y estado

Estados: **Por hacer**, **En progreso**, **Presentar** (requiere una decisión fuera del alcance técnico), **Terminado**. Los identificadores coinciden con [AUDIT.md](#2-hallazgos); las pruebas citadas están en `tests/test_operational_audit_hardening.py` salvo que se indique otra ruta.

| ID | Problema | Solución | Componentes | Dependencias | Criterio de aceptación | Pruebas | Estado |
| --- | --- | --- | --- | --- | --- | --- | --- |
| OPS-P1-09 | Renombrado `operational-service` → `operational` y restos `flowkron` | `git mv` por archivo, servicio Compose `operational`, URL por defecto `http://operational:8001`, alias heredados, `meta.service`, docs y skills | carpeta, `deploy/compose/*.yml`, `agent-core`, `baileys-services`, `auth`, docs | — | Compose válido; 5 nombres de host resuelven; suites verdes | `docker compose … config --quiet`; E2E "legacy host aliases"; suites completas | Terminado |
| OPS-P0-01 | Adjuntos en la capa del contenedor: pérdida al recrear y residuo de datos personales que el worker no podía borrar | `ATTACHMENT_STORAGE_DIR=/var/lib/kronflow/attachments` en la imagen, volumen `kronflow-operational-attachments` en API y worker, nota de migración | `Dockerfile`, `deploy/compose/backend.yml`, `CHANGELOG.md`, `deploy/README.md` | P1-08 (usuario sin privilegios) | Subida y descarga como uid 10001; el worker ve los mismos archivos | E2E: upload/download, "worker sees the API's attachment files" | Terminado |
| OPS-P0-02 | Revocación JWT no propagada a `operational`/`agent-core` en Compose | Smoke demo y estándar en verde; 401 tras suspensión en `auth`, `operational` y `agent-core`; prueba de regresión en ambos servicios | Terminado |
| OPS-P1-01 | JSON inválido en webhooks → `500` | `app/core/payloads.parse_json_object` (400) en Shopify, Mercado Pago, Twilio y Meta | `commerce.py`, `voice.py`, `integrations.py` | — | 4 webhooks × 4 cuerpos inválidos → `400` | `WebhookPayloadTests`; E2E | Terminado |
| OPS-P1-02 | Rutas públicas sin límite de cuerpo | `PublicBodyLimitMiddleware` (1 MiB, `Content-Length` y cuerpo chunked) | `admission.py`, `main.py` | — | `413` sobre el límite; cuerpos pequeños llegan al handler; adjuntos autenticados intactos | `PublicBodyLimitTests` (4); E2E | Terminado |
| OPS-P1-03 | `detail` dict → repr de Python y `error_code` absurdo; el Studio lo mostraba | `_structured_detail` en el handler; `workflowErrorMessage` en Angular (acepta también la forma anterior) | `contracts.py`, `workflow-error.ts`, `workflows-page.component.ts` | — | `detail` legible, `errors[]` con mensajes, código `OPERATIONAL_422_WORKFLOW_VALIDATION_FAILED`; el banner muestra el hallazgo | `ErrorEnvelopeTests`, `WorkflowPublishErrorTests` (PostgreSQL), `workflow-error.spec.ts` (3); navegador | Terminado |
| OPS-P1-04 | Webchat no embebible por CORS | `PublicWebchatCorsMiddleware` limitado a `/api/v1/public/webchat/`, refleja `Origin` sin credenciales y elimina `Access-Control-Allow-Credentials` | `webchat_cors.py`, `main.py` | — | Preflight `204` sin credenciales; resto de la API con allowlist; el endpoint sigue devolviendo `403` a orígenes no permitidos | `WebchatCorsTests` (3); E2E | Terminado |
| OPS-P1-05 | `?api_key=` del WebSocket en logs | `RedactSecretsFilter` en loggers de uvicorn y de la app | `logging_filters.py`, `main.py` | — | La línea de uvicorn muestra `api_key=[REDACTED]` | `LogRedactionTests` (3); E2E contra logs del contenedor | Terminado |
| OPS-P1-06 | `500` sin sobre ni request ID | `unhandled_exception_handler` | `contracts.py`, `main.py` | — | Sobre estándar, `X-Request-ID`, log con request ID y sin texto interno | `test_unhandled_error_is_an_enveloped_500_without_internal_text` | Terminado |
| OPS-P1-07 | Formularios públicos sin rate limit | `IngestRateLimiter` por formulario + IP, `PUBLIC_FORM_RATE_LIMIT_PER_MINUTE` (10), `Retry-After` | `capture.py`, `config.py`, `.env.example` | P2-02 | 10 aceptados, luego `429` con `Retry-After: 60`; el servicio no se invoca | `PublicFormRateLimitTests` | Terminado |
| OPS-P1-08 | Imagen como root, sin healthcheck, sin `exec` | Usuario `kronflow` (10001), `HEALTHCHECK /readyz`, `exec uvicorn --timeout-graceful-shutdown 30`; healthcheck deshabilitado en el worker | `Dockerfile`, `deploy/compose/backend.yml` | — | `docker build` OK; `id -u` = 10001; 10/10 servicios sanos | build + `docker compose up --wait`; E2E "API runs as uid 10001" | Terminado |
| OPS-P2-01 | Endpoints `async` bloqueaban el event loop | `run_in_threadpool` en 4 webhooks y subida de adjuntos | `commerce.py`, `integrations.py`, `voice.py`, `post_v1.py` | — | Sin cambios de contrato; suites verdes | suites de comercio/voz/Meta/adjuntos existentes; E2E de subida | Terminado |
| OPS-P2-02 | Se perdían cabeceras de `HTTPException` | `headers=exc.headers` en el handler | `contracts.py` | — | `Retry-After` presente | `test_exception_headers_are_preserved` | Terminado |
| OPS-P2-03 | IDs de correlación sin validar | `[A-Za-z0-9._:-]{1,128}` o UUID nuevo | `contracts.py` | — | IDs válidos se reflejan; inválidos se reemplazan | `RequestIdTests` (2); E2E | Terminado |
| OPS-P2-04 | `.env.example` con `tenant_schema_v8` | `tenant_schema_v22` y nuevas variables documentadas | `.env.example` | — | Coincide con `config.py` | revisión | Terminado |
| OPS-P2-05 | `.kronflow_attachments/` sin ignorar | `.gitignore` y `.dockerignore` | — | — | `git check-ignore` lo reconoce | `git check-ignore -v` | Terminado |
| OPS-P2-06 | README desactualizado | Comportamiento real de `/readyz`, contrato de errores, límites, variables y alias | `README.md` | — | Sin afirmaciones contradichas por el código | revisión cruzada | Terminado |
| OPS-P2-07 | Contenedores huérfanos tras renombrar servicios | Documentar `--remove-orphans` y la copia de adjuntos | `CHANGELOG.md`, `deploy/README.md` | P0-01 | Procedimiento documentado | revisión | Terminado |
| OPS-P2-08 | WebSocket de media con consultas síncronas en el event loop | Mover cada escritura de segmento a `run_in_threadpool` o a una sesión async | `voice.py` | — | Sin bloqueos medibles con N streams concurrentes | prueba de carga del WebSocket | Por hacer |
| OPS-P2-09 | Listados por entidad sin paginación | Añadir `limit`/`after_id` compatibles (opcionales) | `conversations.py`, `commerce.py`, `internal/context.py`, `operational.py` | — | Respuestas acotadas sin romper consumidores | contrato + agent-core | Presentar |
| OPS-P2-10 | `WORKER_ALLOW_STUB_DISPATCH=true` por defecto | Decidir si producción debe arrancar con `false` (rompe el demo actual) | `config.py`, Compose | decisión de producto | Envíos simulados imposibles en producción | prueba de configuración | Presentar |
| OPS-P3-01 | Mercado Pago: campos de estado/importe sin firmar, sin tolerancia de `ts` | Consultar el pago en la API de Mercado Pago con la credencial del comercio y validar `ts` | `commerce_service.py` | credenciales de prueba de Mercado Pago | El estado aplicado proviene de la API del proveedor | integración con sandbox | Presentar |
| OPS-P3-02 | Esquema "Twilio" propio, incompatible con Twilio real | Implementar `X-Twilio-Signature` (HMAC-SHA1 de URL + parámetros) y cuerpo form-encoded, manteniendo el esquema actual como alternativa | `voice_service.py`, `voice.py` | decisión de producto + cuenta de prueba | Twilio real acepta el webhook | integración con sandbox | Presentar |
| OPS-P3-03 | 6 imports sin uso | Eliminar tras verificar que ninguno registra mappers de SQLAlchemy | servicios y schemas | — | `ruff --select F401` limpio; suites verdes | suites | Por hacer |
| OPS-P3-04 | Preflight del webchat refleja cualquier origen | Validar el `Origin` contra el widget también en el preflight (consulta a BD por `widget_key`) | `webchat_cors.py` | — | Preflight `403` para orígenes no permitidos | nueva prueba | Presentar |
| OPS-P3-05 | Admisión de ingesta por proceso | Límites distribuidos en el ingress de producción | infraestructura | despliegue productivo | Límites por IP compartidos entre réplicas | — | Presentar |
| OPS-P3-06 | Mensajes del compilador de workflows en inglés en una UI en español | Códigos estables por hallazgo y traducción en Angular | `workflow_service.py`, Studio | — | Hallazgos mostrados en español | spec de Angular | Por hacer |

## 4. Endpoints

Inventario generado desde la aplicación real (`app.main:app`, introspección de rutas y dependencias), cruzado con los consumidores encontrados en el repositorio y con las rutas que la suite automatizada ejercitó por HTTP o WebSocket (instrumentación de `APIRoute.handle` durante la ejecución completa).

- **Operaciones:** 240 (239 HTTP + 1 WebSocket), todas analizadas.
- **Ejercitadas por pruebas HTTP/WS:** 48. El resto se cubre con pruebas de servicio directas (la mayoría de los módulos prueba la lógica sin pasar por HTTP) o queda sin prueba; la columna lo indica por fila.
- **Clasificación:** Correctamente implementado: 145; Corregido: 10; Corregido; mejora pendiente: 5; Corregido; parcialmente implementado: 1; Funcional con oportunidades de mejora: 4; Sin consumidores identificados en el repositorio: 75.
- **Transversal a todas las rutas:** sobre de error estándar, `500` controlado con `request_id` (OPS-P1-06), cabeceras de `HTTPException` preservadas (OPS-P2-02) e IDs de correlación validados (OPS-P2-03).
- **Esquemas de solicitud/respuesta y códigos:** el contrato tipado completo vive en `/openapi.json` (generado por FastAPI desde los modelos Pydantic de `app/schemas/`); esta tabla no lo duplica.
- "Sin consumidores identificados en el repositorio" no implica que sobren: pueden usarlos integraciones externas, operadores o futuras pantallas; ninguno se eliminó.

| Método | Ruta | Autenticación | Permiso | Handler | Propósito | Consumidores | Estados en pruebas | Clasificación | Hallazgos |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| GET | `/api/v1/agents` | JWT | agents.create | `api.v1.agents.list_endpoint` | List Endpoint | CRM | 403 | Correctamente implementado |  |
| POST | `/api/v1/agents/configure` | JWT | agents.create | `api.v1.agents.configure` | Configure | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/agents/{agent_id}` | JWT | agents.create | `api.v1.agents.get_endpoint` | Get Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/agents/{agent_id}` | JWT | agents.create | `api.v1.agents.update` | Update | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/agents/{agent_id}/publish` | JWT | agents.create | `api.v1.agents.publish_endpoint` | Publish Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/agents/{agent_id}/revisions` | JWT | agents.create | `api.v1.agents.revisions_endpoint` | Revisions Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/agents/{agent_id}/rollback` | JWT | agents.create | `api.v1.agents.rollback_endpoint` | Rollback Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/ai-proposals` | JWT | users.read | `api.v1.ai_proposals.proposals_list` | Proposals List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ai-proposals` | JWT | crm.manage | `api.v1.ai_proposals.proposals_create` | Proposals Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/ai-proposals/{proposal_id}` | JWT | users.read | `api.v1.ai_proposals.proposals_get` | Proposals Get | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/ai-proposals/{proposal_id}/approve` | JWT | crm.manage | `api.v1.ai_proposals.proposals_approve` | Proposals Approve | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ai-proposals/{proposal_id}/execute` | JWT | crm.manage | `api.v1.ai_proposals.proposals_execute` | Proposals Execute | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ai-proposals/{proposal_id}/reject` | JWT | crm.manage | `api.v1.ai_proposals.proposals_reject` | Proposals Reject | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/analytics/activity` | JWT | users.read | `api.v1.analytics.activity` | Activity | CRM | 200, 401, 403, 422 | Correctamente implementado |  |
| POST | `/api/v1/analytics/ai-usage` | JWT | crm.manage | `api.v1.ai_extensions.ai_usage_create` | Ai Usage Create | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/analytics/ai-usage/summary` | JWT | users.read | `api.v1.ai_extensions.ai_usage_summary` | Ai Usage Summary | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/analytics/kpis` | JWT | users.read | `api.v1.analytics.kpis` | Kpis | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/analytics/summary` | JWT | users.read | `api.v1.analytics.summary` | Summary | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/attachments` | JWT | crm.manage | `api.v1.post_v1.attachments_register` | Attachments Register | — | sin prueba HTTP | Corregido | OPS-P0-01 |
| POST | `/api/v1/attachments/upload` | JWT | crm.manage | `api.v1.post_v1.attachments_upload` | Attachments Upload | — | 201, 401, 403 | Corregido | OPS-P0-01, P2-01 |
| GET | `/api/v1/attachments/{attachment_id}` | JWT | users.read | `api.v1.post_v1.attachments_get` | Attachments Get | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/attachments/{attachment_id}/download` | JWT | users.read | `api.v1.post_v1.attachments_download` | Attachments Download | — | sin prueba HTTP | Corregido | OPS-P0-01 |
| POST | `/api/v1/campaigns` | JWT | crm.manage | `api.v1.campaigns.campaigns_create` | Campaigns Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/campaigns/dispatch-stub` | JWT | crm.manage | `api.v1.campaigns.campaigns_dispatch_stub` | Campaigns Dispatch Stub | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/campaigns/{campaign_id}/approve` | JWT | crm.manage | `api.v1.campaigns.campaigns_approve` | Campaigns Approve | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/campaigns/{campaign_id}/preview` | JWT | crm.manage, users.read | `api.v1.campaigns.campaigns_preview` | Campaigns Preview | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/campaigns/{campaign_id}/{action}` | JWT | crm.manage | `api.v1.campaigns.campaigns_transition` | Campaigns Transition | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/channels/connections` | JWT | users.read | `api.v1.campaigns.connections_list` | Connections List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/channels/connections` | JWT | crm.manage | `api.v1.campaigns.connections_create` | Connections Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/channels/connections/{connection_id}/revoke` | JWT | crm.manage | `api.v1.campaigns.connections_revoke` | Connections Revoke | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/channels/connections/{connection_id}/rotate` | JWT | crm.manage | `api.v1.campaigns.connections_rotate` | Connections Rotate | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/channels/receipts` | JWT | crm.manage | `api.v1.campaigns.channels_receipts` | Channels Receipts | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/channels/unsubscribe` | JWT | crm.manage | `api.v1.campaigns.channels_unsubscribe` | Channels Unsubscribe | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/channels/unsubscribe-tokens` | JWT | crm.manage | `api.v1.campaigns.channels_issue_unsubscribe_token` | Channels Issue Unsubscribe Token | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/commerce/orders` | JWT | users.read | `api.v1.commerce.list_commerce_orders_endpoint` | List Commerce Orders Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/commerce/orders` | JWT | crm.manage | `api.v1.commerce.create_commerce_order_endpoint` | Create Commerce Order Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/commerce/orders/{order_id}/checkout-link` | JWT | crm.manage | `api.v1.commerce.create_checkout_link_endpoint` | Create Checkout Link Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/commerce/orders/{order_id}/events` | JWT | users.read | `api.v1.commerce.list_order_events_endpoint` | List Order Events Endpoint | — | sin prueba HTTP | Funcional con oportunidades de mejora | abierto OPS-P2-09 |
| POST | `/api/v1/commerce/orders/{order_id}/refund` | JWT | crm.manage | `api.v1.commerce.record_commerce_refund_endpoint` | Record Commerce Refund Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/connectors/google-calendar/appointments/{appointment_id}/push` | JWT | crm.manage | `api.v1.connectors.google_calendar_push_endpoint` | Google Calendar Push Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/connectors/google-calendar/sync` | JWT | crm.manage | `api.v1.connectors.google_calendar_sync_endpoint` | Google Calendar Sync Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/connectors/hubspot/sync` | JWT | crm.manage | `api.v1.connectors.hubspot_sync_endpoint` | Hubspot Sync Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/connectors/whatsapp-cloud/send` | JWT | crm.manage | `api.v1.connectors.whatsapp_cloud_send_endpoint` | Whatsapp Cloud Send Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/contacts` | JWT | users.read | `api.v1.contacts.list_contacts` | List Contacts | CRM | 200, 401, 403, 422 | Correctamente implementado |  |
| POST | `/api/v1/contacts` | JWT | crm.manage | `api.v1.contacts.create_contact` | Create Contact | CRM | 200, 401, 403, 422 | Correctamente implementado |  |
| POST | `/api/v1/contacts/backfill-points` | JWT | crm.manage | `api.v1.capture.backfill_points_endpoint` | Backfill Points Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/contacts/enrichments/{candidate_id}/apply` | JWT | crm.manage | `api.v1.ai_extensions.enrichment_apply` | Enrichment Apply | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/contacts/sources` | JWT | users.read | `api.v1.contacts.list_contact_sources` | List Contact Sources | CRM | 200, 403 | Correctamente implementado |  |
| GET | `/api/v1/contacts/{contact_id}` | JWT | users.read | `api.v1.contacts.get_contact` | Get Contact | CRM | 200, 403, 404, 422 | Correctamente implementado |  |
| PATCH | `/api/v1/contacts/{contact_id}` | JWT | crm.manage | `api.v1.contacts.update_contact_name` | Update Contact Name | CRM | 200, 403, 404, 409, 422 | Correctamente implementado |  |
| GET | `/api/v1/contacts/{contact_id}/consent-receipts` | JWT | audit.read | `api.v1.contacts.contact_consent_receipts` | Contact Consent Receipts | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/contacts/{contact_id}/enrichments` | JWT | crm.manage | `api.v1.ai_extensions.enrichment_propose` | Enrichment Propose | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/contacts/{contact_id}/lead` | JWT | crm.manage | `api.v1.contacts.start_contact_lead` | Start Contact Lead | CRM | 200, 401, 403, 404 | Correctamente implementado |  |
| POST | `/api/v1/contacts/{contact_id}/merge` | JWT | crm.manage | `api.v1.contacts.merge_contact_endpoint` | Merge Contact Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/contacts/{contact_id}/points` | JWT | crm.manage | `api.v1.contacts.update_contact_points` | Update Contact Points | CRM | 200, 403, 404, 409 | Correctamente implementado |  |
| GET | `/api/v1/contacts/{contact_id}/whatsapp-consent` | JWT | audit.read | `api.v1.contacts.contact_consent` | Contact Consent | CRM | 200, 401, 403, 404, 422 | Correctamente implementado |  |
| GET | `/api/v1/conversations` | JWT | users.read | `api.v1.conversations.list_endpoint` | List Endpoint | CRM | 200 | Correctamente implementado |  |
| GET | `/api/v1/conversations/handoff-history` | JWT | users.read | `api.v1.conversations.handoff_history` | Handoff History | CRM | 200, 401, 403, 422 | Correctamente implementado |  |
| GET | `/api/v1/conversations/{conversation_id}` | JWT | users.read | `api.v1.conversations.retrieve` | Retrieve | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/agent-handoff` | JWT | crm.manage | `api.v1.conversations.conversation_agent_handoff` | Conversation Agent Handoff | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/conversations/{conversation_id}/agent-handoffs` | JWT | users.read | `api.v1.conversations.conversation_agent_handoffs` | Conversation Agent Handoffs | CRM | sin prueba HTTP | Funcional con oportunidades de mejora | abierto OPS-P2-09 |
| POST | `/api/v1/conversations/{conversation_id}/claim` | JWT | crm.manage | `api.v1.conversations.claim` | Claim | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/conversations/{conversation_id}/control` | JWT | users.read | `api.v1.conversations.get_control` | Get Control | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/email` | JWT | crm.manage | `api.v1.campaigns.conversation_send_email` | Conversation Send Email | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/conversations/{conversation_id}/handoff` | JWT | crm.manage | `api.v1.conversations.handoff` | Handoff | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/conversations/{conversation_id}/memory` | JWT | users.read | `api.v1.ai_extensions.memory_list` | Memory List | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/conversations/{conversation_id}/memory` | JWT | crm.manage | `api.v1.ai_extensions.memory_create` | Memory Create | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/conversations/{conversation_id}/messages` | JWT | users.read | `api.v1.conversations.messages` | Messages | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/messages` | JWT | crm.manage | `api.v1.conversations.send_reply` | Send Reply | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/read` | JWT | crm.manage | `api.v1.conversations.read` | Read | CRM | 200, 403 | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/resolve` | JWT | crm.manage | `api.v1.conversations.resolve` | Resolve | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/return-to-ai` | JWT | crm.manage | `api.v1.conversations.return_to_ai` | Return To Ai | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/domain-events/replay` | JWT | audit.read | `api.v1.domain_events.replay_endpoint` | Replay Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/domain-events/subscriptions` | JWT | crm.manage | `api.v1.domain_events.upsert_subscription_endpoint` | Upsert Subscription Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/domain-events/subscriptions/{subscriber_name}/ack` | JWT | crm.manage | `api.v1.domain_events.ack_subscription_endpoint` | Ack Subscription Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/domain-events/subscriptions/{subscriber_name}/poll` | JWT | audit.read | `api.v1.domain_events.poll_subscription_endpoint` | Poll Subscription Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/forms` | JWT | crm.manage | `api.v1.capture.create_form_endpoint` | Create Form Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/forms/{form_token}/submissions` | Firma / credencial propia | — | `api.v1.capture.submit_public_form` | Submit Public Form | Formulario público de terceros | 202, 429 | Corregido | OPS-P1-07, P1-02 |
| POST | `/api/v1/ingest/whatsapp/client` | Ingest / Baileys | — | `api.ingest.whatsapp.client` | Client | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/ingest/whatsapp/consent` | Ingest / Baileys | — | `api.ingest.whatsapp.consent` | Consent | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/consent` | Ingest / Baileys | — | `api.ingest.whatsapp.consent_update` | Consent Update | baileys-services | 200, 401 | Correctamente implementado |  |
| GET | `/api/v1/ingest/whatsapp/customer` | Ingest / Baileys | — | `api.ingest.whatsapp.customer` | Customer | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/dashboard-messages` | Ingest / Baileys | — | `api.ingest.whatsapp.dashboard_messages` | Dashboard Messages | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/executives/assign` | Ingest / Baileys | — | `api.ingest.whatsapp.executive_assign` | Executive Assign | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/executives/link` | Ingest / Baileys | — | `api.ingest.whatsapp.executive_link` | Executive Link | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/handoff` | Ingest / Baileys | — | `api.ingest.whatsapp.handoff` | Handoff | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/ingest/whatsapp/inventory` | Ingest / Baileys | — | `api.ingest.whatsapp.inventory` | Inventory | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/lead` | Ingest / Baileys | — | `api.ingest.whatsapp.lead` | Lead | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/lead-classification` | Ingest / Baileys | — | `api.ingest.whatsapp.lead_classification` | Lead Classification | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/message` | Ingest / Baileys | — | `api.ingest.whatsapp.message` | Message | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/privacy-requests` | Ingest / Baileys | — | `api.ingest.whatsapp.privacy_request` | Privacy Request | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/receipts` | Ingest / Baileys | — | `api.ingest.whatsapp.receipts` | Receipts | baileys-services | 200, 401 | Correctamente implementado |  |
| GET | `/api/v1/ingest/whatsapp/runtime-ready` | Ingest / Baileys | — | `api.ingest.whatsapp.runtime_ready` |  | baileys-services | 200 | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/status` | Ingest / Baileys | — | `api.ingest.whatsapp.status` | Status | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/integrations/credentials` | JWT | crm.manage | `api.v1.capture.issue_credential_endpoint` | Issue Credential Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/integrations/credentials/{credential_id}/revoke` | JWT | crm.manage | `api.v1.capture.revoke_credential_endpoint` | Revoke Credential Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/integrations/cursors` | JWT | users.read | `api.v1.integrations.sync_cursors_list` | Sync Cursors List | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| PUT | `/api/v1/integrations/cursors` | JWT | crm.manage | `api.v1.integrations.sync_cursors_upsert` | Sync Cursors Upsert | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/integrations/leads` | Firma / credencial propia | — | `api.v1.capture.capture_integration_lead` | Capture Integration Lead | Integración externa con credencial acotada | sin prueba HTTP | Corregido | OPS-P1-02 |
| GET | `/api/v1/integrations/mappings` | JWT | users.read | `api.v1.integrations.external_mappings_list` | External Mappings List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/integrations/mappings` | JWT | crm.manage | `api.v1.integrations.external_mappings_upsert` | External Mappings Upsert | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/integrations/mappings/{mapping_id}/resolve` | JWT | crm.manage | `api.v1.integrations.external_mappings_resolve` | External Mappings Resolve | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/integrations/webhook-routes` | JWT | users.read | `api.v1.integrations.webhook_routes_list` | Webhook Routes List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/integrations/webhook-routes` | JWT | crm.manage | `api.v1.integrations.webhook_routes_create` | Webhook Routes Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/integrations/webhook-routes/{route_id}/deactivate` | JWT | crm.manage | `api.v1.integrations.webhook_routes_deactivate` | Webhook Routes Deactivate | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/leads` | JWT | users.read | `api.v1.leads.list_endpoint` | List Endpoint | CRM | 200 | Correctamente implementado |  |
| GET | `/api/v1/leads/{lead_id}` | JWT | users.read | `api.v1.leads.retrieve` | Retrieve | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/leads/{lead_id}` | JWT | crm.manage | `api.v1.leads.update` | Update | CRM | 200, 403, 404, 409, 422 | Correctamente implementado |  |
| GET | `/api/v1/leads/{lead_id}/activity` | JWT | audit.read | `api.v1.leads.activity` | Activity | CRM | 200, 403, 404 | Correctamente implementado |  |
| POST | `/api/v1/leads/{lead_id}/human-review` | JWT | crm.manage | `api.v1.leads.request_lead_human_review` | Request Lead Human Review | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/leads/{lead_id}/score-explanation` | JWT | users.read | `api.v1.leads.score_explanation` | Score Explanation | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/mcp` | Firma / credencial propia | — | `api.v1.mcp.mcp_jsonrpc_endpoint` | Mcp Jsonrpc Endpoint | CRM, Cliente MCP externo | 200, 401, 403 | Corregido | OPS-P1-02 |
| GET | `/api/v1/mcp-clients` | JWT | users.read | `api.v1.mcp_clients.list_remote_mcp_servers_endpoint` | List Remote Mcp Servers Endpoint | CRM, Cliente MCP externo | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/mcp-clients` | JWT | crm.manage | `api.v1.mcp_clients.register_remote_mcp_server_endpoint` | Register Remote Mcp Server Endpoint | CRM, Cliente MCP externo | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/mcp-clients/{server_id}/discover` | JWT | crm.manage | `api.v1.mcp_clients.discover_remote_mcp_tools_endpoint` | Discover Remote Mcp Tools Endpoint | Cliente MCP externo | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/mcp-clients/{server_id}/invoke` | JWT | crm.manage | `api.v1.mcp_clients.invoke_remote_mcp_tool_endpoint` | Invoke Remote Mcp Tool Endpoint | Cliente MCP externo | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/mcp-clients/{server_id}/revoke` | JWT | crm.manage | `api.v1.mcp_clients.revoke_remote_mcp_server_endpoint` | Revoke Remote Mcp Server Endpoint | CRM, Cliente MCP externo | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/notifications/external` | JWT | crm.manage | `api.v1.ai_extensions.notification_enqueue` | Notification Enqueue | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/notifications/external/{delivery_id}/receipt` | JWT | crm.manage | `api.v1.ai_extensions.notification_receipt` | Notification Receipt | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/ai-policy` | JWT | users.read | `api.v1.operational.ai_policy_read` | Ai Policy Read | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| PUT | `/api/v1/operational/ai-policy` | JWT | crm.manage, users.read | `api.v1.operational.ai_policy_update` | Ai Policy Update | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/audit-events` | JWT | audit.read | `api.v1.operational.audit_events` | Audit Events | CRM | 200, 401, 403 | Correctamente implementado |  |
| GET | `/api/v1/operational/clientes` | JWT | users.read | `api.v1.operational.clientes` | Clientes | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/conversaciones` | JWT | users.read | `api.v1.operational.conversaciones` | Conversaciones | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/ejecutivos` | JWT | users.read | `api.v1.operational.ejecutivos` | Ejecutivos | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/inventario-vehiculos` | JWT | users.read | `api.v1.operational.inventario_vehiculos` | Inventario Vehiculos | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/leads` | JWT | users.read | `api.v1.operational.leads` | Leads | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/log-limpiezas` | JWT | audit.read | `api.v1.operational.log_limpiezas` | Log Limpiezas | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/log-limpiezas/verify-chain` | JWT | audit.read | `api.v1.operational.log_limpiezas_verify_chain` | Log Limpiezas Verify Chain | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/mensajes-dashboard` | JWT | users.read | `api.v1.operational.mensajes_dashboard` | Mensajes Dashboard | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/privacy-cases` | JWT | audit.read | `api.v1.operational.privacy_cases` | Privacy Cases | CRM | 200, 401, 403 | Correctamente implementado |  |
| POST | `/api/v1/operational/privacy-cases` | JWT | audit.read, crm.manage | `api.v1.operational.create_privacy_case_endpoint` | Create Privacy Case Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/operational/privacy-cases/{case_id}` | JWT | audit.read, crm.manage | `api.v1.operational.change_privacy_case` | Change Privacy Case | CRM | 200, 403, 404, 409, 422 | Correctamente implementado |  |
| POST | `/api/v1/operational/privacy-cases/{case_id}/erase` | JWT | audit.read, crm.manage | `api.v1.operational.erase_privacy_case` | Erase Privacy Case | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/operational/privacy-cases/{case_id}/export` | JWT | audit.read, crm.manage | `api.v1.operational.export_privacy_case` | Export Privacy Case | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/operational/privacy-cases/{case_id}/rectify` | JWT | audit.read, crm.manage | `api.v1.operational.rectify_privacy_case_endpoint` | Rectify Privacy Case Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/operational/privacy-cases/{case_id}/restrict` | JWT | audit.read, crm.manage | `api.v1.operational.restrict_privacy_case_endpoint` | Restrict Privacy Case Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/retention-policy` | JWT | audit.read | `api.v1.operational.retention_policy_read` | Retention Policy Read | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| PUT | `/api/v1/operational/retention-policy` | JWT | audit.read, crm.manage | `api.v1.operational.retention_policy_update` | Retention Policy Update | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/operational/retention/sweep` | JWT | audit.read, crm.manage | `api.v1.operational.retention_sweep` | Retention Sweep | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/operational/security-incidents` | JWT | audit.read | `api.v1.operational.security_incidents_list` | Security Incidents List | — | sin prueba HTTP | Funcional con oportunidades de mejora | abierto OPS-P2-09 |
| POST | `/api/v1/operational/security-incidents` | JWT | audit.read, crm.manage | `api.v1.operational.security_incidents_create` | Security Incidents Create | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| PATCH | `/api/v1/operational/security-incidents/{incident_id}` | JWT | audit.read, crm.manage | `api.v1.operational.security_incidents_update` | Security Incidents Update | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/solicitudes-derechos` | JWT | audit.read | `api.v1.operational.solicitudes_derechos` | Solicitudes Derechos | — | 403 | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/subprocessors` | JWT | audit.read | `api.v1.operational.subprocessors_list` | Subprocessors List | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| PUT | `/api/v1/operational/subprocessors/{provider_key}` | JWT | audit.read, crm.manage | `api.v1.operational.subprocessor_approve` | Subprocessor Approve | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/opportunities` | JWT | users.read | `api.v1.opportunities.opportunities_list` | Opportunities List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/opportunities` | JWT | crm.manage | `api.v1.opportunities.opportunities_create` | Opportunities Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/opportunities/stages` | JWT | users.read | `api.v1.opportunities.stages_list` | Stages List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/opportunities/stages` | JWT | crm.manage | `api.v1.opportunities.stages_create` | Stages Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/opportunities/{opportunity_id}` | JWT | users.read | `api.v1.opportunities.opportunities_get` | Opportunities Get | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/opportunities/{opportunity_id}` | JWT | crm.manage | `api.v1.opportunities.opportunities_update` | Opportunities Update | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/opportunities/{opportunity_id}/activities` | JWT | crm.manage | `api.v1.opportunities.opportunities_add_activity` | Opportunities Add Activity | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/public/channels/unsubscribe/{token}` | Firma / credencial propia | — | `api.v1.campaigns.public_channels_unsubscribe` | Public Channels Unsubscribe | Enlace de baja en mensajes salientes | sin prueba HTTP | Corregido | OPS-P1-02 |
| GET | `/api/v1/public/webchat/{widget_key}/messages` | Firma / credencial propia | — | `api.v1.webchat.public_webchat_list_messages` | Public Webchat List Messages | Widget en sitio del cliente | sin prueba HTTP | Corregido; mejora pendiente | OPS-P1-04 · abierto P3-04 |
| POST | `/api/v1/public/webchat/{widget_key}/messages` | Firma / credencial propia | — | `api.v1.webchat.public_webchat_post_message` | Public Webchat Post Message | Widget en sitio del cliente | sin prueba HTTP | Corregido; mejora pendiente | OPS-P1-04, P1-02 · abierto P3-04 |
| POST | `/api/v1/public/webchat/{widget_key}/sessions` | Firma / credencial propia | — | `api.v1.webchat.public_webchat_create_session` | Public Webchat Create Session | Widget en sitio del cliente | 403 | Corregido; mejora pendiente | OPS-P1-04, P1-02 · abierto P3-04 |
| POST | `/api/v1/public/webhooks/commerce/mercadopago` | Firma / credencial propia | — | `api.v1.commerce.mercadopago_commerce_webhook_endpoint` | Mercadopago Commerce Webhook Endpoint | Proveedor externo (Meta/Shopify/Mercado Pago/Twilio) | 200, 400, 401 | Corregido; mejora pendiente | OPS-P1-01, P2-01 · abierto P3-01 |
| POST | `/api/v1/public/webhooks/commerce/shopify` | Firma / credencial propia | — | `api.v1.commerce.shopify_commerce_webhook_endpoint` | Shopify Commerce Webhook Endpoint | Proveedor externo (Meta/Shopify/Mercado Pago/Twilio) | 200, 400, 401 | Corregido | OPS-P1-01, P2-01 |
| GET | `/api/v1/public/webhooks/meta/{channel}` | Firma / credencial propia | — | `api.v1.integrations.public_meta_webhook_challenge` | Public Meta Webhook Challenge | Proveedor externo (Meta/Shopify/Mercado Pago/Twilio) | 200, 403 | Correctamente implementado |  |
| POST | `/api/v1/public/webhooks/meta/{channel}` | Firma / credencial propia | — | `api.v1.integrations.public_meta_webhook_ingest` | Public Meta Webhook Ingest | Proveedor externo (Meta/Shopify/Mercado Pago/Twilio) | 200, 400, 401 | Corregido | OPS-P2-01, P1-02 |
| POST | `/api/v1/public/webhooks/voice/twilio` | Firma / credencial propia | — | `api.v1.voice.twilio_voice_webhook_endpoint` | Twilio Voice Webhook Endpoint | Proveedor externo (Meta/Shopify/Mercado Pago/Twilio) | 200, 400, 401, 422 | Corregido; parcialmente implementado | OPS-P1-01, P2-01 · abierto P3-02 |
| POST | `/api/v1/scheduling/appointments` | JWT | crm.manage | `api.v1.post_v1.scheduling_confirm` | Scheduling Confirm | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/scheduling/appointments/{appointment_id}/cancel` | JWT | crm.manage | `api.v1.post_v1.scheduling_cancel` | Scheduling Cancel | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/scheduling/simulate` | JWT | users.read | `api.v1.post_v1.scheduling_simulate` | Scheduling Simulate | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/templates` | JWT | crm.manage | `api.v1.campaigns.templates_create` | Templates Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/tool-invocations` | JWT | users.read | `api.v1.tools.list_tool_invocations_endpoint` | List Tool Invocations Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/tool-invocations` | JWT | crm.manage | `api.v1.tools.invoke_tool_endpoint` | Invoke Tool Endpoint | CRM | 403 | Correctamente implementado |  |
| GET | `/api/v1/tools` | JWT | users.read | `api.v1.tools.list_tools_endpoint` | List Tools Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/tools` | JWT | crm.manage | `api.v1.tools.create_tool_endpoint` | Create Tool Endpoint | CRM | 403 | Correctamente implementado |  |
| PATCH | `/api/v1/tools/{tool_id}` | JWT | crm.manage | `api.v1.tools.update_tool_endpoint` | Update Tool Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/voice/calls` | JWT | users.read | `api.v1.voice.list_voice_calls_endpoint` | List Voice Calls Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/voice/calls` | JWT | crm.manage | `api.v1.voice.start_voice_call_endpoint` | Start Voice Call Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/voice/calls/{call_id}` | JWT | users.read | `api.v1.voice.get_voice_call_endpoint` | Get Voice Call Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/voice/calls/{call_id}/complete` | JWT | crm.manage | `api.v1.voice.complete_voice_call_endpoint` | Complete Voice Call Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/voice/calls/{call_id}/segments` | JWT | crm.manage | `api.v1.voice.append_voice_segment_endpoint` | Append Voice Segment Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/voice/calls/{call_id}/transfer` | JWT | crm.manage | `api.v1.voice.transfer_voice_call_endpoint` | Transfer Voice Call Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| WS | `/api/v1/voice/media-stream/{call_id}` | Firma / credencial propia | — | `api.v1.voice.twilio_media_stream_websocket` | Media stream de voz | Proveedor de voz (media stream) | 101 | Corregido; mejora pendiente | OPS-P1-05 · abierto P2-08 |
| GET | `/api/v1/webchat/widgets` | JWT | users.read | `api.v1.webchat.list_widgets_endpoint` | List Widgets Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/webchat/widgets` | JWT | crm.manage | `api.v1.webchat.create_widget_endpoint` | Create Widget Endpoint | CRM | 403 | Correctamente implementado |  |
| PATCH | `/api/v1/webchat/widgets/{widget_id}` | JWT | crm.manage | `api.v1.webchat.update_widget_endpoint` | Update Widget Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/webhooks/deliveries/{delivery_id}/attempt` | JWT | crm.manage | `api.v1.post_v1.webhooks_attempt` | Webhooks Attempt | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/webhooks/subscriptions` | JWT | crm.manage | `api.v1.post_v1.webhooks_create` | Webhooks Create | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/webhooks/subscriptions/{subscription_id}/deliveries` | JWT | crm.manage | `api.v1.post_v1.webhooks_enqueue` | Webhooks Enqueue | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/workflow-runs` | JWT | users.read | `api.v1.workflows.list_workflow_runs_endpoint` | List Workflow Runs Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/workflow-runs/{run_id}` | JWT | users.read | `api.v1.workflows.get_workflow_run_endpoint` | Get Workflow Run Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/workflow-runs/{run_id}/cancel` | JWT | crm.manage | `api.v1.workflows.cancel_workflow_run_endpoint` | Cancel Workflow Run Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/workflows` | JWT | users.read | `api.v1.workflows.list_workflows_endpoint` | List Workflows Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/workflows` | JWT | crm.manage | `api.v1.workflows.create_workflow_endpoint` | Create Workflow Endpoint | CRM | 201, 403 | Correctamente implementado |  |
| POST | `/api/v1/workflows/process-tick` | JWT | crm.manage | `api.v1.workflows.process_workflows_tick_endpoint` | Process Workflows Tick Endpoint | CRM | 403 | Correctamente implementado |  |
| GET | `/api/v1/workflows/templates` | JWT | users.read | `api.v1.workflows.workflow_templates_endpoint` | Workflow Templates Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/workflows/{workflow_id}` | JWT | users.read | `api.v1.workflows.get_workflow_endpoint` | Get Workflow Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/workflows/{workflow_id}/draft` | JWT | crm.manage | `api.v1.workflows.update_workflow_draft_endpoint` | Update Workflow Draft Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/workflows/{workflow_id}/publish` | JWT | crm.manage | `api.v1.workflows.publish_workflow_endpoint` | Publish Workflow Endpoint | CRM | 422 | Corregido | OPS-P1-03 |
| GET | `/api/v1/workflows/{workflow_id}/revisions` | JWT | users.read | `api.v1.workflows.list_workflow_revisions_endpoint` | List Workflow Revisions Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/workflows/{workflow_id}/simulate` | JWT | crm.manage | `api.v1.workflows.simulate_workflow_endpoint` | Simulate Workflow Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/workflows/{workflow_id}/validate` | JWT | crm.manage | `api.v1.workflows.validate_workflow_endpoint` | Validate Workflow Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/health` | Ninguna | — | `main.health` | Health | Orquestador / Compose | sin prueba HTTP | Correctamente implementado |  |
| GET | `/healthz` | Ninguna | — | `main.healthz` | Healthz | Orquestador / Compose | 200 | Correctamente implementado |  |
| POST | `/internal/migrations/run-all` | X-Internal-Token | — | `api.internal.migrations.run_all` | Run All | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/internal/tenants/provision` | X-Internal-Token | — | `api.internal.tenants.provision` | Provision | auth | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/activate` | X-Internal-Token | — | `api.internal.tenants.activate` | Activate | auth | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/agents/resolve` | X-Internal-Token | — | `api.internal.context.resolve_active_agent_endpoint` | Resolve Active Agent Endpoint | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/ai-policy` | X-Internal-Token | — | `api.internal.context.get_ai_policy_internal` | Get Ai Policy Internal | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/ai-usage` | X-Internal-Token | — | `api.internal.context.record_ai_usage_internal` | Record Ai Usage Internal | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/conversations/{conversation_id}/memory` | X-Internal-Token | — | `api.internal.context.conversation_memory_endpoint` | Conversation Memory Endpoint | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/conversations/{conversation_id}/traces` | X-Internal-Token | — | `api.internal.context.traces_for_conversation` | Traces For Conversation | agent-core | sin prueba HTTP | Funcional con oportunidades de mejora | abierto OPS-P2-09 |
| GET | `/internal/tenants/{tenant_id}/context/documents` | X-Internal-Token | — | `api.internal.context.list_documents` | List Documents | agent-core, auth | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/documents` | X-Internal-Token | — | `api.internal.context.create_document` | Create Document | agent-core, auth | sin prueba HTTP | Correctamente implementado |  |
| DELETE | `/internal/tenants/{tenant_id}/context/documents/{document_id}` | X-Internal-Token | — | `api.internal.context.delete_document` | Delete Document | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/documents/{document_id}` | X-Internal-Token | — | `api.internal.context.get_document` | Get Document | agent-core | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/internal/tenants/{tenant_id}/context/documents/{document_id}` | X-Internal-Token | — | `api.internal.context.patch_document` | Patch Document | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/proposals` | X-Internal-Token | — | `api.internal.context.create_proposal_internal` | Create Proposal Internal | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/retrieve` | X-Internal-Token | — | `api.internal.context.retrieve` | Retrieve | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/rules` | X-Internal-Token | — | `api.internal.context.rules_list` | Rules List | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/rules` | X-Internal-Token | — | `api.internal.context.rules_create` | Rules Create | agent-core | sin prueba HTTP | Correctamente implementado |  |
| DELETE | `/internal/tenants/{tenant_id}/context/rules/{rule_id}` | X-Internal-Token | — | `api.internal.context.rules_delete` | Rules Delete | agent-core | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/internal/tenants/{tenant_id}/context/rules/{rule_id}` | X-Internal-Token | — | `api.internal.context.rules_patch` | Rules Patch | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/setup-sessions` | X-Internal-Token | — | `api.internal.context.setup_create` | Setup Create | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/setup-sessions/{session_id}/generate-context` | X-Internal-Token | — | `api.internal.context.setup_generate` | Setup Generate | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/setup-sessions/{session_id}/messages` | X-Internal-Token | — | `api.internal.context.setup_message` | Setup Message | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/status` | X-Internal-Token | — | `api.internal.context.get_status` | Get Status | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/traces` | X-Internal-Token | — | `api.internal.context.traces_create` | Traces Create | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/traces/{trace_id}` | X-Internal-Token | — | `api.internal.context.traces_get` | Traces Get | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/demo-seed` | X-Internal-Token | — | `api.internal.tenants.seed_demo_data` | Seed Demo Data | auth | 200 | Correctamente implementado |  |
| DELETE | `/internal/tenants/{tenant_id}/purge` | X-Internal-Token | — | `api.internal.tenants.purge_tenant` | Purge Tenant | auth | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/rotate-ingest-key` | X-Internal-Token | — | `api.internal.tenants.rotate_key` | Rotate Key | auth | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/runtime` | X-Internal-Token | — | `api.internal.tenants.get_runtime` | Get Runtime | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/suspend` | X-Internal-Token | — | `api.internal.tenants.suspend` | Suspend | auth | sin prueba HTTP | Correctamente implementado |  |
| GET | `/readyz` | Ninguna | — | `main.readyz` | Readyz | Orquestador / Compose / agent-core | sin prueba HTTP | Correctamente implementado | doc corregida OPS-P2-06 |
| POST | `/turns/claim` | Ingest / Baileys | — | `api.ingest.turns.claim` |  | — | 200, 401, 403, 422 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/enqueue` | Ingest / Baileys | — | `api.ingest.turns.enqueue` |  | — | 202, 422 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/next` | Ingest / Baileys | — | `api.ingest.turns.next_job` |  | — | 200, 401 | Sin consumidores identificados en el repositorio |  |
| GET | `/turns/{turn_id}` | Ingest / Baileys | — | `api.ingest.turns.read` |  | — | 200 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/begin-send` | Ingest / Baileys | — | `api.ingest.turns.begin_send` |  | — | 200 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/complete` | Ingest / Baileys | — | `api.ingest.turns.complete` |  | — | 200 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/prepare` | Ingest / Baileys | — | `api.ingest.turns.prepare` |  | — | 200, 409 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/reconcile` | Ingest / Baileys | — | `api.ingest.turns.reconcile` |  | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/release` | Ingest / Baileys | — | `api.ingest.turns.release` |  | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/retry` | Ingest / Baileys | — | `api.ingest.turns.retry_job` |  | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |

## 5. Integraciones

Mapa de comunicación del servicio operacional con el resto de KronFlow, verificado contra el código y contra el stack Compose desechable `kronflow-smoke-d`.

### Mapa general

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

### Contratos por consumidor

| Consumidor | Autenticación | Rutas | Verificación |
| --- | --- | --- | --- |
| CRM Web App (`frontend/app`) | `Authorization: Bearer` vía `auth.interceptor.ts`; permisos `users.read`, `crm.manage`, `agents.create`, `audit.read` | 90 llamadas, 78 operaciones distintas | Cada URL construida con `OPERATIONAL_API_BASE_URL` se cruzó contra el OpenAPI real: 0 sin match |
| `auth` | `X-Internal-Token` | `provision`, `suspend`, `activate`, `rotate-ingest-key`, `runtime`, `demo-seed`, `purge` | 7 rutas, todas presentes; smoke estándar (onboarding → aprovisionamiento → lectura) |
| `agent-core` | `X-Internal-Token` | 18 rutas de contexto, reglas, trazas, agentes y política IA | 18 rutas, todas presentes; `agent-core /ready` sano en el smoke |
| `baileys-services` | `X-Baileys-Token` + `X-KronFlow-Tenant` (acepta `X-Flowkron-Tenant`) | mensajes, recibos, turnos (`turns/{id}/{acción}`), consentimiento, clientes | Rutas cruzadas contra el OpenAPI; `baileys-services` sano en el stack |
| Webhooks entrantes | HMAC por ruta (`PublicChannelWebhookRoute.app_secret`) | Meta, Shopify, Mercado Pago, Twilio | Pruebas de firma existentes + nuevas de JSON inválido (`400`) y límite (`413`) |
| Webchat embebido | `allowed_origins` del widget + token de sesión con hash | `sessions`, `messages` | Preflight real desde `https://shop.example` → `204` sin credenciales; `/api/v1/leads` mantiene la allowlist |
| Integraciones y MCP | credencial acotada `X-KronFlow-Key` (acepta `X-Flowkron-Key`) + `Idempotency-Key` | `/integrations/leads`, `/mcp`, WebSocket de voz | Pruebas existentes de MCP/voz; credencial del WebSocket redactada en logs (verificado en el contenedor) |

### Flujo: publicar un workflow (trazabilidad de punta a punta)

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

### Flujo: adjuntos privados y retención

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

### Compatibilidad del renombrado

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

### Resiliencia entre servicios

- **Llamadas salientes del worker:** cada envío pasa por `action_outbox_jobs` con lease, `claim_token` comparado en tiempo constante, reintentos acotados y `definitely_not_sent` para errores previos al envío; sin circuit breaker (no justificado: el outbox ya absorbe caídas del destino).
- **Timeouts:** `WORKER_HTTP_TIMEOUT_SECONDS` (15 s) para HTTP saliente; `statement_timeout` en pruebas.
- **Correlación:** `X-Request-ID`/`X-Correlation-ID` validados; la correlación se guarda en los eventos de auditoría (`audit_correlation`).
- **Fallos parciales:** `auth` traduce errores del operacional a `502` sin filtrar el host interno (prueba en `backend/auth`); `/readyz` → `503` saca la instancia de rotación.

## 6. Pruebas

Fecha: 2026-12-10. Todos los resultados provienen de ejecuciones reales en esta máquina (Windows 11, Python 3.13 local, PostgreSQL 18 desechable por clase de prueba, Docker Desktop). Ningún envío real de correo, WhatsApp ni webhooks: el stack usa `.env.example` y datos sintéticos.

### Comandos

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

### Resultados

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

#### E2E contra `kronflow-smoke-d`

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

#### Cobertura HTTP por ruta

La suite final ejercitó **48 de 240 operaciones** por HTTP/WebSocket, con códigos 101, 200, 201, 202, 400, 401, 403, 404, 409, 422 y 429. La mayoría de los módulos prueba la lógica llamando a los servicios directamente, por lo que esta cifra no mide la cobertura funcional total; [ENDPOINTS.md](#4-endpoints) indica por fila qué rutas tienen prueba HTTP.

### Revocación JWT entre servicios (posterior al primer push)

CI falló en `compose-startup (demo, compose.demo.yaml)` sobre el commit de `auth`: tras suspender y reactivar el workspace, `operational` rechazaba con 401 un token que el smoke esperaba válido. La investigación en la pila local mostró que el fallo de fondo era el contrario: los servicios no veían la revocación (`operational` leía otra base Redis y `agent-core` no tenía cliente Redis). Corregido (OPS-P0-02) y verificado:

| Verificación | Resultado |
| --- | --- |
| `compose.demo.yaml` sin `.env` (igual que CI) + `smoke.py` | OK: token previo a la suspensión → 401 en `auth`, `operational` y `agent-core`; login durante la suspensión sin workspace → 401 en servicios; reactivación y nuevo login → 2xx |
| `compose.yaml` sin `.env` + `smoke.py --standard` | OK |
| `operational`: módulos con revocación/Redis (5) | 34 pruebas OK (incluye la nueva `RevocationRedisTests`) |
| `agent-core` | 66 passed (incluye la prueba que exige el paquete `redis`) |

### Errores detectados durante el trabajo y su corrección

| Error | Causa | Corrección |
| --- | --- | --- |
| `test_audit_event_feed` falló en la suite final | Regresión introducida por la validación de `X-Correlation-ID`: un valor inválido se reemplazaba por el `request_id` (UUID) y los eventos de auditoría quedaban correlacionados con él, en vez de usar su propio `event_id` | La correlación de auditoría vuelve a derivarse del valor recibido; la cabecera de respuesta sigue siendo segura. Módulo re-ejecutado: OK |
| `test_turn_jobs.test_prepared_turn_survives_termination_of_the_worker_process` falló | Timeout de 15 s esperando a un proceso hijo mientras corrían en paralelo el build de Docker, el navegador y otras suites; no toca código modificado | Re-ejecución aislada: 13/13 OK. Se registra como prueba sensible a la carga |
| `WebchatCorsTests` detectó `Access-Control-Allow-Credentials: true` junto al origen reflejado | El `CORSMiddleware` global añade esa cabecera a todas las respuestas | `PublicWebchatCorsMiddleware` la elimina en las rutas del webchat |
| `git mv` del directorio falló con "Permission denied" | Procesos de VS Code (servidor de lenguaje Python) del usuario mantenían abiertos `app/` y `tests/` | Se movió cada archivo versionado con `git mv` individual; no se detuvieron procesos del usuario |
| `.env.example` dejaba `ATTACHMENT_STORAGE_DIR=` vacío | Copiado a `.env.local`, anulaba la ruta de la imagen y la subida fallaría como no-root | Línea comentada; Compose standalone con volumen propio |
| `auth` mostró 20 errores en una ejecución | La ejecución local se lanzó sin `JWT_PRIVATE_KEY_PATH`/`JWT_PUBLIC_KEY_PATH` (no existe `.env` en `backend/auth`; CI los exporta) | Re-ejecución con las mismas variables que CI: 101/101 |
| El primer E2E falló en `signup/complete` y luego recibió 429 | Error del script (tomaba el último token del log) y throttling de registro de `auth` (comportamiento correcto) | El script espera un token nuevo y reutiliza la cuenta sintética ya creada |

### Validaciones pendientes

- Suite operational completa después de la corrección de correlación (solo se re-ejecutaron los módulos afectados y la suite de auditoría).
- Pruebas de carga y latencia (P50/P95/P99): no se ejecutaron; no se reportan mejoras medidas.
- Webchat embebido en una página real servida desde otro origen (solo se verificó el preflight y las cabeceras).
- gitleaks en modo `git` sobre la historia tras el commit (se ejecuta en CI).
- Integración con sandboxes reales de Mercado Pago y Twilio (OPS-P3-01/P3-02).

## 7. Mejoras y propuestas

Mejoras aplicadas en esta auditoría, con su motivo y los archivos tocados. No se reporta ninguna métrica de rendimiento que no se haya medido: el cambio de event loop (OPS-P2-01) se justifica por diseño (llamadas síncronas a PostgreSQL dentro de corutinas) y no por un benchmark.

### Seguridad y privacidad

| Mejora | Beneficio | Archivos |
| --- | --- | --- |
| Volumen compartido de adjuntos (`/var/lib/kronflow/attachments`) | Los adjuntos sobreviven a la recreación del contenedor y los barridos de retención/borrado del worker eliminan los archivos reales (antes quedaban residuos de datos personales) | `Dockerfile`, `deploy/compose/backend.yml` |
| Límite de 1 MiB en rutas no autenticadas, con o sin `Content-Length` | Un cliente anónimo ya no puede forzar lecturas de cuerpos arbitrarios a memoria | `app/core/admission.py`, `app/main.py` |
| Rate limit de formularios públicos (`PUBLIC_FORM_RATE_LIMIT_PER_MINUTE`) | Evita la creación masiva de leads y contactos falsos | `app/api/v1/capture.py`, `app/core/config.py` |
| Redacción de `api_key=`, `token=`, `ingest_key=`, `signature=` en logs | La credencial del WebSocket de media ya no queda en logs | `app/core/logging_filters.py` |
| Imagen sin privilegios (uid 10001) y directorio de adjuntos `0700` | Menor impacto ante una ejecución remota | `Dockerfile` |
| CORS del webchat sin credenciales y aislado por prefijo | El widget funciona en sitios de clientes sin abrir la API del dashboard a esos orígenes | `app/core/webchat_cors.py` |
| Validación de `X-Request-ID`/`X-Correlation-ID` | Sin reflejo de valores arbitrarios en cabeceras y logs | `app/core/contracts.py` |
| `.kronflow_attachments/` en `.gitignore` y `.dockerignore` | Adjuntos locales no se versionan ni se copian a imágenes | `.gitignore`, `.dockerignore` |

### Contrato y experiencia de usuario

| Mejora | Beneficio | Archivos |
| --- | --- | --- |
| Detalles estructurados → `detail` legible + `errors[]` | El Studio de workflows muestra cada hallazgo del compilador en lugar de un repr de Python; `error_code` estable | `app/core/contracts.py`, `frontend/app/src/app/domains/leads/domain/workflow-error.ts`, `workflows-page.component.ts` |
| Handler de último recurso | Todo `500` usa el sobre estándar con `request_id`, sin texto interno, y se correlaciona en logs | `app/core/contracts.py`, `app/main.py` |
| `400` ante JSON inválido en los cuatro webhooks firmados | Los proveedores reciben un error accionable; no se generan `500` ruidosos | `app/core/payloads.py`, `commerce.py`, `voice.py`, `integrations.py` |
| Se conservan las cabeceras de `HTTPException` | `Retry-After` llega a los clientes en los `429` | `app/core/contracts.py` |

### Operación y despliegue

| Mejora | Beneficio | Archivos |
| --- | --- | --- |
| Renombrado a `operational` con alias heredados | Nombre coherente con `auth`; los `.env` privados siguen funcionando hasta 2027-01-31 | carpeta, Compose, docs |
| `HEALTHCHECK /readyz`, `exec` y apagado ordenado de 30 s | Docker detecta instancias sin base de datos; SIGTERM drena peticiones en curso | `Dockerfile` |
| Healthcheck deshabilitado en el worker | El worker no se marca como *unhealthy* por heredar el healthcheck HTTP de la imagen | `deploy/compose/backend.yml` |
| `TENANT_MIGRATION_VERSION=tenant_schema_v22` en `.env.example` | El registro de migraciones refleja la versión aplicada | `.env.example` |
| Procedimiento de actualización (`--remove-orphans`, copia de adjuntos) | Evita puertos ocupados por contenedores con el nombre anterior y pérdida de adjuntos | `CHANGELOG.md`, `deploy/README.md` |

### Rendimiento

- **Event loop (OPS-P2-01):** los webhooks de Meta, Shopify, Mercado Pago y Twilio y la subida de adjuntos ejecutaban SQLAlchemy síncrono dentro de `async def`, bloqueando todas las demás peticiones del proceso mientras duraba la transacción. Ahora se ejecutan en el threadpool de Starlette. No se midió latencia antes/después: el beneficio es estructural y la prueba de carga queda pendiente junto con OPS-P2-08.
- **Sin cambios de consultas:** la revisión de listados no encontró colecciones globales sin paginar; los listados sin `limit` están acotados por entidad (OPS-P2-09, Presentar).

### Oportunidades futuras

Ver los elementos `Por hacer` y `Presentar` de [ROADMAP.md](#3-plan-de-corrección-y-estado): WebSocket de media fuera del event loop, paginación opcional de listados por entidad, `stub` deshabilitado en producción, verificación contra las APIs reales de Mercado Pago y Twilio, validación del origen en el preflight del webchat y traducción de los hallazgos del compilador.
