# Backup and Restore Runbook

Create a PostgreSQL backup:

```powershell
.\scripts\backup.ps1
```

Include consistent snapshots of MongoDB, Qdrant and MinIO volumes (the script briefly stops those storage services):

```powershell
.\scripts\backup.ps1 -IncludeStorageVolumes
```

Restore only during a maintenance window. The restore command requires an explicit destructive-operation switch and accepts only a backup path inside the workspace:

```powershell
.\scripts\restore.ps1 -BackupPath .\backups\YYYYMMDD-HHMMSS -ConfirmRestore
```

After restore, run `docker compose run --rm backend alembic upgrade head`, verify `/health/ready`, compare tenant/document/position counts with the backup manifest, open one stored document, and execute a read-only company snapshot. Production backups should be copied to encrypted storage outside the Docker host and tested with a quarterly restore drill.

## Produccion personal (Linux / Oracle VM)

**Obsoleto, no usar:** `scripts/backup.sh`, `scripts/restore.sh` y
`scripts/verify-backup-restore.sh` son flujos legacy de volumen MinIO y hoy
terminan con error explicito ANTES de tocar nada; no respaldan ni restauran
Garage (ver `docs/MINIO_RETIREMENT.md`). Lo que sigue en esta seccion es el
formato del flujo antiguo, conservado solo como referencia.

Estado real de los pilares de backup (a 18-nov-2026):

- `scripts/ops/pg-daily-backup.sh` (Postgres diario con restauracion estricta
  verificada, mas abajo): evidencia recuperada por el Piloto el 18-nov-2026:
  restauracion estricta aislada de un dump de 2,6 GiB con 188 tablas,
  terminada a las 05:06:19. Que SHA concreto tiene instalado el job de la VM
  no esta verificado desde este repo.
- `scripts/mongo-backup.sh` (Mongo Atlas cifrado, seccion propia mas abajo):
  instalacion actual en la VM desconocida, pendiente de verificar.
- `scripts/ops/qdrant-snapshot.sh` (snapshot de Qdrant por coleccion via API
  loopback, con retencion): script y tests entregados en este repo, NO
  instalado en el cron de la VM y no corrido contra un Qdrant real. Hasta
  instalarlo no hay backup programado de Qdrant. El drill del 26-sep citado
  en la cabecera del script es afirmacion del autor, sin verificar de forma
  independiente; la ruta de restore existe en el repo
  (`data-engine/scripts/restore/restore_qdrant.py`).
- Backup de Garage: `scripts/ops/garage-backup.sh` codifica el pilar en el
  repo sobre el backup verificado por objeto
  (`backup_minio.py --no-enable-versioning`, credenciales solo por entorno,
  marca `garage-<ts>.verified` tras verificar sha256 contra el fragmento,
  retencion solo de verificados). NO esta instalado en el cron de la VM ni
  probado contra Garage real: el job actual de la VM sigue siendo el que
  vale hasta probarlo a mano, comparar artefactos y verificar el restore
  por separado, como pide `docs/MINIO_RETIREMENT.md`. Al instalarlo,
  `check-backup-freshness.sh` lo vigila con `GARAGE_DIR=<OUT_DIR>`.

`scripts/ops/check-backup-freshness.sh` vigila la frescura de los cuatro
pilares y alerta por cron si uno envejece: script y tests entregados en este
repo, NO instalado todavia en el cron de la VM. Hasta instalarlo, las
frescuras de arriba solo se pueden comprobar a mano en la VM.

Restauracion periodica (P5): la frescura del artefacto no prueba que se
pueda restaurar. Postgres ya tiene restauracion estricta semanal vigilada
(`postgres-full`, <=192 h). Para mongo/garage/qdrant el chequeo exige
ademas un drill trimestral (<=92 dias, `RESTORE_DRILL_MAX_AGE_H`) en
entorno efimero/aislado — nunca sobre produccion — que deje la marca
`<pilar>-restore-<ts>.verified` en `RESTORE_DRILL_DIR` solo tras verificar
el contenido restaurado (conteos/documento de muestra, como en la cabecera).
Sin `RESTORE_DRILL_DIR` el chequeo alerta; `RESTORE_DRILL_CHECK=off` lo
desactiva a sabiendas. Limite honesto: el repo vigila la marca y su edad;
ejecutar el drill de cada pilar en la VM y dejar la primera marca sigue
siendo trabajo de instalacion, no algo que esta PR haya hecho.

Referencia del flujo legacy (NO ejecutar): los equivalentes en bash eran
`scripts/backup.sh` y `scripts/restore.sh` (contrato: Postgres `pg_dump -Fc`,
snapshots de Qdrant, tar de MinIO y DuckDB, manifest por backup; restore
exigia `--confirm-restore`).

- `backup.sh --stop-storage` para backend, TODOS los workers (worker,
  worker-thesis, worker-kpis, worker-alerts, worker-gdelt, worker-knowledge),
  el scheduler y MinIO; sin eso el tar puede capturar un original a medias.
- Antes de subir a R2 o purgar retencion, `backup.sh` recalcula los checksums
  del manifest y aborta si no cuadran. `restore.sh` verifica esos mismos
  checksums antes del primer `dropdb`: un artefacto corrupto no llega a tocar
  los datos.
- `backup.sh` sube a Cloudflare R2 si se define `RCLONE_REMOTE`. Guia completa
  en `docs/oracle-setup.md`.

## Retencion (flujo legacy, referencia)

- Local (`backups/`): `backup.sh` conservaba los ultimos
  `${BACKUP_RETENTION_COUNT:-8}` backups y borraba los mas antiguos solo tras
  una ejecucion correcta (con `set -e`, un fallo no purga nada).
