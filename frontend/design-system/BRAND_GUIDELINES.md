# Guía de marca (interfaz)

Complementa [assets/brand/README.md](../../assets/brand/README.md), que custodia los archivos del logo. **La forma del logo y del isotipo no se modifica.** Son de un solo color: en la interfaz toman el del texto del tema (`.app-logo`, `.app-logo-full`).

## Dirección

KronFlow se presenta como una herramienta de trabajo seria y abierta: interfaz neutra, densa cuando hace falta y silenciosa el resto del tiempo. Las referencias conceptuales son Linear, Vercel, Stripe, Attio, Notion y GitHub, en cuanto a jerarquía tipográfica, contención del color y foco en el contenido. No se copia su interfaz ni su identidad.

| Antes (≤ v0) | Ahora (Design System v1) |
| --- | --- |
| Teal/esmeralda/cian como color dominante | Neutros como base; el teal pasa a ser acento |
| «Floating Glassmorphism», degradados y halos | Superficies planas, bordes de 1 px, sombras solo en capas flotantes |
| Sora + Inter | Inter (texto y titulares) + JetBrains Mono (código y datos) |
| Oscuro por defecto | Sigue al sistema operativo; claro y oscuro de primera clase |

## Proporción de color

- **≈ 85 % neutros:** fondos, texto, bordes y acción primaria (negro en claro, blanco en oscuro).
- **≈ 10 % marca:** el teal (`--kf-accent`) en foco, el indicador de navegación activa, y viñetas. El logo no lleva teal.
- **≈ 5 % semántico:** éxito, aviso, error e información, siempre acompañados de texto o icono.

## Paleta obligatoria

| Rol | Claro | Oscuro |
| --- | --- | --- |
| Fondo / secundario / alterno | #FFFFFF / #FAFAFA / #F5F5F5 | #0D0D0D / #141414 / #1C1C1C |
| Realce | #E5E5E5 | #262626 |
| Bordes | #E5E5E5 | #303030 |
| Texto principal / secundario / terciario | #171717 / #525252 / #737373 | #F5F5F5 / #A3A3A3 / #8A8A8A |
| Acción primaria | negro (#171717) | blanco (#F5F5F5) |

## Tipografía

- **Inter** (400/500/600/700) para todo el texto. Titulares en 600 con `letter-spacing` negativo.
- **JetBrains Mono** (400/500) para identificadores, claves, código, cifras tabulares y *eyebrows*.

## Voz

- Español neutro y directo, en segunda persona («Conecta tu WhatsApp»).
- Solo se afirman capacidades verificadas en el código. Nada de estadísticas, testimonios, precios ni clientes inventados.
- El eslogan en inglés «Smart conversations. Seamless automation.» se mantiene como firma de marca.
- El nombre completo es «KronFlow by Blandskron» y la frase de respaldo, «Un producto open source de Blandskron». «Blandskron» se escribe con mayúscula solo en la inicial.
