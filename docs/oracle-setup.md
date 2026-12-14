# Despliegue permanente en Oracle Cloud Always Free (backend personal)

Objetivo: que GerarAI este siempre disponible desde PC y movil, a **0 EUR/mes**,
sin depender del portatil. La produccion corre en la VM Oracle de Nicolas.
Los usuarios abren el frontend Next.js en `https://gerarai.duckdns.org`
(Caddy, en la misma VM). El backend es FastAPI + Postgres + Redis + Qdrant +
Garage + workers. No hay otro hosting del frontend. La auth sigue
en MongoDB Atlas M0 (gratis). Lo unico de pago potencial son las APIs
externas de datos/LLM, como hoy.

Esta guia es el alta de la cuenta, la VM y el dominio. El procedimiento de
despliegue, migracion y copia esta en [deployment.md](deployment.md). El
arranque en un portatil (FastAPI local + Next.js) esta en
[development-setup.md](development-setup.md).

## Que incluye el repo (ya listo)

- `data-engine/Dockerfile.prod` - imagen ARM64 con torch CPU-only (sin los
  ~2-5 GB de wheels CUDA, inutiles en una VM sin GPU).
- `docker-compose.prod.yml` - stack completo en una sola VM, con un presupuesto
  de memoria de ~9,94 GiB (limites `memory` sumados), limites `cpus` por
  servicio, `APP_ENV=production` en backend/workers/scheduler y logs rotados.
  El frontend NO va aqui: se despliega aparte con `docker-compose.frontend.yml`.
- `infra/caddy/Caddyfile` - reverse proxy + Let's Encrypt.
- `scripts/deploy.sh` - despliegue idempotente con preflight (valida
  `.env.production`, rechaza placeholders y compila el compose antes de tocar
  nada).
- Copias: `scripts/ops/pg-daily-backup.sh` (Postgres) y `scripts/mongo-backup.sh`
  (auth). `scripts/backup.sh`, `scripts/restore.sh` y
  `scripts/verify-backup-restore.sh` salen con error y no copian nada. No hay
  un backup de objetos Garage validado en el repo. Detalle:
  [deployment.md](deployment.md) y [BACKUP_RESTORE.md](BACKUP_RESTORE.md).
- CI ARM64 nativo (job `ARM64 compatibility smoke`) que ya prueba que el
  backend instala y arranca en aarch64.

## Lo que Always Free incluye (limites a respetar)

- VM.Standard.A1.Flex (Ampere ARM): hasta **2 OCPU y 12 GB RAM** en total
  en cuentas Always Free sin ampliar (cuentas con upgrade llegan a 4/24).
  El compose de este repo esta dimensionado para la VM de produccion de
  **4 OCPU / 24 GB** (cabecera de `docker-compose.prod.yml`). Una VM de
  2/12 no cabe esa suma de limites.
- **200 GB** de block storage en total (boot volumes incluidos).
- 10 TB/mes de salida de red (de sobra para uso personal).
- Cuentas nuevas de pago tardio ("Pay As You Go") pueden tener Always Free
  igualmente; el riesgo de coste viene SOLO de crear recursos fuera del
  programa Always Free. Sigue estas reglas:
  - Crea la VM con shape `VM.Standard.A1.Flex` marcada **"Always Free
    Eligible"** (aparece la etiqueta en la consola).
  - No superes 2 OCPU / 12 GB RAM / 200 GB disco en total (cuenta sin
    upgrade; con upgrade el tope es 4 OCPU / 24 GB).
  - No crees Load Balancers, bases de datos gestionadas ni boot volumes
    extra de mas de 200 GB combinados.
  - Opcional pero recomendado: presupuesto con alerta a 1 EUR
    (Billing > Budgets) para enterarte si algo se sale.

## Presupuesto de memoria (VM de 24 GB)

