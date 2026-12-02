"""Contrato de los clientes httpx directos de catalizadores clinicos y contratos publicos.

El CI (semgrep gerarai-direct-http-client) los acepta con `# nosemgrep -- motivo` solo porque
hablan con hosts fijos y no siguen redirecciones. Este test fija esas dos razones para que un
cambio que las rompa (URL de usuario, follow_redirects=True) falle aqui y no pase por el comentario.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from urllib.parse import urlparse

import pytest

SERVICES = Path(__file__).resolve().parents[1] / "app" / "services"

EXPECTED_HOSTS = {
    "clinical_catalysts_service.py": {
        "CLINICALTRIALS_URL": "clinicaltrials.gov",
        "OPENFDA_DRUGSFDA_URL": "api.fda.gov",
        "SEC_SUBMISSIONS_URL": "data.sec.gov",
        "SEC_ARCHIVES_URL": "www.sec.gov",
    },
    "public_contracts_service.py": {
        "USASPENDING_URL": "api.usaspending.gov",
        "TED_URL": "api.ted.europa.eu",
        "CONTRACTS_FINDER_URL": "www.contractsfinder.service.gov.uk",
    },
}
EXPECTED_CLIENT_CALLS = {"clinical_catalysts_service.py": 4, "public_contracts_service.py": 1}


def _tree(name: str) -> tuple[ast.Module, str]:
    text = (SERVICES / name).read_text(encoding="utf-8")
    return ast.parse(text), text


def _client_calls(tree: ast.Module) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "Client"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "httpx"
    ]


@pytest.mark.parametrize("name", sorted(EXPECTED_HOSTS))
def test_url_constants_are_fixed_https_hosts(name: str) -> None:
    tree, _ = _tree(name)
    constants = {
        target.id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    for const, host in EXPECTED_HOSTS[name].items():
        parsed = urlparse(constants[const].replace("{", "x").replace("}", "x"))
        assert parsed.scheme == "https", const
        assert parsed.hostname == host, const


@pytest.mark.parametrize("name", sorted(EXPECTED_CLIENT_CALLS))
def test_clients_never_follow_redirects_and_take_no_base_url(name: str) -> None:
    tree, _ = _tree(name)
    calls = _client_calls(tree)
    assert len(calls) == EXPECTED_CLIENT_CALLS[name]
    for call in calls:
        keywords = {kw.arg: kw.value for kw in call.keywords}
        follow = keywords.get("follow_redirects")
        # httpx por defecto no sigue redirecciones; solo se admite ausente o False literal.
        assert follow is None or (isinstance(follow, ast.Constant) and follow.value is False)
        assert "base_url" not in keywords


@pytest.mark.parametrize("name", sorted(EXPECTED_CLIENT_CALLS))
def test_every_direct_client_has_a_reasoned_nosemgrep(name: str) -> None:
    tree, text = _tree(name)
    lines = text.split("\n")
    pattern = re.compile(r"# nosemgrep: gerarai-direct-http-client -- \S.{20,}")
    # La regla marca httpx.Client y httpx.Timeout: cada llamada lleva su motivo justo encima.
    timeouts = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "Timeout"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "httpx"
    ]
    assert timeouts
    for call in [*_client_calls(tree), *timeouts]:
        window = lines[max(call.lineno - 3, 0) : call.lineno]
        assert any(pattern.search(line) for line in window), f"{name}:{call.lineno} sin nosemgrep con motivo"
