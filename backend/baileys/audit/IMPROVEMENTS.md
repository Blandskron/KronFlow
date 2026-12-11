# IMPROVEMENTS — `backend/baileys`

## 1. Mejoras aplicadas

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

## 2. Métricas disponibles

No se midieron latencias: los cambios no alteran el camino de envío (una búsqueda en un `Map` antes de `sendMessage`). La única métrica cuantificable es de comportamiento: con WhatsApp deshabilitado o la empresa inactiva, la página dejaba de hacer 1 petición cada 2,5 s y ahora no hace ninguna tras la primera (prueba "stops polling…").

## 3. Oportunidades futuras (no implementadas)

| ID | Propuesta | Por qué no se implementó |
| --- | --- | --- |
| BLY-P3-01 | Idempotencia durable (archivo en el volumen o consulta a Operational por `effect_reference`) | Decisión de arquitectura; hoy el outbox de Operational ya marca como desconocido un envío sin respuesta y no lo repite a ciegas |
| BLY-P3-02 | `/ready` autenticado y métricas (sockets por estado, colas, reintentos) | No hay stack de métricas en el repositorio; añadirlo es una decisión de plataforma |
| BLY-P3-03 | Retirar los alias `X-Flowkron-*` que el worker emite en webhooks y los alias de red heredados | Ventana de transición documentada hasta 2027-01-31; romperla afecta a receptores externos |
| BLY-P3-04 | Decidir el futuro de las rutas de laboratorio | Sin consumidores en el repo, pero documentadas para uso externo |
| — | Actualizar `baileys` de `7.0.0-rc14` a la línea estable `7.x` (hoy `7.2.1`, publicada el 2026-12-11) | Cambio de dependencia mayor y muy reciente; requiere revisar el changelog y repetir esta batería. El resolver de versión ya elimina el bloqueo |
| — | Mensajes multimedia y grupos | Ampliación funcional del producto, fuera del alcance de una auditoría |
