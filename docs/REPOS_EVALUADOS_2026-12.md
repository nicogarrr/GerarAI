# Repositorios evaluados — diciembre de 2026

Evaluación realizada el 2026-12-14 a partir de los README publicados en GitHub.
No se clonó ni se ejecutó código de ninguno de los repositorios evaluados.
Este documento recoge únicamente decisiones de diseño y condiciones de uso
para GerarAI; no introduce dependencias nuevas.

## Resumen de decisiones

| Repositorio | Licencia declarada | Decisión para GerarAI |
|---|---|---|
| KeygraphHQ/shannon | AGPL-3.0 | Usar solo como herramienta de pentest contra staging propio. Nunca contra producción ni contra terceros. |
| pacocartones/free-llm-api-hub | MIT | Usar como catálogo de candidatos para el fallback del Cerebro, verificando cada proveedor antes de activarlo. |
| mksglu/context-mode | ELv2 (source-available, no OSS) | Aplicar el patrón de compresión de salidas. No copiar código. |
| Alishahryar1/free-claude-code | AGPL-3.0 | Referencia de diseño de fallback entre proveedores y modelos. No añadir como dependencia. |
| AlexsJones/llmfit | MIT | No aplicar en GerarAI: el servidor no dispone de GPU y el Cerebro usa proveedores externos. |
| NousResearch/hermes-agent | MIT (badge) | Referencia de patrones de agente. No sustituye componentes de GerarAI. |

## 1. Shannon: pentest solo en staging

Shannon es un pentester autónomo con IA que analiza código y ejecuta exploits
reales contra el objetivo, con el criterio «no exploit, no report» y salida
SARIF apta para CI.

Condiciones obligatorias:

- Objetivo único: un entorno de staging propio, aislado y con datos sintéticos.
- Prohibido ejecutarlo contra producción, contra datos reales de usuarios o
  contra sistemas de terceros.
- Requiere Docker, una clave de LLM y respetar las salvaguardas de uso en
  ciberseguridad del proveedor de LLM elegido.
- Prioridad: ejecutarlo antes de abrir el registro o cobrar, con atención a
  autenticación, 2FA, sesiones y acceso a datos financieros.
- Los hallazgos se tratan como incidencias de seguridad: corrección, retest en
  staging y registro del resultado. Ningún hallazgo se da por cerrado solo por
  el informe de la herramienta.

## 2. Fallback del Cerebro con proveedores del catálogo free-llm-api-hub

`free-llm-api-hub` es un dataset con fecha y fuente oficial de proveedores con
nivel gratuito, en JSON legible por máquina, con colecciones como «sin
tarjeta», «uso comercial permitido», «UE» y «embeddings». Se usa como catálogo
de candidatos, no como garantía de condiciones: las condiciones vigentes son
siempre las publicadas por cada proveedor.

Diseño acordado:

- Implementar el fallback tras un flag desactivado por defecto. Activarlo es
  una decisión explícita, proveedor a proveedor.
- Candidatos a evaluar primero por encaje UE / uso comercial: OVH, Scaleway e
  Infomaniak. Candidatos por volumen: Groq, OpenRouter y Cloudflare. Para
  embeddings: Jina.
- Cada proveedor activado debe cumplir, verificado en su documentación oficial
  en el momento de la activación: uso comercial permitido, tratamiento de
  datos compatible con usuarios en la UE/EEE, límites y cuota conocidos, y
  comportamiento ante agotamiento de cuota.
- Cuando no haya proveedor disponible, la interfaz debe mostrar el estado de
  pausa con claridad y ofrecer reintento. No se presenta una respuesta
  generada por otro medio como si procediera del Cerebro.
- Registrar proveedor, modelo, latencia, errores y consumo por llamada para
  poder auditar qué respondió y con qué límites.

Avisos de términos recogidos en la evaluación:

- El nivel gratuito de Gemini no sirve a usuarios finales en la EEE según los
  términos citados en el catálogo; no usarlo para usuarios finales sin
  verificar un plan y unas condiciones que sí lo permitan.
- Cohere y NVIDIA figuran como eval-only en sus niveles gratuitos: no usarlos
  en producción comercial.
- Ningún nivel gratuito eval-only puede sostener una funcionalidad de pago.

## 3. Compresión de salidas RAG con el patrón de context-mode

context-mode es un plugin local que deriva la salida de herramientas a un
sandbox con SQLite FTS5 y entrega al contexto solo lo solicitado; su benchmark
publica una mediana de −99,4 % en salidas de 10 KB o más. Su licencia es ELv2
(source-available, no OSS), por lo que se aplica el patrón y no se copia código.

Aplicación en el Cerebro de GerarAI:

- Las salidas grandes de RAG y herramientas se indexan fuera del contexto y se
  recuperan por búsqueda, en lugar de volcarse completas en el prompt.
- Al modelo se le entrega el fragmento pertinente con su fuente y fecha, para
  mantener las citas verificables en la respuesta.
- Fijar un umbral de tamaño a partir del cual una salida se indexa en lugar de
  incorporarse íntegra, y medir tokens, latencia y calidad de respuesta antes
  y después del cambio.
- La compresión no puede eliminar la procedencia: cada afirmación apoyada en
  RAG debe seguir enlazando a su documento y fecha.

## 4. Licencias y términos: reglas generales

- No copiar código ELv2 en GerarAI. El patrón de context-mode se implementa
  con código propio.
- GerarAI es AGPL-3.0, por lo que el código AGPL de Shannon o
  free-claude-code sería compatible en licencia, pero ninguno de los dos se
  añade como dependencia: Shannon es herramienta externa de staging y
  free-claude-code es solo referencia de diseño de fallback.
- Antes de activar cualquier proveedor del catálogo, verificar licencia,
  términos de uso, uso comercial, residencia y tratamiento de datos UE/EEE y
  límites de cuota en la fuente oficial del proveedor, y dejar constancia de
  la fecha de verificación.
- Repetir esa verificación cuando un proveedor cambie sus términos o cuando
  se amplíe el uso (nuevos usuarios, planes de pago o nuevas regiones).

## Orden de aplicación

1. Shannon contra staging propio, con datos sintéticos, antes de abrir o cobrar.
2. Fallback del Cerebro tras flag, empezando por proveedores UE con uso
   comercial permitido verificados uno a uno.
3. Compresión e indexación de salidas RAG grandes, con medición de tokens y
   calidad y citas intactas.
