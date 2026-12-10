# IMPROVEMENTS — `backend/operational`

Mejoras aplicadas en esta auditoría, con su motivo y los archivos tocados. No se reporta ninguna métrica de rendimiento que no se haya medido: el cambio de event loop (OPS-P2-01) se justifica por diseño (llamadas síncronas a PostgreSQL dentro de corutinas) y no por un benchmark.

## Seguridad y privacidad

| Mejora | Beneficio | Archivos |
| --- | --- | --- |
| Volumen compartido de adjuntos (`/var/lib/kronflow/attachments`) | Los adjuntos sobreviven a la recreación del contenedor y los barridos de retención/borrado del worker eliminan los archivos reales (antes quedaban residuos de datos personales) | `Dockerfile`, `deploy/compose/backend.yml` |
| Límite de 1 MiB en rutas no autenticadas, con o sin `Content-Length` | Un cliente anónimo ya no puede forzar lecturas de cuerpos arbitrarios a memoria | `app/core/admission.py`, `app/main.py` |
| Rate limit de formularios públicos (`PUBLIC_FORM_RATE_LIMIT_PER_MINUTE`) | Evita la creación masiva de leads y contactos falsos | `app/api/v1/capture.py`, `app/core/config.py` |
| Redacción de `api_key=`, `token=`, `ingest_key=`, `signature=` en logs | La credencial del WebSocket de media ya no queda en logs | `app/core/logging_filters.py` |
| Imagen sin privilegios (uid 10001) y directorio de adjuntos `0700` | Menor impacto ante una ejecución remota | `Dockerfile` |
| CORS del webchat sin credenciales y aislado por prefijo | El widget funciona en sitios de clientes sin abrir la API del dashboard a esos orígenes | `app/core/webchat_cors.py` |
| Validación de `X-Request-ID`/`X-Correlation-ID` | Sin reflejo de valores arbitrarios en cabeceras y logs | `app/core/contracts.py` |
| `.kronflow_attachments/` en `.gitignore` y `.dockerignore` | Adjuntos locales no se versionan ni se copian a imágenes | `.gitignore`, `.dockerignore` |

## Contrato y experiencia de usuario

| Mejora | Beneficio | Archivos |
| --- | --- | --- |
| Detalles estructurados → `detail` legible + `errors[]` | El Studio de workflows muestra cada hallazgo del compilador en lugar de un repr de Python; `error_code` estable | `app/core/contracts.py`, `frontend/app/src/app/domains/leads/domain/workflow-error.ts`, `workflows-page.component.ts` |
| Handler de último recurso | Todo `500` usa el sobre estándar con `request_id`, sin texto interno, y se correlaciona en logs | `app/core/contracts.py`, `app/main.py` |
| `400` ante JSON inválido en los cuatro webhooks firmados | Los proveedores reciben un error accionable; no se generan `500` ruidosos | `app/core/payloads.py`, `commerce.py`, `voice.py`, `integrations.py` |
| Se conservan las cabeceras de `HTTPException` | `Retry-After` llega a los clientes en los `429` | `app/core/contracts.py` |

## Operación y despliegue

| Mejora | Beneficio | Archivos |
| --- | --- | --- |
| Renombrado a `operational` con alias heredados | Nombre coherente con `auth`; los `.env` privados siguen funcionando hasta 2027-01-31 | carpeta, Compose, docs |
| `HEALTHCHECK /readyz`, `exec` y apagado ordenado de 30 s | Docker detecta instancias sin base de datos; SIGTERM drena peticiones en curso | `Dockerfile` |
| Healthcheck deshabilitado en el worker | El worker no se marca como *unhealthy* por heredar el healthcheck HTTP de la imagen | `deploy/compose/backend.yml` |
| `TENANT_MIGRATION_VERSION=tenant_schema_v22` en `.env.example` | El registro de migraciones refleja la versión aplicada | `.env.example` |
| Procedimiento de actualización (`--remove-orphans`, copia de adjuntos) | Evita puertos ocupados por contenedores con el nombre anterior y pérdida de adjuntos | `CHANGELOG.md`, `deploy/README.md` |

## Rendimiento

- **Event loop (OPS-P2-01):** los webhooks de Meta, Shopify, Mercado Pago y Twilio y la subida de adjuntos ejecutaban SQLAlchemy síncrono dentro de `async def`, bloqueando todas las demás peticiones del proceso mientras duraba la transacción. Ahora se ejecutan en el threadpool de Starlette. No se midió latencia antes/después: el beneficio es estructural y la prueba de carga queda pendiente junto con OPS-P2-08.
- **Sin cambios de consultas:** la revisión de listados no encontró colecciones globales sin paginar; los listados sin `limit` están acotados por entidad (OPS-P2-09, Presentar).

## Oportunidades futuras

Ver los elementos `Por hacer` y `Presentar` de [ROADMAP.md](ROADMAP.md): WebSocket de media fuera del event loop, paginación opcional de listados por entidad, `stub` deshabilitado en producción, verificación contra las APIs reales de Mercado Pago y Twilio, validación del origen en el preflight del webchat y traducción de los hallazgos del compilador.
