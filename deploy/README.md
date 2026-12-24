# KronFlow Deployment (`deploy/`)

El [Compose raíz](../compose.yaml) (`kronflow-stack`) incluye este directorio. Ejecuta `docker compose up --build --wait` desde la raíz del repositorio para levantar `auth`, `operational`, `agent`, `app`, `landing`, `postgres`, `redis`, `mail`, `baileys`, `kroniam`, `bff` y `gateway`. El CRM está en `https://crm.kronflow.localhost:8443`. Para el entorno demo con el superusuario inicial de BLANDSKRON y contexto de ejemplo, usa `docker compose -f compose.demo.yaml up --build --wait`. Consulta [la guía raíz](../README.md) y [el historial de migración](../CHANGELOG.md).

## KronIAM

[kroniam.yml](compose/kroniam.yml) forma parte del stack normal y de la demo, en su perfil de producción: PostgreSQL propio, secretos en archivos y el gateway como única puerta. No requiere pasos previos. **Se puede entrar al CRM con una cuenta de KronIAM o con una de Auth**, que son personas distintas aunque compartan correo. Auth se retira al final del [roadmap](../ARCHITECTURE.md#solo-kroniam-sin-convivencia). Con KronIAM apagado, las sesiones de Auth siguen funcionando.

El primer arranque crea al propietario `admin@example.com`, o el de `KRONIAM_OWNER_EMAIL`, sin contraseña conocida. Para elegirla, pedir un enlace de un solo uso, válido 15 minutos, y abrirlo. En la demo, añadir `-f compose.demo.yaml` después de `docker compose`.

```sh
docker compose exec kroniam kroniam recover owner --email admin@example.com
```

| Servicio | Qué hace |
| --- | --- |
| `kroniam-postgres` | Base propia, en una red que solo comparte con KronIAM. Este entra con un rol sin privilegios de administración |
| `kroniam-init` | Migra, crea al propietario y [registra los clientes](#clientes-de-kronflow). Repetirlo no cambia nada |
| `kroniam-clients` | Entrega al BFF y a las API los identificadores de sus clientes y de la organización predeterminada, la única que puede entrar. Los tres esperan a que termine |
| `kroniam` | Consola y OpenID Connect. Solo cree la dirección del cliente que le da el gateway |
| `kroniam-maintenance` | Borra una vez al día sesiones, tokens y auditoría caducados |

- **Dirección:** `https://id.kronflow.localhost:8443`, provisional hasta elegir el dominio definitivo. Sale de `GATEWAY_IDENTITY_HOST` y `GATEWAY_PORT` y es también el issuer: **cambiarla después obliga a crear otra instancia.** Elegirla antes del primer arranque.
- **Primer administrador de KronFlow:** quien entra al CRM con ese mismo correo, **verificado** en KronIAM. El propietario se crea sin verificar: hace falta configurar antes el correo de KronIAM y abrir el enlace de confirmación en su página de cuenta. Sin él, todo funciona salvo cambiar planes.
- **Dirección interna:** Operational, Agent y el BFF usan `http://kroniam:8000`, dentro de la red `identity`, y ven el mismo issuer público. Solo admiten HTTP hacia los nombres que Compose les indica.
- **Datos:** volúmenes `kroniam-postgres-18-cluster` y `kroniam-instance`. Las claves están en `kronflow-kroniam-config`: **sin su `master_key`, una copia de la base no sirve.** Copiar los tres y guardar esa clave aparte. La restauración se ensaya en la tarea F2-04.
- **Versión:** `latest` sigue la rama principal de KronIAM y puede fallar por un cambio suyo. `KRONIAM_IMAGE=blandskron/kroniam:1.0.1` la fija. **Fijarla es obligatorio antes de la primera persona real.** Para actualizar, copiar antes los volúmenes y ejecutar `docker compose pull` y `docker compose up --wait`: migra la base y no hay vuelta atrás sin la copia.

### Clientes de KronFlow

`init` escribe dos manifiestos y KronIAM los aplica en cada arranque. Cada API es una aplicación con su propia audiencia, y cada cliente tiene su secreto.

| Cliente | Quién lo usa | Para qué |
| --- | --- | --- |
| `operational-web`, `agent-web` | BFF | Entrada y renovación. Retorno exacto: `<CRM>/bff/callback` y, al salir, `<CRM>/login` |
| `operational-api` | Operational | Comprobar los tokens de `https://operational.kronflow.internal` |
| `agent-api` | Agent | Comprobar los tokens de `https://agent.kronflow.internal` |

Las audiencias son nombres, no direcciones. Si cambia el host del CRM, los retornos se actualizan en el siguiente arranque.

Rotar un secreto, por ejemplo `operational-api`:

1. `docker compose run --rm init python /initialize.py rotate client operational-api`
2. `docker compose run --rm kroniam-init`. Desde aquí solo vale el nuevo.
3. Reiniciar a quien lo usa: `docker compose restart operational` (`agent` o `bff` en los demás).

KronIAM no admite dos secretos a la vez. Entre los pasos 2 y 3 ese servicio no puede comprobar ni renovar tokens: fueron unos 8 segundos en Operational. Las sesiones y los tokens emitidos siguen valiendo.

### KronIAM remoto

Para usar otra instancia, con HTTPS y un certificado de confianza:

1. En `.env`, `KRONIAM_ISSUER=https://id.example.org`, sin barra final, y `KRONIAM_REPLICAS=0`. Ejecutar `docker compose run --rm init`.
2. Llevar por un canal cifrado la carpeta `clients` del volumen `kronflow-kroniam-config`, que contiene secretos, y registrar allí cada manifiesto: `kroniam register-application operational.toml` y lo mismo con `agent.toml`. Borrarla del servidor al terminar.
3. Con los cuatro `client_id` que responde, `KRONIAM_CLIENT_IDS=operational-web=…,operational-api=…,agent-web=…,agent-api=…`, `KRONIAM_ORGANIZATION=<uuid>` y `docker compose up --wait`. El UUID aparece en la dirección de su consola, `/console/organizations/<uuid>/`.

Una instancia de KronIAM sirve a un solo KronFlow: los códigos y las audiencias son únicos.

### Desactivar la entrada con KronIAM

`EXTERNAL_IDENTITY_ENABLED=false` en `.env`, `docker compose up --wait` y `docker compose stop bff`. Las API rechazan esas cuentas al momento y Auth no cambia. Las empresas creadas con KronIAM se conservan y vuelven al quitar la variable. El CRM sigue mostrando el botón, que avisa de que no está disponible.

### Actualizar desde el KronIAM de `localhost:8090`

`docker compose up --build --wait --remove-orphans`. La instancia anterior usaba SQLite y su issuer no se puede cambiar, así que **se crea otra**: pedir de nuevo el enlace del propietario. El volumen `kroniam-data` queda intacto. `KRONIAM_PORT` ya no se usa. Para volver, desplegar la versión anterior: recupera aquella instancia y los volúmenes nuevos se conservan.

## Gateway

[gateway.yml](compose/gateway.yml) es la **única entrada**: HTTPS, con NGINX y una [lista cerrada de rutas](../ARCHITECTURE.md#rutas-del-gateway). Ningún otro servicio de KronFlow publica un puerto. La configuración es [un solo archivo](gateway/nginx.conf.template).

| Dirección local | Destino |
| --- | --- |
| `https://kronflow.localhost:8443` | Landing y formulario de contacto |
| `https://crm.kronflow.localhost:8443` | CRM, sus imágenes en `/media/` y las tres API bajo `/auth`, `/operational` y `/agent` |
| `https://api.kronflow.localhost:8443` | Webhooks, formularios, webchat, MCP, ingesta y voz |
| `https://id.kronflow.localhost:8443` | [KronIAM](#kroniam) |

- **Certificado:** `gateway-cert` crea uno propio, válido un año, y lo renueva al arrancar cuando le quedan menos de 30 días o cambian los hosts. Si el gateway ya estaba en marcha, reiniciarlo para que lo use. El navegador avisará de que no lo conoce: aceptarlo en cada dirección la primera vez. Solo sirve en este equipo.
- **Certificado propio:** poner `tls.crt` y `tls.key` en una carpeta, legibles por el usuario 101, e indicarla en `KRONFLOW_TLS_MOUNT`. Nunca se sustituye. Tras renovarlo, `docker compose exec gateway nginx -s reload -c /etc/nginx/conf.d/nginx.conf`.
- **Hosts y puerto:** `GATEWAY_LANDING_HOST`, `GATEWAY_CRM_HOST`, `GATEWAY_API_HOST`, `GATEWAY_IDENTITY_HOST` y `GATEWAY_PORT`. Las direcciones públicas salen de ellos. Tras cambiarlos, usar `--build`: el CRM y la landing las llevan dentro. Con el puerto 443, indicar además `APP_PUBLIC_URL`, `LANDING_PUBLIC_URL`, `PUBLIC_API_BASE_URL` y `PRODUCT_MEDIA_ORIGIN` sin puerto. Un `.env` que fije `DJANGO_ALLOWED_HOSTS` debe incluir los hosts de la landing y del CRM.
- **Proveedores y sitios de clientes:** sus direcciones son las del host de la API con la misma ruta de siempre, por ejemplo `/api/v1/public/webhooks/meta/whatsapp`, `/api/v1/public/webchat/<clave>` o `/api/v1/webhooks/resend`. `*.localhost` solo existe en este equipo: para recibirlos hace falta un dominio y un certificado públicos.
- **IP del cliente:** el gateway sustituye `X-Forwarded-For` por la dirección real, y Auth y Operational la usan con `TRUSTED_PROXY_COUNT=1`, su valor por defecto en Compose.
- **Límites:** 50 peticiones por segundo y cliente, con ráfagas de 200, y después `429`. No se aplica a páginas, imágenes, webhooks de proveedores ni ingesta, que limita cada servicio.
- **Registros:** una línea JSON por petición con la ruta de la tabla, el estado y la duración. Sin dirección IP, URL ni consulta. Un servicio caído se ve como `502` o `504`.
- **Actualizar NGINX:** la imagen va fijada por digest. Cambiar etiqueta y digest juntos en `gateway.yml`.

### Actualizar desde los puertos directos

1. Hacer una copia y revisar el `.env` privado. Vaciar `API_PUBLIC_URL`, `OPERATIONAL_API_PUBLIC_URL`, `AGENT_CORE_API_PUBLIC_URL`, `APP_PUBLIC_URL` y `LANDING_PUBLIC_URL` si apuntan a `localhost:80xx`, y cambiar `TRUSTED_PROXY_COUNT=0` por `1`. Con `0`, todas las personas cuentan como un solo cliente en los límites.
2. `docker compose up --build --wait --remove-orphans`.
3. Entrar en `https://crm.kronflow.localhost:8443`. **Hay que iniciar sesión otra vez:** el navegador guarda la sesión por dirección. Las sesiones abiertas en la anterior dejan de cargar datos, y sus tokens caducan solos.
4. Opcional: quitar la red anterior con `docker network rm kronflow-stack_kronflow-network` (`kronflow-demo_…` en la demo).

Los datos no cambian. Las fotos y los logos guardados con la dirección antigua se muestran desde la nueva.

### Diagnóstico y vuelta atrás

[diagnostics.yml](compose/diagnostics.yml) abre los puertos de antes (`8000`, `8001`, `8002`, `8080`, `8081`, `15432` y `6379`), siempre en 127.0.0.1. Sirve para depurar, para Swagger y Django Admin, y para `ng serve`, cuya configuración de desarrollo los usa:

```sh
docker compose -f compose.yaml -f deploy/compose/diagnostics.yml up --wait
```

En la demo, cambiar `compose.yaml` por `compose.demo.yaml`. Para cerrarlos, repetir el arranque sin ese archivo.

Para volver a usar el CRM por `http://localhost:8081`, arrancar así y con `--build` tras poner en `.env`:

```dotenv
API_PUBLIC_URL=http://localhost:8000/api/v1
OPERATIONAL_API_PUBLIC_URL=http://localhost:8001/api/v1
AGENT_CORE_API_PUBLIC_URL=http://localhost:8002/api/v1
APP_PUBLIC_URL=http://localhost:8081
LANDING_PUBLIC_URL=http://localhost:8080
PRODUCT_MEDIA_ORIGIN=http://localhost:8000
TRUSTED_PROXY_COUNT=0
```

## Redes

[networks.yml](compose/networks.yml) define quién puede hablar con quién. Una red interna no tiene salida a Internet ni publica puertos.

| Servicio | `edge` | `services` | `data` (PostgreSQL) | `cache` (Redis) | `identity` (KronIAM) | `egress` (Internet) |
| --- | --- | --- | --- | --- | --- | --- |
| `gateway` | Sí, y publica por `public` | — | — | — | — | — |
| `app`, `landing` | Sí | — | — | — | — | — |
| `auth` | Sí | Sí | Sí | Sí | — | Sí |
| `operational` | Sí | Sí | Sí | Sí | Sí | Sí |
| `operational-worker` | — | Sí | Sí | Sí | — | Sí |
| `agent`, `bff` | Sí | Sí | — | Sí | Sí | Sí |
| `mail` | Sí | Sí | — | Sí | — | Sí |
| `baileys` | — | Sí | — | — | — | Sí |
| `postgres` | — | — | Sí | — | — | — |
| `redis` | — | — | — | Sí | — | — |
| `kroniam` | — | — | — | — | Sí | Por `kroniam-network` |

KronIAM tiene dos redes más: `kroniam-network`, con el gateway, e `identity-data`, con `kroniam-postgres` y `kroniam-maintenance`. Por `identity` alcanza los puertos de Operational, Agent y el BFF, cuyas rutas piden credencial. El smoke comprueba la matriz desde dentro de cada contenedor.

## Referencia de Auth y restauración

Usar una exportación limpia de Git y un proyecto Docker nuevo para cada ensayo. No copiar archivos locales privados. [Inventario y criterios](../ARCHITECTURE.md#roadmap-de-migración-a-kroniam).

Desde la raíz de esa exportación, con Python 3.12 y las dependencias de Auth, ejecutar `python deploy/bootstrap/iam_baseline.py`. El ensayo compara [la referencia](bootstrap/iam_baseline.json) con las rutas DRF, el hash del esquema y los modelos cargados. Usa SQLite en memoria y claves de prueba temporales. Solo usar `--record` para una actualización deliberada tras revisar cambios de contrato y versiones de dependencias. Ejecutar además `python -m unittest discover -s tests -p test_operational_restore.py -v` en backend/operational con las dependencias de desarrollo y KRONFLOW_TEST_POSTGRES_BIN apuntando al directorio de binarios de PostgreSQL, como usuario sin privilegios.

## Ensayo de corte administrativo

Ejecutar [admin_cutover_smoke.py](bootstrap/admin_cutover_smoke.py) desde una exportación limpia de Git en un contenedor descartable sin acceso a red externa. La imagen local de pruebas debe incluir Python 3.12, las dependencias de Auth y Operational, redis-server y los binarios PostgreSQL en PATH. Ejecutar con un usuario sin privilegios, `--init --rm --network none --tmpfs /tmp:rw,mode=1777` y la exportación montada en solo lectura en /repo. Desde /repo ejecutar `python -B deploy/bootstrap/admin_cutover_smoke.py` con aserciones activas. No montar configuración, datos ni claves reales.

El script crea tres clústeres PostgreSQL independientes para identidad, administración y runtime, un Redis local, claves temporales y dos procesos de Operational en loopback. Comprueba el flujo DRF, la pérdida de una respuesta después de proponer la escritura, dos tenants y dos propietarios a la vez, el alta, la purga, el delta inverso y la retirada de las barreras. Simula el envío de la invitación. La tarea 13 ejercita por HTTP la provisión del plan y la repetición de la rotación. [Secuencia del piloto](../backend/auth/README.md#piloto-administrativo-de-la-tarea-12).

Para un laboratorio vacío, Compose propaga `TENANT_LIFECYCLE_ENABLED` a Auth, Operational y su worker. El valor predeterminado es false. Mantener los tres sincronizados y aislar las rutas internas de la red pública. La siembra requiere además el override demo y la solicitud del bootstrap local. Para ensayar exclusivamente con datos sintéticos la purga, inyectar un secreto efímero independiente `TENANT_LIFECYCLE_PURGE_TOKEN` solo en Auth y la API Operational mediante un override privado externo. El stack base no lo proporciona. Consultar [pausa y reversión](../backend/operational/README.md#ciclo-de-vida-de-tenants).

## Módulos Compose

- `compose/bootstrap.yml`: servicio `init` que genera y preserva credenciales por volumen (`/bootstrap/*`).
- `compose/infrastructure.yml`: servicios `postgres` (PostgreSQL 18), `postgres-roles` ([un rol por servicio](#roles-de-postgresql)) y `redis` (Redis 7, [un usuario por servicio](#usuarios-de-redis)).
- `compose/backend.yml`: construye `auth`, `operational`, `operational-worker` y `agent` desde `../../backend/*` y comparte la clave pública JWT por volumen read-only.
- `compose/frontend.yml`: construye `landing` y `app` desde `../../frontend/*`.
- `compose/email.yml`: ejecuta `mail`, sin acceso a PostgreSQL, con su usuario de Redis y la base 1.
- `compose/whatsapp.yml`: ejecuta [baileys](../backend/baileys/README.md) en la red interna; las sesiones vinculadas persisten en `baileys-lab-sessions`.
- `compose/networks.yml`: las [redes](#redes) de todos los módulos.
- `compose/bff.yml`: ejecuta [bff](../backend/bff/README.md), la sesión de KronIAM.
- `compose/diagnostics.yml`: opcional, [abre los puertos directos](#diagnóstico-y-vuelta-atrás) en este equipo.
- `compose/gateway.yml`: ejecuta [gateway](#gateway) y `gateway-cert`, que crea el certificado local.
- `.env.example`: overrides opcionales equivalentes a los de la raíz.

## Roles de PostgreSQL

`postgres-roles` ejecuta [database_roles.sql](bootstrap/database_roles.sql) en cada arranque, antes que Auth y Operational. Es repetible y solo cambia lo que falta.

| Rol | Alcanza | No puede |
| --- | --- | --- |
| `kronflow_auth_service` | `auth_` | Leer `operational`, `public` ni los tenants. Crear schemas o roles |
| `kronflow_operational_service` (API y worker) | `operational`, `public`, `tenant_*` y crear schemas | Leer `auth_`. Crear roles |
| `kronflow_admin`, o `flowkron_admin` en instalaciones antiguas | Todo. Es el superusuario, reservado al operador | — |

- **Actualizar:** hacer una copia y ejecutar `docker compose up --build --wait --remove-orphans`. El primer arranque traspasa la propiedad de las tablas existentes; espera hasta 60 s si alguna está en uso y, si no lo consigue, no cambia nada y falla. Los schemas ajenos a KronFlow no se tocan.
- **`.env` privado:** `DATABASE_URL` y `OPERATIONAL_DATABASE_URL` tienen prioridad. Si apuntan al superusuario, vaciarlas para usar los roles.
- **Base propia:** ejecutar el mismo SQL con `psql` como superusuario, dando las seis variables que indica su cabecera, y escribir después las dos URL.
- **Restaurar:** cargar la copia como operador con `--no-owner --no-privileges` y ejecutar `docker compose run --rm postgres-roles`, que asigna los propietarios, antes de iniciar los servicios.
- **Rotar una contraseña:** borrar `auth_password` u `operational_password` del volumen `kronflow-postgres-config` y ejecutar `docker compose up --wait --force-recreate`.
- **Volver atrás:** desplegar la versión anterior. Usa el superusuario, que conserva el acceso a todo.

## Usuarios de Redis

`init` genera una contraseña por servicio y escribe los permisos en el volumen `kronflow-redis-config`. Sin contraseña no se entra. Cada usuario solo tiene los comandos que su código usa: [initialize.py](bootstrap/initialize.py).

| Usuario | Claves | Caducidad |
| --- | --- | --- |
| `auth` | `:1:*` (caché de Django: límites y códigos de un solo uso) y `*:jwt_revoked:*` | Hasta 24 h |
| `operational` (API y worker) | `kronflow:ingest_rl:*`. Solo lectura de `*:jwt_revoked:*` | 65 s |
| `agent` | Solo lectura de `*:jwt_revoked:*` | — |
| `mail` | `email-gateway:*` | Idempotencia 24 h, webhooks 7 días |
| `bff` | `kronflow:bff:*` (sesiones cifradas), en la base 3 | Hasta 8 h |
| `operator` | Todas. Para el healthcheck y el operador | — |

- **Entrar como operador:** `docker compose exec redis sh -c 'REDISCLI_AUTH="$(cat /run/kronflow/operator_password)" redis-cli --user operator'`.
- **Persistencia:** Redis guarda en disco al parar y, si hay cambios, cada 60 s. Un corte brusco puede perder el último minuto, incluida una revocación. Nunca expulsa claves para hacer sitio.
- **Actualizar:** `docker compose up --build --wait --remove-orphans`. Datos y sesiones se conservan. Los `REDIS_URL` y `JWT_REVOCATION_REDIS_URL` sin contraseña que apunten al Redis incluido, como el del antiguo `.env.example`, se ignoran.
- **Redis propio:** indicar en esas dos variables una dirección externa. Los permisos por servicio quedan entonces a cargo del operador.
- **Rotar una contraseña:** borrar `<usuario>_password` del volumen `kronflow-redis-config` y ejecutar `docker compose up --wait --force-recreate`.
- **Volver atrás:** desplegar la versión anterior, que lee los mismos datos sin contraseña.

## Credenciales entre servicios

`init` genera una credencial para cada pareja y entrega a cada servicio solo las suyas. La de una pareja recibe `401` o `403` en las rutas de otra. El registro `request_completed` indica en `caller` quién llamó.

| Llama | Recibe | Rutas |
| --- | --- | --- |
| Auth | Operational | Ciclo de vida del tenant, contacto, privacidad y datos de la demo |
| Auth | Baileys | Sesión de WhatsApp |
| Agent | Operational | Contexto del agente y estado del tenant |
| Operational (API y worker) | Agent | Turnos del webchat |
| Operational (API y worker) | Baileys | Mensajes y sesión de WhatsApp |
| Baileys | Operational | Ingesta de WhatsApp |
| Baileys | Agent | Turnos de WhatsApp |
| Mail | Operational | [Rebotes y quejas](../backend/mail/README.md#rebotes-y-quejas) de correo |
| BFF | Operational | Quién es la persona que entra con KronIAM, alta de su empresa e invitaciones |
| Operador | Operational, Agent y Baileys | Métricas, migraciones y sesión de laboratorio. Una credencial por servicio, en su archivo `operator_token` |

- **Actualizar:** `docker compose up --build --wait --remove-orphans`. No hay que configurar nada.
- **Valores propios:** `OPERATIONAL_INTERNAL_TOKEN` es la credencial de Auth hacia Operational, y `BAILEYS_INTERNAL_TOKEN` la de Baileys hacia Operational. Las demás siempre se generan.
- **Correo:** Mail identifica a cada cliente de `INTERNAL_CLIENTS_JSON`. Para separar el worker de Auth, crear un segundo cliente y poner su clave en `OPERATIONAL_MAIL_INTERNAL_API_KEY`.
- **Fuera de Compose:** cada servicio necesita ahora todas sus credenciales. Los nombres están en la configuración de [Operational](../backend/operational/README.md#configuracion-principal), [Agent](../backend/agent/README.md#configuración) y [Baileys](../backend/baileys/README.md#configuración).
- **Volver atrás:** desplegar la versión anterior. Vuelve a compartir las credenciales por sí sola.

Rotar una pareja sin cortar el servicio, por ejemplo `baileys operational` (quien llama y quien recibe):

1. `docker compose run --rm init python /initialize.py rotate baileys operational`. El receptor admitirá la credencial nueva y la anterior.
2. Reiniciar el receptor: `docker compose restart operational`. Cuando esté sano, reiniciar a quien llama: `docker compose restart baileys`.
3. `docker compose run --rm init python /initialize.py retire baileys operational` y reiniciar otra vez el receptor. La anterior deja de servir.

Si quien llama es Operational, reiniciar también `operational-worker`. Si la credencial viene de una variable, cambiarla ahí y recrear los servicios, y después ejecutar el paso 3.

## Validación y seguridad

```sh
docker compose --env-file .env.example config --quiet
docker compose -f compose.demo.yaml --env-file .env.example config --quiet
```

- **Smoke E2E descartable:** `docker compose -f compose.yaml -p kronflow-smoke up --build --wait --wait-timeout 180 && python deploy/bootstrap/smoke.py kronflow-smoke --standard` (y repetir con `compose.demo.yaml` sin `--standard`; desmontar con `docker compose ... -p kronflow-smoke down`).
- **Actualizar un stack existente tras los renombrados (`auth-service` → `auth`, `operational-service` → `operational`):** usa `docker compose up --build --wait --remove-orphans`; sin `--remove-orphans` los contenedores con el nombre anterior siguen corriendo y retienen los puertos 8000/8001. Antes de actualizar, copia los adjuntos privados del contenedor anterior (`/app/.kronflow_attachments`) al volumen `kronflow-operational-attachments`, que ahora comparten `operational` y `operational-worker`.
- **Restauración de backups y tombstones (`FK-15` / `PRV-028`):** tras cualquier `pg_restore`, ejecuta `python backend/operational/scripts/reapply_erasure_tombstones.py` para reaplicar `public.privacy_erasure_tombstones` y garantizar cero resurrección de PII suprimida.
- **Seguridad:** nunca ejecutes `docker compose config` sin `--quiet` en logs compartidos (puede exponer secretos), nunca montes la clave privada JWT en `operational` o `agent`, y recuerda que los defaults incluidos están pensados para desarrollo en loopback. Antes de producción revisa [RELEASE_READINESS.md](../RELEASE_READINESS.md), [AGENTS.md](../AGENTS.md) y [.agents/skills/compose-deploy-and-ci/SKILL.md](../.agents/skills/compose-deploy-and-ci/SKILL.md).

## Traslado de contacto

Piloto de la tarea 14 para un máximo de 500 mensajes y dentro de los límites HTTP de la instalación. No ejecutar sobre datos reales sin autorización y respaldo. Configurar el mismo CONTACT_MODE en Auth, API y worker. Proporcionar CONTACT_INTERNAL_TOKEN independiente por un gestor de secretos a Auth y API. Usar red privada o TLS para el servicio remoto. Para ensayos sin correo real dejar CONTACT_NOTIFY_TO vacío.

1. Mantener auth por defecto. En Compose raíz la landing se compila con CONTACT_API_BASE_URL=/product. El proxy conserva Host y reemplaza X-Forwarded-For. Con TRUSTED_PROXY_COUNT=0 el límite se comparte por IP del proxy. Solo confiar en cabeceras si se impide el acceso directo al backend y se conoce la cadena completa.
2. Drenar notificaciones, detener entradas, tareas de retención y escritores antiguos. Reiniciar los tres procesos en paused. Ejecutar en Auth `python manage.py contact_cutover product`. Bajo bloqueo se compara cada campo incluyendo fecha, ID, estado y consentimiento antes de retirar las filas originales. El traslado íntegro incluye el delta final.
3. Con igualdad verificada reiniciar en product. Comprobar recepción, exportación y borrado con datos sintéticos. Ante fallo mantener la pausa, cotejar ambos destinos y confirmar cuál conserva las filas antes de reanudar. No hay transacción distribuida ni combinación automática de conjuntos distintos.
4. Para revertir, drenar, pausar y ejecutar `python manage.py contact_cutover auth`. Se restaura el conjunto vigente, se ajusta la secuencia y se confirma la copia antes de limpiar Operational. Reiniciar en auth y reconstruir la landing con CONTACT_API_BASE_URL apuntando al origen anterior. No restaurar una copia anterior a una baja ni repetir solicitudes en tránsito.

Ejecutar `python -B deploy/bootstrap/admin_cutover_smoke.py --contact` en el mismo laboratorio aislado de la tarea 13. El script crea registros sintéticos, comprueba el corte por HTTP y revierte con el estado posterior a las bajas.

## Piloto de privacidad de producto

En una exportación limpia y el entorno aislado del ensayo administrativo, ejecutar `python -B deploy/bootstrap/admin_cutover_smoke.py --privacy`. Requiere las dependencias de ambos servicios, PostgreSQL 17, Redis y un contenedor sin red externa. El ensayo separa las bases de identidad, administración y producto. Usa almacenamiento temporal de medios y no necesita KronIAM.

1. Usar bases y medios descartables. Configurar PRODUCT_PRIVACY_TOKEN con el mismo secreto exclusivo en Auth y la API Operational mediante el gestor de secretos, distinto del token interno. Limitar las rutas internas a red privada y usar TLS fuera del host. Configurar PRODUCT_MEDIA_ORIGIN para reconstruir enlaces al revertir.
2. Mantener PRODUCT_PRIVACY_MODE=auth por defecto. Para ensayar detener entradas, escritores, administración y retención. Bloquear la publicación directa de /media/profiles/ en el servidor de medios durante el piloto. Guardar por separado las bajas confirmadas y copias coherentes de datos y archivos. Reiniciar la fachada en paused. Esta bandera no sustituye el drenaje de procesos.
3. En Auth ejecutar `python manage.py privacy_cutover product`. Verificar conteo, huellas y paridad. Ante errores mantener la pausa y conciliar. Solo tras verificar, reiniciar en product. Probar exportación propia, permisos de equipo, avatar y auditoría cruzada. La copia local se mantiene para compatibilidad durante la transición.
4. Para restaurar, aislar primero el destino. Recuperar las bajas de Auth y el diario product_erasures desde una fuente posterior a la copia. Conservar identificadores y volver a aplicar las revocaciones de Auth antes de reabrir. Para revertir las lecturas ejecutar en paused `python manage.py privacy_cutover auth`, comprobar los archivos reconstruidos y las bajas, y solo entonces volver a auth. Si se perdió el diario o aparecen usuarios activos con bajas no levantar el servicio.

KronIAM es independiente de PRODUCT_PRIVACY_MODE. No configurar su issuer en ese ensayo.

## Laboratorio OIDC de la tarea 21

El [ejecutor](bootstrap/oidc-lab/run.py) requiere Docker, Python 3.11 o posterior y la imagen oficial indicada en [kroniam.yml](compose/kroniam.yml). Usa una instancia desechable, no la del stack. Desde la raíz del repositorio, con Docker activo, ejecutar lo siguiente.

```sh
docker build -t kf-oidc-client:lab deploy/bootstrap/oidc-lab
python deploy/bootstrap/oidc-lab/run.py
```

Con `local` se ejecuta solo la prueba de loopback. Con `tls` se ejecutan el escenario HTTPS y una segunda conexión de cliente independiente. Los dos manifiestos [KronFlow](bootstrap/oidc-lab/kronflow.toml) y [Agent](bootstrap/oidc-lab/agent.toml) declaran recursos distintos, un cliente web confidencial y dos clientes de introspección. Cada registro se repite en una instancia nueva. La CLI genera secretos separados en tmpfs. Solo el proceso servidor del cliente los recibe por entrada estándar. El navegador usa un formulario de acceso de laboratorio y el callback de loopback escucha únicamente en 127.0.0.1.

- Local usa `http://localhost:8000` en una red compartida exclusivamente por los contenedores del ensayo. El puerto no se publica en el host.
- TLS usa `https://id.example.test:8443`. Chromium y Node confían en el certificado efímero del proxy mediante sus almacenes de confianza. El proveedor se encuentra en otra dirección de la red interna de Docker. No se desactiva la verificación TLS. No se usa la instancia del stack.
- Solo el ejecutor de las instancias efímeras ordena rotaciones. Primero comprueba el solapamiento. Para verificar un cambio de firma en la misma ejecución usa el procedimiento de reemplazo inmediato en esa misma instancia desechable y vuelve a descubrir las claves. No ejecutar el procedimiento de emergencia en una instancia compartida.

Al final, [contract.mjs](bootstrap/oidc-lab/contract.mjs) comprueba `amr`, `acr`, `auth_time`, `organization`, la política de segundo factor y la salida por `POST`. Maneja la consola de KronIAM por sus textos visibles: si falla tras actualizar la imagen, revisar primero si cambiaron.

### Consumidor remoto independiente

`python deploy/bootstrap/oidc-lab/run.py remote` inicia exclusivamente el cliente contra un proveedor de ensayo ya preparado. Pasar por stdin desde un gestor de secretos un objeto JSON con `issuer` HTTPS sin barra final, `resource`, `callback`, `logout`, `email`, `password` sintéticos y `clients` con tres objetos `browser`, `operational` y `agent`, cada uno con `id` y `secret`. Configurar las URL de los manifiestos, certificados de confianza pública y un usuario de prueba que pueda consentir. No colocar el JSON en el repositorio, los argumentos ni los logs. Este modo no administra el proveedor ni cambia sus claves. No usar credenciales de clientes de producción.

Para revertir, detener el ensayo. En una terminación normal el ejecutor retira los contenedores y la red que creó. Los datos se descartan con tmpfs. Ante interrupción revisar los recursos del proyecto con prefijo kf21 y retirar únicamente los del ensayo. En modo remoto retirar los tres clientes y el usuario sintético en el proveedor de ensayo. La imagen del cliente puede eliminarse cuando se deje de utilizar. Los contratos de Auth y la configuración de confianza del CRM permanecen intactos.

## Laboratorio de APIs de la tarea 22

[run_apis.py](bootstrap/oidc-lab/run_apis.py) comprueba tokens reales de KronIAM contra Auth, Operational y Agent. Requiere Docker, Git y Python 3.11 o posterior. Desde la raíz del repositorio, ejecutar lo siguiente.

```sh
docker build -t kf-oidc-client:lab deploy/bootstrap/oidc-lab
python deploy/bootstrap/oidc-lab/run_apis.py
```

El ensayo cubre ambos emisores: cada API rechaza un token de Auth por el canal de KronIAM y al revés, responde `401` a un token no válido y `503` si el proveedor o el contexto no responden. Operational sirve el contexto y Agent se lo pregunta.

La imagen de prueba solo recibe archivos que Git versiona o versionaría, por lo que excluye `.env` y claves locales. PostgreSQL, Redis, cuentas, claves y secretos se crean en tmpfs dentro de una red interna sin puertos publicados. La salida muestra solo etiquetas y códigos HTTP. Con las imágenes construidas tarda cerca de un minuto.

| Variable del perfil en Operational y Agent | Uso |
| --- | --- |
| `EXTERNAL_IDENTITY_ENABLED` | `false` por defecto, `true` en Compose. Con `true` el servicio no arranca si falta un valor o si `JWT_REVOCATION_REQUIRED` no está activo. |
| `EXTERNAL_IDENTITY_ISSUER`, `EXTERNAL_IDENTITY_INTROSPECTION_URL` | HTTPS o loopback. La segunda, también HTTP hacia un nombre de `EXTERNAL_IDENTITY_PRIVATE_HOSTS`. |
| `EXTERNAL_IDENTITY_PRIVATE_HOSTS` | Nombres de una red privada, separados por comas y sin espacios. Nunca direcciones IP ni nombres con dominio. |
| `EXTERNAL_IDENTITY_RESOURCE`, `EXTERNAL_IDENTITY_CLIENT_ID`, `EXTERNAL_IDENTITY_CLIENT_SECRET` | Audiencia y cliente propios de cada API. No compartirlos. |
| `EXTERNAL_IDENTITY_ORGANIZATION` | Identificador (UUID) de la única organización de KronIAM admitida. No decide la empresa ni los permisos. |
| `BFF_CALLER_TOKEN` | Solo en Operational. Mismo valor que `BFF_CONTEXT_TOKEN`: verifica cómo entró la persona. Sin él, nadie tiene segundo factor. |
| `INITIAL_ADMIN_EMAIL`, `APP_PUBLIC_URL` | Solo en Operational. [Primer administrador e invitaciones](../backend/operational/README.md#personas-empresas-y-equipo-de-kroniam). |
| `EXTERNAL_IDENTITY_MAX_TOKEN_SECONDS` | Vida del access token del proveedor, 600 en KronIAM 1.0.0. Una vida mayor se rechaza. |

El emisor lo decide la cabecera `X-KronFlow-Identity: kroniam`, que añade el BFF y borra el gateway. Sin ella solo vale Auth.

En Auth, `IDENTITY_AUTHORITY_ENFORCED=true` exige además el [piloto administrativo](../backend/auth/README.md#piloto-administrativo-de-la-tarea-12). Solo hace falta para pasar a KronIAM una cuenta que ya existe en Auth, y Compose no lo usa: activar primero el control en Auth y después el perfil en ambas API.

Para revertir antes de un piloto, desactivar el perfil en ambas API y después el control en Auth. Si ya hubo personas con autoridad externa, aplicar antes la [regla R](../ARCHITECTURE.md#contrato-objetivo-y-coexistencia): bloquear, comprobar bajas y MFA, volver a `legacy` y exigir una entrada nueva. Ante una interrupción, retirar solo los recursos con prefijo kf22.

## Sesión del navegador de la tarea 23

[run_bff.py](bootstrap/oidc-lab/run_bff.py) recorre en Chromium la entrada, la renovación y la salida con KronIAM, la build de Angular y los servicios reales. Requiere lo mismo que el laboratorio anterior. La primera ejecución construye la imagen de Angular y puede tardar varios minutos.

```sh
docker build -t kf-oidc-client:lab deploy/bootstrap/oidc-lab
python deploy/bootstrap/oidc-lab/run_bff.py
python deploy/bootstrap/oidc-lab/run_bff.py companies
python deploy/bootstrap/oidc-lab/run_bff.py withdrawal
```

`companies` parte de una instalación sin empresas de KronIAM: alta, primer administrador, invitaciones con y sin correo verificado, cambio de rol, retirada y plan. `withdrawal` mide cuánto sobrevive un acceso retirado: ocho formas de perderlo, cada una con dos pestañas y una respuesta en curso, y una novena persona que lo conserva. Falla si el peor valor llega a 60 segundos.

El CRM usa `https://127.0.0.1:8802`, con un certificado efímero y cookies `__Host-`, y el proveedor `localhost`. Son sitios distintos para el navegador, por lo que las cookies `SameSite` se prueban en condiciones reales. Participan dos personas, una de ellas sin empresa al principio. No se publica ningún puerto.

El laboratorio arranca el servicio [bff](../backend/bff/README.md), donde están sus variables, y lo publica con [bff.nginx.conf](bootstrap/oidc-lab/bff.nginx.conf). En Compose lo publica el [gateway](#gateway).

Para revertir, publicar Angular sin `BFF_PUBLIC_PATH` y [desactivar la entrada](#desactivar-la-entrada-con-kroniam). Eliminar después las claves `kronflow:bff:*` de su base de Redis y revocar las sesiones en KronIAM. Aplicar la [regla R](../ARCHITECTURE.md#contrato-objetivo-y-coexistencia) a cada persona con autoridad externa. Las sesiones de Auth no cambian. Ante una interrupción, retirar solo los recursos con prefijo kf23.
