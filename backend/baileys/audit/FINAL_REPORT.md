# FINAL_REPORT — `backend/baileys` (antes `backend/baileys-services`)

Fecha: 2026-12-11. Documentos: [AUDIT](AUDIT.md) · [ENDPOINTS](ENDPOINTS.md) · [INTEGRATIONS](INTEGRATIONS.md) · [ROADMAP](ROADMAP.md) · [TEST_REPORT](TEST_REPORT.md) · [IMPROVEMENTS](IMPROVEMENTS.md).

## 1. Resumen

| Indicador | Valor |
| --- | --- |
| Estado inicial | Funcional y bien probado en su núcleo (turnos durables, consentimiento, recibos; 33/33). Defectos en los bordes: idempotencia ignorada, sin apagado ordenado, credenciales de laboratorio en la raíz compartida, errores colapsados en IAM y CRM |
| Estado final | 16 hallazgos P0/P1/P2 resueltos con pruebas (incluido un P0 hallado en el E2E: WhatsApp rechazaba la vinculación); 4 P3 en **Presentar**; 42/42 pruebas del conector; stack Compose y navegador validados |
| Endpoints identificados / analizados / probados | 7 / 7 / 7 (8 combinaciones método-ruta con `HEAD`); 6 además contra el proceso real |
| Endpoints corregidos | 5: `/health` (query, 405), `GET`/`POST …/session` (sin asignación en lectura, causa de arranque), `POST …/messages` (idempotencia, validación), rutas de laboratorio (405, directorio propio) |
| Vulnerabilidades corregidas | 0 de seguridad críticas/altas encontradas; 1 P0 de disponibilidad (P0-01). Corregidos: riesgo de integridad por doble envío (P1-01), riesgo de borrado de todas las credenciales (P1-03), crecimiento de estado por IDs arbitrarios (P2-02) |
| Microservicios relacionados | `auth`, `operational` (API e ingest), `operational-worker`, `agent-core`, `frontend/app`, `deploy/` |
| Microservicios modificados | `baileys` (código, imagen, docs), `auth` (mapeo de `409`, URL por defecto, 2 pruebas), Compose (`whatsapp.yml`, `backend.yml`), CI (`validate.yml`) |
| Componentes del frontend modificados | `WhatsAppPageComponent` (+ spec nueva) |
| Renombrado `flowkron` → `kronflow` | El conector ya emitía solo `X-KronFlow-*`/`kronflow-*`. El único resto propio, el alias de red `flowkron-baileys-services`, se conserva como nombre **heredado aceptado** (AGENTS.md §2.3) con retiro fechado 2027-01-31, igual que los alias de `auth` y `operational`. Las demás apariciones de `flowkron` del monorepo son la capa de compatibilidad documentada (aceptar, no emitir) o historia; ver riesgo R3 |

## 2. Mejoras

- **Funcionales:** respuestas humanas idempotentes; vínculos que sobreviven a reinicios y despliegues; diagnóstico correcto de "empresa no lista" frente a caída de Operational.
- **UX/UI (sin cambiar el sistema de diseño):** mensajes específicos para WhatsApp deshabilitado, empresa inactiva y empresa en preparación; el sondeo se detiene cuando solo un administrador puede resolverlo; los botones siguen disponibles tras una acción fallida; mensajes distintos para "consultar" y "completar la acción".
- **Rendimiento/recursos:** sin cambios en el camino de envío; memoria acotada para lecturas de empresas sin sesión; timeouts explícitos del servidor HTTP. No se midieron latencias (ver TEST_REPORT §5).
- **Observabilidad:** logs JSON por tenant con `request_id`, clase de error y estado del servicio remoto; `X-Request-ID` en respuestas y en llamadas a Operational/agent-core; redacción de datos personales.

## 3. Pruebas

