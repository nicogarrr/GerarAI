# Equipo de expertos: prueba pareada v1

Ocho tareas congeladas: cuatro que piden combinar pruebas, dos controles estrechos y dos pruebas de límites de evidencia. Unidad de comparación: misma pregunta, ticker, usuario sintético, revisión, proveedor/modelo y copia de datos. Cambia solo `EXPERT_TEAM_ENABLED`. El brazo OFF es el comportamiento por defecto, no se presume una sola llamada; el informe da la distribución de peticiones construidas y las respuestas no cacheadas observadas. Esas métricas no prueban intentos de red, ni el cargo real del proveedor.

## Preparación (sin llamadas)

Verificar que ambos brazos disponen de la misma copia aislada de datos, Redis desechable separado por brazo y usuario sintético. No usar endpoints, cuentas ni secretos de producción. Congelar ticker, snapshot, fecha, respaldo de fuentes y revisión; comprobar que existen los hechos exigidos por las rúbricas y que las afirmaciones de los dos casos negativos no se encuentran en las fuentes. El snapshot simplificado del runner es una segunda comprobación, no sustituye identificar el dump. Si faltan datos, preparar el mismo fixture para ambos brazos antes de medir; no cambiar la pregunta al ver los resultados. Desactivar otras variantes experimentales por igual y anotar el modelo realmente observado. No publicar respuestas completas ni prompts.

## Ejecución: pausada

`run` puede llamar a modelos; requiere volver a validar cuota y que el entorno está limitado al canal autorizado sin cargo (una comprobación posterior de gasto no es un límite previo). Documentar esa prueba antes de ejecutar. No ejecutar `judge` automático. En procesos frescos, desde `data-engine/`:

```text
EXPERT_TEAM_ENABLED=false python scripts/eval_cerebro_bench.py run --cases evals/cerebro/expert_pair_v1/cases.jsonl --require-fixture-facts --out /tmp/expert-off
EXPERT_TEAM_ENABLED=true python scripts/eval_cerebro_bench.py run --cases evals/cerebro/expert_pair_v1/cases.jsonl --require-fixture-facts --out /tmp/expert-on
python scripts/compare_expert_pair.py /tmp/expert-off /tmp/expert-on
```

`--require-fixture-facts` bloquea el POST de chat si falta algun hecho numerico finito requerido, pero no convierte en offline las lecturas preparatorias: el runner puede seguir leyendo la base y el catalogo para el snapshot. El comparador valida cada brazo por separado (off y on) antes de puntuar y antes de llamar al evaluador; despues exige snapshots identicos.

Abandonar si el runner se detiene o divergen el conjunto, la petición o los snapshots. Registrar día, dump, SHA, modelo y aislamiento. El informe automático separa calidad textual/factual de latencia y muestra si llegó una respuesta de equipo. Cero respuestas del equipo en los casos multi-evidencia significa que no hubo comparación útil de orquestación. Repetir invirtiendo el orden si se requiere estimar efectos de caché o variabilidad.

## Rúbrica ciega de evidencia (revisión humana, 0-2 cada criterio)

1. **Respuesta:** 0 incorrecta/no responde, 1 cubre parte, 2 cubre cada dimensión solicitada y separa inferencia de hecho.
2. **Evidencia:** 0 contiene una afirmación decisiva sin respaldo, 1 hay fuentes pero queda una afirmación parcial sin trazar, 2 cada afirmación decisiva apunta al documento/fila, emisor y fecha pertinentes. Contar citas no valida su contenido.
3. **Límites:** 0 inventa o afirma certeza no disponible, 1 advierte sin identificar la carencia, 2 identifica qué falta y limita su conclusión a lo comprobable.

Presentar A/B anónimo con mismas fuentes; anotar por dimensión mejora/empate/retroceso y la causa. Comparar mediana/p95, peticiones, tokens, casos que entraron al equipo y calidad por estrato. Proponer cambio solo si mejora evidencia en multi-evidencia sin empeorar controles ni abstención, y explicar el coste de latencia. Ocho casos no justifican una afirmación general.
