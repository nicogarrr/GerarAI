# Frontend Oracle

Users open the Next.js app at `https://gerarai.es` on Nicolás's
Oracle Cloud VM. Caddy keeps the backend hostname and its persistent
certificate volumes. Keep port 80 available for renewals. This frontend does
not use local MongoDB. Deploy, migrations and backups of the API stack are
in [deployment.md](deployment.md); VM setup is in [oracle-setup.md](oracle-setup.md).

1. Privately back up Caddyfile, image reference and runtime env before changing
   them. Never commit decrypted production env values.
2. Copy `.env.frontend.production.example` to the stable env path
   `~/.config/gerarai/.env.frontend.production`, mode 600 — never inside a
   checkout or a `final-*` deploy directory: pruning that directory must not
   be able to break the next deploy. Preserve Atlas URI, BetterAuth secret
   and backend signing key. Recover the original SMTP credentials and signup
   allowlist. Until then keep signup closed, never silently open public
   registrations.
3. Deploy blue-green with the versioned script (dry-run by default):
   `scripts/ops/blue-green-frontend.sh --sha <full main SHA>` to see the
   plan, then the same command with `--apply`. It builds
   `cavaai-frontend:main-<sha8>`, starts the candidate without the
   `gerarai-frontend` alias on a free loopback port (pool 3300-3302,
   `docker-compose.frontend.candidate.yml`), waits for its healthcheck and
   `/sign-in` smoke, connects the alias, disconnects the previous
   container from the backend network and verifies the public site; a
   failed verification reconnects the previous container automatically.
   Never run backend deployment or `--remove-orphans` for a frontend update.
   NEXT_PUBLIC origins are build args: changing them requires a rebuild.
4. Verify private `/sign-in`, health, image/source and limits. Back up/install
   the Caddyfile, validate then reload inside Caddy without recreating it.
5. Verify HTTPS, real login, read-only authenticated routes, data, cookies,
   desktop/mobile pixels and performance. No portfolio mutations as QA.
6. Rollback: the previous container stays stopped (not deleted) after a
   blue-green swap. To fall back, start it, connect it to the backend
   network with the `gerarai-frontend` alias, disconnect the candidate and
   verify HTTPS and backend health. There is no second frontend host.

### Read-only release receipt (app + PUB-06)

After the rollout and any Caddy reload, run from the reviewed checkout:

```sh
node scripts/ops/check-public-share-release.mjs <full-app-sha>
```

This makes six fixed unauthenticated GETs with TLS and HTTP/2, with no
redirect-following, fallback to HTTP/1.1, JavaScript, or retries. `app` checks
that the frontend and API report the expected build and the API and database
are healthy. `pub06` checks all four document 404s for `/l/invalid` and
`/t/invalid` in Spanish and English, including the heading, home link and
Caddy response headers. A stream reset fails PUB-06 even if the app is up.
The receipt verifies public behavior, not the bytes loaded by Caddy, the
runtime version, backups, or the full QA suite. For the actual running Caddy
image, record `docker exec cavaai-caddy caddy version` and the image ID from
`docker inspect --format '{{.Image}}' cavaai-caddy` separately. Do not add the
six-request receipt to the periodic liveness monitor.

Runtime has a 1 CPU / 2 GiB ceiling, a loopback-only host port and bounded logs.
The build has separate limits: use measured spare resources and leave unrelated
workloads untouched. Free DNS and an existing VM do not prove zero future OCI
charges. PAYG budgets alert; quotas cannot cap egress or existing-resource prices.
