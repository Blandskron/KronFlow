# TEST_REPORT — `backend/agent`

Fecha: 2026-12-11, Windows 11, Python 3.12, Node 24, Docker Desktop. Todas las cifras salen de ejecuciones reales en esta sesión.

## 1. Pruebas automatizadas

| Suite | Antes | Después | Comando |
| --- | --- | --- | --- |
| `backend/agent` | 66 passed | **91 passed** (25 nuevas en `test_agent_hardening.py`) | `python -m pytest -q` |
| `backend/agent` lint | limpio | limpio | `ruff check --select E9,F63,F7,F82 .` |
| `backend/agent` OpenAPI | — | 26 rutas públicas, internas ocultas | `app.openapi()` |
| `backend/operational` (afectadas) | — | `test_webchat_agent_reply` 3 OK (nueva), `test_tools_webchat_attachments` 4 OK, `test_agents_and_delegated_ai` 2 OK; ruff limpio | `python -m unittest …` con PostgreSQL 18 local |
| `backend/baileys` | 42/42 | 42/42; `tsc --noEmit` OK | `npm test` |
| `frontend/app` | — | 15 archivos / 49 pruebas OK (specs nuevas `agent-errors.spec.ts`, `agent-simulator-panel.component.spec.ts`); lint limpio; build OK | `npm test`, `npm run lint`, `npm run build` |
| gitleaks v8.30.1 | — | sin fugas: `dir backend/agent` (árbol de trabajo) y `git --all` (55 commits; el diff aún sin commit no entra en este modo) | `docker run … zricethezav/gitleaks:v8.30.1` |
| Compose | — | estándar y demo válidos | `docker compose [-f compose.demo.yaml] --env-file .env.example config --quiet` |

Las 24 primeras pruebas de `test_agent_hardening.py` se ejecutaron contra una copia del código original (`dfae83d`): fallaron las 24, lo que confirma que reproducen los defectos. La 25.ª (logging, P2-08) se escribió tras reproducir el fallo de forma manual.

## 2. Stack Compose (`kronflow-smoke`, `compose.demo.yaml`)

- `up --build --wait --remove-orphans`: todos los contenedores sanos, incluido `kronflow-smoke-agent-1`.
- `python deploy/bootstrap/smoke.py kronflow-smoke`: OK (landing, login, admin, datos del tenant, simulación del agente, contacto, rechazo de refresh, suspensión/reactivación). Repetido tras el último cambio.

## 3. E2E propio contra el contenedor

| Caso | Resultado |
| --- | --- |
| `/ready` | `200 {status: ready, persistence: delegated}` |
| `/health` | `service: kronflow-agent` |
| Plantillas sin / con sesión | `401` / `200` |
| Ruta de conversación en modo delegado | `501 AGENT_CORE_501_CONTEXT_PERSISTENCE_IS_DELEGATED_TO_KRONFLOW_OPERATIONAL` |
| `X-Request-ID` seguro / inseguro | reflejado / reemplazado |
| Turno de más de 16 000 caracteres | `422` |
| Ruta interna sin token | `401` |
| Webchat vía Operational | respuestas reales del agente (saludo y horario desde el contexto) |
| Alias `agent`, `kronflow-agent`, `agent-core`, `kronflow-agent-core`, `flowkron-agent-core` | `200` desde el contenedor de `operational` |
| `docker logs agent` | 0 líneas de `httpx`, 0 emails o teléfonos |
| Contenedor | UID 10001; PID 1 = uvicorn; `docker compose stop agent` 2.7 s, salida 0, cierre limpio |

## 4. Navegador (CRM, `http://localhost:8081/app/business-context`)

- Simulador: respuesta con contexto (horario) y saludo; `POST /agent/simulate` 200.
- Corrección: diálogo con título "Corrección para: "Hola"" (la pregunta, no la respuesta); `POST /agent/rules` 201; mensaje "Regla guardada…" con `role=status`.
- Agente detenido: burbuja `role=alert` "No se pudo conectar con el servicio de IA…", sin confianza ni puerto.
- Desplazamiento automático: tras dos turnos `scrollTop` = máximo; `aria-live="polite"`.
- Móvil 375 × 812: sin desbordamiento horizontal (`scrollWidth` 375), paneles apilados.

## 5. Rendimiento (antes → después)

**Cliente HTTP a Operational** (`bench/pool_bench.py`, 500 llamadas a un servidor local, Windows): cliente por llamada p50 1210.7 / p95 1952.5 / p99 2504.4 ms → cliente compartido p50 3.0 / p95 6.1 / p99 11.4 ms. La cifra "antes" está inflada por la carga del contexto TLS en Windows; indica la tendencia, no la latencia de producción.

**Turno simulado extremo a extremo** (`POST /api/v1/agent/simulate`, imagen anterior `kronflow-smoke-agent-core:latest` en un contenedor temporal en la misma red y con el mismo entorno; 6 rondas intercaladas × 25 = 150 llamadas cada una):

| Métrica | Antes | Después |
| --- | --- | --- |
| p50 | 213.9 ms | 126.2 ms |
| p95 | 320.0 ms | 195.3 ms |
| p99 | 432.9 ms | 260.4 ms |
| media | 225.6 ms | 132.1 ms |

Sin LLM (modo extractivo). Una medición inicial de 2.17 s era un artefacto de `localhost` → IPv6 en Windows y se descartó (se usó `127.0.0.1`).

## 6. No ejecutado

- Ruta con Groq real (sin clave). Cubierta solo por pruebas unitarias.
- Smoke del modo estándar (`compose.yaml`).
- Suite completa de `backend/operational` (solo las suites afectadas).
