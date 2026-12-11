# Informe de accesibilidad (WCAG 2.2 AA)

Fecha: 2026-12-11. Builds de producción servidos en local. La app usa la API simulada `tests/visual/synthetic-api.mjs` con datos ficticios.

## Método

| Herramienta | Alcance |
| --- | --- |
| axe-core (`@axe-core/playwright` 4.x, etiquetas `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa`) | 26 destinos × 2 temas = **52 análisis**: 23 rutas de la app, `/design-system`, landing `/` y `/politica-privacidad` |
| Lighthouse 13 (categoría Accesibilidad) | Landing (móvil y escritorio) y `/login` de la app |
| Cálculo de contraste | Luminancia relativa de WCAG sobre los valores resueltos de los tokens ([DESIGN_TOKENS.md](../design-system/DESIGN_TOKENS.md#4-contraste-medido-wcag-2x)) |
| Barrido de anchos | 320, 375, 768, 1024, 1440, 1920 y 2560 px × 2 temas × 11 pantallas = 154 comprobaciones de desbordamiento horizontal y errores de página |
| Revisión manual | Foco visible, orden de tabulación del shell y del cajón móvil, Escape, «Ir al contenido», estados no cromáticos |

## Resultados

| Medición | Línea base | Final |
| --- | --- | --- |
| axe: violaciones (52 análisis) | 0 | **0** |
| Lighthouse Accesibilidad, landing móvil / escritorio | 100 / 100 | **100 / 100** |
| Lighthouse Accesibilidad, app `/login` | 100 | **100** |
| Desbordamiento horizontal (154 comprobaciones) | no medido | **0** |

La línea base también daba 0 en axe. Durante el rediseño axe detectó dos regresiones propias, que se corrigieron antes de cerrar:

1. **`label-content-name-mismatch` (2.5.3)** en el enlace de perfil del shell: un `aria-label` ocultaba el nombre visible. Se sustituyó por `title`.
2. **`button-name` (4.1.2)** en Automatizaciones: el botón «Crear borrador» se renderizaba vacío porque un error de ejecución interrumpía el renderizado. La causa estaba en el arnés (devolvía una página donde el contrato es un array) y se corrigió allí.

## Hallazgos corregidos fuera de axe

| Criterio | Hallazgo | Corrección |
| --- | --- | --- |
| 1.4.11 Contraste no textual | Bordes de campo `--kf-border-input` a 1.48:1 (claro) y 1.79:1 (oscuro) | #8A8A8A (3.45:1) y #737373 (4.10:1) |
| 4.1.3 Mensajes de estado | El error de carga de Contactos usaba un estado vacío sin `role="alert"` | `kronflow-state-view state="error"` (`role="alert"`) |
| 1.4.10 Reflow | Agentes desbordaba 32 px a 320 px (un `fieldset` con `min-inline-size: min-content`) | `min-width: 0` + `overflow-wrap: anywhere` |
| 3.1.2 / comprensión | Fechas en inglés en una interfaz en español | `LOCALE_ID = 'es-CL'` |
| 1.4.1 Uso del color | Navegación activa solo por fondo | Barra indicadora lateral + `aria-current="page"` |
| 1.4.1 Uso del color | Pasos completados del inicio | Icono + tachado + texto «completado/pendiente» para lectores de pantalla |

## Garantías del Design System

- `:focus-visible` con anillo `--kf-focus-ring` (5.47:1 en claro, 10.44:1 en oscuro).
- `prefers-reduced-motion: reduce` anula animaciones y transiciones; las animaciones decorativas solo se activan con `no-preference`.
- `forced-colors: active` respeta la paleta del sistema.
- `.field-error` lleva icono, y los badges y callouts llevan texto.
- Cajón móvil con `aria-controls` y `aria-expanded`; se cierra con Escape y el foco vuelve al contenido.

## Limitaciones

- Sin pruebas con lectores de pantalla reales (NVDA, VoiceOver). axe y Lighthouse cubren cerca de un tercio de los criterios WCAG; el resto se revisó manualmente sobre las pantallas principales.
- Las pantallas se analizaron con datos sintéticos; los textos largos reales pueden revelar casos de reflow no cubiertos.
