# KronFlow Agent (`backend/agent`)

Runtime conversacional omnicanal de **KronFlow — Intelligent CRM** (FastAPI). Recibe turnos normalizados de los canales (WhatsApp vía `baileys`, webchat vía `operational`, gateways con JWT), arma la respuesta con el contexto empresarial del tenant y devuelve un contrato estándar: respuesta, fuentes, confianza, acciones propuestas y si requiere una persona. También sirve la página **Contexto empresarial** del CRM: documentos, plantillas, asistente de configuración, reglas y simulador. Consulta [AGENTS.md](../../AGENTS.md) para el protocolo del monorepo; la auditoría vigente está en [`AUDIT.md`](AUDIT.md).

> Antes se llamaba `backend/agent-core`. En Compose el servicio es `agent` (alias `kronflow-agent`) y la URL interna `http://agent:8002`. Hasta el 2027-01-31 también resuelven `agent-core`, `kronflow-agent-core` y `flowkron-agent-core`. Se conservan, por ser contrato: el prefijo de los códigos de error (`AGENT_CORE_<status>_…`), los nombres de variables `AGENT_CORE_*` de Compose y del frontend, y los valores heredados `flowkron-auth-service` / `flowkron` / `flowkron:jwt_revoked:` que se **aceptan pero nunca se emiten** (AGENTS.md §2.3).

## Responsabilidades y límites

- No provisiona tenants, no crea schemas y no elige dónde escribir. En el modo por defecto (`PERSISTENCE_MODE=operational`) no guarda nada: documentos, chunks, reglas, trazas, propuestas, memoria y uso de IA viven en `operational` y se leen o escriben por `/internal/tenants/{id}/context/*` con `X-Internal-Token`.
- El tenant sale siempre del JWT validado (o del token del canal); un `tenant_id` distinto en el cuerpo responde `403`. Antes de cada operación se exige que el espacio de trabajo esté activo en Operational.
- Las acciones son **propuestas** que Operational gobierna con revisión humana (HITL); la simulación nunca crea propuestas, trazas de uso ni efectos.
- El modelo externo (Groq) solo se usa si hay `GROQ_API_KEY` **y** la política del tenant permite transferir datos a IA externa. Antes de enviar se seudonimizan RUT, emails, teléfonos y tarjetas; un mensaje con datos sensibles se deriva a una persona sin llamar al modelo. Sin modelo, la respuesta cita el fragmento de contexto más relevante.
- Las **reglas del negocio** (incluidas las correcciones creadas desde el simulador) se agregan a las instrucciones del modelo: solo activas, del agente o globales, por prioridad, máximo 10 y 2000 caracteres. Sin modelo no hay texto generado que corregir.

## API

