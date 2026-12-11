# Atomic Design en KronFlow (pragmático)

Atomic Design se usa como **criterio de clasificación**, no como estructura de carpetas obligatoria. Las piezas sin lógica viven como clases CSS en el Design System; las piezas con comportamiento son componentes Angular standalone.

| Nivel | Qué es aquí | Dónde vive | Ejemplos |
| --- | --- | --- | --- |
| Tokens | Decisiones de diseño | `design-system/tokens/` | `--kf-text`, `--kf-space-4`, `--kf-button-height-md` |
| Átomos | Elementos indivisibles, solo CSS | `design-system/components/atoms.css` | `.btn`, `.icon-btn`, `.field`, `.badge`, `.avatar`, `.kbd`, `.spinner` |
| Moléculas | Combinaciones simples de átomos, solo CSS | `design-system/components/molecules.css` | `.form-field`, `.callout`, `.segmented`, `.toolbar`, `.panel`, `.desc-list`, `.metric` |
| Organismos | Bloques con comportamiento | `frontend/app/src/app/shared/ui/` | `kronflow-page-header`, `kronflow-tabs`, `kronflow-dialog`, `kronflow-state-view`, `kronflow-toast-container` |
| Plantillas | Marcos de página | `frontend/app/src/app/layouts/` | `kronflow-app-shell`, `kronflow-auth-layout` |
| Páginas | Pantallas enrutadas | `domains/<dominio>/features/` | `HomePageComponent`, `ChatsPageComponent` |

## Reglas

1. **Un átomo nuevo es primero una clase CSS.** Solo pasa a componente Angular si necesita estado, eventos o accesibilidad dinámica (por ejemplo, `aria-busy`).
2. **Los componentes de dominio** (`domains/<x>/ui/`) pueden componer organismos compartidos, pero no al revés: `shared/ui` no conoce dominios.
3. **Variantes por modificador**, no por componente nuevo: `.btn-primary`, `.btn-sm`, `.badge-warning`, `.badge.with-dot`.
4. **Sin estilos globales nuevos** fuera del Design System. El CSS de cada componente solo consume tokens.
5. **Catálogo vivo.** Todo átomo, molécula u organismo nuevo se añade a `/design-system` (ver [COMPONENT_CATALOG.md](COMPONENT_CATALOG.md)).
