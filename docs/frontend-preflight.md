# Plan offline del frontend de Oracle

Complemento de [Frontend Oracle](frontend-oracle.md). No es un despliegue. El
programa solo recibe un JSON por entrada estándar y devuelve un veredicto;
no abre ficheros de configuración, invoca Docker, consulta la red, adquiere un
bloqueo ni ejecuta órdenes. No hay modo de aplicación. Python 3.12, sin paquetes.

```sh
python3 -B -S scripts/ops/frontend_preflight.py --plan < scripts/fixtures/frontend-preflight.json
python3 -B -S scripts/test_frontend_preflight.py
```

Omitir `--plan` produce el mismo resultado. El ejemplo es **sintético**, justo
en el límite de espacio. No demuestra el estado de ninguna VM. Código de salida:
**0**, plan sin bloqueos declarados, nunca permiso para desplegar; **1**, lista
de impedimentos; **2**, argumentos o inventario inválidos. No se admiten campos
extra ni repetidos, claves privadas, rutas de entrada ni más de 16 KiB.

## Preparar el inventario

Usar solo los campos de la [muestra](../scripts/fixtures/frontend-preflight.json).
No copiar la salida completa de inspect, entornos, cookies ni logs.

1. Comparar el SHA de la web activa con el commit destino. Revisar **todo** el
   diff; si requiere backend, migraciones o infraestructura, este plan no sirve.
   `target_sha` es el commit completo en minúsculas, no una rama ni un SHA corto.
2. `free_bytes` es el espacio disponible para el usuario en el volumen de Docker
   (en Linux, `df -B1 --output=avail`), no GiB redondeados ni caché recuperable.
   `peak_extra_bytes` es el pico adicional medido de la operación, no el tamaño
   final de la imagen. Si se desconoce, usar `null`. Tras restarlo deben quedar
   al menos 45 GiB. La herramienta no libera espacio.
3. Contar en `active_deploys` las fases concurrentes de despliegue, gate,
   compilación, ensayo y rotación. `exclusive_window` solo es verdadero con
   exclusión efectiva entre operadores. Una lista vacía de procesos no la prueba.
   Registrar `readiness` del cuerpo de la sonda: `ready`, `degraded` o
   `unavailable`. Una degradación requiere revisión aunque HTTP sea 200.
4. `live`: identificar contenedor, imagen, huella completa del JS público y
   configuración efectiva del servicio. Este plan se limita al proyecto
   `live-main-<8>`, 1 CPU, 1 GiB, red externa `cavaai_default` y puerto local
   3300. Ante cualquier diferencia, revisar la topología, no forzar valores.
5. `rollback`: confirmar por separado que se conserva **ese mismo** contenedor,
   imagen y versión, con configuración recuperable y retorno probado. Si no,
   usar `null`. Una etiqueta antigua sola no basta. No eliminar el anterior.
6. `candidate`: si no hay imagen y prueba aislada, usar `null`. Contrastar el
   ID inmutable local `sha256:…` de la imagen linux/arm64 con el ID esperado de
   una fuente de compilación independiente. No confundir el ID de configuración
   con el digest de un índice de registro. Exigir salud, GET anónimo `/sign-in`
   200 sin redirección y SHA completo en el JS estático servido por ese candidato,
   sin cookies, datos personales ni colisión con el puerto activo.

Este cálculo no verifica la procedencia ni la vigencia de las observaciones.
Repetirlas bajo exclusión justo antes de cualquier intervención autorizada.
Si la versión o las condiciones cambian, descartar el plan. La vuelta atrás
debe estar resuelta por el operador antes de iniciar cualquier intercambio.
