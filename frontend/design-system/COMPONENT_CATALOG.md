# Catálogo de componentes

El catálogo navegable está en la ruta pública **`/design-system`** de la app CRM (`domains/design-system/features/catalog-page`). Muestra cada pieza en ambos temas con el botón de tema de la cabecera. En desarrollo: `http://localhost:4200/design-system`; en el contenedor: `https://crm.kronflow.localhost:8443/design-system`.

## Fundamentos

Muestras de color semántico, escala tipográfica (11–56 px) y escala de espacio (4/8 px).

## Átomos (`components/atoms.css`)

| Clase | Variantes / notas |
| --- | --- |
| `.btn` | `-primary`, `-secondary`, `-ghost`, `-danger`; tamaños `-sm` (32), por defecto (36), `-lg` (44); `:disabled` y `aria-busy` |
| `.icon-btn` | botón cuadrado de icono; `.bordered`, `.active`. Requiere `aria-label` |
| `.field` | `input`, `select` (chevron propio), `textarea`; `aria-invalid="true"` pinta el borde de error |
| `.badge` | `-neutral`, `-primary`, `-success`, `-info`, `-warning`, `-danger`, `-outline`; el punto de estado es opcional con `.with-dot` |
| `.count` | contador numérico (notificaciones, pestañas) |
| `.avatar` | iniciales sobre fondo neutro |
| `.kbd`, `.mono`, `.link`, `.eyebrow`, `.muted`, `.subtle` | utilidades tipográficas |
| `.app-logo`, `.app-logo-full` | isotipo y logo completo oficiales de 28 px de alto (`/kronflow-mark.svg`, `/kronflow-logo.svg`), con el color de texto del tema |
| `.app-brand` | logo completo con la firma «by Blandskron» en `<small>` |
| `.spinner`, `.skeleton-block`, `.divider` | carga y separación |

## Moléculas (`components/molecules.css`)

| Clase | Uso |
| --- | --- |
| `.page`, `.page-section`, `.container` | contenedores de página (máximo 1440 px) |
| `.stack`, `.cluster`, `.grid-2/3/4` | composición vertical, horizontal y en rejilla |
| `.card`, `.panel` (`.panel-header`, `.panel-body`) | superficies con borde, sin sombra |
| `.form-field`, `.form-label`, `.form-hint`, `.field-error` | campo con etiqueta y ayuda; el error lleva icono «!» además de color |
| `.callout` (`-info/-success/-warning/-danger`) | mensajes en línea con borde lateral semántico |
| `.segmented` | control segmentado (filtros de estado) |
| `.toolbar` | barra de filtros y acciones |
| `.table-wrap`, `.data-table` | tabla con cabecera neutra y fila en hover |
| `.desc-list` | lista de descripción clave/valor |
| `.metric` | cifra con etiqueta |

## Organismos Angular (`frontend/app/src/app/shared/ui`)

| Selector | Entradas / salidas | Notas |
| --- | --- | --- |
| `kronflow-page-header` | `title`, `subtitle`, `eyebrow`; acciones por proyección | `h1` único por página |
| `kronflow-state-view` | `state` (`loading`, `empty`, `error`, `forbidden`, `offline`, `ready`), `title`, `description`, `compact`, `canRetry`, `(retry)` | Carga con `role="status"` y `aria-busy`; error y sin conexión con `role="alert"` y botón «Reintentar». Textos por defecto en español |
| `kronflow-empty-state` | `title`, `description`; acción por proyección | Vacío real; no se muestra si la carga falló |
| `kronflow-alert` | `tone`, `dismissible`, `(dismissed)` | Fondo neutro con borde semántico |
| `kronflow-tabs` | pestañas con indicador subrayado | Navegación por teclado |
| `kronflow-dialog`, `kronflow-legal-modal` | diálogo modal nativo | Foco atrapado por `<dialog>` |
| `kronflow-stat-card` | métrica con tono | |
| `kronflow-skeleton` | marcador de carga | Respeta `prefers-reduced-motion` |
| `kronflow-badge` | variante Angular del badge | |
| `kronflow-toast-container` | avisos efímeros (`ToastService`) | `aria-live` |
| `kronflow-theme-toggle` | alterna claro/oscuro | Copia generada desde el Design System |

## Plantillas (`frontend/app/src/app/layouts`)

| Selector | Descripción |
| --- | --- |
| `kronflow-app-shell` | Sidebar agrupada (Operación, Inteligencia, Canales y crecimiento) con un indicador lateral del elemento activo además del fondo. Incluye barra superior, cajón móvil por debajo de 960 px (se cierra con Escape, el velo o al navegar), aviso sin conexión (`NetworkStatusService`), enlace «Ir al contenido» y pie con perfil, tema y cierre de sesión |
| `kronflow-auth-layout` | Pantalla dividida: formulario a la izquierda y resumen neutro del producto a la derecha (se oculta por debajo de 920 px) |
