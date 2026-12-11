# Design tokens

Los tokens se organizan en tres niveles y todos llevan el prefijo `--kf-`. Un componente consume tokens de componente o semánticos, nunca primitivos.

```text
primitives.css  →  semantic.css (claro en :root, oscuro en .dark)  →  components.css
valores brutos      intención de uso                                  decisiones por componente
```

## 1. Primitivos (`tokens/primitives.css`)

| Grupo | Tokens |
| --- | --- |
| Grises | `--kf-gray-0` (#ffffff) … `--kf-gray-950` (#0d0d0d), incluidos los pasos intermedios 450 (#8a8a8a), 750 (#303030), 850 (#1c1c1c) y 925 (#141414) |
| Marca | escalas `teal`, `emerald` y `cyan` (colores de apoyo) |
| Semánticos | escalas `green`, `amber`, `red` y `blue` |
| Tipografía | `--kf-font-sans` (Inter), `--kf-font-mono` (JetBrains Mono), tamaños `--kf-font-size-11` … `-56`, pesos 400/500/600/700 |
| Espacio | `--kf-space-0` … `--kf-space-32` (0–128 px), rejilla de 4/8 px |
| Radio | `--kf-radius-2` … `-16`, `--kf-radius-full` |
| Movimiento | `--kf-duration-100/150/200/300`, `--kf-ease-out`, `--kf-ease-in-out` |
| Capas | `--kf-z-sticky`, `--kf-z-overlay`, `--kf-z-modal`, `--kf-z-toast` |

## 2. Semánticos (`tokens/semantic.css`)

| Token | Claro | Oscuro | Uso |
| --- | --- | --- | --- |
| `--kf-bg` | #FFFFFF | #0D0D0D | Fondo de página |
| `--kf-bg-subtle` | #FAFAFA | #141414 | Fondo secundario (sidebar, paneles laterales) |
| `--kf-bg-muted` | #F5F5F5 | #1C1C1C | Fondo alterno, filas, código |
| `--kf-bg-emphasis` | #E5E5E5 | #262626 | Realce neutro |
| `--kf-surface` / `--kf-surface-raised` | blanco | #141414 / #1C1C1C | Tarjetas y paneles |
| `--kf-border` | #E5E5E5 | #303030 | Bordes y divisores |
| `--kf-border-input` | #8A8A8A | #737373 | Límite de campos de formulario (≥ 3:1) |
| `--kf-text` | #171717 | #F5F5F5 | Texto principal |
| `--kf-text-secondary` | #525252 | #A3A3A3 | Texto secundario |
| `--kf-text-tertiary` | #737373 | #8A8A8A | Metadatos, placeholders |
| `--kf-action` / `--kf-on-action` | negro / blanco | blanco / negro | Acción primaria |
| `--kf-accent` | teal-700 | teal-400 | Acento de marca: foco, indicadores, enlaces destacados |
| `--kf-success`, `--kf-warning`, `--kf-danger`, `--kf-info` (+ `-subtle`) | escalas 700 sobre fondo 50 | escalas 300/400 sobre tinte al 10–12 % | Estados |
| `--kf-hover`, `--kf-pressed`, `--kf-selected`, `--kf-focus-ring`, `--kf-selection` | | | Interacción |
| `--kf-shadow-none`, `--kf-shadow-floating`, `--kf-shadow-overlay` | | | Solo para menús, diálogos y el cajón móvil |
| `--kf-chart-1..3`, `--kf-chart-grid` | | | Gráficos |

**Alias heredados.** `semantic.css` también define los nombres antiguos (`--background`, `--card`, `--primary`, `--muted-foreground`, `--glass-*`, `--ambient-*`…) apuntando a tokens `--kf-*`. Las sombras ambientales y el vidrio quedan a `none`/`transparent`. Así el CSS heredado de las pantallas adopta la paleta neutra sin reescribirse. El código nuevo usa solo `--kf-*`.

## 3. Tokens de componente (`tokens/components.css`)

| Grupo | Tokens destacados |
| --- | --- |
| Botón | `--kf-button-height-sm/md/lg` (32/36/44), `--kf-button-primary-*`, `-secondary-*`, `-ghost-*`, `-danger-*`, `-disabled-*` |
| Campo | `--kf-input-height` (40), `--kf-input-border`, `-border-hover`, `-border-focus`, `-placeholder`, `-invalid` |
| Tarjeta | `--kf-card-bg`, `-border`, `-radius`, `-padding` |
| Badge | `--kf-badge-height`, `-radius`, `-neutral-*` |
| Navegación | `--kf-sidebar-width` (248), `--kf-sidebar-bg`, `--kf-topbar-height` (56), `--kf-nav-item-*`, `--kf-nav-indicator` |
| Tabla | `--kf-table-header-bg`, `-row-hover`, `-border` |
| Foco | `--kf-focus-width`, `--kf-focus-offset` |

## 4. Contraste medido (WCAG 2.x)

Calculado con la fórmula de luminancia relativa de WCAG a partir de los valores resueltos de los tokens.

| Tema | Primer plano | Fondo | Ratio | Requisito |
| --- | --- | --- | --- | --- |
| claro | `--kf-text` #171717 | `--kf-bg` #FFFFFF | 17.93 | 4.5 ✔ |
| claro | `--kf-text-secondary` #525252 | #FFFFFF | 7.81 | 4.5 ✔ |
| claro | `--kf-text-tertiary` #737373 | #FFFFFF / #FAFAFA | 4.74 / 4.54 | 4.5 ✔ |
| claro | `--kf-on-action` | `--kf-action` | 17.93 | 4.5 ✔ |
| claro | `--kf-accent` #0F766E | #FFFFFF | 5.47 | 4.5 ✔ |
| claro | success / warning / danger / info | su `-subtle` | 4.79 / 6.84 / 5.91 / 6.16 | 4.5 ✔ |
| claro | `--kf-border-input` #8A8A8A | #FFFFFF | 3.45 | 3.0 ✔ (1.4.11) |
| claro | `--kf-focus-ring` | #FFFFFF | 5.47 | 3.0 ✔ |
| oscuro | `--kf-text` #F5F5F5 | `--kf-bg` #0D0D0D | 17.83 | 4.5 ✔ |
| oscuro | `--kf-text-secondary` #A3A3A3 | #0D0D0D | 7.70 | 4.5 ✔ |
| oscuro | `--kf-text-tertiary` #8A8A8A | #0D0D0D / #141414 | 5.63 / 5.34 | 4.5 ✔ |
| oscuro | `--kf-on-action` | `--kf-action` | 17.83 | 4.5 ✔ |
| oscuro | `--kf-accent` #2DD4BF | #0D0D0D | 10.44 | 4.5 ✔ |
| oscuro | `--kf-border-input` #737373 | #0D0D0D | 4.10 | 3.0 ✔ (1.4.11) |
| oscuro | `--kf-focus-ring` | #0D0D0D | 10.44 | 3.0 ✔ |

En oscuro, los colores semánticos (#4ADE80, #FCD34D, #F87171, #60A5FA) se usan sobre tintes translúcidos al 10–12 % de un fondo casi negro. axe-core los validó en las 26 rutas en modo oscuro sin violaciones de contraste; ver [ACCESSIBILITY_REPORT.md](../audit/ACCESSIBILITY_REPORT.md).

`--kf-border` (#E5E5E5 / #303030) es decorativo: separa regiones pero no identifica controles, así que no está sujeto a 1.4.11.
