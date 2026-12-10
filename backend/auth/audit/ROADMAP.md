# ROADMAP — `backend/auth`

Estados: **Por hacer** · **En progreso** · **Presentar** (requiere decisión u acción de una persona) · **Terminado** (implementado, probado y documentado). Actualizado al cierre de la auditoría (2026-12-10).

Las pruebas citadas viven en `backend/auth/apps/**/test*.py` salvo indicación; su ejecución está en [TEST_REPORT.md](TEST_REPORT.md).

## P0 — Crítico

| ID | Problema | Componentes | Solución | Dependencias | Criterios de aceptación | Pruebas | Estado |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AUTH-P0-01 | Código de reset global, sin email, sin límite de intentos, colisiones 500, no atómico, sin revocación | `security/serializers.py`, `security/services.py`, `security/views.py`, migración `security.0003`, frontend reset/forgot | Código HMAC ligado a `user_id`; `email` obligatorio; `select_for_update`; `failed_attempts` con quemado en `PASSWORD_RESET_MAX_ATTEMPTS`; un código vigente por cuenta; 1 correo/60 s; revoca sesiones y JWT | AUTH-P1-10 (frontend) | Código de otra cuenta rechazado; 5 fallos queman el código; código igual en dos cuentas sin 500; JWT previos → 401 | `PasswordResetHardeningTests` (6), `ResetPasswordComponent` spec, `AuthService password reset` spec | Terminado |
| AUTH-P0-02 | Spoofing de `X-Forwarded-For` evade throttles/axes | `shared/network.py`, settings (`NUM_PROXIES`, `AXES_CLIENT_IP_CALLABLE`), contact/audit/sessions | `client_ip()` único: `REMOTE_ADDR` salvo `TRUSTED_PROXY_COUNT>0` (hop N desde la derecha), validado con `ipaddress` | — | Cabecera falsa no cambia la identidad de throttle; con 1 proxy se usa el hop correcto | `ThrottleIdentityTests` | Terminado |
| AUTH-P0-03 | Auto-upgrade de plan por admin de tenant | `tenants/views.py`, `tenants/serializers.py`, frontend `tenant.service.ts` | `IsPlatformAdminWithMfa` + `SubscriptionActivationSerializer` (plan en choices); método muerto del frontend eliminado | — | Owner → 403 y plan intacto; superuser sin MFA → 403; plan desconocido → 400 | `SubscriptionAndWorkspaceStateTests` | Terminado |
| AUTH-P0-04 | Reemplazo de MFA activo; replay de TOTP | `security/services.py`, `security/views.py` | `MfaAlreadyEnabled` → 409; ventana ±1 con marca `cache.add` por contador | — | Setup con MFA activo → 409; mismo código dos veces → rechazado | `MfaHardeningTests` | Terminado |

## P1 — Alto

| ID | Problema | Solución | Criterios de aceptación | Pruebas | Estado |
| --- | --- | --- | --- | --- | --- |
| AUTH-P1-01 | API IAM aceptaba tokens revocados/de sesiones cerradas | `SessionBoundJWTAuthentication` (sesión ACTIVE del mismo usuario, no expirada + Redis) | Logout → mismo access 401 en `/me` | `test_security_cycle2` (reforzada), `SessionAndAccountTests`, `test_revoked_session_token_is_reported_inactive_by_introspection` | Terminado |
| AUTH-P1-02 | Cambios de contraseña/rol sin revocar JWT | `revoke_user_tokens` en reset, initial-set, confirm con contraseña, asignación de rol, permisos de rol y borrado de rol | Token previo rechazado | `test_valid_code_resets_password_once_and_revokes_sessions`, `test_role_assignment_revokes_member_tokens`, `test_member_role_change_and_removal` (initial-set/confirm por revisión → AUTH-P3-04) | Terminado |
| AUTH-P1-03 | Miembro revocado lista tenants | `get_queryset` filtra `memberships__status=ACTIVE` | Revocado → 403/404 | `SubscriptionAndWorkspaceStateTests`, `TenantAdministrationTests` | Terminado |
| AUTH-P1-04 | `update_member` 500 con id inválido | 404 `MEMBER_NOT_FOUND` | id inexistente/no numérico → 404 | `SubscriptionAndWorkspaceStateTests` | Terminado |
| AUTH-P1-05 | `pending_purge` conserva entitlements | Igual que `archived`: `[]` | Sin permisos efectivos | `SubscriptionAndWorkspaceStateTests` | Terminado |
| AUTH-P1-06 | Fuga de `str(exc)` interno | Mensajes genéricos 502 + log `warning`; `last_error` = `operational_http_<code>`/clase | Respuesta sin URL interna | `test_runtime_failures_do_not_leak_internal_endpoints` | Terminado |
| AUTH-P1-07 | Logs sin PII-redaction ni correlación; `X-Request-ID` reflejado | Filtros `pii_redaction` + `request_context`; validación `^[A-Za-z0-9._:-]{1,128}$` | ID malicioso reemplazado; filtros activos en el handler de consola | `test_injected_request_id_is_replaced`; cableado del filtro PII verificado por revisión de `LOGGING` (sin prueba dedicada → AUTH-P3-04) | Terminado |
| AUTH-P1-08 | Decompression bomb / formatos | `MAX_IMAGE_PIXELS=25M`, lista de formatos | Imagen sobredimensionada rechazada | `test_oversized_image_dimensions_are_rejected` (lista de formatos sin prueba dedicada → AUTH-P3-04) | Terminado |
| AUTH-P1-09 | Códigos de recuperación no usables | `verify_second_factor` (TOTP o recovery de un uso) en login y Google; frontend acepta hasta 16 caracteres | Recovery funciona una sola vez | `test_recovery_code_signs_in_exactly_once` (ruta Google por revisión) | Terminado |
| AUTH-P1-10 | Reset inutilizable en la UI | Regex corregida, campo `email`, state del router | Código `123456`/`123-456` válido; body con email | `reset-password-page.component.spec.ts`, verificación en navegador | Terminado |
| AUTH-P1-11 | Token interno por defecto en producción | `ImproperlyConfigured` fuera de DEBUG | Arranque falla con el default | `manage.py check` en CI (DEBUG) + revisión | Terminado |
| AUTH-P1-12 | Introspección inutilizable para service accounts | `authentication_classes = []` en la vista (autentica ella misma) | Token de service account con scope introspecta → 200 `active` | `PlatformMachineIdentityTests` | Terminado |
| AUTH-P1-13 | `detail` con `repr` de Python mostrado al usuario | `_human_detail()` + `code` real en `errors[]` | Sin `ErrorDetail` ni `{` en `detail` | `test_error_detail_is_readable_text_not_a_python_repr` | Terminado |
| AUTH-P1-14 | Email en query string | `router.navigate(..., { state: { email } })` | URL de reset sin `email` | Revisión + spec del componente | Terminado |

