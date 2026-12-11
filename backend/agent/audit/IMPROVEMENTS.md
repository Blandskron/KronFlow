# IMPROVEMENTS — `backend/agent`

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
