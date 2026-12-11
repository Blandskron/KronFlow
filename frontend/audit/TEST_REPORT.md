# Informe de pruebas

Fecha: 2026-12-11. Rama `main`. Cada comando se ejecutó dentro de su app en el estado final del Ciclo 5.

## Puertas de calidad

| Puerta | `frontend/app` base | `frontend/app` final | `frontend/landing` base | `frontend/landing` final |
| --- | --- | --- | --- | --- |
| `npm ci` | exit 0 | **exit 0** | exit 0 | **exit 0** |
| `npm run lint` (ESLint + sincronización del DS) | 0 errores | **exit 0** | 0 errores | **exit 0** |
| `npm test` (Vitest) | 49/49 | **59/59** (18 archivos) | 11/11 | **14/14** (5 archivos) |
| `npm run build` | OK | **OK, sin avisos** | OK | **OK, sin avisos** |
| `npm audit --omit=dev --audit-level=high` | 0 | **0 vulnerabilidades** | 0 | **0 vulnerabilidades** |

### Pruebas unitarias nuevas

| Spec | Qué cubre |
| --- | --- |
| `core/services/theme.service.spec.ts` (copia generada desde el DS) | Preferencia del sistema sin persistir, claro por defecto, prioridad de la preferencia guardada, `toggle()` persiste, valores desconocidos ignorados |
| `shared/ui/state-view.component.spec.ts` | Estados `loading`/`error`/`forbidden`/`ready`, roles ARIA y evento `retry` |
| `core/services/network-status.service.spec.ts` | Señal `online` ante los eventos `online` y `offline` |
| `core/utils/http-error.spec.ts` (+2) | Cuerpos HTML descartados; `classifyHttpError` |
| `domains/dashboard/application/workspace-overview.store.spec.ts` | Lista de primeros pasos derivada de datos reales; resultados parciales con 403/503 |
| `landing/.../landing-content.spec.ts` | Sin %, importes, monedas ni testimonios; toda imagen tiene texto alternativo |

## Smoke visual / E2E (Playwright)

Se ejecutaron los specs versionados (`tests/visual/*.visual.spec.ts`) con `@playwright/test` 1.56 y Chrome del sistema contra los builds locales. En CI corren con el perfil `visual` de Docker Compose.

| Spec | Base | Final |
| --- | --- | --- |
| `frontend/app/tests/visual/kronflow-front.visual.spec.ts` (13 casos) | 12/13 (fallaba «contacts directory…»: esperaba `role="alert"`) | **13/13** |
| `frontend/landing/tests/visual/kronflow-landing.visual.spec.ts` (1 caso) | — | **1/1** |

Cambios en los specs, ambos por cambios de UX intencionados:

- **App:** en móvil la navegación está en un cajón, así que el test lo abre, comprueba `aria-current="page"` y lo cierra con Escape.
- **Landing:** el CTA secundario es «Ver cómo funciona» (`#como-funciona`) y el tema sigue al sistema, por lo que el test emula `prefers-color-scheme: dark`.

Defectos que el smoke reveló y se corrigieron:

- `AuthService.displayName` fallaba si `/auth/me` llegaba sin `profile`; el shell nuevo lo lee en todas las rutas y quedaba en blanco. Ahora usa `profile?.`.
- El error de carga de Contactos no tenía `role="alert"`.

## Barridos con el arnés sintético

| Barrido | Resultado |
| --- | --- |
| Errores de consola: 23 rutas × escenarios `data`, `empty`, `error`, `forbidden` | **0** (tras alinear el arnés con los contratos reales de `/workflows`, `sender_type` y eventos de auditoría) |
| Anchos de 320 a 2560 px × 2 temas × 11 pantallas | **0 desbordamientos, 0 errores de página** |
| axe, 52 análisis | **0 violaciones** (ver [ACCESSIBILITY_REPORT.md](ACCESSIBILITY_REPORT.md)) |
| Revisión visual por capturas (claro/oscuro, 1440 y 375 px, escenarios `data` y `forbidden`) | Revisadas todas las pantallas; regenerados `docs/screenshots/01–14` y `frontend/landing/public/screens/*` |

## Compose

| Comando | Resultado |
| --- | --- |
| `docker compose --env-file .env.example config --quiet` | OK |
| `docker compose -f compose.demo.yaml --env-file .env.example config --quiet` | OK |
| `frontend/landing`: `docker compose --env-file ../../.env.example config --quiet` | OK |

## No ejecutado

- Pruebas del backend: no se modificó ningún servicio backend.
- `gitleaks` sobre la historia: no se ejecutó en local. No se añadieron secretos; los datos de prueba usan `@example.test` y teléfonos `+56 9 0000 xxxx`.
- Imagen Docker de producción: se validó la configuración de Compose, pero no se construyeron las imágenes.
- Regresión visual automatizada en CI y lectores de pantalla reales (ver [ROADMAP.md](ROADMAP.md)).
