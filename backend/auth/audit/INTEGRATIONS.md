# INTEGRATIONS — `backend/auth`

Cómo se comunica el servicio IAM con el resto de KronFlow. Cada flecha proviene del código (`config/settings/base.py`, `apps/tenants/services.py`, `apps/shared/email_backend.py`, `apps/sessions/revocation.py` y las llamadas `API_BASE_URL` del frontend) y fue ejercitada en el smoke de Compose (ver [TEST_REPORT.md](TEST_REPORT.md)).

## 1. Mapa de contexto

```mermaid
flowchart LR
  subgraph Navegador
    APP[CRM Web App<br/>frontend/app]
    LAND[Landing<br/>frontend/landing]
  end
  subgraph Backend
    AUTH[auth<br/>Django · :8000]
    OPS[operational-service<br/>FastAPI · :8001]
    AGENT[agent-core<br/>FastAPI · :8002]
    BAILEYS[baileys-services<br/>Node · :3001 interno]
    MAIL[mail-service<br/>FastAPI · interno]
  end
  PG[(PostgreSQL 18<br/>esquema IAM)]
  REDIS[(Redis<br/>cache · throttles · revocación)]
  GOOGLE[Google Identity Services]
  RESEND[Resend HTTPS]

  APP -- "Bearer JWT · /api/v1/auth, /tenants" --> AUTH
  LAND -- "CSRF + /contact/messages" --> AUTH
  AUTH -- "X-Internal-Token · /internal/tenants/*" --> OPS
  AUTH -- "Bearer token interno · /internal/baileys/tenants/{id}/session" --> BAILEYS
  AUTH -- "Bearer MAIL_INTERNAL_API_KEY · correo transaccional" --> MAIL
  MAIL --> RESEND
  AUTH -- "verificación de ID token" --> GOOGLE
  AUTH --- PG
  AUTH -- "escribe kronflow:jwt_revoked:* (+ prefijo heredado)" --> REDIS
  OPS -- "lee marcadores de revocación" --> REDIS
  AGENT -- "lee marcadores de revocación" --> REDIS
  APP -- "Bearer JWT (verificado localmente)" --> OPS
  APP -- "Bearer JWT (verificado localmente)" --> AGENT
```

`operational-service` y `agent-core` **no** llaman a la API IAM por request: verifican el access token RS256 con la clave pública montada desde el volumen compartido `kronflow-jwt-public` y consultan los marcadores de revocación en Redis.

## 2. Fronteras de confianza

| Frontera | Credencial | Dónde se aplica |
| --- | --- | --- |
| Navegador → auth | `Authorization: Bearer <access JWT RS256>`; el refresh sólo en `/auth/refresh/` (cuerpo o cookie `HttpOnly` `kronflow_refresh`) | `apps/shared/authentication.SessionBoundJWTAuthentication` (firma, iss/aud, sesión activa, revocación Redis) + permisos por vista |
| Navegador → operational / agent-core | El mismo access JWT | `app/core/security.py` de cada servicio (`accepted_claim_values`, `is_jwt_revoked`) |
| auth → operational | `X-Internal-Token` (secreto compartido en `/run/kronflow/*`) | Rutas `/internal/*`, nunca invocadas desde Angular |
| auth → baileys / mail | `Authorization: Bearer <token interno>` | Rutas internas de cada servicio |
| Máquina → auth | Service account `client_credentials` → token firmado con una `SigningKey` administrada (publicada en JWKS) | `ClientCredentialsView`; `TokenIntrospectionView` exige scope `auth.verify_token` |
| Ingesta de canal → operational | `X-Tenant-Code` + `X-KronFlow-Key` (se acepta el heredado `X-Flowkron-Key`) | operational-service |

## 3. Flujos clave

### Login y revocación de tokens

```mermaid
sequenceDiagram
  participant U as Navegador (CRM)
  participant A as auth
  participant R as Redis
  participant O as operational-service
  U->>A: POST /auth/login {email, password, mfa_code?}
  A->>A: bloqueo axes por IP real (TRUSTED_PROXY_COUNT)
  A->>A: contraseña + TOTP (sin replay) o código de recuperación
  A-->>U: access (session_id, tenant_id, amr) + refresh
  U->>O: GET /api/v1/... Bearer access
  O->>R: MGET kronflow:jwt_revoked:{jti,session,user,tenant} (+ flowkron:…)
  O-->>U: 200
  U->>A: POST /auth/password/change
  A->>A: revoca sesiones activas
  A->>R: SET época de usuario en ambos prefijos
  U->>O: GET /api/v1/... mismo access
  O->>R: MGET … → época ≥ iat
  O-->>U: 401
```

