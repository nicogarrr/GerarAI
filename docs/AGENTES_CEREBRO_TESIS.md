# Grupo de agentes de Cerebro y tesis

Registro canónico en código: `data-engine/app/services/expert_team/agents.py`
(`agent_roster()`), con test de contrato en
`data-engine/tests/test_expert_team_agents.py`. Si un rol apunta a un prompt,
herramienta o experto que no existe, o un experto del roster no está
registrado, el test falla: el grupo crece sin duplicar motores ni dejar
roles huérfanos.

## Qué había ya (antes de este registro)

- **Orquestador**: `expert_team.coordinator.ExpertTeam` — plan determinista
  (palabras clave o pregunta amplia en chat; todos los aplicables en tesis),
  evidencia de todos primero, expertos en paralelo acotado, detección de
  contradicciones de postura/cifra y juez solo si hay choque.
- **Expertos con prompt versionado y lista blanca** (`expert_team.roster` +
  `prompt_registry`): fundamental, valoración, riesgo, noticias y fiscal en
  Cerebro y panel de tesis; recopilador, mezcla de analistas, escéptico
  (red team cuantitativo) y clasificador SOTP en el pipeline de tesis.
- **Fuentes**: validador de citas contra la evidencia de la corrida
  (`expert_team.citations`) y deduplicación/numeración por respuesta.
- **Formateador**: `expert_team.chat.render` (sección por experto, conflictos,
  veredicto, fuentes numeradas).
- **Idioma/hilo**: antecedente de seguimiento en la síntesis del chat y
  guardia de idioma de salida con reintento (`llm_output_guard`).
- **Cableado**: Cerebro solo en preguntas sobre una empresa que piden ≥2
  expertos (`EXPERT_TEAM_ENABLED`, encendido en producción); panel de tesis
  con job durable y veredicto persistido como borrador (nunca publicado sin
  aprobación humana); escéptico cableado en la generación de tesis.

## Qué faltaba y se añadió

- **Cartera, Biblioteca (RAG) y Red team** como expertos de primera clase en
  Cerebro y tesis, con prompt es/en versionado (`expert_portfolio`,
  `expert_library`, `expert_red_team`) y herramientas existentes
  (posición/peso, principios/lecciones, riesgos/impulsores/valoración).
  En chat entran por palabra clave, no en preguntas amplias, para no gastar
  tres llamadas LLM extra por defecto.
- **Noticias del equipo con la misma puerta que el Cerebro**: solo material
  (`is_material_news`, score ≥5) y titular en el idioma de la interfaz
  (`spanish_news_headline`). Antes entraba todo lo de 90 días por fecha con
  el titular crudo en inglés.
- **Este registro + contrato**: cada rol declara función, contrato de
  entrada/salida, implementación real y superficies (cerebro/tesis).

## Huecos conocidos que este registro no tapa

- `expert_team.pipeline.run_pipeline_inputs` (recopilador + mezcla de
  analistas) no tiene llamante en la generación de tesis: solo tests. El
  escéptico sí está cableado; recopilador/analistas se usan por otras vías
  del pipeline, pero esa costura concreta está huérfana.
- El Cerebro general sin ticker y las consultas factuales siguen por la
  síntesis de siempre. Ante una consulta de empresa dirigida a Cartera,
  Biblioteca o Red Team, basta un especialista. Si no responde, la
  síntesis general conserva la causa del respaldo en su traza.
