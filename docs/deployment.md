# Runbook de Despliegue en Producción de GerarAI

Fulfills: VAL-DOC-003 (document-deployment-runbook)

Este documento detalla el procedimiento operativo estándar para el despliegue, configuración, migración de base de datos, verificación de salud y rollback del backend de GerarAI en entornos de producción (Oracle Cloud Ampere A1 Always Free, 4 OCPU / 24 GB RAM).

---

## 1. Requisitos Previos y Topología

- **Infraestructura**:
  - VM ARM64 de Nicolás en Oracle Cloud (el compose de producción está dimensionado para 4 OCPU / 24 GB) con Docker Engine 24+ y Docker Compose v2.
  - Red aislada Docker con persistencia en volúmenes locales montados.
  - Los usuarios entran al frontend Next.js en `https://gerarai.es`. Ese proceso va en la misma VM, con `docker-compose.frontend.yml` (runbook: `docs/frontend-oracle.md`). Caddy termina TLS. No hay otro hosting del frontend.
  - MongoDB Atlas (M0 Free Tier) exclusivo para auth y sesiones de usuario.
- **Arranque local** (otra máquina, no esta VM): [development-setup.md](development-setup.md).
- **Alta de la VM y el dominio**: [oracle-setup.md](oracle-setup.md). Este documento es el procedimiento de despliegue, migración y copia.
- **Fichero Compose**: `docker-compose.prod.yml`
- **Fichero de Entorno**: `.env.production` (con permisos `chmod 600`).

---

## 2. Configuración de Variables de Entorno (`.env.production`)

El archivo `.env.production` debe situarse en la raíz del proyecto con los siguientes parámetros requeridos:

```bash
# Entorno y Seguridad
APP_ENV=production
RESEARCH_AUTH_REQUIRED=true
RESEARCH_AUTH_SECRET=tu_secreto_hmac_64_chars_hex_aqui

# Base de Datos Relacional (PostgreSQL)
POSTGRES_USER=portfolio
POSTGRES_PASSWORD=tu_password_segura_postgres
POSTGRES_DB=cavaai_research
DATABASE_URL=postgresql+psycopg://portfolio:tu_password_segura_postgres@postgres:5432/cavaai_research

# Caché y Colas (Redis 7). Obligatoria; solo letras y números
# (Redis no arranca con otra cosa). Ej.: openssl rand -hex 32
REDIS_PASSWORD=TuPasswordSeguraRedis
REDIS_URL=redis://:TuPasswordSeguraRedis@redis:6379/0

# Base de Datos Vectorial (Qdrant)
QDRANT_URL=http://qdrant:6333
VECTOR_STORE=qdrant

# Dominio público del backend (Caddy). El frontend de usuarios es
# gerarai.es; este hostname es el de la API.
BACKEND_DOMAIN=tu-ip-o-dominio.sslip.io

# Objetos: Garage (dxflrs/garage:v2.4.1). No hay servicio MinIO en
# docker-compose.prod.yml. deploy.sh exige las tres claves de Garage.
# GARAGE_RPC_SECRET: openssl rand -hex 32
# GARAGE_ACCESS_KEY: GK + 24 hex
# GARAGE_SECRET_KEY: openssl rand -hex 32
GARAGE_RPC_SECRET=tu_rpc_secret_hex
GARAGE_ACCESS_KEY=GKtu_access_key_hex
GARAGE_SECRET_KEY=tu_secret_key_hex

# El compose copia OBJECT_STORAGE_* a MINIO_ENDPOINT / MINIO_ACCESS_KEY /
# MINIO_SECRET_KEY / MINIO_REGION del proceso (el SDK conserva ese nombre).
# Poner MINIO_ENDPOINT en este fichero no cambia el mapeo. Sin
# OBJECT_STORAGE_ENDPOINT el fallback es minio:9000, un host que ya no existe
# en este compose. El bucket de la app es `research` (fijo en el compose).
OBJECT_STORAGE_ENDPOINT=garage:3900
OBJECT_STORAGE_ACCESS_KEY=GKtu_access_key_hex
OBJECT_STORAGE_SECRET_KEY=tu_secret_key_hex
OBJECT_STORAGE_REGION=garage

# Identificación Regulatoria SEC EDGAR
SEC_USER_AGENT="GerarAI/1.0 (contacto: admin@gerarai.com)"
```