### Recuperación de contraseña (contrato nuevo)

```mermaid
sequenceDiagram
  participant U as Navegador
  participant A as auth
  participant M as mail-service
  U->>A: POST /auth/password/forgot {email}
  A->>A: invalida códigos anteriores · máx. un correo cada 60 s
  A->>M: envía código (6 dígitos, HMAC ligado al usuario)
  A-->>U: 200 (misma respuesta exista o no el correo)
  Note over U: el correo viaja a /reset-password en el state del router, nunca en la URL
  U->>A: POST /auth/password/reset {email, token, new_password}
  A->>A: SELECT … FOR UPDATE del último código activo · compare_digest
  alt código incorrecto
    A->>A: failed_attempts += 1 (se quema en PASSWORD_RESET_MAX_ATTEMPTS)
    A-->>U: 400 TOKEN_INVALID
  else válido
    A->>A: fija contraseña · marca usado · revoca sesiones y JWT
    A-->>U: 200
  end
```

### Ciclo de vida del espacio de trabajo

```mermaid
sequenceDiagram
  participant U as Owner del tenant
  participant A as auth
  participant O as operational-service
  participant B as baileys-services
  U->>A: POST /tenants/onboarding {name}
  A->>O: POST /internal/tenants/provision
  O-->>A: runtime + ingest key de un solo uso
  U->>A: POST /tenants/{id}/suspend
  A->>O: POST /internal/tenants/{id}/suspend (primero se bloquea el procesamiento)
  A->>B: DELETE sesión de WhatsApp
  A->>A: status=suspended · revoca tokens del tenant
  Note over A,O: si una dependencia está caída → 503 WORKSPACE_UNAVAILABLE y el estado no cambia
```

## 4. Contrato de compatibilidad del renombrado

Los valores heredados se **aceptan, nunca se emiten**. Plan de retiro en `apps/shared/legacy.py` (después de 2027-01-31, muy por encima de la vida de 14 días del refresh token).

| Superficie | Valor nuevo | Aún aceptado | Dónde |
| --- | --- | --- | --- |
| `iss` / `aud` del JWT | `kronflow-auth` / `kronflow` | `flowkron-auth-service` / `flowkron` | auth `TransitionalTokenBackend`; `JWT_LEGACY_*` en los tres verificadores |
| Salt de cifrado de claves de firma | `kronflow-auth` | `flowkron-auth-service` (se re-cifra al usarse) | `SIGNING_KEY_ENCRYPTION_LEGACY_SALTS` |
| Prefijo de revocación en Redis | `kronflow:jwt_revoked:` | `flowkron:jwt_revoked:` (auth escribe ambos; verificadores leen ambos) | `revocation.py`, `app/core/security.py` |
| Enlaces firmados (signup, nonce Google) | salts `kronflow.*` | salts `flowkron.*` | `public_auth._loads_with_salts` |
| Cookie de refresh | `kronflow_refresh` | `flowkron_refresh` (se lee y se borra) | `apps/accounts/views.py` |
| Cabeceras de ingesta / MCP / voz | `X-KronFlow-Key`, `X-KronFlow-Tenant` | `X-Flowkron-Key`, `X-Flowkron-Tenant` | operational-service |
| Cabeceras de webhooks salientes | `X-KronFlow-Signature/Event-Id/Event-Type` | también se envían `X-Flowkron-*` | `outbox_dispatcher.py` |
| Almacenamiento del navegador | `kronflow.access_token`, … | `flowkron.*` se migra una vez y se borra | `token-storage.ts` |
| Tenant y proveedor de plataforma | `kronflow-platform`, `kronflow-local` | migración de datos `tenants.0008` (reversible) | auth |
| Identidad de base de datos en Compose | `kronflow_admin` / `kronflow_auth` | volúmenes creados antes del renombrado conservan `flowkron_*` (persistido en el volumen de configuración) | `deploy/bootstrap/initialize.py` |
| Alias de red | `kronflow-auth`, `kronflow-operational-service`, `kronflow-agent-core`, `kronflow-postgres`, `kronflow-redis`, `kronflow-mail-service`, `kronflow-baileys-services` | los mismos con prefijo `flowkron-` (y `flowkron-auth-service`), para `.env` privados que aún los referencian | `deploy/compose/{backend,infrastructure,email,whatsapp}.yml` |
