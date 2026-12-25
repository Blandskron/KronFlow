# KronFlow Deployment (`deploy/`)

El [Compose raíz](../compose.yaml) (`kronflow-stack`) incluye este directorio. Ejecuta `docker compose up --build --wait` desde la raíz del repositorio para levantar `operational`, `agent`, `app`, `landing`, `postgres`, `redis`, `mail`, `baileys`, `kroniam`, `bff` y `gateway`. El CRM está en `https://crm.kronflow.localhost:8443`. Para la demo, en la que cada empresa nueva nace con datos sintéticos, usa `docker compose -f compose.demo.yaml up --build --wait`. Consulta [la guía raíz](../README.md) y [el historial de migración](../CHANGELOG.md).

## KronIAM

[kroniam.yml](compose/kroniam.yml) forma parte del stack normal y de la demo, en su perfil de producción: PostgreSQL propio, secretos en archivos y el gateway como única puerta. No requiere pasos previos. **Es la única forma de entrar al CRM.** Si se apaga, las personas reciben `503` y conservan su sesión, y los canales siguen funcionando.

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
- **Primer administrador de KronFlow:** quien entra al CRM con ese mismo correo, **verificado** en KronIAM. El propietario se crea sin verificar: hace falta configurar antes [el correo de KronIAM](#correo-de-kroniam) y abrir el enlace de confirmación desde su página de cuenta. Hasta entonces todo funciona, salvo la administración de la instalación (`/platform` en el CRM). [Designar a otra persona o recuperar el acceso](../backend/operational/README.md#administración-de-la-instalación).
- **Dirección interna:** Operational, Agent y el BFF usan `http://kroniam:8000`, dentro de la red `identity`, y ven el mismo issuer público. Solo admiten HTTP hacia los nombres que Compose les indica.
- **Datos:** volúmenes `kroniam-postgres-18-cluster` y `kroniam-instance`. Las claves están en `kronflow-kroniam-config`: **sin su `master_key`, una copia de la base no sirve.** Copiar los tres y guardar esa clave aparte. La restauración se ensaya en la tarea F2-04.
- **Versión:** `blandskron/kroniam:1.1.0`, fijada en `kroniam.yml`. `KRONIAM_IMAGE` permite usar otra. Para actualizar, copiar antes los tres volúmenes, cambiar la versión y ejecutar `docker compose up --wait`: migra la base y **no hay vuelta atrás sin la copia**.

### Correo de KronIAM

KronIAM envía por su propio SMTP la verificación y la recuperación de las cuentas. `backend/mail` solo envía lo del producto. Sin configurarlo, nadie puede verificar su correo, recuperar su contraseña ni crear una cuenta por sí mismo: el propietario añade a las personas en la consola de KronIAM y les pasa el enlace.

Se configura en su consola (**Capacidades**) o con un archivo sin secretos:

```toml
test_recipient = "admin@example.com"

[email]
host = "smtp.example.com"
port = 587
security = "starttls"
username = "kroniam"
password_file = "/tmp/smtp_password"
sender = "KronFlow <cuentas@example.com>"

[recovery]
[signup]
```

`[signup]` abre el registro a cualquiera que reciba el correo. Es lo que necesita el botón **Crear cuenta**: sin él, KronIAM muestra su página de acceso. Copiar los dos archivos y aplicarlos:

1. `docker compose cp smtp_password kroniam:/tmp/smtp_password`
2. `docker compose cp capacidades.toml kroniam:/tmp/capacidades.toml`
3. `docker compose exec kroniam kroniam config apply /tmp/capacidades.toml`

Envía un mensaje de prueba y solo guarda si llega. Los dos archivos están en memoria y desaparecen al reiniciar. [Guía de KronIAM](https://github.com/Blandskron/KronIAM/blob/v1.1.0/docs/guias/correo.md).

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

### Actualizar desde el KronIAM de `localhost:8090`

`docker compose up --build --wait --remove-orphans`. La instancia anterior usaba SQLite y su issuer no se puede cambiar, así que **se crea otra**: pedir de nuevo el enlace del propietario. El volumen `kroniam-data` queda intacto. `KRONIAM_PORT` ya no se usa. Para volver, desplegar la versión anterior: recupera aquella instancia y los volúmenes nuevos se conservan.

## Gateway

[gateway.yml](compose/gateway.yml) es la **única entrada**: HTTPS, con NGINX y una [lista cerrada de rutas](../ARCHITECTURE.md#rutas-del-gateway). Ningún otro servicio de KronFlow publica un puerto. La configuración es [un solo archivo](gateway/nginx.conf.template).

| Dirección local | Destino |
| --- | --- |
| `https://kronflow.localhost:8443` | Landing y formulario de contacto |
| `https://crm.kronflow.localhost:8443` | CRM, sus imágenes en `/media/` y su sesión en `/bff/` |
| `https://api.kronflow.localhost:8443` | Webhooks, formularios, webchat, MCP, ingesta y voz |
| `https://id.kronflow.localhost:8443` | [KronIAM](#kroniam) |

- **Certificado:** `gateway-cert` crea uno propio, válido un año, y lo renueva al arrancar cuando le quedan menos de 30 días o cambian los hosts. Si el gateway ya estaba en marcha, reiniciarlo para que lo use. El navegador avisará de que no lo conoce: aceptarlo en cada dirección la primera vez. Solo sirve en este equipo.
- **Certificado propio:** poner `tls.crt` y `tls.key` en una carpeta, legibles por el usuario 101, e indicarla en `KRONFLOW_TLS_MOUNT`. Nunca se sustituye. Tras renovarlo, `docker compose exec gateway nginx -s reload -c /etc/nginx/conf.d/nginx.conf`.
- **Hosts y puerto:** `GATEWAY_LANDING_HOST`, `GATEWAY_CRM_HOST`, `GATEWAY_API_HOST`, `GATEWAY_IDENTITY_HOST` y `GATEWAY_PORT`. Las direcciones públicas salen de ellos. Tras cambiarlos, usar `--build`: el CRM y la landing las llevan dentro. Con el puerto 443, indicar además `APP_PUBLIC_URL`, `LANDING_PUBLIC_URL` y `PUBLIC_API_BASE_URL` sin puerto.
- **Proveedores y sitios de clientes:** sus direcciones son las del host de la API con la misma ruta de siempre, por ejemplo `/api/v1/public/webhooks/meta/whatsapp`, `/api/v1/public/webchat/<clave>` o `/api/v1/webhooks/resend`. `*.localhost` solo existe en este equipo: para recibirlos hace falta un dominio y un certificado públicos.
- **IP del cliente:** el gateway sustituye `X-Forwarded-For` por la dirección real, y los servicios la usan con `TRUSTED_PROXY_COUNT=1`, su valor por defecto en Compose.
- **Límites:** 50 peticiones por segundo y cliente, con ráfagas de 200, y después `429`. No se aplica a páginas, imágenes, webhooks de proveedores ni ingesta, que limita cada servicio.
- **Registros:** una línea JSON por petición con la ruta de la tabla, el estado y la duración. Sin dirección IP, URL ni consulta. Un servicio caído se ve como `502` o `504`.
- **Actualizar NGINX:** la imagen va fijada por digest. Cambiar etiqueta y digest juntos en `gateway.yml`.

### Actualizar desde una versión con Auth

**Las cuentas, empresas y equipos de Auth no se trasladan.** Una instalación con personas reales pierde sus accesos y debe quedarse en la versión anterior. Los datos no se borran.

1. Copiar todos los volúmenes y el `.env` privado, y comprobar que la copia se puede restaurar.
2. En `.env`, vaciar las variables que ya no existen (`JWT_*`, `DJANGO_*`, `SIGNING_KEY_*`, `GOOGLE_*`, `INITIAL_SUPERUSER_*`, `API_PUBLIC_URL`, `OPERATIONAL_API_PUBLIC_URL`, `AGENT_CORE_API_PUBLIC_URL`) y cambiar `TRUSTED_PROXY_COUNT=0` por `1`. No hacen daño: se ignoran.
3. `docker compose up --build --wait --remove-orphans`. Retira el contenedor de Auth y quita a su rol de PostgreSQL el permiso de conectarse.
4. Entrar en el CRM con KronIAM y crear la empresa.

El schema `auth_` y los volúmenes `kronflow-jwt-keys`, `kronflow-jwt-public`, `kronflow-auth-media` y `kronflow-iam-config` se conservan sin uso.

**Volver atrás:** parar el stack con `docker compose down`, sin `-v`, y desplegar la versión anterior. Vuelve a dar acceso a su rol y genera las credenciales que le faltan. Para volver también al estado anterior de los datos, restaurar la copia.

### Diagnóstico

[diagnostics.yml](compose/diagnostics.yml) abre puertos directos (`8001`, `8002`, `8080`, `8081`, `15432` y `6379`), siempre en 127.0.0.1. Sirve para depurar y para Swagger. El CRM no funciona por ellos: su sesión solo existe detrás del gateway.

```sh
docker compose -f compose.yaml -f deploy/compose/diagnostics.yml up --wait
```

En la demo, cambiar `compose.yaml` por `compose.demo.yaml`. Para cerrarlos, repetir el arranque sin ese archivo.

## Redes

[networks.yml](compose/networks.yml) define quién puede hablar con quién. Una red interna no tiene salida a Internet ni publica puertos.

| Servicio | `edge` | `services` | `data` (PostgreSQL) | `cache` (Redis) | `identity` (KronIAM) | `egress` (Internet) |
| --- | --- | --- | --- | --- | --- | --- |
| `gateway` | Sí, y publica por `public` | — | — | — | — | — |
| `app`, `landing` | Sí | — | — | — | — | — |
| `operational` | Sí | Sí | Sí | Sí | Sí | Sí |
| `operational-worker` | — | Sí | Sí | Sí | — | Sí |
| `agent` | — | Sí | — | Sí | Sí | Sí |
| `bff` | Sí | Sí | — | Sí | Sí | Sí |
| `mail` | Sí | Sí | — | Sí | — | Sí |
| `baileys` | — | Sí | — | — | — | Sí |
| `postgres` | — | — | Sí | — | — | — |
| `redis` | — | — | — | Sí | — | — |
| `kroniam` | — | — | — | — | Sí | Por `kroniam-network` |

KronIAM tiene dos redes más: `kroniam-network`, con el gateway, e `identity-data`, con `kroniam-postgres` y `kroniam-maintenance`. Por `identity` alcanza los puertos de Operational, Agent y el BFF, cuyas rutas piden credencial. El smoke comprueba la matriz desde dentro de cada contenedor.

## Módulos Compose

- `compose/bootstrap.yml`: servicio `init` que genera y preserva credenciales por volumen (`/bootstrap/*`).
- `compose/infrastructure.yml`: servicios `postgres` (PostgreSQL 18), `postgres-roles` ([un rol por servicio](#roles-de-postgresql)) y `redis` (Redis 7, [un usuario por servicio](#usuarios-de-redis)).
- `compose/backend.yml`: construye `operational`, `operational-worker` y `agent` desde `../../backend/*`.
- `compose/frontend.yml`: construye `landing` y `app` desde `../../frontend/*`.
- `compose/email.yml`: ejecuta `mail`, sin acceso a PostgreSQL, con su usuario de Redis y la base 1.
- `compose/whatsapp.yml`: ejecuta [baileys](../backend/baileys/README.md) en la red interna; las sesiones vinculadas persisten en `baileys-lab-sessions`.
- `compose/networks.yml`: las [redes](#redes) de todos los módulos.
- `compose/bff.yml`: ejecuta [bff](../backend/bff/README.md), la sesión de KronIAM.
- `compose/diagnostics.yml`: opcional, [abre los puertos directos](#diagnóstico) en este equipo.
- `compose/gateway.yml`: ejecuta [gateway](#gateway) y `gateway-cert`, que crea el certificado local.
- `.env.example`: overrides opcionales equivalentes a los de la raíz.

## Roles de PostgreSQL

`postgres-roles` ejecuta [database_roles.sql](bootstrap/database_roles.sql) en cada arranque, antes que Operational. Es repetible y solo cambia lo que falta.

| Rol | Alcanza | No puede |
| --- | --- | --- |
| `kronflow_operational_service` (API y worker) | `operational`, `public`, `tenant_*` y crear schemas | Leer `auth_`, si quedó de una versión anterior. Crear roles |
| `kronflow_admin`, o `flowkron_admin` en instalaciones antiguas | Todo. Es el superusuario, reservado al operador | — |

- **Actualizar:** hacer una copia y ejecutar `docker compose up --build --wait --remove-orphans`. El primer arranque traspasa la propiedad de las tablas existentes; espera hasta 60 s si alguna está en uso y, si no lo consigue, no cambia nada y falla. Los schemas ajenos a KronFlow no se tocan.
- **`.env` privado:** `OPERATIONAL_DATABASE_URL` tiene prioridad. Si apunta al superusuario, vaciarla para usar el rol.
- **Base propia:** ejecutar el mismo SQL con `psql` como superusuario, dando las variables que indica su cabecera, y escribir después la URL.
- **Restaurar:** cargar la copia como operador con `--no-owner --no-privileges` y ejecutar `docker compose run --rm postgres-roles`, que asigna los propietarios, antes de iniciar los servicios.
- **Rotar una contraseña:** borrar `operational_password` del volumen `kronflow-postgres-config` y ejecutar `docker compose up --wait --force-recreate`.
- **Volver atrás:** desplegar la versión anterior. Usa el superusuario, que conserva el acceso a todo.

## Usuarios de Redis

`init` genera una contraseña por servicio y escribe los permisos en el volumen `kronflow-redis-config`. Sin contraseña no se entra. Cada usuario solo tiene los comandos que su código usa: [initialize.py](bootstrap/initialize.py).

| Usuario | Claves | Caducidad |
| --- | --- | --- |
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
| Agent | Operational | Contexto del agente y estado del tenant |
| Operational (API y worker) | Agent | Turnos del webchat |
| Operational (API y worker) | Baileys | Mensajes y sesión de WhatsApp |
| Baileys | Operational | Ingesta de WhatsApp |
| Baileys | Agent | Turnos de WhatsApp |
| Mail | Operational | [Rebotes y quejas](../backend/mail/README.md#rebotes-y-quejas) de correo |
| BFF | Operational | Quién es la persona, alta de su empresa, invitaciones, sus datos y administración de la instalación |
| Operador | Operational, Agent y Baileys | Métricas, migraciones y sesión de laboratorio. Una credencial por servicio, en su archivo `operator_token` |

- **Actualizar:** `docker compose up --build --wait --remove-orphans`. No hay que configurar nada.
- **Valores propios:** `BAILEYS_INTERNAL_TOKEN` es la credencial de Baileys hacia Operational. Las demás siempre se generan.
- **Correo:** Mail identifica a cada cliente de `INTERNAL_CLIENTS_JSON`. En Compose solo hay uno, Operational, con la clave de `MAIL_INTERNAL_API_KEY`.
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
- **Restauración de backups y tombstones (`FK-15` / `PRV-028`):** tras cualquier `pg_restore`, ejecuta `python backend/operational/scripts/reapply_erasure_tombstones.py` para reaplicar `public.privacy_erasure_tombstones` y garantizar cero resurrección de PII suprimida.
- **Seguridad:** nunca ejecutes `docker compose config` sin `--quiet` en logs compartidos (puede exponer secretos), y recuerda que los defaults incluidos están pensados para desarrollo en loopback. Antes de producción revisa [RELEASE_READINESS.md](../RELEASE_READINESS.md), [AGENTS.md](../AGENTS.md) y [.agents/skills/compose-deploy-and-ci/SKILL.md](../.agents/skills/compose-deploy-and-ci/SKILL.md).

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

Para revertir, detener el ensayo. En una terminación normal el ejecutor retira los contenedores y la red que creó. Los datos se descartan con tmpfs. Ante interrupción revisar los recursos del proyecto con prefijo kf21 y retirar únicamente los del ensayo. En modo remoto retirar los tres clientes y el usuario sintético en el proveedor de ensayo. La imagen del cliente puede eliminarse cuando se deje de utilizar. El CRM no cambia.

## Laboratorio de APIs de la tarea 22

[run_apis.py](bootstrap/oidc-lab/run_apis.py) comprueba tokens reales de KronIAM contra Operational y Agent. Requiere Docker, Git y Python 3.11 o posterior. Desde la raíz del repositorio, ejecutar lo siguiente.

```sh
docker build -t kf-oidc-client:lab deploy/bootstrap/oidc-lab
python deploy/bootstrap/oidc-lab/run_apis.py
```

Cada API rechaza los JWT de versiones anteriores y cualquier petición sin el canal de KronIAM, responde `401` a un token no válido y `503` si el proveedor o el contexto no responden. Operational sirve el contexto y Agent se lo pregunta.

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

Cada petición necesita además la cabecera `X-KronFlow-Identity: kroniam`, que añade el BFF y borra el gateway. Sin ella, `401`.

Ante una interrupción, retirar solo los recursos con prefijo kf22.

## Sesión del navegador de la tarea 23

[run_bff.py](bootstrap/oidc-lab/run_bff.py) recorre en Chromium la entrada, la renovación y la salida con KronIAM, la build de Angular y los servicios reales. Requiere lo mismo que el laboratorio anterior. La primera ejecución construye la imagen de Angular y puede tardar varios minutos.

```sh
docker build -t kf-oidc-client:lab deploy/bootstrap/oidc-lab
python deploy/bootstrap/oidc-lab/run_bff.py
python deploy/bootstrap/oidc-lab/run_bff.py companies
python deploy/bootstrap/oidc-lab/run_bff.py withdrawal
```

`companies` parte de una instalación sin empresas de KronIAM: alta, primer administrador, invitaciones con y sin correo verificado, cambio de rol, retirada y administración de la instalación. `withdrawal` mide cuánto sobrevive un acceso retirado: ocho formas de perderlo, cada una con dos pestañas y una respuesta en curso, y una novena persona que lo conserva. Falla si el peor valor llega a 60 segundos.

El CRM usa `https://127.0.0.1:8802`, con un certificado efímero y cookies `__Host-`, y el proveedor `localhost`. Son sitios distintos para el navegador, por lo que las cookies `SameSite` se prueban en condiciones reales. Participan dos personas, una de ellas sin empresa al principio. No se publica ningún puerto.

El laboratorio arranca el servicio [bff](../backend/bff/README.md), donde están sus variables, y lo publica con [bff.nginx.conf](bootstrap/oidc-lab/bff.nginx.conf). En Compose lo publica el [gateway](#gateway).

Ante una interrupción, retirar solo los recursos con prefijo kf23.
