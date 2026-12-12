"""Los secretos de las plantillas .env*.example deben ser placeholders
reconocidos por las guardas de producción, nunca valores utilizables.

Regresión (auditoría seguridad oleada 2): docker.env.example traía
BETTER_AUTH_SECRET y RESEARCH_AUTH_SECRET con valores de aspecto real que
ninguna guarda rechazaba (ni la lista de inseguros de lib/env.ts ni
_PLACEHOLDER_TOKENS del backend). Copiar la plantilla a un despliegue con
APP_ENV/NODE_ENV=production arrancaba con un secreto de firma público:
cualquiera podía firmar la identidad de cualquier tenant.
"""

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import _PLACEHOLDER_TOKENS, Settings

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ("docker.env.example", ".env.production.example", ".env.frontend.production.example")
_SECRET_ASSIGNMENT = re.compile(r"^([A-Z0-9_]*(?:SECRET|PASSWORD)[A-Z0-9_]*)=(.+)$")


def _secret_assignments(template: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in (REPO_ROOT / template).read_text(encoding="utf-8").splitlines():
        match = _SECRET_ASSIGNMENT.match(line.strip())
        if match:
            values[match.group(1)] = match.group(2).strip()
    return values


@pytest.mark.parametrize("template", TEMPLATES)
def test_template_auth_secrets_are_recognized_placeholders(template: str) -> None:
    values = _secret_assignments(template)
    for name in ("BETTER_AUTH_SECRET", "RESEARCH_AUTH_SECRET"):
        value = values.get(name)
        if not value:
            continue
        lowered = value.lower()
        assert any(token in lowered for token in _PLACEHOLDER_TOKENS), (
            f"{template}: {name} no es un placeholder reconocido; "
            "una copia a producción no sería rechazada por las guardas"
        )


def test_production_rejects_template_research_secret() -> None:
    template_value = _secret_assignments("docker.env.example")["RESEARCH_AUTH_SECRET"]
    with pytest.raises(ValidationError, match="RESEARCH_AUTH_SECRET"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="production",
            research_auth_required=True,
            research_auth_secret=template_value,
        )
