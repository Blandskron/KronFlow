# FINAL_REPORT — `backend/mail` (antes `backend/mail-service`)

Fecha: 2026-12-11. Commit base: `283ff85`. Documentos: [AUDIT](AUDIT.md) · [ENDPOINTS](ENDPOINTS.md) · [INTEGRATIONS](INTEGRATIONS.md) · [ROADMAP](ROADMAP.md) · [TEST_REPORT](TEST_REPORT.md) · [IMPROVEMENTS](IMPROVEMENTS.md).

## 1. Resumen

| Indicador | Valor |
| --- | --- |
| Estado inicial | Envío feliz funcional, 11/11 pruebas. Defectos de integración: claves bloqueadas tras un fallo, `reply_to` del tenant perdido, sin presupuesto de tiempo (60,8 s frente a timeouts de 10–15 s), rechazos reintentados sin fin, configuración incoherente detectada al enviar, límite de tasa evitable |
| Estado final | 19 hallazgos P1/P2/P3 resueltos con pruebas; 3 P3 en **Presentar**; 69/69 pruebas; E2E 23/23 con Redis real; contenedor verificado |
| Endpoints identificados / analizados / probados | 5 / 5 / 5 (más las 4 rutas de documentación FastAPI, revisadas) |
| Endpoints corregidos | 3: `/ready`, `/api/v1/emails/send`, `/api/v1/webhooks/resend`; `/mail` hereda las correcciones del envío |
| Vulnerabilidades corregidas | Ninguna crítica ni alta. Medias/bajas: evasión del límite de tasa con `X-Forwarded-For`, `500` con Bearer no ASCII, IDs de traza sin validar, eco de datos en `422`, cuerpos sin límite, `svix-id` sin validar, memoria sin cota |
| Microservicios relacionados | `auth`, `operational` (worker), Redis, Resend, `frontend/app` (indirecto vía auth), `deploy/` |
| Microservicios modificados | `mail` (código, imagen, pruebas, docs); `auth` (propaga IDs de traza + 1 prueba); `operational` (docstring); Compose (`email.yml`, URL por defecto en `backend.yml`); CI; `.env.example` raíz y de `deploy/` |
| Componentes del frontend modificados | Ninguno: no consume `mail`; el registro ya muestra `SIGNUP_MAIL_UNAVAILABLE` con estado de carga y sin doble envío |
| Renombrado | `mail-service` → `mail` (alias `kronflow-mail`); `mail-service`, `kronflow-mail-service` y `flowkron-mail-service` resuelven hasta 2027-01-31. En este servicio no queda ningún valor `flowkron` emitido; el único es el alias de red heredado. Los demás `flowkron` del monorepo son valores heredados que se aceptan y nunca se emiten (AGENTS.md §2.3), fuera de este alcance |

## 2. Mejoras

- **Funcionales:** los reintentos del outbox vuelven a enviar tras un fallo; las respuestas a correos de campañas y conversaciones llegan a la dirección del tenant; los mensajes que Resend rechaza fallan una vez y no se reintentan para siempre.
- **UX/UI:** sin cambios de interfaz. El usuario que se registra recibe ahora una respuesta veraz en ≤ 8 s en lugar de un `503` por timeout mientras el correo seguía en curso (causa de correos duplicados al reintentar).
- **Rendimiento:** peor caso ante Resend lento 60,8 → 8,0 s. Latencia in-process +0,05 ms p50 (medida, aceptada).
- **Seguridad:** ver §1 y [AUDIT §4](AUDIT.md#4-revisión-de-seguridad-owasp-api-top-10-aplicable).
- **Observabilidad:** auditoría de envíos sin PII, IDs correlacionados con auth, readiness real.

## 3. Pruebas

| Suite | Ejecutadas | OK | Fallidas |
| --- | --- | --- | --- |
| mail pytest | 69 | 69 | 0 |
| mail E2E (Redis real, auth y operational reales) | 23 | 23 | 0 (1 fallo del arnés en la primera ejecución, corregido) |
| auth `manage.py test` | 104 | 104 | 0 |
| operational outbox worker | 7 | 7 | 0 |
| Compose `config` | 3 | 3 | 0 |
| pip-audit / gitleaks | 1 / 3 | sin hallazgos | — |

## 4. Quality Gates

| Gate | Estado | Evidencia |
| --- | --- | --- |
| 1 — Cobertura funcional | **Aprobado** | 5/5 endpoints inventariados, analizados y probados ([ENDPOINTS](ENDPOINTS.md)) |
| 2 — Integraciones | **Aprobado** | Contratos de auth y operational probados con su código real en E2E; sin cambios incompatibles; alias verificados |
| 3 — Frontend | **Aprobado** | Sin consumidores directos; flujo de error de registro revisado en código. Validación en navegador no ejecutada (ver §5) |
| 4 — Seguridad | **Aprobado** | Sin críticas/altas abiertas; gitleaks y pip-audit limpios; permisos en backend |
| 5 — Calidad técnica | **Aprobado** | ruff completo y de CI limpios; sin dependencias nuevas en tiempo de ejecución (se quitaron `pytest`, `pytest-asyncio`, `respx` de la imagen) |
| 6 — Testing | **Aprobado** | Regresión para cada corrección; resultados reproducibles (`pytest`, `scripts/e2e/run_e2e.py`) |
| 7 — Documentación | **Aprobado** | README del servicio, auditoría, CHANGELOG, AGENTS/ARCHITECTURE/README/skills/CI actualizados |

## 5. Riesgos, limitaciones y acciones del operador

- **R1 — acción del operador:** actualizar con `docker compose up --build --wait --remove-orphans`. Sin `--remove-orphans`, el contenedor antiguo `mail-service` sigue en la red con los alias `kronflow-mail-service`/`flowkron-mail-service`, que ahora también tiene el servicio nuevo: las peticiones a esos nombres se repartirían entre ambos.
- **R2 — cambio de comportamiento:** un `reply_to` enviado por un cliente ahora reemplaza el `reply_to` por defecto del remitente (antes `422`). Quien necesite fijarlo debe añadir `"lock_reply_to": true` al remitente en `EMAIL_SENDERS_JSON`.
- **R3 — configuración más estricta:** el servicio no arranca si un cliente autoriza un `sender_key` inexistente, si dos clientes comparten `api_key`, si `RESEND_WEBHOOK_SECRET` no es `whsec_<base64>`, o en `APP_ENV=production` sin `REDIS_URL`. Revisar los `.env` privados antes de actualizar.
- **R4:** `RESEND_TIMEOUT_SECONDS` por defecto baja de 20 a 5 s por intento; un valor mayor en `.env` queda acotado por `RESEND_TOTAL_TIMEOUT_SECONDS` (8 s).
- **Limitaciones:** no se ejecutó el stack completo ni una prueba de navegador (el frontend no se modificó y no consume `mail`); no se llamó a Resend real; el límite de tasa es por réplica; los eventos de rebote no alimentan supresiones (MAIL-20, Presentar).

## 6. Conclusión técnica

El gateway pasa de un camino feliz correcto a un comportamiento predecible ante fallos: cada error tiene un código y un estado HTTP que los dos consumidores interpretan bien (definitivo o reintentable), los reintentos no duplican ni bloquean correos, el tiempo de respuesta queda acotado por debajo de los timeouts de quien llama y el estado sobrevive a reinicios en Redis. Lo pendiente (supresiones por rebote, límite distribuido, retiro de compatibilidad) requiere decisiones de producto o de escalado y queda documentado.
