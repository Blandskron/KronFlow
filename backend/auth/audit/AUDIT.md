# AUDIT — `backend/auth` (IAM & Tenants)

Auditoría integral del microservicio IAM de KronFlow (antes `backend/auth-service`) y de todo lo que lo consume: CRM Web App, Landing, `operational-service`, `agent-core`, `baileys-services`, `mail-service` y el stack Compose. Fecha de corte: 2026-12-10.

Documentos relacionados: [ENDPOINTS.md](ENDPOINTS.md) · [INTEGRATIONS.md](INTEGRATIONS.md) · [ROADMAP.md](ROADMAP.md) · [TEST_REPORT.md](TEST_REPORT.md) · [IMPROVEMENTS.md](IMPROVEMENTS.md) · [FINAL_REPORT.md](FINAL_REPORT.md).

## 1. Diagnóstico inicial

| Aspecto | Estado encontrado |
| --- | --- |
| Pruebas | 56 pruebas; **8 errores** en una copia limpia por falta del par RS256 local (CI lo genera con `scripts/generate_jwt_keys.py`). Con claves: 56/56 OK. |
| Cobertura HTTP real | 38 de 91 operaciones ejercitadas por la suite (medido instrumentando el cliente de pruebas). Sin prueba que impida publicar un endpoint sin autenticación. |
| Nombre | Servicio `auth-service`, identificadores `flowkron`/`Flowkron`/`FLOWKRON` en código, Compose, cabeceras, Redis, claves de navegador y datos (tenant de plataforma `flowkron-platform`). |
| Seguridad | 4 hallazgos críticos/altos explotables (sección 3), varios medios. |
| Operación | Healthcheck sólo de liveness; imagen con toolchain de compilación innecesaria; filtro de PII para logs implementado pero **no conectado**. |
| Frontend | Recuperación de contraseña **inutilizable** desde la UI (regex doblemente escapada: el formulario nunca era válido). |

## 2. Metodología

1. Inventario desde el esquema OpenAPI vivo y las URLconf (91 operaciones, 70 rutas + 6 endpoints no-API).
2. Lectura de cada vista, serializer, permiso y servicio; mapa de consumidores por `grep` de URLs en frontends y backends.
3. Pruebas de regresión por hallazgo (`apps/shared/test_audit_hardening.py`) y contrato a nivel de esquema (`apps/shared/test_endpoint_contracts.py`).
4. Verificación de despliegue real: `docker build`, `docker compose ... up --wait` con proyecto desechable, `deploy/bootstrap/smoke.py --standard`, y simulación de actualización de volúmenes previos al renombrado.
5. Escaneo de secretos (`gitleaks`) y de dependencias (`pip-audit`, `npm audit`).

## 3. Hallazgos

Severidad: **Crítica** (toma de cuenta o escalamiento directo), **Alta** (bypass de control de seguridad), **Media** (fuga de información, robustez, UX bloqueante), **Baja** (higiene). Estado final según [ROADMAP.md](ROADMAP.md).

