# TEST_REPORT — `backend/auth` y servicios relacionados

Todas las cifras son salidas reales de comandos ejecutados el 2026-12-10 en Windows 11 + Docker Desktop 29.9.3. Nada se estimó.

## 1. Resumen

| Área | Comando | Resultado |
| --- | --- | --- |
| `backend/auth` | `ruff check --select E9,F63,F7,F82 .` · `python manage.py check` · `python manage.py makemigrations --check --dry-run` · `python manage.py test` | Ruff OK · 0 issues · sin migraciones pendientes · **101/101 OK** |
| `backend/operational-service` | `ruff …` · `KRONFLOW_TEST_POSTGRES_BIN=…/PostgreSQL/18/bin python -m unittest discover -s tests` · `python -c "from app.main import app; assert app.openapi()['paths']"` | Ruff OK · **174 OK (1 skip)** en 965,8 s · OpenAPI OK. La prueba nueva de compatibilidad se añadió después y se ejecutó aparte: `tests.test_cycle2_security_foundations` **5/5 OK** |
| `backend/agent-core` | `ruff …` · `python -m pytest -q` | Ruff OK · **65 passed** |
| `backend/mail-service` | `ruff …` · `python -m pytest -q` | Ruff OK · **11 passed** |
| `backend/baileys-services` | `npm ci` · `npm test` | **33/33 pass** |
| `frontend/app` | `npm ci` · `npm run lint` · `npm test` · `npm run build` | Lint OK · **38/38** (11 archivos) · build OK |
| `frontend/landing` | — | No ejecutado: el cambio no tocó la landing (`git diff --stat HEAD -- frontend/landing` vacío) |
| Compose | `docker compose --env-file .env.example config --quiet` · `docker compose -f compose.demo.yaml --env-file .env.example config --quiet` · `backend/auth: docker compose --env-file .env.example config --quiet` | Los tres OK |
| Imagen auth | `docker build -t kronflow-auth:audit backend/auth` + import de `psycopg`, `argon2`, `PIL`, `cryptography`, `django` dentro de la imagen | OK (libpq 17.6, Django 5.2.20; 393 MB) |
| Stack completo | `docker compose -f compose.yaml --env-file .env.example -p kronflow-smoke-b up --build --wait` (`AUTH_PORT=18000`) | **10/10 servicios healthy** |
| Smoke E2E | `python deploy/bootstrap/smoke.py kronflow-smoke-b --standard` | **OK**: stack limpio sin superusuario, verificación de cuenta, primer workspace y acceso a sus datos operacionales |
| Stack con el `.env` privado (sin leerlo) tras añadir alias de red heredados | `docker compose -f compose.yaml -p kronflow-smoke-c up --build --wait` | **10/10 healthy** (antes `agent-core` quedaba unhealthy). `smoke.py` se detiene en el signup con `503`: el `.env` privado configura un proveedor de correo real que rechazó el envío (mail-service `502` → auth `503`, comportamiento esperado). No se reintentó para no enviar correos reales |
| Upgrade de volúmenes | `deploy/bootstrap/initialize.py` sobre volumen con sólo `password` (estado previo al renombrado) y sobre volumen vacío | Heredado → `flowkron_admin/flowkron_auth` (estable en el segundo arranque); nuevo → `kronflow_admin/kronflow_auth` |
| Navegador | `/reset-password` en el CRM servido por el stack | Campo `Correo` presente; código `123456` → `ng-valid`; sin errores de consola |
| Secretos | `gitleaks git --log-opts=--all` (historia) · `gitleaks dir` (archivos modificados/nuevos) | Historia: **no leaks** (50 commits). Archivos cambiados: 7 coincidencias = los 7 fixtures sintéticos ya aprobados en `.gitleaksignore`, en líneas **no modificadas** → 0 hallazgos nuevos |
| Dependencias | `pip-audit -r backend/auth/requirements.txt` · `npm audit --omit=dev --audit-level=high` (app) | Sin vulnerabilidades conocidas · 0 vulnerabilidades |

## 2. Cobertura real de endpoints

Medida ejecutando la suite con `django.test.Client.request` instrumentado y resolviendo cada request a su ruta (`resolve(path).route`), comparado con las 91 operaciones del esquema OpenAPI.

| Momento | Operaciones ejercitadas | Con éxito 2xx |
| --- | --- | --- |
| Inicio | 38 / 91 | — |
| Final | **91 / 91** | **65 / 91** |

