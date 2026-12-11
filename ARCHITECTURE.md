# KronFlow architecture

> **KronFlow — Intelligent CRM** (*Smart conversations. Seamless automation.* · Open Source · By **BLANDSKRON**).

See the [Agents-First protocol](AGENTS.md) and [release readiness](RELEASE_READINESS.md) for current Community v2.0 (`tenant_schema_v22`) boundaries, invariants and verification.

## Service topology & monorepo boundaries

| Boundary | Directory & docs | Responsibilities |
| --- | --- | --- |
| Browser (CRM) | [frontend/app](frontend/app/README.md) | Angular 21 Zoneless SPA (`core/`, `layouts/`, `shared/`, `domains/<x>/{domain,application,data-access,features,ui}`): auth and tenant context, HITL inbox, contacts, opportunities pipeline, AI proposals review, campaigns, consolidated KPIs, privacy workflows, agent setup |
| Browser (Landing) | [frontend/landing](frontend/landing/README.md) | Angular 21 Zoneless SPA: public portal that describes verified capabilities with real screenshots, and a CSRF-protected contact form |
| Design System | [frontend/design-system](frontend/design-system/DESIGN_SYSTEM.md) | `--kf-*` tokens (light/dark), base styles and shared Angular pieces, copied into both SPAs by `npm run ds:sync`; no runtime coupling between apps |
| IAM | [backend/auth](backend/auth/README.md) | Django/DRF: identity, tenant membership, plan state, RBAC data, RS256 JWT issuance, account email |
| Operational | [backend/operational](backend/operational/README.md) | FastAPI + PostgreSQL 18: tenant provisioning (`tenant_schema_v22`, repeatable `v3–v22`), durable action outbox + worker, consent ledger (ISO/IEC TS 27560), HITL control, opportunities, AI proposals, multi-agent platform, DAG workflows, Tool Hub + bidirectional MCP, webchat, Meta/Shopify/Mercado Pago/Twilio + outbound connectors, contact points/forms/credentials, domain events, campaigns/channels, KPIs, ARCOP-B privacy/retention/tombstones, subprocessor governance, hash-chained audit logs, security incidents (3h/72h SLAs), webhooks, private attachments and scheduling |
| Agent | [backend/agent](backend/agent/README.md) | FastAPI: channel-agnostic conversational runtime, business context extraction/RAG, simulation and optional Groq LLM calls |
| Email | [backend/mail](backend/mail/README.md) | FastAPI + Redis: Bearer authentication, scoped sender keys, idempotency using Redis and delivery through Resend |
| WhatsApp lab | [backend/baileys](backend/baileys/README.md) | Node/TypeScript: optional private QR pairing per tenant, consent-gated text ingestion with durable turn handoff, and idempotent human replies for the outbox worker |
| Deployment | [deploy](deploy/README.md) | Modular Docker Compose stacks (`infrastructure`, `bootstrap`, `backend`, `frontend`, `email`, `whatsapp`), credential init and smoke verification |

```mermaid
flowchart LR
  Landing[frontend/landing] --> IAM[backend/auth :8000]
  CRM[frontend/app] --> IAM
  CRM --> Operational[backend/operational :8001]
  CRM --> Agent[backend/agent :8002]
  IAM -->|Provisioning| Operational
  IAM -->|Transactional email| Gateway[backend/mail]
  Gateway --> Resend
  Gateway --> Redis
  Agent -->|Context persistence| Operational
  Operational -->|Webchat turns| Agent
  Adapter[backend/baileys / WhatsApp] -->|Normalized events| Operational
  Adapter -->|WhatsApp turns| Agent
  IAM --> PostgreSQL
  Operational --> PostgreSQL
```

## Integration contracts & service boundaries

Services never share internal ORM models, SQL queries or domain repositories; every cross-service boundary communicates over explicit HTTP contracts exposed under `/api/v1/` (and runtime `/openapi.json`):

1. **Tenant resolution without trusting `schema_name`:** Public and dashboard contracts never accept a physical database `schema_name`. `operational` resolves `schema_name` internally from the authenticated tenant context.
2. **Three strict authentication boundaries:**
   - **Dashboard Angular (`frontend/app`) → `auth` / `operational` / `agent`:** `Authorization: Bearer <JWT RS256>` issued by IAM with `tenant_id`, `roles`, `permissions` and `subscription` claims. Refresh tokens are rejected for API resource access.
   - **Channel adapters (`baileys` / external WhatsApp) → `operational` ingest:** Rotatable `X-Tenant-Code` + `X-Ingest-Key` (never end-user JWTs).
   - **Service-to-service internal routes (`/internal/*`):** Shared `X-Internal-Token` (`auth` → `operational` runtime provisioning; `agent` → `operational` context persistence); never exposed to public clients.
3. **Standard response & error semantics:** Responses follow standard JSON envelopes (`success`, `data`, optional `meta`/`links` and stable pagination), `snake_case` backend payloads, ISO 8601 UTC timestamps and domain-prefixed error codes (`AUTH_*`, `OPERATIONAL_*`, `AI_*`, `TENANT_*`, `WHATSAPP_*`, `PLATFORM_*`).
4. **AI metadata & versioned events:** Conversational AI responses expose model confidence, retrieval `sources`, prepared typed `actions` and `requires_human` handoff state for HITL approval (`at-most-once` execution). Domain events and webhook envelopes carry `event_id`, `event_type`, `event_version`, `occurred_at`, `producer`, `tenant_id` and `correlation_id`.
5. **Backward-compatible cryptographic defaults:** Existing JWT issuer (`JWT_ISSUER=kronflow-auth`), audience (`JWT_AUDIENCE=kronflow`), encryption salt (`SIGNING_KEY_ENCRYPTION_SALT=kronflow-auth`), `/run/kronflow` container secret mounts and browser storage keys remain preserved to protect existing deployments and session continuity. Values from before the *Flowkron* → *KronFlow* rename (issuer `flowkron-auth-service`, audience `flowkron`, the `flowkron:jwt_revoked:` Redis prefix, `X-Flowkron-*` headers and `flowkron.*` storage keys) are accepted during a bounded transition window but never emitted; `backend/auth/apps/shared/legacy.py` records the removal plan.

IAM issues signing keys at bootstrap and shares the public key with validation services over a read-only mount. PostgreSQL hosts IAM and Operational schemas in one cluster, while Redis handles local cache and mail idempotency. Only local development use is documented for the included Compose configuration.

See [AGENTS.md](AGENTS.md) for invariants/skills and [deploy/README.md](deploy/README.md) for local and smoke deployment notes.
