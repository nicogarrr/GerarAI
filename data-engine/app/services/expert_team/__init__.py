"""Equipo de expertos con coordinador (detrás de EXPERT_TEAM_ENABLED, defecto apagado).

Diseño: un coordinador planifica qué expertos llamar, cada experto recoge datos
SOLO con sus herramientas de lectura (lista blanca), razona con UNA llamada LLM
con su prompt versionado y devuelve afirmaciones con citas a la evidencia de
ESTA corrida. Las afirmaciones sin cita válida se descartan.

Con el flag apagado nada de esto se ejecuta: tesis y chat siguen por su camino.
Encendido (piloto, EXPERT_TEAM_ENABLED=true), el veredicto del workflow
ExpertTeamThesisWorkflow se persiste además como borrador de tesis
(app/services/expert_team/thesis_store.py): nunca publicado, la publicación
sigue exigiendo aprobación humana.
"""

from __future__ import annotations

from app.services.expert_team.agents import AgentRole, agent_roster, roles_for
from app.services.expert_team.coordinator import ExpertTeam
from app.services.expert_team.experts import ExpertSpec, Reasoner
from app.services.expert_team.ledger import EvidenceLedger
from app.services.expert_team.models import (
    Claim,
    Evidence,
    ExpertReport,
    RunContext,
    TeamResult,
    ToolOutput,
    ToolSpec,
)
from app.services.expert_team.roster import default_experts
from app.services.expert_team.tools import build_tools


def expert_team_enabled() -> bool:
    """Interruptor maestro (env EXPERT_TEAM_ENABLED). Defecto: False."""
    from app.core.config import get_settings

    return bool(getattr(get_settings(), "expert_team_enabled", False))


__all__ = [
    "AgentRole",
    "Claim",
    "Evidence",
    "EvidenceLedger",
    "ExpertReport",
    "ExpertSpec",
    "ExpertTeam",
    "Reasoner",
    "RunContext",
    "TeamResult",
    "ToolOutput",
    "ToolSpec",
    "agent_roster",
    "build_tools",
    "default_experts",
    "expert_team_enabled",
    "roles_for",
]
