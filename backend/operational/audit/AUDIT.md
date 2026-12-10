# AUDIT — `backend/operational` (antes `backend/operational-service`)

Auditoría integral del microservicio CRM/operaciones de KronFlow y de lo que depende de él: CRM Web App (`frontend/app`), `auth` (aprovisionamiento por `/internal/tenants/*`), `agent-core` (contexto RAG por `/internal/*`), `baileys-services` (ingesta WhatsApp), `mail-service` y `baileys-services` como destinos del worker, y el despliegue Compose. Fecha: 2026-12-10. Commit base: `374e560`.

Las afirmaciones de este documento se contrastaron con el código, con la suite automatizada contra PostgreSQL 18 desechable y con un stack Compose desechable (`kronflow-smoke-d`, `.env.example`). Las evidencias completas están en [TEST_REPORT.md](TEST_REPORT.md).

## 1. Responsabilidad y arquitectura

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

## 2. Hallazgos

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

### Verificado sin hallazgos

- **BOLA/IDOR:** todos los recursos se leen dentro del schema del tenant del token; un ID de otro tenant no existe en ese schema (`schema_translate_map`).
- **Webhooks:** Meta, Shopify, Mercado Pago y Twilio verifican HMAC con `hmac.compare_digest` antes de tocar datos; deduplicación por ID externo del evento.
- **Webchat:** `Origin` contra `allowed_origins` del widget, tokens de sesión guardados como hash SHA-256, sesión ligada al origen, rate limit por widget e IP.
- **Webhooks salientes:** guard SSRF con resolución DNS, `allow_redirects=False`, firma HMAC.
- **Internos:** `X-Internal-Token` con comparación de tiempo constante; Angular no invoca `/internal/*` (verificado por búsqueda).
- **Compatibilidad del renombrado:** se aceptan `X-Flowkron-Key`, `X-Flowkron-Tenant`, issuer/audiencia `flowkron*` y el prefijo Redis heredado; los webhooks salientes envían `X-KronFlow-*` y, durante la ventana, también `X-Flowkron-*` para no romper receptores externos (excepción deliberada a "nunca emitir", documentada en el código).
- **Salud:** `/readyz` responde `503` si PostgreSQL falla (el README decía lo contrario).

## 3. Estado final

Los diez hallazgos P0/P1 y siete de los P2 quedaron resueltos, con pruebas de regresión. Los pendientes (P2-08..10, P3) se registran en [ROADMAP.md](ROADMAP.md) con su motivo: dependen de decisiones de producto (stub dispatch, esquemas Twilio/Mercado Pago reales) o son mejoras sin evidencia de impacto actual.
