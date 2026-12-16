# Sello de Lean 4 en ARM64: comprobar y revertir

**Ruta normal: imagen integrada, sin overlay.** `data-engine/Dockerfile.prod`
incluye Lean 4.36.0 en `/opt/lean/bin/lean`. El Compose de producción pone
el sello en `true` y la puerta en `false` por defecto. Los procesos con
`x-app-env` heredan esos parámetros; eso no significa que cada uno compile
tesis. La comprobación ocurre al aprobar, no al leer. El sello es opcional:
si falla, la publicación sigue, pero el tiempo de compilación sí se suma al
de aprobación, con presupuesto total acotado: `THESIS_LEAN_TIMEOUT_SECONDS`
(defecto 15 s, techo duro 30 s sonda `--version` incluida; la sonda se
cachea por binario). Al vencer se publica sin sello y el motivo queda en el
log/`out["lean_seal"]`. El subproceso Lean recibe un entorno mínimo, sin
claves del proceso. [Qué demuestra el sello](../TESIS_LEAN.md).

**Ruta de contingencia: árbol externo de solo lectura.** Solo si la imagen
no incluye un compilador válido y sí contiene el generador v2 y el piloto.
No añadir un segundo Lean a una imagen que ya supera los controles.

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

## 2. Piloto de la imagen integrada, sin red ni credenciales

Confirmar primero que `IMAGEN_CANDIDATA` es un ID local Linux ARM64
inmutable, incluye el generador v2 y el [piloto](../PILOTO_LEAN.md), y usa
el usuario no privilegiado previsto. Probar cada imagen distinta. Desde
una máquina ARM64, fuera del proyecto Compose y sin montar la BD:

```bash
docker run --rm --pull=never --network=none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --pids-limit=64 --cpus=1 --memory=768m \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=128m \
  -e PYTHONDONTWRITEBYTECODE=1 -e THESIS_LEAN_BIN=/opt/lean/bin/lean \
  -e THESIS_LEAN_GATE_ENABLED=false -e THESIS_LEAN_SEAL_ENABLED=false \
  --entrypoint python "$IMAGEN_CANDIDATA" -m scripts.benchmark_thesis_lean
```

Exigir dos controles compilados y cuatro rechazos aritméticos esperados,
sin timeout ni error de carga. Revisar p95, consumo y cobertura de una
muestra representativa. Una pasada sintética no garantiza rendimiento bajo
concurrencia ni calidad de las hipótesis.

## 3. Activar y revertir con el pipeline verificado

Para la imagen integrada, conservar `THESIS_LEAN_BIN=/opt/lean/bin/lean`,
`THESIS_LEAN_SEAL_ENABLED=true` y `THESIS_LEAN_GATE_ENABLED=false`, sin
ficheros adicionales. Comprobar el plan resultante del generador y aplicar
por etapas con la operación de despliegue habitual. Repetir el piloto y
contrastar la siguiente aprobación legítima mediante el sello, su enlace
y SHA-256, sin crear una tesis de prueba en producción.

**Reversión:** si cae readiness, hay OOM, reinicios, retrasos o un control
no pasa, retirar cualquier overlay de Lean y fijar explícitamente en la
configuración del pipeline:

```text
THESIS_LEAN_SEAL_ENABLED=false
THESIS_LEAN_GATE_ENABLED=false
```

No basta con borrar variables o retirar el overlay: el Compose base
volvería a activar el sello por defecto. Restaurar las imágenes previas si
procede, verificar ambos valores en el plan efectivo y comprobar inventario
y readiness. No borrar sellos ni tesis.

## 4. Solo para contingencia: paquete y montaje alternativos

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
instalación. Este método verifica y monta la **distribución completa**, no
solo el binario. La imagen integrada, en cambio, utiliza una selección
menor de bibliotecas y módulos de Init. La inspección del ELF no equivale
a ejecutar Lean. Para repetir el piloto del paso 2, sustituir el valor de
`THESIS_LEAN_BIN` por `/opt/gerarai-lean/bin/lean` y pasar además al
contenedor de prueba:

```bash
--mount "type=bind,src=$GERARAI_LEAN_ROOT,dst=/opt/gerarai-lean,readonly"
```

Para limitar el piloto a la API y a la cola de tesis, fijar ambos indicadores
a `false` en la base. Añadir **solo como último fichero** de la cadena
correcta `-f /ruta/absoluta/infra/lean/compose.seal.arm64.yml`. El overlay
fija sello activo, puerta apagada y montaje de lectura exclusivamente para
`backend` y `worker-thesis`. Si el generador no conserva la opción y la
ruta absoluta, no recrear servicios ni editar el Compose efímero. Comprobar
el plan y seguir los pasos 2 y 3. No retirar el árbol mientras siga montado.

## Contrato reproducible sin daemon

Desde `data-engine`, con un binario independiente de Docker Compose reciente:

```bash
GERARAI_COMPOSE_BIN=/ruta/absoluta/docker-compose \
  python -m pytest -q -rs tests/test_lean_arm64_overlay.py
```

El test usa un directorio vacío, entorno sintético, perfiles completos y
`config --no-env-resolution`. No carga archivos de entorno ni se comunica
con el daemon. Sin binario se omite el render; una omisión no es validación.
