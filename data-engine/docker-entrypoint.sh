#!/bin/sh
# Entrypoint de la imagen de produccion (backend + workers + scheduler).
#
# Por que existe (15-dic-2026, seguimiento post-deploy main-275893d9):
# el deploy por swap de la VM (replicate.py, fuera del repo) recrea cada
# contenedor con `docker create <imagen-nueva> <Cmd-del-contenedor-viejo>`:
# copia Env/etiquetas/limites del contenedor vivo y le pasa su Cmd literal
# como argumentos, asi que el CMD de la imagen nueva NUNCA se aplica. Por eso
# el --workers "${UVICORN_WORKERS:-2}" de #9182 (y antes el
# --timeout-graceful-shutdown 8) entraron en la imagen pero produccion siguio
# con el Cmd heredado de meses atras: 1 proceso uvicorn saturando 1 nucleo.
#
# El Entrypoint si se hereda de la imagen nueva (el contenedor vivo lo tiene
# a null y replicate.py no pasa --entrypoint en ese caso), asi que el
# arranque del backend vive aqui, dentro de la imagen: cualquier cambio
# futuro de este script llega con el swap normal. OJO: replicate.py solo
# copia Entrypoint[0], por eso el ENTRYPOINT del Dockerfile es de UN solo
# elemento (este script, con shebang y +x en la imagen); un ENTRYPOINT
# ["sh", "/app/docker-entrypoint.sh"] se truncaria a "sh" en el segundo swap.
#
# Despacho por argumentos (el Cmd clonado llega como "$@"):
# - sin args o "backend" (CMD por defecto de la imagen / compose): backend.
# - Cmd heredado del backend, `sh -c "... alembic ... uvicorn ..."`: se
#   descarta y se arranca el backend con los flags de ESTA imagen.
# - cualquier otro comando (dramatiq de los workers, python -m
#   app.workers.scheduler, un `docker compose run` manual): exec tal cual.
case "${1:-}" in
    "" | backend)
        ;;
    sh | /bin/sh)
        if [ "${2:-}" = "-c" ]; then
            case "${3:-}" in
                *uvicorn*) ;;
                *) exec "$@" ;;
            esac
        else
            exec "$@"
        fi
        ;;
    *)
        exec "$@"
        ;;
esac

# --- Backend -------------------------------------------------------------
# 2 procesos uvicorn (knob UVICORN_WORKERS, reversion a 1 sin rebuild):
# con 1 proceso el GIL limita a 1 nucleo util pese al limite cpus 2.00
# (100-102 % CPU medido en prod, host con idle). Alembic corre UNA vez,
# antes del exec, en este proceso supervisor de arranque; los workers de
# uvicorn no lo repiten.
# Memoria: el limite vivo que clona el swap es 4,5 GiB (el 5376M de compose
# solo entra al recrear por compose) y el RSS medido con 1 proceso era
# ~676 MiB; la segunda base suma ~0,7 GiB, muy por debajo del limite. El
# riesgo no es la base sino que ambos procesos carguen modelos RAG: lo
# acota la guarda de memoria libre de #8161. Vigilar memory.peak/OOM tras
# el primer deploy con esto.
# Un knob no numerico o 0 no debe dejar el backend en bucle de reinicios.
case "${UVICORN_WORKERS:-2}" in
    "" | *[!0-9]* | 0) UVICORN_WORKERS=2 ;;
esac

# --timeout-keep-alive 75: el default de uvicorn son 5 s y el front
# (Node 22/undici) cierra sus sockets ociosos a los 4 s; con 75 s el
# servidor nunca cierra antes que el cliente (ECONNRESET al reutilizar).
# --timeout-graceful-shutdown 8: al parar (swap), uvicorn drena las
# peticiones en vuelo como mucho 8 s y sale con 0 antes del SIGKILL de
# docker stop a los 10 s.
# --proxy-headers + --forwarded-allow-ips: todo el trafico externo entra
# por Caddy (misma red docker); sin confiar en X-Forwarded-For el rate
# limiter agrupa a todos los clientes en un solo bucket (tormenta de 429).
# Solo se confia en proxies del rango de redes docker (172.16.0.0/12);
# configurable con FORWARDED_ALLOW_IPS.
# `exec` para que el supervisor de uvicorn sea PID 1 y reciba el SIGTERM
# de docker stop (con sh quedandose de PID 1 la senal no se reenvia).
export UVICORN_WORKERS="${UVICORN_WORKERS:-2}"
python -m alembic upgrade head && exec uvicorn main:app --host 0.0.0.0 --port 8000 --workers "${UVICORN_WORKERS}" --timeout-keep-alive 75 --timeout-graceful-shutdown 8 --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-172.16.0.0/12}"
