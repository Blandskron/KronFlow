# Auditoría frontend — estado inicial (Ciclo 0)

Línea base: commit `23dd01b` (antes del Design System), Angular 21.2 Zoneless con `OnPush` en ambas apps. Las capturas del estado inicial se tomaron con Playwright y Chrome del sistema, a 1440 px en claro y oscuro y a 375 px, y no se versionan. Las métricas de la línea base están en [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md) y [TEST_REPORT.md](TEST_REPORT.md).

## Puertas de calidad en la línea base

| App | lint | test | build | bundle inicial | audit (prod, high) |
| --- | --- | --- | --- | --- | --- |
| `frontend/app` | 0 errores | 49/49 | OK | 305.32 kB (85.80 kB transferidos) | 0 vulnerabilidades |
| `frontend/landing` | 0 errores | 11/11 | OK | 262.86 kB (72.09 kB transferidos) | 0 vulnerabilidades |

## Hallazgos

### Visual y marca

| # | Hallazgo | Severidad | Resolución |
| --- | --- | --- | --- |
| V1 | Paleta dominada por teal/cian, glassmorphism, halos y degradados. Aspecto de plantilla, lejos de la dirección neutra pedida | Alta | Design System v1 neutro ([DESIGN_SYSTEM.md](../design-system/DESIGN_SYSTEM.md)) |
| V2 | Tokens duplicados y divergentes entre app y landing (`src/styles/{tokens,reset,primitives}.css` en cada una) | Alta | Fuente única en `frontend/design-system` + sincronización comprobada en `lint` |
| V3 | `class="dark"` fijo en `index.html`: sin modo claro real ni respeto a la preferencia del sistema | Media | `theme-init.js` + `ThemeService` (sistema → preferencia guardada) |
| V4 | Tres familias tipográficas (Sora, Inter, JetBrains Mono) | Baja | Inter + JetBrains Mono |
| V5 | El auth-layout repetía el bloque de marca en cada página de autenticación y conservaba el panel «glass» | Media | Auth-layout neutro; marca única en la cabecera |

### Contenido y veracidad

| # | Hallazgo | Severidad | Resolución |
| --- | --- | --- | --- |
| C1 | La landing mostraba una cifra no verificable («RAG 98 %») | Alta | Eliminada; el texto se limita a capacidades verificadas (`landing-content.ts` + spec que prohíbe %/$/testimonios) |
| C2 | Sin `robots.txt`, `sitemap.xml`, Open Graph completo ni datos estructurados | Media | SEO completo (ver [LANDING_STRATEGY.md](LANDING_STRATEGY.md)) |

### UX y estados

| # | Hallazgo | Severidad | Resolución |
| --- | --- | --- | --- |
| U1 | `extractHttpErrorMessage` podía mostrar cuerpos HTML crudos (páginas de error de proxy) | Alta | Descarta cuerpos HTML; nuevo `classifyHttpError()` |
| U2 | Sin estados unificados de carga, error, permiso ni conexión; cada pantalla lo resolvía a su manera | Media | `kronflow-state-view` + `ViewState` |
| U3 | Varias pantallas mostraban «Sin datos» cuando la carga había fallado (403/503) | Media | Corregido en 6 pantallas |
| U4 | `DatePipe` sin `LOCALE_ID`: fechas en inglés («Dec 10, 2026», «12:26 PM») en una interfaz en español | Media | `LOCALE_ID = 'es-CL'` |
| U5 | Sin aviso de conexión perdida | Baja | `NetworkStatusService` + aviso en el shell |
| U6 | Navegación de 11 elementos sin agrupar; inicio con 4 tarjetas de acceso sin datos | Media | Sidebar agrupada; inicio con métricas reales y pendientes |
| U7 | Desbordamiento horizontal a 320 px en Agentes (un `fieldset` con `min-content`) | Baja | `min-width: 0` |

### Arquitectura

| # | Hallazgo | Resolución |
| --- | --- | --- |
| A1 | Layouts dentro de dominios (`dashboard/features/dashboard-shell`, `auth/features/auth-layout`) | Movidos a `src/app/layouts/` (alias `@layouts/*`) |
| A2 | Modelos de contactos y campañas definidos dentro de servicios `data-access` | Extraídos a `domains/<x>/domain/` (reexportados por compatibilidad) |
| A3 | Sin capa `application/` | `WorkspaceOverviewStore` (signals) como patrón inicial |

### Seguridad

No se encontraron regresiones. La CSP de nginx no se modificó. `theme-init.js` es un script propio (`script-src 'self'`) y el JSON-LD (`application/ld+json`) no se ejecuta. Las claves `localStorage` (`kronflow.*`, `theme`) se conservan.

### Documentación

`README.md` (raíz), `assets/brand/README.md` e `index.html` describían la dirección «Teal/Esmeralda/Cyan · Floating Glassmorphism» con Sora. Se actualizaron los README; el escaparate estático `index.html` de la raíz queda pendiente en el [ROADMAP.md](ROADMAP.md).

## Inventario inicial de pantallas (app)

Autenticación: login, registro, recuperación, restablecimiento y confirmación de correo. Onboarding: empresa y agente. CRM: inicio, bandeja, contactos (lista, ficha, alta), leads (lista, ficha), pipeline, automatizaciones, propuestas IA, campañas, WhatsApp, contexto empresarial, agentes, herramientas, métricas, notificaciones, configuración, auditoría y privacidad. 23 rutas en total, más `/design-system` añadida en el Ciclo 1.
