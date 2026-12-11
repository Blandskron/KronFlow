# KronFlow Brand Assets

**KronFlow — Intelligent CRM** — *Smart conversations. Seamless automation.* — Open Source · By **BLANDSKRON**

---

## 1. Concepto del Isotipo ("Conversational Intelligence Nexus")

El isotipo de KronFlow combina:
- **Contenedor arquitectónico obsidiana-teal** (`rx="18"`), heredado de la estética técnica de BLANDSKRON.
- **Columna vertebral vertical (`K`)**, que simboliza estabilidad, gobernanza multi-tenant y trazabilidad.
- **Trayectoria conversacional fluida** en gradiente Teal → Verde Esmeralda → Cyan, conectando 3 nodos de automatización inteligente (ingreso conversacional, núcleo RAG/HITL y ejecución en pipeline).

---

## 2. Archivos Incluidos

| Archivo | Uso recomendado |
|---|---|
| [`kronflow-icon.svg`](kronflow-icon.svg) | Favicon (`16×16`–`64×64`), app icon, PWA manifest y sidebar del CRM |
| [`kronflow-icon-monochrome.svg`](kronflow-icon-monochrome.svg) | Watermarks, badges monocromos e íconos con herencia `currentColor` |
| [`kronflow-horizontal-dark.svg`](kronflow-horizontal-dark.svg) | Headers, README y documentación sobre fondos oscuros |
| [`kronflow-horizontal-light.svg`](kronflow-horizontal-light.svg) | Headers y documentación sobre fondos claros |
| [`kronflow-stacked-dark.svg`](kronflow-stacked-dark.svg) | Portadas, presentaciones y vistas centradas sobre fondos oscuros |
| [`kronflow-stacked-light.svg`](kronflow-stacked-light.svg) | Portadas y vistas centradas sobre fondos claros |
| [`kronflow-og-card.svg`](kronflow-og-card.svg) | Tarjeta Open Graph SVG histórica; la landing publica `frontend/landing/public/kronflow-og.png` (1200×630, PNG neutro con el isotipo oficial) |
| [`kronflow-hero-flow.svg`](kronflow-hero-flow.svg) | Diagrama arquitectónico SVG de orquestación conversacional |

Las copias en `frontend/app/public/kronflow-icon.svg` y `frontend/landing/public/kronflow-icon.svg` reflejan exactamente `kronflow-icon.svg` para que cada aplicación compile de forma independiente.

---

## 3. Color

El **logo y el isotipo conservan su gradiente oficial** Teal → Esmeralda → Cyan, que no se modifica.

La **interfaz** (CRM y landing) usa desde el Design System v1 una paleta neutra con el teal como acento (aproximadamente 85 % neutros, 10 % marca y 5 % semánticos), en claro y en oscuro. Los valores, tokens y contrastes medidos están en [frontend/design-system/DESIGN_TOKENS.md](../../frontend/design-system/DESIGN_TOKENS.md) y la dirección de marca en [frontend/design-system/BRAND_GUIDELINES.md](../../frontend/design-system/BRAND_GUIDELINES.md).

| Color de marca | Valor | Uso en la interfaz |
|---|---|---|
| Teal 700 / 400 | `#0F766E` / `#2DD4BF` | Acento (`--kf-accent`) en claro / oscuro: foco, indicador activo, detalles |
| Esmeralda | `#10B981` | Solo en el isotipo |
| Cyan | `#06B6D4` | Solo en el isotipo |

---

## 4. Tipografía

- **Interfaz, cuerpo y titulares:** `Inter` (pesos `400`, `500`, `600`, `700`)
- **Código, identificadores y cifras:** `JetBrains Mono` (pesos `400`, `500`)

`Sora` se retiró en el Design System v1.

---

## 5. Reglas de Uso

1. Mantener un margen de seguridad (*clearspace*) mínimo equivalente al `25%` del ancho del isotipo alrededor de cualquier lockup.
2. No distorsionar proporciones, no rotar el isotipo ni reemplazar el gradiente oficial por colores fuera de la paleta Teal/Esmeralda/Cyan.
3. Usar `kronflow-horizontal-dark.svg` sobre fondos oscuros (`#060D10`–`#102027`) y `kronflow-horizontal-light.svg` sobre fondos claros (`#F1F8F7`–`#FFFFFF`).
