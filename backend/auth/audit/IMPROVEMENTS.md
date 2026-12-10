# IMPROVEMENTS — `backend/auth`

Mejoras aplicadas, con su justificación, archivos y beneficio. Las métricas incluidas son las que se midieron; donde no hubo medición se dice expresamente.

## 1. Seguridad

| Mejora | Justificación | Archivos principales | Beneficio |
| --- | --- | --- | --- |
| Recuperación de contraseña ligada a la cuenta, con límite de intentos, atómica y con revocación | Un código global de 6 dígitos sin email permitía tomar cuentas por fuerza bruta distribuida (AUTH-P0-01) | `apps/security/{serializers,services,views,models}.py`, migración `security.0003_password_reset_attempts` | El espacio de búsqueda pasa a ser un código por cuenta con como máximo `PASSWORD_RESET_MAX_ATTEMPTS` intentos; desaparecen los 500 por colisión |
| IP de cliente confiable (`TRUSTED_PROXY_COUNT`) | `X-Forwarded-For` falsificable anulaba throttling y bloqueo de login (AUTH-P0-02) | `apps/shared/network.py`, `config/settings/base.py`, `apps/{contact,audit,sessions}` | Un único punto de verdad para IP en DRF, axes, sesiones y auditoría |
| Planes sólo por plataforma | Escalamiento de privilegios económico (AUTH-P0-03) | `apps/tenants/{views,serializers}.py`; `frontend/app/.../tenant.service.ts` (método muerto eliminado) | Ningún tenant puede alterar su facturación |
| MFA robusto | Reemplazo de factor y replay (AUTH-P0-04); recovery codes inservibles (AUTH-P1-09) | `apps/security/services.py`, `apps/accounts/{serializers,public_auth}.py`, login del frontend | Segundo factor efectivo y recuperable |
| Autenticación ligada a sesión + revocación en la propia API | El IAM aceptaba tokens revocados (AUTH-P1-01/02) | `apps/shared/authentication.py`, `apps/sessions/revocation.py`, `apps/rbac/views.py` | Logout, cambio de contraseña o de rol cortan el acceso de inmediato en todos los servicios |
| Errores sin detalles internos y legibles | Fuga de hosts internos (AUTH-P1-06) y `repr` de Python en la UI (AUTH-P1-13) | `apps/tenants/{views,services}.py`, `apps/shared/exceptions.py` | Mensajes accionables para el usuario; `errors[]` con códigos reales |
| Endurecimiento de subidas | Decompression bombs / formatos (AUTH-P1-08) | `apps/shared/image_uploads.py` | Límite de 25 MP y formatos permitidos |
| Arranque seguro en producción | Token interno por defecto aceptado (AUTH-P1-11) | `config/settings/base.py` | Falla rápido con configuración insegura |
| Guardia de esquema | Nada impedía publicar un endpoint sin auth (AUTH-P2-08) | `apps/shared/test_endpoint_contracts.py` | Un endpoint nuevo rompe CI hasta clasificarse como público o protegido |

## 2. Funcionalidad y UX

| Mejora | Archivos | Beneficio |
| --- | --- | --- |
| Restablecer contraseña vuelve a funcionar en la UI (regex corregida, campo correo, email por `state` y no por URL) | `frontend/app/.../reset-password-page/*`, `forgot-password-page.component.ts`, `auth-api.service.ts` | Flujo completo usable; sin PII en URLs ni historial |
| Login acepta códigos de recuperación (hasta 16 caracteres, sin `inputmode=numeric`) | `login-page.component.{html,ts}` | El usuario sin su app TOTP no queda bloqueado |
| Introspección utilizable por service accounts | `apps/security/views.py` | Integraciones M2M pueden validar tokens |
| `DELETE /tenants/{id}/` con dependencia caída → 503 reintentable | `apps/tenants/views.py` | Semántica coherente con `suspend` |

## 3. Renombrado `auth-service` → `auth`, `flowkron` → `kronflow`

- Directorio, servicio Compose, alias de red, variables `KRONFLOW_*`, defaults de JWT/salts/remitente, cabeceras `X-KronFlow-*`, prefijo Redis, claves de navegador, tenant de plataforma y documentación.
- Compatibilidad: ver la tabla completa en [INTEGRATIONS.md §4](INTEGRATIONS.md#4-contrato-de-compatibilidad-del-renombrado). Ningún token, sesión, enlace firmado, clave cifrada, webhook ni volumen existente queda huérfano.
- Variables nuevas, documentadas en `backend/auth/README.md`, `.env.example` (raíz y servicio) y conectadas en `deploy/compose/backend.yml`: `JWT_LEGACY_ISSUERS`, `JWT_LEGACY_AUDIENCES`, `SIGNING_KEY_ENCRYPTION_LEGACY_SALTS`, `TRUSTED_PROXY_COUNT`, `PASSWORD_RESET_MAX_ATTEMPTS`.

## 4. Operación, observabilidad y rendimiento

| Mejora | Archivos | Beneficio / métrica |
| --- | --- | --- |
| `/readyz/` con `SELECT 1`; healthchecks de Dockerfile y Compose apuntan a readiness | `config/urls.py`, `Dockerfile`, `deploy/compose/backend.yml` | Los dependientes (`agent-core`, frontends) sólo arrancan con la base disponible; verificado en el stack (`auth` healthy) |
| Imagen sin `build-essential` ni `libpq-dev` | `Dockerfile` | Imagen final de 393 MB. **No se midió la imagen anterior**, así que no se informa reducción |
| `exec gunicorn`, `--graceful-timeout 30`, access log a stdout | `Dockerfile` | Señales de parada llegan a gunicorn; apagado ordenado |
| Logs JSON con `service`, `request_id`, `correlation_id` y redacción de PII | `apps/shared/{logging,middleware}.py`, `LOGGING` | Trazabilidad entre servicios sin datos personales |
| `is_token_revoked` con un único `MGET` y clientes Redis cacheados | `apps/sessions/revocation.py` | Una ida a Redis por request autenticado. Sin benchmark de latencia ejecutado |
| Índice `iam_pwreset_user_active_idx` (user, used_at, expires_at) | migración `security.0003` | Búsqueda del código activo por usuario indexada. Sin medición de planes de consulta |
| Dependencias eliminadas: `django-ratelimit`, `qrcode`, `django-structlog` | `requirements.txt` | Menos superficie; `pip-audit` limpio |

## 5. Calidad y pruebas

- 45 pruebas nuevas en `backend/auth` (27 de regresión + 18 de contrato), dos reforzadas, más 1 en operational-service, 2 en agent-core y 5 specs de frontend.
- Cobertura HTTP real de operaciones: de 38/91 a **91/91** ejercitadas y **65/91** con éxito probado.

## 6. Oportunidades futuras

Ver P3 en [ROADMAP.md](ROADMAP.md): deprecar `POST /members/`, revocación lógica de API keys, decisión sobre JWKS para tokens de usuario, cierre de la ventana de compatibilidad, completar pruebas HTTP de MFA/subidas y eliminar las advertencias de `drf-spectacular`.
