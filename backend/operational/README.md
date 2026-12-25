# KronFlow Operational (`backend/operational`)

Microservicio FastAPI de **KronFlow — Intelligent CRM** (*By BLANDSKRON*) que mantiene datos operacionales aislados en un schema PostgreSQL 18 por tenant (`tenant_schema_v22`, migraciones repetibles `v3–v22`). Expone lectura/escritura para el CRM, bandeja HITL, pipeline comercial, plataforma multi-agente, workflows DAG, Tool Hub/MCP, webchat, comercio/voz, campañas y privacidad ARCOP-B, ingesta omnicanal durable y endpoints internos de aprovisionamiento, migración y contexto RAG.

## Ensayo administrativo de migración (tarea 11)

> Esta sección y la siguiente describen el traslado desde Auth, que ya no hace falta: no hay usuarios que mover. Se retiran con `backend/auth`.

El [importador](scripts/import_admin_v1.py) trabaja fuera de la aplicación. Sus [tablas](app/services/admin_snapshot.py) viven en el schema `product_admin`, separadas de Base y de los schemas tenant, con [migraciones propias](app/services/admin_migrations.py) que no alteran `v3–v22`. No se crean al arrancar, no aparecen en OpenAPI y ninguna ruta pública las consulta. El ID original del usuario identifica al actor. La pareja única `(kronflow-auth, str(user_id))` identifica su procedencia en v1, sin inferir cuentas por correo ni emitir tokens.

1. **Origen aislado.** En una exportación limpia del repositorio con Django configurado únicamente contra una copia sintética autorizada, ejecutar desde la raíz con el entorno Python de Auth y el directorio backend/auth en PYTHONPATH. Usar un directorio privado cifrado fuera de Git y un nombre nuevo. El [adaptador](../../deploy/bootstrap/export_admin_v1.py) solo consulta campos permitidos, en una transacción de lectura repetible en PostgreSQL.

   ```sh
   PYTHONPATH=backend/auth DJANGO_SETTINGS_MODULE=config.settings.base python -c "import django; django.setup(); from deploy.bootstrap.export_admin_v1 import export_admin; export_admin('/transfer/admin-v1.json')"
   ```

2. **Transferencia controlada.** El JSON `kronflow-admin/v1` contiene PII administrativa. Restringir acceso, autenticar el canal y verificar su integridad antes de cargar. La huella local solo detecta cambios entre reintentos. El archivo incluye actors, tenants, memberships, invitations, permissions, roles, role_permissions y membership_roles. Se conservan estados, IDs, referencias y fechas ISO con zona. Las invitaciones conservan metadatos sin hash ni capacidad de canje. No viajan sesiones, contraseñas, factores, claves, tokens, schemas ni datos CRM. El proceso carga todo el archivo en memoria.
3. **Validación en destino.** Desde backend/operational ejecutar `python -m scripts.import_admin_v1 /transfer/admin-v1.json`. Por defecto valida y ensaya en SQLite en memoria sin leer la URL operativa. Rechaza versiones, campos o tipos inesperados, duplicados, referencias ausentes y cruces de tenant. Inactivos y revocados permanecen registrados para conciliación.
4. **Carga en PostgreSQL.** Inyectar `PRODUCT_ADMIN_DATABASE_URL` por el gestor de secretos, con controlador `postgresql+psycopg` y un rol sin permisos en Auth. Nunca se usa `DATABASE_URL` en su lugar. Añadir `--apply` al comando anterior: migra el schema y carga la copia. Se rechaza si el escritor ya cambió alguna vez. Comparar su informe de recuentos por tenant en dos ejecuciones. Para actualizar un almacén existente, ejecutar `python -m scripts.migrate_product_admin`.
5. **Reanudación y reversión.** El manifiesto y los datos globales se confirman juntos. Cada tenant se confirma íntegro. Reintentar con los mismos bytes verifica las filas ya escritas y completa solo los tenants pendientes. Si cambia el origen o diverge el destino, detener el proceso y preparar otra base. Para revertir, detener el comando, retirar el acceso de preparación y aislar esa base. No modificar Auth ni restaurar datos sobre el CRM. Aplicar la política de retención al archivo y la copia.

Prueba focalizada desde backend/operational con `python -m unittest discover -s tests -p test_admin_snapshot.py -v`. Configurar KRONFLOW_TEST_POSTGRES_BIN como en CI para incluir el ensayo PostgreSQL descartable.

