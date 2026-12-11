# Auditoría — `backend/agent` (Runtime IA & RAG)

> Informe consolidado de la auditoría de diciembre de 2026 (antes repartido en `audit/`). Refleja el estado en el momento de la auditoría. Los nombres `auth-service`, `operational-service`, `agent-core`, `mail-service` y `baileys-services` son los anteriores a los renombrados: hoy los servicios son `auth`, `operational`, `agent`, `mail` y `baileys` (los nombres previos siguen resolviendo como alias hasta 2027-01-31).

[Resumen ejecutivo](#1-resumen-ejecutivo) · [Hallazgos](#2-hallazgos) · [Plan de corrección y estado](#3-plan-de-corrección-y-estado) · [Endpoints](#4-endpoints) · [Integraciones](#5-integraciones) · [Pruebas](#6-pruebas) · [Mejoras y propuestas](#7-mejoras-y-propuestas)

## 1. Resumen ejecutivo

Fecha: 2026-12-11.

### 1.1 Resumen

| Indicador | Valor |
| --- | --- |
| Estado inicial | Camino principal funcional (CRM, WhatsApp, contexto delegado), 66/66 pruebas. Defectos en integraciones: webchat siempre con respaldo, simulación con efectos, reglas ignoradas, errores remotos filtrados, PII en logs |
| Estado final | 15 hallazgos P1/P2/FE resueltos con pruebas; 6 P3 en **Presentar**; 91/91 pruebas; stack Compose, E2E y navegador validados |
| Endpoints identificados / analizados / probados | 32 / 32 / 32 (8 además contra el contenedor, 4 en navegador) |
| Endpoints corregidos o nuevos | 1 nueva (webchat interna); 13 corregidos: `/ready`, `/health`, `simulate`, `messages`, 2 de conversación, 3 de plantillas, `upload`, `upload-file`, `PATCH documents`, reglas `POST`/`PATCH` |
| Vulnerabilidades corregidas | Ninguna crítica. Medias/bajas: filtración de errores de Operational, URL interna en `/ready`, plantillas sin sesión, IDs de petición sin validar, entradas sin límites, PII (emails, teléfonos) en logs, imagen root |
| Microservicios relacionados | `operational`, `baileys`, `auth` (claves, Redis), `frontend/app`, `deploy/` |
| Microservicios modificados | `agent` (código, imagen, docs), `operational` (webchat + 1 prueba, URL de agente en Compose), `baileys` (URL por defecto, comentarios), `auth` (comentarios), Compose, CI |
| Componentes del frontend modificados | `AgentSimulatorPanelComponent`, `ContextUploadPanelComponent`, `BusinessContextPageComponent`, modelo `agent-core.model.ts`, nuevo `agent-errors.ts` (+ 2 specs) |
| Renombrado | `agent-core` → `agent` con alias de red hasta 2027-01-31. `flowkron` en este servicio: solo valores heredados aceptados y nunca emitidos (AGENTS.md §2.3) |

### 1.2 Mejoras

- **Funcionales:** el webchat vuelve a responder con el agente; las correcciones del simulador influyen en las respuestas generadas; la simulación no deja propuestas ni consumo.
- **UX/UI:** errores comprensibles en español sin detalles técnicos; estados de guardado; desplazamiento del chat; móvil sin desbordamiento.
- **Rendimiento:** turno simulado p50 −41 % (213.9 → 126.2 ms), p95 −39 % (320.0 → 195.3 ms) en el stack local.
- **Seguridad y privacidad:** ver §1; logs sin emails ni teléfonos verificados en el contenedor.
- **Operación:** imagen sin privilegios, apagado ordenado, readiness real.

### 1.3 Puertas de calidad

| Puerta | Resultado |
| --- | --- |
| 1 — Inventario | **Aprobado** ([ENDPOINTS.md](#4-endpoints)) |
| 2 — Integraciones | **Aprobado** ([INTEGRATIONS.md](#5-integraciones)); contratos públicos sin romper |
| 3 — Pruebas | **Aprobado**: agent 91/91, operational (afectadas) 9/9, baileys 42/42, frontend 49/49, lint y build |
| 4 — Real | **Aprobado**: smoke, E2E, alias, navegador; latencia medida antes/después |
| 5 — Seguridad | **Aprobado**: gitleaks sin fugas (árbol de `backend/agent` e historia); revisión de autenticación, tenant y PII |
| 6 — Documentación | **Aprobado**: README, ARCHITECTURE, CHANGELOG, auditoría |

### 1.4 Riesgos y acciones del operador

- **R1:** actualizar con `docker compose up --build --wait --remove-orphans`; si no, el contenedor antiguo `agent-core` sigue ocupando el puerto 8002.
- **R2:** los alias heredados y los valores `flowkron` deben retirarse el 2027-01-31 junto con los de los demás servicios.
- **R3:** la ruta con Groq no se probó con el proveedor real; el texto de reglas aumenta el prompt hasta 2000 caracteres.
- **R4:** el webchat espera 8 s; con Groq lento seguirá usando el respaldo (AGT-P3-03), ahora con log.

### 1.5 Decisiones pendientes (Presentar)

AGT-P3-01 idempotencia del handoff · P3-02 renombrar `AGENT_CORE_*` · P3-03 timeout del webchat · P3-04 IDs en logs de acceso · P3-05 caché del estado del espacio · P3-06 valor `agent-core` persistido en Operational. Detalle en [ROADMAP.md](#3-plan-de-corrección-y-estado).

## 2. Hallazgos

Fecha: 2026-12-11. Alcance: el runtime conversacional, sus consumidores (CRM `frontend/app`, `baileys`, webchat de `operational`, smoke de `deploy/`), su dependencia de `operational` (`/internal/tenants/{id}/context/*`) y la imagen Docker.

### 2.1 Método

1. Lectura completa de `app/` (rutas, orquestación, cliente de Operational, seguridad, límites, logging) y de cada consumidor en el monorepo (`git grep` de rutas, puertos y variables `AGENT_CORE_*`).
2. Línea base: `pytest` 66/66, `ruff` limpio. Cada hallazgo se reprodujo con una prueba que falla sobre el código original (las 24 primeras de `test_agent_hardening.py` se ejecutaron contra una copia del commit `dfae83d`: 24/24 fallaron) o con evidencia en el stack Compose.
3. Validación real: stack `kronflow-smoke` (`compose.demo.yaml`), `deploy/bootstrap/smoke.py`, script E2E propio, medición de latencia contra la imagen anterior y prueba en navegador del CRM.

### 2.2 Estado inicial

Servicio funcional en su camino principal (simulador del CRM, contexto delegado a Operational, WhatsApp vía `baileys`), con JWT RS256 + revocación compartida, seudonimización antes del LLM y aviso de IA. Los defectos estaban en las integraciones y los bordes:

| ID | Severidad | Hallazgo | Evidencia |
| --- | --- | --- | --- |
| AGT-P1-01 | Alta (funcional) | El webchat de Operational llamaba a `POST /api/v1/agent/messages`, que exige JWT de navegador: **todas** las respuestas de webchat eran el texto fijo de respaldo, sin ningún log | E2E: respuesta "Recibimos tu mensaje…" para cualquier pregunta; tras la corrección, respuestas reales con el horario del contexto |
| AGT-P1-02 | Alta (integridad) | La simulación del CRM creaba propuestas de IA (handoff, CRM) y registraba uso: `is_simulation` no llegaba a `_reply` ni a `_context_unavailable` | `test_simulation_never_proposes_actions` (3 casos) |
| AGT-P1-03 | Alta (funcional) | Las reglas del negocio (y las correcciones del simulador) se guardaban pero **nunca** llegaban al modelo | `test_rules_are_added_to_llm_instructions` |
| AGT-P1-04 | Media | Rutas de conversación/formularios → `500` en modo delegado (consultaban SQLite inexistente); errores no controlados sin sobre estándar ni `request_id` | `test_conversation_routes_are_not_implemented_in_delegated_mode`, `test_unhandled_errors_use_the_standard_envelope` |
| AGT-P1-05 | Media (seguridad) | Cualquier error de Operational se reenviaba con su cuerpo y estado (incluido `401` del token interno o trazas de `5xx`) | `test_operational_errors_are_mapped` (parametrizada) |
| AGT-P1-06 | Media (operación) | Renombrado `agent-core` → `agent` y restos `flowkron` | ver §4 |
| AGT-P2-01 | Media (rendimiento) | Un `httpx.Client` nuevo (TLS + TCP) por cada llamada a Operational; 3–6 llamadas por turno | benchmark §TEST_REPORT 5 |
| AGT-P2-02 | Baja (seguridad) | `/ready` publicaba `OPERATIONAL_SERVICE_URL` | `test_ready_does_not_expose_operational_url` |
| AGT-P2-03 | Baja | `X-Request-ID`/`X-Correlation-ID` reflejados sin validar (inyección en logs/cabeceras) y no propagados a Operational | `test_request_ids_are_validated_and_forwarded` |
| AGT-P2-04 | Media | Sin límites de tamaño en mensajes, reglas, títulos, prioridades ni cuerpo JSON; estado de documento libre | `test_input_bounds`, `test_upload_form_is_validated` |
| AGT-P2-05 | Baja | `.xlsx` aceptado en la configuración pero el extractor no lo soporta (documentos vacíos) | revisión de `document_extractor` |
| AGT-P2-06 | Media (operación) | Imagen como root; `uvicorn` no era PID 1 (sin apagado ordenado); healthcheck sobre `/health` | `docker inspect`, `docker compose stop` 2.7 s con cierre limpio |
| AGT-P2-07 | Baja | Plantillas accesibles sin sesión | `test_templates_require_authentication`; E2E 401/200 |
| AGT-P2-08 | Alta (privacidad) | El filtro de PII estaba en el *logger* raíz y no se aplicaba a registros propagados; `httpx` registraba en INFO URLs internas con el `conversation_id` (en WhatsApp, el teléfono) | reproducido: `getLogger("app.x").warning("… ana@example.test")` salía sin redactar; `test_logs_from_module_loggers_are_redacted_and_http_clients_are_quiet` |
| AGT-FE-01 | Media (UX) | CRM: errores con "puerto 8002", burbujas de error con 0 % de confianza, `conversation_id` fijo compartido entre pestañas, título de corrección con la respuesta del bot, guardado de regla sin confirmación ni bloqueo de doble envío, `.csv` rechazado en la UI, publicación secuencial con recargas repetidas, chat sin desplazamiento automático | specs Vitest + navegador |

### 2.3 Seguridad

- **Autenticación:** tres fronteras correctas y sin cambios de contrato — JWT RS256 (con revocación Redis compartida), `X-Baileys-Token`, y ahora `X-Internal-Token` para el webchat; tokens compartidos comparados con `hmac.compare_digest`. Las rutas internas no aparecen en OpenAPI.
- **Multi-tenant:** el tenant sale del JWT o de la ruta interna autenticada; `tenant_id` del cuerpo distinto → `403`; se exige espacio activo en Operational. No se acepta `schema_name`.
- **Datos personales:** seudonimización antes del LLM (sin cambios), redacción en logs corregida (P2-08), los logs nuevos nunca incluyen contenido de mensajes ni teléfonos.
- **Superficie:** límites de cuerpo antes de parsear, validación de entradas, sin filtración de errores de Operational ni URLs internas.
- No se encontraron vulnerabilidades críticas. No hay secretos en el diff (valores sintéticos de baja entropía en pruebas).

### 2.4 Renombrado

- `git mv backend/agent-core backend/agent`; paquete `kronflow-agent`; `APP_NAME` "KronFlow Agent"; Compose `agent` + alias `kronflow-agent` y alias heredados `agent-core`, `kronflow-agent-core`, `flowkron-agent-core` (retiro 2027-01-31, verificados desde `operational`); `AGENT_CORE_URL` por defecto `http://agent:8002` en `baileys` y Compose; CI, skills, README, ARCHITECTURE, AGENTS, CONTRIBUTING, SECURITY, `index.html`.
- **Se conservan como contrato:** prefijo `AGENT_CORE_` de códigos de error (consumido por el CRM), nombres de variables `AGENT_CORE_*`, archivos `agent-core.service.ts`/`agent-core.model.ts` del CRM (nombres internos), base local `kronflow_agent_core.db`/schema `agent_core` (no dejar datos huérfanos) y los valores `agent-core` que Operational persiste en `proposed_by`/`source` (datos históricos y filtros).
- **`flowkron`:** en este servicio solo quedan `flowkron-auth-service`, `flowkron` y `flowkron:jwt_revoked:`, que son la capa de compatibilidad "aceptar, nunca emitir" de AGENTS.md §2.3, más el alias de red. Ninguno se emite.

### 2.5 Fuera de alcance / no verificado

- Ruta con LLM real (Groq): no hay clave en el entorno; la inclusión de reglas y la seudonimización están verificadas con pruebas unitarias, no con el proveedor.
- Smoke del modo estándar (`compose.yaml`): no ejecutado (ver TEST_REPORT §6).

## 3. Plan de corrección y estado

Estados: **Por hacer**, **En progreso**, **Presentar** (requiere una decisión fuera del alcance técnico), **Terminado**. Los identificadores coinciden con [AUDIT.md](#2-hallazgos). Las pruebas "hardening" están en `app/tests/test_agent_hardening.py`.

| ID | Problema | Solución | Componentes | Dependencias | Criterio de aceptación | Pruebas | Estado |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AGT-P1-06 | Renombrado `agent-core` → `agent` y restos `flowkron` | `git mv`; paquete `kronflow-agent`; servicio `agent` + alias `kronflow-agent` y 3 heredados hasta 2027-01-31; `AGENT_CORE_URL` → `http://agent:8002`; CI, docs, skills | carpeta, `deploy/compose/*.yml`, `baileys/src/index.ts`, `validate.yml`, docs | — | Compose válido (estándar y demo); 5 nombres de host resuelven; prefijos de error y variables intactos | `config --quiet`; E2E de alias | Terminado |
| AGT-P1-01 | Webchat siempre con respuesta de respaldo | Ruta interna `…/internal/tenants/{id}/messages` con `X-Internal-Token`; webchat la usa y registra el motivo del respaldo | `routes/agent.py`, `operational/app/services/webchat_service.py` | — | Respuesta real del agente en webchat | hardening (token, espacio inactivo); `test_webchat_agent_reply` (3); E2E | Terminado |
| AGT-P1-02 | Simulación creaba propuestas y uso | Propagar `is_simulation` a todas las ramas | `agent_runtime.py` | — | Simulación sin efectos | hardening: `test_simulation_never_proposes_actions` (3), contexto no disponible | Terminado |
| AGT-P1-03 | Reglas nunca aplicadas | Reglas activas del agente o globales, por prioridad, ≤ 10 y ≤ 2000 caracteres, en las instrucciones del LLM; un fallo al cargarlas no bloquea el turno | `agent_runtime.py` | — | Las correcciones del simulador llegan al modelo | hardening: reglas en el prompt, fallo de carga, límites | Terminado |
| AGT-P1-04 | `500` en rutas locales y errores sin sobre | `require_local_persistence()` → `501`; manejador global de excepciones | `core/tenant.py`, `contracts.py`, `main.py` | — | `501` con código estable; `500` con `request_id` y sin texto interno | hardening + E2E | Terminado |
| AGT-P1-05 | Errores de Operational filtrados | Lista de estados reenviables, `502`/`503` para el resto, `detail` truncado | `operational_context.py` | — | Un `401` interno o un `5xx` nunca llegan al cliente | hardening (parametrizada), inalcanzable, JSON inválido | Terminado |
| AGT-P2-01 | Cliente HTTP por llamada | `httpx.Client` perezoso compartido con límites; cierre en `lifespan` | `operational_context.py`, `main.py` | — | Reutiliza conexiones; latencia menor | hardening: reutilización; benchmark | Terminado |
| AGT-P2-02 | `/ready` exponía la URL interna | `ping()` y respuesta `{status, persistence}` | `main.py` | P2-01 | Sin URL en la respuesta | hardening + E2E | Terminado |
| AGT-P2-03 | IDs de petición sin validar | `[A-Za-z0-9._:-]{1,128}` o UUID nuevo; propagación a Operational | `contracts.py`, `operational_context.py` | — | Inseguro reemplazado; Operational recibe el ID | hardening + E2E | Terminado |
| AGT-P2-04 | Entradas sin límites | Límites en esquemas y formulario multipart; cuerpo JSON ≤ 1 MiB | `schemas/*`, `routes/context.py`, `request_limits.py` | — | `422`/`413` antes de llegar a Operational | hardening + E2E (turno de más de 16 000 caracteres → `422`) | Terminado |
| AGT-P2-05 | `.xlsx` aceptado sin extractor | Quitar de la configuración por defecto y del ejemplo | `config.py`, `.env.example` | — | No se aceptan documentos que quedarían vacíos | revisión | Terminado |
| AGT-P2-06 | Imagen root, sin apagado ordenado | Usuario 10001, solo `app/`, `exec uvicorn`, `--timeout-graceful-shutdown 30`, healthcheck `/ready` | `Dockerfile` | — | UID 10001, PID 1 = uvicorn, `stop` limpio | `docker exec id`, `docker compose stop` | Terminado |
| AGT-P2-07 | Plantillas sin autenticación | `Depends(get_current_principal)` | `routes/context.py` | — | `401` sin sesión | hardening + E2E | Terminado |
| AGT-P2-08 | PII en logs | Filtro en todos los handlers (raíz y uvicorn), redacción de teléfonos, `httpx`/`httpcore` en WARNING | `core/logging.py` | — | Ni emails ni teléfonos en logs | hardening; `docker logs` sin coincidencias | Terminado |
| AGT-FE-01 | UX del CRM | `agentErrorMessage`; burbuja de error accesible; ID de conversación por panel; título de corrección desde la pregunta; guardado con estado; `.csv`; publicación en un `forkJoin`; desplazamiento automático con `aria-live` | `domains/agents/**` | — | Estados claros sin detalles internos; sin doble envío | Vitest (specs nuevas) + navegador (escritorio y 375 px) | Terminado |
| AGT-P3-01 | Handoff no idempotente por turno | Clave de idempotencia por `(conversation_id, message_id)` en las propuestas | `agent_runtime.py`, Operational | decisión de contrato con Operational | Un reintento del canal no duplica la propuesta | prueba de reintento | Presentar |
| AGT-P3-02 | Nombres heredados `AGENT_CORE_*` | Renombrar variables y prefijo de error con periodo de doble lectura | Compose, CRM, baileys | decisión de producto (rompe `.env` privados y el CRM desplegado) | Ambos nombres aceptados durante la transición | contrato | Presentar |
| AGT-P3-03 | Timeout de webchat 8 s frente a LLM 60 s | Alinear (webchat asíncrono o timeout del LLM menor para webchat) | Operational, agent | decisión de UX | Sin respaldo por lentitud del modelo | carga con Groq | Presentar |
| AGT-P3-04 | Logs de acceso con IDs de conversación en la ruta | Rutas de acceso sin `conversation_id` o en el cuerpo | uvicorn, CRM | P3-02 (contrato) | Sin identificadores en logs de acceso | — | Presentar |
| AGT-P3-05 | `require_active_workspace` y estado del runtime en cada turno | Caché corta (≤ 30 s) del estado del espacio | `operational_context.py` | decisión de seguridad (suspensión debe ser inmediata) | Menos llamadas sin retrasar la suspensión | medición | Presentar |
| AGT-P3-06 | Operational persiste `agent-core` en `proposed_by`/`source` | Emitir `agent` y aceptar ambos en filtros | Operational | decisión de datos | Reportes coherentes | `operational` | Presentar |

## 4. Endpoints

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

### Contrato común de errores

| Origen | Respuesta |
| --- | --- |
| Validación | `422` con `errors[]` |
| Cuerpo demasiado grande | `413` "Request body exceeds the size limit" (antes de parsear) |
| Persistencia delegada | `501` `AGENT_CORE_501_CONTEXT_PERSISTENCE_IS_DELEGATED_TO_KRONFLOW_OPERATIONAL` |
| Operational `400/403/404/409/413/422/429` | mismo estado, `detail` de texto ≤ 300 caracteres |
| Operational otro estado o JSON inválido | `502` "Operational context request failed" |
| Operational inalcanzable | `503` |
| Error no controlado | `500` `AGENT_CORE_500_INTERNAL_ERROR` con `request_id` en `meta` |

## 5. Integraciones

```mermaid
flowchart LR
  CRM[frontend/app<br/>Contexto empresarial] -->|JWT RS256<br/>/api/v1/context, /agent, /setup-chat| AGENT[agent<br/>FastAPI :8002]
  BLY[baileys<br/>WhatsApp] -->|X-Baileys-Token<br/>/agent/internal/whatsapp/{id}| AGENT
  OPW[operational<br/>webchat público] -->|X-Internal-Token<br/>/agent/internal/tenants/{id}/messages| AGENT
  SMOKE[deploy/bootstrap/smoke.py] -->|JWT| AGENT
  AGENT -->|X-Internal-Token + X-Request-ID<br/>/internal/tenants/{id}/context/*| OP[operational :8001]
  AGENT -->|revocación jti/sesión/usuario/tenant| REDIS[(Redis de auth)]
  AGENT -.->|opcional, seudonimizado| GROQ[Groq API]
  AUTH[auth] -->|clave pública RS256<br/>volumen de solo lectura| AGENT
  OP --> PG[(PostgreSQL<br/>tenant_schema_v22)]
```

| Integración | Dirección | Contrato | Estado tras la auditoría |
| --- | --- | --- | --- |
| CRM → agent | entrante | JWT; `AGENT_CORE_API_PUBLIC_URL`; errores por `status`/`error_code` | Mensajes de error por estado (`agentErrorMessage`); flujo verificado en navegador |
| baileys → agent | entrante | `X-Baileys-Token`, cuerpo `AgentMessageRequest`, `X-Request-ID` | Sin cambios de contrato; URL por defecto `http://agent:8002` |
| operational (webchat) → agent | entrante | **Nuevo:** `X-Internal-Token`, `POST /api/v1/agent/internal/tenants/{auth_tenant_id}/messages`, timeout 8 s | Antes fallaba siempre (JWT requerido); ahora responde el agente, con log del motivo del respaldo |
| agent → operational | saliente | `/internal/tenants/{id}/context/*` (estado, chunks, reglas, memoria, trazas, propuestas, uso), `/readyz` | Cliente con *pool*, timeouts 15 s / conexión 3 s, `X-Request-ID`, errores mapeados |
| agent → Redis | saliente | marcas `kronflow:jwt_revoked:*` (+ heredadas `flowkron:jwt_revoked:*`) | Sin cambios |
| agent → Groq | saliente opcional | solo con clave y política del tenant; PII seudonimizada | Sin cambios; reglas del negocio añadidas a las instrucciones |
| auth → agent | archivo | clave pública en `/run/kronflow` | Sin cambios |

### Compatibilidad

- Alias de red `agent-core`, `kronflow-agent-core`, `flowkron-agent-core` (verificados: los cinco nombres devuelven `200` desde el contenedor de `operational`).
- Variables `AGENT_CORE_URL`, `AGENT_CORE_PORT`, `AGENT_CORE_API_PUBLIC_URL` sin renombrar.
- Códigos `AGENT_CORE_*` sin renombrar.
- La ruta `POST /api/v1/agent/messages` se mantiene para gateways con JWT.

## 6. Pruebas

Fecha: 2026-12-11, Windows 11, Python 3.12, Node 24, Docker Desktop. Todas las cifras salen de ejecuciones reales en esta sesión.

### 6.1 Pruebas automatizadas

| Suite | Antes | Después | Comando |
| --- | --- | --- | --- |
| `backend/agent` | 66 passed | **91 passed** (25 nuevas en `test_agent_hardening.py`) | `python -m pytest -q` |
| `backend/agent` lint | limpio | limpio | `ruff check --select E9,F63,F7,F82 .` |
| `backend/agent` OpenAPI | — | 26 rutas públicas, internas ocultas | `app.openapi()` |
| `backend/operational` (afectadas) | — | `test_webchat_agent_reply` 3 OK (nueva), `test_tools_webchat_attachments` 4 OK, `test_agents_and_delegated_ai` 2 OK; ruff limpio | `python -m unittest …` con PostgreSQL 18 local |
| `backend/baileys` | 42/42 | 42/42; `tsc --noEmit` OK | `npm test` |
| `frontend/app` | — | 15 archivos / 49 pruebas OK (specs nuevas `agent-errors.spec.ts`, `agent-simulator-panel.component.spec.ts`); lint limpio; build OK | `npm test`, `npm run lint`, `npm run build` |
| gitleaks v8.30.1 | — | sin fugas: `dir backend/agent` (árbol de trabajo) y `git --all` (55 commits; el diff aún sin commit no entra en este modo) | `docker run … zricethezav/gitleaks:v8.30.1` |
| Compose | — | estándar y demo válidos | `docker compose [-f compose.demo.yaml] --env-file .env.example config --quiet` |

Las 24 primeras pruebas de `test_agent_hardening.py` se ejecutaron contra una copia del código original (`dfae83d`): fallaron las 24, lo que confirma que reproducen los defectos. La 25.ª (logging, P2-08) se escribió tras reproducir el fallo de forma manual.

### 6.2 Stack Compose (`kronflow-smoke`, `compose.demo.yaml`)

- `up --build --wait --remove-orphans`: todos los contenedores sanos, incluido `kronflow-smoke-agent-1`.
- `python deploy/bootstrap/smoke.py kronflow-smoke`: OK (landing, login, admin, datos del tenant, simulación del agente, contacto, rechazo de refresh, suspensión/reactivación). Repetido tras el último cambio.

### 6.3 E2E propio contra el contenedor

| Caso | Resultado |
| --- | --- |
| `/ready` | `200 {status: ready, persistence: delegated}` |
| `/health` | `service: kronflow-agent` |
| Plantillas sin / con sesión | `401` / `200` |
| Ruta de conversación en modo delegado | `501 AGENT_CORE_501_CONTEXT_PERSISTENCE_IS_DELEGATED_TO_KRONFLOW_OPERATIONAL` |
| `X-Request-ID` seguro / inseguro | reflejado / reemplazado |
| Turno de más de 16 000 caracteres | `422` |
| Ruta interna sin token | `401` |
| Webchat vía Operational | respuestas reales del agente (saludo y horario desde el contexto) |
| Alias `agent`, `kronflow-agent`, `agent-core`, `kronflow-agent-core`, `flowkron-agent-core` | `200` desde el contenedor de `operational` |
| `docker logs agent` | 0 líneas de `httpx`, 0 emails o teléfonos |
| Contenedor | UID 10001; PID 1 = uvicorn; `docker compose stop agent` 2.7 s, salida 0, cierre limpio |

### 6.4 Navegador (CRM, `http://localhost:8081/app/business-context`)

- Simulador: respuesta con contexto (horario) y saludo; `POST /agent/simulate` 200.
- Corrección: diálogo con título "Corrección para: "Hola"" (la pregunta, no la respuesta); `POST /agent/rules` 201; mensaje "Regla guardada…" con `role=status`.
- Agente detenido: burbuja `role=alert` "No se pudo conectar con el servicio de IA…", sin confianza ni puerto.
- Desplazamiento automático: tras dos turnos `scrollTop` = máximo; `aria-live="polite"`.
- Móvil 375 × 812: sin desbordamiento horizontal (`scrollWidth` 375), paneles apilados.

### 6.5 Rendimiento (antes → después)

**Cliente HTTP a Operational** (`bench/pool_bench.py`, 500 llamadas a un servidor local, Windows): cliente por llamada p50 1210.7 / p95 1952.5 / p99 2504.4 ms → cliente compartido p50 3.0 / p95 6.1 / p99 11.4 ms. La cifra "antes" está inflada por la carga del contexto TLS en Windows; indica la tendencia, no la latencia de producción.

**Turno simulado extremo a extremo** (`POST /api/v1/agent/simulate`, imagen anterior `kronflow-smoke-agent-core:latest` en un contenedor temporal en la misma red y con el mismo entorno; 6 rondas intercaladas × 25 = 150 llamadas cada una):

| Métrica | Antes | Después |
| --- | --- | --- |
| p50 | 213.9 ms | 126.2 ms |
| p95 | 320.0 ms | 195.3 ms |
| p99 | 432.9 ms | 260.4 ms |
| media | 225.6 ms | 132.1 ms |

Sin LLM (modo extractivo). Una medición inicial de 2.17 s era un artefacto de `localhost` → IPv6 en Windows y se descartó (se usó `127.0.0.1`).

### 6.6 No ejecutado

- Ruta con Groq real (sin clave). Cubierta solo por pruebas unitarias.
- Smoke del modo estándar (`compose.yaml`).
- Suite completa de `backend/operational` (solo las suites afectadas).

## 7. Mejoras y propuestas

| Área | Mejora | Archivos | Evidencia |
| --- | --- | --- | --- |
| Funcional | Webchat atendido por el agente mediante ruta interna `X-Internal-Token` | `routes/agent.py`, `operational/.../webchat_service.py` | E2E, `test_webchat_agent_reply` |
| Funcional | Reglas del negocio en las instrucciones del modelo | `agent_runtime.py` | hardening |
| Integridad | Simulación sin propuestas ni registros de uso | `agent_runtime.py` | hardening |
| Contrato | `501` en rutas locales; `500` con sobre estándar | `core/tenant.py`, `contracts.py`, `main.py` | hardening, E2E |
| Seguridad | Errores de Operational mapeados, sin cuerpos remotos | `operational_context.py` | hardening |
| Seguridad | `/ready` sin URL interna; plantillas con sesión; IDs de petición validados | `main.py`, `routes/context.py`, `contracts.py` | hardening, E2E |
| Seguridad | Límites de entrada y de cuerpo JSON | `schemas/*`, `request_limits.py` | hardening, E2E |
| Privacidad | Redacción de PII en todos los handlers, teléfonos incluidos; `httpx` silenciado | `core/logging.py` | hardening, `docker logs` |
| Rendimiento | Cliente HTTP compartido con *pool* | `operational_context.py` | p50 213.9 → 126.2 ms por turno |
| Operación | Imagen sin root, uvicorn PID 1, apagado ordenado, healthcheck `/ready` | `Dockerfile` | `docker inspect`, `stop` |
| Observabilidad | `request_id` propagado; logs `operational_request`, `agent_rules_load`, `unhandled_error`; webchat registra el motivo del respaldo | varios | logs del stack |
| Configuración | `.xlsx` retirado (no extraíble) | `config.py`, `.env.example` | revisión |
| CRM | Mensajes de error por estado (`agentErrorMessage`) en página, carga y simulador | `data-access/agent-errors.ts`, componentes | specs, navegador |
| CRM | Simulador: burbuja de error accesible, ID por panel, corrección desde la pregunta, guardado con estado y sin doble envío, desplazamiento automático | `ui/agent-simulator-panel/*` | spec (3), navegador |
| CRM | Carga: `.csv`, límite de título, mensajes 400/413/422, borrador del asistente explicado | `ui/context-upload-panel/*` | navegador, build |
| CRM | Publicación en un único lote con bloqueo | `features/business-context-page/*` | revisión, tests |
| Documentación | README reescrito; ARCHITECTURE (flujos baileys/webchat → agent); CHANGELOG; referencias renombradas | docs | revisión cruzada |

Sistema de diseño sin cambios: solo se añadieron estilos `.chat-bubble.error`, `.rule-error` y `.rule-saved` con los tokens existentes.
