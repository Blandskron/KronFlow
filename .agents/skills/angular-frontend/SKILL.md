---
name: angular-frontend
description: Guidelines and verification workflows for KronFlow Angular 21.2 Zoneless SPAs (frontend/app CRM and frontend/landing), including standalone OnPush patterns, API envelopes, session/CSRF handling, WCAG 2.2 AA accessibility, and Vitest/ESLint/build checks.
---

# Angular Frontend Skill — KronFlow

Use this skill whenever editing `frontend/app` (CRM) or `frontend/landing` (public portal). Pair with `.agents/skills/ui-ux-pro-max/SKILL.md` for visual design, layout, and design-system decisions.

## 1. Architecture & Code Conventions

- **Angular 21.2 Zoneless:** Every component must be `standalone: true` and use `ChangeDetectionStrategy.OnPush` with Angular Signals (`signal`, `computed`, `effect`) for reactive state. Never re-introduce Zone.js.
- **Folder boundaries (`frontend/app`):**
  - `src/app/core/`: interceptors, guards (UX only), config, cross-cutting services (`ThemeService`, `ToastService`, `NetworkStatusService`) and utils (`http-error.ts`, `download.ts`).
  - `src/app/layouts/`: page frames (`app-shell`, `auth-layout`), alias `@layouts/*`.
  - `src/app/domains/<domain>/`: `domain/` (pure TS models), `application/` (component-provided signal stores, e.g. `WorkspaceOverviewStore`), `data-access/` (typed HTTP services), `features/` (routed pages), `ui/` (presentational components).
  - `src/app/shared/ui/`: domain-free organisms (`kronflow-page-header`, `kronflow-state-view`, `kronflow-empty-state`, `kronflow-alert`, `kronflow-tabs`, `kronflow-dialog`…).
  - Dependency rules: `frontend/audit/FRONTEND_ARCHITECTURE.md`.
- **Design System (single source of truth):** `frontend/design-system/` holds the `--kf-*` tokens, the base layer, atom/molecule CSS and the shared theme service and toggle. The apps hold **generated copies** (`src/styles/kronflow-ds/`, `public/theme-init.js`, `core/services/theme.service*.ts`, `shared/ui/theme-toggle.component.ts`).
  - Never edit the copies: edit the source, run `npm run ds:sync` in **both** apps and commit everything together. `npm run lint` fails on drift.
  - Visual direction: neutral palette with a teal accent, `Inter` + `JetBrains Mono`. The theme follows the OS until the user toggles it (`localStorage['theme']`).
  - Reference: `frontend/design-system/DESIGN_SYSTEM.md`.
- **View states:** every data view handles `loading | empty | error | forbidden | offline | ready` with `kronflow-state-view` + `classifyHttpError()`. Never render an empty state after a failed load and never show raw response bodies.
- **Locale:** `LOCALE_ID = 'es-CL'`; format dates and numbers with `DatePipe`/`DecimalPipe`.
- Use `kronflow-*` selectors and respect CSS component budgets (`8 kB` warning / `12 kB` error).

## 2. API & Security Rules

- **HTTP transport:** All API calls go through `HttpClient` and `auth.interceptor.ts` (adds `X-Correlation-ID`, `X-Tenant-ID` and the CSRF header). In the CRM every address is under `/bff/`, in the same origin: the CSP blocks calls to any other.
- **Envelopes:** The APIs return `ApiResponse<T>` / `ApiError`; unwrap `data` inside `data-access` services, never leak raw envelopes into templates.
- **Session:** an `HttpOnly` cookie of the BFF. Never store tokens or the tenant in the browser; `localStorage` only keeps `theme`. Never inject untrusted HTML (`innerHTML` bypasses).
- **No internal routes:** Frontends never call `/internal/*` and never pass `schema_name`.
- **Landing CSRF:** `frontend/landing` submits contact messages to `/product/api/v1/contact/messages/`, which nginx sends to Operational, with its CSRF cookie and `X-CSRFToken`.

## 3. Verification Checklist

Run in `frontend/app` and/or `frontend/landing` (Node 24):

```sh
npm run lint      # ESLint + design-system sync check
npm test
npm run build
```

All three must exit with `0` errors and `0` warnings.

The visual smoke tests live in `tests/visual/*.visual.spec.ts` (Docker Compose profile `visual`). `frontend/app/tests/visual/synthetic-api.mjs` mocks the API with fictitious data for screenshots, axe and visual regression, with the scenarios `data`, `empty`, `error` and `forbidden`. Keep it aligned with the real API contracts. For production dependency security: `npm audit --omit=dev --audit-level=high`.
