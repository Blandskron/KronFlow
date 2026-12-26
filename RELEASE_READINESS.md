# Release readiness

KronFlow (formerly Flowkron) Community v3.0 (`tenant_schema_v22`, Apache-2.0) has completed all functional and privacy/security compliance implementation (Cycles 0–9, `PRV-001`–`PRV-028`), the audit of every backend service and the frontend evolution on the [KronFlow Design System](frontend/design-system/DESIGN_SYSTEM.md), and enforces automated CI validation on `main` (builds, PostgreSQL integration suites, repeatable `v3–v22` upgrade matrix, `privacy-compliance` quality gates, CycloneDX SBOMs, security audits, and standard/demo Compose smoke tests).

See [AGENTS.md](AGENTS.md), [ARCHITECTURE.md](ARCHITECTURE.md), [SECURITY.md](SECURITY.md), and [compliance/DPIA_TEMPLATE_ISO29134.md](compliance/DPIA_TEMPLATE_ISO29134.md) for service boundaries, invariants, incident SLAs, DPIA templates, and CI validation commands.

## Validate the release candidate

- Run [Validate](.github/workflows/validate.yml) from a clean checkout. It builds the SPAs, runs service tests, contract checks, and the dedicated `privacy-compliance` job (PII inventory parity, `pii_scrubber`, Nginx CSP/HSTS, crypto/revocation, ARCOP-B, hash-chain integrity, and incident SLAs), audits dependencies and Git history (`gitleaks`, `pip-audit`, `npm audit`), uploads CycloneDX SBOM artifacts, and starts both Compose variants with isolated, synthetic instances.
- Both smokes check networks, database and Redis users, the credential of each pair of services and the gateway. A synthetic owner enters with KronIAM, creates a company with a second factor, uses its CRM and agent, suspends it and gives it back, also with KronIAM switched off. The demo also checks its sample data, and the standard one that there is none.
- Upgrading from v2.0.0 does not move the accounts, companies or teams of Auth. Follow the [steps and the way back](deploy/README.md#actualizar-desde-una-versión-con-auth).
- Upgrading from v1.0.0 requires the operator actions listed in [CHANGELOG.md](CHANGELOG.md#upgrade-from-v100-operator-actions) (`KRONFLOW_*` variables, attachments volume, `--remove-orphans`).
- Verify the exact archive contains only intended versioned files. Never publish `.env`, signing keys, WhatsApp credentials, local logs, backups or databases. Use [the private security form](https://github.com/Blandskron/KronFlow/security/advisories/new) to report problems.
- Both SPA production and development dependency trees are audited by `.github/scripts/check-dev-audit.mjs`. Any high or critical advisory fails CI unless it has a reviewed, dated exception there; the only active one covers dev-only `tar` <8.0.2 advisories (via `@angular/cli` → `pacote`/`node-gyp`, fix blocked upstream) and expires on 2027-01-31. Critical advisories never qualify. CycloneDX SBOM artifacts are generated automatically on every push/PR (`PRV-027`).
- Review the [third-party components](#third-party-components) and verify the generated SBOM artifacts against the exact release archive. A preview tag can ship source only. The Baileys image needs a separate distribution review.

## Encrypted Backup/Restore & Tombstone Reconciliation Drill (`FK-15` / `PRV-028`)

Automated verification runs in `backend/operational/tests/test_operational_restore.py` (`test_restore_reapplies_erasure_tombstones_with_zero_pii_resurrection`) against PostgreSQL 18 in CI. Before promoting a production deployment, operators must execute and archive an isolated restore drill recording commit SHA, dump checksum, measured RPO/RTO, and zero PII resurrection:

1. Create an encrypted PostgreSQL custom dump (`pg_dump --format=custom`) and store its SHA-256 checksum separately from the encryption key.
2. Restore into an isolated target database (`pg_restore --exit-on-error --single-transaction --no-owner --no-privileges`), then give each service its objects with [`postgres-roles`](deploy/README.md#roles-de-postgresql).
3. Reapply the post-backup erasure ledger so previously erased subjects are never resurrected:
   ```sh
   python backend/operational/scripts/reapply_erasure_tombstones.py
   ```
4. Verify audit chain integrity via `GET /api/v1/operational/log-limpiezas/verify-chain` and confirm `reapplied_clients` / zero residual PII.

## External Go/No-Go Gates Before Production (`PRV-029` / `QG-9`)

Technical gates `QG-0` through `QG-8` are enforced in code and CI. The following organizational, legal, and external sandbox gates must be completed and archived by the deployment operator outside the public repository prior to announcing a stable production service:

- [ ] **Legal & Policy Sign-off:** Legal review and publication of deployment-specific Privacy Policy (layered ISO/IEC 29184 notice in `frontend/landing`) and Terms of Service, plus designation of DPO (`dpo_contact_email`) and jurisdiction (`privacy_jurisdiction`) per tenant.
- [ ] **DPIA Approval:** Completed and signed [DPIA Template (`ISO/IEC 29134:2023`)](compliance/DPIA_TEMPLATE_ISO29134.md) covering conversational AI, Voice/Twilio, omnichannel messaging, and international transfers.
- [ ] **Subprocessor Contracts (DPAs / SCCs / TIAs):** Executed Data Processing Agreements, Standard Contractual Clauses, and Transfer Impact Assessments for enabled subprocessors (Groq, Resend, Meta, Twilio, Google, Shopify, Mercado Pago, HubSpot) before enabling them in `/api/v1/operational/subprocessors`.
- [ ] **External Sandbox Homologation (`FK-14`):** Validated delivery and opt-out flows with authorized Resend, Google, Twilio, and Groq accounts, plus a dedicated authorized WhatsApp account testing linking, automatic replies, consent withdrawal, overload, and disconnect (see [backend/baileys/README.md](backend/baileys/README.md)).
- [ ] **Identity Authority Change (KronIAM):** decided by the owner on 2026-12-24. KronIAM 1.1.0 is the only identity provider: the code of `backend/auth` was deleted on 2026-12-26 and the APIs know no other issuer. No person was migrated, because no installation has real users. Before the first real person, the owner must choose the final domain, the only `F1-03` decision still open, record the availability targets and the `F8-01`–`F8-04` evidence, and review again the accepted lack of an external KronIAM security review. Deleting the old data and keys (`F9-05`) needs its own approval. See the [roadmap](ROADMAP.md#2-antes-de-la-primera-persona-real).
- [ ] **Infrastructure Hardening & `FK-15` Drill Minutes:** Configured TLS, exposed origins/hosts, secret rotation, Redis/PostgreSQL grants, ingress rate limits, a protected copy of the KronIAM master key, and signed technical minutes of the isolated `FK-15` backup/restore + tombstone drill.

## Third-party components

The root Apache-2.0 license covers original KronFlow work. Dependencies and base images retain their own terms. This section identifies components to review for a distribution; it is not a complete notice bundle for a container image.

| Component | Evidence | License recorded upstream or in the lockfile |
| --- | --- | --- |
| Baileys | [Connector package manifest](backend/baileys/package.json), [upstream](https://github.com/WhiskeySockets/Baileys) | MIT |
| libsignal, bundled by the connector | [Connector lockfile](backend/baileys/package-lock.json), [upstream](https://github.com/WhiskeySockets/libsignal-node/blob/master/LICENSE) | GPL-3.0 |
| Sharp/libvips packages | [Connector lockfile](backend/baileys/package-lock.json), optional platform packages | Includes LGPL-3.0-or-later; exact files vary by platform |
| Frontend packages | [CRM lockfile](frontend/app/package-lock.json), [landing lockfile](frontend/landing/package-lock.json) | Angular production builds generate bundled license notices |

The connector Dockerfile copies production `node_modules` into the final image. A source release need not include any prebuilt images. Keep the connector image out of the published release until its actual platform dependencies, notices and any corresponding-source obligations have been reviewed. Also review base image packages, Python dependency licenses and rights to any separately distributed brand assets.

CI generates a CycloneDX SBOM of `frontend/app`, `frontend/landing` and `backend/baileys` for every push and pull request (`PRV-027`). For a release candidate, verify them against the images and bundles actually being shipped; lockfile inventories do not include OS packages or prove which optional component was installed. Keep the resulting license files and release material together.
