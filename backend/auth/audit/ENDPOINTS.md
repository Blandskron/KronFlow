# ENDPOINTS — `backend/auth`

Inventario completo generado desde el esquema OpenAPI vivo (`python manage.py spectacular`) y cruzado con:

- **Acceso**: clases de permiso declaradas en las vistas (`apps/*/views.py`) y verificado por `SchemaWideAccessTests` (las 74 operaciones privadas responden `401` sin token; las 17 públicas son exactamente las declaradas en `PUBLIC_OPERATIONS`).
- **Consumidores**: URLs construidas con `API_BASE_URL` en `frontend/app/src`, llamadas de `frontend/landing/src` y el smoke E2E `deploy/bootstrap/smoke.py`. `operational-service` y `agent-core` **no** llaman a esta API: validan el JWT localmente (clave pública RS256 + marcadores Redis).
- **Estados observados**: códigos HTTP reales devueltos durante `python manage.py test`, registrados instrumentando `django.test.Client.request` (no son estimaciones).

## Resumen

| Métrica | Valor |
| --- | --- |
| Operaciones REST (`/api/v1/**`) identificadas | **91** (70 rutas) |
| Operaciones analizadas (código + permisos + contrato) | **91** |
| Operaciones ejercitadas por pruebas HTTP | **91** |
| Operaciones con camino de éxito (2xx) probado en la suite | **65** |
| Operaciones públicas (sin JWT) | 17 |
| Operaciones con `5xx` observado | 3, todas intencionales por dependencia caída (`502`/`503` con código estable) |
| Endpoints no-API | `/health/`, `/healthz/` (liveness), `/readyz/` (readiness, nuevo), `/api/schema/`, `/api/docs/`, `/admin/` |

Cambios de contrato (con estrategia compatible) — ver [IMPROVEMENTS.md](IMPROVEMENTS.md):

- `POST /api/v1/auth/password/reset/` ahora **requiere `email`**; el frontend se actualizó en el mismo cambio.
- `POST /api/v1/tenants/{id}/subscription/activate/` pasó a **Superuser + MFA** (antes cualquier admin de tenant podía auto-asignarse un plan) y valida `plan`.
- `DELETE /api/v1/tenants/{id}/` devuelve `503 AUTH_503_WORKSPACE_UNAVAILABLE` (antes `500`) cuando no puede detener el espacio operativo.
- `detail` de los errores es ahora texto legible (antes podía ser un `repr` de Python); `errors[]` conserva el detalle por campo y ahora incluye el `code` real.
- `POST /api/v1/auth/introspect/` vuelve a ser utilizable por service accounts (antes el autenticador global rechazaba su token antes de llegar a la vista).

## Inventario