El backend y los workers no leen `WORKERS_ENABLED=true` desde este fichero para arrancar colas: el compose fija `WORKERS_ENABLED=false` en el servicio `backend` y las colas corren en sus propios servicios. El scheduler es `cavaai-scheduler`.

---

## 3. Procedimiento de Despliegue Paso a Paso

### Paso 1: Obtener la Última Versión del Código
```bash
git fetch origin main
git checkout main
git pull --ff-only origin main
```

### Paso 2: Crear Copia de Seguridad Preventiva
`scripts/backup.sh`, `scripts/restore.sh` y `scripts/verify-backup-restore.sh` salen al instante con error y no copian nada (flujo de volumen MinIO retirado; [MINIO_RETIREMENT.md](MINIO_RETIREMENT.md)). No los uses.

Postgres, desde la raíz del checkout, contra el contenedor `cavaai-postgres`:

```bash
./scripts/ops/pg-daily-backup.sh
```

Escribe `$HOME/backups/pg-daily-<UTC>-<pid>.sql.gz` (SQL plano comprimido, `pg_dump --no-owner --no-privileges`), más `.sha256` y una marca `.verified` (restauración estricta en un Postgres desechable) o `.verified-light`. No copia Garage, Qdrant, DuckDB ni Mongo. Retención y cadencia: [BACKUP_RESTORE.md](BACKUP_RESTORE.md).

Auth (Atlas M0 no tiene copias gestionadas), si `MONGODB_URI` y `AGE_RECIPIENT` están definidos:

```bash
./scripts/mongo-backup.sh
```

Qdrant tiene `scripts/ops/qdrant-snapshot.sh` (API en `127.0.0.1:6333`). No es el timer de la VM hasta instalarlo con `scripts/ops/install-vm-backup-scripts.sh`, y este repo no documenta un restore de producción ya probado de esos snapshots.

Objetos en Garage: no hay un backup ni un restore validados contra el Garage de producción. `scripts/ops/garage-backup.sh` está en el repo y su propia cabecera dice que no sustituye al job de la VM hasta probarlo a mano y comparar artefactos. [MINIO_RETIREMENT.md](MINIO_RETIREMENT.md) pide esa prueba aparte. Un `pg_dump` no la sustituye. El job de objetos que pueda existir solo en la VM (`storage-backup.py`) no está en este repositorio: no se documenta aquí un comando que no se puede contrastar.

### Paso 3: Aplicar Migraciones de Base de Datos (Alembic)
La imagen `data-engine/Dockerfile.prod` instala con pip y no incluye `uv`. Alembic entra por `requirements.txt`. El comando dentro del contenedor es `python -m alembic`.

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production run --rm \
  backend python -m alembic upgrade head
```

El `CMD` de esa imagen también ejecuta `python -m alembic upgrade head` antes de uvicorn, así que un `up` del servicio `backend` vuelve a migrar al head. El `run` de arriba sirve para ver el resultado antes de recrear el resto del stack. Un `downgrade` de esta misma imagen se deshace en el siguiente arranque del backend.

### Paso 4: Construir y Levantar Contenedores
`./scripts/deploy.sh` hace este mismo compose con preflight (rechaza placeholders y espera healthchecks). A mano:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build --remove-orphans
```

Este compose no publica la web. Los usuarios llegan a Next.js por `https://gerarai.es`, que se despliega aparte: [frontend-oracle.md](frontend-oracle.md).

### Cambios de compose que el despliegue rápido no aplica solo

En la VM, el despliegue rápido de backend/workers no recrea los contenedores desde `docker-compose.prod.yml`: clona la configuración del contenedor anterior (entorno, límites de CPU/memoria, volúmenes y redes) cambiando solo la imagen. Por tanto, un cambio que solo toque `environment:` o `deploy.resources.limits` en el compose **no llega a producción** aunque la imagen nueva sí entre, y ningún healthcheck lo delata.

Caso medido el 2026-12-16: la PR #10108 puso `FASTEMBED_DENSE_THREADS=2` y techo de 2,50 CPU en `worker-knowledge` para drenar la biblioteca RAG, pero el contenedor desplegado seguía sin la variable y con techo 1,50 (1 hilo ONNX, ~100 % de CPU, lote de embeddings cada ~54 s y 787 fuentes en cola). Se corrigió inyectando la variable en el script de swap de la VM, recreando ese worker y subiendo su techo con `docker update --cpus=2.50`; desde ahí el swap ya replica ambos valores.

