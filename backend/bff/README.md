# KronFlow BFF (`backend/bff`)

Sesión del navegador para KronIAM (FastAPI). El CRM solo recibe una cookie opaca `HttpOnly`: los tokens quedan cifrados en Redis y cada uno se envía únicamente a la API para la que se emitió. No tiene base de datos, reglas de negocio ni código de Operational.

> **Desactivado por defecto.** Auth sigue siendo la única autoridad del CRM. La entrada con KronIAM está probada con datos sintéticos y se activará en F9-02 del [roadmap](../../ARCHITECTURE.md#fases-y-tareas).

```text
navegador ─ cookie ─> gateway ─ /bff/ ─> bff ─ token de cada API ─> operational, agent
                                          ├─ código y renovación ─> KronIAM
                                          └─ sesiones cifradas ───> Redis DB 3 (kronflow:bff:*)
```

## Rutas

| Método | Ruta | Uso | Errores propios |
| --- | --- | --- | --- |
| GET | `/bff/health` | Proceso vivo y Redis disponible | `503 IDENTITY_UNAVAILABLE` |
| GET | `/bff/login?return_to=/app/...` | Redirige a KronIAM con PKCE, `state` y `nonce`. Con `again=true`, KronIAM vuelve a pedir contraseña y código | Vuelve a `/login?identity=limited` o `unavailable` |
| GET | `/bff/callback` | Canjea el código, comprueba a la persona en Operational y crea la sesión | Vuelve a `/login?identity=failed`, `denied` o `unavailable` |
| GET | `/bff/session` | Persona, tenants y token CSRF. `204` sin sesión | `401 SESSION_ENDED` |
| GET | `/bff/session/watch` | Espera 20 segundos, vuelve a comprobar a la persona en KronIAM y en Operational y responde lo mismo que `/bff/session`. No cuenta como actividad | `401 SESSION_ENDED`, `503 IDENTITY_UNAVAILABLE` |
| POST | `/bff/tenant` | `{"tenant_id": 1}`. Guarda el tenant elegido | `403 TENANT_DENIED` |
| POST | `/bff/logout` | `{"everywhere": false}`. Cierra esta sesión o todas y revoca sus tokens | — |
| GET, POST, PUT, PATCH, DELETE | `/bff/api/{operational\|agent}/{ruta}` | Reenvía a `/api/v1/{ruta}` de esa API. Exige `X-Tenant-ID` | `403 COMPANY_REQUIRED`, `TENANT_REQUIRED` o `SECOND_FACTOR_REQUIRED`, `400 INVALID_PATH`, `413 BODY_TOO_LARGE`, `502 API_REJECTED`, `503 API_UNAVAILABLE` |

- Toda escritura necesita el origen del CRM y la cabecera `X-KronFlow-CSRF` de `/bff/session`. Si no, `403 ORIGIN_DENIED` o `CSRF_FAILED`.
- Los errores propios usan `{"success": false, "code", "message", "details"}`. Las respuestas de las API pasan sin cambios.
- El permiso lo decide siempre la API. El BFF no lo concede ni lo adelanta.
- **Persona sin empresa:** entra con una sesión limitada (`tenant: null`, `onboarding_required: true`). Ninguna llamada a las API sale con ella: solo puede ver ese aviso y salir. Crear la empresa y aceptar una invitación llegan con F5-01 y F5-02.
- **Límite de entradas:** 30 por minuto y dirección, común a todas las réplicas. No afecta a las sesiones abiertas.
- **Acceso retirado:** cada petición pregunta a Operational antes de reenviarse. El CRM mantiene abierta `/bff/session/watch` y las respuestas largas se comprueban cada 20 segundos. Si la persona pierde el acceso, o cambian su rol o su plan, la respuesta en curso se corta. Cerrar la sesión en la página de KronIAM no retira los tokens ya emitidos: para eso está «cerrar en todos los dispositivos» del CRM.
- **Segundo factor:** quien puede gestionar la empresa, el equipo, las personas o los roles necesita haber entrado con él. El BFF firma cómo y cuándo entró la persona en `X-KronFlow-Sign-In`, atado a ese token, y solo Operational lo verifica. El gateway borra esa cabecera si llega de fuera.

## Configuración

No arranca si falta un valor. Cada variable puede venir de un archivo con su nombre en minúsculas dentro de `KRONFLOW_SETTINGS_DIR`.

| Variable | Uso |
| --- | --- |
| `BFF_PUBLIC_ORIGIN` | Origen del CRM, sin ruta. Registrar en KronIAM `<origen>/bff/callback` y `<origen>/login` como retorno de salida |
| `BFF_ISSUER` | Dirección pública de KronIAM. HTTPS, o HTTP solo en loopback. Sin barra final, como las siguientes |
| `BFF_INTERNAL_ISSUER_URL` | Opcional: por dónde llama este servicio a KronIAM. El navegador siempre va a la pública |
| `BFF_ORGANIZATION` | Identificador (UUID) de la única organización de KronIAM que puede entrar. No decide la empresa ni los permisos |
| `BFF_CONTEXT_URL`, `BFF_OPERATIONAL_URL`, `BFF_AGENT_URL` | HTTPS o loopback |
| `BFF_PRIVATE_HOSTS` | Nombres de una red privada, separados por comas y sin espacios, a los que también puede llamar por HTTP. Nunca direcciones IP ni nombres con dominio |
| `BFF_CONTEXT_TOKEN` | Credencial hacia Operational, que la conoce como `BFF_CALLER_TOKEN`. En Compose la genera `init` |
| `BFF_OPERATIONAL_*`, `BFF_AGENT_*` | `RESOURCE`, `CLIENT_ID` y `CLIENT_SECRET` del cliente web de cada aplicación. Distintos entre sí y de los clientes de introspección |
| `BFF_REDIS_URL` | Redis 6.2 o posterior, con una base propia. En Compose la genera `init` |
| `BFF_SESSION_KEYS` | Claves Fernet separadas por comas. La primera cifra y las demás solo descifran. En Compose la genera `init` |
| `BFF_IDLE_SECONDS`, `BFF_SESSION_SECONDS` | Inactividad, 3600 por defecto. Duración máxima, 28800 |
| `BFF_LOGIN_RATE_PER_MINUTE` | Entradas por minuto y dirección, 30 por defecto |
| `BFF_TRUSTED_PROXY_COUNT` | Proxies de confianza delante del servicio, para saber la dirección del cliente. `0` por defecto, `1` en Compose |

## Compose

1. Entrar en la consola de KronIAM y abrir su organización. Copiar en `.env` el identificador que aparece en la dirección, `/console/organizations/<uuid>/`: `KRONIAM_ORGANIZATION=<uuid>`. Sin él, el servicio no arranca.
2. `COMPOSE_PROFILES=bff` en `.env` arranca el servicio y abre `/bff/` en el gateway. Sin ella la ruta responde `404`.
3. Para mostrar «Continuar con KronIAM», construir además el CRM con `BFF_PUBLIC_PATH=/bff`.

Compose ya le da KronIAM, las dos API, sus [dos clientes](../../deploy/README.md#clientes-de-kronflow) y la credencial hacia Operational. **Con esto se entra, pero solo con la sesión limitada:** las API de Compose siguen aceptando únicamente a Auth, y ninguna persona de KronIAM tiene empresa hasta F5-01 y F5-02. El recorrido completo se prueba en su [laboratorio](../../deploy/README.md#sesión-del-navegador-de-la-tarea-23).

- **Rotar la clave de sesión:** en el archivo `bff_session_keys` del volumen `kronflow-bff-config`, poner la nueva delante, una coma y la anterior. Reiniciar `bff` y retirar la anterior pasadas ocho horas.
- **Desactivar:** vaciar `COMPOSE_PROFILES`, ejecutar `docker compose rm -sf bff` y `docker compose up --wait`. Las sesiones de Auth no cambian. Las claves `kronflow:bff:*` caducan solas.

## Desarrollo y pruebas

```powershell
pip install -r requirements-dev.txt
python -m unittest discover -s tests
uvicorn --factory app.main:create_app --port 8003 --no-access-log
```

Las 46 pruebas usan un KronIAM y un Redis simulados. El smoke estándar arranca la imagen con su usuario real de Redis y su credencial.

Las direcciones de retorno llevan códigos: ningún proxy debe registrarlas. El gateway no escribe direcciones ni consultas.