- R2: la retencion la impone el lifecycle del bucket (regla de expiracion en
  el dashboard de Cloudflare, p. ej. 30 dias); `rclone copy` nunca borra.

## MongoDB Atlas (sesiones de Better Auth)

Estado oficial: Atlas **no ofrece backups en clusteres Free/M0**; hay que usar
`mongodump` (https://www.mongodb.com/docs/atlas/backup-restore-cluster/ y
https://www.mongodb.com/docs/atlas/reference/free-shared-limitations). El tier
real del cluster de produccion se verifica leyendo el host de `MONGODB_URI`
(sin imprimir credenciales) y en la consola de Atlas; hasta entonces el tier
M0 es lo que declara la documentacion del repo, no un dato verificado.

Coste 0 EUR, solo lectura sobre Atlas:

- `scripts/mongo-backup.sh`: `mongodump --archive --gzip` cifrado con `age`
  (clave publica en la VM, `AGE_RECIPIENT`; la privada la guarda solo el propietario).
  No deja fichero en claro. Opcional: copia a R2 con `RCLONE_REMOTE`.
  Retencion local: `BACKUP_RETENTION_COUNT` (8 por defecto).
- `scripts/mongo-restore-drill.sh`: prueba de restauracion en un `mongod`
  efimero en `127.0.0.1:27099`. Nunca restaura sobre Atlas ni produccion.
- Sin `RCLONE_REMOTE` el backup queda en la misma VM: no protege de perder la
  VM. En R2, `rclone copy` nunca borra; la expiracion la impone el lifecycle
  del bucket.
- Probar el primer backup a mano antes de programar el cron.
- Programacion: cron semanal (domingo 04:30 UTC), despues del backup del
  stack de las 04:17. Ejemplo:
  `30 4 * * 0 cd ~/GerarAI && ./scripts/mongo-backup.sh`.
  Instalacion actual en la VM desconocida, pendiente de verificar; cuando se
  instale, la frescura la vigila `scripts/ops/check-backup-freshness.sh`.
- M0 no tiene backups gestionados: si el cron no corre, no hay segunda copia.
  Verifica el primer domingo que aparece un `backups-mongo/mongo-*.archive.gz.age` nuevo.

## Backup diario PG: verificacion ligera diaria + estricta semanal

`scripts/ops/pg-daily-backup.sh` es la version mantenida del job de la VM
(`~/cavaai-pgbackup.sh`, timer `cavaai-pgbackup` ~01:37 UTC). No se instala
automaticamente: antes de reemplazar el job existente requiere revision,
gates de la VM y restauracion aislada satisfactoria del SHA revisado.

Cadencia (A18, 2026-12-12): restaurar la BD entera cada noche escribe ~37 GB
transitorios en el mismo disco (medido: pico 92 % de disco; con 45 GB libres
la guarda pasaba por 96 MB). Ahora:

- **Diaria ligera** (`.verified-light`): `gzip -t`, sha256, pie
  `PostgreSQL database dump complete` e inventario `CREATE TABLE`.
- **Semanal estricta** (`.verified`, miercoles UTC o si la ultima estricta
  tiene >7 dias): restauracion completa sin red publicada en Postgres
  temporal con `ON_ERROR_STOP=1 --single-transaction`, sin cargar
  configuracion de psql, e inventario exacto de tablas. Solo corre con
  margen real (libre >= BD + 16 GB); si no, difiere a ligera y lo registra
  como `VERIFY_FULL_DEFERRED` en `pg-daily.log`.
- `check-backup-freshness.sh` vigila ambas edades: dump marcado <=26 h y
  ultima restauracion estricta <=192 h (`PG_FULL_MAX_AGE_H`).

- Exporta esquema y datos de una base, sin propietarios ni ACL (`--no-owner
  --no-privileges`). No sustituye una copia de roles/configuracion del cluster.
- Comprueba espacio antes de empezar; un error del dump, gzip, arranque,
  restauracion SQL o inventario de tablas termina con error y conserva las copias.
- Solo escribe la marca y rota copias despues de verificar al nivel del modo
  y retirar el contenedor temporal. Conserva 7 dumps marcados por defecto
  (`BACKUP_KEEP`, alineado con la VM) y nunca rota el dump estricto mas
  reciente. No borra dumps sin marca ni los backups completos predeploy.
- `BACKUP_DIR`, `PG_SOURCE_CONTAINER`, `PG_VERIFY_IMAGE`, `BACKUP_KEEP`,
  `BACKUP_VERIFY=auto|full|light` y `LOCKFILE` permiten probar en un
  directorio aislado sin sustituir el timer.
- Instalacion en la VM: copiar el script a `~/cavaai-pgbackup.sh` guardando
  antes el anterior como `~/cavaai-pgbackup.sh.bak-<fecha>` (rollback =
  restaurar esa copia); el freshness de la VM vive en
  `/usr/local/lib/gerarai-backup/check-backup-freshness.sh` (root).
  Automatizado por `scripts/ops/install-vm-backup-scripts.sh`: `--check`
  audita el drift repo<->VM sin escribir (exit 1 si difieren) y `--install`
  copia pg/freshness/qdrant con `.bak-<UTC>` previo, negandose si una unit
  de backup esta en marcha. Medido 2026-12-12 (A19): sin instalador, la
  cadencia de #8138 estaba fusionada pero no instalada y la VM seguia con
  la restauracion estricta nocturna de ~86 min. El deploy de la app no
  toca scripts del host: tras fusionar cambios en `scripts/ops/*backup*`,
  ejecutar `--check` y, si hay drift, `--install` en ventana.
- La prueba unitaria usa comandos simulados, no una base real:
  `python -m unittest discover -s scripts -p test_pg_daily_backup.py -v`.
  La prueba real de restauracion sigue siendo obligatoria antes de instalar.