Rutas públicas con `Authorization: Bearer <JWT RS256>` emitido por `auth` (nunca refresh tokens; revocación compartida en Redis). Toda respuesta usa el sobre estándar (`success/status/data/meta` o problema `type/title/status/detail/error_code/errors/meta`) y lleva `X-Request-ID` y `X-Correlation-ID`: se reflejan si son seguros (`[A-Za-z0-9._:-]{1,128}` y no solo 7 a 15 dígitos), si no se generan, y se propagan a Operational. Los registros usan el [formato JSON común](../operational/README.md#registros-latido-y-métricas), y `GET /internal/metrics` (con `X-Internal-Token`) devuelve respuestas y latencia por ruta; `METRICS_ENABLED=false` lo desactiva. Inventario completo, permisos y consumidores en [AUDIT.md](AUDIT.md#4-endpoints).

| Grupo | Rutas | Consumidor |
| --- | --- | --- |
| Salud | `GET /health`, `/healthz`, `/ready` (Operational alcanzable; sin URLs internas) | Docker, smoke |
| Turnos | `POST /api/v1/agent/messages` (en vivo), `POST /api/v1/agent/simulate` | gateways con JWT; simulador del CRM |
| Turnos internos | `POST /api/v1/agent/internal/whatsapp/{tenant}` (`X-Baileys-Token`), `POST /api/v1/agent/internal/tenants/{tenant}/messages` (`X-Internal-Token`) | `baileys`; webchat de `operational` |
| Contexto | `GET /api/v1/context/status`, `GET /documents`, `POST /documents/upload-file` (multipart), `POST /documents/upload` (JSON), `GET`/`PATCH`/`DELETE /documents/{id}` | CRM |
| Plantillas | `GET /api/v1/context/templates`, `/templates/{id}`, `/templates/{id}/download` (Word/PDF; requiere sesión) | CRM |
| Asistente | `POST /api/v1/setup-chat/sessions`, `/sessions/{id}/messages`, `/sessions/{id}/generate-context` (guarda un borrador) | CRM |
| Reglas | `GET`/`POST /api/v1/agent/rules`, `PATCH`/`DELETE /api/v1/agent/rules/{id}` | CRM (simulador) |
| Trazas | `GET /api/v1/agent/traces/{id}`, `GET /api/v1/agent/conversations/{id}/traces` (`audit.read`) | sin consumidor en el repo |
| Solo modo local | `GET /api/v1/agent/conversations/{id}`, `/messages`; `/api/v1/context/forms*` → `501` en modo operacional | pruebas aisladas |

Límites: cuerpo JSON ≤ 1 MiB; subida ≤ `MAX_UPLOAD_BYTES` (5 MiB) + 64 KiB de multipart, comprobado antes de parsear (también con *chunked*); mensaje ≤ 16 000 caracteres; regla ≤ 2000; título de documento ≤ 220; estados escribibles `draft`/`active`/`deprecated`. Formatos de contexto: `.pdf` (texto), `.docx`, `.csv`, `.txt`, `.md`.

Errores de Operational: `400/403/404/409/413/422/429` se reenvían con su `detail` de texto; cualquier otro (incluido un `401` por token interno incorrecto o un `5xx`) se informa como `502` sin detalles, y una caída como `503`. Un error no controlado responde `500` con el sobre estándar y se registra con `request_id`.

## Ejecución local

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8002 --reload
```

En el monorepo se levanta con `docker compose up --build --wait` desde la raíz ([deploy/README.md](../../deploy/README.md)). La imagen corre como usuario sin privilegios (UID 10001) y `uvicorn` es el PID 1: con `SIGTERM` termina las peticiones en curso (hasta 30 s).

## Configuración

| Variable | Por defecto | Uso |
| --- | --- | --- |
| `PERSISTENCE_MODE` | `operational` | `local` solo para pruebas aisladas con SQLite/PostgreSQL propio |
| `ALLOW_LOCAL_DB_BOOTSTRAP` | `false` | Crea las tablas del blueprint local (solo pruebas) |
| `OPERATIONAL_SERVICE_URL` | `http://operational:8001` | API interna de Operational (cliente con *pool* de conexiones, timeout 15 s, conexión 3 s) |
| `INTERNAL_TOKEN` | — | [Credencial](../../deploy/README.md#credenciales-entre-servicios) que Agent envía a Operational, donde se llama `AGENT_CALLER_TOKEN`. En Compose, esta y las siguientes son archivos en `KRONFLOW_SETTINGS_DIR` |
| `OPERATIONAL_CALLER_TOKEN` | — | Credencial que recibe de Operational para los turnos del webchat |
| `BAILEYS_INTERNAL_TOKEN` | — | Credencial que recibe de Baileys en `X-Baileys-Token` |
| `OPERATOR_TOKEN` | — | Credencial del operador para `/internal/metrics` |
| `JWT_PUBLIC_KEY` / `JWT_PUBLIC_KEY_PATH` | — | Clave pública RS256 de `auth` |
| `JWT_AUDIENCE` / `JWT_ISSUER` | `kronflow` / `kronflow-auth` | Más `JWT_LEGACY_*` aceptados durante la transición |
| `EXTERNAL_IDENTITY_*` | desactivado, activo en Compose | Acepta tokens de KronIAM con audiencia y organización propias, solo con la cabecera `X-KronFlow-Identity` que añade el BFF. Operational resuelve el contexto en `OPERATIONAL_SERVICE_URL`, con `INTERNAL_TOKEN`. [Laboratorio](../../deploy/README.md#laboratorio-de-apis-de-la-tarea-22) |
| `REDIS_URL` | — | Marcas de revocación de `auth` (la misma base donde las escribe). En Compose, con un [usuario de solo lectura](../../deploy/README.md#usuarios-de-redis) |
| `CORS_ALLOWED_ORIGINS` | `localhost:4200,8080` | Lista JSON o separada por comas |
| `MAX_UPLOAD_BYTES`, `ALLOWED_UPLOAD_EXTENSIONS`, `LOW_CONFIDENCE_THRESHOLD` | 5 MiB, ver arriba, `0.35` | Contexto y umbral de derivación |
| `CHAT_PROVIDER`, `GROQ_API_KEY`, `GROQ_MODEL` | `auto`, —, `openai/gpt-oss-20b` | Proveedor de chat |
| `CHAT_INPUT_MAX_CHARS`, `CHAT_COMPLETION_*` | 12 000, 2000 tokens, 0.3, 60 s | Presupuesto y parámetros del modelo |
| `ALLOW_INSECURE_TENANT_HEADER` | `false` | Solo `ENVIRONMENT=local`: acepta `X-Tenant-Id` sin JWT |
| `CONTEXT_TEMPLATE_ROOT` | — | Carpeta alternativa de plantillas Markdown |

## Observabilidad

Logs de texto con redacción de emails, RUT válidos, teléfonos (9–15 dígitos) y bearer tokens en todos los handlers (raíz y uvicorn). `httpx`/`httpcore` quedan en `WARNING` porque sus URLs llevan identificadores de conversación (en WhatsApp, el teléfono). Eventos útiles: `operational_request outcome=…`, `chat_completion outcome=…`, `external_ai_egress outcome=blocked_by_policy`, `agent_rules_load`, `unhandled_error`.

## Pruebas

```powershell
python -m ruff check --select E9,F63,F7,F82 .
python -m pytest -q
```

Las pruebas activan `PERSISTENCE_MODE=local` o simulan Operational; ninguna llama a Groq ni a servicios reales. `app/tests/test_agent_hardening.py` cubre los hallazgos de la auditoría (`AGT-*`).