Regla para cualquier cambio de entorno o límites en el compose:

1. Comprobar el valor **dentro** del contenedor desplegado (`docker exec <contenedor> sh -c 'echo $VARIABLE; cat /sys/fs/cgroup/cpu.max'`), no solo en el fichero.
2. Si no está, inyectarlo en el script de swap de la VM (mismo patrón que los umbrales RAG) o recrear el servicio desde compose, y ajustar límites con `docker update` si hace falta.
3. Verificar el efecto medible que motivó el cambio (CPU, ritmo de la cola, memoria), no solo que el contenedor esté healthy.

---

## 4. Verificación de Salud Post-Despliegue

Ejecutar las siguientes comprobaciones para garantizar que todos los subsistemas responden correctamente:

### 1. Comprobar Sonda de Liveness y Base de Datos
```bash
curl -f -s http://localhost:8000/api/health | jq .
```
**Respuesta esperada** (contrato real de `GET /api/health` en `app/api/routes/health.py`):
```json
{
  "status": "ok",
  "database": "ok",
  "scheduler": { "enabled": false, "running": null, "jobs": 0 },
  "version": "main-<sha>",
  "schema": []
}
```
`status` es `ok` solo si la base de datos responde y el esquema está migrado al día; si no, es `degraded`. `database` es `ok` o `error:<Clase>` (solo la clase del error). En el servicio backend de producción el scheduler aparece con `enabled: false` y `running: null` porque corre en su propio servicio (`cavaai-scheduler`); `null` significa "este proceso no lo ejecuta", no "parado".

### 2. Comprobar Conectores y Fuentes de Datos
```bash
curl -f -s -H "X-Data-Sources-Token: $DATA_SOURCES_TOKEN" http://localhost:8000/api/health/data-sources | jq .
```
El detalle (fuentes, latencias, cuota, frenos) exige el token de ops
(`DATA_SOURCES_TOKEN`) o una identidad firmada; sin credencial la respuesta
es solo el estado agregado (`overall_status`), suficiente para un chequeo
de "¿está degradado?". Con credencial debe indicar `"all_healthy": true`
con circuitos `"CLOSED"`.

### 3. Comprobar Estadísticas de Caché Redis
```bash
curl -f -s http://localhost:8000/api/cache/stats | jq .
```

### 4. Inspección de Logs en Vivo
```bash
docker compose -f docker-compose.prod.yml logs -f --tail=50 backend
```

---

## 5. Procedimiento de Rollback (Reversión)

Si se detectan errores críticos, degradación severa de latencia o fallos en tests de humo tras el despliegue:

### 1. Revertir Migración de Base de Datos
```bash
docker compose -f docker-compose.prod.yml --env-file .env.production run --rm \
  backend python -m alembic downgrade -1
```
No arranques después el backend de esta misma imagen: su `CMD` ejecuta `upgrade head` y rehace la migración. Para dejar el esquema en la revisión anterior, pasa al commit cuyo head de Alembic es esa revisión (paso 3) y no levantes esta imagen en medio.

### 2. Restaurar datos
No hay un `scripts/restore.sh` que funcione: sale con error antes de tocar nada.

El volcado de `scripts/ops/pg-daily-backup.sh` no es un `pg_dump -Fc`. La única restauración que ese script implementa carga el SQL en un contenedor Postgres desechable (`pgverify-*`) y lo borra. No hay un script en el repo que vierta ese `.sql.gz` sobre la base de producción. Hacerlo a mano es destructivo y no está envuelto en un comando confirmado: no se inventa aquí.

El kit `python -m scripts.restore.restore_postgres` (desde `data-engine/`) espera un manifiesto de `backup_all` (`pg_dump -Fc`), que es el formato del drill aislado, no el del volcado diario. Ese drill levanta MinIO, no el Garage de producción ([MINIO_RETIREMENT.md](MINIO_RETIREMENT.md)). No es el restore de objetos de esta VM.

No hay un restore de objetos Garage validado en el repo. Detalle de lo que sí existe por pilar: [BACKUP_RESTORE.md](BACKUP_RESTORE.md).

### 3. Volver a la Imagen / Commit Anterior
```bash
git checkout HEAD~1
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
```

### 4. Confirmar Estabilización
Verificar que `/api/health` vuelve a reportar `"status": "ok"`.
