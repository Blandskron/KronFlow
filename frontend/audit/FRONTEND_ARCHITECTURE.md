# Arquitectura frontend

Dos aplicaciones Angular 21.2 independientes: `frontend/app`, el CRM, y `frontend/landing`, el sitio público. Ambas son standalone, Zoneless (`provideZonelessChangeDetection`, sin Zone.js), `ChangeDetectionStrategy.OnPush` y rutas lazy. Comparten el Design System por copia sincronizada ([DESIGN_SYSTEM.md](../design-system/DESIGN_SYSTEM.md)).

## Capas de `frontend/app/src/app`

```text
core/        singletons transversales: config de API, guards (UX), interceptor JWT,
             ThemeService, ToastService, NetworkStatusService, WorkspaceStateService,
             utilidades (http-error, token-storage)
layouts/     plantillas de página: app-shell (CRM), auth-layout
shared/ui/   organismos sin dominio: page-header, state-view, empty-state, alert, tabs,
             dialog, skeleton, toast-container, theme-toggle…
domains/<x>/
  domain/        tipos e invariantes del dominio (sin Angular)
  application/   stores de signals que orquestan casos de uso
  data-access/   servicios HttpClient tipados (único punto de I/O)
  features/      páginas enrutadas (smart components)
  ui/            componentes presentacionales del dominio
```

Dominios: `agents`, `analytics`, `auth`, `campaigns`, `contacts`, `conversations`, `dashboard`, `design-system`, `leads`, `onboarding`, `settings`. Alias de TypeScript: `@core/*`, `@shared/*`, `@domains/*`, `@layouts/*`.

### Reglas de dependencia

| Desde | Puede importar |
| --- | --- |
| `features/` | `application/`, `data-access/`, `domain/`, `ui/` de su dominio; `shared/`, `core/`, `layouts/` |
| `application/` | `data-access/` y `domain/` de cualquier dominio; `core/` |
| `data-access/` | `domain/`, `core/config`, `HttpClient` |
| `domain/` | nada (TypeScript puro) |
| `shared/ui/` | `core/` (nunca dominios) |

## Estado

- **Signals** para el estado local y derivado (`signal`, `computed`). Sin librerías de estado.
- **Stores de aplicación** (`@Injectable()` sin `providedIn`, provistos a nivel de componente): ciclo de vida ligado a la página y sin estado global accidental. Ejemplo: `domains/dashboard/application/workspace-overview.store.ts`.
  - Combina analítica, contexto del agente y conversaciones que esperan a una persona con `forkJoin`, y cada fuente lleva su propio `catchError`.
  - Conserva resultados parciales y expone un `ViewState` por bloque.
  - Deriva la lista de primeros pasos de datos reales.
- RxJS solo para I/O; la vista consume signals.

## Datos y seguridad

- Toda llamada pasa por `HttpClient` y `auth.interceptor.ts` (`Authorization: Bearer <JWT RS256>`). Angular nunca llama a `/internal/*` ni envía `schema_name`.
- Los guards (`auth.guard`, `no-auth.guard`) son UX: la autorización real la decide el backend, y la UI refleja el 403 con `state="forbidden"`.
- Errores: `classifyHttpError()` → `offline | forbidden | unauthorized | not_found | conflict | unavailable | invalid | unknown`; `extractHttpErrorMessage()` nunca devuelve HTML.
- Claves `localStorage` preservadas: `kronflow.access_token`, `kronflow.refresh_token`, `kronflow.tenant_id`, `theme`.
- CSP de nginx sin cambios.

## Rendimiento

- Rutas lazy (`loadComponent`) por pantalla; el shell se carga una sola vez para `/app/**`.
- Landing: secciones bajo el pliegue en `@defer (on idle)`; imagen LCP con `srcset` 800w/1440w, `fetchpriority="high"` y `preload`.
- Iconos Lucide importados por componente (tree-shaking).
- Bundle inicial de la app: 321.71 kB (88.92 kB transferidos); de la landing: 284.21 kB (76.19 kB transferidos).

## Pruebas

- Unitarias con Vitest mediante `@angular/build:unit-test` (`npm test`).
- Arnés visual `frontend/app/tests/visual/synthetic-api.mjs`: simula la API con datos ficticios (`@example.test`, teléfonos `+56 9 0000 xxxx`) y los escenarios `data`, `empty`, `error` y `forbidden`, para capturas, axe y regresión visual sin backend.
