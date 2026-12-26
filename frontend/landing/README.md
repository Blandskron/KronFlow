# KronFlow Landing (`frontend/landing`)

Landing pública de **KronFlow — Intelligent CRM** (*Smart conversations. Seamless automation.* · Open Source · By **BLANDSKRON**) construida con **Angular 21.2** standalone en modo **Zoneless (`provideZonelessChangeDetection`) + `ChangeDetectionStrategy.OnPush`**, [KronFlow Design System v1](../design-system/DESIGN_SYSTEM.md) neutro (Inter + JetBrains Mono, acento teal), Lighthouse Desktop `100/100/100/100` y `0` violaciones axe WCAG 2.2 AA.

## Alcance funcional

- Rutas públicas `/` y `/politica-privacidad`, con redirección wildcard a `/`.
- Narrativa limitada a capacidades verificadas (`domains/landing/domain/landing-content.ts`, protegida por `landing-content.spec.ts`): hero con captura real de la bandeja, Producto, Cómo funciona, Seguridad, Open source y Contacto. Está pensada para pymes que atienden por WhatsApp y equipos técnicos que buscan un CRM open source, y lleva a dos acciones: crear cuenta y ver el código. El spec rechaza porcentajes, importes y testimonios.
- Capturas del producto en `public/screens/*.webp` (claro/oscuro, 1440 y 800 px), generadas desde la app con datos ficticios.
- Rendimiento: las secciones bajo el pliegue cargan con `@defer (on idle)` y altura reservada, y el hero no se anima para no retrasar el LCP ([mediciones](../../BENCHMARKS.md#interfaz)).
- SEO: canonical, Open Graph/Twitter (`kronflow-og.png`), JSON-LD `SoftwareApplication` + `WebSite`, `robots.txt`, `sitemap.xml` y `llms.txt`.
- Enlaces dinámicos hacia `${appUrl}/login` y `${appUrl}/registrarse`.
- Tema según el sistema operativo (`public/theme-init.js`, antes de Angular) y selector claro/oscuro persistido en `localStorage['theme']` con sincronización de `<meta name="theme-color">`.
- Modal nativo `<dialog>` accesible (`Escape` y gestión de foco) para términos de uso.
- Formulario de contacto reactivo accesible (`aria-invalid`, `aria-describedby`, `role="status"`/`role="alert"`). Usa cookie y token CSRF (`POST /api/v1/contact/messages/` con `X-CSRFToken`). Un reintento sin editar el formulario conserva `submission_id` en memoria hasta recibir confirmación. Recargar la página inicia otro envío.

## Desarrollo local

```sh
npm ci
npm start
```

Disponible en `http://localhost:4200`. Validación y build de producción:

```sh
npm run lint
npm test
npm run build
```

Salida de producción: `dist/landing/browser`.

## Docker

```sh
docker compose --env-file .env.local up --build
```

Nginx endurecido sirve la SPA, en Compose detrás del gateway, con fallback SPA, cabeceras de seguridad, `robots.txt`, `sitemap.xml`, `kronflow-og.png` y healthcheck sobre `/`.

| Build arg | Default Docker | Uso |
| --- | --- | --- |
| `APP_PUBLIC_URL` | `http://localhost:8081` | Base URL para `/login` y `/registrarse` |
| `CONTACT_API_BASE_URL` | `/product` | Base de CSRF y contacto. El gateway solo publica sus dos rutas y las lleva a Operational. |
| `SALES_WHATSAPP_NUMBER` | `""` | Botón flotante de WhatsApp (oculto si está vacío) |
| `LANDING_PUBLIC_URL` | `http://localhost:8080` | URL pública para canonical, Open Graph, `robots.txt`, `sitemap.xml` y `llms.txt` (sustituida en build) |

El stack integrado los rellena con las direcciones del [gateway](../../deploy/README.md#gateway).

## Validación

- `npm run lint`: ESLint + `@angular-eslint/template/accessibility` + comprobación de sincronización del Design System (`npm run ds:sync` tras editar `frontend/design-system`).
- `npm test`: Vitest en modo Zoneless (`14/14` pruebas: landing, contenido verificable, `ContactService`, `LegalModalComponent` y `ThemeService`).
- `npm run build`: bundle de producción con `0` warnings y presupuestos CSS verificados.
- `docker compose --profile visual up --build --abort-on-container-exit`: smoke Playwright en `tests/visual/kronflow-landing.visual.spec.ts`.

## Protocolo y arquitectura

Las fronteras HTTP están en [ARCHITECTURE.md](../../ARCHITECTURE.md). Las reglas agénticas y skills viven en [AGENTS.md](../../AGENTS.md), [.agents/skills/angular-frontend/SKILL.md](../../.agents/skills/angular-frontend/SKILL.md) y [.agents/skills/ui-ux-pro-max/SKILL.md](../../.agents/skills/ui-ux-pro-max/SKILL.md).
