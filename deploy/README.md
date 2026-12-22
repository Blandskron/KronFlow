# KronFlow Deployment (`deploy/`)

El [Compose raíz](../compose.yaml) (`kronflow-stack`) incluye este directorio. Ejecuta `docker compose up --build --wait` desde la raíz del repositorio para levantar `auth`, `operational`, `agent`, `app`, `landing`, `postgres`, `redis`, `mail` y `baileys`. Para el entorno demo con el superusuario inicial de BLANDSKRON y contexto de ejemplo, usa `docker compose -f compose.demo.yaml up --build --wait`. Consulta [la guía raíz](../README.md) y [el historial de migración](../CHANGELOG.md).

## Ensayo de fase 0 de KronIAM

Usar una exportación limpia de Git y un proyecto Docker nuevo para cada ensayo. No copiar archivos locales privados. [Inventario y criterios](../ARCHITECTURE.md#roadmap-de-migración-a-kroniam).

Desde la raíz de esa exportación, con Python 3.12 y las dependencias de Auth, ejecutar `python deploy/bootstrap/iam_baseline.py`. El ensayo compara [la referencia](bootstrap/iam_baseline.json) con las rutas DRF, el hash del esquema y los modelos cargados. Usa SQLite en memoria y claves de prueba temporales. Solo usar `--record` para una actualización deliberada tras revisar cambios de contrato y versiones de dependencias. Ejecutar además `python -m unittest discover -s tests -p test_operational_restore.py -v` en backend/operational con las dependencias de desarrollo y KRONFLOW_TEST_POSTGRES_BIN apuntando al directorio de binarios de PostgreSQL, como usuario sin privilegios.

El perfil [kroniam-lab](compose/kroniam-lab.yml) es independiente del stack. En PowerShell, con el puerto 8090 libre y desde una exportación sin configuración privada, ejecutar

```powershell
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

Usar una contraseña sintética interactiva. Seguir la [guía de copia y restauración de dev1](https://github.com/Blandskron/KronIAM/blob/f597ed6/docs/guias/copia.md) con el servicio anterior, contraseña de copia independiente, volumen destino nuevo y la misma imagen por digest. Detener el origen antes de iniciar el destino. Comparar ID de instancia, disponibilidad y rechazo de segunda inicialización. Para revertir, detener el destino y ejecutar `docker compose @lab down`. Se conserva el volumen original para recuperación. No vincular este servicio con usuarios ni clientes reales.

## Ensayo de corte administrativo

Ejecutar [admin_cutover_smoke.py](bootstrap/admin_cutover_smoke.py) desde una exportación limpia de Git en un contenedor descartable sin acceso a red externa. La imagen local de pruebas debe incluir Python 3.12, las dependencias de Auth y Operational, redis-server y los binarios PostgreSQL en PATH. Ejecutar con un usuario sin privilegios, `--init --rm --network none --tmpfs /tmp:rw,mode=1777` y la exportación montada en solo lectura en /repo. Desde /repo ejecutar `python -B deploy/bootstrap/admin_cutover_smoke.py` con aserciones activas. No montar configuración, datos ni claves reales.

El script crea dos clústeres PostgreSQL independientes, un Redis local, claves temporales y un proceso privado de Operational. Comprueba el flujo DRF, la pérdida de una respuesta después de preparar la escritura, el delta inverso y la retirada de las barreras. Simula el envío de la invitación y la provisión de runtime al activar un plan. No cambia los stacks estándar ni demo. [Secuencia del piloto](../backend/auth/README.md#piloto-administrativo-de-la-tarea-12).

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