## Escritor administrativo aislado

Iniciar desde backend/operational `python -m uvicorn app.admin_pilot:app --host 127.0.0.1 --port 18091` en una red privada, con `PRODUCT_ADMIN_DATABASE_URL` y un `ADMIN_PILOT_INTERNAL_TOKEN` dedicado, distinto de los demás secretos. No publicar el puerto. El proceso no arranca su almacén si el schema no está en la versión esperada. No carga claves de firma ni abre conexión a la base de Auth. Está apagado por defecto y Compose no lo incluye.

Los POST privados `/internal/admin/v1/{action}` exigen X-Internal-Token. El [escritor](app/services/admin_writer.py) separa dos grupos.

| Acciones | Alcance |
| --- | --- |
| `lookup`, `change`, `settle`, `status` | Las usa cada petición. Leen y escriben solo las filas, tenants y personas afectadas |
| `compare`, `freeze`, `sync`, `activate`, `rollback`, `cancel` | Las usa el operador para mover el escritor. Comparan el conjunto completo por huella |

Los permisos efectivos son la intersección entre los del rol y los derechos de la suscripción. Una persona o membresía inactiva no recibe ninguno.

En product, `change` recibe la versión anterior y la nueva de cada fila. Si la anterior no coincide con la guardada, se rechaza todo. También se comprueban referencias, propietario activo, aislamiento y estados terminales de invitaciones. Cada cambio reserva sus tenants y personas hasta que `settle` lo confirma o lo deshace, así que dos tenants distintos no se esperan. Si se pierde la confirmación, el registro de Auth decide en la siguiente operación. Mientras tanto, ese tenant deniega el acceso a las identidades externas. No hay atomicidad distribuida con correo, Redis ni provisión de runtime. Ver [secuencia de corte y regreso](../auth/README.md#piloto-administrativo-de-la-tarea-12).

## Personas, empresas y equipo de KronIAM

KronIAM dice quién es la persona. Su empresa, su rol y su plan son de este servicio y viven en `product_admin`. La identidad es la pareja `(issuer, sub)`: un correo igual no une dos cuentas ni da acceso a nada.

**Qué emisor vale.** En Compose, solo KronIAM: la petición debe llevar `X-KronFlow-Identity: kroniam`, que añade el BFF. Sin esa cabecera, `401`: sin una clave `JWT_PUBLIC_KEY`, se rechaza todo JWT de versiones anteriores. Un token no válido o de otra organización se rechaza; si KronIAM no responde, `503`. Los roles se leen en cada petición: retirar uno rige en la siguiente. [Variables](../../deploy/README.md#laboratorio-de-apis-de-la-tarea-22).

| Ruta | Quién | Uso |
| --- | --- | --- |
| `GET`, `PATCH /api/v1/company` | `tenants.read`, `tenants.manage` | Datos de la empresa, incluidos los de privacidad |
| `PUT`, `DELETE /api/v1/company/logo` | `tenants.manage` | Logo. Imagen de hasta 3 MB, que se vuelve a codificar |
| `GET /api/v1/company/audit` | `audit.read` | Cambios de la empresa y de su equipo |
| `GET /api/v1/company/workspace`, `POST …/ingest-key` | `tenants.read`; la clave, `tenants.manage` y segundo factor reciente | Estado del espacio y rotación de la clave de ingesta, que se muestra una vez |
| `GET`, `POST`, `DELETE /api/v1/company/whatsapp` | Permisos del canal | Vincular, consultar y desconectar WhatsApp |
| `GET`, `PATCH`, `DELETE /api/v1/company/members` | `members.manage` | Rol, suspensión y retirada |
| `GET`, `POST /api/v1/company/invitations`, `/{id}/approve`, `/{id}/revoke` | `members.manage` | Invitar, aprobar y anular |
| `GET`, `PATCH /api/v1/me`, `PUT`, `DELETE /api/v1/me/avatar` | La propia persona | Preferencias y foto |
| `GET /api/v1/contact/csrf`, `POST /api/v1/contact/messages` | Público, por la landing | [Formulario](#contacto-de-la-landing) |
| `GET /media/{nombre}` | Público | Fotos y logos, con nombres imposibles de adivinar |
| `POST /internal/identity/v1/…` | BFF, y Agent solo `context` y `auth` | Sesión, alta de empresa, invitaciones, datos propios y [administración](#administración-de-la-instalación) |

- **Alta:** empresa, cuatro roles, propietario y schema se confirman juntos o no queda nada. Repetirla devuelve la misma. Una persona puede crear tres como máximo.
- **Invitación:** enlace de un solo uso con caducidad, del que solo se guarda la huella. Entra quien demuestra en KronIAM el correo invitado. Si no lo tiene verificado, pide entrar y alguien del equipo lo aprueba. El correo sale por el worker, que borra el enlace al terminar. Sin `APP_PUBLIC_URL` no se puede invitar.
- **Reparto de roles:** nadie da ni cambia un rol con más permisos que el suyo, ni toca su propio acceso, y siempre queda una persona propietaria.
- **Primer administrador:** la primera persona que entra con `INITIAL_ADMIN_EMAIL` verificado en KronIAM administra la instalación, una sola vez. No ve los datos de ninguna empresa.
- **Segundo factor:** quien tiene `tenants.manage`, `members.manage`, `users.create` o `roles.assign` recibe `403` si entró sin él. Cambiar el equipo o un plan, exportar o borrar datos de una persona, aplicar la retención y cambiar su política exigen además haberlo usado en los últimos 15 minutos. Una ruta nueva de ese tipo usa `require_critical_permission` y se añade a la lista cerrada de `test_external_identity.py`. La prueba la firma el BFF y se verifica con `BFF_CALLER_TOKEN`: sin esa variable, nadie tiene segundo factor.
- **Cambio de escritor:** la primera empresa de KronIAM fija a este servicio como escritor de `product_admin`. Una instalación que activó el piloto de la tarea 12 debe terminarlo antes.
- **Datos propios:** la persona descarga o borra lo que KronFlow guarda de ella en `/bff/me/*`. Borrar la quita de sus empresas y anula su vínculo: si vuelve, es alguien nuevo. Los registros de cada empresa se conservan sin su nombre ni su correo. La cuenta de KronIAM no cambia y se borra allí. KronIAM no avisa cuando alguien borra su cuenta: deja de poder entrar y sus datos aquí los retira el equipo de su empresa.

### Administración de la instalación

Pantalla `/platform` del CRM, por `POST /internal/identity/v1/platform/{acción}` a través del BFF. Es un rol de KronFlow: ningún rol de KronIAM lo concede. Leer exige segundo factor; cambiar algo, haberlo usado en los últimos 15 minutos.

| Acción | Qué hace |
| --- | --- |
| `companies`, `plan` | Lista de empresas con su plan y número de personas, y cambio de plan |
| `status` | Activa, suspende o programa la destrucción de una empresa suspendida |
| `purge` | Destruye sus datos. Solo tras 30 días de espera y escribiendo su dirección |
| `messages`, `review-message` | Mensajes del formulario público |
| `export-contact`, `erase-contact` | Derechos de quien escribió por el formulario |
| `audit` | Cambios de administración |

Para nombrar a otra persona, retirarla o recuperar el acceso, el operador ejecuta en el servidor:

```sh
docker compose exec operational python -m scripts.installation_admin list
docker compose exec operational python -m scripts.installation_admin designate persona@example.com
docker compose exec operational python -m scripts.installation_admin revoke persona@example.com
```

La persona debe haber entrado antes y pertenecer a una empresa. Cada cambio queda registrado.

**Rebotes y quejas de correo.** Mail los entrega en `POST /internal/email-events` con su propia credencial (`mail_caller_token`) y solo el identificador del envío. `email_deliveries`, en el schema común, relaciona ese identificador con su tenant y su trabajo durante 90 días, sin guardar la dirección. Un rebote permanente o una queja actualiza el envío y añade la dirección a `contact_suppressions` de ese tenant y de ningún otro. Las campañas siguientes la excluyen. Un tenant suspendido responde `403` y Resend lo repite. [Qué eventos cuentan](../mail/README.md#rebotes-y-quejas).

## Capacidades reales

- Provisiona schemas `tenant_<slug>` con aislamiento estricto y registra su runtime en tablas públicas.
- Comprueba en KronIAM los tokens del CRM y aplica permisos RBAC por recurso (`users.read`, `crm.manage`, `agents.create`, `audit.read`).
- Valida `X-Tenant-Code` + `X-Ingest-Key` para ingesta de canales y ejecuta outbox transaccional (`FK-03`), ledger de consentimiento (`FK-04`), turnos recuperables (`FK-02`/`FK-07`) y control HITL CAS (`FK-06`/`FK-19`).
- Administra contactos canónicos, captura pública (`FK-28`), pipeline de oportunidades con control optimista (`FK-29`), propuestas tipadas IA `at-most-once` (`FK-17`/`FK-18`), campañas/conexiones delegadas (`FK-23`/`FK-24`/`FK-30`), webhooks HMAC/SSRF (`FK-11`), adjuntos privados (`FK-13`), agenda (`FK-22`), eventos de dominio (`FK-10`), KPIs consolidados (`FK-09`) y ciclo de privacidad (`export`, `erase`, `retention`, `FK-27`).
- Persiste documentos y chunks de contexto empresarial consumidos por `agent` mediante endpoints `/internal/*` autenticados con `X-Internal-Token`.

Límites documentados:

- Los endpoints públicos `/api/v1/agents` administran el catálogo multi-agente con revisiones inmutables, reglas, trazas y handoff; la inferencia y el simulador viven en `agent` y las acciones supervisadas en `/api/v1/ai-proposals`.
- El rate limit de ingesta opera por proceso; producción requiere límites distribuidos en ingress.
- Suite automatizada contra PostgreSQL 18 verificable localmente (`python -m unittest discover -s tests -v`).

## Inicio local

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env.local
uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload
```

Antes de iniciar, sustituye todos los valores `replace-with-*`. Para Docker:

```powershell
Copy-Item .env.example .env.local
docker compose --env-file .env.local up --build
```

## URLs

En el stack integrado solo se abren con el [archivo de diagnóstico](../../deploy/README.md#diagnóstico).

- OpenAPI: `http://localhost:8001/openapi.json`
- Swagger: `http://localhost:8001/docs`
- ReDoc: `http://localhost:8001/redoc`
- Liveness: `GET http://localhost:8001/healthz`
- Readiness DB: `GET http://localhost:8001/readyz`

`/readyz` ejecuta `SELECT 1` y responde `503` con el sobre de error estándar si PostgreSQL no está disponible. La imagen Docker y Compose usan `/readyz` como healthcheck; el worker comparte imagen, no expone HTTP y Compose comprueba su latido.

### Registros, latido y métricas

Los registros son JSON por salida estándar, con los mismos campos en todos los servicios: `time`, `level`, `service`, `logger`, `message`, `request_id`, `correlation_id`, `tenant_id`, `method`, `route`, `status`, `duration_ms` y `exception` (clase y líneas de código, sin el texto del error). Para seguir una operación entera:

```sh
docker compose logs --no-log-prefix | grep <correlation_id>
```

El worker actualiza `/tmp/kronflow-worker.heartbeat` antes de cada trabajo y la tabla `worker_heartbeats` cada 5 s. Sin latido durante 40 s, Compose lo marca `unhealthy`, pero no lo reinicia.

`GET /internal/metrics` (con el `operator_token` en `X-Internal-Token`, formato Prometheus) devuelve:

| Métrica | Qué indica |
| --- | --- |
| `kronflow_worker_up`, `kronflow_worker_heartbeat_age_seconds`, `kronflow_worker_last_cycle_age_seconds` | `up` vale 0 tras 45 s sin latido |
| `kronflow_jobs{kind,state}` | Trabajos sin terminar del outbox, turnos de WhatsApp y ciclo de vida, incluidos `unknown` y `failed` |
| `kronflow_jobs_oldest_due_seconds{kind}` | Antigüedad del trabajo pendiente más atrasado; los programados para más tarde no cuentan |
| `kronflow_queue_read_failures` | Tenants cuya cola no se pudo leer |
| `kronflow_http_requests_total`, `kronflow_http_request_duration_seconds` | Respuestas por ruta y código (incluye `429`) y latencia, desde el arranque del proceso |

No identifica tenants ni personas. No publiques esta ruta en un proxy.

En Compose el servicio se llama `operational` (alias de red `kronflow-operational`). Hasta el 2027-01-31 también resuelven los nombres previos al renombrado (`operational-service`, `kronflow-operational-service`, `flowkron-operational-service`) para que los `.env` privados sigan funcionando.

## Configuracion principal

| Variable | Proposito |
| --- | --- |
| `DATABASE_URL` | PostgreSQL. En Compose usa un [rol propio](../../deploy/README.md#roles-de-postgresql) |
| `AGENT_CALLER_TOKEN`, `BAILEYS_INTERNAL_TOKEN`, `MAIL_CALLER_TOKEN`, `BFF_CALLER_TOKEN`, `OPERATOR_TOKEN` | [Credenciales que recibe](../../deploy/README.md#credenciales-entre-servicios). Cada una abre solo sus rutas |
| `AGENT_SERVICE_TOKEN`, `BAILEYS_SERVICE_TOKEN` | Credenciales que envía a Agent y a Baileys. Sin la primera, el webchat usa la respuesta fija |
| `METRICS_ENABLED` | `false` desactiva `/internal/metrics` (por defecto `true`) |
| `JWT_*`, `INTERNAL_TOKEN` | Solo de versiones con Auth. Compose no las configura y sin ellas se rechaza a ese emisor |
| `CORS_ALLOWED_ORIGINS` | Origenes web permitidos |
| `OPERATIONAL_PORT` | Puerto host de Compose; no lo lee FastAPI |
| `ATTACHMENT_STORAGE_DIR` | Directorio de adjuntos privados. La imagen usa `/var/lib/kronflow/attachments` (volumen `kronflow-operational-attachments`, compartido con el worker porque los barridos de retención y borrado eliminan esos archivos) |
| `JWT_REVOCATION_REQUIRED` | Obligatorio con KronIAM |
| `CONTACT_NOTIFY_TO`, `CONTACT_RETENTION_DAYS` | Aviso de los mensajes del formulario público y días que se guardan, 180 por defecto |
| `PUBLIC_FORM_RATE_LIMIT_PER_MINUTE` | Envíos anónimos por formulario e IP por minuto (por defecto `10`; Redis si `REDIS_URL` está definido) |
| `CREDENTIAL_RATE_LIMIT_PER_MINUTE` | Peticiones por credencial de integración (leads, MCP y voz) por minuto. Por defecto `600`; al superarlo responde `429` con `Retry-After` |
| `TRUSTED_PROXY_COUNT` | Proxies delante del servicio que fijan `X-Forwarded-For`. Por defecto `0`, que ignora la cabecera. [Cuándo cambiarlo](../../deploy/README.md#gateway) |

Settings adicionales disponibles en `.env.example` y `app/core/config.py`: `APP_NAME`, `ENVIRONMENT`, `DEBUG`, `DATABASE_SCHEMA`, `DATABASE_GRANT_ROLE`, `DEFAULT_PAGE_SIZE`, `MAX_PAGE_SIZE`, `TENANT_MIGRATION_VERSION` e `INGEST_RATE_LIMIT_PER_MINUTE`.

## Contrato HTTP y límites

- Todas las respuestas JSON usan el sobre estándar (`success`/`data`/`meta` o `type`/`title`/`status`/`detail`/`error_code`/`errors`/`meta`). Los errores con detalle estructurado (p. ej. validación de workflows) devuelven `detail` legible y los hallazgos en `errors[]`; un error no controlado responde `500 OPERATIONAL_500_INTERNAL_ERROR` con `meta.request_id`, sin texto interno.
- `X-Request-ID` / `X-Correlation-ID` se aceptan si cumplen `[A-Za-z0-9._:-]{1,128}` y no son solo 7 a 15 dígitos (podrían ser un teléfono); en otro caso se genera un UUID. Se guardan con los trabajos del outbox y se envían a Agent, Mail y Baileys, nunca a terceros.
- Rutas no autenticadas (`/api/v1/public/*`, `/api/v1/forms/*`, `/api/v1/integrations/leads`, `/api/v1/mcp`) aceptan cuerpos de hasta 1 MiB (`413` si se excede); la ingesta WhatsApp mantiene su propio límite de 1 MiB y los adjuntos autenticados 10 MB.
- Los webhooks firmados (Meta, Shopify, Mercado Pago, Twilio) responden `400` ante JSON inválido o que no sea objeto.
- El webchat público (`/api/v1/public/webchat/*`) tiene CORS propio sin credenciales para funcionar embebido en sitios de clientes; la autorización real es la lista `allowed_origins` de cada widget. El resto de la API conserva `CORS_ALLOWED_ORIGINS`.
- El WebSocket `/api/v1/voice/media-stream/{call_id}` acepta la credencial en `X-KronFlow-Key` o `?api_key=`; los logs de uvicorn la redactan (`api_key=[REDACTED]`).

### Llamadas salientes

Toda llamada HTTP nueva usa [`app/core/outbound.py`](app/core/outbound.py): `request_external` si un tenant o un tercero influye en la dirección, `request_internal` si viene de la configuración. Una prueba falla si otro módulo abre conexiones por su cuenta.

## Operaciones

```powershell
python scripts/provision_test_tenant.py --auth-tenant-id 1 --tenant-slug demo-tenant --plan starter
python scripts/migrate_all_tenants.py
python scripts/rotate_ingest_key.py 1
python scripts/validate_tenant_schema.py
python scripts/validate_demo_seed.py
python scripts/reapply_erasure_tombstones.py
```

Los scripts de validacion crean schemas temporales dentro de la base configurada; ejecutalos unicamente en una base descartable/autorizada.

Para tenants existentes, despues de agregar nuevas tablas tenant activas se debe ejecutar `python scripts/migrate_all_tenants.py` o `POST /internal/migrations/run-all`.

## Protocolo y licencia

La auditoría integral del servicio (inventario de endpoints, integraciones, roadmap y evidencias) está en [AUDIT.md](AUDIT.md). Las fronteras entre servicios están en [ARCHITECTURE.md](../../ARCHITECTURE.md); las reglas agénticas y de validación viven en [AGENTS.md](../../AGENTS.md) y [.agents/skills/backend-multitenant/SKILL.md](../../.agents/skills/backend-multitenant/SKILL.md). Distribuido bajo [Apache License 2.0](../../LICENSE). No incluyas secretos, ingest keys ni datos personales en documentación o logs.

## Ciclo de vida de tenants

Activo por defecto. Cada cambio se guarda como un trabajo en `tenant_lifecycle_jobs` y se aplica una sola vez, aunque se repita la petición o se caiga el proceso.

| Operación | Quién la pide | Condiciones y efecto |
| --- | --- | --- |
| `provision` | Alta de empresa | Crea o actualiza el runtime sin recrear el schema |
| `suspend`, `activate` | Administración | Suspender corta el acceso y desconecta WhatsApp. Activar exige que la desconexión haya terminado |
| `rotate` | Empresa | Solo activa. La clave se muestra una vez: si se pierde, hay que rotar de nuevo |
| `demo` | Alta en la demo | Datos sintéticos, con `TENANT_LIFECYCLE_DEMO=true` |
| `start`, `stop` | Empresa | Vincular y desconectar WhatsApp. La intención se guarda antes de llamar a Baileys |
| `purge` | Administración | Solo suspendida, desconectada y con la espera vencida |

Solo se almacenan metadatos y huellas, sin QR, claves ni sesiones. Los recibos de purga se conservan para no reutilizar identificadores. El worker repite los pendientes con esperas de hasta 300 segundos y consulta antes el estado de Baileys. No hay una transacción común con Baileys: se busca llegar al estado pedido.

**Pausa.** `TENANT_LIFECYCLE_PAUSED=true` en API y worker responde `503` a estas operaciones y detiene los reintentos. Los pendientes se ven con `SELECT tenant_id, operation, state, attempts, available_at FROM tenant_lifecycle_jobs WHERE state = 'pending' ORDER BY available_at`. Al quitarla, continúan.

## Contacto de la landing

Los mensajes son de la instalación, no de una empresa. El navegador pide un código en `/api/v1/contact/csrf`, que recibe también en una cookie, y lo devuelve en `X-CSRFToken` al enviar. Como máximo, 5 mensajes por minuto y dirección. Repetir un envío con la misma clave devuelve el mismo recibo.

El mensaje se guarda antes de avisar. Con `CONTACT_NOTIFY_TO`, el worker envía por Mail solo la referencia, sin contenido ni datos de quien escribe. Se borran a los 180 días. Los atiende la [administración](#administración-de-la-instalación).

## Privacidad de producto

Fotos y logos se guardan en PostgreSQL y se copian con él. El registro de administración se conserva 365 días.

`product_erasures` anota a quien pidió borrar sus datos. **Tras restaurar una copia**, `python scripts/reapply_erasure_tombstones.py` vuelve a borrar a quien ya lo había pedido. Conservar ese diario fuera de la copia: si la copia es anterior a la baja, no la contiene.
