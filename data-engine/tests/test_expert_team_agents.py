"""Contrato del grupo de agentes de Cerebro y tesis (agents.py).

El grupo ya existía repartido (coordinador, expertos, citas, render, guardia
de idioma); este test impide que el registro se desincronice de la realidad:
cada rol pedido por Nicolás existe, cada prompt/herramienta/experto citado
existe de verdad y ningún experto del roster queda fuera del registro.
"""

from __future__ import annotations

from app.services import prompt_registry
from app.services.expert_team.agents import agent_roster, roles_for
from app.services.expert_team.chat import plan_for
from app.services.expert_team.roster import default_experts, pipeline_experts, sotp_valuer_expert

#: Roles que Nicolás nombró: formateador, RAG, noticias, valoración, riesgos,
#: red team, cartera, fuentes, idioma/hilo y orquestador.
REQUESTED = {
    "formatter", "library_rag", "news", "valuation", "risk", "red_team",
    "portfolio", "sources", "language_thread", "orchestrator",
}


def test_requested_roles_exist_with_contract():
    roles = {r.name: r for r in agent_roster()}
    assert set(roles) >= REQUESTED
    for role in roles.values():
        assert role.function and role.contract_in and role.contract_out
        assert role.implementation and role.label_es and role.label_en
        assert set(role.surfaces) <= {"cerebro", "tesis"} and role.surfaces


def test_every_role_prompt_and_tool_exists():
    tool_names = {
        t for spec in default_experts() for t in spec.tools
    }
    for role in agent_roster():
        if role.prompt_name:
            assert role.prompt_name in prompt_registry.PROMPTS, role.name
        assert set(role.tools) <= tool_names, role.name


def test_no_expert_outside_registry():
    registered = {r.name for r in agent_roster()}
    roster = {s.name for s in default_experts()} | {s.name for s in pipeline_experts()}
    roster.add(sotp_valuer_expert().name)
    assert roster <= registered


def test_registry_tools_match_roster_whitelists():
    roles = {r.name: r for r in agent_roster()}
    for spec in default_experts():
        assert roles[spec.name].tools == spec.tools
        assert roles[spec.name].prompt_name == spec.prompt_name


def test_new_experts_enter_chat_by_keyword_not_by_broad():
    assert "portfolio" in plan_for("¿cuánto pesa ASTS en mi cartera?", "ASTS")
    assert "library_rag" in plan_for("¿qué dice la biblioteca de Howard Marks sobre ASTS?", "ASTS")
    assert "red_team" in plan_for("haz de red team contra la tesis de ASTS", "ASTS")
    # Pregunta amplia: los de siempre, sin gastar 3 llamadas LLM extra.
    broad = plan_for("¿merece la pena ASTS?", "ASTS")
    assert not ({"portfolio", "library_rag", "red_team"} & set(broad))


def test_surfaces_cover_cerebro_and_tesis():
    assert {r.name for r in roles_for("cerebro")} >= REQUESTED
    tesis = {r.name for r in roles_for("tesis")}
    assert {"orchestrator", "valuation", "risk", "news", "portfolio", "library_rag",
            "recopilador", "mezcla_analistas", "esceptico", "sources", "formatter"} <= tesis
