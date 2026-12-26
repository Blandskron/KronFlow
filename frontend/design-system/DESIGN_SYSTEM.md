# KronFlow Design System v1

Fuente única de la interfaz de `frontend/app` (CRM) y `frontend/landing` (sitio público): tokens, piezas, reglas y marca. Es CSS puro, sin dependencias nuevas, más tres piezas Angular compartidas (servicio de tema, su spec y el botón de tema).

[Uso](#uso) · [Tokens](#tokens) · [Piezas](#piezas) · [Reglas de interfaz](#reglas-de-interfaz) · [Marca](#marca)

**Principios**

1. **Neutro primero.** Cerca del 85 % de la superficie es escala de grises, un 10 % color de marca (teal: foco, navegación activa y viñetas) y un 5 % color semántico.
2. **Jerarquía por tipografía y espacio**, no por cajas: pocos bordes, sin degradados ni glassmorphism, y sombras solo en capas flotantes.
3. **El estado nunca depende solo del color.** Lo acompaña un texto, un icono, una forma o un subrayado.
4. **Accesible por defecto.** WCAG 2.2 AA en ambos temas, foco visible, `prefers-reduced-motion` y `forced-colors`.
5. **Sin dependencias.** Solo CSS e iconos Lucide (`@lucide/angular`).

## Uso

```text
frontend/design-system/
├── tokens/        primitives.css · semantic.css · components.css
├── base/          base.css (reset, tipografía, foco, reduced-motion, forced-colors)
├── components/    atoms.css · molecules.css
├── angular/       theme.service.ts (+ spec) · theme-toggle.component.ts
├── theme-init.js  aplica el tema antes de que arranque Angular (sin parpadeo)
├── index.css      punto de entrada (@import de todo lo anterior)
└── scripts/sync.mjs
```

Cada app se construye en su propio contexto Docker y no puede leer `../design-system`. Por eso el sistema **se copia** dentro de cada una y se versiona allí:

| Origen | Copia en cada app |
| --- | --- |
| `tokens/`, `base/`, `components/`, `index.css` | `src/styles/kronflow-ds/` |
| `theme-init.js` | `public/theme-init.js` |
| `angular/theme.service.ts` (+ spec) | `src/app/core/services/` |
| `angular/theme-toggle.component.ts` | `src/app/shared/ui/` |

```bash
cd frontend/app      # o frontend/landing
npm run ds:sync      # copia la fuente a la app (con cabecera GENERATED)
npm run lint         # eslint + `sync.mjs --check`: falla si una copia se desvió
```

- Edita **solo** `frontend/design-system/`. Después ejecuta `npm run ds:sync` en **ambas** apps y guarda fuente y copias en el mismo commit.
- `src/styles.css` de cada app solo importa `./styles/kronflow-ds/index.css`. Los estilos de cada pantalla viven en su componente y usan tokens `--kf-*`.

**Tema.** La clase `.dark` en `<html>` activa el modo oscuro. `theme-init.js` se carga antes de Angular, lo que permite la CSP `script-src 'self'`: usa `localStorage['theme']` si existe y, si no, `prefers-color-scheme`. `ThemeService.toggle()` guarda `'light'` o `'dark'`; mientras nadie elige, se sigue al sistema sin guardar nada. `meta[name=theme-color]` toma `#ffffff` o `#0d0d0d`.

## Tokens

Tres niveles, todos con el prefijo `--kf-`. Un componente usa tokens de componente o semánticos, nunca primitivos.

```text
primitives.css  →  semantic.css (claro en :root, oscuro en .dark)  →  components.css
valores brutos      intención de uso                                  decisiones por componente
```

### Primitivos

| Grupo | Tokens |
| --- | --- |
| Grises | `--kf-gray-0` (#ffffff) … `--kf-gray-950` (#0d0d0d), con los pasos intermedios 450, 750, 850 y 925 |
| Marca y semánticos | escalas `teal`, `emerald` y `cyan`; `green`, `amber`, `red` y `blue` |
| Tipografía | `--kf-font-sans` (Inter), `--kf-font-mono` (JetBrains Mono), tamaños `--kf-font-size-11` … `-56`, pesos 400/500/600/700 |
| Espacio | `--kf-space-0` … `--kf-space-32` (0–128 px), rejilla de 4/8 px |
| Radio | `--kf-radius-2` … `-16`, `--kf-radius-full` |
| Movimiento | `--kf-duration-100/150/200/300`, `--kf-ease-out`, `--kf-ease-in-out` |
| Capas | `--kf-z-sticky`, `--kf-z-overlay`, `--kf-z-modal`, `--kf-z-toast` |

### Semánticos

| Token | Claro | Oscuro | Uso |
| --- | --- | --- | --- |
| `--kf-bg` | #FFFFFF | #0D0D0D | Fondo de página |
| `--kf-bg-subtle` | #FAFAFA | #141414 | Fondo secundario (sidebar, paneles laterales) |
| `--kf-bg-muted` | #F5F5F5 | #1C1C1C | Fondo alterno, filas, código |
| `--kf-bg-emphasis` | #E5E5E5 | #262626 | Realce neutro |
| `--kf-surface` / `--kf-surface-raised` | blanco | #141414 / #1C1C1C | Tarjetas y paneles |
| `--kf-border` | #E5E5E5 | #303030 | Bordes y divisores, solo decorativos |
| `--kf-border-input` | #8A8A8A | #737373 | Límite de campos de formulario (≥ 3:1) |
| `--kf-text` | #171717 | #F5F5F5 | Texto principal |
| `--kf-text-secondary` | #525252 | #A3A3A3 | Texto secundario |
| `--kf-text-tertiary` | #737373 | #8A8A8A | Metadatos, placeholders |
| `--kf-action` / `--kf-on-action` | #171717 / blanco | #F5F5F5 / negro | Acción primaria |
| `--kf-accent` | teal-700 | teal-400 | Foco, indicadores, enlaces destacados |
| `--kf-success`, `--kf-warning`, `--kf-danger`, `--kf-info` (+ `-subtle`) | escalas 700 sobre fondo 50 | escalas 300/400 sobre tinte al 10–12 % | Estados |
| `--kf-hover`, `--kf-pressed`, `--kf-selected`, `--kf-focus-ring`, `--kf-selection` | | | Interacción |
| `--kf-shadow-none`, `--kf-shadow-floating`, `--kf-shadow-overlay` | | | Solo menús, diálogos y el cajón móvil |
| `--kf-chart-1..3`, `--kf-chart-grid` | | | Gráficos |

**Alias heredados.** `semantic.css` define también los nombres antiguos (`--background`, `--card`, `--primary`, `--muted-foreground`, `--glass-*`…) apuntando a `--kf-*`. El código nuevo no los usa. Su retirada es [FE-03](../../ROADMAP.md#4-mejoras-menores).

### De componente

| Grupo | Tokens destacados |
| --- | --- |
| Botón | `--kf-button-height-sm/md/lg` (32/36/44), `--kf-button-primary-*`, `-secondary-*`, `-ghost-*`, `-danger-*`, `-disabled-*` |
| Campo | `--kf-input-height` (40), `--kf-input-border`, `-border-hover`, `-border-focus`, `-placeholder`, `-invalid` |
| Tarjeta y badge | `--kf-card-bg`, `-border`, `-radius`, `-padding` · `--kf-badge-height`, `-radius`, `-neutral-*` |
| Navegación | `--kf-sidebar-width` (248), `--kf-sidebar-bg`, `--kf-topbar-height` (56), `--kf-nav-item-*`, `--kf-nav-indicator` |
| Tabla | `--kf-table-header-bg`, `-row-hover`, `-border` |
| Foco | `--kf-focus-width`, `--kf-focus-offset` |

### Contraste medido

Luminancia relativa de WCAG sobre los valores resueltos. El mínimo es 4,5 para texto y 3,0 para bordes de campo y foco (1.4.11).

| Primer plano | Claro, sobre #FFFFFF | Oscuro, sobre #0D0D0D |
| --- | --- | --- |
| `--kf-text` | 17,93 | 17,83 |
| `--kf-text-secondary` | 7,81 | 7,70 |
| `--kf-text-tertiary` | 4,74 (4,54 sobre #FAFAFA) | 5,63 (5,34 sobre #141414) |
| `--kf-on-action` sobre `--kf-action` | 17,93 | 17,83 |
| `--kf-accent` y `--kf-focus-ring` | 5,47 | 10,44 |
| `--kf-border-input` | 3,45 | 4,10 |
| success / warning / danger / info, sobre su `-subtle` | 4,79 / 6,84 / 5,91 / 6,16 | Validados con axe en 26 pantallas |

## Piezas

El **catálogo vivo** es la ruta pública `/design-system` del CRM. Toda pieza nueva se añade allí.

| Nivel | Qué es | Dónde vive |
| --- | --- | --- |
| Átomos | Elementos indivisibles, solo CSS | `components/atoms.css` |
| Moléculas | Combinaciones simples, solo CSS | `components/molecules.css` |
| Organismos | Bloques con comportamiento, sin dominio | `frontend/app/src/app/shared/ui/` |
| Plantillas | Marcos de página | `frontend/app/src/app/layouts/` |
| Páginas | Pantallas enrutadas | `domains/<dominio>/features/` |

- Un átomo nuevo es primero una clase CSS. Pasa a componente Angular si necesita estado, eventos o accesibilidad dinámica.
- Variantes por modificador (`.btn-primary`, `.badge-warning`), no por componente nuevo.
- `shared/ui` no conoce dominios. Sin estilos globales fuera de aquí.

### Átomos

| Clase | Variantes y notas |
| --- | --- |
| `.btn` | `-primary`, `-secondary`, `-ghost`, `-danger`; `-sm` (32), por defecto (36), `-lg` (44); `:disabled` y `aria-busy` |
| `.icon-btn` | Botón cuadrado de icono; `.bordered`, `.active`. Requiere `aria-label` |
| `.field` | `input`, `select`, `textarea`; `aria-invalid="true"` pinta el borde de error |
| `.badge` | `-neutral`, `-primary`, `-success`, `-info`, `-warning`, `-danger`, `-outline`; punto opcional con `.with-dot` |
| `.count`, `.avatar`, `.kbd`, `.mono`, `.link`, `.eyebrow`, `.muted`, `.subtle` | Contador, iniciales y utilidades tipográficas |
| `.app-logo`, `.app-logo-full`, `.app-brand` | Isotipo, logo completo y logo con la firma «by Blandskron», con el color de texto del tema |
| `.spinner`, `.skeleton-block`, `.divider` | Carga y separación |

### Moléculas

| Clase | Uso |
| --- | --- |
| `.page`, `.page-section`, `.container` | Contenedores de página (máximo 1440 px) |
| `.stack`, `.cluster`, `.grid-2/3/4` | Composición vertical, horizontal y en rejilla |
| `.card`, `.panel` (`.panel-header`, `.panel-body`) | Superficies con borde, sin sombra |
| `.form-field`, `.form-label`, `.form-hint`, `.field-error` | Campo con etiqueta y ayuda; el error lleva icono además de color |
| `.callout` (`-info/-success/-warning/-danger`) | Mensajes en línea |
| `.segmented`, `.toolbar` | Filtros de estado y barra de acciones |
| `.table-wrap`, `.data-table`, `.desc-list`, `.metric` | Tabla, lista clave/valor y cifra con etiqueta |

### Organismos y plantillas

| Selector | Entradas y salidas | Notas |
| --- | --- | --- |
| `kronflow-page-header` | `title`, `subtitle`, `eyebrow`; acciones por proyección | `h1` único por página |
| `kronflow-state-view` | `state`, `title`, `description`, `compact`, `canRetry`, `(retry)` | Los [seis estados](#estados-de-una-vista). Carga con `role="status"`; error y sin conexión con `role="alert"` |
| `kronflow-empty-state` | `title`, `description`; acción por proyección | Solo si la carga funcionó |
| `kronflow-alert` | `tone`, `dismissible`, `(dismissed)` | Fondo neutro con borde semántico |
| `kronflow-tabs` | Pestañas con indicador subrayado | Navegación por teclado |
| `kronflow-dialog`, `kronflow-legal-modal` | Diálogo nativo | Foco atrapado por `<dialog>` |
| `kronflow-stat-card`, `kronflow-badge`, `kronflow-skeleton` | Métrica, badge y marcador de carga | |
| `kronflow-toast-container` | Avisos de `ToastService` | `aria-live` |
| `kronflow-theme-toggle` | Alterna claro y oscuro | Copia generada |
| `kronflow-app-shell` | Plantilla del CRM | Sidebar agrupada, barra superior, cajón por debajo de 960 px (se cierra con Escape, el velo o al navegar), aviso sin conexión y «Ir al contenido» |
| `kronflow-auth-layout` | Plantilla de acceso | Formulario y resumen del producto, que se oculta por debajo de 920 px |

## Reglas de interfaz

- **Una cabecera por página**, con un `h1` y como máximo una acción primaria.
- **Menos tarjetas.** Agrupa con espacio y divisores. No anides tarjetas.
- **Espacios** de `--kf-space-*`. Textos largos de unos 70 caracteres por línea.
- **Controles** de 36 px, 32 en barras de herramientas y 44 en acciones táctiles principales.

### Estados de una vista

Cada vista que carga datos contempla los seis:

| Estado | Cuándo | Cómo |
| --- | --- | --- |
| `loading` | Primera carga | Esqueletos con la forma del contenido |
| `empty` | La carga funcionó y no hay datos | `kronflow-empty-state` con la siguiente acción posible |
| `error` | 5xx, tiempo agotado, respuesta inválida | «Reintentar» |
| `forbidden` | 403 | Mensaje de permiso, sin reintento |
| `offline` | `status 0` o sin red | Aviso en el shell y en la vista |
| `ready` | Datos | Contenido |

- Clasifica los errores con `classifyHttpError()`. **Nunca** muestres el cuerpo crudo de una respuesta.
- **Nunca muestres un estado vacío si la carga falló.**
- Si un panel depende de varias fuentes, conserva los resultados parciales (ver `WorkspaceOverviewStore`).

### Accesibilidad

- `:focus-visible` con `--kf-focus-ring`; nunca `outline: none` sin sustituto.
- Los botones de icono llevan `aria-label` y los iconos decorativos, `aria-hidden="true"`. El nombre accesible incluye el texto visible (2.5.3).
- Objetivos táctiles de 24×24 px como mínimo (2.5.8).
- Enlace «Ir al contenido» en el shell, la landing y la página legal.

### Movimiento y tamaños de pantalla

- De 100 a 300 ms con `--kf-ease-out`. Solo opacidad, transformaciones y colores, y las decorativas dentro de `prefers-reduced-motion: no-preference`.
- No se anima el contenido que define el LCP.
- De 320 a 2560 px sin desplazamiento horizontal. En rejillas, `minmax(0, 1fr)`; en `fieldset` e hijos flex con texto largo, `min-width: 0`.

### Idioma

Textos en español neutro y directo, en segunda persona. `LOCALE_ID` es `es-CL`. Los identificadores técnicos, en `.mono`.

## Marca

**KronFlow by Blandskron** — *Smart conversations. Seamless automation.* — Un producto open source de Blandskron.

El isotipo es una **K** de un solo trazo dentro de un disco, de la misma familia que el de Blandskron. El logo completo añade el nombre. Es de un solo color y la K deja ver el fondo. Los archivos están en [assets/brand](../../assets/brand):

| Archivo | Uso |
| --- | --- |
| `kronflow-horizontal-light.svg` · `-dark.svg` | Logo completo sobre fondo claro y oscuro |
| `kronflow-stacked-light.svg` · `-dark.svg` | Versión apilada, para portadas |
| `kronflow-icon.svg` | Favicon y manifiesto PWA. Cambia con el tema **del sistema**, así que no se usa dentro de una página |
| `kronflow-icon-monochrome.svg` · `kronflow-logo-monochrome.svg` | En `currentColor`, como máscara CSS con el color del tema |
| `kronflow-og-card.svg` | Origen de `frontend/landing/public/kronflow-og.png` (1200×630) |
| `kronflow-hero-flow.svg` | Diagrama de orquestación conversacional |

Cada frontend lleva copias en `public/`: `kronflow-icon.svg` es idéntico; `kronflow-mark.svg` y `kronflow-logo.svg` son las dos monocromas.

1. **La forma del logo no se modifica:** sin deformar, girar, degradados, sombras ni otros colores. `#151515` sobre claro y `#FFFFFF` sobre oscuro. En la interfaz, `--kf-text`; no lleva teal.
2. Margen alrededor de al menos el 25 % del ancho del isotipo.
3. Se firma «KronFlow by Blandskron», con mayúscula solo en la inicial. Frase de respaldo: «Un producto open source de Blandskron».
4. **Inter** para todo el texto, con titulares en 600. **JetBrains Mono** para identificadores, claves, código y cifras tabulares.
5. Solo se afirman capacidades verificadas en el código: nada de estadísticas, testimonios, precios ni clientes inventados.
6. Linear, Vercel, Stripe, Attio, Notion y GitHub son referencias de jerarquía y contención. No se copia su interfaz ni su identidad.