El compose de produccion ya no incluye MinIO. Garage (`cavaai-garage`,
`dxflrs/garage:v2.4.1`) tiene limite 320M. La suma vigente de limites
`memory` esta en la cabecera de `docker-compose.prod.yml`: 23.232 MiB en ese
fichero; con el frontend y `docker-compose.ibkr-sync.yml` la misma cabecera
da 24.768 MiB. No uses un desglose antiguo de 10 GiB que contaba MinIO. La
cola "computed" (ProPicks diario y calculos cortos) no anade contenedor: la
consume el worker-alerts. El resto de la VM queda para kernel, page cache y
la swap de abajo.

Ademas de los limites, crea **2-4 GB de swap** (recomendado 4 GB) para que un
pico puntual de un worker no dispare el OOM killer del kernel:

```bash
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
sudo sysctl vm.swappiness=10
echo 'vm.swappiness=10' | sudo tee -a /etc/sysctl.d/99-cavaai.conf
```

Los `cpus` del compose son techos (no reservas): la VM de produccion tiene
4 OCPU y los servicios se turnan. Si un servicio empieza a reiniciarse por
OOM, mira `docker stats` y
`docker inspect --format '{{.State.OOMKilled}}' <container>`
antes de subir su limite: la suma no debe pasar del techo escrito en la
cabecera de `docker-compose.prod.yml`.

## Pasos exactos (cuenta de Oracle)

1. **Crear cuenta**: cloud.oracle.com > Sign Up. Pide tarjeta para
   verificacion de identidad pero **no cobra** si solo usas recursos Always
   Free. Elige la home region con cuidado: no se puede cambiar despues y
   Always Free solo aplica en esa region. Madrid no existe; las mas
   cercanas son **Frankfurt** o **Marsella** (Amsterdam tambien suele tener
   capacidad ARM limitada).
2. **Crear la VM**: Compute > Instances > Create instance.
   - Image: **Ubuntu 24.04 (aarch64)**.
   - Shape: `VM.Standard.A1.Flex`, 4 OCPU, 24 GB RAM (Always Free solo si la
     cuenta tiene el upgrade a 4/24; sin el, el tope es 2/12 y este compose
     no cabe).
   - Boot volume: 100 GB (quedan 100 GB libres del cupo).
   - Networking: nueva VCN con IP publica.
   - Sube tu clave SSH publica.
3. **Abrir puertos** (dos sitios, Oracle lo exige en ambos):
   - En la VCN: Security List > Add Ingress Rules: TCP 80 y 443 desde
     0.0.0.0/0.
   - En la VM (Ubuntu): `sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT && sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT && sudo netfilter-persistent save`
4. **Dominio gratis para TLS**: los usuarios entran por
   `https://gerarai.duckdns.org`. En DuckDNS ese nombre apunta a la IP
   publica de la VM. Caddy lo sirve por defecto
   (`FRONTEND_DOMAIN`, ver `infra/caddy/Caddyfile`) y saca el certificado solo.
   - Por defecto Caddy publica en `0.0.0.0:80/443`. Si `tailscaled` ya ocupa
     el :443 en la IP tailnet (caso de la VM actual), define
     `BIND_IP=<ip-privada-de-la-VM>` en `.env.production` para que Docker
     bindee solo esa interfaz.
5. **Instalar Docker** en la VM:
   `curl -fsSL https://get.docker.com | sh && sudo usermod -aG docker ubuntu`
   (cierra sesion y vuelve a entrar).
6. **Clonar y configurar**:
   ```
   git clone https://github.com/nicogarrr/GerarAI.git && cd GerarAI
   cp .env.production.example .env.production   # rellena los secretos
   # SEC_USER_AGENT debe llevar un contacto real (ejemplo.com/tu-email se rechazan)
   ./scripts/deploy.sh
   ```
   `deploy.sh` usa siempre `docker compose -f docker-compose.prod.yml
   --env-file .env.production`, rechaza placeholders y espera los
   healthchecks. Para operar a mano, usa el mismo `--env-file`.
