# Mediciones

**La única hoja de mediciones de KronFlow.** Son cifras reales de cada fecha, tomadas en un portátil de desarrollo con Windows 11 y Docker, casi siempre con otras cargas. **Sirven para comparar antes y después, no como objetivo ni como promesa de producción.**

**Al medir de nuevo:** sustituye la cifra, cambia la fecha y anota lo que haga distinta la prueba. No se añaden copias por fecha: la anterior queda en Git. Lo que falta por medir está en [F8-02 y A-14](ROADMAP.md#2-antes-de-la-primera-persona-real).

## Mensajes y agente

**Un mensaje de WhatsApp**, 19 seguidos con el modelo local, sin errores · 22 de diciembre de 2026.

| Paso | Mediana | Máximo |
| --- | --- | --- |
| Turno completo en Agent | 65 ms | 206 ms |
| Admitir el mensaje (`turns/enqueue`) | 49 ms | 141 ms |
| Reclamar el turno (`turns/next`) | 36 ms | 112 ms |
| Autorizar el envío (`begin-send`) | 34 ms | 94 ms |
| Guardar la respuesta (`prepare`) | 28 ms | 53 ms |
| Consultar consentimiento | 13 ms | 39 ms |

**Simulador del CRM**, sin modelo externo, 150 llamadas por versión e intercaladas · diciembre de 2026. La mejora viene de compartir el cliente HTTP.

| Versión | p50 | p95 | p99 |
| --- | --- | --- | --- |
| Antes | 213,9 ms | 320,0 ms | 432,9 ms |
| Después | 126,2 ms | 195,3 ms | 260,4 ms |

## Correo

Proveedor simulado, 2.000 envíos en cuatro rondas · diciembre de 2026.

| Medición | Antes | Después |
| --- | --- | --- |
| Envío dentro del proceso, p50 / p95 / p99 | 1,0 / 2,6 / 3,2 ms | 1,1 / 2,7 / 3,4 ms |
| Resend acepta la conexión y no responde | 60,8 s | **8,0 s** |

## Acceso y empresas

| Medición | Resultado | Fecha |
| --- | --- | --- |
| Retirar un acceso, peor de 24 casos con KronIAM real. Límite: 60 s | **33,7 s** | 26 de diciembre |
| Reinicio de Operational al rotar su secreto en KronIAM | 7,9 s | 23 de diciembre |
| Consultar los permisos de una persona, con 1.000 empresas y 10.000 personas | 10 ms de mediana | 22 de diciembre |
| Cambiar un rol, con el mismo volumen | 27 ms de mediana | 22 de diciembre |
| Quitar un permiso a un rol en una empresa de 5.000 personas | 0,5 s | 22 de diciembre |

## Límites y caídas

| Medición | Resultado | Fecha |
| --- | --- | --- |
| 700 peticiones de un cliente a dos réplicas. Cuota de 600 por minuto | 601 admitidas y 99 rechazadas. Otro cliente a la vez, sin rechazos | 23 de diciembre |
| 50 peticiones con Redis caído | 4,1 s en total. Antes, 19,5 s | 23 de diciembre |
| Worker colgado hasta marcarse `unhealthy` | 42 s | 22 de diciembre |
| Gateway, tras cambiar la IP de un servicio | Se recupera en 3 s | 23 de diciembre |
| Actualizar una instalación con datos | 47 s. Volver a la anterior, 43 s | 23 de diciembre |
| Primer arranque completo, con las imágenes ya construidas | 106 s el estándar y 56 s la demo | 26 de diciembre |

## Interfaz

**Lighthouse** 13, builds de producción servidos en local sin compresión · 11 de diciembre de 2026.

| Página | Rendimiento | Accesibilidad | Buenas prácticas | SEO | LCP | TBT | CLS |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Landing, escritorio | 100 | 100 | 100 | 100 | 0,7 s | 10 ms | 0 |
| Landing, móvil | 93 (86 a 94) | 100 | 100 | 100 | 1,0 s | 300 ms | 0 |
| CRM `/login`, móvil | 89 a 92 | 100 | 96 | 63 | 1,1 s | 360 a 460 ms | 0 |

- **El objetivo de 95 en móvil no se cumple de forma constante** en este equipo: sin cambiar el código, la misma página dio entre 98 y 83 según la carga. Lo limita la ejecución de JavaScript.
- El SEO del CRM es bajo a propósito: usa `noindex`. Sus buenas prácticas bajan porque la API no estaba disponible.

**Descarga inicial**, build de producción · 26 de diciembre de 2026.

| App | Sin comprimir | Transferida |
| --- | --- | --- |
| CRM | 323,13 kB | 89,93 kB |
| Landing | 284,78 kB | 76,29 kB |

**Accesibilidad**, WCAG 2.2 AA · 11 de diciembre de 2026.

| Comprobación | Resultado |
| --- | --- |
| axe en 26 pantallas y 2 temas (52 análisis) | 0 infracciones |
| De 320 a 2560 px, 11 pantallas y 2 temas (154 casos) | 0 desbordamientos |
| Contraste por token | [Cumple AA en ambos temas](frontend/design-system/DESIGN_SYSTEM.md#contraste-medido) |

Sin pruebas con lectores de pantalla reales, que están en [F8-03](ROADMAP.md#f8-03--regresión-funcional-y-accesibilidad). Las pantallas usan los datos ficticios de `frontend/app/tests/visual/synthetic-api.mjs`.
