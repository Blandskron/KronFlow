# AGENTS.md — Protocolo Agents-First, Human-Friendly (KronFlow)

Fuente única de contexto, reglas operativas y validación para agentes de IA y desarrolladores humanos en **KronFlow — Intelligent CRM** (*by Blandskron*, Apache-2.0, `tenant_schema_v22`).

> **Regla de oro:** El código ejecutable, los esquemas OpenAPI/SQLAlchemy/Django y `.github/workflows/validate.yml` prevalecen siempre sobre cualquier resumen textual. No asumas capacidades no verificadas en el código.

---

## 1. Mapa del monorepo y documentación canónica

Cada microservicio backend, cada frontend y el stack de despliegue mantienen **un único `README.md` canónico**. La documentación transversal vive únicamente en la raíz.

| Dominio | Ruta | Stack | Puerto | Documentación |
| --- | --- | --- | --- | --- |
| Raíz / Arquitectura | `/` | Monorepo | — | [README.md](README.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [RELEASE_READINESS.md](RELEASE_READINESS.md) |
| IAM & Tenants | `backend/auth` | Django 5 / DRF / PG / Redis | `8000` (interno) | [backend/auth/README.md](backend/auth/README.md) |
| CRM & Operaciones | `backend/operational` | FastAPI / PG 18 (`tenant_schema_v22`) + Worker | `8001` (interno) | [backend/operational/README.md](backend/operational/README.md) |
| Runtime IA & RAG | `backend/agent` | FastAPI / RAG / Groq opcional | `8002` (interno) | [backend/agent/README.md](backend/agent/README.md) |
| Correo transaccional | `backend/mail` | FastAPI / Redis / Resend HTTPS | `8000` (interno) | [backend/mail/README.md](backend/mail/README.md) |
| WhatsApp Lab | `backend/baileys` | Node 24 / TypeScript / Baileys | `3001` (interno) | [backend/baileys/README.md](backend/baileys/README.md) |
| Sesión de KronIAM | `backend/bff` | FastAPI / Redis; sin base de datos | `8003` (interno) | [backend/bff/README.md](backend/bff/README.md) |
| KronIAM (en transición) | `deploy/compose/kroniam.yml` | Imagen externa `blandskron/kroniam`, con PostgreSQL propio y detrás del gateway. Sus personas y empresas las guarda `operational`; Auth conserva las suyas hasta retirarse | `8000` (interno) | [deploy/README.md](deploy/README.md#kroniam) |
| Gateway | `deploy/gateway` | NGINX sin privilegios, TLS y lista cerrada de rutas. Única entrada: el resto no publica puertos | `8443` | [deploy/README.md](deploy/README.md#gateway) |
| CRM Web App | `frontend/app` | Angular 21.2 Zoneless (`OnPush`) | `80` (interno; `4200` dev) | [frontend/app/README.md](frontend/app/README.md) |
| Landing Pública | `frontend/landing` | Angular 21.2 Zoneless (`OnPush`) | `80` (interno; `4200` dev) | [frontend/landing/README.md](frontend/landing/README.md) |
| Design System | `frontend/design-system` | Tokens CSS `--kf-*` + piezas Angular compartidas (copiadas con `npm run ds:sync`) | — | [DESIGN_SYSTEM.md](frontend/design-system/DESIGN_SYSTEM.md) · [Auditoría frontend](frontend/audit/FINAL_REPORT.md) |
| Despliegue local | `deploy/` | Docker Compose modular + smoke E2E | — | [deploy/README.md](deploy/README.md) |

---

## 2. Invariantes críticas (no romper)

1. **Aislamiento multi-tenant (`schema_translate_map`):**
   - Nunca aceptar `schema_name` desde requests públicos o del frontend; `operational` resuelve el schema desde el JWT validado y `TenantRuntime` activo.
   - Nunca interpolar identificadores SQL sin `sanitize_schema_name` y quoting seguro.
   - Toda mutación sobre modelos tenant debe mantener migraciones repetibles `v3–v22` (o incrementar `TENANT_MIGRATION_VERSION` con prueba en `test_tenant_upgrade_matrix.py`).
2. **Tres fronteras estrictas de autenticación:**
   - **Browser → APIs:** `Authorization: Bearer <JWT RS256>` (nunca aceptar refresh tokens como access tokens).
   - **Ingesta de canales → Operational:** `X-Tenant-Code` + `X-Ingest-Key` (o firma HMAC-SHA256 verificada por ruta de webhook).
   - **Servicio a servicio (`/internal/*`):** `X-Internal-Token` con [una credencial por pareja de servicios](deploy/README.md#credenciales-entre-servicios); jamás expuesto a clientes públicos ni invocado desde Angular.
3. **Compatibilidad criptográfica y de sesión:**
   - Preservar defaults `JWT_ISSUER=kronflow-auth`, `JWT_AUDIENCE=kronflow`, `SIGNING_KEY_ENCRYPTION_SALT=kronflow-auth`, montajes `/run/kronflow` y claves `localStorage` (`kronflow.access_token`, `kronflow.refresh_token`, `kronflow.tenant_id`, `theme`).
   - Ventana de transición del renombrado *Flowkron* → *KronFlow*: los valores heredados (`flowkron-auth-service`, `flowkron`, prefijo Redis `flowkron:jwt_revoked:`, cabeceras `X-Flowkron-*`, claves `flowkron.*`) se **aceptan pero nunca se emiten** (`JWT_LEGACY_ISSUERS`, `JWT_LEGACY_AUDIENCES`, `SIGNING_KEY_ENCRYPTION_LEGACY_SALTS`). Su retiro está planificado en `backend/auth/apps/shared/legacy.py`.
4. **Efectos durables y gobernanza HITL:**
   - Envíos salientes, campañas, webhooks y notificaciones pasan por `action_outbox_jobs` y el worker durable (`worker.py` + `outbox_dispatcher.py`).
   - Propuestas IA se ejecutan `at-most-once`; la toma humana (`CAS`) y las bajas (`consent_ledger` / `contact_suppressions`) bloquean salidas automáticas.
5. **Frontend Angular 21 Zoneless:**
   - Mantener componentes standalone, `ChangeDetectionStrategy.OnPush`, lazy loading, tipado estricto y paso obligatorio por `HttpClient` + `auth.interceptor.ts`.
   - Los guards de Angular son UX, nunca seguridad: la autorización real siempre reside en backend.
6. **KronFlow Design System como fuente única de interfaz:**
   - Los tokens y estilos base viven solo en `frontend/design-system/`; las copias en `src/styles/kronflow-ds/` de cada app se regeneran con `npm run ds:sync` y nunca se editan a mano (`npm run lint` falla si divergen).
   - La interfaz usa tokens `--kf-*` (sin colores sueltos), mantiene la paleta neutra claro/oscuro, WCAG 2.2 AA en ambos temas y el logo oficial sin modificar; el tema respeta la clave `localStorage['theme']` y, sin ella, la preferencia del sistema.
   - Cada pantalla de datos expone estados de carga, vacío, error, sin permiso y sin conexión (`kronflow-state-view`); la landing solo describe capacidades verificadas en el código, sin cifras, testimonios ni precios inventados.
7. **Cero secretos en Git:**
   - Nunca leer, imprimir ni versionar `.env`, claves privadas PEM, tokens reales o sesiones de WhatsApp.
   - Los valores sintéticos en tests no deben parecer secretos reales de alta entropía; toda la historia pasa por `gitleaks` en CI.

---

## 3. Catálogo de Skills (`.agents/skills/`)

Carga la skill correspondiente antes de editar cada dominio:

| Skill | Ruta | Cuándo usarla |
| --- | --- | --- |
| `ui-ux-pro-max` | [.agents/skills/ui-ux-pro-max/SKILL.md](.agents/skills/ui-ux-pro-max/SKILL.md) | Diseño visual, accesibilidad WCAG 2.2 AA, layout y componentes UI (siempre sobre el KronFlow Design System existente) |
| `backend-multitenant` | [.agents/skills/backend-multitenant/SKILL.md](.agents/skills/backend-multitenant/SKILL.md) | Cambios en `operational`, `auth`, `agent`, `mail`, `bff`, schemas y migraciones |
| `angular-frontend` | [.agents/skills/angular-frontend/SKILL.md](.agents/skills/angular-frontend/SKILL.md) | Cambios en `frontend/app` o `frontend/landing`, rutas, servicios HTTP, Vitest y ESLint |
| `compose-deploy-and-ci` | [.agents/skills/compose-deploy-and-ci/SKILL.md](.agents/skills/compose-deploy-and-ci/SKILL.md) | Cambios en `deploy/`, `compose*.yaml`, smoke tests, CI (`validate.yml`) y `gitleaks` |
| `docs-and-agents-protocol` | [.agents/skills/docs-and-agents-protocol/SKILL.md](.agents/skills/docs-and-agents-protocol/SKILL.md) | Actualizar `README.md`, `ARCHITECTURE.md`, `AGENTS.md` o skills manteniendo estructura minimalista |
| `blandskron-git-flow` | [.agents/skills/blandskron-git-flow/SKILL.md](.agents/skills/blandskron-git-flow/SKILL.md) | Gobernanza Git (`BLK-ENG-001` Perfil A): ramas, Conventional Commits, PRs, releases SemVer, hotfix/rollback e higiene |

---

## 4. Autorización del agente

- **Permitido directamente:** leer código y docs, editar código/pruebas/docs dentro del alcance pedido, ejecutar linters, tests unitarios/integración en bases descartables, builds y `docker compose ... config --quiet`.
- **Requiere aprobación explícita:** cambios destructivos en bases compartidas/productivas, `docker compose down -v`, rotación/borrado de claves reales, despliegues a producción o cambios incompatibles de contrato público.
- **Prohibido:** leer o exponer `.env`, claves privadas (`jwt_private.pem`), credenciales reales, o deshabilitar checks de seguridad/CI para evadir fallos.

---

## 5. Validación proporcional (paridad con CI)

Ejecuta solo las comprobaciones aplicables al alcance modificado y reporta explícitamente qué corrió y qué no:

| Área modificada | Comando de verificación |
| --- | --- |
| `backend/auth` | `ruff check --select E9,F63,F7,F82 .` · `python manage.py check` · `python manage.py test` |
| `backend/operational` | `ruff check --select E9,F63,F7,F82 .` · `python -m unittest discover -s tests -v` · `python -c "from app.main import app; assert app.openapi()['paths']"` |
| `backend/agent` | `ruff check --select E9,F63,F7,F82 .` · `python -m pytest -q` |
| `backend/mail` | `ruff check --select E9,F63,F7,F82 .` · `python -m pytest -q` |
| `backend/bff` | `ruff check --select E9,F63,F7,F82 .` · `python -m unittest discover -s tests` |
| `backend/baileys` | `npm test` |
| `frontend/app` / `frontend/landing` / `frontend/design-system` | `npm run lint` (incluye la comprobación de sincronización del Design System) · `npm test` · `npm run build` |
| `deploy/` o `compose*.yaml` | `docker compose --env-file .env.example config --quiet` · `docker compose -f compose.demo.yaml --env-file .env.example config --quiet` |
| Secretos / historia Git | `docker run --rm -v "${PWD}:/repo" zricethezav/gitleaks:v8.30.1 git --redact=100 --no-banner --log-opts='--all' /repo` |

---

## 6. Política de documentación y Definición de Terminado

- **Sin proliferación documental:** no crear carpetas `docs/*.md` por servicio ni duplicar `AGENTS.md` en subdirectorios. Todo documento de servicio vive en su `README.md`; los flujos repetibles viven en `.agents/skills/`.
- **Terminado significa:** diff acotado al alcance, invariantes multi-tenant y de seguridad intactas, cero enlaces rotos, cero secretos expuestos, validaciones relevantes ejecutadas y reportadas con honestidad.