## P2 — Medio

| ID | Problema | Solución | Pruebas / evidencia | Estado |
| --- | --- | --- | --- | --- |
| AUTH-P2-01 | Renombrado `auth-service`→`auth`, `flowkron`→`kronflow` con compatibilidad | Ver [INTEGRATIONS.md §4](INTEGRATIONS.md#4-contrato-de-compatibilidad-del-renombrado) | `RenameCompatibilityTests`, pruebas de prefijo/issuer en operational y agent-core, specs de `token-storage`, simulación de volumen heredado, smoke E2E | Terminado |
| AUTH-P2-02 | Readiness, imagen y proceso | `/readyz/` (DB), healthcheck Docker/Compose a `/readyz/`, imagen sin toolchain, `exec gunicorn` + graceful + access log | `docker build`, stack `healthy`, `readyz` 200 | Terminado |
| AUTH-P2-03 | Dependencias sin uso | Eliminadas `django-ratelimit`, `qrcode`, `django-structlog` | Suite completa + `pip-audit` | Terminado |
| AUTH-P2-04 | Permisos inseguros sin uso | Eliminados `IsTenantMember`, `IsTenantAdmin` | Suite completa | Terminado |
| AUTH-P2-05 | `DELETE /tenants/{id}/` → 500 | `WorkspaceUnavailable` 503 | `test_failed_channel_stop_prevents_delete` (ahora exige 503 + código) | Terminado |
| AUTH-P2-06 | Throttles de invitación y correo | scopes `invitation` 20/min, `email` 10/min | Configuración revisada; sin prueba dedicada de los nuevos scopes (→ AUTH-P3-04) | Terminado |
| AUTH-P2-07 | Longitudes máximas en login/cambio | `max_length` en serializers | Suite | Terminado |
| AUTH-P2-08 | Sin guardia de esquema | `SchemaWideAccessTests` (públicos = lista declarada; tenant ajeno nunca 2xx) | `test_endpoint_contracts.py` | Terminado |

## P3 — Mejora continua

| ID | Problema | Propuesta | Criterio de aceptación | Estado |
| --- | --- | --- | --- | --- |
| AUTH-P3-01 | `POST /tenants/{id}/members/` sólo re-agrega al propio llamador (redundante) | Deprecar con aviso y retirar en la siguiente versión mayor | Sin consumidores; respuesta `410` documentada | Por hacer |
| AUTH-P3-02 | API keys: `PUT/PATCH` sin efecto y `DELETE` borra el registro (pierde rastro) | Limitar a `revoke`/`rotate`; `DELETE` → revocación lógica | Auditoría conserva la clave revocada | Por hacer |
| AUTH-P3-03 | Login con `tenant_id` ajeno devuelve token de onboarding | Decidir si debe ser 403 explícito | Decisión de producto | Presentar |
| AUTH-P3-04 | Huecos de prueba: éxito HTTP de MFA setup/confirm/verify, avatar/logo e initial-set; filtro PII en logs; lista de formatos de imagen; scopes `invitation`/`email` | Añadir pruebas dedicadas | Cada caso con prueba propia | Por hacer |
| AUTH-P3-05 | Ventana de compatibilidad del renombrado | Vaciar `JWT_LEGACY_*`, `SIGNING_KEY_ENCRYPTION_LEGACY_SALTS`, quitar alias de cabeceras/prefijo tras 2027-01-31 | Sin tráfico heredado en logs | Por hacer |
| AUTH-P3-06 | JWKS sólo publica claves administradas (service accounts); los tokens de usuario se firman con la clave RS256 montada | Decidir si publicar también la clave de usuario con `kid` | Consumidores externos pueden verificar vía JWKS | Presentar |
| AUTH-P3-07 | El `.env` privado del operador aún usa hosts `flowkron-*` y quizá variables `FLOWKRON_*` (que ya no se leen) | Alias de red heredados añadidos (stack 10/10 sano con ese `.env`); el operador debe renombrar `FLOWKRON_*`→`KRONFLOW_*` y migrar hosts a `kronflow-*` antes del cierre de la ventana | `.env` sin referencias `flowkron` | Presentar |
| AUTH-P3-08 | `drf-spectacular` emite 87 advertencias (37 únicas) por `APIView` sin serializer declarado | Anotar `@extend_schema` en vistas restantes | 0 advertencias | Por hacer |
