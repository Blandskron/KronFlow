# Roadmap frontend

## Hecho (Ciclos 0–5)

| Ciclo | Entrega | Commit |
| --- | --- | --- |
| 0 | Auditoría técnica y visual, línea base de puertas y Lighthouse | — (ver [FRONTEND_AUDIT.md](FRONTEND_AUDIT.md)) |
| 1 | KronFlow Design System v1 compartido por app y landing | `42cda50` |
| 2 | Rediseño de la landing (narrativa verificada, capturas reales, SEO) | `14491b8` |
| 3 | Capas `layouts/`, `domain/` y `application/` | `2314d54` |
| 4 | Shell, inicio, autenticación y estados de todas las pantallas | `2bbc743` |
| 5 | Validación completa, contraste de inputs, capturas finales y documentación | ver [FINAL_REPORT.md](FINAL_REPORT.md) |

## Siguiente

| Prioridad | Tarea | Motivo |
| --- | --- | --- |
| Alta | Llevar `kronflow-state-view` a las pantallas que aún usan `kronflow-alert` para errores de carga (contactos, leads, métricas, auditoría, privacidad…) | Unificar los estados; hoy ya son correctos, pero tienen formas distintas |
| Alta | Añadir al CI la regresión visual y axe con el arnés `tests/visual/synthetic-api.mjs` (Playwright como devDependency explícita) | Hoy se ejecutan localmente desde un directorio de trabajo fuera del repositorio |
| Media | Más stores de `application/` (bandeja, pipeline) siguiendo `WorkspaceOverviewStore` | Sacar la orquestación de las páginas grandes (`chats-page`, `workflows-page`) |
| Media | Migrar el CSS de las pantallas de alias heredados (`--card`, `--muted-foreground`…) a `--kf-*` y después retirar los alias | Deuda controlada; los alias ya apuntan a la paleta nueva |
| Media | Rediseñar el escaparate estático `index.html` de la raíz con el Design System | Sigue con el estilo teal/glass anterior |
| Baja | Contador real de notificaciones en el shell (`notificationCount` está fijado a 0) | Requiere un endpoint de recuento no verificado en el backend |
| Baja | Evitar descargar la captura oscura de la landing en modo claro (`<picture>` + `media` de esquema) | Ahorro de bytes; hoy se descarga en diferido |
