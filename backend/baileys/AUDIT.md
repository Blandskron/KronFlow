# Auditoría — `backend/baileys` (Conector WhatsApp)

> Informe consolidado de la auditoría de diciembre de 2026 (antes repartido en `audit/`). Refleja el estado en el momento de la auditoría. Los nombres `auth-service`, `operational-service`, `agent-core`, `mail-service` y `baileys-services` son los anteriores a los renombrados: hoy los servicios son `auth`, `operational`, `agent`, `mail` y `baileys` (los nombres previos siguen resolviendo como alias hasta 2027-01-31).

[Resumen ejecutivo](#1-resumen-ejecutivo) · [Hallazgos](#2-hallazgos) · [Plan de corrección y estado](#3-plan-de-corrección-y-estado) · [Endpoints](#4-endpoints) · [Integraciones](#5-integraciones) · [Pruebas](#6-pruebas) · [Mejoras y propuestas](#7-mejoras-y-propuestas)

## 1. Resumen ejecutivo

Fecha: 2026-12-11.

### 1.1 Resumen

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

### 1.2 Mejoras

- **Funcionales:** respuestas humanas idempotentes; vínculos que sobreviven a reinicios y despliegues; diagnóstico correcto de "empresa no lista" frente a caída de Operational.
- **UX/UI (sin cambiar el sistema de diseño):** mensajes específicos para WhatsApp deshabilitado, empresa inactiva y empresa en preparación; el sondeo se detiene cuando solo un administrador puede resolverlo; los botones siguen disponibles tras una acción fallida; mensajes distintos para "consultar" y "completar la acción".
- **Rendimiento/recursos:** sin cambios en el camino de envío; memoria acotada para lecturas de empresas sin sesión; timeouts explícitos del servidor HTTP. No se midieron latencias (ver TEST_REPORT §5).
- **Observabilidad:** logs JSON por tenant con `request_id`, clase de error y estado del servicio remoto; `X-Request-ID` en respuestas y en llamadas a Operational/agent-core; redacción de datos personales.

### 1.3 Pruebas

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

### 1.4 Quality Gates

| Gate | Estado | Evidencia |
| --- | --- | --- |
| 1 — Cobertura funcional | **Aprobado** | 7/7 rutas inventariadas, analizadas y con pruebas; sin errores críticos conocidos |
| 2 — Integraciones | **Aprobado** | Consumidores (`auth`, worker, CRM) y dependencias (Operational, agent-core, WhatsApp Web) identificados; contratos nuevos verificados con pruebas y en el stack Compose (smoke oficial, alias, contrato desde el worker); pruebas de contrato de Operational 26/26 |
| 3 — Frontend | **Aprobado** | Spec nueva 3/3, suite 44/44, lint y build OK; navegador contra el stack real: estado, QR, confirmación de desconexión, caída y recuperación del conector, vista móvil, sin errores de consola |
| 4 — Seguridad | **Aprobado** | OWASP API revisado (AUDIT §2); sin vulnerabilidades críticas/altas; sin secretos (tokens sintéticos); permisos verificados en `auth`; `npm audit` 0 |
| 5 — Calidad técnica | **Aprobado** | `tsc` estricto, `ruff`, ESLint, build; sin dependencias nuevas; arquitectura y convenciones intactas |
| 6 — Testing | **Aprobado** | Regresión por cada corrección; sin regresiones (auth idéntico a `HEAD` salvo 2 pruebas nuevas en verde); comandos reproducibles en TEST_REPORT |
| 7 — Documentación | **Aprobado** | README reescrito, ENDPOINTS con contratos, CHANGELOG, ARCHITECTURE, AGENTS, skill; roadmap con estados reales |

### 1.5 Riesgos pendientes y limitaciones

| ID | Riesgo | Mitigación actual |
| --- | --- | --- |
| R1 | Smoke estándar y `gitleaks` no ejecutados localmente; QR no escaneado con una cuenta real | CI ejecuta ambos; homologación FK-14 |
| R2 | Idempotencia en memoria: un reinicio entre intento y reintento la pierde (BLY-P3-01) | El outbox deja el job en `unknown` y no reintenta a ciegas |
| R3 | El worker de Operational sigue emitiendo `X-Flowkron-*` en webhooks salientes (BLY-P3-03) | Decisión documentada de la ventana de transición; retiro previsto con los alias de red |
| R4 | Operadores: el contenedor `baileys-services` antiguo sigue corriendo si no se usa `--remove-orphans` | Documentado en CHANGELOG |
| R5 | Una réplica por volumen; estado de diagnóstico por proceso | Documentado en README |

### 1.6 Conclusión técnica

El conector cumple su propósito de extremo a extremo dentro de lo verificable sin Docker: vínculo por empresa, ingesta con consentimiento, turnos durables y respuestas humanas, ahora sin el riesgo de duplicar mensajes a clientes, sin perder vínculos al reiniciar y con errores comprensibles en el CRM. El renombrado preserva datos y compatibilidad. La validación E2E encontró un fallo que ninguna prueba unitaria podía ver: con la versión de Baileys fijada, WhatsApp rechazaba toda vinculación nueva. Quedó corregido y verificado con un QR real en el CRM. Los 7 Quality Gates están aprobados; lo único no verificado es el escaneo con una cuenta autorizada (FK-14).

## 2. Hallazgos

Auditoría del conector WhatsApp de KronFlow y de lo que lo consume o consume él: `auth` (proxy de sesión), worker de `operational` (respuestas humanas), ingesta de `operational` (turnos, consentimiento, recibos), `agent-core` (generación) y la página **WhatsApp** de `frontend/app`. Fecha: 2026-12-11. Roadmap y estado por tarea en [ROADMAP.md](#3-plan-de-corrección-y-estado).

### 2.1 Estado inicial

| Aspecto | Hallazgo | Evidencia |
| --- | --- | --- |
| Responsabilidad | Un socket Baileys por empresa (`tenant-{id}/`) + una sesión de laboratorio; QR, consentimiento `ACEPTO`/`BAJA`, turnos durables (FK-02/03/07), recibos, respuestas humanas | `src/connection.ts`, `src/ingest.ts`, `src/turn-pipeline.ts`, `src/receipts.ts` |
| Tamaño | 7 módulos TS (~1 000 líneas), 3 dependencias de runtime (`baileys 7.0.0-rc14`, `pino`, `qrcode`) | `package.json` |
| Pruebas | 33 pruebas `node:test`, 33/33 en verde | [TEST_REPORT.md](#6-pruebas) §1 |
| Dependencias | `npm audit --omit=dev`: 0 vulnerabilidades | TEST_REPORT §1 |
| Persistencia | Sin base de datos propia: credenciales en el volumen `baileys-lab-sessions`; todo el estado de negocio vive en PostgreSQL vía Operational | `src/index.ts` |
| Seguridad base | Bearer ≥ 32 caracteres con `timingSafeEqual`, cuerpo JSON ≤ 64 KiB, `redirect: "error"` y timeouts en todas las llamadas salientes, `umask 077`, imagen como usuario `node`, ID de tenant validado por regex (sin path traversal) | `src/http.ts`, `src/index.ts`, `Dockerfile` |

La base es sólida: la máquina de estados de turnos (claim → prepare → begin-send → complete/release) y la cola de consentimiento están bien diseñadas y probadas. Los problemas están en los bordes: el contrato con el worker, el ciclo de vida del proceso y la experiencia ante errores.

### 2.2 Hallazgos

Severidad: **P0** crítico (seguridad/integridad/disponibilidad), **P1** funcional/integración, **P2** robustez/mantenibilidad/UX, **P3** evolución.

| ID | Sev. | Problema | Evidencia | Estado |
| --- | --- | --- | --- | --- |
| BLY-P1-01 | P1 | El worker envía `idempotency_key` a `/messages` y el conector lo ignoraba. El worker espera 15 s (`worker_http_timeout_seconds`) y el conector hasta 60 s el ACK de WhatsApp: un reintento del mismo job podía duplicar el mensaje al cliente | `outbox_dispatcher.py:255-259`, `config.py:53`; `connection.ts` `sendDurableText` 60 s | Terminado |
| BLY-P1-02 | P1 | Sin apagado ordenado: `CMD ["npm","start"]` deja a npm como PID 1 y no había manejador de `SIGTERM`; una escritura de `creds.json` cortada obliga a revincular la cuenta | `Dockerfile`, `src/index.ts` | Terminado |
| BLY-P1-03 | P1 | La sesión de laboratorio guardaba credenciales en la raíz del volumen, compartida con `tenant-*`; `stop()` hace `rm -r` de su directorio, es decir, de todas las empresas (hoy sin ruta HTTP que lo invoque, riesgo latente) | `index.ts` `new WhatsAppConnection(directory, …)`, `connection.ts` `disconnect()` | Terminado |
| BLY-P1-04 | P1 | `409 workspace_inactive` del conector llegaba al CRM como `503 WHATSAPP_UNAVAILABLE` ("Reintenta en unos segundos") | `auth/apps/tenants/views.py` `raise_for_status()` | Terminado |
| BLY-P1-05 | P1 | El CRM mostraba "No pudimos consultar el conector" para WhatsApp deshabilitado (`503 WHATSAPP_DISABLED`) o empresa inactiva (`409 WORKSPACE_INACTIVE`), seguía consultando cada 2,5 s sin poder resolverse y, tras una acción fallida, borraba el estado y con él los botones | `whatsapp-page.component.ts` `reportError` | Terminado |
| BLY-P1-06 | P1 | Renombrado pedido `baileys-services` → `baileys` y restos `flowkron` | solicitud | Terminado |
| BLY-P2-01 | P2 | Teléfono de destino aceptaba 2–15 dígitos (p. ej. `12`, `0…`) aunque la ingesta exige E.164 de 7–15 | `http.ts` `digits.length < 2` vs `ingest.ts` `/^([1-9]\d{6,14})@/` | Terminado |
| BLY-P2-02 | P2 | `GET …/session` y `/messages` creaban un `WhatsAppConnection` (y su entrada en el mapa) para cualquier ID válido | `index.ts` `tenantSession` usado como resolver | Terminado |
| BLY-P2-03 | P2 | Enrutamiento por `req.url` literal: `/health?x` respondía 401; método erróneo en ruta conocida → 404 | `http.ts` | Terminado |
| BLY-P2-04 | P2 | Logs sin contexto ("Could not process…" sin tenant, causa ni request id); `console.warn` en el arranque | `connection.ts`, `index.ts` | Terminado |
| BLY-P2-05 | P2 | Sin correlación con Operational: ninguna llamada llevaba `X-Request-ID` y las respuestas no lo exponían | `ingest.ts` `request()` | Terminado |
| BLY-P2-06 | P2 | `runtime-ready` con 401/429/5xx se trataba como "empresa no disponible" | `index.ts` `canConnect` | Terminado |
| BLY-P2-07 | P2 | Servidor HTTP sin `headersTimeout`/`keepAliveTimeout` explícitos; `PORT` sin validar | `index.ts` | Terminado |
| BLY-P2-08 | P2 | README y ARCHITECTURE desactualizados ("one tenant per instance", `tenant_schema_v21`, sin la ruta `/messages`) | `README.md`, `ARCHITECTURE.md:17` | Terminado |
| BLY-P0-01 | P0 | **Vincular WhatsApp era imposible:** Baileys `7.0.0-rc14` anuncia la revisión Web `2.3000.1043857760` y WhatsApp cierra el handshake con `405` antes de emitir el QR (detectado en el E2E gracias a los nuevos logs con `provider_status`) | log del contenedor: `provider_status: 405` ×3; `web.whatsapp.com/sw.js` publica `client_revision 1058553056` | Terminado |
| BLY-P2-09 | P2 | Al arrancar, una carpeta `tenant-*` sin `creds.json` (vínculo nunca completado) se registraba como "Could not restore a WhatsApp session" | log del contenedor tras reconstruir | Terminado |
| BLY-P3-01 | P3 | La caché de idempotencia es de proceso: un reinicio entre intento y reintento la pierde | diseño | Presentar |
| BLY-P3-02 | P3 | `/health` es solo liveness; no hay readiness (sockets, Operational) ni métricas | `http.ts` | Presentar |
| BLY-P3-03 | P3 | El worker de Operational sigue emitiendo `X-Flowkron-*` en webhooks salientes (decisión documentada de la ventana de transición, contradice "se aceptan pero nunca se emiten") | `outbox_dispatcher.py:292-294`, `CHANGELOG.md` | Presentar |
| BLY-P3-04 | P3 | Rutas de laboratorio `/internal/baileys/session[/start]` sin consumidores en el repo | búsqueda en el monorepo | Presentar |

#### Seguridad (OWASP API Top 10)

| Riesgo | Resultado |
| --- | --- |
| API1 BOLA / aislamiento | El conector confía en IAM para la membresía; IAM restringe a `authorized_tenant_id` y exige permiso (`test_foreign_tenant_and_missing_permission_cannot_reach_connector`). Credenciales y caché de idempotencia separadas por tenant |
| API2 autenticación | Bearer interno ≥ 32 caracteres, comparación en tiempo constante, antes del enrutamiento (también para `405`). `/health` es la única ruta pública y no expone datos |
| API3 exposición de datos | IAM filtra el snapshot con un serializer de lista blanca y descarta QR vencidos; logs sin teléfonos, textos, QR ni tokens (`redact` en pino) |
| API4 consumo de recursos | Cuerpo ≤ 64 KiB (también por `Content-Length`), texto ≤ 4096, colas acotadas (128/4 por remitente), recibos ≤ 512, caché ≤ 1024, timeouts de cabeceras y petición |
| API7 SSRF | URLs de destino fijas por configuración; `redirect: "error"` |
| API8 configuración | Imagen sin root, `umask 077`, directorio de sesiones `0700`; sin secretos en el repo (tokens sintéticos en pruebas) |
| Inyección | Sin SQL ni shell; el ID de tenant forma parte de una ruta de archivo solo tras `^[1-9][0-9]{0,14}$` |
| Código sospechoso / exfiltración | Solo conexiones a WhatsApp Web (Baileys), Operational y agent-core configurados. Sin telemetría ni dependencias innecesarias |

No quedan vulnerabilidades críticas ni altas conocidas dentro del alcance.

### 2.3 Estado final

El P0, todos los P1 y P2 están resueltos con pruebas de regresión y validados en el stack Compose y en navegador ([TEST_REPORT.md](#6-pruebas) §5). Los P3 quedan en **Presentar** porque requieren decisiones de producto o infraestructura (ver [ROADMAP.md](#3-plan-de-corrección-y-estado) e [IMPROVEMENTS.md](#7-mejoras-y-propuestas) §3).

## 3. Plan de corrección y estado

Estados: **Por hacer**, **En progreso**, **Presentar** (requiere una decisión fuera del alcance técnico), **Terminado**. Los identificadores coinciden con [AUDIT.md](#2-hallazgos). Las pruebas `hardening` están en `test/hardening.test.mjs`.

| ID | Problema | Solución | Componentes | Dependencias | Criterio de aceptación | Pruebas | Estado |
| --- | --- | --- | --- | --- | --- | --- | --- |
| BLY-P1-06 | Renombrado `baileys-services` → `baileys` y `flowkron` | `git mv`; paquete `kronflow-baileys` (`baileys` colisiona con la dependencia); servicio Compose `baileys`, alias `kronflow-baileys` + 3 alias heredados hasta 2027-01-31; URL `http://baileys:3001` en `auth` y Compose; CI, docs, skill, landing | carpeta, `deploy/compose/*.yml`, `auth/config/settings/base.py`, `validate.yml`, docs | — | Compose válido; volumen `kronflow-stack_baileys-lab-sessions` sin cambios; sin referencias rotas | `docker compose … config --quiet` (estándar y demo); `git grep baileys-services` solo en alias, CHANGELOG y auditorías históricas | Terminado |
| BLY-P1-01 | `idempotency_key` ignorado → posible doble envío | `IdempotencyCache` por `tenant:key` con huella del payload; olvida solo fallos "seguro no enviado"; `409 idempotency_key_reused` | `src/idempotency.ts`, `src/http.ts` | — | Reintento concurrente o tardío = 1 envío; fallo incierto no reenvía; conflicto no envía | hardening: "same idempotency key is sent once", "retried only when … definitely did not send", "cache is bounded" | Terminado |
| BLY-P1-02 | Sin apagado ordenado | `WhatsAppConnection.close()`; manejador `SIGTERM`/`SIGINT` con plazo de 15 s; `CMD ["node","dist/index.js"]`; `stop_grace_period: 20s` | `connection.ts`, `index.ts`, `Dockerfile`, `whatsapp.yml` | — | `close` conserva credenciales y espera la escritura pendiente; `stop` las borra | hardening: "close keeps linked credentials…" | Terminado |
| BLY-P1-03 | Sesión de laboratorio en la raíz compartida | `sessions/legacy/`, reutiliza la raíz si ya contiene `creds.json` | `index.ts` | — | Nuevos despliegues no mezclan directorios; los existentes no pierden el vínculo | revisión + smoke del proceso real (directorio vacío tras arrancar) | Terminado |
| BLY-P1-04 | `workspace_inactive` → `503` genérico | Mapear a `409 WHATSAPP_WORKSPACE_NOT_READY` | `auth/apps/tenants/views.py` | — | Código específico; otros `409` siguen siendo `503` sin filtrar el cuerpo | `test_connector_workspace_inactive_is_reported_as_not_ready`, `test_other_connector_conflicts_remain_a_generic_unavailable_error` | Terminado |
| BLY-P1-05 | Errores genéricos y sondeo inútil en el CRM | Mensajes por `error_code`; parar el sondeo en `WHATSAPP_DISABLED`/`WORKSPACE_INACTIVE`/403; conservar el estado tras una acción fallida | `whatsapp-page.component.ts` | P1-04 | Mensaje correcto por caso; botones disponibles; sin peticiones tras un bloqueo | `whatsapp-page.component.spec.ts` (3) | Terminado |
| BLY-P2-01 | Teléfono 2–15 dígitos | `^[1-9]\d{6,14}$`, igual que la ingesta | `http.ts` | — | `12`, `0…`, 16 dígitos, no-string → `422` sin tocar sesión | hardening: "payloads are validated…" | Terminado |
| BLY-P2-02 | Lecturas creaban sesiones | Resolver `(id, create)`; `GET` devuelve `{status:"disconnected"}` y `/messages` `409` sin crear | `http.ts`, `index.ts` | — | Solo `POST`/`DELETE` crean | hardening: "read-only calls never allocate…" | Terminado |
| BLY-P2-03 | Enrutamiento por URL literal y 404 por método | `pathname` vía `URL`; `405` + `Allow` (tras autenticar) | `http.ts` | — | `/health?x` → 200; `PUT session` → 405 | hardening: "routing ignores query strings…" | Terminado |
| BLY-P2-04 | Logs sin contexto | `src/logger.ts` (pino, `redact`), logger hijo por tenant, `err_type` y `downstream_status` | `logger.ts`, `connection.ts`, `http.ts`, `index.ts`, `inbound-queue.ts`, `receipts.ts` | — | Logs JSON con `tenant`/`request_id`, sin datos personales | salida de las pruebas y del smoke | Terminado |
| BLY-P2-05 | Sin correlación | `X-Request-ID` validado/generado en cada respuesta; uno nuevo por llamada a Operational/agent-core | `http.ts`, `ingest.ts` | — | Se refleja el seguro, se reemplaza el inseguro; Operational lo recibe | hardening: "routing…", "pipeline failures carry…" | Terminado |
| BLY-P2-06 | `runtime-ready` 401/5xx = empresa no disponible | Solo 403/404 → `false`; el resto → `PipelineHttpError` (`startup_failed`) | `index.ts` | — | Diagnóstico distingue caída de Operational | smoke real (Operational caído → `503`, causa `startup_failed`) | Terminado |
| BLY-P2-07 | Timeouts del servidor y `PORT` | `headersTimeout 15 s`, `requestTimeout 90 s`, `keepAliveTimeout 5 s`; validación de `PORT` | `index.ts` | — | Arranque falla con `PORT` inválido | revisión + smoke | Terminado |
| BLY-P2-08 | Documentación desactualizada | README reescrito, ARCHITECTURE, CHANGELOG, AGENTS, skill | docs | — | Sin afirmaciones contradichas por el código | revisión cruzada | Terminado |
| BLY-P0-01 | WhatsApp rechaza la revisión Web anunciada (`405`) y nunca llega el QR | `WaVersionResolver`: consulta `web.whatsapp.com` (mismo host que el socket) con `fetchLatestWaWebVersion` de Baileys, caché 6 h, una consulta compartida, conserva la última conocida y cae al valor incluido si falla | `src/wa-version.ts`, `src/connection.ts` | — | El CRM muestra un QR real; un fallo de red no bloquea el intento | hardening: "WhatsApp Web revision is cached…"; navegador: QR visible tras "Generar código QR" | Terminado |
| BLY-P2-09 | Aviso falso al restaurar carpetas sin credenciales | `ENOENT` → `debug` y se omite | `src/index.ts` | — | Sin `warn` para vínculos nunca completados | revisión + `npm test` | Terminado |
| BLY-P3-01 | Idempotencia solo en memoria | Persistir la clave en el volumen o delegar en Operational (`outbox` ya registra `effect_reference`) | `http.ts` / Operational | decisión de arquitectura | Un reinicio entre intentos no reenvía | prueba de reinicio | Presentar |
| BLY-P3-02 | Sin readiness ni métricas | `/ready` autenticado (sockets, último error de Operational) y contadores | `http.ts` | decisión de observabilidad (no hay stack de métricas en el repo) | Docker/orquestador distingue "vivo" de "listo" | contrato | Presentar |
| BLY-P3-03 | Worker emite `X-Flowkron-*` | Retirar los alias al cerrar la ventana (2027-01-31) junto con los alias de red | `outbox_dispatcher.py`, Compose | decisión de producto: receptores externos | Solo `X-KronFlow-*` | `test_outbox_*` de Operational | Presentar |
| BLY-P3-04 | Rutas de laboratorio sin consumidores | Mantener (posibles consumidores externos) o retirar con aviso | `http.ts` | decisión de producto | — | — | Presentar |

## 4. Endpoints

Inventario del 100 % de las rutas registradas en `src/http.ts` (servidor `node:http` sin framework: no hay más mecanismos de registro). El conector no expone WebSockets ni colas; sus otros canales son el socket saliente a WhatsApp Web y las llamadas HTTP salientes de §3.

**Comunes a todas las rutas:** `Cache-Control: no-store`, `Content-Type: application/json; charset=utf-8`, `X-Request-ID` (refleja el recibido si cumple `[A-Za-z0-9._:-]{1,128}`, si no genera un UUID). La ruta se resuelve sobre `pathname` (se ignora la query). Salvo `/health`, exigen `Authorization: Bearer <BAILEYS_INTERNAL_TOKEN>` **antes** del enrutamiento: sin él → `401 {"error":"unauthorized"}` incluso para rutas o métodos inexistentes. Ruta desconocida autenticada → `404 {"error":"not_found"}`. Error inesperado → `503 {"error":"whatsapp_session_unavailable"}` (log con `tenant`, `request_id`, `err_type`). `{id}` = `^[1-9][0-9]{0,14}$` (ID de empresa en IAM); cualquier otro valor → `404`.

### 4.1 Resumen y clasificación

| # | Método | Ruta | Propósito | Consumidor | Auth | Pruebas | Clasificación inicial → final |
| --- | --- | --- | --- | --- | --- | --- | --- |
| E1 | `GET`, `HEAD` | `/health` | Liveness | `HEALTHCHECK` del Dockerfile | — | connector "protects QR…", hardening "routing…", smoke | Funcional con mejoras (query → 401) → **Correcto** |
| E2 | `GET` | `/internal/baileys/tenants/{id}/session` | Estado + QR + diagnóstico | `auth` `TenantViewSet.whatsapp` ← CRM | Bearer | connector "isolates tenant…", "discards a rendered QR…", hardening "read-only calls…", smoke | Funcional con mejoras (asignaba estado) → **Correcto** |
| E3 | `POST` | `/internal/baileys/tenants/{id}/session` | Iniciar/retomar vínculo | `auth` ← CRM "Generar código QR"/"Reintentar" | Bearer | connector "isolates…", "stop invalidates…", smoke | Funcional con mejoras (error de readiness ambiguo) → **Correcto** |
| E4 | `DELETE` | `/internal/baileys/tenants/{id}/session` | Desconectar y borrar credenciales | `auth` ← CRM "Desconectar"; `auth.services.disconnect_whatsapp` (suspensión de empresa) | Bearer | connector "isolates…", hardening "close keeps…/stop unlinks" | **Correcto** |
| E5 | `POST` | `/internal/baileys/tenants/{id}/messages` | Respuesta humana | worker de `operational` (`send_whatsapp_human_reply`) | Bearer | human-reply (1), hardening (4) | **Defectuoso** (ignoraba `idempotency_key`; validación laxa) → **Correcto** |
| E6 | `POST` | `/internal/baileys/session/start` | Iniciar sesión de laboratorio | ninguno en el repo | Bearer | connector "protects QR…", hardening "routing…" | Sin consumidores identificados (se conserva) |
| E7 | `GET` | `/internal/baileys/session` | Estado + QR de laboratorio | ninguno en el repo | Bearer | connector "protects QR…" | Sin consumidores identificados (se conserva) |

Totales: 7 rutas (8 combinaciones método/ruta contando `HEAD`), 7 analizadas, 7 con pruebas automatizadas, 6 ejercidas además contra el proceso real ([TEST_REPORT.md](#6-pruebas) §3). Ninguna se eliminó: E6/E7 pueden tener consumidores externos (laboratorio documentado en README).

### 4.2 Contratos

#### E1 `GET|HEAD /health`

- Respuesta `200 {"status":"ok","service":"kronflow-baileys"}` (antes `"kronflow-baileys-services"`; el único consumidor, el healthcheck, solo mira el código). Otro método → `405`, `Allow: GET, HEAD`.
- Sin efectos. No revela tenants ni versión.

#### E2–E4 `/internal/baileys/tenants/{id}/session`

- Métodos: `GET`, `POST`, `DELETE`; otro → `405`, `Allow: GET, POST, DELETE`. Sin cuerpo.
- Respuesta `200`:
  ```json
  {"status":"disconnected|connecting|qr_pending|connected|pairing_required",
   "qr":"data:image/png;base64,…",
   "diagnostics":{"status_changed_at":"ISO","recent_transitions":[{"status":"…","changed_at":"ISO"}],
     "last_connected_at":"ISO","disconnect_cause":"signed_out|invalid_session|replaced_session|provider_denied|device_mismatch|temporary|startup_failed|workspace_unavailable|manual",
     "retry_attempts":0,"retry_limit":5,"next_retry_at":"ISO","retry_exhausted":false,
     "next_action":"connect|scan|wait|retry|relink|none","qr_issued_at":"ISO","qr_expires_at":"ISO"}}
  ```
  `qr` solo aparece en `qr_pending`, si no venció y si el estado no cambió mientras se renderizaba. `GET` de una empresa sin sesión en este proceso → `{"status":"disconnected"}` sin crear estado.
- `POST`: arranca el socket tras consultar `runtime-ready` en Operational. `403/404` allí → `409 {"error":"workspace_inactive"}` (causa `workspace_unavailable`); otro fallo → `503` (causa `startup_failed`). Idempotente: con un socket abierto o un arranque en curso no abre otro.
- `DELETE`: invalida arranques en curso, cierra el socket, descarta mensajes no críticos (conserva bajas) y borra `tenant-{id}/`. Idempotente.
- Modelos: `WhatsAppConnection` en memoria + archivos Baileys en el volumen.

#### E5 `POST /internal/baileys/tenants/{id}/messages`

- Solicitud (≤ 64 KiB, `Content-Length` mayor → `413` sin leer):
  `{"phone": string, "text": string, "idempotency_key"?: string|null}`. `phone` se normaliza a dígitos y debe cumplir `^[1-9]\d{6,14}$`; `text` se recorta y debe tener 1–4096 caracteres; `idempotency_key` 1–200 caracteres ASCII visibles.
- Respuestas:

| Código | Cuerpo | Significado para el worker |
| --- | --- | --- |
| `200` | `{"status":"sent","provider_message_id":"…"\|null}` | Completar el job con la referencia |
| `409` | `{"error":"session_not_connected","sent":false,"retryable":true}` | No se envió; reintentar más tarde |
| `409` | `{"error":"consent_withdrawn","sent":false,"retryable":false}` | No se envió; cancelar |
| `409` | `{"error":"idempotency_key_reused","sent":false,"retryable":false}` | **Nuevo.** Misma clave con otro contenido; esta petición no se envió |
| `413` | `{"error":"payload_too_large"}` | Fallo definitivo |
| `422` | `{"error":"invalid_payload"}` / `{"error":"invalid_message_payload"}` | Fallo definitivo |
| `502` | `{"error":"whatsapp_send_failed","sent":null,"retryable":true}` | Resultado desconocido |
| `503` | `{"error":"whatsapp_session_unavailable"}` | Sesión sin capacidad de envío |

- Idempotencia: la clave se agrupa por empresa (`{id}:{key}`) con huella SHA-256 de `phone\ntext`. Un reintento se une al intento original; solo un fallo `409 sent:false` libera la clave. Sin clave, el comportamiento anterior se mantiene (compatibilidad).
- Efecto: `socket.sendMessage` con ID generado por Baileys y espera de ACK ≤ 60 s. Bloquea si hay una `BAJA` pendiente del contacto.
- Compatibilidad: el worker ya enviaba `idempotency_key` y ya interpreta `409 sent:false retryable:false` como fallo definitivo (`outbox_dispatcher.py`), así que el código nuevo no requiere cambios en Operational.

#### E6 `POST /internal/baileys/session/start` y E7 `GET /internal/baileys/session`

- Sesión única de laboratorio con ingesta por `X-Tenant-Code` + `X-Ingest-Key`. E6 → `202 {"status"}` o `409` si requiere revincular; E7 → `200 {"status","qr"?}` sin diagnóstico. Métodos erróneos → `405` (`Allow: POST` / `Allow: GET`).
- Credenciales ahora en `sessions/legacy/` (la raíz si ya contenía `creds.json`).

### 4.3 Llamadas salientes (el conector como cliente)

Todas con `redirect: "error"`, timeout y, desde esta auditoría, `X-Request-ID` propio. Cabeceras de puente: `X-KronFlow-Tenant: {id}` + `X-Baileys-Token` (nunca `X-Flowkron-Tenant`, que Operational solo acepta por compatibilidad).

| Destino | Método y ruta | Cuándo | Timeout |
| --- | --- | --- | --- |
| Operational | `GET /api/v1/ingest/whatsapp/runtime-ready` | antes de abrir un socket de empresa | 5 s |
| Operational | `GET\|POST /api/v1/ingest/whatsapp/consent` | cada mensaje / `ACEPTO` / `BAJA` (3 intentos para `BAJA`) | 5 s |
| Operational | `POST /api/v1/ingest/whatsapp/turns/enqueue`, `turns/next`, `turns/claim` | admisión y recuperación de turnos | 5 s / 70 s |
| Operational | `POST /api/v1/ingest/whatsapp/turns/{id}/prepare\|begin-send\|complete\|release` | máquina de estados del turno | 70 s |
| Operational | `POST /api/v1/ingest/whatsapp/receipts` | lotes ≤ 32 recibos, 3 intentos | 5 s |
| agent-core | `POST /api/v1/agent/internal/whatsapp/{id}` | generación de la respuesta | 70 s |
| Operational (laboratorio) | `GET consent`, `POST message` con `X-Tenant-Code` + `X-Ingest-Key` | sesión única | 5 s |

## 5. Integraciones

### 5.1 Mapa

```mermaid
flowchart LR
  CRM["frontend/app<br/>WhatsAppPageComponent"] -- "Bearer JWT<br/>GET/POST/DELETE /api/v1/tenants/{id}/whatsapp/" --> AUTH["auth :8000"]
  AUTH -- "Bearer BAILEYS_INTERNAL_TOKEN<br/>/internal/baileys/tenants/{id}/session" --> BLY["baileys :3001 (interno)"]
  WORKER["operational-worker<br/>outbox_dispatcher"] -- "Bearer BAILEYS_INTERNAL_TOKEN<br/>POST …/tenants/{id}/messages + idempotency_key" --> BLY
  BLY -- "X-KronFlow-Tenant + X-Baileys-Token<br/>/api/v1/ingest/whatsapp/*" --> OPS["operational :8001"]
  BLY -- "X-Baileys-Token<br/>/api/v1/agent/internal/whatsapp/{id}" --> AGENT["agent-core :8002"]
  BLY <-- "WebSocket Baileys" --> WA(("WhatsApp Web"))
  BLY --- VOL[("volumen baileys-lab-sessions<br/>tenant-{id}/, legacy/")]
  OPS --- PG[("PostgreSQL<br/>schema por tenant")]
  INIT["init (bootstrap)"] -- "internal_token / baileys_internal_token" --> BLY & AUTH & OPS & AGENT
```

| Relación | Autenticación | Contrato | Resiliencia |
| --- | --- | --- | --- |
| CRM → auth | JWT RS256 + permiso `whatsapp.connect`, tenant del token | `ApiResponse<WhatsAppSession>`; errores `AUTH_403_*`, `AUTH_409_WORKSPACE_INACTIVE`, `AUTH_409_WHATSAPP_WORKSPACE_NOT_READY` (nuevo), `AUTH_503_WHATSAPP_DISABLED`, `AUTH_503_WHATSAPP_UNAVAILABLE` | Sondeo cada 2,5 s con `exhaustMap` (sin solicitudes duplicadas); se detiene ante 403/deshabilitado/inactivo |
| auth → baileys | Bearer compartido (archivo `baileys_internal_token`) | snapshot filtrado por `WhatsAppSessionSerializer` (lista blanca), QR descartado si venció | timeout 12 s, sin redirecciones, `select_for_update` del tenant |
| auth (suspensión) → baileys | idem | `DELETE …/session` tras suspender en Operational (orden: primero bloquear datos) | timeout 15 s |
| worker → baileys | idem | E5 ([ENDPOINTS.md](#4-endpoints)) | outbox con `begin_outbox_execution`, timeout 15 s, `409 sent:false` = no enviado; **idempotencia en el conector** evita doble envío en reintentos |
| baileys → operational | `X-KronFlow-Tenant` + `X-Baileys-Token` (HMAC compare en `tenant_resolver.py`) | consentimiento, turnos, recibos, `runtime-ready` | timeouts 5/70 s, reintentos acotados con backoff exponencial solo en etapas seguras (bajas, completar, recibos), `X-Request-ID` |
| baileys → agent-core | `X-Baileys-Token` | `AgentMessageResponse` (`reply.content`, `requires_human`) | timeout 70 s; un fallo libera el turno y lo reintenta sin volver a llamar al modelo si ya estaba preparado |
| baileys ↔ WhatsApp | credenciales Baileys por empresa | mensajes directos de texto, recibos | reconexión exponencial (1–16 s, 5 intentos), causas permanentes → `pairing_required` |

### 5.2 Flujo: vincular una cuenta

```mermaid
sequenceDiagram
  actor U as Usuario
  participant C as CRM (Angular)
  participant A as auth
  participant B as baileys
  participant O as operational
  U->>C: "Generar código QR"
  C->>A: POST /tenants/{id}/whatsapp/ (JWT)
  A->>A: permiso + tenant activo + ensure_open_workspace
  A->>B: POST /internal/baileys/tenants/{id}/session
  B->>O: GET runtime-ready
  alt 403/404
    B-->>A: 409 workspace_inactive
    A-->>C: 409 WHATSAPP_WORKSPACE_NOT_READY
    C-->>U: "Tu espacio de trabajo todavía se está preparando…" (botón disponible)
  else listo
    B->>B: abre socket, espera QR
    B-->>A: 200 {status: qr_pending, qr, diagnostics}
    A-->>C: 200 (QR solo si vigente)
    C-->>U: QR + hora de vencimiento; sondeo cada 2,5 s
  end
```

### 5.3 Flujo: respuesta humana (outbox)

```mermaid
sequenceDiagram
  participant W as operational-worker
  participant B as baileys
  participant WA as WhatsApp
  W->>W: claim job, verificar consentimiento, begin_outbox_execution
  W->>B: POST …/messages {phone,text,idempotency_key}
  B->>B: IdempotencyCache(tenant:key)
  B->>WA: sendMessage (ACK ≤ 60 s)
  Note over W,B: si el worker vence (15 s) y reintenta con la misma clave,<br/>se une al intento en curso: un solo envío
  WA-->>B: ACK id
  B-->>W: 200 {status: sent, provider_message_id}
  W->>W: complete_outbox_action, Message.delivery_status = sent
  WA-->>B: recibos delivered/read
  B->>B: ReceiptBuffer (solo turnos durables)
```

### 5.4 Flujo: mensaje entrante

`messages.upsert` → `normalizeInbound` (solo directos de texto, E.164) → `InboundQueue` (una conversación y una escritura de consentimiento a la vez, bajas con prioridad) → `ACEPTO`/`BAJA` se guardan en Operational y se confirman al contacto; mensajes normales con consentimiento → `turns/enqueue` → recuperación `turns/next` → agent-core → `prepare` → `begin-send` → envío con ID reservado → `complete`. Detalle de garantías en [README](README.md#durabilidad).

### 5.5 Datos y consistencia

- El conector no tiene base de datos. Operational es la fuente de verdad de consentimiento, turnos, mensajes y recibos (schema por tenant resuelto desde `auth_tenant_id`; el conector nunca envía `schema_name`).
- Estado efímero por proceso: QR, diagnóstico, colas, caché de idempotencia. Una sola réplica por volumen.
- Credenciales en `baileys-lab-sessions` (`0700`, usuario `node`). `DELETE` y la suspensión de la empresa las borran.

### 5.6 Configuración y nombres

| Elemento | Valor |
| --- | --- |
| Servicio Compose | `baileys` (`deploy/compose/whatsapp.yml`) |
| Alias de red | `kronflow-baileys`; heredados hasta 2027-01-31: `baileys-services`, `kronflow-baileys-services`, `flowkron-baileys-services` |
| URL usada por auth y el worker | `BAILEYS_SERVICE_URL=http://baileys:3001` |
| Secreto | `channel/internal_token` generado por `deploy/bootstrap/initialize.py` y copiado a `iam`, `operational`, `agent` como `baileys_internal_token` |
| Volumen | `baileys-lab-sessions` (sin cambios) |

## 6. Pruebas

Entorno: Windows 11, Node 24.15.0, Python 3.13, PostgreSQL 18 local (solo binarios, base desechable), 2026-12-11. Todos los resultados son de ejecuciones reales en esta máquina. No se envió ningún mensaje a WhatsApp ni a usuarios reales: los sockets de WhatsApp, Operational y agent-core se sustituyen por servidores HTTP locales o dobles en memoria, y el smoke usa un Operational inalcanzable.

### 6.1 Estado inicial (antes de cambios)

| Comando | Resultado |
| --- | --- |
| `cd backend/baileys-services && npm ci && npm test` | **33/33 pass** |
| `npm audit --omit=dev` | 0 vulnerabilidades |
| `cd backend/auth && python manage.py test` (worktree limpio en `HEAD`) | 101 pruebas, **20 errores**: todos `jwt.exceptions.InvalidKeyError: Could not parse the provided public key` en el login (clave JWT del entorno local; ajeno a este trabajo) |

### 6.2 Estado final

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

### 6.3 Pruebas nuevas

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

### 6.4 Smoke del proceso real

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

### 6.5 Stack Compose y navegador (Docker 29.9.3)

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

### 6.6 Validaciones pendientes

| Validación | Estado | Causa | Para resolverlo |
| --- | --- | --- | --- |
| Smoke del modo estándar (`compose.yaml --standard`) | **No ejecutado localmente** | Solo se ejecutó el modo demo; CI ejecuta ambos | job `compose-startup` de CI |
| `gitleaks` | **No ejecutado** | — | `docker run … zricethezav/gitleaks:v8.30.1` (AGENTS.md §5) o CI |
| Escaneo del QR con una cuenta real (mensajes entrantes/salientes) | **Fuera de alcance** | Requiere una cuenta autorizada (FK-14 en `RELEASE_READINESS.md`); el QR real ya se genera | Homologación con cuenta de pruebas |
| `auth`: 20 pruebas de login | **Preexistente** | `InvalidKeyError` con la clave JWT pública del entorno local; idéntico en `HEAD` | Regenerar las claves locales de desarrollo |
| Rendimiento (P50/P95) | **No medido** | Sin cambios de rendimiento que medir: las rutas son proxies de un socket y la caché añade un `Map` acotado | — |

## 7. Mejoras y propuestas

### 7.1 Mejoras aplicadas

| ID | Mejora | Justificación | Archivos | Beneficio |
| --- | --- | --- | --- | --- |
| BLY-P1-06 | Renombrado a `backend/baileys`, servicio `baileys`, alias `kronflow-baileys`, paquete `kronflow-baileys` | Pedido explícito; coherencia con `auth`/`operational`. El paquete no puede llamarse `baileys` porque npm rechaza instalar una dependencia con el mismo nombre que el proyecto | carpeta (`git mv`), `package*.json`, `deploy/compose/whatsapp.yml`, `deploy/compose/backend.yml`, `backend/auth/config/settings/base.py`, `.github/workflows/validate.yml`, docs, skill, `index.html` | Nombres consistentes; vínculos existentes conservados (volumen sin cambios) y `.env` privados con el nombre anterior siguen funcionando hasta 2027-01-31 |
| BLY-P0-01 | Revisión vigente de WhatsApp Web | Con la revisión incluida en `rc14`, WhatsApp respondía `405` y el CRM nunca mostraba el QR | `src/wa-version.ts`, `src/connection.ts` | La vinculación vuelve a funcionar sin cambiar de dependencia; resistente a futuras revisiones (refresco cada 6 h) |
| BLY-P2-09 | Restauración silenciosa de vínculos no completados | Aviso falso en cada arranque | `src/index.ts` | Logs de `warn` accionables |
| BLY-P1-01 | Idempotencia de respuestas humanas | El worker ya enviaba `idempotency_key` y vence a los 15 s mientras el ACK puede tardar 60 s | `src/idempotency.ts`, `src/http.ts` | Un reintento ya no duplica el mensaje al cliente; contrato compatible (clave opcional) |
| BLY-P1-02 | Apagado ordenado | `npm` como PID 1 no reenvía señales; sin manejador, una escritura de `creds.json` podía quedar a medias | `src/connection.ts` (`close`), `src/index.ts`, `Dockerfile`, `whatsapp.yml` (`stop_grace_period`) | Reinicios y despliegues sin revincular cuentas |
| BLY-P1-03 | Sesión de laboratorio en `legacy/` | Mezclaba archivos con `tenant-*` y su `stop()` borraría todo el volumen | `src/index.ts` | Aislamiento de credenciales; compatibilidad con volúmenes antiguos |
| BLY-P1-04 | `409 WHATSAPP_WORKSPACE_NOT_READY` en IAM | Un estado accionable se mostraba como caída transitoria | `backend/auth/apps/tenants/views.py` | Mensaje correcto; el cuerpo del conector nunca se reenvía |
| BLY-P1-05 | Mensajes y sondeo según `error_code` en el CRM | Mensajes engañosos, sondeo sin fin y botones perdidos tras un fallo | `whatsapp-page.component.ts` | UX: el usuario sabe si debe esperar, reintentar o pedir ayuda; menos tráfico inútil (antes 24 peticiones/min indefinidamente) |
| BLY-P2-01 | Validación E.164 del destinatario | Coherencia con la ingesta; evitar envíos a JIDs imposibles | `src/http.ts` | Errores `422` tempranos en vez de fallos del proveedor |
| BLY-P2-02 | Lecturas sin asignación de estado | Cualquier ID válido creaba un objeto de sesión permanente | `src/http.ts`, `src/index.ts` | Memoria acotada a las empresas que realmente vinculan |
| BLY-P2-03 | Enrutamiento por `pathname`, `405` + `Allow` | Semántica HTTP correcta | `src/http.ts` | Diagnóstico claro para integradores |
| BLY-P2-04/05 | Logs estructurados con `tenant`/`request_id` y `X-Request-ID` extremo a extremo | Los fallos no eran diagnosticables ni correlacionables con Operational | `src/logger.ts`, `src/connection.ts`, `src/ingest.ts`, `src/http.ts`, `src/index.ts`, `src/inbound-queue.ts`, `src/receipts.ts` | Investigación de incidentes sin exponer datos personales (`redact` de `phone`, `jid`, `text`, `qr`, `token`) |
| BLY-P2-06 | Distinción entre empresa no lista y caída de Operational | El diagnóstico decía "espacio no disponible" ante un 500 o un token incorrecto | `src/index.ts`, `src/ingest.ts` (`PipelineHttpError`) | Causa `startup_failed` correcta y estado HTTP en logs |
| BLY-P2-07 | Timeouts del servidor y validación de `PORT` | Defaults implícitos | `src/index.ts` | Conexiones ociosas acotadas; error temprano de configuración |
| BLY-P2-08 | Documentación | README, ARCHITECTURE y CHANGELOG no reflejaban el comportamiento real | `README.md`, `ARCHITECTURE.md`, `CHANGELOG.md`, `audit/*` | Fuente única y verificable para humanos y agentes |

Sin dependencias nuevas: la idempotencia usa `node:crypto` y un `Map`; el logger reutiliza `pino`, que ya estaba en el proyecto.

### 7.2 Métricas disponibles

No se midieron latencias: los cambios no alteran el camino de envío (una búsqueda en un `Map` antes de `sendMessage`). La única métrica cuantificable es de comportamiento: con WhatsApp deshabilitado o la empresa inactiva, la página dejaba de hacer 1 petición cada 2,5 s y ahora no hace ninguna tras la primera (prueba "stops polling…").

### 7.3 Oportunidades futuras (no implementadas)

| ID | Propuesta | Por qué no se implementó |
| --- | --- | --- |
| BLY-P3-01 | Idempotencia durable (archivo en el volumen o consulta a Operational por `effect_reference`) | Decisión de arquitectura; hoy el outbox de Operational ya marca como desconocido un envío sin respuesta y no lo repite a ciegas |
| BLY-P3-02 | `/ready` autenticado y métricas (sockets por estado, colas, reintentos) | No hay stack de métricas en el repositorio; añadirlo es una decisión de plataforma |
| BLY-P3-03 | Retirar los alias `X-Flowkron-*` que el worker emite en webhooks y los alias de red heredados | Ventana de transición documentada hasta 2027-01-31; romperla afecta a receptores externos |
| BLY-P3-04 | Decidir el futuro de las rutas de laboratorio | Sin consumidores en el repo, pero documentadas para uso externo |
| — | Actualizar `baileys` de `7.0.0-rc14` a la línea estable `7.x` (hoy `7.2.1`, publicada el 2026-12-11) | Cambio de dependencia mayor y muy reciente; requiere revisar el changelog y repetir esta batería. El resolver de versión ya elimina el bloqueo |
| — | Mensajes multimedia y grupos | Ampliación funcional del producto, fuera del alcance de una auditoría |
