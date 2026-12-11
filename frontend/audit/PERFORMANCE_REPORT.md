# Informe de rendimiento

Lighthouse 13 con `chrome-launcher` y Chrome del sistema, sobre builds de producción servidos en local por un servidor estático sin compresión, en el mismo equipo de desarrollo (Windows 11). El perfil móvil usa el *throttling* simulado por defecto; el de escritorio, el preset `desktop`.

> **Advertencia de entorno.** El equipo estaba cargado por otras sesiones y builds. Repetir la **línea base** en las mismas condiciones dio Performance móvil de 98 → 87 → 83 sin cambiar el código. Por eso cada resultado final se compara con una repetición de la línea base hecha en el mismo momento. Todas las cifras son mediciones reales; no se extrapoló nada.

## Landing (`/`)

| Ejecución | Perf | A11y | BP | SEO | LCP | TBT | CLS | FCP |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Base, escritorio | 100 | 100 | 100 | 100 | — | — | — | — |
| **Final, escritorio** | **100** | **100** | **100** | **100** | 0.7 s | 10 ms | 0 | 0.3 s |
| Base, móvil (equipo descargado) | 98 | 100 | 100 | 100 | 0.8 s | 160 ms | 0.049 | — |
| Base, móvil (repetida con carga) | 87 / 83 | 100 | 100 | 100 | 0.8 s | 510 / 700 ms | 0.034 | 0.8 s |
| **Final, móvil (con carga)** | **93** (rango 86–94) | **100** | **100** | **100** | 1.0 s | 300 ms | **0** | 1.0 s |

- Objetivo «Performance 95–100 y 100 en el resto»: **cumplido en escritorio**. En móvil, el resto de categorías está en 100 y Performance en 93. En la misma condición de carga la línea base daba 83–87, pero el objetivo de 95 **no se cumplió de forma consistente en este entorno**. El cuello de botella es el TBT (evaluación de JavaScript bajo CPU simulada 4× más lenta), no el LCP ni el CLS.
- La categoría experimental «agentic-browsing» de Lighthouse pasó de 50 a 75 tras añadir `llms.txt`.

Optimizaciones aplicadas durante el ciclo, con su efecto medido:

| Cambio | Efecto observado (móvil) |
| --- | --- |
| `srcset` 800w/1440w + `preload` de la imagen del hero | LCP 5.3 s → 4.5 s |
| Eliminar el *fade-in* del hero (el LCP real era `p.lead`, retrasado por la animación) | LCP 4.5 s → 1.0 s; Perf 71 → 91–92 |
| `@defer (on idle)` en secciones bajo el pliegue | TBT ~360 → 280–320 ms; Perf 93–94 |
| Marcadores de altura mínima para el contenido diferido | CLS 0.049 → 0 |

## App CRM (`/login`)

| Ejecución | Perf | A11y | BP | SEO | LCP | TBT | CLS |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Base, móvil (equipo descargado) | 98 | 100 | 96 | 63 | — | — | — |
| Base, móvil (repetida con carga) | 86 | 100 | 96 | 63 | 0.9 s | 560 ms | 0 |
| **Final, móvil (con carga)** | **89–92** | **100** | **96** | **63** | 1.1 s | 360–460 ms | **0** |

- **SEO 63 es intencionado:** la app privada usa `noindex`.
- **Best practices 96** se debe a errores de consola por la API real no disponible durante la medición (conexión rechazada en `localhost:8000`).

## Tamaño de bundles (build de producción)

| App | Inicial (bruto) | Inicial (transferido) | Variación |
| --- | --- | --- | --- |
| App, base | 305.32 kB | 85.80 kB | — |
| **App, final** | **321.71 kB** | **88.92 kB** | +16.4 kB brutos / +3.1 kB transferidos (Design System completo, shell, `state-view`, locale es-CL) |
| Landing, base | 262.86 kB | 72.09 kB | — |
| **Landing, final** | **284.22 kB** | **76.19 kB** | +21.4 kB brutos / +4.1 kB transferidos (más contenido, JSON-LD; secciones diferidas) |

Todas las rutas del CRM siguen siendo lazy. Ningún build emite avisos de presupuesto.
