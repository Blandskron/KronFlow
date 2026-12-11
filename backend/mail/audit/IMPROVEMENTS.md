# IMPROVEMENTS — `backend/mail`

## 1. Mejoras aplicadas

| Área | Mejora | Beneficio | Archivos |
| --- | --- | --- | --- |
| Integridad | Idempotencia en dos fases (bloqueo 60 s → resultado 24 h), liberación compare-and-delete al fallar, huella del contenido, lectura de registros previos | Reintentos que funcionan; sin envíos duplicados ni respuestas de otro mensaje; actualización sin perder estado | `app/idempotency.py`, `app/service.py` |
| Integración | `reply_to` del remitente como valor por defecto, `lock_reply_to` opcional | Las respuestas a campañas y conversaciones llegan al tenant | `app/service.py`, `app/config.py` |
| Disponibilidad | Presupuesto total de 8 s, timeout por intento 5 s, `Retry-After` dentro del presupuesto, pool httpx | Peor caso 60,8 → 8,0 s, por debajo de los timeouts de auth y del worker | `app/resend_provider.py` |
| Contrato | Errores de dominio con un único mapeo HTTP alineado con la política de reintentos del worker; `duplicate` en la respuesta; OpenAPI con todos los códigos | Los consumidores distinguen definitivo/reintentable; sin cambios incompatibles | `app/errors.py`, `app/main.py`, `app/models.py` |
| Configuración | Validación cruzada al arrancar con mensajes que nombran la variable y nunca el valor; `production` exige Redis | Fallos de despliegue visibles al arrancar | `app/config.py` |
| Seguridad | Límite por cliente (sin IP falsificable), comparación de credenciales en bytes, IDs de traza validados, `422` sin eco, límite de cuerpo 1 MiB, subject sin control, webhook robusto, imagen sin confianza en proxies | Cierra MAIL-06…11 | `app/security.py`, `app/rate_limit.py`, `app/main.py`, `app/models.py`, `app/webhooks.py`, `Dockerfile` |
| Observabilidad | Logs de auditoría de envíos y webhooks sin PII; `X-Correlation-ID`; auth propaga sus IDs; `/ready` comprueba Redis | Diagnóstico de punta a punta | `app/main.py`, `backend/auth/apps/shared/email_backend.py` |
| Operación | `exec uvicorn` (PID 1), apagado ordenado, healthcheck explícito en Compose, `requirements-dev.txt` | Imagen más pequeña sin herramientas de prueba; paradas limpias | `Dockerfile`, `deploy/compose/email.yml`, `requirements*.txt`, CI |
| Mantenibilidad | Fusión de `senders.py`, eliminación de código muerto, modelos compartidos, `LegacyMailRequest.to_send_request` | ruff limpio | `app/*` |
| Pruebas | 11 → 69 pruebas; arnés E2E reproducible con Redis real y Resend simulado por HTTPS | Evidencia más allá de mocks | `tests/*`, `scripts/e2e/*` |
| Nombres | `backend/mail`, servicio `mail`, título OpenAPI «KronFlow Mail», loggers `kronflow.mail.*` | Consistencia con el resto del monorepo | ver [FINAL_REPORT](FINAL_REPORT.md) |

## 2. Métricas

Ver [TEST_REPORT.md §3](TEST_REPORT.md#3-rendimiento-antesdespués-medido). No se declaran mejoras de latencia in-process: el p50 sube ~0,05 ms. La mejora medible es el peor caso ante un proveedor lento (−87 %).

## 3. Propuestas (Presentar)

### MAIL-20 — Rebotes y quejas hacia supresiones

Hoy el webhook verifica y registra `email.bounced`/`email.complained`, pero `operational` no se entera y puede seguir enviando campañas a direcciones que rebotan (riesgo de reputación del dominio).

Propuesta: al aceptar un evento de rebote permanente o queja, `mail` lo reenvía a una ruta interna nueva de operational (`POST /internal/email-events`, `X-Internal-Token`) con `message_id` y tipo; operational resuelve el tenant buscando `provider_message_id` en `campaign_recipients`/`messages` y registra la supresión con su flujo existente de `contact_suppressions`. Requiere decidir: qué eventos suprimen (rebote duro, queja), si `mail` debe persistir el evento cuando operational no responde (cola en Redis) y cómo exponerlo en el CRM. No se implementó porque cambia el modelo de datos de operational y una política de negocio.

### MAIL-21 — Límite de tasa compartido

El límite vive en memoria por réplica. Con una sola réplica (Compose actual) es suficiente; si se escala horizontalmente, mover la ventana a Redis (`INCR` + `EXPIRE` por cliente/remitente).

### MAIL-22 — Retiro de compatibilidad

Tras 2027-01-31: quitar `/mail`, `LegacyMailRequest`, `ENABLE_LEGACY_MAIL_ENDPOINT` y los alias `mail-service`, `kronflow-mail-service`, `flowkron-mail-service`, previa verificación de que ningún `.env` privado ni consumidor externo los usa.

### Otras oportunidades

- Métricas (`/metrics` Prometheus: envíos por código, latencia de Resend) cuando el monorepo adopte un stack de métricas común.
- Exponer el webhook en el despliegue de referencia mediante el proxy HTTPS del frontend, una vez exista MAIL-20 que le dé utilidad.
