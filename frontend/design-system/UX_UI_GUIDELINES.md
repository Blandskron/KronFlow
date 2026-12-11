# Guía UX/UI

## Diseño de pantalla

- **Una cabecera por página** (`kronflow-page-header`): un `h1`, un subtítulo opcional y como máximo una acción primaria. El resto de acciones son secundarias o *ghost*.
- **Menos tarjetas.** Agrupa con espacio y divisores; usa `.panel` solo cuando el bloque tiene cabecera propia. No anides tarjetas dentro de tarjetas.
- **Rejilla de 4/8 px.** Los espaciados salen de `--kf-space-*`.
- **Ancho de lectura.** Las páginas se limitan a 1440 px (`.page-section`) y los textos largos a unos 70 caracteres.
- **Densidad.** Controles de 36 px por defecto, 32 px en barras de herramientas y 44 px en acciones táctiles principales.

## Estados funcionales (obligatorios)

Cada vista que carga datos contempla los seis estados de `ViewState`:

| Estado | Cuándo | Cómo |
| --- | --- | --- |
| `loading` | Primera carga | Esqueletos con la forma del contenido; `role="status"` |
| `empty` | La carga funcionó y no hay datos | `kronflow-empty-state` con la siguiente acción posible |
| `error` | 5xx, timeout, respuesta inválida | `kronflow-state-view state="error"` con «Reintentar» |
| `forbidden` | 403 | Mensaje de permiso sin botón de reintento |
| `offline` | `status 0` o `navigator.onLine === false` | Aviso en el shell + estado `offline` en la vista |
| `ready` | Datos | Contenido |

Reglas:

- Clasifica los errores con `classifyHttpError()` (`core/utils/http-error.ts`). **Nunca** muestres el cuerpo crudo de una respuesta: `extractHttpErrorMessage()` descarta los cuerpos HTML.
- **No muestres un estado vacío si la carga falló.** Es un error de UX que se corrigió en Propuestas IA, Pipeline, Agentes, Herramientas, Campañas y Automatizaciones.
- Si un panel depende de varias fuentes, conserva los resultados parciales: una fuente caída no debe vaciar la pantalla (ver `WorkspaceOverviewStore`).
- Los guards de Angular son UX. La autorización real la decide el backend, y la UI solo refleja el 403.

## Accesibilidad (WCAG 2.2 AA)

- Contraste verificado por token ([DESIGN_TOKENS.md](DESIGN_TOKENS.md#4-contraste-medido-wcag-2x)); los bordes de campo cumplen 3:1.
- Foco visible en todos los controles (`:focus-visible`, anillo `--kf-focus-ring`); nunca `outline: none` sin sustituto.
- Enlace «Ir al contenido» en el shell, la landing y la página legal.
- El estado no depende solo del color: navegación activa con barra lateral, errores de campo con icono, badges con texto y pasos completados con icono y texto para lectores de pantalla.
- Los botones de icono llevan `aria-label`; los iconos decorativos, `aria-hidden="true"`.
- El nombre accesible incluye el texto visible (WCAG 2.5.3): no sobrescribas con `aria-label` un enlace que ya tiene texto.
- Objetivos táctiles de al menos 24×24 px (2.5.8); las acciones principales en móvil, de 44 px.
- `forced-colors: active` respeta los colores del sistema.

## Movimiento

- Duraciones de 100 a 300 ms con `--kf-ease-out`. Solo se animan opacidad, transformaciones y colores.
- Toda animación decorativa se envuelve en `@media (prefers-reduced-motion: no-preference)`; la capa base anula animaciones y transiciones con `reduce`.
- No se anima el contenido que define el LCP (el *fade-in* del hero se retiró por ese motivo).

## Responsive

- Probado de 320 a 2560 px. No se admite desplazamiento horizontal de la página.
- Por debajo de 960 px el sidebar pasa a cajón; por debajo de 920 px el auth-layout muestra solo el formulario.
- En rejillas usa `minmax(0, 1fr)`, no `1fr`, y `min-width: 0` en `fieldset` o hijos flex con texto largo.

## Formato e idioma

- `LOCALE_ID` es `es-CL` en la app: fechas y números se formatean en español con `DatePipe` y `DecimalPipe`.
- Los textos de interfaz van en español; los identificadores técnicos (claves, eventos) en `.mono`.
