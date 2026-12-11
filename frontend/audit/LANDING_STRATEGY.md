# Estrategia de la landing

## Objetivo

Explicar en menos de un minuto qué hace KronFlow y llevar a dos acciones: **crear cuenta** y **ver el código**. La audiencia son pymes que atienden clientes por WhatsApp y equipos técnicos que evalúan un CRM open source autoalojable.

## Narrativa

| Sección | Mensaje | Evidencia en el producto |
| --- | --- | --- |
| Hero | «Smart conversations. Seamless automation.» Bandeja compartida + agente IA con contexto + control humano | Captura real de la bandeja (claro/oscuro) |
| Producto (`#producto`) | Conversaciones; contexto empresarial; oportunidades | Toma humana con CAS, WhatsApp por QR y webchat, consentimiento; documentos versionados y simulador sin efectos; revisiones y rollback de agentes; pipeline por moneda |
| Cómo funciona (`#como-funciona`) | 4 pasos: conectar canal → cargar contexto → revisar propuestas → medir | Propuestas IA aprobadas por una persona y ejecutadas una sola vez; vista previa de audiencias de campaña |
| Seguridad (`#seguridad`) | Garantías técnicas verificables | Aislamiento por schema, JWT RS256 con revocación, códigos de recuperación MFA, auditoría encadenada por hash, exportación/borrado/retención de privacidad, outbox durable, permisos en servidor |
| Open source (`#open-source`) | Apache-2.0, autoalojable con Docker Compose | `git clone` + `docker compose up`, enlace al repositorio |
| Contacto (`#contacto`) | Formulario existente sin cambios de contrato | Mismos controles, ids y validaciones |

Regla de veracidad: el contenido vive en `domains/landing/domain/landing-content.ts` y `landing-content.spec.ts` falla si aparecen porcentajes, importes, monedas o testimonios. No hay precios, clientes ni cifras inventadas.

## Capturas

Las imágenes del producto (`public/screens/*.webp`, 1440×900 y 800×500, en claro y oscuro) se generan desde la app real con el arnés sintético: datos ficticios, ningún dato personal real. Al final del Ciclo 5 se regeneraron con el diseño definitivo de la app. La imagen oscura solo se muestra con `.dark`.

## SEO

- `title`, `description`, `canonical` y `robots index,follow`.
- Open Graph y Twitter Card con `kronflow-og.png` (1200×630, isotipo oficial sin modificar).
- JSON-LD `@graph` con `SoftwareApplication` (licencia Apache-2.0, `codeRepository`, autor BLANDSKRON) y `WebSite`.
- `robots.txt` con `Sitemap`, `sitemap.xml` (`/` y `/politica-privacidad`) y `llms.txt`.
- **URL pública configurable.** Los fuentes usan `http://localhost:8080` y el `Dockerfile` la sustituye por el *build arg* `LANDING_PUBLIC_URL` (expuesto en `docker-compose.yml`, `deploy/compose/frontend.yml` y `.env.example`).

## Movimiento y rendimiento

- Aparición suave al hacer scroll con `animation-timeline: view()`, solo bajo `prefers-reduced-motion: no-preference`. Sin animación en el hero, para no retrasar el LCP.
- `@defer (on idle)` para las secciones bajo el pliegue, con marcadores de altura mínima (CLS 0).
- Resultados en [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md).