7. **Variables del frontend**: el frontend prod se despliega en la propia VM
   con `docker-compose.frontend.yml` y lee sus variables de
   `.env.frontend.production` (modo 600); sigue el runbook de
   `docs/frontend-oracle.md`. Sin ellas el frontend no autentica ni firma
   contra el backend. Las claves son:
   `RESEARCH_AUTH_SECRET` (el mismo valor que en la VM),
   `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL=https://gerarai.duckdns.org`,
   `MONGODB_URI` (Atlas M0), `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID`.
   `FMP_BACKEND_URL` NO hace falta definirla en `.env.frontend.production`:
   `docker-compose.frontend.yml` la fuerza a `http://backend:8000` (red
   Docker interna de la VM), que tiene prioridad sobre el env_file.
   Ojo: front y back responden en hostnames distintos (`gerarai.duckdns.org` y
   `BACKEND_DOMAIN`) aunque ambos estan en la misma VM. No hay un segundo
   sitio donde poner estas variables.
8. **Backups**: no programes `scripts/backup.sh` (sale con error). Postgres y
   auth, horas UTC, sin solapar con el deploy:
   ```
   37 1 * * * /home/ubuntu/cavaai-pgbackup.sh
   30 4 * * 0 cd /home/ubuntu/GerarAI && ./scripts/mongo-backup.sh >> /var/log/cavaai-mongo-backup.log 2>&1
   ```
   La 01:37 UTC es la hora que [BACKUP_RESTORE.md](BACKUP_RESTORE.md) atribuye
   al timer `cavaai-pgbackup` de la VM; el script ya escribe
   `~/backups/pg-daily.log`. `cavaai-pgbackup.sh` es la copia instalada de
   `scripts/ops/pg-daily-backup.sh`
   (`scripts/ops/install-vm-backup-scripts.sh`). Hasta instalarla, el comando
   del checkout es `./scripts/ops/pg-daily-backup.sh`. Mongo Atlas M0 no tiene
   backups gestionados: `mongo-backup.sh` es la unica copia de la auth
   (`AGE_RECIPIENT` y `MONGODB_URI`; ver docs/BACKUP_RESTORE.md). Objetos
   Garage: no hay cron en el repo que este validado; ver docs/deployment.md.

## Cloudflare R2 para backups (gratis, 10 GB)

1. Cloudflare dashboard > R2 > Create bucket `cavaai-backups`.
2. R2 > Manage R2 API Tokens > Create API token (Object Read & Write, solo
   ese bucket).
3. En la VM: `rclone config` > new remote `r2` > S3 > provider Cloudflare >
   access_key_id + secret + endpoint
   `https://<account-id>.r2.cloudflarestorage.com`.
4. R2 free tier: 10 GB almacenamiento, sin costes de egreso. Con dumps
   diarios comprimidos de una app personal sobra; el script crea una carpeta
   por fecha asi que conviene borrar backups de mas de 30 dias
   (`rclone delete r2:<tu-bucket-de-backups> --min-age 30d`, se puede anadir al cron).

## Verificacion tras el despliegue

- `curl -fsS https://<BACKEND_DOMAIN>/health/ready` responde OK (en la VM,
  no en `gerarai.duckdns.org`: `/health` en el hostname del front redirige a
  `/sign-in` porque lo sirve el frontend).
- `docker compose -f docker-compose.prod.yml --env-file .env.production ps`
  muestra todos los servicios `healthy` (incluido el scheduler).
- En la app (frontend en la VM, `gerarai.duckdns.org`): /portfolio,
  /research, /knowledge cargan datos en vez
  del panel "motor de analisis desconectado".
- Una copia manual de Postgres: `./scripts/ops/pg-daily-backup.sh` y comprobar
  que aparece `~/backups/pg-daily-*.sql.gz` con marca `.verified` o
  `.verified-light`. No uses `scripts/backup.sh` ni
  `scripts/verify-backup-restore.sh`.
- `docker stats --no-stream` debe quedar por debajo de la suma de limites
  de la cabecera de `docker-compose.prod.yml` (23.232 MiB en ese fichero).

## Coste total

0 EUR/mes (Oracle Always Free para backend y frontend + Atlas M0 + DuckDNS
+ R2 10 GB si se usa para copias fuera de la VM). Se mantienen los
costes actuales de APIs externas (datos/LLM), que
no cambian con este despliegue.
