# KronFlow Auth Service (`backend/auth`)

Microservicio IAM multi-tenant de **KronFlow — Intelligent CRM** (*By BLANDSKRON*). Gestiona usuarios humanos, registro y verificación por correo, Google Identity Services, tenants y membresías, RBAC, sesiones, JWT RS256, MFA TOTP y auditoría. También coordina el aprovisionamiento del runtime de cada tenant con `operational`.

> **Retirada planificada.** Este servicio se sustituirá por KronIAM 1.0.0 y por módulos propios de Operational. Hasta completar la fase 9 del [roadmap](../../ARCHITECTURE.md#fases-y-tareas) sigue atendiendo a sus propias cuentas y empresas, separadas de las de [KronIAM](../operational/README.md#personas-empresas-y-equipo-de-kroniam). El destino de cada ruta está en el [inventario](../../ARCHITECTURE.md#inventario-y-destino).

## Piloto administrativo de la tarea 12

Sin `ADMIN_PILOT_URL` se conserva el flujo normal. Auth siempre autentica, aplica MFA, comprueba los tokens de invitación y firma JWT. La [fachada temporal](apps/tenants/admin_facade.py) mantiene las URLs, permisos de entrada, serializers y respuestas DRF. En el modo product consume los permisos y planes calculados por [Operational](../operational/README.md#escritor-administrativo-aislado). El ORM de Django prepara la modificación dentro de una transacción y conserva una proyección de compatibilidad. Unos disparadores de PostgreSQL anotan qué filas cambian y solo esas viajan a Operational. La decisión de aceptar la escritura pertenece a Operational. Las invitaciones se envían tras confirmar la transacción. En ese modo `email_sent=false` no confirma entrega.

**Desactivado por defecto y validado solo en laboratorio.** Configurar todas las réplicas igual y detener jobs externos de administración. Las peticiones comparten un bloqueo de PostgreSQL y avanzan a la vez. Solo las órdenes `admin_writer` las detienen, el tiempo de comparar el conjunto completo. No habilitar con datos reales antes de la [fase 9](../../ARCHITECTURE.md#fases-y-tareas) ni en despliegues mixtos. Fijar `ADMIN_PILOT_URL` al servicio aislado mediante HTTPS (HTTP solo en loopback) y suministrar `ADMIN_PILOT_INTERNAL_TOKEN` por un canal privado. Redis de revocación debe estar disponible y compartido con los dos verificadores. Activar `JWT_REVOCATION_REQUIRED=true` en Operational y Agent antes de ingresar al piloto. En ese modo ambos deniegan tokens si no pueden verificar la revocación. No compartir credenciales de bases de datos.

Tras importar la copia inicial, ejecutar desde backend/auth `python manage.py admin_writer ACCIÓN` siguiendo este orden.

| Acción | Resultado requerido |
| --- | --- |
| status, arm | Comparar la copia inicial. Instalar las barreras y los disparadores de PostgreSQL mediante un rol autorizado en la copia de Auth. No son migraciones de Django y `disarm` los retira. Las escrituras ORM externas se rechazan incluso en sombra, también crear, borrar o desactivar personas. |
| freeze, sync | Congelar cambios, drenar la operación previa y reconciliar el delta hacia Operational. Se espera `mode=frozen_auth` y `parity=True`. |
| activate, status | Permitir product únicamente si coinciden las filas, roles, permisos efectivos y planes. Una caída o discrepancia bloquea el acceso administrativo. La salida de sesión permanece disponible. |
| freeze, rollback, status | Congelar product. La proyección inversa se mantiene en cada operación. Resolver la última propuesta y exigir igualdad completa antes de devolver escritura a Auth. Si diverge, mantener la pausa e investigar. No restaurar una copia anterior. |
| disarm | Solo en auth, retirar las barreras de la copia. Después quitar la configuración del piloto en todas las réplicas. |

Para abandonar una pausa antes de cambiar de escritor, `cancel` retorna al escritor previo. Nunca deshabilitar la fachada como mecanismo de conmutación. La barrera evita escrituras accidentales de otros procesos, pero no sustituye los permisos de PostgreSQL. El ensayo reproducible se describe en [despliegue](../../deploy/README.md#ensayo-de-corte-administrativo).

**Autoridad de identidad (tarea 22).** `IDENTITY_AUTHORITY_ENFORCED` vale `false` y Auth autoriza a todas las personas sin consultar a nadie. Solo en el laboratorio, con `true`, el [control](apps/shared/authority.py) pregunta al piloto si Auth conserva la autoridad antes de aceptar un token o sesión, emitir, renovar o restablecer una contraseña. Una denegación o una caída bloquean. [Evidencias](../../ARCHITECTURE.md#tarea-22-validación-por-perfil-y-autoridad-única).

## Informe de uso antes de migrar

Tarea F1-02 del [roadmap](../../ARCHITECTURE.md#fases-y-tareas). La ejecuta el operador en su instalación, con Auth en marcha:

```powershell
docker compose exec auth python manage.py auth_usage_report
```

[La orden](apps/security/management/commands/auth_usage_report.py) no escribe nada y muestra un JSON sin nombres, correos ni secretos.

| Bloque | Para qué sirve |
| --- | --- |
| `people` | Tamaño de la importación, quién reinscribirá MFA y cuántos correos corregir (`needs_manual_review`) |
| `credentials` | Último uso de cada cuenta de servicio. `seeded` marca las creadas al instalar. `not_tracked`: Auth no registra el uso de las claves de API |
| `live_refresh_tokens` | Tokens de renovación vigentes, con los emitidos como *Flowkron* aparte |
| `tenants`, `rows_to_move` | Volumen para dimensionar el traslado y las pruebas de carga |

En una instalación muy pequeña los totales pueden señalar a una persona concreta: no publicar el resultado.

## Capacidades implementadas

- Creación manual de usuarios, verificación de correo, activación de cuenta, login, refresh, logout y recuperación de contraseña.
- Perfil y avatar de usuario; logo de tenant.
- Onboarding obligatorio de empresa para usuarios sin tenant, invitaciones, membresías y planes `free`, `starter`, `pro`, `enterprise`.
- Permisos efectivos como intersección de RBAC y entitlements del plan.
- Sesiones con revocación y señales básicas de riesgo por IP/dispositivo.
- MFA TOTP, JWKS y rotación de claves de firma.
- Aprovisionamiento y rotación de ingest key en el servicio operacional.
- OpenAPI/Swagger, healthcheck y logs JSON en el [formato común](../operational/README.md#registros-latido-y-métricas), con una línea por petición. Los IDs de correlación se envían a Operational, Mail y Baileys.

Límite importante: este servicio no contiene los datos operacionales schema-per-tenant: estos viven en el servicio operacional.

**Credenciales de máquina retiradas (F7-01).** Ya no existen `client-credentials`, `introspect`, `service-accounts` ni `api-keys`: ningún servicio las aceptaba. Al actualizar se desactivan las que hubiera y sus filas quedan como historial. Las integraciones usan las [credenciales con alcance de Operational](../operational/README.md). Para volver atrás, desplegar la versión anterior y activar a mano la cuenta concreta con un secreto nuevo. Al actualizar de nuevo después de eso, la limpieza no se repite sola:

```powershell
docker compose exec auth python manage.py migrate security 0003
docker compose exec auth python manage.py migrate rbac 0002
docker compose exec auth python manage.py migrate
```

## Stack

Python 3.13, Django 5, Django REST Framework, PostgreSQL, Redis, Simple JWT, Celery, django-axes, drf-spectacular, Argon2, Gunicorn y Docker Compose.

## Inicio local

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python scripts/generate_jwt_keys.py
python manage.py migrate
python manage.py seed_iam
python manage.py seed_iam_advanced
python manage.py runserver
```

Antes de iniciar Django directamente, sustituye todos los valores `replace-with-*` de `.env`. Para Docker, usa `.env.local` porque `docker-compose.yml` lo declara como `env_file`:

```powershell
Copy-Item .env.example .env.local
docker compose --env-file .env.local up --build
```

El Compose levanta `app`, `postgres` y `redis`. No incluye credenciales funcionales por defecto: el correo y la contraseña del superusuario deben configurarse en `.env.local`.

## URLs locales

- API: `http://127.0.0.1:8000/api/v1/`
- Healthcheck liveness: `http://127.0.0.1:8000/health/` y `http://127.0.0.1:8000/healthz/`
- Readiness (verifica PostgreSQL, usada por Docker): `http://127.0.0.1:8000/readyz/`
- OpenAPI: `http://127.0.0.1:8000/api/schema/`
- Swagger UI: `http://127.0.0.1:8000/api/docs/`
- Admin: `http://127.0.0.1:8000/admin/`

## Configuración esencial

| Variable | Propósito |
| --- | --- |
| `DJANGO_SECRET_KEY` | Secreto de Django; obligatorio y no trivial en producción |
| `DJANGO_DEBUG` | Activa debug local |
| `DATABASE_URL` | Base de datos; SQLite es solo el fallback local sin Docker. En Compose usa un [rol propio](../../deploy/README.md#roles-de-postgresql), limitado a `auth_` |
| `REDIS_URL` | Caché, marcas de revocación y configuración de Celery (sin tareas). En Compose usa un [usuario propio](../../deploy/README.md#usuarios-de-redis) |
| `CORS_ALLOWED_ORIGINS` | Orígenes frontend permitidos |
| `JWT_PRIVATE_KEY_PATH` / `JWT_PUBLIC_KEY_PATH` | Par RS256 de Simple JWT |
| `SIGNING_KEY_ENCRYPTION_KEY` | Protege claves privadas administradas en base de datos |
| `OPERATIONAL_SERVICE_URL` | Base URL del servicio operacional |
| `OPERATIONAL_INTERNAL_TOKEN` | [Credencial de Auth](../../deploy/README.md#credenciales-entre-servicios) para los endpoints internos de Operational |
| `BAILEYS_INTERNAL_TOKEN` | Credencial de Auth para la sesión de WhatsApp en Baileys |
| `APP_PUBLIC_URL` | Base URL usada en enlaces de invitación |
| `EMAIL_*` / `DEFAULT_FROM_EMAIL` | SMTP y remitente |
| `TRUSTED_PROXY_COUNT` | Proxies de confianza delante del servicio (default `0`: se ignora `X-Forwarded-For`); fija la IP usada en throttling, bloqueo de login, sesiones y auditoría. [Cuándo cambiarlo](../../deploy/README.md#gateway) |
| `PASSWORD_RESET_MAX_ATTEMPTS` | Intentos fallidos antes de invalidar un código de recuperación (default `5`) |
| `JWT_LEGACY_ISSUERS` / `JWT_LEGACY_AUDIENCES` | Valores previos al renombrado aceptados (nunca emitidos); vaciar para cerrar la ventana de transición |
| `SIGNING_KEY_ENCRYPTION_LEGACY_SALTS` | Salts anteriores para descifrar claves de firma; se re-cifran con el salt vigente al usarse |

La lista completa de variables vive en `.env.example` y `config/settings/base.py`. Fuera de `DJANGO_DEBUG=True`, el servicio no arranca con el `OPERATIONAL_INTERNAL_TOKEN` por defecto.

## Rutas principales

| Área | Base |
| --- | --- |
| Auth, perfil, MFA y JWKS | `/api/v1/auth/` |
| Tenants, miembros, invitaciones y runtime | `/api/v1/tenants/` |
| RBAC | `/api/v1/rbac/` |
| Sesiones | `/api/v1/sessions/` |
| Claves de firma | `/api/v1/security/` |
| Auditoría | `/api/v1/audit/` |

Swagger (`/api/docs/`) y el esquema OpenAPI (`/api/schema/`) son la referencia viva para payloads y requisitos de autorización.

## Flujo humano principal

1. El usuario se registra mediante self-signup (`AUTH_SELF_SIGNUP_ENABLED=True`), Google Sign-In o invitación de administrador.
2. Para registro por correo, el servicio envía un token de verificación (ver [email](../../README.md#correo-transaccional)). El usuario confirma su correo en `/api/v1/auth/email/confirm/`.
3. El usuario inicia sesión en `/api/v1/auth/login/` o `/api/v1/auth/google/`.
4. Si no tiene tenant activo, el login devuelve `onboarding_required=true` y tokens limitados.
5. El frontend llama `/api/v1/tenants/onboarding/` con el nombre de empresa; el servicio crea el tenant, membresía `TENANT_OWNER`, aprovisiona el runtime operacional y entrega tokens con `tenant_id`.
6. Toda operación tenantizada posterior se ejecuta con tenant activo y permisos efectivos.

La recuperación de contraseña envía un código de 6 dígitos ligado a la cuenta: `/api/v1/auth/password/reset/` exige `email`, `token` y `new_password`, el código caduca, emitir uno nuevo invalida los anteriores y tras `PASSWORD_RESET_MAX_ATTEMPTS` fallos queda inutilizado. Un cambio o restablecimiento de contraseña revoca todas las sesiones y tokens emitidos. El inicio de sesión con MFA acepta un código TOTP (sin reutilización) o un código de recuperación de un solo uso.

`POST /api/v1/tenants/{id}/subscription/activate/` es exclusivo de administradores de plataforma con MFA; los administradores de tenant no pueden cambiar su propio plan.

Las invitaciones requieren un token válido: si el email ya existe, el usuario inicia sesión para aceptar; si no existe, activa su cuenta y se asocia al tenant.

## Validación

```powershell
ruff check --select E9,F63,F7,F82 .
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
docker compose --env-file .env.example config --quiet
```

El informe de auditoría vigente (endpoints, integraciones, roadmap y evidencia de pruebas) vive en [`AUDIT.md`](AUDIT.md).

## Protocolo y licencia

Las reglas agénticas y de validación del monorepo están consolidadas en [AGENTS.md](../../AGENTS.md) y [.agents/skills/backend-multitenant/SKILL.md](../../.agents/skills/backend-multitenant/SKILL.md). Distribuido bajo [Apache License 2.0](../../LICENSE). No incluyas secretos ni credenciales reales en código, ejemplos o documentación.

## Fachada de ciclo de vida

El piloto de la tarea 13 se habilita junto con Operational mediante `TENANT_LIFECYCLE_ENABLED`. Es independiente del cambio de escritor administrativo de la tarea 12. Auth sigue siendo el único emisor de identidad. La fachada conserva los permisos por tenant, la proyección del runtime y el filtrado de QR. Delega los efectos en [Operational](../operational/README.md#ciclo-de-vida-de-tenants) sin recurrir a la ruta anterior ante un fallo.

Los clientes que reintentan una mutación deben conservar la misma `Idempotency-Key` opaca. Si falta, la fachada genera un UUID por solicitud. Dos peticiones sin clave se consideran distintas. La repetición de una rotación devuelve 409 durante el piloto. Nunca se vuelve a entregar la clave anterior. En la retención se utiliza el vencimiento como identificador estable. El proceso vuelve a comprobar el expediente bajo bloqueo y conserva el registro ante un fallo, una desconexión pendiente o un recibo inválido. Si la administración está congelada, pospone el expediente.

La confirmación en Operational puede preceder a la confirmación de la proyección de Auth. Tras una interrupción, bloquear cambios, consultar el runtime y conciliar antes de repetir con la misma clave. No activar sobre una instalación con expedientes ambiguos ni usar datos reales en los ensayos.

## Piloto de contacto y DSAR

La fachada conserva GET `/api/v1/contact/csrf/`, POST `/api/v1/contact/messages/` y GET/DELETE `/api/v1/contact/messages/dsar/?email=...` con acceso de personal autorizado. No registrar parámetros de consulta de DSAR en el proxy. Se mantienen CSRF, consentimiento, validación y el límite de cinco envíos por minuto. Configurar las direcciones de proxy según [el procedimiento de despliegue](../../deploy/README.md#traslado-de-contacto).

`CONTACT_MODE=auth` conserva la escritura anterior. Con `paused` se bloquean mutaciones y consultas de contacto, incluido el acceso desde Django Admin. Con `product`, la fachada delega en Operational por HTTP privado, sin reintentar contra la base local si el producto falla. La retención usa el mismo destino. El piloto cubre recepción, acceso y borrado, sin pantalla de gestión de estados en el producto. Mantener el modo anterior si se usa la edición desde Django Admin.

## Privacidad de producto

La tarea 15 conserva login, email, nombre de cuenta, Google, factores, sesiones, firma y revocación en Auth. El perfil de producto abarca alias, teléfono de contacto, locale, zona horaria y avatar. El [piloto](../../deploy/README.md#piloto-de-privacidad-de-producto) está apagado por defecto. En product se consulta Operational por ID autenticado y se mantiene la proyección de preferencias para los consumidores anteriores. La subida multipart valida el contenido y genera WebP. El perfil y el listado autorizado del equipo reciben una URI de datos privada sin caché. PATCH ignora avatar_url durante el piloto.

La exportación propia agrega resúmenes de auditoría de producto y de identidad, hasta 200 eventos. La baja confirmada comprueba el último propietario, registra el borrado del producto, anonimiza la cuenta y revoca sesiones. La salida de una organización no elimina la cuenta. El cliente no exporta factores ni credenciales. Ante fallos entre servicios, mantener la pausa y conciliar antes de volver a activar. No existe confirmación distribuida.
