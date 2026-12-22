# KronFlow Deployment (`deploy/`)

El [Compose raíz](../compose.yaml) (`kronflow-stack`) incluye este directorio. Ejecuta `docker compose up --build --wait` desde la raíz del repositorio para levantar `auth`, `operational`, `agent`, `app`, `landing`, `postgres`, `redis`, `mail` y `baileys`. Para el entorno demo con el superusuario inicial de BLANDSKRON y contexto de ejemplo, usa `docker compose -f compose.demo.yaml up --build --wait`. Consulta [la guía raíz](../README.md) y [el historial de migración](../CHANGELOG.md).

## Ensayo de fase 0 de KronIAM

Usar una exportación limpia de Git y un proyecto Docker nuevo para cada ensayo. No copiar archivos locales privados. [Inventario y criterios](../ARCHITECTURE.md#roadmap-de-migración-a-kroniam).

Desde la raíz de esa exportación, con Python 3.12 y las dependencias de Auth, ejecutar `python deploy/bootstrap/iam_baseline.py`. El ensayo compara [la referencia](bootstrap/iam_baseline.json) con las rutas DRF, el hash del esquema y los modelos cargados. Usa SQLite en memoria y claves de prueba temporales. Solo usar `--record` para una actualización deliberada tras revisar cambios de contrato y versiones de dependencias. Ejecutar además `python -m unittest discover -s tests -p test_operational_restore.py -v` en backend/operational con las dependencias de desarrollo y KRONFLOW_TEST_POSTGRES_BIN apuntando al directorio de binarios de PostgreSQL, como usuario sin privilegios.

El perfil [kroniam-lab](compose/kroniam-lab.yml) es independiente del stack. En PowerShell, con el puerto 8090 libre y desde una exportación sin configuración privada, ejecutar

```powershell
docker pull blandskron/kroniam:0.5.0.dev2
$project = "kfiam-" + [guid]::NewGuid().ToString("N")
$lab = @("-f", "deploy/compose/kroniam-lab.yml", "--profile", "kroniam-lab", "-p", $project)
docker compose @lab config --quiet
docker compose @lab up --wait
docker compose @lab exec kroniam kroniam create_owner --email owner@example.com
docker compose @lab restart kroniam
docker compose @lab up --wait
foreach ($probe in "live","ready") {
    (Invoke-WebRequest "http://127.0.0.1:8090/health/$probe").StatusCode
}
```

Usar una contraseña sintética interactiva. Seguir la [guía de copia y restauración de dev2](https://github.com/Blandskron/KronIAM/blob/809e197b176a1c383aded2004f37e571d493ba46/docs/guias/copia.md) con el servicio anterior, contraseña de copia independiente, volumen destino nuevo y la misma imagen por digest. Detener el origen antes de iniciar el destino. Comparar ID de instancia, disponibilidad y rechazo de segunda inicialización. Para revertir, detener el destino y ejecutar `docker compose @lab down`. Se conserva el volumen original para recuperación. No vincular este servicio con usuarios ni clientes reales.

## Ensayo de corte administrativo

Ejecutar [admin_cutover_smoke.py](bootstrap/admin_cutover_smoke.py) desde una exportación limpia de Git en un contenedor descartable sin acceso a red externa. La imagen local de pruebas debe incluir Python 3.12, las dependencias de Auth y Operational, redis-server y los binarios PostgreSQL en PATH. Ejecutar con un usuario sin privilegios, `--init --rm --network none --tmpfs /tmp:rw,mode=1777` y la exportación montada en solo lectura en /repo. Desde /repo ejecutar `python -B deploy/bootstrap/admin_cutover_smoke.py` con aserciones activas. No montar configuración, datos ni claves reales.

El script crea tres clústeres PostgreSQL independientes para identidad, administración y runtime, un Redis local, claves temporales y dos procesos de Operational en loopback. Comprueba el flujo DRF, la pérdida de una respuesta después de preparar la escritura, el delta inverso y la retirada de las barreras. Simula el envío de la invitación. La tarea 13 ejercita por HTTP la provisión del plan y la repetición de la rotación. [Secuencia del piloto](../backend/auth/README.md#piloto-administrativo-de-la-tarea-12).

Para un laboratorio vacío, Compose propaga `TENANT_LIFECYCLE_ENABLED` a Auth, Operational y su worker. El valor predeterminado es false. Mantener los tres sincronizados y aislar las rutas internas de la red pública. La siembra requiere además el override demo y la solicitud del bootstrap local. Para ensayar exclusivamente con datos sintéticos la purga, inyectar un secreto efímero independiente `TENANT_LIFECYCLE_PURGE_TOKEN` solo en Auth y la API Operational mediante un override privado externo. El stack base no lo proporciona. Consultar [pausa y reversión](../backend/operational/README.md#ciclo-de-vida-de-tenants).

## Módulos Compose

- `compose/bootstrap.yml`: servicio `init` que genera y preserva credenciales por volumen (`/bootstrap/*`).
- `compose/infrastructure.yml`: servicios `postgres` (PostgreSQL 18) y `redis` (Redis 7) sobre `kronflow-network`.
- `compose/backend.yml`: construye `auth`, `operational`, `operational-worker` y `agent` desde `../../backend/*` y comparte la clave pública JWT por volumen read-only.
- `compose/frontend.yml`: construye `landing` y `app` desde `../../frontend/*`.
- `compose/email.yml`: ejecuta `mail` sobre `kronflow-network` compartiendo Redis DB 1.
- `compose/whatsapp.yml`: ejecuta [baileys](../backend/baileys/README.md) en la red interna; las sesiones vinculadas persisten en `baileys-lab-sessions`.
- `.env.example`: overrides opcionales equivalentes a los de la raíz.

## Validación y seguridad

```sh
docker compose --env-file .env.example config --quiet
docker compose -f compose.demo.yaml --env-file .env.example config --quiet
```

- **Smoke E2E descartable:** `docker compose -f compose.yaml -p kronflow-smoke up --build --wait --wait-timeout 180 && python deploy/bootstrap/smoke.py kronflow-smoke --standard` (y repetir con `compose.demo.yaml` sin `--standard`; desmontar con `docker compose ... -p kronflow-smoke down`).
- **Actualizar un stack existente tras los renombrados (`auth-service` → `auth`, `operational-service` → `operational`):** usa `docker compose up --build --wait --remove-orphans`; sin `--remove-orphans` los contenedores con el nombre anterior siguen corriendo y retienen los puertos 8000/8001. Antes de actualizar, copia los adjuntos privados del contenedor anterior (`/app/.kronflow_attachments`) al volumen `kronflow-operational-attachments`, que ahora comparten `operational` y `operational-worker`.
- **Restauración de backups y tombstones (`FK-15` / `PRV-028`):** tras cualquier `pg_restore`, ejecuta `python backend/operational/scripts/reapply_erasure_tombstones.py` para reaplicar `public.privacy_erasure_tombstones` y garantizar cero resurrección de PII suprimida.
- **Seguridad:** nunca ejecutes `docker compose config` sin `--quiet` en logs compartidos (puede exponer secretos), nunca montes la clave privada JWT en `operational` o `agent`, y recuerda que los defaults incluidos están pensados para desarrollo en loopback. Antes de producción revisa [RELEASE_READINESS.md](../RELEASE_READINESS.md), [AGENTS.md](../AGENTS.md) y [.agents/skills/compose-deploy-and-ci/SKILL.md](../.agents/skills/compose-deploy-and-ci/SKILL.md).

## Traslado de contacto

Piloto de la tarea 14 para un máximo de 500 mensajes y dentro de los límites HTTP de la instalación. No ejecutar sobre datos reales sin autorización y respaldo. Configurar el mismo CONTACT_MODE en Auth, API y worker. Proporcionar CONTACT_INTERNAL_TOKEN independiente por un gestor de secretos a Auth y API. Usar red privada o TLS para el servicio remoto. Para ensayos sin correo real dejar CONTACT_NOTIFY_TO vacío.

1. Mantener auth por defecto. En Compose raíz la landing se compila con CONTACT_API_BASE_URL=/product. El proxy conserva Host y reemplaza X-Forwarded-For. Con TRUSTED_PROXY_COUNT=0 el límite se comparte por IP del proxy. Solo confiar en cabeceras si se impide el acceso directo al backend y se conoce la cadena completa.
2. Drenar notificaciones, detener entradas, tareas de retención y escritores antiguos. Reiniciar los tres procesos en paused. Ejecutar en Auth `python manage.py contact_cutover product`. Bajo bloqueo se compara cada campo incluyendo fecha, ID, estado y consentimiento antes de retirar las filas originales. El traslado íntegro incluye el delta final.
3. Con igualdad verificada reiniciar en product. Comprobar recepción, exportación y borrado con datos sintéticos. Ante fallo mantener la pausa, cotejar ambos destinos y confirmar cuál conserva las filas antes de reanudar. No hay transacción distribuida ni combinación automática de conjuntos distintos.
4. Para revertir, drenar, pausar y ejecutar `python manage.py contact_cutover auth`. Se restaura el conjunto vigente, se ajusta la secuencia y se confirma la copia antes de limpiar Operational. Reiniciar en auth y reconstruir la landing con CONTACT_API_BASE_URL apuntando al origen anterior. No restaurar una copia anterior a una baja ni repetir solicitudes en tránsito.

Ejecutar `python -B deploy/bootstrap/admin_cutover_smoke.py --contact` en el mismo laboratorio aislado de la tarea 13. El script crea registros sintéticos, comprueba el corte por HTTP y revierte con el estado posterior a las bajas.

## Piloto de privacidad de producto

En una exportación limpia y el entorno aislado del ensayo administrativo, ejecutar `python -B deploy/bootstrap/admin_cutover_smoke.py --privacy`. Requiere las dependencias de ambos servicios, PostgreSQL 17, Redis y un contenedor sin red externa. El ensayo separa las bases de identidad, administración y producto. Usa almacenamiento temporal de medios y no necesita KronIAM.

1. Usar bases y medios descartables. Configurar PRODUCT_PRIVACY_TOKEN con el mismo secreto exclusivo en Auth y la API Operational mediante el gestor de secretos, distinto del token interno. Limitar las rutas internas a red privada y usar TLS fuera del host. Configurar PRODUCT_MEDIA_ORIGIN para reconstruir enlaces al revertir.
2. Mantener PRODUCT_PRIVACY_MODE=auth por defecto. Para ensayar detener entradas, escritores, administración y retención. Bloquear la publicación directa de /media/profiles/ en el servidor de medios durante el piloto. Guardar por separado las bajas confirmadas y copias coherentes de datos y archivos. Reiniciar la fachada en paused. Esta bandera no sustituye el drenaje de procesos.
3. En Auth ejecutar `python manage.py privacy_cutover product`. Verificar conteo, huellas y paridad. Ante errores mantener la pausa y conciliar. Solo tras verificar, reiniciar en product. Probar exportación propia, permisos de equipo, avatar y auditoría cruzada. La copia local se mantiene para compatibilidad durante la transición.
4. Para restaurar, aislar primero el destino. Recuperar las bajas de Auth y el diario product_erasures desde una fuente posterior a la copia. Conservar identificadores y volver a aplicar las revocaciones de Auth antes de reabrir. Para revertir las lecturas ejecutar en paused `python manage.py privacy_cutover auth`, comprobar los archivos reconstruidos y las bajas, y solo entonces volver a auth. Si se perdió el diario o aparecen usuarios activos con bajas no levantar el servicio.

El laboratorio de KronIAM usa su propio volumen iam-dev2-data. No reutilizar volúmenes de dev1. La imagen de desarrollo es independiente de PRODUCT_PRIVACY_MODE. Para comprobar el contrato tras la inicialización consultar `http://localhost:8090/.well-known/openid-configuration` y el jwks_uri anunciado. No configurar este issuer en las APIs del CRM.
