# FINAL_REPORT — `backend/operational`

Informe consolidado de la auditoría del microservicio operacional de KronFlow (2026-12-10). Detalle en [AUDIT.md](AUDIT.md), [ENDPOINTS.md](ENDPOINTS.md), [INTEGRATIONS.md](INTEGRATIONS.md), [ROADMAP.md](ROADMAP.md), [TEST_REPORT.md](TEST_REPORT.md) e [IMPROVEMENTS.md](IMPROVEMENTS.md).

## Estado inicial

Servicio maduro y bien aislado (schema por tenant, RBAC en todas las rutas JWT, webhooks con HMAC, outbox durable, 175 pruebas en verde), con problemas concretos: adjuntos privados guardados dentro del contenedor (perdidos al recrear y fuera del alcance de los barridos de retención del worker), `500` ante JSON inválido en webhooks, rutas anónimas sin límite de cuerpo, formularios públicos sin rate limit, errores estructurados devueltos como *repr* de Python, webchat no embebible por CORS, credencial del WebSocket en logs, imagen como root y README desactualizado.

## Estado final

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

## Quality Gates

| Gate | Estado | Evidencia |
| --- | --- | --- |
| 1 — Cobertura funcional | **Aprobado** | 240/240 endpoints inventariados y clasificados; casos relevantes probados (unitarios, PostgreSQL, E2E, navegador); sin errores críticos abiertos |
| 2 — Integraciones | **Aprobado** | Consumidores cruzados contra OpenAPI (CRM 78 ops, agent-core 18, auth 7, baileys); alias heredados verificados; smoke estándar OK |
| 3 — Frontend | **Aprobado** | Contratos coherentes (0 llamadas sin match); estado de error del Studio validado en navegador; lint/test/build OK |
| 4 — Seguridad | **Aprobado** | P0/P1 de seguridad resueltos; `pip-audit` limpio; gitleaks sin secretos nuevos; permisos verificados en backend; riesgos P3 documentados |
| 5 — Calidad técnica | **Aprobado** | ruff (CI) OK; OpenAPI OK; build Angular (tipado estricto) OK; imagen Docker OK; sin dependencias nuevas |
| 6 — Testing | **Aprobado con observación** | 21 pruebas nuevas; regresión detectada y corregida; la suite completa no se re-ejecutó entera tras la última corrección (solo los módulos afectados) |
| 7 — Documentación | **Aprobado** | README, CHANGELOG, deploy/README, AGENTS/ARCHITECTURE/skills actualizados; roadmap con estados reales; 0 enlaces rotos |

## Riesgos pendientes

- **Actualización de stacks existentes:** requiere `--remove-orphans` y copiar adjuntos desde el contenedor anterior (documentado en CHANGELOG y deploy/README).
- **OPS-P2-10:** `WORKER_ALLOW_STUB_DISPATCH=true` por defecto (decisión de producto).
- **OPS-P3-01/P3-02:** Mercado Pago confía en campos no firmados; el webhook "Twilio" no es compatible con la firma real de Twilio.
- **OPS-P2-08/P2-09:** WebSocket de media aún síncrono; listados por entidad sin paginación.
- **Prueba sensible a carga:** `test_prepared_turn_survives_termination_of_the_worker_process` (timeout de 15 s).

## Limitaciones

Sin pruebas de carga ni métricas de latencia; sin sandboxes reales de proveedores; webchat embebido verificado a nivel de cabeceras, no desde una página de otro origen; gitleaks en modo historia queda para CI tras el commit.

## Conclusión técnica

El servicio queda renombrado a `operational` sin romper consumidores (alias heredados hasta 2027-01-31), con los riesgos de integridad y privacidad de adjuntos resueltos, superficie anónima acotada (tamaño y tasa), errores consistentes y legibles de punta a punta y una imagen endurecida. Los pendientes son decisiones de producto o mejoras sin impacto demostrado, registrados con criterios de aceptación en el roadmap.
