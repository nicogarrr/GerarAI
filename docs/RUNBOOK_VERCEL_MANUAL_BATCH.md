# Runbook retirado: no hay despliegues manuales fuera de la VM

Este fichero se conserva para no romper enlaces antiguos. No describe un
lote que haya que publicar en otro hosting.

El frontend de producción se construye en la VM Oracle con
`docker-compose.frontend.yml` y lo sirve Caddy en
`https://gerarai.duckdns.org`. Procedimiento:
[frontend-oracle.md](frontend-oracle.md). El backend:
[deployment.md](deployment.md).
