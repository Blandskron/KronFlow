# AUDIT — `backend/agent` (antes `backend/agent-core`)

Fecha: 2026-12-11. Alcance: el runtime conversacional, sus consumidores (CRM `frontend/app`, `baileys`, webchat de `operational`, smoke de `deploy/`), su dependencia de `operational` (`/internal/tenants/{id}/context/*`) y la imagen Docker. Documentos: [ENDPOINTS](ENDPOINTS.md) · [INTEGRATIONS](INTEGRATIONS.md) · [ROADMAP](ROADMAP.md) · [TEST_REPORT](TEST_REPORT.md) · [IMPROVEMENTS](IMPROVEMENTS.md) · [FINAL_REPORT](FINAL_REPORT.md).

## 1. Método

1. Lectura completa de `app/` (rutas, orquestación, cliente de Operational, seguridad, límites, logging) y de cada consumidor en el monorepo (`git grep` de rutas, puertos y variables `AGENT_CORE_*`).
2. Línea base: `pytest` 66/66, `ruff` limpio. Cada hallazgo se reprodujo con una prueba que falla sobre el código original (las 24 primeras de `test_agent_hardening.py` se ejecutaron contra una copia del commit `dfae83d`: 24/24 fallaron) o con evidencia en el stack Compose.
3. Validación real: stack `kronflow-smoke` (`compose.demo.yaml`), `deploy/bootstrap/smoke.py`, script E2E propio, medición de latencia contra la imagen anterior y prueba en navegador del CRM.

## 2. Estado inicial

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

## 3. Seguridad

- **Autenticación:** tres fronteras correctas y sin cambios de contrato — JWT RS256 (con revocación Redis compartida), `X-Baileys-Token`, y ahora `X-Internal-Token` para el webchat; tokens compartidos comparados con `hmac.compare_digest`. Las rutas internas no aparecen en OpenAPI.
- **Multi-tenant:** el tenant sale del JWT o de la ruta interna autenticada; `tenant_id` del cuerpo distinto → `403`; se exige espacio activo en Operational. No se acepta `schema_name`.
- **Datos personales:** seudonimización antes del LLM (sin cambios), redacción en logs corregida (P2-08), los logs nuevos nunca incluyen contenido de mensajes ni teléfonos.
- **Superficie:** límites de cuerpo antes de parsear, validación de entradas, sin filtración de errores de Operational ni URLs internas.
- No se encontraron vulnerabilidades críticas. No hay secretos en el diff (valores sintéticos de baja entropía en pruebas).

## 4. Renombrado

- `git mv backend/agent-core backend/agent`; paquete `kronflow-agent`; `APP_NAME` "KronFlow Agent"; Compose `agent` + alias `kronflow-agent` y alias heredados `agent-core`, `kronflow-agent-core`, `flowkron-agent-core` (retiro 2027-01-31, verificados desde `operational`); `AGENT_CORE_URL` por defecto `http://agent:8002` en `baileys` y Compose; CI, skills, README, ARCHITECTURE, AGENTS, CONTRIBUTING, SECURITY, `index.html`.
- **Se conservan como contrato:** prefijo `AGENT_CORE_` de códigos de error (consumido por el CRM), nombres de variables `AGENT_CORE_*`, archivos `agent-core.service.ts`/`agent-core.model.ts` del CRM (nombres internos), base local `kronflow_agent_core.db`/schema `agent_core` (no dejar datos huérfanos) y los valores `agent-core` que Operational persiste en `proposed_by`/`source` (datos históricos y filtros).
- **`flowkron`:** en este servicio solo quedan `flowkron-auth-service`, `flowkron` y `flowkron:jwt_revoked:`, que son la capa de compatibilidad "aceptar, nunca emitir" de AGENTS.md §2.3, más el alias de red. Ninguno se emite.

## 5. Fuera de alcance / no verificado

- Ruta con LLM real (Groq): no hay clave en el entorno; la inclusión de reglas y la seudonimización están verificadas con pruebas unitarias, no con el proveedor.
- Smoke del modo estándar (`compose.yaml`): no ejecutado (ver TEST_REPORT §6).
