# Contributing

## Git Flow & Branching Protocol (`BLK-ENG-001` v1.0)

This repository follows the **Blandskron Git Flow standard (`BLK-ENG-001` v1.0)** under **Profile A (Individual maintainer)**:

- **Two permanent branches (since v2.0.0):**
  - `main` — released code only; always buildable and releasable, and the only source of release tags. It is protected: Pull Request required, the 12 `Validate` jobs must pass, linear history, no force-push or deletion.
  - `develop` — integration branch where finished work accumulates before the next release.
  - `qa` and `staging` branches are not used.
- **Profile A (current — single maintainer):** Every change originates in a short-lived branch from up-to-date `origin/develop` and integrates into `develop` via Pull Request with self-review of the diff and green CI (`Validate`). A release is promoted with a Pull Request from `develop` to `main`. Zero external approvals are required while maintained solo; never simulate an independent review. When additional maintainers join, promote this repository to **Profile B** (minimum 1 independent human approval + `CODEOWNERS`).
- **Branch naming (lowercase ASCII, `kebab-case`, work identifier):**
  - `feature/<id>-<slug>` — new functional capability
  - `fix/<id>-<slug>` / `hotfix/<id>-<slug>` — ordinary fix or urgent production fix
  - `docs/<id>-<slug>` · `refactor/<id>-<slug>` · `test/<id>-<slug>` · `chore/<id>-<slug>`
  - `ci/<id>-<slug>` · `perf/<id>-<slug>` · `security/<id>-<slug>` · `spike/<id>-<slug>`
  - `release/<major>.<minor>` — on-demand only (Extension R) when parallel maintenance of a published line is required
- **Commits & Merge Strategy:** Follow [Conventional Commits 1.0.0](https://www.conventionalcommits.org/) (`feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `build`, `ci`, `perf`, `style`, `revert`, `security`; `!` or `BREAKING CHANGE` for incompatible changes). Use **Squash merge** for every PR; never push directly to `main`. After a PR lands on `main` (release promotion or hotfix), merge `origin/main` back into `develop` so both branches share the same history.
- **Repository hygiene:** Enable automatic branch deletion on PR merge, keep `git config fetch.prune true`, and delete merged local/remote branches immediately after integration (never run bulk `git branch -D`).
- **Releases & Hotfixes (SemVer 2.0.0):** Tag annotated releases (`git tag -a vX.Y.Z -m "Release vX.Y.Z" <validated-SHA>`) strictly from a green-CI commit on `main`. Never modify a published tag. For an urgent production fix, branch `hotfix/<id>-<slug>` from `main`, merge it via PR into `main`, tag `vX.Y.(Z+1)` and merge `main` back into `develop`. If an older release line needs the fix, cut `release/<major>.<minor>` from the deployed tag instead.

## Development & Verification Workflow

1. Open an issue describing the affected behavior and component. Report vulnerabilities through the [security policy](SECURITY.md).
2. Keep a change focused and include synthetic reproduction steps. Preserve documented API contracts, tenant isolation and persistent storage unless the change includes a migration.
3. Run the applicable checks and include their results in the pull request.

From `frontend/app` and `frontend/landing`, run `npm ci`, `npm run lint`, `npm test` and `npm run build` with Node 24; `npm run lint` also fails when the copied Design System files drift from `frontend/design-system/` (fix with `npm run ds:sync`). `npm start` serves the CRM without a session, because `/bff/` only exists behind the gateway: use the synthetic API of `tests/visual`, or rebuild `app` in Compose. The visual smoke tests use Playwright from their respective `tests/visual` directories. From `backend/baileys`, run `npm ci` and `npm test`.

Use Python 3.12 and separate environments for the Python services under `backend/`: run `python manage.py check` and `python manage.py test` in `backend/auth` with `DJANGO_DEBUG=True` and no shared database; use `python -m pytest` in `backend/agent` with `requirements-dev.txt` and in `backend/mail` with `requirements-dev.txt`, and `python -m unittest discover -s tests` in `backend/bff`. For `backend/operational`, run the unittest suite against PostgreSQL 18 and verify `from app.main import app; assert app.openapi()["paths"]`.

Validate both integrated Compose topologies from the repository root with `docker compose --env-file .env.example config --quiet` and `docker compose -f compose.demo.yaml --env-file .env.example config --quiet`.

Follow the [code of conduct](CODE_OF_CONDUCT.md). KronFlow (formerly Flowkron) is distributed under [Apache License 2.0](LICENSE).
