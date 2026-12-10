# KronFlow Operational (`backend/operational`)

Microservicio FastAPI de **KronFlow — Intelligent CRM** (*By BLANDSKRON*) que mantiene datos operacionales aislados en un schema PostgreSQL 18 por tenant (`tenant_schema_v22`, migraciones repetibles `v3–v22`). Expone lectura/escritura para el CRM, bandeja HITL, pipeline comercial, plataforma multi-agente, workflows DAG, Tool Hub/MCP, webchat, comercio/voz, campañas y privacidad ARCOP-B, ingesta omnicanal durable y endpoints internos de aprovisionamiento, migración y contexto RAG.

## Capacidades reales

- Provisiona schemas `tenant_<slug>` con aislamiento estricto y registra su runtime en tablas públicas.
- Valida JWT RS256 emitidos por `auth` para APIs de dashboard y aplica permisos RBAC por recurso (`users.read`, `crm.manage`, `agents.create`, `audit.read`).
- Valida `X-Tenant-Code` + `X-Ingest-Key` para ingesta de canales y ejecuta outbox transaccional (`FK-03`), ledger de consentimiento (`FK-04`), turnos recuperables (`FK-02`/`FK-07`) y control HITL CAS (`FK-06`/`FK-19`).
- Administra contactos canónicos, captura pública (`FK-28`), pipeline de oportunidades con control optimista (`FK-29`), propuestas tipadas IA `at-most-once` (`FK-17`/`FK-18`), campañas/conexiones delegadas (`FK-23`/`FK-24`/`FK-30`), webhooks HMAC/SSRF (`FK-11`), adjuntos privados (`FK-13`), agenda (`FK-22`), eventos de dominio (`FK-10`), KPIs consolidados (`FK-09`) y ciclo de privacidad (`export`, `erase`, `retention`, `FK-27`).
- Persiste documentos y chunks de contexto empresarial consumidos por `agent-core` mediante endpoints `/internal/*` autenticados con `X-Internal-Token`.

Límites documentados:

- Los endpoints públicos `/api/v1/agents` administran el catálogo multi-agente con revisiones inmutables, reglas, trazas y handoff; la inferencia y el simulador viven en `agent-core` y las acciones supervisadas en `/api/v1/ai-proposals`.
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

- OpenAPI: `http://localhost:8001/openapi.json`
- Swagger: `http://localhost:8001/docs`
- ReDoc: `http://localhost:8001/redoc`
- Liveness: `GET http://localhost:8001/healthz`
- Readiness DB: `GET http://localhost:8001/readyz`

`/readyz` ejecuta `SELECT 1` y responde `503` con el sobre de error estándar si PostgreSQL no está disponible. La imagen Docker y Compose usan `/readyz` como healthcheck; el worker comparte imagen y tiene el healthcheck deshabilitado (no expone HTTP).

En Compose el servicio se llama `operational` (alias de red `kronflow-operational`). Hasta el 2027-01-31 también resuelven los nombres previos al renombrado (`operational-service`, `kronflow-operational-service`, `flowkron-operational-service`) para que los `.env` privados sigan funcionando.

## Configuracion principal

| Variable | Proposito |
| --- | --- |
| `DATABASE_URL` | PostgreSQL compartido con la capa IAM |
| `INTERNAL_TOKEN` | Credencial de endpoints `/internal/*` |
| `JWT_PUBLIC_KEY` / `JWT_PUBLIC_KEY_PATH` | Clave publica de los JWT humanos de auth |
| `CORS_ALLOWED_ORIGINS` | Origenes web permitidos |
| `OPERATIONAL_PORT` | Puerto host de Compose; no lo lee FastAPI |
| `ATTACHMENT_STORAGE_DIR` | Directorio de adjuntos privados. La imagen usa `/var/lib/kronflow/attachments` (volumen `kronflow-operational-attachments`, compartido con el worker porque los barridos de retención y borrado eliminan esos archivos) |
| `JWT_REVOCATION_REDIS_URL` | Redis donde `auth` escribe los marcadores de revocación de JWT (por defecto, `REDIS_URL`; en Compose, el Redis de `auth`) |
| `PUBLIC_FORM_RATE_LIMIT_PER_MINUTE` | Envíos anónimos por formulario e IP por minuto (por defecto `10`; Redis si `REDIS_URL` está definido) |

Settings adicionales disponibles en `.env.example` y `app/core/config.py`: `APP_NAME`, `ENVIRONMENT`, `DEBUG`, `DATABASE_SCHEMA`, `DATABASE_GRANT_ROLE`, `JWT_ALGORITHM`, `JWT_AUDIENCE`, `JWT_ISSUER`, `DEFAULT_PAGE_SIZE`, `MAX_PAGE_SIZE`, `TENANT_MIGRATION_VERSION` e `INGEST_RATE_LIMIT_PER_MINUTE`.

## Contrato HTTP y límites

- Todas las respuestas JSON usan el sobre estándar (`success`/`data`/`meta` o `type`/`title`/`status`/`detail`/`error_code`/`errors`/`meta`). Los errores con detalle estructurado (p. ej. validación de workflows) devuelven `detail` legible y los hallazgos en `errors[]`; un error no controlado responde `500 OPERATIONAL_500_INTERNAL_ERROR` con `meta.request_id`, sin texto interno.
- `X-Request-ID` / `X-Correlation-ID` se aceptan si cumplen `[A-Za-z0-9._:-]{1,128}`; en otro caso se genera un UUID.
- Rutas no autenticadas (`/api/v1/public/*`, `/api/v1/forms/*`, `/api/v1/integrations/leads`, `/api/v1/mcp`) aceptan cuerpos de hasta 1 MiB (`413` si se excede); la ingesta WhatsApp mantiene su propio límite de 1 MiB y los adjuntos autenticados 10 MB.
- Los webhooks firmados (Meta, Shopify, Mercado Pago, Twilio) responden `400` ante JSON inválido o que no sea objeto.
- El webchat público (`/api/v1/public/webchat/*`) tiene CORS propio sin credenciales para funcionar embebido en sitios de clientes; la autorización real es la lista `allowed_origins` de cada widget. El resto de la API conserva `CORS_ALLOWED_ORIGINS`.
- El WebSocket `/api/v1/voice/media-stream/{call_id}` acepta la credencial en `X-KronFlow-Key` o `?api_key=`; los logs de uvicorn la redactan (`api_key=[REDACTED]`).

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

La auditoría integral del servicio (inventario de endpoints, integraciones, roadmap y evidencias) está en [audit/FINAL_REPORT.md](audit/FINAL_REPORT.md). Las fronteras entre servicios están en [ARCHITECTURE.md](../../ARCHITECTURE.md); las reglas agénticas y de validación viven en [AGENTS.md](../../AGENTS.md) y [.agents/skills/backend-multitenant/SKILL.md](../../.agents/skills/backend-multitenant/SKILL.md). Distribuido bajo [Apache License 2.0](../../LICENSE). No incluyas secretos, ingest keys ni datos personales en documentación o logs.
