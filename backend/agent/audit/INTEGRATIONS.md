# INTEGRATIONS — `backend/agent`

```mermaid
flowchart LR
  CRM[frontend/app<br/>Contexto empresarial] -->|JWT RS256<br/>/api/v1/context, /agent, /setup-chat| AGENT[agent<br/>FastAPI :8002]
  BLY[baileys<br/>WhatsApp] -->|X-Baileys-Token<br/>/agent/internal/whatsapp/{id}| AGENT
  OPW[operational<br/>webchat público] -->|X-Internal-Token<br/>/agent/internal/tenants/{id}/messages| AGENT
  SMOKE[deploy/bootstrap/smoke.py] -->|JWT| AGENT
  AGENT -->|X-Internal-Token + X-Request-ID<br/>/internal/tenants/{id}/context/*| OP[operational :8001]
  AGENT -->|revocación jti/sesión/usuario/tenant| REDIS[(Redis de auth)]
  AGENT -.->|opcional, seudonimizado| GROQ[Groq API]
  AUTH[auth] -->|clave pública RS256<br/>volumen de solo lectura| AGENT
  OP --> PG[(PostgreSQL<br/>tenant_schema_v22)]
```

| Integración | Dirección | Contrato | Estado tras la auditoría |
| --- | --- | --- | --- |
| CRM → agent | entrante | JWT; `AGENT_CORE_API_PUBLIC_URL`; errores por `status`/`error_code` | Mensajes de error por estado (`agentErrorMessage`); flujo verificado en navegador |
| baileys → agent | entrante | `X-Baileys-Token`, cuerpo `AgentMessageRequest`, `X-Request-ID` | Sin cambios de contrato; URL por defecto `http://agent:8002` |
| operational (webchat) → agent | entrante | **Nuevo:** `X-Internal-Token`, `POST /api/v1/agent/internal/tenants/{auth_tenant_id}/messages`, timeout 8 s | Antes fallaba siempre (JWT requerido); ahora responde el agente, con log del motivo del respaldo |
| agent → operational | saliente | `/internal/tenants/{id}/context/*` (estado, chunks, reglas, memoria, trazas, propuestas, uso), `/readyz` | Cliente con *pool*, timeouts 15 s / conexión 3 s, `X-Request-ID`, errores mapeados |
| agent → Redis | saliente | marcas `kronflow:jwt_revoked:*` (+ heredadas `flowkron:jwt_revoked:*`) | Sin cambios |
| agent → Groq | saliente opcional | solo con clave y política del tenant; PII seudonimizada | Sin cambios; reglas del negocio añadidas a las instrucciones |
| auth → agent | archivo | clave pública en `/run/kronflow` | Sin cambios |

## Compatibilidad

- Alias de red `agent-core`, `kronflow-agent-core`, `flowkron-agent-core` (verificados: los cinco nombres devuelven `200` desde el contenedor de `operational`).
- Variables `AGENT_CORE_URL`, `AGENT_CORE_PORT`, `AGENT_CORE_API_PUBLIC_URL` sin renombrar.
- Códigos `AGENT_CORE_*` sin renombrar.
- La ruta `POST /api/v1/agent/messages` se mantiene para gateways con JWT.
