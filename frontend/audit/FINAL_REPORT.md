# Informe final — evolución del frontend de KronFlow

Alcance: `frontend/landing`, `frontend/app` y el nuevo `frontend/design-system`. Angular 21.2 Zoneless con `OnPush`, sin cambios de versión, sin Zone.js y sin dependencias de runtime nuevas. El backend, los contratos de API y la CSP no se tocaron.

## Resultado por ciclo

| Ciclo | Entrega | Evidencia |
| --- | --- | --- |
| 0. Auditoría | Inventario de 23 rutas, hallazgos visuales, de contenido, UX y arquitectura; línea base de puertas y Lighthouse | [FRONTEND_AUDIT.md](FRONTEND_AUDIT.md) |
| 1. Design System | Tokens en 3 niveles con modo claro/oscuro, base accesible, átomos y moléculas CSS, organismos Angular, catálogo vivo `/design-system`, sincronización con comprobación en `lint` | [DESIGN_SYSTEM.md](../design-system/DESIGN_SYSTEM.md) |
| 2. Landing | Narrativa limitada a capacidades verificadas, capturas reales con datos ficticios, SEO completo, movimiento discreto con `prefers-reduced-motion` | [LANDING_STRATEGY.md](LANDING_STRATEGY.md) |
| 3. Arquitectura | `layouts/`, `domain/` y `application/` (store de signals con resultados parciales) | [FRONTEND_ARCHITECTURE.md](FRONTEND_ARCHITECTURE.md) |
| 4. Pantallas | Shell (sidebar agrupada, cajón móvil, aviso sin conexión), inicio con datos reales, autenticación neutra, estados de carga, vacío, error, permiso y sin conexión; fechas en español | Capturas en `docs/screenshots/` |
| 5. Validación | Puertas, Playwright, axe, Lighthouse, anchos de 320 a 2560 px y ambos temas; capturas de la landing con la app final | [TEST_REPORT.md](TEST_REPORT.md) · [ACCESSIBILITY_REPORT.md](ACCESSIBILITY_REPORT.md) · [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md) |

## Puertas de calidad (clasificadas)

| Puerta | App | Landing | Estado |
| --- | --- | --- | --- |
| `npm ci` | exit 0 | exit 0 | ✅ Cumple |
| `npm run lint` | exit 0 | exit 0 | ✅ Cumple |
| `npm test` | 59/59 | 14/14 | ✅ Cumple |
| `npm run build` | sin avisos | sin avisos | ✅ Cumple |
| `npm audit --omit=dev --audit-level=high` | 0 | 0 | ✅ Cumple |
| Smoke Playwright | 13/13 (base 12/13) | 1/1 | ✅ Cumple |
| axe WCAG 2.2 AA (52 análisis) | 0 violaciones | 0 violaciones | ✅ Cumple |
| Contraste AA por token, ambos temas | medido | medido | ✅ Cumple |
| 320–2560 px, ambos temas | 0 desbordamientos | 0 desbordamientos | ✅ Cumple |
| Lighthouse landing, escritorio | — | 100/100/100/100 | ✅ Cumple |
| Lighthouse landing, móvil | — | Perf 93 (86–94), resto 100 | ⚠️ Parcial: objetivo 95 no consistente en este equipo cargado (base repetida: 83–87) |
| Lighthouse app `/login`, móvil | Perf 89–92, A11y 100, BP 96, SEO 63 | — | ℹ️ SEO 63 por `noindex` intencional; BP 96 por la API no disponible durante la medición |
| Compose `config --quiet` | — | — | ✅ Cumple (raíz, demo, landing) |
| `gitleaks` | — | — | ⏭️ No ejecutado en local (lo cubre CI); sin secretos añadidos |

## Defectos reales encontrados y corregidos

1. **La landing mostraba una estadística inventada («RAG 98 %»).** Se eliminó y un spec bloquea su reaparición.
2. **`extractHttpErrorMessage` podía mostrar HTML crudo** de proxies o servidores.
3. **Estados vacíos mostrados tras fallos de carga** en 6 pantallas.
4. **Fechas en inglés** por falta de `LOCALE_ID`.
5. **Bordes de campo bajo 3:1** (WCAG 1.4.11) en ambos temas.
6. **El error de Contactos no se anunciaba** (`role="alert"`).
7. **Desbordamiento a 320 px** en Agentes.
8. **`AuthService.displayName` fallaba** si `/auth/me` llegaba sin `profile`.

Defectos del backend: no se encontró ninguno que requiriera documentarse; no se modificó el backend.

## Restricciones respetadas

- Angular 21.2, Zoneless y `OnPush`; sin dependencias de runtime nuevas. Las herramientas de QA (Playwright, axe, Lighthouse) se ejecutaron fuera del repositorio.
- CSP sin cambios, claves `localStorage` preservadas y sin llamadas a `/internal/*` ni `schema_name` desde Angular.
- Logo e isotipo sin modificar.
- Sin funcionalidades, testimonios, estadísticas ni precios inventados. Los datos de capturas y pruebas son ficticios (`@example.test`, `+56 9 0000 xxxx`).
- Trabajo en `main`, con commits por ciclo y **sin push**.

## Pendiente

Ver [ROADMAP.md](ROADMAP.md): unificar los errores que aún usan `kronflow-alert`, llevar la regresión visual y axe al CI, añadir más stores de `application/`, retirar los alias CSS heredados y rediseñar el `index.html` estático de la raíz.