| # | Método | Ruta | Acceso | Consumidores | Estados observados (suite HTTP) | Éxito 2xx probado |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | GET | `/api/v1/audit/` | Tenant `audit.read` | API / operadores | 200, 401 | Sí |
| 2 | GET | `/api/v1/audit/{id}/` | Tenant `audit.read` | API / operadores | 200, 401 | Sí |
| 3 | POST | `/api/v1/auth/client-credentials/` | Pública | API / operadores | 200, 400, 401 | Sí |
| 4 | POST | `/api/v1/auth/email/confirm/` | Pública | CRM app | 400 | No (ver nota) |
| 5 | POST | `/api/v1/auth/email/resend/` | JWT (usuario) | API / operadores | 401 | No (ver nota) |
| 6 | POST | `/api/v1/auth/google/` | Pública | CRM app | 200, 400, 403, 404, 409 | Sí |
| 7 | POST | `/api/v1/auth/introspect/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 8 | GET | `/api/v1/auth/jwks/` | Pública | API / operadores | 200 | Sí |
| 9 | POST | `/api/v1/auth/login/` | Pública | CRM app, smoke E2E | 200, 400, 429 | Sí |
| 10 | POST | `/api/v1/auth/logout/` | JWT (usuario) | CRM app | 200, 401 | Sí |
| 11 | POST | `/api/v1/auth/logout-all/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 12 | GET | `/api/v1/auth/me/` | JWT (usuario) | CRM app, smoke E2E | 401 | No (ver nota) |
| 13 | POST | `/api/v1/auth/me/erase/` | JWT (usuario) | API / operadores | 200, 401, 409, 422 | Sí |
| 14 | GET | `/api/v1/auth/me/export/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 15 | POST | `/api/v1/auth/mfa/confirm/` | JWT (usuario) | CRM app | 401 | No (ver nota) |
| 16 | POST | `/api/v1/auth/mfa/setup/` | JWT (usuario) | CRM app | 401, 409 | No (ver nota) |
| 17 | POST | `/api/v1/auth/mfa/verify/` | JWT (usuario) | API / operadores | 401 | No (ver nota) |
| 18 | GET | `/api/v1/auth/options/` | Pública | CRM app | 200 | Sí |
| 19 | POST | `/api/v1/auth/password/change/` | JWT (usuario) | API / operadores | 200, 400, 401 | Sí |
| 20 | POST | `/api/v1/auth/password/forgot/` | Pública | CRM app | 400 | No (ver nota) |
| 21 | POST | `/api/v1/auth/password/initial-set/` | JWT (usuario) | API / operadores | 401 | No (ver nota) |
| 22 | POST | `/api/v1/auth/password/reset/` | Pública | CRM app | 200, 400 | Sí |
| 23 | PATCH | `/api/v1/auth/profile/` | JWT (usuario) | CRM app | 200, 401 | Sí |
| 24 | POST | `/api/v1/auth/profile/avatar/` | JWT (usuario) | CRM app | 400, 401 | No (ver nota) |
| 25 | POST | `/api/v1/auth/refresh/` | JWT (usuario) | CRM app | 200, 401 | Sí |
| 26 | POST | `/api/v1/auth/signup/` | Pública | CRM app, smoke E2E | 202, 400 | Sí |
| 27 | POST | `/api/v1/auth/signup/complete/` | Pública | CRM app, smoke E2E | 201, 400, 409 | Sí |
| 28 | POST | `/api/v1/auth/verify/` | Pública | API / operadores | 200, 400, 401 | Sí |
| 29 | GET | `/api/v1/contact/csrf/` | Pública | Landing, smoke E2E | 200 | Sí |
| 30 | POST | `/api/v1/contact/messages/` | Pública | Landing, smoke E2E | 201, 400, 403 | Sí |
| 31 | GET | `/api/v1/contact/messages/dsar/` | Staff (`IsAdminUser`) | API / operadores | 200, 401, 403 | Sí |
| 32 | DELETE | `/api/v1/contact/messages/dsar/` | Staff (`IsAdminUser`) | API / operadores | 200, 401 | Sí |
| 33 | POST | `/api/v1/rbac/membership-roles/assign/` | Tenant `roles.assign` | API / operadores | 200, 401, 403 | Sí |
| 34 | GET | `/api/v1/rbac/permissions/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 35 | GET | `/api/v1/rbac/permissions/{id}/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 36 | GET | `/api/v1/rbac/roles/` | Tenant `roles.assign` | API / operadores | 200, 401 | Sí |
| 37 | POST | `/api/v1/rbac/roles/` | Tenant `roles.assign` | API / operadores | 201, 401, 403 | Sí |
| 38 | GET | `/api/v1/rbac/roles/{id}/` | Tenant `roles.assign` | API / operadores | 200, 401 | Sí |
| 39 | PUT | `/api/v1/rbac/roles/{id}/` | Tenant `roles.assign` | API / operadores | 200, 401 | Sí |
| 40 | PATCH | `/api/v1/rbac/roles/{id}/` | Tenant `roles.assign` | API / operadores | 400, 401, 403 | No (ver nota) |
| 41 | DELETE | `/api/v1/rbac/roles/{id}/` | Tenant `roles.assign` | API / operadores | 400, 401 | No (ver nota) |
| 42 | POST | `/api/v1/rbac/roles/{id}/permissions/` | Tenant `roles.assign` | API / operadores | 200, 400, 401, 403 | Sí |
| 43 | GET | `/api/v1/security/api-keys/` | Tenant `api_keys.manage` + MFA | API / operadores | 200, 401, 403 | Sí |
| 44 | POST | `/api/v1/security/api-keys/` | Tenant `api_keys.manage` + MFA | API / operadores | 201, 401, 403 | Sí |
| 45 | GET | `/api/v1/security/api-keys/{id}/` | Tenant `api_keys.manage` + MFA | API / operadores | 200, 401 | Sí |
| 46 | PUT | `/api/v1/security/api-keys/{id}/` | Tenant `api_keys.manage` + MFA | API / operadores | 401 | No (ver nota) |
| 47 | PATCH | `/api/v1/security/api-keys/{id}/` | Tenant `api_keys.manage` + MFA | API / operadores | 401 | No (ver nota) |
| 48 | DELETE | `/api/v1/security/api-keys/{id}/` | Tenant `api_keys.manage` + MFA | API / operadores | 401 | No (ver nota) |
| 49 | POST | `/api/v1/security/api-keys/{id}/revoke/` | Tenant `api_keys.manage` + MFA | API / operadores | 200, 401 | Sí |
| 50 | POST | `/api/v1/security/api-keys/{id}/rotate/` | Tenant `api_keys.manage` + MFA | API / operadores | 201, 401 | Sí |
| 51 | GET | `/api/v1/security/service-accounts/` | Superuser + MFA | API / operadores | 200, 401, 403 | Sí |
| 52 | POST | `/api/v1/security/service-accounts/` | Superuser + MFA | API / operadores | 201, 401 | Sí |
| 53 | GET | `/api/v1/security/service-accounts/{id}/` | Superuser + MFA | API / operadores | 200, 401 | Sí |
| 54 | PUT | `/api/v1/security/service-accounts/{id}/` | Superuser + MFA | API / operadores | 401 | No (ver nota) |
| 55 | PATCH | `/api/v1/security/service-accounts/{id}/` | Superuser + MFA | API / operadores | 401 | No (ver nota) |
| 56 | DELETE | `/api/v1/security/service-accounts/{id}/` | Superuser + MFA | API / operadores | 204, 401 | Sí |
| 57 | GET | `/api/v1/security/signing-keys/` | Superuser + MFA | API / operadores | 200, 401, 403 | Sí |
| 58 | GET | `/api/v1/security/signing-keys/{id}/` | Superuser + MFA | API / operadores | 200, 401 | Sí |
| 59 | POST | `/api/v1/security/signing-keys/rotate/` | Superuser + MFA | API / operadores | 201, 401, 403 | Sí |
| 60 | GET | `/api/v1/sessions/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 61 | GET | `/api/v1/sessions/{id}/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 62 | POST | `/api/v1/sessions/{id}/revoke/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 63 | GET | `/api/v1/sessions/status/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 64 | GET | `/api/v1/tenants/` | JWT (usuario) | API / operadores | 200, 401 | Sí |
| 65 | POST | `/api/v1/tenants/` | JWT (usuario) | API / operadores | 401 | No (ver nota) |
| 66 | GET | `/api/v1/tenants/{id}/` | Tenant `tenants.read` (GET) / `tenants.manage` | CRM app | 200, 401, 403, 404 | Sí |
| 67 | PUT | `/api/v1/tenants/{id}/` | Tenant `tenants.read` (GET) / `tenants.manage` | CRM app | 401, 404 | No (ver nota) |
| 68 | PATCH | `/api/v1/tenants/{id}/` | Tenant `tenants.read` (GET) / `tenants.manage` | CRM app | 200, 400, 401, 403, 404 | Sí |
| 69 | DELETE | `/api/v1/tenants/{id}/` | Tenant `tenants.read` (GET) / `tenants.manage` | CRM app | 204, 401, 404, 503 | Sí |
| 70 | POST | `/api/v1/tenants/{id}/activate/` | Tenant `tenants.manage` | API / operadores | 200, 401, 403, 404 | Sí |
| 71 | GET | `/api/v1/tenants/{id}/invitations/` | Tenant `members.manage` | CRM app | 200, 401, 404 | Sí |
| 72 | POST | `/api/v1/tenants/{id}/invitations/{invitation_id}/revoke/` | Tenant `members.manage` | API / operadores | 200, 401, 404 | Sí |
| 73 | POST | `/api/v1/tenants/{id}/invite/` | Tenant `members.manage` | CRM app | 201, 401, 403, 404 | Sí |
| 74 | POST | `/api/v1/tenants/{id}/logo/` | Tenant `tenants.manage` | CRM app | 401, 415 | No (ver nota) |
| 75 | GET | `/api/v1/tenants/{id}/members/` | Tenant `members.manage` | CRM app | 200, 401, 404 | Sí |
| 76 | POST | `/api/v1/tenants/{id}/members/` | Tenant `members.manage` | CRM app | 401, 404 | No (ver nota) |
| 77 | PATCH | `/api/v1/tenants/{id}/members/{membership_id}/` | Tenant `members.manage` | CRM app | 200, 400, 401, 403, 404 | Sí |
| 78 | DELETE | `/api/v1/tenants/{id}/members/{membership_id}/` | Tenant `members.manage` | CRM app | 200, 400, 401, 404 | Sí |
| 79 | GET | `/api/v1/tenants/{id}/runtime/` | Tenant `tenants.read` | CRM app | 200, 401, 404 | Sí |
| 80 | POST | `/api/v1/tenants/{id}/runtime/provision/` | Tenant `tenants.manage` | CRM app | 401, 404, 502 | No (ver nota) |
| 81 | POST | `/api/v1/tenants/{id}/runtime/rotate-ingest-key/` | Tenant `tenants.manage` | API / operadores | 401, 404 | No (ver nota) |
| 82 | POST | `/api/v1/tenants/{id}/subscription/activate/` | Superuser + MFA | API / operadores | 200, 400, 401, 403 | Sí |
| 83 | POST | `/api/v1/tenants/{id}/suspend/` | Tenant `tenants.manage` | API / operadores | 200, 401, 404 | Sí |
| 84 | GET | `/api/v1/tenants/{id}/whatsapp/` | Tenant `whatsapp.connect` | CRM app | 200, 401, 403, 404, 503 | Sí |
| 85 | POST | `/api/v1/tenants/{id}/whatsapp/` | Tenant `whatsapp.connect` | CRM app | 401, 404 | No (ver nota) |
| 86 | DELETE | `/api/v1/tenants/{id}/whatsapp/` | Tenant `whatsapp.connect` | CRM app | 401, 404 | No (ver nota) |
| 87 | POST | `/api/v1/tenants/invitations/accept/` | Pública | CRM app | 200, 400 | Sí |
| 88 | GET | `/api/v1/tenants/invitations/preview/` | Pública | CRM app | 400 | No (ver nota) |
| 89 | POST | `/api/v1/tenants/invitations/reject/` | Pública | CRM app | 400 | No (ver nota) |
| 90 | POST | `/api/v1/tenants/onboarding/` | JWT (usuario) | CRM app, smoke E2E | 201, 401 | Sí |
| 91 | GET | `/api/v1/tenants/privacy-profile/{slug}/` | Pública | API / operadores | 200 | Sí |

## Notas sobre operaciones sin camino 2xx en la suite

Todas tienen control de acceso probado (401 anónimo / 403-404 fuera del tenant). El éxito queda cubierto de otra forma o está documentado como pendiente:

| Operaciones | Cobertura del éxito |
| --- | --- |
| `auth/me` (GET), `auth/signup*`, `tenants/onboarding` | Smoke E2E sobre el stack Docker completo (`smoke.py --standard`, verificado). |
| `auth/mfa/setup`, `auth/mfa/confirm`, `auth/mfa/verify` | Lógica de servicio probada en `MfaHardeningTests` (TOTP, anti-replay, códigos de recuperación); el endpoint HTTP de éxito queda pendiente (AUTH-P3-04). |
| `auth/password/forgot`, `auth/email/resend`, `auth/email/confirm`, `auth/password/initial-set` | Servicios probados en `PasswordResetHardeningTests` / pruebas de registro; envío real de correo deshabilitado en pruebas por diseño. |
| `tenants/{id}/runtime/provision`, `rotate-ingest-key`, `whatsapp` (POST/DELETE) | Dependen de `operational-service`/`baileys-services`; se prueba el manejo de fallo (502/503) y la autorización. El éxito se verifica en el smoke E2E (aprovisionamiento al crear el primer workspace). |
| `PUT/PATCH/DELETE security/api-keys/{id}`, `PUT/PATCH security/service-accounts/{id}`, `PATCH/DELETE rbac/roles/{id}`, `PUT tenants/{id}`, `POST tenants/`, `POST tenants/{id}/members/`, `POST tenants/{id}/logo/`, `profile/avatar`, `invitations/preview|reject` | CRUD genérico de DRF o flujos con archivo; recomendaciones de contrato en ROADMAP (AUTH-P3-01..03). |
