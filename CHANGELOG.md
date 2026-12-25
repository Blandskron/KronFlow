# Changelog

All notable changes to KronFlow. Versions follow [SemVer 2.0.0](https://semver.org/) and are published as annotated tags on `main`.

## Unreleased

- **Breaking: KronIAM is the only way in, and `backend/auth` no longer runs.** Accounts, passwords, second factors and social sign-in belong to KronIAM 1.1.0, now pinned. Operational and Agent refuse every token of `backend/auth`, also those of before the *Flowkron* rename. **Its accounts, companies and teams are not moved**: an installation with real people must stay on 2.0. The old data is kept, unused ([upgrade and way back](deploy/README.md#actualizar-desde-una-versión-con-auth)). The code of `backend/auth` is still in the repository.
- **Breaking: routes that Auth served.** `/api/v1/auth`, `/tenants`, `/rbac`, `/audit`, `/sessions` and `/security` are gone, and the gateway answers `404` in `/auth`, `/operational` and `/agent`. Their replacements are in the [table](ARCHITECTURE.md#fase-6-servicios-y-aplicaciones-angular). Three things have none: adding someone without an invitation, provisioning by hand and creating custom roles.
- **Administration of the installation in the CRM** (`/platform`), instead of Django Admin and its superuser: companies and plans, suspension, destruction after 30 days, messages of the public form and a record of changes. It needs a second factor. The operator can name or recover an administrator with a command ([guide](backend/operational/README.md#administración-de-la-instalación)).
- **Your data in the CRM:** each person downloads or erases what KronFlow keeps about them, also after leaving every company. Company logo, picture, WhatsApp and the ingest key work again with a KronIAM account.
- **No tokens in the browser.** The CRM only keeps an `HttpOnly` cookie, and its content policy only lets it call its own address.
- **New logo and Blandskron endorsement.** The CRM, the landing page, the project page and the social image use the single-color KronFlow logo, which follows the light or dark theme, and sign as "KronFlow by Blandskron". The files `kronflow-horizontal-*`, `kronflow-stacked-*` and `kronflow-icon*` keep their names.
- **Breaking for local installations: one HTTPS entry.** The CRM is now at `https://crm.kronflow.localhost:8443` and the landing page at `https://kronflow.localhost:8443`. Ports 8000, 8001, 8002, 8080, 8081, 15432 and 6379 are no longer published. A private `.env` with `TRUSTED_PROXY_COUNT=0` needs a change first. `deploy/compose/diagnostics.yml` opens the ports that remain on 127.0.0.1.
- **Security: separate networks.** Each service joins only the networks it needs. Mail, Agent and Baileys cannot reach PostgreSQL, Baileys cannot reach Redis, and the web apps have no way out to the Internet ([table](deploy/README.md#redes)).
- **Bounces and complaints suppress the contact.** A permanent bounce or a complaint reported by Resend excludes that address from later sends of the same workspace. Register the webhook to use it ([guide](backend/mail/README.md#rebotes-y-quejas)).
- **The KronIAM browser session is its own service** (`backend/bff`), without access to the database.
- **Fix:** the landing page loads its stylesheet again: its own content policy blocked it, so it looked almost unstyled. Campaign emails can now carry their unsubscribe link in Compose, which did not set `PUBLIC_API_BASE_URL`. The CRM shows the real public address of a webchat instead of a script that does not exist.
- **KronIAM starts with the stack** in its production profile, in both the standard and the demo Compose: `https://id.kronflow.localhost:8443`, with its own PostgreSQL, secrets in files, daily maintenance and the clients of KronFlow registered on every start ([guide](deploy/README.md#kroniam)). `KRONIAM_IMAGE` changes its version and `KRONIAM_ISSUER` uses a remote one. If you ran a development version with KronIAM on port 8090, a new instance is created and the old volume is kept.
- **Breaking: machine credentials of Auth are retired.** `client-credentials`, `introspect`, `service-accounts` and `api-keys` no longer exist. No service accepted them. Integrations use the scoped credentials of Operational.
- **Sign in with KronIAM.** A person creates a company, invites people and gives them roles, all kept by Operational. The first one to enter with the verified email of `KRONIAM_OWNER_EMAIL` administers the installation. The browser session service limits sign-ins per address, accepts one organization of KronIAM and gives people without a company a session that reaches no data. When KronIAM is down, the APIs answer `503` and channels keep working.
- **Private addresses must be named.** The browser session service and the external identity profile call another service over HTTP only when its name is listed (`BFF_PRIVATE_HOSTS`, `EXTERNAL_IDENTITY_PRIVATE_HOSTS`). HTTPS and loopback work as before.
- **Security: one outbound HTTP client in Operational.** Webhooks, connectors and remote MCP servers now share the same rules: HTTPS to public addresses only, connecting to the address that was checked, no redirects, and a limit on total time and response size. Destinations that relied on a redirect or on a private address are refused. `HTTP_PROXY`/`HTTPS_PROXY` are not used for these calls.
- **Fix:** a webhook receiver that answered `200` with a non-JSON body interrupted the tenant's worker cycle. The delivery is now recorded as completed.
- **Security: Operational has its own PostgreSQL role.** It reaches only `operational`, `public` and the tenant schemas, and no longer uses the superuser. The first start hands existing tables over: back up first. A private `.env` that sets `OPERATIONAL_DATABASE_URL` keeps its own credentials ([guide](deploy/README.md#roles-de-postgresql)).
- **Security: Redis needs a password, and each service has its own user.** A service cannot read or delete another one's keys. Data and sessions survive the upgrade, and the old `REDIS_URL` of `.env.example` is ignored. Tools that connect to the published port need the `operator` user ([guide](deploy/README.md#usuarios-de-redis)).
- **Security: one credential per pair of services.** They replace the shared `X-Internal-Token` and the Baileys token. Each one opens only its own routes, and logs name the caller. Compose generates them and can rotate them without downtime ([guide](deploy/README.md#credenciales-entre-servicios)). Two changes need action: metrics now use the `operator_token` of each service, and deployments without Compose must set the new variables.
- **One id per operation.** `X-Correlation-ID` now follows a message through Baileys, Operational, Agent, the worker and Mail, and is stored with outbox jobs. It is never sent to third parties. An id made only of 7 to 15 digits is replaced, because it may be a phone number.
- **JSON logs with the same fields in every backend service.** They replace the plain-text logs and the access logs, which wrote full URLs. Update any log parser that read the old format; in Baileys, `tenant` is now `tenant_id`, `msg` is `message` and `level` is a name.
- **Limits that work behind a proxy and with several replicas.** Operational can read the client address from the gateway (`TRUSTED_PROXY_COUNT`, `1` in Compose), and the ingest quota per origin is shared through Redis. New: each integration credential (leads, MCP, voice) is limited to 600 requests per minute, `CREDENTIAL_RATE_LIMIT_PER_MINUTE`, and then answers `429` with `Retry-After`.
- **Worker heartbeat and internal metrics.** Compose marks a hung worker as `unhealthy` in under a minute. `GET /internal/metrics` (Operational, Agent) and `GET /internal/baileys/metrics` need the internal credential; `METRICS_ENABLED=false` turns them off.

## v2.0.0 — 2026-12-11

Second stable Community release (`tenant_schema_v22`, no new tenant migrations). It audits every backend service, renames the services to their final names and replaces the frontend look with the KronFlow Design System.

### Upgrade from v1.0.0 (operator actions)

APIs, browser sessions and stored data stay compatible: tokens, headers, storage keys and host names from before the renames are accepted until **2027-01-31**, but never emitted. The version is major because upgrading an existing stack needs these steps:

1. Rename `FLOWKRON_*` variables in private `.env` files to `KRONFLOW_*` (the old names are no longer read).
2. Copy private attachments from the old `operational-service` container (`/app/.kronflow_attachments`) into the new `kronflow-operational-attachments` volume.
3. Run `docker compose up --build --wait --remove-orphans`, so that the old containers (`auth-service`, `operational-service`, `agent-core`, `mail-service`, `baileys-services`) stop holding ports and network aliases.
4. Review the stricter startup checks of `mail` (sender keys, `RESEND_WEBHOOK_SECRET`, `REDIS_URL` in production) and `POST /api/v1/auth/password/reset/`, which now requires `email`.

### Frontend: KronFlow Design System and redesign

- **Design System v1** (`frontend/design-system/`, synced into both apps with `npm run ds:sync` and checked by `npm run lint`):
  - Three-level `--kf-*` tokens for light and dark themes, on a neutral palette (about 85 % neutral, 10 % brand, 5 % semantic) with a black or white primary action.
  - Inter and JetBrains Mono; `Sora`, glassmorphism and the teal-first look are retired. The logo is unchanged.
  - Atomic Design catalog and guides: [DESIGN_SYSTEM.md](frontend/design-system/DESIGN_SYSTEM.md).
- **Landing:**
  - Rewritten around verified capabilities only, with real screenshots on synthetic data.
  - SEO metadata and `prefers-reduced-motion` support.
  - Lighthouse 100/100/100/100 on desktop and 93/100/100/100 on mobile.
- **CRM app:**
  - New shell with a grouped sidebar and a mobile drawer below 960 px, plus an offline banner and a home page.
  - Every screen has loading, empty, error, forbidden and offline states (`kronflow-state-view`); empty states are no longer shown after a failed load.
  - `es-CL` locale for dates and numbers.
  - New `layouts/` and `application/` layers (`WorkspaceOverviewStore`).
- **Accessibility:** WCAG 2.2 AA, with 0 axe violations in 52 scans (26 screens × 2 themes). Input borders now reach 3:1 contrast, and the overflow at 320 px is fixed.
- **Frontend quality evidence:** [frontend/audit/FINAL_REPORT.md](frontend/audit/FINAL_REPORT.md).
- **Earlier frontend fixes:**
  - The inbox initializes its state from deep links.
  - Production styles survive the strict CSP.
  - `cross-spawn` bumped to 7.1.2 (GHSA-ghv9-86vm-4v8m).
  - Dated, reviewed CI exception for dev-only `tar` advisories, expiring 2027-01-31.

### Backend audits and service renames

- **Mail gateway `mail` audit & rename (compatible for clients, one operator action):**
  - Service renamed `backend/mail-service` → `backend/mail`; Compose service `mail`, network alias `kronflow-mail`, default `MAIL_GATEWAY_URL=http://mail:8000`, OpenAPI title "KronFlow Mail". The host names `mail-service`, `kronflow-mail-service` and `flowkron-mail-service` keep resolving until 2027-01-31; Redis keys keep their `email-gateway:*` prefix so idempotency and webhook deduplication survive the upgrade. **Operator action:** upgrade with `docker compose up --build --wait --remove-orphans`, otherwise the old `mail-service` container keeps answering on the shared legacy aliases.
  - **Retries work again:** a failed send left its `idempotency_key` locked (24 h in Redis, forever in memory), so every outbox retry got `409` and the email never left. The lock is now short (60 s) and released on failure; Resend deduplicates the same key. Reusing a key with different content is `422 IDEMPOTENCY_KEY_REUSED`; replays return `duplicate: true` (new, additive field).
  - **Tenant reply-to:** the `reply_to` Operational sends (the tenant's address) was dropped, or rejected with a permanent `422` when the sender had one. The sender's `reply_to` is now a default the request can replace, unless the sender sets `"lock_reply_to": true` (`422 REPLY_TO_FORBIDDEN`).
  - **Bounded latency and clear errors:** a send never blocks more than `RESEND_TOTAL_TIMEOUT_SECONDS` (8 s; per attempt `RESEND_TIMEOUT_SECONDS`, now 5 s). Measured worst case with Resend hanging: 60.8 → 8.0 s, below the auth (10 s) and worker (15 s) timeouts. Resend rejections are `422 PROVIDER_REQUEST_REJECTED` (no endless retries), bad gateway credentials `503 PROVIDER_AUTH_FAILED`, outages `502`, Redis outages `503 STORE_UNAVAILABLE` (and `/ready` turns `503`).
  - **Security:** the rate limit is keyed by client and sender instead of a spoofable `X-Forwarded-For` IP (the image no longer trusts proxy headers); non-ASCII bearer tokens are a `401` instead of a `500`; request/correlation ids are validated; validation errors no longer echo recipients or bodies; bodies are capped at `MAX_BODY_BYTES` (1 MiB, `413`); the webhook validates `svix-id`, answers `400` to malformed JSON without marking it seen and `503` when its secret is missing.
  - **Stricter startup:** the service refuses to start when a client allows an unknown `sender_key`, two clients share an `api_key`, `RESEND_WEBHOOK_SECRET` is not `whsec_<base64>`, or `APP_ENV=production` lacks `REDIS_URL`. New Compose variable `MAIL_APP_ENV`.
  - **Operations:** audit logs per send without personal data; `auth` forwards its `X-Request-ID`/`X-Correlation-ID`; `uvicorn` runs as PID 1 with graceful shutdown; test dependencies moved to `requirements-dev.txt`.
  - Full evidence in [`backend/mail/AUDIT.md`](backend/mail/AUDIT.md).

- **Agent runtime `agent` audit & rename (compatible for clients, one operator action):**
  - Service renamed `backend/agent-core` → `backend/agent` (package `kronflow-agent`); Compose service `agent`, network alias `kronflow-agent`, internal URL `http://agent:8002`, health `service="kronflow-agent"`. The host names `agent-core`, `kronflow-agent-core` and `flowkron-agent-core` keep resolving until 2027-01-31. Kept as contracts: the `AGENT_CORE_<status>_…` error codes, the `AGENT_CORE_*` variable names and the legacy JWT issuer/audience/revocation prefix (accepted, never emitted). **Operator action:** upgrade with `docker compose up --build --wait --remove-orphans` so the old `agent-core` container stops and frees port 8002.
  - **Webchat answers with the agent again:** Operational called an agent route that required a browser JWT, so every webchat message got the fixed fallback text. It now uses the new internal route `POST /api/v1/agent/internal/tenants/{id}/messages` (`X-Internal-Token`) and logs why it falls back.
  - **Correct agent behaviour:** the CRM simulator no longer creates AI proposals or usage records; business rules (including corrections saved from the simulator) are now sent to the model, bounded to 10 rules / 2000 characters.
  - **Errors and contracts:** conversation and form routes answer `501` in delegated mode instead of `500`; any unhandled error returns the standard envelope with the request id; Operational errors are mapped (`4xx` forwarded with a short detail, other statuses `502`, outage `503`) instead of leaking upstream bodies; `/ready` no longer exposes the internal Operational URL; template endpoints require a session; inputs are bounded (message 16 000 chars, JSON body 1 MiB, rules, titles, priorities, document status); `.xlsx` was removed from the accepted uploads because it was never extracted.
  - **Performance:** one pooled HTTP client to Operational instead of a new client per call. Simulated turn latency in Compose (150 interleaved calls): p50 213.9 → 126.2 ms, p95 320.0 → 195.3 ms.
  - **Privacy and operations:** the PII log filter now runs on every handler (it was attached to the root logger and missed module loggers) and also redacts phone numbers; `httpx` request lines, which carried WhatsApp phone numbers in URLs, are no longer logged at INFO; request/correlation ids are validated and forwarded; the image runs as an unprivileged user with `uvicorn` as PID 1, graceful shutdown and a `/ready` healthcheck.
  - **CRM:** clear Spanish error states for the context page, upload panel and simulator (no more internal port hints or 0 % confidence bubbles); per-panel simulator conversation ids; feedback and double-submit protection when saving a correction; the chat scrolls to the newest turn; `.csv` uploads allowed in the UI; one publish request batch instead of sequential reloads.
  - Full evidence in [`backend/agent/AUDIT.md`](backend/agent/AUDIT.md).

- **WhatsApp connector `baileys` audit & rename (compatible for clients and data):**
  - Service renamed `backend/baileys-services` → `backend/baileys` (npm package `kronflow-baileys`); Compose service `baileys`, network alias `kronflow-baileys`, default `BAILEYS_SERVICE_URL=http://baileys:3001`, health `service="kronflow-baileys"`. The host names `baileys-services`, `kronflow-baileys-services` and `flowkron-baileys-services` keep resolving until 2027-01-31; the `baileys-lab-sessions` volume keeps its name, so linked accounts survive the upgrade. Run `docker compose up --build --wait --remove-orphans` so the old `baileys-services` container stops.
  - **Pairing works again:** WhatsApp closed every new handshake with `405` because Baileys `7.0.0-rc14` advertises an outdated WhatsApp Web revision, so the CRM never showed a QR. The connector now resolves the current revision from `web.whatsapp.com` (cached 6 h, falls back to the last known or bundled one).
  - **No duplicate human replies:** `POST /internal/baileys/tenants/{id}/messages` now honours the `idempotency_key` the outbox worker already sent. A retry with the same key joins the original attempt; after an uncertain outcome it returns `502 sent:null` again instead of resending; reusing a key for different content is `409 idempotency_key_reused`.
  - **Graceful shutdown:** the image runs `node` as PID 1 and handles `SIGTERM`/`SIGINT` by closing sockets without unlinking and waiting for pending credential writes (Compose `stop_grace_period: 20s`). Before, `npm` received the signal and a write could be cut, forcing a relink.
  - **Isolation and validation:** the single-session lab connector writes to `sessions/legacy/` instead of the root shared with `tenant-*` directories (an existing root session is reused); recipients must be 7–15 digit E.164 numbers; read-only calls no longer allocate per-tenant state; routing ignores query strings and answers `405` with `Allow`; every response carries a validated `X-Request-ID`, and calls to Operational send one.
  - **Diagnosable failures:** structured logs with `tenant`, `request_id`, error class and downstream status (never phones, texts, QR or tokens); a `runtime-ready` failure other than 403/404 is now `startup_failed` instead of "workspace unavailable".
  - **IAM and CRM:** `auth` maps the connector's `409 workspace_inactive` to `409 WHATSAPP_WORKSPACE_NOT_READY` instead of a generic `503`; the WhatsApp page shows specific messages for disabled WhatsApp, inactive or not-ready workspaces, stops polling when only an administrator can fix it, and keeps its buttons after a failed action.
  - Full evidence in [`backend/baileys/AUDIT.md`](backend/baileys/AUDIT.md).

- **`operational` audit & rename (compatible for clients, one operator action):**
  - Service renamed `backend/operational-service` → `backend/operational`; Compose service `operational`, network alias `kronflow-operational`, default `OPERATIONAL_SERVICE_URL=http://operational:8001`, response `meta.service="operational"`. The pre-rename host names `operational-service`, `kronflow-operational-service` and `flowkron-operational-service` keep resolving until 2027-01-31; legacy `X-Flowkron-*` headers stay accepted and outbound webhooks keep sending the `X-Flowkron-*` aliases next to `X-KronFlow-*` in the same window.
  - **Data durability and privacy:** private attachments now live on the named volume `kronflow-operational-attachments` (`ATTACHMENT_STORAGE_DIR=/var/lib/kronflow/attachments`), shared by the API and the worker. Before, they were written inside the API container (lost on every recreate) and the worker's retention/erasure sweeps could not delete them. **Operator action:** before upgrading an existing stack, copy any files from `/app/.kronflow_attachments` in the running `operational-service` container (for example with `docker compose cp`) into the new volume, then upgrade with `docker compose up --build --wait --remove-orphans`: the containers of the renamed services (`operational-service`, `auth-service`) otherwise keep running and holding ports 8001/8000.
  - **Security and robustness:** the image runs as an unprivileged user with a `/readyz` healthcheck and graceful shutdown; unauthenticated routes reject bodies over 1 MiB (`413`); malformed JSON at the Shopify, Mercado Pago and Twilio webhooks is a `400` instead of a `500`; public form submissions are rate limited (`PUBLIC_FORM_RATE_LIMIT_PER_MINUTE`, default 10 per form and IP); the media-stream `?api_key=` credential is redacted from server logs; request/correlation IDs are validated; unhandled errors return the standard envelope with the request ID and no internal text; signed webhooks and attachment uploads no longer block the event loop.
  - **Contract fixes:** structured error details (workflow publish validation) return readable `detail` plus `errors[]` instead of a Python repr, and the Studio shows each finding; `HTTPException` headers such as `Retry-After` are preserved; the embeddable public webchat gets its own credential-less CORS so customer sites can call it, while the dashboard API keeps `CORS_ALLOWED_ORIGINS`.
  - **JWT revocation now reaches every service:** in Compose, `operational` read revocation markers from Redis DB 2 while `auth` writes them to DB 0, and `agent-core` had neither `REDIS_URL` nor the `redis` package, so logout, password changes and workspace suspension did not invalidate existing access tokens there. New `JWT_REVOCATION_REDIS_URL` (falls back to `REDIS_URL`); Compose points `operational`, its worker and `agent-core` at the auth Redis; `redis` added to `agent-core`.
  - Full evidence in [`backend/operational/AUDIT.md`](backend/operational/AUDIT.md).

- **IAM `auth` audit & KronFlow rename (breaking for operators, compatible for clients):**
  - Service renamed `backend/auth-service` → `backend/auth` (Compose service `auth`, network aliases `kronflow-auth`, `kronflow-agent-core`) and every `flowkron`/`Flowkron`/`FLOWKRON` identifier renamed to `kronflow`/`KronFlow`/`KRONFLOW`. New defaults: `JWT_ISSUER=kronflow-auth`, `JWT_AUDIENCE=kronflow`, `SIGNING_KEY_ENCRYPTION_SALT=kronflow-auth`, Redis prefix `kronflow:jwt_revoked:`, headers `X-KronFlow-*`, platform tenant `kronflow-platform`.
  - **Transition window:** tokens, signed links, encrypted signing keys, revocation markers, headers (`X-Flowkron-Key`, `X-Flowkron-Tenant`), refresh cookie and browser storage keys created before the rename keep working; legacy values are accepted, never emitted (`JWT_LEGACY_ISSUERS`, `JWT_LEGACY_AUDIENCES`, `SIGNING_KEY_ENCRYPTION_LEGACY_SALTS`). Existing Compose volumes keep their `flowkron_*` database identity automatically.
  - **Operator action required:** rename `FLOWKRON_*` variables in private `.env` files to `KRONFLOW_*` (the old names are no longer read). Host names such as `flowkron-operational-service` keep resolving through legacy network aliases during the transition window, but should be updated to the `kronflow-*` aliases. `MAIL_SENDER_KEY` now defaults to `kronflow`; the standalone `backend/auth/docker-compose.yml` defaults to database `kronflow_auth`.
  - **Contract changes:** `POST /api/v1/auth/password/reset/` now requires `email` (codes are bound to the account, expire, are superseded by newer codes and burn after `PASSWORD_RESET_MAX_ATTEMPTS`); `POST /api/v1/tenants/{id}/subscription/activate/` is restricted to platform administrators with MFA and validates `plan`.
  - **Security fixes:** client IP no longer trusts spoofable `X-Forwarded-For` (`TRUSTED_PROXY_COUNT`), the IAM API rejects revoked access tokens and tokens of ended sessions, password reset/initial password/email-confirmed password and role or permission changes revoke issued tokens, TOTP codes cannot be replayed, MFA cannot be re-enrolled over an active factor, recovery codes work at login, revoked members no longer list their former tenants, upstream errors are no longer echoed to clients, image uploads reject decompression bombs and non-image formats, request/correlation IDs are validated, and the PII log filter is now active. `/readyz/` checks PostgreSQL and drives the Docker healthcheck; the auth image no longer ships a compiler toolchain.
  - Full evidence in [`backend/auth/AUDIT.md`](backend/auth/AUDIT.md).

## v1.0.0 — 2026-11-27

First stable Community release (`tenant_schema_v22`).

- **Privacy & Security Compliance Program (`tenant_schema_v22`, repeatable upgrade `v3–v22`, `PRV-001`–`PRV-028`):**
  - Declarative PII inventory (`compliance/data_inventory.yaml`) with automated CI parity checks across `operational-service` and `auth-service`, plus tenant privacy profile (`privacy_jurisdiction`, `dpo_contact_email`, `privacy_policy_url`).
  - Zero-residue `/erase` across all derived CRM/AI/voice/attachment tables with email + WhatsApp suppressions, Privacy-by-Default AI/MCP egress controls (`allow_external_ai_transfer=false`, `memory_auto_capture=false`), and pre-egress PII scrubber + sensitive-data detection (health, minors, Luhn PAN) with automatic HITL handoff.
  - Strict Nginx CSP/HSTS headers, Redis JWT fast revocation across all backends, `MultiFernet` envelope encryption + HMAC-SHA256 blind index for Chilean RUT, optional `HttpOnly` refresh cookie, and distributed Redis webhook deduplication in `mail-service`.
  - ISO/IEC TS 27560:2023 consent receipts, layered ISO/IEC 29184:2020 privacy notice in Landing, EU AI Act Art. 50 AI disclosure, full ARCOP-B DSAR workflows (multichannel create, portable export, `/rectify`, `/restrict`, IAM self-service DSAR), and lead scoring explainability + human review.
  - Automated multi-table retention policies (`legal_hold`, worker sweeps), IAM retention/purge (`PENDING_PURGE`), PII log scrubbing filters, irreversible erasure tombstones + post-restore reconciliation (`scripts/reapply_erasure_tombstones.py` & `FK-15` drill), subprocessor approval governance, SHA-256 hash-chained `log_limpiezas` with `/verify-chain`, tenant-scoped `security_incidents` with 3h CSIRT (Ley 21.663) / 72h GDPR Art. 33 SLAs + `SECURITY.md` runbook, `compliance/DPIA_TEMPLATE_ISO29134.md`, dedicated `privacy-compliance` CI job, retirement of the temporary `picomatch` exception, and automated CycloneDX SBOM artifacts.
- **Platform Phases 1–8 (`tenant_schema_v17`–`v21`, repeatable upgrade `v3–v21`):**
  - Durable Outbox worker (`worker.py` + `outbox_dispatcher.py`), scheduled campaign auto-promotion, opaque self-service unsubscribe tokens, and end-to-end delivery dispatch.
  - Multi-agent platform with immutable revisions, scoped RAG/rules/traces, persistent setup-chat, bounded specialist handoff with HITL fallback, and `/app/agents` + `/app/conversations` UI.
  - Declarative DAG workflow engine (`/app/workflows`, compiler, dry-run simulation, waiting timers, and transactional wait cancellation on reply/opt-out/erasure).
  - Tool Hub + bidirectional MCP JSON-RPC 2.0 (`POST /api/v1/mcp` + SSRF/allowlist remote MCP client `/api/v1/mcp-clients`), signed embeddable webchat, SHA-256 private attachments, and `/app/tools` UI.
  - Omnichannel Meta webhooks (HMAC-SHA256), outbound connectors (WhatsApp Cloud, Google Calendar OAuth, HubSpot), Shopify & Mercado Pago commerce reconciliation/refunds with per-currency KPIs, Twilio voice sessions + Media Streams WebSocket (`barge-in`/HITL/privacy), authorized contact merge (`/app/contacts/:id`), campaign audience preview (`/app/campaigns`), and IAM TOTP MFA enrollment UI (`/app/settings`).
- **Monorepo reorganization & documentation consolidation:**
  - Reorganized services under `backend/` (`agent-core`, `auth-service`, `baileys-services`, `mail-service`, `operational-service`), frontends under `frontend/` (`app`, `landing`), and Compose deployment under `deploy/`, removing the legacy `flowkron-` directory and service name prefixes.
  - Absorbed API contract boundaries and conventions into [`ARCHITECTURE.md`](ARCHITECTURE.md), retired `flowkron-api-contracts/`, removed completed planning roadmaps and stale audit snapshots, added the 10-screenshot platform gallery to [`README.md`](README.md), and verified cross-repository documentation links.
- **Rebranding & Design System KronFlow — Intelligent CRM (`By BLANDSKRON`):**
  - Renombrado integral de producto e interfaz de *Flowkron* a **KronFlow — Intelligent CRM** (`Smart conversations. Seamless automation.`), incorporando la skill auditada `ui-ux-pro-max` y un kit SVG original en `assets/brand/`.
  - Evolución del Design System unificado (`tokens.css`, `reset.css`, `primitives.css`) con paleta Teal/Esmeralda/Cyan, tipografía `Sora` + `Inter` + `JetBrains Mono`, retícula arquitectónica y Floating Glassmorphism (dark mode por defecto).
  - Selectores Angular migrados de `flowkron-*` a `kronflow-*`, corrección de íconos en sidebar, dock móvil deslizable y rediseño integral de Landing y `index.html`.
- **Community v1.0 & POST-v1 backend (`tenant_schema_v9`–`v16`, repeatable upgrade `v3–v16`):**
  - Durable action outbox (`FK-03`) with transactional enqueue, payload-hash conflict detection, `SKIP LOCKED` claims, `unknown` lease recovery and effect verification.
  - Persistent channel/purpose consent ledger and transactional worker send authorization serialized with concurrent suppressions (`FK-04`).
  - Human-in-the-loop conversation control (`FK-06`, `FK-19`) with compare-and-swap claims, single active operator, idempotent outbox replies (`202`), resolution, return-to-AI and tenant/conversation AI policy enforcement.
  - Commercial pipeline (`FK-29`) with editable stages, optimistic versioning, atomic stage/close events and multi-tenant isolation.
  - Typed AI action proposals and versioned human review (`FK-17`, `FK-18`) with expiration and at-most-once execution.
  - Multichannel contact points, repeatable collision-quarantining backfill, public capture forms (`FK-28`), scoped `leads:create` credentials (`FK-12`), and versioned domain events with forward replay and monotonic checkpoints (`FK-10`).
  - Campaigns and templates (`FK-30`), delegated channel connections (`FK-24`) and conversation-linked email (`FK-23`) with HTML sanitization, deduplicated approval snapshots, stub dispatch worker, durable unsubscribes and receipts.
  - Consolidated event-calibrated KPIs (`FK-09`), scoped conversation memory (`FK-20`), confirmed contact enrichment (`FK-21`), external notification deliveries (`FK-25`), tenant AI usage/cost ledger (`FK-26`), and privacy export/erasure/retention sweeps (`FK-27`).
  - Reliable HTTPS webhooks with SSRF guard and HMAC-SHA256 signing (`FK-11`), private resource-scoped attachments with retention (`FK-13`), and double-book-safe conversational scheduling (`FK-22`).

- Operational response metadata now uses the resolved IAM tenant ID for successful requests and errors, including private WhatsApp ingestion. Unverified tenant headers never populate identity metadata (FK-09).

- FK-02 persists WhatsApp turn stages, prepared replies and human handoffs in Operational. The connector resumes recoverable stages and retries acknowledgement persistence without retransmitting. Uncertain sends are observable and require evidence-based reconciliation. Existing installations must migrate to `tenant_schema_v4` before enabling the new connector.

- Added the cross-project evolution analysis and 27 prioritized Flowkron tasks, including supervised agent actions, effective AI controls, conversation memory, confirmed lead updates, scheduling, business email, delegated integrations, notifications, agent evaluation and the data privacy lifecycle. Reference implementations are excluded from the repository.

- FK-01 persists external/provider message identity, direction, channel, type, reported status and recording time in the active inbox table. Operational contracts advance to `v0.4.0`. Existing installations must apply the additive `tenant_schema_v3` migration before serving the new message model. Historical IDs are not reconstructed, and concurrent retries no longer create duplicate messages.

- IAM binds role and API key writes to the authorized workspace and protects system roles and the last active owner. A workspace must be explicitly suspended or activated; changing `status` through a normal update now returns 400.
- Operational and Agent Core accept IAM access tokens only. CRM reads require `users.read`, lead edits require `crm.manage`, agent configuration and context require `agents.create`, and sensitive audit routes require `audit.read`.
- Suspending or deleting a workspace blocks its Operational runtime and disconnects a configured WhatsApp session. A suspended workspace must be activated before provisioning, and its WhatsApp device must be paired again.
- WhatsApp inbox admission and document extraction have resource limits. Saving consent preserves the contact name.
- Agent Core supports Groq chat completions with a configurable model.
- The Baileys service starts with the local stack, ready for private QR pairing and consent-gated text ingestion.
- A fresh checkout starts without a private env file. Compose generates persistent credentials and provisions the first local workspace.

## Initial release

- Flowkron by BLANDSKRON includes a CRM, public landing, dark and light themes, and reusable brand assets.
- The local stack includes IAM, Operational, Agent Core, the frontends, PostgreSQL, Redis and the Blandskron transactional mail gateway.
- WhatsApp ingestion accepts normalized events from an external adapter. Configure the adapter for inbound events, outbound delivery, consent and handoff.
- The repository includes OpenAPI and JSON Schema contracts, CI, and contribution and security documentation.

### Migrate a prior deployment

1. Back up PostgreSQL, Redis, IAM media and both signing key files. Test restoring into a disposable instance before switching. Preserve the existing database URLs and IAM secrets. If using the legacy `FLOWKRON_JWT_MOUNT` for the private directory, leave `FLOWKRON_JWT_PUBLIC_MOUNT` on its separate default volume or set it to a different directory containing only the public PEM. Never mount the private directory in a verifier. Relative mount paths are resolved from `deploy/compose`. For standalone Agent Core provide `INTERNAL_TOKEN` explicitly and use `deploy/data/jwt-public` for the public PEM.
2. Preserve the existing Django and signing-key encryption secrets. If reusing encrypted signing keys, set `SIGNING_KEY_ENCRYPTION_SALT` to the salt used by the prior installation before starting IAM. Use the new default salt for a fresh installation.
3. The default token issuer and audience are now `flowkron-auth-service` and `flowkron`. Operators can supply custom values consistently across the backends with `JWT_ISSUER` and `JWT_AUDIENCE`. Sign in again after the cutover because the CRM uses Flowkron-specific browser storage keys.
4. If automated superuser setup remains enabled, set `IAM_PLATFORM_TENANT_SLUG` to the existing administrative tenant slug to reuse its membership and roles.
5. Configure and verify mail with a sandbox sender before switching production delivery. Update consumers that match problem-type URIs or JSON Schema IDs by value.
