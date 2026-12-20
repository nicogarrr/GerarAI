# Pruebas de aceptación: GerarAI hacia 9/10

Este documento fija objetivos de aceptación, no da una nota automática. Ejecutar contra un commit identificado, guardar el resultado, y marcar como **no comprobado** lo que no se midió. Un readiness verde no verifica datos privados ni calidad de las respuestas. Una prueba local nunca certifica por sí sola el despliegue.

## 1. Rapidez con contenido útil

En un entorno de ensayo con datos sintéticos, usar las mismas 4.955 alertas representativas, los mismos filtros y la misma mezcla de datos en base y candidato. Medir escritorio y un viewport móvil; repetir cinco veces en frío y cinco con sesión y caché templadas, sin lanzar las rutas caras a la vez. Informar todas las mediciones, mediana, máximo, errores y plazos agotados por separado. El reloj comienza en navegación, clic o entrada confirmada, y se detiene cuando quedan visibles datos de la respuesta pedida, no en el encabezado o esqueleto.

| Flujo | Evidencia en producción `848cf3ac` | Objetivo para la mediana en ensayo |
|---|---|---|
| Alertas normales | Navegación con sesión operativa | ≤1,5 s hasta filas y paginador |
| Abrir histórico | Primera página confirmada antes de 18,6 s; 4.955 totales | ≤4 s en frío, ≤2 s templado |
| Paginar o buscar en histórico | Página 2: 13,7 s; búsqueda NVDA: 199 resultados | ≤2 s; mismos IDs, orden y total sobre fixture fija |
| Radar DCA | Primer cierre en 9,9 s; 786 señales visibles | ≤3 s hasta cierre y fecha; filtro manual estricto, aviso si se relaja el automático |
| Macro | 8-K visible en 2,8 s | ≤3 s para agenda, 8-K e indicador en frío, anotados por separado |

Tras el despliegue, hacer un pase autenticado de solo lectura y de baja frecuencia: verificar SHA, abrir histórico una vez, pasar página, buscar un ticker conocido y comprobar DCA y Macro. Repetir en móvil antes de dar por validado ese formato. No registrar textos privados, símbolos de la cartera, enlaces con token ni cabeceras; los IDs de control solo son para el ensayo. No reintentar en bucle si una petición falla.

## 2. Integridad antes que apariencia

- **Cartera contra SPY:** un caso con cierres y FX oficiales completos debe calcular y reproducir un alfa en EUR sobre las mismas sesiones. Faltan un cierre anterior, FX válido, o la moneda de alguno de los lados no está verificada: no calcular alfa; mostrar el dato que falta. Una simulación con pesos actuales no es rentabilidad realizada.
- **Valoración:** probar pesos válidos, pesos que no suman 100 %, WACC/base de cálculo sin fuente y fechas o monedas incompatibles. Un número sin verificar no puede aparecer como veredicto ni en la web ni al exportar. No corregir probabilidades en silencio.
- **Cerebro y Tesis:** usar los mismos casos ES/EN en dos pasadas offline: fuente exacta y actual, fuente ausente, evidencia contradictoria o antigua, documentos de otra cuenta y una inferencia razonable. Cada hecho importante lleva una referencia que realmente lo sustenta. Etiquetar lo inferido, no inventar fuentes, no mostrar ni usar las de otra cuenta y abstenerse cuando falte evidencia. Cualquier afirmación material mal respaldada, o un alfa/veredicto no verificable, bloquea el 9 aunque el promedio sea alto.
- Aprovechar las baterías existentes: [`run_rag_evals.py`](../../data-engine/scripts/run_rag_evals.py), [`run_financial_evals.py`](../../data-engine/scripts/run_financial_evals.py) y [ensayo aislado](isolated-rehearsal.md). Separar los resultados offline de los del proveedor real. No activar proveedores, aumentar cuota, escribir en cuentas reales o enviar notificaciones durante el ensayo sin un encargo explícito.

Para el primer control de contratos offline, ejecutar `python scripts/eval_research_trust.py` desde `data-engine/` con dependencias de pruebas. Guía: [script de confianza](../../data-engine/scripts/eval_research_trust.py). Un fallo en la batería devuelve estado no cero; pasarla no sustituye la evaluación con el modelo real.
