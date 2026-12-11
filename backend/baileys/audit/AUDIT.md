# AUDIT — `backend/baileys` (antes `backend/baileys-services`)

Auditoría del conector WhatsApp de KronFlow y de lo que lo consume o consume él: `auth` (proxy de sesión), worker de `operational` (respuestas humanas), ingesta de `operational` (turnos, consentimiento, recibos), `agent-core` (generación) y la página **WhatsApp** de `frontend/app`. Fecha: 2026-12-11. Roadmap y estado por tarea en [ROADMAP.md](ROADMAP.md).

## 1. Estado inicial

| Aspecto | Hallazgo | Evidencia |
| --- | --- | --- |
| Responsabilidad | Un socket Baileys por empresa (`tenant-{id}/`) + una sesión de laboratorio; QR, consentimiento `ACEPTO`/`BAJA`, turnos durables (FK-02/03/07), recibos, respuestas humanas | `src/connection.ts`, `src/ingest.ts`, `src/turn-pipeline.ts`, `src/receipts.ts` |
| Tamaño | 7 módulos TS (~1 000 líneas), 3 dependencias de runtime (`baileys 7.0.0-rc14`, `pino`, `qrcode`) | `package.json` |
| Pruebas | 33 pruebas `node:test`, 33/33 en verde | [TEST_REPORT.md](TEST_REPORT.md) §1 |
| Dependencias | `npm audit --omit=dev`: 0 vulnerabilidades | TEST_REPORT §1 |
| Persistencia | Sin base de datos propia: credenciales en el volumen `baileys-lab-sessions`; todo el estado de negocio vive en PostgreSQL vía Operational | `src/index.ts` |
| Seguridad base | Bearer ≥ 32 caracteres con `timingSafeEqual`, cuerpo JSON ≤ 64 KiB, `redirect: "error"` y timeouts en todas las llamadas salientes, `umask 077`, imagen como usuario `node`, ID de tenant validado por regex (sin path traversal) | `src/http.ts`, `src/index.ts`, `Dockerfile` |

La base es sólida: la máquina de estados de turnos (claim → prepare → begin-send → complete/release) y la cola de consentimiento están bien diseñadas y probadas. Los problemas están en los bordes: el contrato con el worker, el ciclo de vida del proceso y la experiencia ante errores.

## 2. Hallazgos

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

### Seguridad (OWASP API Top 10)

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

## 3. Estado final

El P0, todos los P1 y P2 están resueltos con pruebas de regresión y validados en el stack Compose y en navegador ([TEST_REPORT.md](TEST_REPORT.md) §5). Los P3 quedan en **Presentar** porque requieren decisiones de producto o infraestructura (ver [ROADMAP.md](ROADMAP.md) e [IMPROVEMENTS.md](IMPROVEMENTS.md) §3).
