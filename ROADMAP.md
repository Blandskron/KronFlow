# Roadmap

**El único roadmap de KronFlow.** Todo lo pendiente está aquí: producto, arquitectura, identidad, interfaz y operación. Lo hecho se resume al final y se explica en el [historial de cambios](CHANGELOG.md). Las cifras están en [BENCHMARKS.md](BENCHMARKS.md) y el diseño vigente, en [ARCHITECTURE.md](ARCHITECTURE.md).

**Situación al 26 de diciembre de 2026.** KronIAM 1.1.0 es la única forma de entrar y `backend/auth` ya no existe. Ninguna instalación tiene usuarios reales. Todo ello está en `develop`, sin publicar en `main`.

| Orden | Bloque | Qué permite |
| --- | --- | --- |
| 1 | [Publicar y cerrar Auth](#1-publicar-y-cerrar-auth) | Una versión mayor solo con KronIAM y sin restos |
| 2 | [Antes de la primera persona real](#2-antes-de-la-primera-persona-real) | Abrir KronFlow a clientes |
| 3 | [Evolución del producto](#3-evolución-del-producto) | Canales más robustos y código más fácil de cambiar |
| 4 | [Mejoras menores](#4-mejoras-menores) | Deuda conocida, sin orden entre sí |

**Prioridad:** P0 impide abrir a personas reales, P1 importa y no lo impide, P2 y P3 pueden esperar. **Estado:** `Lista` puede empezar, `Pendiente` espera a otra tarea, `Decisión` espera al propietario.

**Una tarea está terminada** cuando sus pruebas y las de [AGENTS.md](AGENTS.md#5-validación-proporcional-paridad-con-ci) pasan, su reversión está ensayada, el README del servicio está al día y no hay secretos ni datos personales en Git o registros. Entonces se borra de aquí y pasa a [Hecho](#hecho).

## 1. Publicar y cerrar Auth

| ID | Tarea | Prioridad y estado | Qué falta |
| --- | --- | --- | --- |
| R-01 | Publicar la versión mayor sin Auth | P1 · `Decisión` | Promover `develop` a `main` y etiquetarla. **Antes, cambiar los trabajos de CI que `main` exige:** sigue pidiendo `python (backend/auth…)`, que ya no existe y bloquearía el PR. Quitarlo y añadir los de `backend/bff` y `oidc-lab`. Las notas deben decir que una instalación ajena con usuarios no conserva sus accesos |
| F9-05 | Destruir los datos y claves que dejó Auth | P2 · `Decisión` | Schema `auth_`, volúmenes `kronflow-jwt-keys`, `kronflow-jwt-public`, `kronflow-auth-media` y `kronflow-iam-config`, y claves de firma. **Irreversible:** antes, copia final restaurable, comprobar que no hay datos sujetos a retención y aprobación propia. Después, arranque completo sin esos recursos y acta sin datos personales |
| R-02 | Retirar los nombres anteriores | P2 · desde el **31 de enero de 2027** | Cabeceras `X-Flowkron-*` que se aceptan y las que el worker aún emite en webhooks, alias de red heredados, `POST /mail` y `ENABLE_LEGACY_MAIL_ENDPOINT`. Avisar a los receptores de webhooks |

## 2. Antes de la primera persona real

Todas son obligatorias. Orden: F1-03 y F2-04, A-14, F8-01 a F8-03 y, al final, F8-04.

### F1-03 · Dominio definitivo

- **Prioridad y estado:** P0 · `Decisión`. El resto de decisiones [ya está tomado](ARCHITECTURE.md#identidad-con-kroniam).
- **Por qué:** de él salen el issuer y los hosts del gateway. El issuer no se puede cambiar después sin registrar de nuevo cada cliente, y las passkeys dependen del dominio. Hasta entonces se usa `id.kronflow.localhost`.
- **Incluye:** certificado público, puerto 80, y registrar las direcciones de webhook en cada proveedor.

### F2-04 · Copia, restauración y actualización de KronIAM

- **Prioridad y estado:** P0 · `Lista`
- **Alcance:** copia de PostgreSQL y de sus claves, restauración aislada, paso a una versión posterior, rotación de la clave de firma y recuperación del propietario.
- **Riesgos:** la copia y las claves salen sin cifrar: cifrarlas y guardar la clave maestra aparte. Restaurar recupera bajas y claves filtradas: reaplicar las bajas y rotar.
- **Aceptación:** restauración en menos de 4 horas, con el mismo `sub`, los mismos clientes y ninguna sesión anterior válida. Ensayo cronometrado en volumen y base nuevos.

### A-14 · Capacidad y recuperación conjunta

- **Prioridad y estado:** P0 · `Pendiente` de F2-04
- **Alcance:** dos réplicas de Operational, Agent, BFF y worker. Reparto justo entre empresas y cupo por tipo de efecto. Límite de conexiones a PostgreSQL. Copia coordinada de bases, adjuntos, claves y credenciales de WhatsApp, con guía de restauración en orden. Proponer los umbrales de carga, latencia y disponibilidad.
- **Riesgos:** copias tomadas en momentos distintos: definir qué se reconcilia. Una campaña grande retrasa a las demás empresas: medirlo antes de cambiar el reparto.
- **Aceptación:** sin duplicados con dos workers. Las respuestas humanas no se retrasan más de lo acordado. Restauración completa en un equipo limpio, con 24 horas de pérdida y 4 de parada como máximo.

### F8-01 · Seguridad y aislamiento

- **Prioridad y estado:** P0 · `Pendiente` de A-14
- **Alcance:** modelo de amenazas del conjunto: sesión, tokens, vínculo, empresas, revocación, secretos y dependencias. Buscar una revisión externa del recorrido de acceso. Decidir si se concilia con el directorio de KronIAM, que no avisa cuando alguien borra su cuenta.
- **Decisión pendiente:** KronIAM no tiene revisión externa de seguridad. Se aceptó mientras no haya usuarios reales, y hay que decidirlo de nuevo aquí y anotarlo en [RELEASE_READINESS.md](RELEASE_READINESS.md).
- **Aceptación:** ningún hallazgo crítico o alto abierto, ningún cruce entre empresas y retirada de acceso en 60 segundos en todos los casos.

### F8-02 · Rendimiento y disponibilidad

- **Prioridad y estado:** P0 · `Pendiente` de A-14
- **Alcance:** medir con TLS y red la introspección y el contexto de cada petición, la comprobación de cada pestaña cada 20 segundos, el sondeo de WhatsApp (2,5 s) y el de la bandeja (10 s). Decidir con datos si hace falta caché, de 30 segundos como máximo. Añadir las métricas que faltan: espera de introspección, renovaciones, sesiones y consumo del modelo.
- **Riesgos:** KronIAM es una sola réplica con 2 procesos de 8 hilos y puede saturarse.
- **Aceptación:** dentro de los umbrales de A-14. Con KronIAM o Redis caídos, 503 rápido, canales activos y recuperación sin intervención. Resultados en [BENCHMARKS.md](BENCHMARKS.md).

### F8-03 · Regresión funcional y accesibilidad

- **Prioridad y estado:** P0 · `Lista`
- **Alcance:** recorrido por rol de bandeja, contactos, oportunidades, propuestas, campañas, consentimiento, WhatsApp, webhooks y correo. Cuenta nueva, contraseña olvidada, factor perdido y acceso con Google, con el SMTP de KronIAM. Teclado y lector de pantalla también en las páginas de KronIAM, que no declara conformidad WCAG.
- **Incluye:** llevar a la CI el smoke de Playwright y axe, que hoy se ejecutan a mano con `tests/visual/`.
- **Aceptación:** suites completas sin exclusiones nuevas, cero infracciones de axe en el CRM y recorrido de acceso anotado.

### F8-04 · Ensayo general

- **Prioridad y estado:** P0 · `Pendiente` de F2-04 y F8-01 a F8-03
- **Alcance:** instalar desde cero, actualizar, volver a la versión anterior y actualizar de nuevo, con datos sintéticos y una caída de KronIAM a mitad. Lo ejecuta otra persona siguiendo la guía.
- **Aceptación:** cero diferencias de permisos, cero datos perdidos, tiempos dentro de los límites de A-14 y aprobación escrita del propietario.

### Homologación con proveedores reales

Todo se ha probado con simulaciones. Falta cada cuenta autorizada (`FK-14` en [RELEASE_READINESS.md](RELEASE_READINESS.md)): WhatsApp con un número de prueba, Resend con su webhook, Groq, Google, Meta, Shopify, HubSpot, un servidor MCP y, después de resolver OPS-P3-01 y OPS-P3-02, Mercado Pago y Twilio. También un PostgreSQL gestionado, donde el operador no es superusuario, y `arm64`.

## 3. Evolución del producto

### A-09 · Límites internos de Operational

- **Prioridad y estado:** P1 · `Lista`
- **Alcance:** ordenar el servicio por dominios sin cambiar rutas, tablas ni comportamiento. Escribir las dependencias permitidas y comprobarlas en la CI. Separar el arranque de schemas de las utilidades que usan muchos módulos. Cambiar `HTTPException` por errores de dominio, empezando por lo que ejecuta el worker.
- **Aceptación:** la CI rechaza una dependencia no permitida, el worker no depende de FastAPI y OpenAPI es idéntico. Un dominio por cambio.

### A-11 · Webchat durable

- **Prioridad y estado:** P1 · `Lista`
- **Por qué:** el visitante espera 8 segundos en la misma petición y el modelo puede tardar 60. Recibe una respuesta de reserva mientras el modelo sigue trabajando.
- **Alcance:** aceptar el mensaje, generar la respuesta en el worker con cupo propio y entregarla por la consulta de mensajes existente. Generalizar la cola de turnos de WhatsApp de forma aditiva. Conservar el modo actual para los widgets instalados.
- **Aceptación:** un modelo lento no bloquea la petición ni produce respuesta doble. La toma humana detiene la automática.

### A-12 · Baileys como adaptador

- **Prioridad y estado:** P1 · `Pendiente` de A-11
- **Alcance:** que Operational decida consentimiento y textos (`ACEPTO`, `BAJA`), el worker tome los turnos y llame a Agent, y Baileys solo conecte, envíe y dé recibos. Retirar su credencial en Agent y las rutas de laboratorio sin consumidor.
- **Riesgos:** dos consumidores del mismo turno: selector por empresa y vaciar la cola antes de cambiar.
- **Aceptación:** Baileys no conoce la dirección de Agent, no hace falta otro QR y una `BAJA` bloquea también lo ya generado.

### F7-03 · Agentes, MCP e integraciones con KronIAM

- **Prioridad y estado:** P2 · `Lista`
- **Alcance:** comparar las cuentas de servicio y agentes que KronIAM publica desde 1.1.0 con las credenciales propias de Tool Hub y MCP, y decidir si se adoptan. No cambia el producto.

## 4. Mejoras menores

Los identificadores vienen de las auditorías de diciembre de 2026 y siguen citados en las pruebas. Comprobadas en el código el 26 de diciembre de 2026. «Decidir» indica que falta una decisión de producto.

| ID | Servicio | Mejora | Prioridad |
| --- | --- | --- | --- |
| OPS-P2-08 | Operational | El WebSocket de voz consulta la base de forma síncrona y bloquea a los demás mientras espera | P2 |
| OPS-P2-09 | Operational | Paginar los listados por entidad: traspasos entre agentes, eventos de pedido, trazas e incidentes | P2 |
| OPS-P2-10 | Operational | Decidir si producción arranca con `WORKER_ALLOW_STUB_DISPATCH=false`. Con `true`, una conexión de prueba registra envíos simulados | P2 |
| OPS-P3-01 | Operational | Mercado Pago: estado e importe salen de un cuerpo sin firmar. Consultar el pago en su API y validar la hora de la firma. **Obligatoria antes de cobrar** | P1 |
| OPS-P3-02 | Operational | Twilio: la firma aceptada es propia. Implementar la real (`X-Twilio-Signature`) antes de usar voz | P2 |
| OPS-P3-03 | Operational | Seis importaciones sin uso (`ruff --select F401`) | P3 |
| OPS-P3-04 | Operational | Comprobar el origen del webchat también en la petición previa de CORS. Hoy solo la rechaza la ruta | P3 |
| OPS-P3-06 | Operational y CRM | Los avisos del compilador de flujos llegan en inglés | P3 |
| AGT-P3-01 | Agent | Un reintento del canal puede duplicar la propuesta de traspaso a una persona | P3 |
| AGT-P3-02 | Agent | Renombrar las variables `AGENT_CORE_*` y el valor `agent-core` guardado en propuestas, aceptando ambos | P3 |
| AGT-P3-04 | Agent | Las rutas de conversación llevan su identificador en la dirección | P3 |
| BLY-P3-01 | Baileys | La memoria de envíos repetidos se pierde al reiniciar. El outbox ya evita repetir a ciegas | P3 |
| BLY-P3-02 | Baileys | Añadir una comprobación de disponibilidad, además de la de vida | P3 |
| BLY-P3-05 | Baileys | Pasar de la versión preliminar de la librería Baileys a la estable `7.x` | P2 |
| MAIL-21 | Mail | El límite de envíos es de cada réplica. Pasarlo a Redis si hay más de una | P3 |
| FE-01 | CRM | Unificar los errores de carga: varias pantallas aún usan `kronflow-alert` en lugar de `kronflow-state-view` | P2 |
| FE-02 | CRM | Sacar la orquestación de las páginas grandes, como `chats-page` y `workflows-page`, a stores de `application/` | P2 |
| FE-03 | CRM y landing | Cambiar los nombres de estilo heredados (`--card`, `--muted-foreground`…) por `--kf-*` y retirarlos | P2 |
| FE-04 | CRM | El contador de notificaciones está fijo en 0: necesita un recuento en Operational | P3 |
| FE-05 | CRM | Botón para suspender a una persona del equipo. La API ya lo admite | P3 |
| OBS-01 | Todos | Nada recoge las métricas ni avisa. Compose marca un worker parado como `unhealthy`, pero no lo reinicia | P2 |
| DEP-01 | CRM y landing | Revisar la excepción de `tar` en `check-dev-audit.mjs`, que caduca el 31 de enero de 2027 | P2 |

**Sin planificar:** mensajes multimedia y grupos de WhatsApp, roles a medida.

## Límites conocidos y aceptados

- Cerrar la sesión desde KronIAM no cierra la del CRM hasta que caduca su token. Suspender a la persona sí la cierra, en menos de 60 segundos.
- KronIAM y Baileys son de una sola réplica.
- Quien tenga la credencial de Baileys puede elegir la empresa. API y worker comparten credencial y rol de base de datos.
- El tráfico va sin cifrar dentro de las redes de Compose, y la red de salida no restringe destinos.
- Un corte brusco de Redis puede perder el último minuto de cambios, y no hay tope de memoria.
- Un rebote de correo solo se relaciona con campañas y conversaciones.

**Solicitudes para KronIAM**, sin bloquear nada: aviso de baja o suspensión, `auth_time` y `acr` en la introspección, imagen firmada con procedencia y resultado de conformidad de la versión publicada.

## Hecho

El detalle de cada tarea, con sus pruebas y mediciones, se conserva en el [roadmap anterior](https://github.com/Blandskron/KronFlow/blob/2014d8983d37340486fe0e7140271a65d74cc47a/ARCHITECTURE.md#roadmap-de-evolución). Las auditorías por servicio y de interfaz están en ese mismo punto de la historia.

| Bloque | Tareas | Terminado |
| --- | --- | --- |
| Auditorías de los servicios y Design System | Hallazgos graves de cada servicio, rediseño de CRM y landing | v2.0.0, 11 de diciembre de 2026 |
| Cimientos | A-01 a A-04, F1-01, F1-02, F2-01, F2-03, F4-04, F7-02 | 22 de diciembre |
| Entrada única | A-05 a A-07, F2-02 | 23 de diciembre |
| Sesión e identidad | A-08, F3-01 a F3-05, F7-01 | 24 de diciembre |
| Dominio en Operational | A-10, F4-03, F5-01 a F5-05, F6-04 | 24 de diciembre |
| Interfaces | A-13, F6-01 a F6-03 | 24 de diciembre |
| Corte y retirada del código de Auth | F9-02 a F9-04 | 26 de diciembre |
| No necesarias sin usuarios reales | F4-01, F4-02, F9-01 | — |
