# ENDPOINTS — `backend/agent`

Inventario obtenido de `app.router` (32 combinaciones método-ruta, sin `/docs`, `/redoc` ni `/openapi.json`). Todas las respuestas `/api/v1/*` usan el sobre estándar y llevan `X-Request-ID`/`X-Correlation-ID` validados. Permisos: `agents.create` = `resolve_tenant`; `users.read` = `resolve_conversation_reader`; `audit.read` = `resolve_audit_reader`; "sesión" = JWT válido sin permiso específico.

Columnas "Probado": **U** pruebas unitarias/integración (`pytest`), **E** contra el contenedor real (smoke o E2E), **N** navegador.

| Método | Ruta | Auth | Consumidor | Cambio en esta auditoría | Probado |
| --- | --- | --- | --- | --- | --- |
| GET | `/health` | — | smoke, operadores | `service: "kronflow-agent"` | U E |
| GET | `/healthz` | — | compatibilidad | — | U |
| GET | `/ready` | — | Docker healthcheck, smoke | `ping` con cliente compartido; sin URL interna (P2-02) | U E |
| POST | `/api/v1/agent/messages` | `agents.create` | gateways con JWT (sin consumidor en el repo) | límites de entrada (P2-04) | U |
| POST | `/api/v1/agent/simulate` | `agents.create` | CRM simulador, smoke | sin propuestas ni uso (P1-02); límites | U E N |
| POST | `/api/v1/agent/internal/whatsapp/{tenant_id}` | `X-Baileys-Token` | `baileys` | `tenant_id ≥ 1`; helper común | U |
| POST | `/api/v1/agent/internal/tenants/{tenant_id}/messages` | `X-Internal-Token` | webchat de `operational` | **nueva** (P1-01) | U E |
| GET | `/api/v1/agent/conversations/{id}` | `users.read` | — (solo modo local) | `501` en modo delegado (P1-04) | U E |
| GET | `/api/v1/agent/conversations/{id}/messages` | `users.read` | — (solo modo local) | `501` en modo delegado | U |
| GET | `/api/v1/agent/conversations/{id}/traces` | `audit.read` | `AgentCoreService` (sin pantalla) | errores de Operational mapeados | U |
| GET | `/api/v1/agent/traces/{trace_id}` | `audit.read` | `AgentCoreService` (sin pantalla) | errores mapeados | U |
| GET | `/api/v1/agent/rules` | `agents.create` | CRM | — | U |
| POST | `/api/v1/agent/rules` | `agents.create` | CRM (corrección del simulador) | límites (nombre 160, tipo 48, contenido 2000, prioridad 0–10000) | U N |
| PATCH | `/api/v1/agent/rules/{id}` | `agents.create` | CRM | límites | U |
| DELETE | `/api/v1/agent/rules/{id}` | `agents.create` | CRM | — | U |
| GET | `/api/v1/context/status` | `agents.create` | CRM | — | U N |
| GET | `/api/v1/context/documents` | `agents.create` | CRM, smoke | — | U E N |
| POST | `/api/v1/context/documents/upload` | `agents.create` | CRM, smoke | título ≤ 220, estado `draft/active/deprecated`, prioridad acotada | U E |
| POST | `/api/v1/context/documents/upload-file` | `agents.create` | CRM | validación del formulario multipart; sin `.xlsx` (P2-05) | U |
| GET | `/api/v1/context/documents/{id}` | `agents.create` | CRM | — | U |
| PATCH | `/api/v1/context/documents/{id}` | `agents.create` | CRM (publicar) | límites y estados escribibles | U |
| DELETE | `/api/v1/context/documents/{id}` | `agents.create` | CRM | — | U |
| GET | `/api/v1/context/templates` | sesión | CRM | **requiere sesión** (P2-07) | U E |
| GET | `/api/v1/context/templates/{id}` | sesión | — | requiere sesión | U |
| GET | `/api/v1/context/templates/{id}/download` | sesión | CRM | requiere sesión | U |
| GET | `/api/v1/context/forms` | `agents.create` | — (solo modo local) | `501` en modo delegado (ya existía) | U |
| GET | `/api/v1/context/forms/submissions` | `agents.create` | — | `501` en modo delegado | U |
| GET | `/api/v1/context/forms/{id}` | `agents.create` | — | `501` en modo delegado | U |
| POST | `/api/v1/context/forms/{id}/submit` | `agents.create` | — | `501` en modo delegado | U |
| POST | `/api/v1/setup-chat/sessions` | `agents.create` | CRM asistente | objetivo ≤ 300 | U |
| POST | `/api/v1/setup-chat/sessions/{id}/messages` | `agents.create` | CRM asistente | contenido 1–4000 | U |
| POST | `/api/v1/setup-chat/sessions/{id}/generate-context` | `agents.create` | CRM asistente | — (el CRM ahora informa el borrador guardado) | U |

Totales: 32 identificadas, 32 analizadas, 32 con prueba automatizada; 8 además contra el contenedor real y 4 en navegador.

## Contrato común de errores

| Origen | Respuesta |
| --- | --- |
| Validación | `422` con `errors[]` |
| Cuerpo demasiado grande | `413` "Request body exceeds the size limit" (antes de parsear) |
| Persistencia delegada | `501` `AGENT_CORE_501_CONTEXT_PERSISTENCE_IS_DELEGATED_TO_KRONFLOW_OPERATIONAL` |
| Operational `400/403/404/409/413/422/429` | mismo estado, `detail` de texto ≤ 300 caracteres |
| Operational otro estado o JSON inválido | `502` "Operational context request failed" |
| Operational inalcanzable | `503` |
| Error no controlado | `500` `AGENT_CORE_500_INTERNAL_ERROR` con `request_id` en `meta` |
