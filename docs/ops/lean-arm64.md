# Sello opcional de Lean 4 en ARM64

El overlay `infra/lean/compose.seal.arm64.yml` **no se carga solo**. No modifica
el Compose de producción, no activa la puerta y no publica tesis. Añade el
sello no bloqueante **ante fallo** a `backend` y `worker-thesis`. Aunque la
publicación continúa si falla el compilador, la comprobación sigue siendo
**síncrona** cuando se usa: no activar sin medir el coste.

## 1. Identificar el despliegue correcto

- El repositorio documenta `scripts/deploy.sh` y `docker-compose.prod.yml`.
  La VM puede usar un generador local, por ejemplo
  `/home/ubuntu/deploy-rapido.sh`. Comprobar que soporta `--dry-run` antes
  de usarlo o revisar la ruta de salida sin ejecutar el despliegue. No asumir
  que una ruta antigua registrada por Docker sigue existiendo.
- Comparar proyecto, nombres, servicio de API, cola de tesis, imágenes y
  montajes con el inventario real. No volcar `.env`, credenciales, salidas
  de `config` interpoladas ni entornos de contenedor. Si el contrato generado
  difiere o falta el Compose, parar. No ejecutar un `up` genérico.
- Conservar la combinación anterior de imágenes y configuración. Registrar
  el estado previo de `/health/ready`, latencia de aprobación, colas, memoria
  y reinicios. Si el estado esperado es 16/16 exigirlo antes y después.

## 2. Preparar únicamente el paquete

Usar la [release oficial de Lean 4.36.0 para Linux ARM64](https://github.com/leanprover/lean4/releases/download/v4.36.0/lean-4.36.0-linux_aarch64.tar.zst).
Tamaño 609060873 bytes, SHA-256
`35471998152191ef809418ce5bf61f8fc5f209e5e3be05b48bdc4949fdb3e726`.
El preparador no descarga ni ejecuta binarios, no usa sudo y no escribe en
Docker. Requiere Python 3.10+, GNU tar y zstd. Tras descargar, dejar 4 GiB
libres en el directorio de destino. El árbol sin comprimir ocupa ~3,28 GB.

```bash
python3 scripts/ops/prepare_thesis_lean.py "$ARCHIVO"
python3 scripts/ops/prepare_thesis_lean.py "$ARCHIVO" --stage "$DIRECTORIO_ABSOLUTO"
export GERARAI_LEAN_ROOT="$DIRECTORIO_ABSOLUTO/lean-4.36.0-linux_aarch64"
```

El directorio padre debe existir y ser de confianza. No sobrescribe otra
instalación. Se monta **todo** el árbol, no solo `bin/lean`. Las bibliotecas,
`.olean`, `.olean.server`, `.olean.private` y `.ir` se necesitan en el destino.
La inspección de ELF no equivale a haber ejecutado Lean en la máquina.

## 3. Piloto previo, sin red ni credenciales

Confirmar primero que `IMAGEN_CANDIDATA` es un ID local Linux ARM64
inmutable, incluye el generador v2 y el [piloto](../PILOTO_LEAN.md), y usa
el usuario no privilegiado previsto. Probar cada imagen distinta. Desde
una máquina ARM64, fuera del proyecto Compose y sin montar la BD:

```bash
docker run --rm --pull=never --network=none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --pids-limit=64 --cpus=1 --memory=768m \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=128m \
  --mount "type=bind,src=$GERARAI_LEAN_ROOT,dst=/opt/gerarai-lean,readonly" \
  -e PYTHONDONTWRITEBYTECODE=1 -e THESIS_LEAN_BIN=/opt/gerarai-lean/bin/lean \
  -e THESIS_LEAN_GATE_ENABLED=false -e THESIS_LEAN_SEAL_ENABLED=false \
  --entrypoint python "$IMAGEN_CANDIDATA" -m scripts.benchmark_thesis_lean
```

Exigir dos controles compilados y cuatro rechazos aritméticos esperados,
sin timeout ni error de carga. Revisar p95, consumo y cobertura de una
muestra representativa antes de activar. Una pasada sintética no garantiza
rendimiento bajo concurrencia ni calidad de las hipótesis.

## 4. Activar y revertir con el pipeline verificado

Añadir **solo como último fichero** de la cadena correcta
`-f /ruta/absoluta/infra/lean/compose.seal.arm64.yml`. El generador debe
conservar esta opción y la ruta absoluta de `GERARAI_LEAN_ROOT` entre
despliegues. No editar el Compose efímero. Si no admite el overlay, no
recrear servicios: integrar primero el cambio en el generador.

Antes de aplicar, comprobar el plan: únicamente `backend` y `worker-thesis`
pueden cambiar, y solo su montaje de lectura y tres variables. La puerta
ha de estar apagada también en la configuración base; el overlay solo fija
`THESIS_LEAN_GATE_ENABLED=false` en esos dos servicios. No incluye pollers
de Telegram ni otros procesos externos al contrato. Aplicar por etapas con
la operación de despliegue habitual, sin cambiar las decisiones de publicación.
Repetir el piloto en ambos contextos y contrastar la siguiente aprobación
legítima mediante el sello, su enlace y SHA-256, sin crear una tesis de prueba
en producción.

Si cae readiness, hay OOM, reinicios, retrasos o un control no pasa, retirar
la opción adicional del pipeline y restaurar el plan anterior con los dos
indicadores apagados. Revalidar el inventario y readiness. No retirar el
árbol mientras un proceso lo tenga montado. No borrar sellos ni tesis.

## Contrato reproducible sin daemon

Desde `data-engine`, con un binario independiente de Docker Compose reciente:

```bash
GERARAI_COMPOSE_BIN=/ruta/absoluta/docker-compose \
  python -m pytest -q -rs tests/test_lean_arm64_overlay.py
```

El test usa un directorio vacío, entorno sintético, perfiles completos y
`config --no-env-resolution`. No carga archivos de entorno ni se comunica
con el daemon. Sin binario se omite el render; una omisión no es validación.
