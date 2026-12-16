# Piloto de Lean 4 fuera de la publicación

El comando comprueba el **motor de aritmética**, no la calidad de una
recomendación. No lee la base de datos, no contacta proveedores, no activa
indicadores, no crea sellos, no publica tesis y no forma parte de readiness.

Desde `data-engine`, con Lean 4.36.0 ya disponible en el entorno de prueba:

```bash
export THESIS_LEAN_BIN="${THESIS_LEAN_BIN:-$(command -v lean)}"
python -m scripts.benchmark_thesis_lean
```

Ejecuta seis controles sintéticos: dos válidos y cuatro incoherentes
(pesos al 100,08 %, unidades mezcladas, esperado distinto y orden inverso).
Una denegación solo cuenta si Lean refuta el enunciado correcto. Un fallo
de compilador, una versión cambiante o un timeout no cuentan como rechazo
aritmético. Sin herramienta o sin el generador v2, termina con error.

Para contrastar una muestra **local y sin identificadores**, se puede pasar
un JSON por línea. Solo admite los cinco campos del ejemplo; no pases tesis
completas, narrativas, reglas, precios actuales ni datos de cuenta. Máximo
30 líneas y 4096 bytes por línea, comprobación secuencial. El informe no
repite los datos. No hay ficheros .lean ni consultas ejecutables de entrada.

```bash
python -m scripts.benchmark_thesis_lean --shadow <<'JSONL'
{"bear_value":40,"base_value":50,"bull_value":60,"expected_value":50,"scenario_probabilities":{"bear":0.25,"base":0.5,"bull":0.25}}
JSONL
```

- **0**: controles válidos y, si se pidió una muestra, todos sus casos
  compatibles. No equivale a «listo para producción».
- **2**: falta compilador, fallo de control o de infraestructura, muestra
  vacía, ilegible o fuera de los límites. No interpretar como verificación.
- **3**: la muestra exige revisión; informe agregado por primera causa
  detectada. `unsupported` incluye datos incompletos o de precisión excesiva.

Los tiempos son de pared, incluida la detección de versión por llamada.
Los percentiles usan el rango superior más próximo. Los tiempos de los
controles se separan de los de la muestra. Con pocas pruebas, p95 puede ser
el máximo. Repetir en la arquitectura objetivo, fuera de la ruta del
usuario y con red deshabilitada. Medir también CPU, memoria y cobertura
antes de valorar un worker independiente. La aprobación normal permanece
síncrona si se conectan sus flags: este comando no cambia ese contrato.