Las 26 operaciones sin 2xx en la suite se detallan en [ENDPOINTS.md](ENDPOINTS.md#notas-sobre-operaciones-sin-camino-2xx-en-la-suite). Únicos `5xx` observados: `502`/`503` intencionales ante dependencias caídas, con código estable.

## 3. Pruebas añadidas

| Archivo | Pruebas | Qué protege |
| --- | --- | --- |
| `backend/auth/apps/shared/test_audit_hardening.py` | 27 | Regresiones P0/P1: reset ligado a cuenta y con límite, IP de confianza, plan sólo plataforma, MFA sin replay ni reemplazo, recovery codes, revocación, compatibilidad del renombrado, request-id, readiness, imágenes, `detail` legible |
| `backend/auth/apps/shared/test_endpoint_contracts.py` | 18 | Matriz de acceso sobre **todo** el esquema (públicos exactos; tenant ajeno nunca 2xx) y caminos felices de administración, sesiones, API keys, service accounts, firma e introspección |
| `backend/auth/apps/accounts/test_security_cycle2.py` | reforzada | Tras logout el access token previo debe dar 401 |
| `backend/auth/apps/rbac/test_boundaries.py` | reforzada | Borrado con dependencia caída: 503 + `AUTH_503_WORKSPACE_UNAVAILABLE` (antes aceptaba 500) |
| `backend/operational-service/tests/test_cycle2_security_foundations.py` | 1 | Prefijo Redis e issuer heredados aceptados; ventana cerrable |
| `backend/agent-core/app/tests/test_jwt_revocation.py` | 2 | Ídem en agent-core |
| `frontend/app/src/app/core/utils/token-storage.spec.ts` | 2 | Migración única `flowkron.*` → `kronflow.*` sin pisar sesión vigente |
| `frontend/app/src/app/domains/auth/data-access/auth-api.service.spec.ts` | 1 | `resetPassword` envía `email`, `token`, `new_password` |
| `frontend/app/src/app/domains/auth/features/reset-password-page/reset-password-page.component.spec.ts` | 2 | Regex del código y payload normalizado |

Ninguna prueba existente se debilitó ni se eliminó.

## 4. Errores encontrados durante la ejecución y su corrección

| Error | Causa | Corrección |
| --- | --- | --- |
| 8 errores en la suite base | Sin par RS256 local | `scripts/generate_jwt_keys.py` (igual que CI); claves locales ignoradas por Git, nunca leídas ni publicadas |
| `SyntaxError` en `accounts/views.py` | Edición con codificación cp1252 | Reescritura en UTF-8 |
| 429 cruzados entre suites | Contadores de throttle en cache compartida | `IsolatedThrottleTestCase` limpia la cache |
| `test_prv007` fallaba | Reutilizaba un access token tras logout (el bug corregido) | La prueba ahora exige 401 y vuelve a iniciar sesión |
| Introspección 401 con token de service account | Bug real (AUTH-P1-12) | `authentication_classes = []` |
| Spec de reset fallaba | Mi valor de prueba con espacios no es un email válido | Valor corregido; el input `type=email` del navegador ya recorta |
| `agent-core` unhealthy en el primer smoke | El `.env` **privado** del operador (no leído) define `OPERATIONAL_SERVICE_URL` con el host `flowkron-operational-service`, que el renombrado había eliminado | Alias de red `flowkron-*` conservados como compatibilidad; verificado: stack 10/10 healthy con el `.env` privado |
| `password authentication failed` en el segundo smoke | El volumen desechable se inicializó con credenciales del `.env` privado y luego se arrancó con `.env.example` | Proyecto nuevo `kronflow-smoke-b`; no se ejecutó `down -v` (requiere aprobación según AGENTS.md) |

## 5. Validaciones pendientes o no ejecutadas

- **Smoke de `compose.demo.yaml`**: sólo se validó su configuración; el arranque y `smoke.py` en modo demo no se ejecutaron.
- **Envío real de un reset desde el navegador**: no se envió el formulario porque el build del CRM apunta a `localhost:8000`, ocupado por otro proyecto local; el contrato quedó cubierto por specs y pruebas backend.
- **Smoke completo con el `.env` privado**: el stack levanta sano, pero el flujo de signup requiere correo de consola; con el proveedor real configurado no se ejecutó para no enviar correos.
- **Volúmenes desechables** `kronflow-smoke_*`, `kronflow-smoke-b_*` y `kronflow-smoke-c_*` quedaron en Docker (contenedores detenidos con `down` sin `-v`). Se pueden borrar con `docker compose -p <proyecto> down -v` (para cada uno de los tres) cuando el operador lo apruebe.
- Huecos de prueba listados en AUTH-P3-04.

## 6. Reproducir

```powershell
cd backend/auth
python scripts/generate_jwt_keys.py
$env:DJANGO_DEBUG='True'; $env:JWT_PRIVATE_KEY_PATH='keys/jwt_private.pem'; $env:JWT_PUBLIC_KEY_PATH='keys/jwt_public.pem'
ruff check --select E9,F63,F7,F82 .
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

```powershell
$env:AUTH_PORT='18000'   # solo si el 8000 está ocupado
docker compose -f compose.yaml --env-file .env.example -p kronflow-smoke up --build --wait --wait-timeout 300
python deploy/bootstrap/smoke.py kronflow-smoke --standard
docker compose -f compose.yaml --env-file .env.example -p kronflow-smoke down
```
