# KronFlow Baileys (`backend/baileys`)

Conector WhatsApp por código QR (Node 24 / TypeScript / [Baileys](https://github.com/WhiskeySockets/Baileys)). Vincula una cuenta de WhatsApp por empresa, registra consentimientos (`ACEPTO` / `BAJA`), entrega los turnos de conversación a Operational de forma durable y envía las respuestas humanas que despacha el worker de Operational. Consulta [AGENTS.md](../../AGENTS.md) para el protocolo y la validación del monorepo; la auditoría vigente está en [`AUDIT.md`](AUDIT.md).

> Antes se llamaba `backend/baileys-services`. En Compose el servicio es `baileys` (alias `kronflow-baileys`) y la URL por defecto `http://baileys:3001`. Hasta el 2027-01-31 también resuelven `baileys-services`, `kronflow-baileys-services` y `flowkron-baileys-services`. El volumen `baileys-lab-sessions` conserva su nombre, así que los vínculos existentes sobreviven a la actualización.

## Uso

Vincula la cuenta en **WhatsApp → Generar código QR** dentro del CRM y escanea el código desde **Dispositivos vinculados** en el teléfono. Solo los miembros con el permiso de conexión de su empresa ven el código vigente; IAM valida la membresía antes de llegar al conector.

- Cada empresa guarda sus credenciales en `tenant-{id}/` dentro del volumen privado; las sesiones vinculadas se reabren al reiniciar.
- Los contactos aceptan el uso de sus datos con `ACEPTO` y lo retiran con `BAJA`. `BAJA` puede guardarse mientras el agente procesa un mensaje y bloquea la respuesta en curso. Operational deduplica los comandos por identidad del mensaje; la garantía empieza cuando Operational guarda la decisión.
- El agente toma su contexto de **Contexto empresarial**. Cuando necesita intervención, la conversación aparece como pendiente de atención y la respuesta humana sale por el outbox de Operational.
- Se procesan mensajes directos de texto. Debe haber **una sola réplica por volumen** y acceso a WhatsApp Web.

## Durabilidad

- FK-02 persiste el turno en Operational y reutiliza respuestas preparadas al reintentar. FK-03 retoma consultas aceptadas cuando se abre o restaura el socket de la cuenta original. FK-07 reserva el ID del mensaje antes de enviar y transmite los recibos directos (`sent`, `delivered`, `read`, `failed`) a Operational; un recibo coincidente resuelve un resultado incierto sin retransmitir. `sent` no confirma entrega ni lectura.
- La sesión de empresa requiere `tenant_schema_v8` o superior (actual `tenant_schema_v22`): el conector consulta `runtime-ready` antes de abrir tráfico.
- Las respuestas humanas aceptan `idempotency_key`: un reintento con la misma clave y el mismo contenido se une al intento original (en curso o terminado) en vez de reenviar. Si el primer intento terminó en un estado incierto, el reintento devuelve otra vez `502 sent: null` y no vuelve a llamar a WhatsApp. La caché vive en memoria (1024 claves, 24 h): la garantía durable sigue siendo el outbox de Operational.
- Al abrir cada socket, el conector anuncia la revisión vigente de WhatsApp Web (consultada en `web.whatsapp.com`, caché 6 h). Con la revisión incluida en Baileys, WhatsApp rechaza el handshake con `405` y nunca llega el QR; si la consulta falla se usa la última conocida o la incluida.
- Con `SIGTERM`/`SIGINT` el proceso deja de aceptar conexiones, cierra los sockets sin borrar credenciales y espera las escrituras pendientes (máximo 15 s; Compose da 20 s).

## API interna

Todas las rutas salvo `/health` exigen `Authorization: Bearer` con la credencial de quien llama (≥ 32 caracteres, comparación en tiempo constante). La de otro servicio recibe `403 caller_not_allowed`. Toda respuesta lleva `Cache-Control: no-store` y `X-Request-ID` y `X-Correlation-ID` (se reflejan los recibidos si son seguros, `[A-Za-z0-9._:-]{1,128}` y no solo 7 a 15 dígitos; si no, se generan). Un método no admitido en una ruta conocida responde `405` con `Allow`. Inventario y contratos completos en [AUDIT.md](AUDIT.md#4-endpoints).

| Método | Ruta | Consumidor | Resultado |
| --- | --- | --- | --- |
| `GET`/`HEAD` | `/health` | Docker healthcheck | `200 {status, service: "kronflow-baileys"}` |
| `GET` | `/internal/baileys/tenants/{id}/session` | Auth, Operational | Estado, QR (data URL PNG) y diagnóstico; no crea estado para empresas sin sesión |
| `POST` | `/internal/baileys/tenants/{id}/session` | Auth, Operational | Inicia o retoma el vínculo; `409 workspace_inactive` si Operational no está listo |
| `DELETE` | `/internal/baileys/tenants/{id}/session` | Auth, Operational | Desconecta y borra las credenciales locales de esa empresa |
| `POST` | `/internal/baileys/tenants/{id}/messages` | worker de Operational | `{phone, text, idempotency_key?}` → `200 sent`, `409 sent:false`, `422`, `413` o `502 sent:null` |
| `POST` | `/internal/baileys/session/start` | operador, en laboratorio (sin consumidor en el repo) | Sesión única con `BAILEYS_INGEST_TENANT_CODE` + `BAILEYS_INGEST_KEY` |
| `GET` | `/internal/baileys/session` | operador, en laboratorio (sin consumidor en el repo) | Estado y QR de la sesión única |
| `GET` | `/internal/baileys/metrics` | operador | `kronflow_whatsapp_sessions{status}`: sesiones por estado, sin identificar empresas |

Cada mensaje entrante lleva un único `X-Correlation-ID` hacia Operational y Agent. Se deriva de la clave aleatoria del mensaje, sin el teléfono, así que es el mismo tras un reinicio o una reentrega.

El diagnóstico por empresa incluye causa normalizada, última conexión, hasta ocho transiciones, intentos y próximo reintento. Tras cinco reintentos automáticos se puede iniciar otro ciclo sin borrar el vínculo; la pérdida de credenciales exige volver a vincular. El QR solo vive en memoria y se oculta al vencer, al cerrar el socket o en otro proceso.

## Configuración

| Variable | Por defecto | Uso |
| --- | --- | --- |
| `BAILEYS_INTERNAL_TOKEN`, `AGENT_SERVICE_TOKEN` | — (obligatorias) | [Credenciales que envía](../../deploy/README.md#credenciales-entre-servicios) a Operational y a Agent en `X-Baileys-Token` |
| `AUTH_CALLER_TOKEN`, `OPERATIONAL_CALLER_TOKEN`, `OPERATOR_TOKEN` | — (obligatorias) | Credenciales que recibe. Las cinco admiten también `<NOMBRE>_FILE` |
| `OPERATIONAL_SERVICE_URL` | `http://operational:8001` | Ingesta, consentimiento, turnos y recibos |
| `AGENT_CORE_URL` | `http://agent:8002` | Generación de respuestas |
| `BAILEYS_SESSIONS_DIR` | `./sessions` | Volumen de credenciales (`tenant-{id}/`, `legacy/`) |
| `BAILEYS_INGEST_TENANT_CODE`, `BAILEYS_INGEST_KEY` | vacío | Solo la sesión de laboratorio |
| `PORT`, `BAILEYS_BIND_HOST` | `3001`, `127.0.0.1` (`0.0.0.0` en la imagen) | Escucha HTTP |
| `LOG_LEVEL` | `info` | Logs JSON (pino) con los [campos comunes](../operational/README.md#registros-latido-y-métricas) y una lista cerrada; nunca teléfonos, textos, QR ni tokens |
| `METRICS_ENABLED` | `true` | `false` desactiva `/internal/baileys/metrics` |

La sesión de laboratorio usa `legacy/`. Un volumen creado antes con `creds.json` en la raíz sigue usando la raíz.

## Desarrollo

```sh
npm ci
npm test
npm audit --omit=dev --audit-level=high
```
