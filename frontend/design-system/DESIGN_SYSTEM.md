# KronFlow Design System v1

Fuente única de verdad visual para `frontend/app` (CRM) y `frontend/landing` (sitio público). Es CSS puro, sin dependencias nuevas: tokens en custom properties, una capa base, componentes por clases y tres piezas Angular compartidas (servicio de tema, su spec y el botón de tema).

| Documento | Contenido |
| --- | --- |
| [DESIGN_TOKENS.md](DESIGN_TOKENS.md) | Tokens en tres niveles, modo claro/oscuro y contraste medido |
| [ATOMIC_DESIGN.md](ATOMIC_DESIGN.md) | Cómo se aplica Atomic Design de forma pragmática |
| [COMPONENT_CATALOG.md](COMPONENT_CATALOG.md) | Inventario de átomos, moléculas, organismos y estados |
| [BRAND_GUIDELINES.md](BRAND_GUIDELINES.md) | Dirección de marca: neutros, logo, voz |
| [UX_UI_GUIDELINES.md](UX_UI_GUIDELINES.md) | Reglas de interfaz, estados funcionales, accesibilidad y movimiento |

## Estructura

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

## Cómo lo consumen las apps

Cada app se construye en su propio contexto Docker (`frontend/app`, `frontend/landing`), así que no puede leer `../design-system` durante el build de la imagen. Por eso el sistema **se copia** dentro de cada app y se versiona allí:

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

Reglas:

- Edita **solo** `frontend/design-system/`; nunca las copias marcadas como `GENERATED`.
- Tras cambiar la fuente, ejecuta `npm run ds:sync` en **ambas** apps y commitea fuente y copias juntas.
- `npm run lint` (y por tanto CI) detecta copias desincronizadas. La comparación normaliza CRLF/LF.

`src/styles.css` de cada app contiene solo `@import './styles/kronflow-ds/index.css';`. Los estilos propios de cada pantalla viven en el CSS del componente y consumen tokens `--kf-*`.

## Tema

- La clase `.dark` en `<html>` activa el modo oscuro.
- `theme-init.js` se carga en `index.html` antes de Angular, lo que la CSP `script-src 'self'` permite. Usa `localStorage['theme']` si existe y, si no, `prefers-color-scheme`.
- `ThemeService.toggle()` persiste `'light'` o `'dark'` en la clave `theme`, que se mantiene por compatibilidad. Mientras el usuario no elige, se sigue al sistema operativo sin persistir nada.
- `meta[name=theme-color]` toma `#ffffff` en claro y `#0d0d0d` en oscuro.

## Principios

1. **Neutro primero.** Cerca del 85 % de la superficie es escala de grises, un 10 % color de marca (teal) y un 5 % color semántico.
2. **Jerarquía por tipografía y espacio**, no por cajas: pocos bordes, sin degradados ni glassmorphism y sombras solo en capas flotantes.
3. **El estado nunca depende solo del color.** Siempre lo acompaña un texto, un icono, un indicador de forma o un subrayado.
4. **Accesible por defecto.** WCAG 2.2 AA en ambos temas, foco visible y soporte de `prefers-reduced-motion` y `forced-colors`.
5. **Sin dependencias.** Solo CSS e iconos Lucide (`@lucide/angular`, ya presentes).