| Suite | Ejecutadas | OK | Fallidas |
| --- | --- | --- | --- |
| `backend/baileys` `npm test` | 42 | 42 | 0 |
| `backend/auth` `WhatsAppDiagnosticsTests` | 6 | 6 | 0 |
| `backend/auth` completa | 103 | 83 | 20 errores preexistentes (`InvalidKeyError`, idénticos en `HEAD`) |
| `backend/operational` outbox + turnos (PostgreSQL 18 desechable) | 26 | 26 | 0 |
| `frontend/app` `npm test` | 44 | 44 | 0 |
| `frontend/app` lint + build, `tsc`, `ruff`, `npm audit`, `compose config` ×2 | — | OK | — |
| Smoke del proceso real del conector | 9 comprobaciones | 9 | 0 |
| Stack Compose demo + smoke oficial (×2) + alias + `SIGTERM` | 11 servicios, 9 comprobaciones | todas | 0 |
| Navegador (`/app/whatsapp`: estado, QR, desconexión, caída y recuperación, móvil) | 6 flujos | 6 | 0 |

## 4. Quality Gates

| Gate | Estado | Evidencia |
| --- | --- | --- |
| 1 — Cobertura funcional | **Aprobado** | 7/7 rutas inventariadas, analizadas y con pruebas; sin errores críticos conocidos |
| 2 — Integraciones | **Aprobado** | Consumidores (`auth`, worker, CRM) y dependencias (Operational, agent-core, WhatsApp Web) identificados; contratos nuevos verificados con pruebas y en el stack Compose (smoke oficial, alias, contrato desde el worker); pruebas de contrato de Operational 26/26 |
| 3 — Frontend | **Aprobado** | Spec nueva 3/3, suite 44/44, lint y build OK; navegador contra el stack real: estado, QR, confirmación de desconexión, caída y recuperación del conector, vista móvil, sin errores de consola |
| 4 — Seguridad | **Aprobado** | OWASP API revisado (AUDIT §2); sin vulnerabilidades críticas/altas; sin secretos (tokens sintéticos); permisos verificados en `auth`; `npm audit` 0 |
| 5 — Calidad técnica | **Aprobado** | `tsc` estricto, `ruff`, ESLint, build; sin dependencias nuevas; arquitectura y convenciones intactas |
| 6 — Testing | **Aprobado** | Regresión por cada corrección; sin regresiones (auth idéntico a `HEAD` salvo 2 pruebas nuevas en verde); comandos reproducibles en TEST_REPORT |
| 7 — Documentación | **Aprobado** | README reescrito, ENDPOINTS con contratos, CHANGELOG, ARCHITECTURE, AGENTS, skill; roadmap con estados reales |

## 5. Riesgos pendientes y limitaciones

| ID | Riesgo | Mitigación actual |
| --- | --- | --- |
| R1 | Smoke estándar y `gitleaks` no ejecutados localmente; QR no escaneado con una cuenta real | CI ejecuta ambos; homologación FK-14 |
| R2 | Idempotencia en memoria: un reinicio entre intento y reintento la pierde (BLY-P3-01) | El outbox deja el job en `unknown` y no reintenta a ciegas |
| R3 | El worker de Operational sigue emitiendo `X-Flowkron-*` en webhooks salientes (BLY-P3-03) | Decisión documentada de la ventana de transición; retiro previsto con los alias de red |
| R4 | Operadores: el contenedor `baileys-services` antiguo sigue corriendo si no se usa `--remove-orphans` | Documentado en CHANGELOG |
| R5 | Una réplica por volumen; estado de diagnóstico por proceso | Documentado en README |

## 6. Conclusión técnica

El conector cumple su propósito de extremo a extremo dentro de lo verificable sin Docker: vínculo por empresa, ingesta con consentimiento, turnos durables y respuestas humanas, ahora sin el riesgo de duplicar mensajes a clientes, sin perder vínculos al reiniciar y con errores comprensibles en el CRM. El renombrado preserva datos y compatibilidad. La validación E2E encontró un fallo que ninguna prueba unitaria podía ver: con la versión de Baileys fijada, WhatsApp rechazaba toda vinculación nueva. Quedó corregido y verificado con un QR real en el CRM. Los 7 Quality Gates están aprobados; lo único no verificado es el escaneo con una cuenta autorizada (FK-14).
