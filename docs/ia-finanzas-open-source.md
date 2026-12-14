# IA y finanzas open source para GerarAI: qué entra y qué no

Evaluación del 2026-12-14 de recursos open source de agentes financieros,
RAG y evaluación. No es asesoramiento legal: cada adopción futura debe
releer la licencia de la versión exacta que se instale.

## Criterio

GerarAI es AGPL-3.0, multitenant y EUR0 en modelos. Una licencia permisiva
(MIT, Apache-2.0, BSD) no basta para entrar:

1. La licencia del **código** no cubre datos, pesos de modelo ni términos
   del proveedor que el código consulta. Cada capa se revisa por separado
   (mismo criterio que `docs/fuentes-excluidas.md`).
2. Nada con restricción no comercial (CC-BY-NC), cláusula de no venta
   (Commons Clause) o condición multitenant: GerarAI puede cobrar algún
   día y ya es multitenant.
3. Nada que duplique una pieza ya integrada y verificada. Un segundo
   framework de agentes o de RAG es deuda, no capacidad.
4. Sin código copiado de estos proyectos en esta evaluación: solo se
   adoptan patrones ya presentes o se deja constancia de la decisión.

## Ya integrado: no reinstalar

| Recurso | Licencia | Dónde vive ya en GerarAI |
|---|---|---|
| LlamaIndex core | MIT | `llama-index-core` en `data-engine/pyproject.toml`, solo como caja de retrieval de `knowledge_rag/`; sin LlamaParse ni nube |
| LangGraph | MIT | `langgraph` + checkpoints SQLite/Postgres para el ciclo de tesis |
| Microsoft Agent Framework | MIT | `agent-framework-core/openai/orchestrations` |
| Qdrant + FastEmbed | Apache-2.0 | Índice vectorial e híbrido denso+sparse con RRF y reranker opcional |
| Docling + MarkItDown | MIT | Ingesta en dos carriles con procedencia por página |
| EdgarTools | MIT | Ingesta SEC tipada tras flag, solo User-Agent declarado |
| RAGAS | Apache-2.0 | Solo crossover en venv aislado (`data-engine/evals/rag/requirements-ragas.txt`); las puertas de CI son métricas propias deterministas, sin juez LLM |
| bge-reranker-v2-m3 | Apache-2.0 | Reranker recomendado en `app/core/config.py` (vacío = apagado) |

## Patrón ya adoptado: no importar el framework

- **TradingAgents** (Apache-2.0): debate alcista/bajista + equipo de
  riesgo. Ya está como referencia conceptual en
  `app/services/thesis_debate_service.py`, con el proveedor LLM único de
  la app, presupuesto por tenant y degradación determinista. El equipo de
  expertos (`app/services/expert_team/`) además exige citas a evidencia
  de la propia corrida y verifica cifras y citas literales: importar el
  paquete no añade esa garantía y sí otra orquestación.
- **FinRobot** (Apache-2.0 en `LICENSE`/`NOTICE`, pero `setup.py` declara
  MIT; marca registrada propia y dependencia de datos comerciales de
  FMP): el informe de equity que genera ya lo cubren tesis + expertos.
  La contradicción MIT/Apache y la política de marca hacen que no entre
  como dependencia hasta que el proyecto la resuelva.
- **OpenBB v5** (Apache-2.0 desde v5; v4 y anteriores, AGPL-3.0): su
  propia FAQ aclara que la licencia cubre el software, no los datos de
  cada proveedor. Los proveedores públicos que trae (SEC, FRED, BLS,
  BCE…) ya tienen conector propio con procedencia y fecha visibles.
  Solo se reconsideraría un paquete proveedor concreto si cubre un
  hueco real y sus términos de datos pasan `fuentes-excluidas.md`.

## Licencia clara pero duplicado o fuera de alcance

| Recurso | Licencia | Motivo de no integrar |
|---|---|---|
| Haystack | Apache-2.0 | Pipelines RAG explícitos, pero duplica LlamaIndex core + `knowledge_rag/` |
| RAGFlow | Apache-2.0 | Servidor RAG completo (otro despliegue y otra UI); duplica Qdrant + Docling |
| LightRAG / GraphRAG | MIT | Grafo ya presente (`knowledge_graph_service`, `graph_retrieval_service`); su indexación consume LLM y cuota |
| CrewAI | MIT | Equipos por roles: duplica expertos + Agent Framework |
| smolagents | Apache-2.0 | Agentes que escriben código: superficie de ejecución innecesaria en un servicio multitenant |
| PydanticAI | MIT | Agentes tipados; duplica LangGraph/Agent Framework y el estado ya persistido |
| DeepEval | Apache-2.0 | Métricas con juez LLM y plataforma alojada opcional; las puertas propias son deterministas a propósito |
| promptfoo | MIT | Evals declarativas útiles como referencia; ya hay harness propio (`scripts/run_*_evals.py`) |
| DSPy | MIT | Optimizar prompts contra una métrica consume cuota LLM (EUR0) y puede sobreajustar un golden set pequeño; solo PoC aislado con held-out si algún día sobra cuota |
| FinGPT | MIT (código y adaptadores) | Pesos sobre bases con su propia licencia (p. ej. Llama 2) y datasets que hay que revisar uno a uno; sentimiento ya cubierto sin GPU ni pesos viejos |

## Rechazado por licencia

| Recurso | Licencia | Motivo |
|---|---|---|
| Dify | Apache-2.0 modificada | Exige licencia comercial para operar un servicio multitenant sin autorización escrita: es exactamente el modelo de GerarAI |
| vectorbt | Apache-2.0 + Commons Clause | Prohíbe vender un producto o servicio cuyo valor derive sustancialmente del software |
| jina-reranker v2/v3/v3.5 | CC-BY-NC-4.0 | Pesos no comerciales; ya anotado en `app/core/config.py`, se usa bge-reranker (Apache-2.0) |
| TradingAgents-CN | Núcleo Apache-2.0, capa de aplicación propietaria | La parte útil como producto no es open source |
| AutoGen (`autogen`/`pyautogen`) | Código MIT, docs CC-BY-4.0, archivado | Sin mantenimiento; su sucesor (Microsoft Agent Framework) ya está integrado |

## Qué se integra en esta PR

Ninguna dependencia nueva: la evaluación concluye que lo útil ya está
dentro. Lo que faltaba era que la decisión quedara ejecutable, para que
una dependencia rechazada no entre meses después por un bump o una
sugerencia. `data-engine/tests/test_oss_license_guard.py` fija que los
paquetes rechazados por licencia no aparezcan en `pyproject.toml` ni en
`requirements.txt`, y que ningún modelo por defecto sea un reranker
jina (CC-BY-NC). Quitar un nombre de esa lista exige actualizar este
documento con la licencia releída de la versión exacta.

## Fuentes leídas el 2026-12-14

- TradingAgents: <https://github.com/TauricResearch/TradingAgents>
- FinRobot: <https://github.com/AI4Finance-Foundation/FinRobot>
- FinGPT: <https://github.com/AI4Finance-Foundation/FinGPT>
- OpenBB, FAQ de licencia: <https://docs.openbb.co/odp/python/faqs/license>
- Dify, licencia: <https://github.com/langgenius/dify/blob/main/LICENSE>
- vectorbt, licencia: <https://vectorbt.dev/terms/license/>
