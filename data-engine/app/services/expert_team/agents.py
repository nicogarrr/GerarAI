"""Registro único de agentes de Cerebro y tesis: quién hace qué, con qué contrato.

Nicolás pidió un grupo de agentes especializados (formateador, RAG, noticias,
valoración, riesgos, red team, cartera, fuentes, idioma/hilo, orquestador),
cada uno con su prompt/función. La mayor parte YA existía repartida:
coordinador, expertos con prompt versionado y lista blanca de herramientas,
validador de citas, render del chat, guardia de idioma y antecedente de hilo.
Este registro es el mapa canónico de ese grupo: cada rol declara su función,
su contrato de entrada/salida, dónde vive su implementación y —si razona con
LLM— su prompt del registro. No crea motores nuevos: los tests de contrato
fallan si un rol apunta a un prompt, herramienta o experto que no existe, o
si un experto del roster no está registrado aquí. Así el grupo crece sin
duplicar y sin roles huérfanos.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentRole:
    """Un agente del grupo. ``kind``: orchestrator | expert | stage.

    - orchestrator: reparte y fusiona; no opina.
    - expert: razona con UNA llamada LLM, prompt versionado y herramientas
      de solo lectura en lista blanca; devuelve afirmaciones con cita.
    - stage: función determinista (sin LLM) con contrato propio.
    """

    name: str
    label_es: str
    label_en: str
    kind: str
    surfaces: tuple[str, ...]  # "cerebro" | "tesis"
    function: str
    contract_in: str
    contract_out: str
    implementation: str  # modulo:funcion existente que lo ejecuta
    prompt_name: str | None = None
    tools: tuple[str, ...] = ()


def agent_roster() -> list[AgentRole]:
    """El grupo completo, en orden de flujo: hilo -> orquestador -> expertos
    -> fuentes -> juez -> formateador."""
    return [
        AgentRole(
            name="language_thread", label_es="Idioma e hilo", label_en="Language & thread",
            kind="stage", surfaces=("cerebro",),
            function="Fija el idioma de la respuesta (el del usuario) y resuelve el antecedente de preguntas de seguimiento («¿qué riesgos ves en lo que acabas de decir?»).",
            contract_in="pregunta + historial del hilo + idioma de la interfaz",
            contract_out="idioma esperado + antecedente redactado sin cifras privadas; la guardia de salida reintenta si el modelo contesta en otro idioma",
            implementation="app.services.chat_synthesis_service (antecedente) + app.services.llm_output_guard:complete_guarded (idioma)",
        ),
        AgentRole(
            name="orchestrator", label_es="Orquestador", label_en="Orchestrator",
            kind="orchestrator", surfaces=("cerebro", "tesis"),
            function="Planifica qué expertos entran (palabras clave o pregunta amplia), recoge evidencia de todos, los corre en paralelo acotado y detecta contradicciones de postura y de cifra.",
            contract_in="RunContext (tenant, ticker, pregunta, idioma) fijado por el servidor",
            contract_out="TeamResult: plan, informes por experto, fuentes deduplicadas, conflictos y veredicto",
            implementation="app.services.expert_team.coordinator:ExpertTeam",
        ),
        AgentRole(
            name="fundamental", label_es="Fundamental", label_en="Fundamentals",
            kind="expert", surfaces=("cerebro", "tesis"),
            function="Calidad y tendencia del negocio desde hechos financieros reportados y foso.",
            contract_in="evidencia de sus herramientas en esta corrida",
            contract_out="afirmaciones con cita [ev-N]; sin cita válida se descartan",
            implementation="app.services.expert_team.experts:run_expert",
            prompt_name="expert_fundamental",
            tools=("financial_facts", "moat_quality", "thesis_value_drivers", "investment_principles_and_lessons"),
        ),
        AgentRole(
            name="valuation", label_es="Valoración", label_en="Valuation",
            kind="expert", surfaces=("cerebro", "tesis"),
            function="Qué descuenta el precio según el motor de valoración y los escenarios de la tesis; no recalcula.",
            contract_in="salida del motor + última tesis",
            contract_out="afirmaciones con cita; si no es publicable, lo dice",
            implementation="app.services.expert_team.experts:run_expert",
            prompt_name="expert_valuation",
            tools=("valuation_engine", "thesis_value_drivers", "investment_principles_and_lessons"),
        ),
        AgentRole(
            name="risk", label_es="Riesgos", label_en="Risk",
            kind="expert", surfaces=("cerebro", "tesis"),
            function="Riesgos materiales y concentración, con lentes agresivo/neutral/conservador.",
            contract_in="eventos de riesgo + peso en cartera con su base declarada",
            contract_out="afirmaciones con cita; peso desconocido nunca es 0 %",
            implementation="app.services.expert_team.experts:run_expert",
            prompt_name="expert_risk",
            tools=("risk_events", "thesis_value_drivers", "portfolio_concentration", "investment_principles_and_lessons"),
        ),
        AgentRole(
            name="news", label_es="Noticias", label_en="News",
            kind="expert", surfaces=("cerebro", "tesis"),
            function="Solo noticias materiales que pueden cambiar la tesis, en el idioma del usuario; el ruido local no entra.",
            contract_in="noticias materiales (score de materialidad) con titular en español si la interfaz es es",
            contract_out="afirmaciones con cita y tono; sin materiales, lo dice en vez de volcar ruido",
            implementation="app.services.expert_team.experts:run_expert",
            prompt_name="expert_news",
            tools=("news_events",),
        ),
        AgentRole(
            name="portfolio", label_es="Cartera", label_en="Portfolio",
            kind="expert", surfaces=("cerebro", "tesis"),
            function="Qué significa la empresa dentro de TU cartera: peso, posición, coste y concentración.",
            contract_in="posición del usuario + peso con base declarada (valoradas vs todas)",
            contract_out="afirmaciones con cita; sin posición, lo dice y no inventa exposición",
            implementation="app.services.expert_team.experts:run_expert",
            prompt_name="expert_portfolio",
            tools=("portfolio_concentration", "user_position"),
        ),
        AgentRole(
            name="library_rag", label_es="Biblioteca (RAG)", label_en="Library (RAG)",
            kind="expert", surfaces=("cerebro", "tesis"),
            function="Principios aprobados y lecciones de decisiones; en Cerebro, además, fragmentos citables de documentos de la biblioteca. No son datos oficiales.",
            contract_in="principios/lecciones recuperados y, solo en Cerebro, fragmentos documentales del mismo tenant",
            contract_out="afirmaciones con cita que distinguen principio general de hecho de la empresa",
            implementation="app.services.expert_team.experts:run_expert",
            prompt_name="expert_library",
            tools=("investment_principles_and_lessons", "library_document_excerpts"),
        ),
        AgentRole(
            name="red_team", label_es="Red team", label_en="Red team",
            kind="expert", surfaces=("cerebro",),
            function="Abogado del diablo en el chat: qué hay que creer para que la tesis salga, qué la falsaría y qué dato lo cerraría.",
            contract_in="riesgos, impulsores y valoración de esta corrida",
            contract_out="objeciones con cita y un kill-switch falsable por objeción",
            implementation="app.services.expert_team.experts:run_expert",
            prompt_name="expert_red_team",
            tools=("risk_events", "thesis_value_drivers", "valuation_engine"),
        ),
        AgentRole(
            name="tax", label_es="Fiscal", label_en="Tax",
            kind="expert", surfaces=("cerebro", "tesis"),
            function="Efecto fiscal IRPF de vender o mantener, citando el cálculo del código.",
            contract_in="posición + tramos del año + IRPF estimado si vendes hoy",
            contract_out="afirmaciones con cita; orientativo, no asesoramiento",
            implementation="app.services.expert_team.experts:run_expert",
            prompt_name="expert_tax",
            tools=("user_position", "irpf_savings_bands", "sale_tax_estimate"),
        ),
        AgentRole(
            name="recopilador", label_es="Recopilador", label_en="Collector",
            kind="expert", surfaces=("tesis",),
            function="Inventario de impulsores de valor antes de valorar: segmentos, contratos, activos, restricciones y catalizadores con cita literal.",
            contract_in="filings, notas, noticias, hechos y riesgos",
            contract_out="impulsores con estado real y economía solo si es pública",
            implementation="app.services.expert_team.recopilador:run_recopilador",
            prompt_name="expert_recopilador",
        ),
        AgentRole(
            name="mezcla_analistas", label_es="Mezcla de analistas", label_en="Analyst blend",
            kind="expert", surfaces=("tesis",),
            function="Rellena huecos del modelo solo con supuestos publicados por las firmas que mejor aciertan, copiados con cita.",
            contract_in="huecos del modelo + notas de analistas",
            contract_out="supuesto por hueco y firma, sin medias ni opinión propia",
            implementation="app.services.expert_team.analyst_blend:run_analyst_blend",
            prompt_name="expert_mezcla_analistas",
        ),
        AgentRole(
            name="esceptico", label_es="Escéptico (red team de tesis)", label_en="Skeptic (thesis red team)",
            kind="expert", surfaces=("tesis",),
            function="Red team cuantitativo del pipeline: qué hay que creer por impulsor, postura y kill-switch numérico obligatorio.",
            contract_in="inventario de impulsores + escenarios + consenso",
            contract_out="postura por impulsor (aceptamos/rechazamos/abierta) con falsable_kill_switch",
            implementation="app.services.expert_team.esceptico:run_esceptico",
            prompt_name="expert_esceptico",
        ),
        AgentRole(
            name="valorador_sotp", label_es="Valorador por partes", label_en="SOTP classifier",
            kind="expert", surfaces=("tesis",),
            function="Clasifica segmentos y copia anclas de ingresos de la evidencia; los números los calcula el código.",
            contract_in="evidencia de la corrida (SEC, impulsores, analistas, noticias)",
            contract_out="segmentos con estado, tipo y ancla citada o null",
            implementation="app.services.expert_team.sotp_valuer",
            prompt_name="expert_sotp",
        ),
        AgentRole(
            name="sources", label_es="Fuentes", label_en="Sources",
            kind="stage", surfaces=("cerebro", "tesis"),
            function="Valida cada cita contra la evidencia de ESTA corrida y de ESTE experto, descarta afirmaciones sin respaldo y deduplica/numera las fuentes por respuesta.",
            contract_in="afirmaciones + ledger de evidencia",
            contract_out="afirmaciones válidas con [n] y lista de fuentes sin duplicar, numerada desde 1",
            implementation="app.services.expert_team.citations:citation_validator + coordinator:ExpertTeam._sources",
        ),
        AgentRole(
            name="judge", label_es="Juez", label_en="Judge",
            kind="expert", surfaces=("cerebro", "tesis"),
            function="Solo si hay choque de postura: veredicto usando únicamente afirmaciones ya validadas.",
            contract_in="afirmaciones citadas a favor y en contra",
            contract_out="etiqueta + justificación contrastable con esas afirmaciones",
            implementation="app.services.expert_team.coordinator:ExpertTeam._judge",
            prompt_name="thesis_debate_judge",
        ),
        AgentRole(
            name="formatter", label_es="Formateador", label_en="Formatter",
            kind="stage", surfaces=("cerebro", "tesis"),
            function="Pinta la respuesta final: sección por experto, conflictos, veredicto y fuentes numeradas; sin volcado de fragmentos ni texto interno.",
            contract_in="TeamResult validado",
            contract_out="ChatResponse con secciones y fuentes, o None si no queda ninguna afirmación válida (sigue la síntesis de siempre)",
            implementation="app.services.expert_team.chat:render",
        ),
    ]


def roles_for(surface: str) -> list[AgentRole]:
    return [r for r in agent_roster() if surface in r.surfaces]
