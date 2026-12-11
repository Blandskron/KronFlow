# FINAL_REPORT — `backend/agent` (antes `backend/agent-core`)

Fecha: 2026-12-11. Documentos: [AUDIT](AUDIT.md) · [ENDPOINTS](ENDPOINTS.md) · [INTEGRATIONS](INTEGRATIONS.md) · [ROADMAP](ROADMAP.md) · [TEST_REPORT](TEST_REPORT.md) · [IMPROVEMENTS](IMPROVEMENTS.md).

## 1. Resumen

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

## 2. Mejoras

- **Funcionales:** el webchat vuelve a responder con el agente; las correcciones del simulador influyen en las respuestas generadas; la simulación no deja propuestas ni consumo.
- **UX/UI:** errores comprensibles en español sin detalles técnicos; estados de guardado; desplazamiento del chat; móvil sin desbordamiento.
- **Rendimiento:** turno simulado p50 −41 % (213.9 → 126.2 ms), p95 −39 % (320.0 → 195.3 ms) en el stack local.
- **Seguridad y privacidad:** ver §1; logs sin emails ni teléfonos verificados en el contenedor.
- **Operación:** imagen sin privilegios, apagado ordenado, readiness real.

## 3. Puertas de calidad

| Puerta | Resultado |
| --- | --- |
| 1 — Inventario | **Aprobado** ([ENDPOINTS.md](ENDPOINTS.md)) |
| 2 — Integraciones | **Aprobado** ([INTEGRATIONS.md](INTEGRATIONS.md)); contratos públicos sin romper |
| 3 — Pruebas | **Aprobado**: agent 91/91, operational (afectadas) 9/9, baileys 42/42, frontend 49/49, lint y build |
| 4 — Real | **Aprobado**: smoke, E2E, alias, navegador; latencia medida antes/después |
| 5 — Seguridad | **Aprobado**: gitleaks sin fugas (árbol de `backend/agent` e historia); revisión de autenticación, tenant y PII |
| 6 — Documentación | **Aprobado**: README, ARCHITECTURE, CHANGELOG, auditoría |

## 4. Riesgos y acciones del operador

- **R1:** actualizar con `docker compose up --build --wait --remove-orphans`; si no, el contenedor antiguo `agent-core` sigue ocupando el puerto 8002.
- **R2:** los alias heredados y los valores `flowkron` deben retirarse el 2027-01-31 junto con los de los demás servicios.
- **R3:** la ruta con Groq no se probó con el proveedor real; el texto de reglas aumenta el prompt hasta 2000 caracteres.
- **R4:** el webchat espera 8 s; con Groq lento seguirá usando el respaldo (AGT-P3-03), ahora con log.

## 5. Decisiones pendientes (Presentar)

AGT-P3-01 idempotencia del handoff · P3-02 renombrar `AGENT_CORE_*` · P3-03 timeout del webchat · P3-04 IDs en logs de acceso · P3-05 caché del estado del espacio · P3-06 valor `agent-core` persistido en Operational. Detalle en [ROADMAP.md](ROADMAP.md).