| ID | Severidad | Hallazgo | Evidencia | Estado |
| --- | --- | --- | --- | --- |
| AUTH-P0-01 | Crítica | El código de recuperación era un número global de 6 dígitos **no ligado al correo**, sin límite de intentos: cualquiera podía probar códigos contra todas las cuentas con un reset pendiente. El hash era `unique` (colisiones → 500), el canje no era atómico y no revocaba sesiones ni JWT. | `apps/security/serializers.py` (`ResetPasswordSerializer`), `models.PasswordResetToken.token_hash unique=True` | Terminado |
| AUTH-P0-02 | Alta | La IP del cliente se tomaba de `X-Forwarded-For` sin proxies de confianza (`NUM_PROXIES=None` y parsers propios en contacto/auditoría/sesiones): un atacante rotaba la cabecera y evadía throttling, bloqueo de login (axes) y falsificaba la IP de auditoría. | `config/settings/base.py`, `apps/contact/views.py::_client_ip`, `apps/sessions/models.py` | Terminado |
| AUTH-P0-03 | Crítica | Cualquier admin de tenant podía llamar `POST /tenants/{id}/subscription/activate/` y auto-asignarse `enterprise`; `plan` no se validaba. | `apps/tenants/views.py::activate_subscription` (permiso `tenants.manage`) | Terminado |
| AUTH-P0-04 | Alta | `mfa/setup` permitía reemplazar un factor ya activo con una sesión robada; los códigos TOTP podían reutilizarse dentro de la ventana. | `apps/security/services.py::setup_totp`, `verify_totp` | Terminado |
| AUTH-P1-01 | Alta | La propia API IAM aceptaba access tokens revocados y de sesiones cerradas (sólo los verificadores de otros servicios consultaban Redis). | `DEFAULT_AUTHENTICATION_CLASSES = JWTAuthentication` | Terminado |
| AUTH-P1-02 | Alta | Reset de contraseña, contraseña inicial, confirmación con contraseña y cambios de rol/permisos no revocaban los JWT ya emitidos. | `apps/security/serializers.py`, `apps/rbac/views.py` | Terminado |
| AUTH-P1-03 | Media | Miembros revocados seguían listando y viendo los tenants de los que fueron expulsados. | `TenantViewSet.get_queryset` | Terminado |
| AUTH-P1-04 | Media | `PATCH/DELETE /tenants/{id}/members/{id}/` devolvía 500 con ids inexistentes o no numéricos. | `update_member` | Terminado |
| AUTH-P1-05 | Media | Tenants `pending_purge` conservaban entitlements. | `apps/tenants/entitlements.py` | Terminado |
| AUTH-P1-06 | Media | Respuestas y `last_error` exponían `str(exc)` de llamadas internas (URLs/hosts internos). | `provision_runtime`, `rotate_ingest_key`, `services.sync_*` | Terminado |
| AUTH-P1-07 | Media | `PiiRedactingLogFilter` existía pero no estaba conectado; logs sin `request_id`; `X-Request-ID` se reflejaba sin validar (inyección en logs/cabeceras). | `config/settings/base.py LOGGING`, `apps/shared/middleware.py` | Terminado |
| AUTH-P1-08 | Media | Subida de imágenes sin límite de píxeles (decompression bomb) ni lista de formatos. | `apps/shared/image_uploads.py` | Terminado |
| AUTH-P1-09 | Media | Los códigos de recuperación MFA se generaban pero no se aceptaban en el login. | `LoginSerializer`, `public_auth.py` | Terminado |
| AUTH-P1-10 | Media | Frontend: el formulario de nueva contraseña nunca era válido (`/^\\d{3}-?\\d{3}$/`). | `reset-password-page.component.ts` | Terminado |
| AUTH-P1-11 | Media | En producción se aceptaba el `OPERATIONAL_INTERNAL_TOKEN` por defecto. | `config/settings/base.py` | Terminado |
| AUTH-P1-12 | Media | `POST /auth/introspect/` era inutilizable por service accounts: el autenticador global rechazaba su token antes de la vista. | Detectado por `PlatformMachineIdentityTests` | Terminado |
| AUTH-P1-13 | Media | `detail` de los errores podía ser un `repr` de Python (`{'email': [ErrorDetail(...)]}`) y el frontend lo muestra tal cual al usuario. | `apps/shared/exceptions.py`; `auth-api.service.ts::toAuthError` | Terminado |
| AUTH-P1-14 | Media | El flujo "olvidé mi contraseña" ponía el correo en la URL (`?email=`), quedando en historial, logs y `Referer`. | `forgot-password-page.component.ts` | Terminado |
| AUTH-P2-01 | Media | Renombrado `auth-service`→`auth` y `flowkron`→`kronflow` sin estrategia rompería tokens, sesiones, claves cifradas, webhooks e identidad de base de datos existentes. | Requerimiento del usuario | Terminado |
| AUTH-P2-02 | Baja | Healthcheck sólo de liveness; imagen con `build-essential`/`libpq-dev`; gunicorn sin `exec` ni access log. | `Dockerfile`, `deploy/compose/backend.yml` | Terminado |
| AUTH-P2-03 | Baja | Dependencias no usadas: `django-ratelimit`, `qrcode`, `django-structlog`. | `requirements.txt` + `grep` sin usos | Terminado |
| AUTH-P2-04 | Baja | Permisos `IsTenantMember`/`IsTenantAdmin` sin uso y confiaban en `X-Tenant-ID` sin validar contra el token. | `apps/shared/permissions.py` | Terminado |
| AUTH-P2-05 | Baja | `DELETE /tenants/{id}/` devolvía 500 cuando el espacio operativo no se podía detener. | `perform_destroy` | Terminado |
| AUTH-P2-06 | Baja | Invitaciones (preview/accept/reject) y confirmación de correo sin throttle específico. | vistas de tenants/security | Terminado |
| AUTH-P2-07 | Baja | Campos de login/cambio de contraseña sin longitudes máximas. | `apps/accounts/serializers.py` | Terminado |
| AUTH-P2-08 | Media | No existía control automático que impidiera publicar un endpoint sin autenticación o accesible entre tenants. | — | Terminado |
| AUTH-P3-01..08 | Baja | Mejoras de contrato, cobertura y cierre de la ventana de compatibilidad. | [ROADMAP.md](ROADMAP.md) | Por hacer / Presentar |

## 4. Hallazgos descartados tras verificación

- **`POST /tenants/{id}/logo/` responde 415 a un miembro de otro tenant.** No es fuga: el permiso se evalúa contra el tenant propio del llamador (`X-Tenant-ID`), y con un cuerpo multipart válido `get_object()` devuelve 404. Se probó un cambio y se revirtió por innecesario.
- **Login con `tenant_id` de un tenant ajeno devuelve un token de onboarding.** Comportamiento documentado; el token no tiene `tenant_id` ni permisos de tenant. Se deja como AUTH-P3-03 para revisión de producto.

## 5. Estado final

Todos los hallazgos P0–P2 están **Terminados** con pruebas de regresión. Quedan mejoras P3 sin riesgo crítico (ver ROADMAP) y una acción de operador fuera del alcance del agente: actualizar el `.env` privado (ver FINAL_REPORT, riesgos).
