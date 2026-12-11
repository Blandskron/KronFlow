# INTEGRATIONS — `backend/mail`

## 1. Mapa

```mermaid
flowchart LR
  subgraph browser[Navegador]
    APP[frontend/app · signup, verificación, recuperación]
  end
  subgraph net[kronflow-network]
    AUTH[auth · EmailGatewayBackend]
    WORKER[operational-worker · StdlibOutboxTransport]
    MAIL[mail :8000]
    REDIS[(Redis DB 1)]
  end
  RESEND[Resend API HTTPS]
  APP -- HTTPS JWT/público --> AUTH
  AUTH -- "POST /api/v1/emails/send · Bearer · X-Request-ID" --> MAIL
  WORKER -- "POST /api/v1/emails/send · Bearer" --> MAIL
  MAIL -- "idempotencia / dedup" --> REDIS
  MAIL -- "POST /emails · Idempotency-Key" --> RESEND
  RESEND -. "webhook Svix (requiere proxy HTTPS)" .-> MAIL
```

El frontend nunca llama a `mail`: los fallos de correo le llegan a través de auth (`503 SIGNUP_MAIL_UNAVAILABLE` en el registro).

## 2. Contratos por consumidor

| Consumidor | Código | Payload | Reacción a errores |
| --- | --- | --- | --- |
| `auth` | `backend/auth/apps/shared/email_backend.py` | `sender_key=MAIL_SENDER_KEY`, `to`, `subject`, `text`/`html`, `reply_to` opcional, `idempotency_key=kronflow-<uuid4>`; timeout `EMAIL_TIMEOUT` (10 s); sin redirecciones; ahora con `X-Request-ID`/`X-Correlation-ID` | Cualquier no-2xx o `success != true` → `EmailGatewayError`; el registro responde `503 SIGNUP_MAIL_UNAVAILABLE`; verificación/recuperación devuelven `False` y lo registran |
| `operational-worker` | `backend/operational/app/services/outbox_dispatcher.py` | `sender_key=MAIL_SENDER_KEY`, `to=[destino]`, `subject` sin CR/LF ≤ 240, `text`, `html` opcional, `reply_to=conn.sender_address`, `idempotency_key` estable por trabajo (`outbox:<job>:<sha>` si no cumple el patrón); timeout 15 s | `2xx` completa; `4xx` salvo 408/409/429 o redirección → fallo definitivo; resto (incluido timeout) → reintento con la misma clave |

Contrato verificado con `test_consumer_contracts_are_accepted_by_the_request_model` y en E2E con el código real de ambos consumidores.

## 3. Semántica de reintentos de extremo a extremo

| Situación | Antes | Ahora |
| --- | --- | --- |
| Resend caído en un envío del worker | `502`, la clave quedaba bloqueada → reintentos con `409` hasta 24 h | `502`, clave liberada → el siguiente reintento envía; Resend deduplica la misma `Idempotency-Key` |
| Resend rechaza el mensaje (`422`) | `502` → reintento sin fin | `422 PROVIDER_REQUEST_REJECTED` → fallo definitivo del trabajo |
| Clave de Resend inválida (`401`) | `502` | `503 PROVIDER_AUTH_FAILED` → reintento tras corregir la configuración |
| Resend lento / colgado | hasta 60,8 s; auth (10 s) y worker (15 s) abandonaban antes de la respuesta | máximo 8 s → el llamador siempre recibe el resultado |
| Redis caído | `500` sin código | `503 STORE_UNAVAILABLE` (reintentable) y `/ready` en `503` |
| Duplicado en curso | `409` | `409` con `Retry-After: 2`; si el primero termina en ≤ 0,5 s se devuelve su resultado con `duplicate: true` |
| Misma clave, otro contenido | `200` con el resultado anterior | `422 IDEMPOTENCY_KEY_REUSED` |

## 4. Secuencia de un envío del worker

```mermaid
sequenceDiagram
  participant W as operational-worker
  participant M as mail
  participant R as Redis DB 1
  participant S as Resend
  W->>M: POST /api/v1/emails/send (Bearer, idempotency_key)
  M->>M: autenticar, autorizar sender_key, límite por cliente
  M->>R: SET NX processing (60 s) + huella del contenido
  alt clave nueva
    M->>S: POST /emails (Idempotency-Key cliente:clave, ≤ 8 s)
    alt aceptado
      M->>R: SET completed (24 h)
      M-->>W: 200 {message_id, duplicate:false}
    else fallo
      M->>R: compare-and-delete de la reserva
      M-->>W: 422 definitivo / 502·503 reintentable
    end
  else clave existente
    M-->>W: 200 duplicate:true · 409 en curso · 422 reutilizada
  end
```

## 5. Infraestructura y configuración

| Elemento | Valor |
| --- | --- |
| Servicio Compose | `mail` (`deploy/compose/email.yml`), sin puertos publicados, healthcheck `/health` |
| Alias de red | `kronflow-mail`; heredados hasta 2027-01-31: `mail-service`, `kronflow-mail-service`, `flowkron-mail-service` (verificados con `getent hosts`) |
| URL de los consumidores | `MAIL_GATEWAY_URL` por defecto `http://mail:8000` (`.env.example`, `deploy/compose/backend.yml`); `deploy/.env.example` usa `http://kronflow-mail:8000` |
| Redis | `redis://redis:6379/1`; claves `email-gateway:*` conservadas para no perder estado al actualizar |
| Entorno | `MAIL_APP_ENV` (nuevo, por defecto `development`) → `APP_ENV` del contenedor |
| CI | `.github/workflows/validate.yml`: matriz `backend/mail` con `requirements-dev.txt`, ruff, pytest y pip-audit |

## 6. Resiliencia aplicada

- Reintentos con *backoff* exponencial y *jitter* solo para `429/5xx`/red, respetando `Retry-After` si cabe en el presupuesto.
- Presupuesto total por envío y timeout por intento; pool de conexiones httpx compartido.
- Sin *circuit breaker*: con un único proveedor, el presupuesto de 8 s y el reintento durable del outbox ya acotan el impacto; añadirlo no aportaría un camino alternativo.
- Sin llamadas circulares: `mail` no llama a ningún servicio interno.
