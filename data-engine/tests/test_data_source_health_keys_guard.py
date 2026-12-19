"""Guard anti-silencio de salud de fuentes (equipo datos, 2026-12-12).

Medido en main 753d707d: el conector AMF registraba éxito/fallo con la
clave ``amf``, que no existía en ``DataSourceHealthRegistry`` (la ficha
es ``amf_vad``): cada registro era un no-op con warning y la caída de
la fuente era invisible en el panel. Además fed_iorb,
treasury_auctions y twelvedata tenían ficha sin circuito y ni
siquiera registraban.

Este guard pinea el contrato completo sin red:

- Toda clave ``REGISTRY_KEY``/``_REGISTRY_KEY`` literal en ``app/``
  existe como circuito en el registro de salud.
- Toda ficha del inventario con ``health_key`` apunta a un circuito
  existente, y las únicas fichas sin circuito son las declaradas
  (marketstack sin consumidor, llm).
"""

from __future__ import annotations

import re
from pathlib import Path

from app.providers.registry import PROVIDER_INVENTORY
from app.services.data_source_health import DataSourceHealthRegistry

APP_DIR = Path(__file__).resolve().parents[1] / "app"
_KEY_RE = re.compile(r'\b_?REGISTRY_KEY\s*=\s*"([a-z0-9_]+)"')


def _declared_registry_keys() -> dict[str, str]:
    keys: dict[str, str] = {}
    for path in APP_DIR.rglob("*.py"):
        for match in _KEY_RE.finditer(path.read_text(encoding="utf-8")):
            keys.setdefault(match.group(1), str(path.relative_to(APP_DIR)))
    return keys


def test_toda_clave_de_registro_existe_en_salud() -> None:
    sources = DataSourceHealthRegistry().sources
    missing = {
        key: where
        for key, where in _declared_registry_keys().items()
        if key not in sources
    }
    assert missing == {}, f"claves que registran en el vacío: {missing}"


def test_circuitos_nuevos_con_ficha() -> None:
    sources = DataSourceHealthRegistry().sources
    cards = {card.key: card for card in PROVIDER_INVENTORY}
    for key in ("fed_iorb", "treasury_auctions", "twelvedata", "amf_vad"):
        assert key in sources, key
        assert cards[key].health_key == key, key


def test_solo_sin_circuito_las_declaradas() -> None:
    sin_circuito = {
        card.key for card in PROVIDER_INVENTORY if card.health_key is None
    }
    # gleif: lectura en vivo bajo demanda sin circuito propio; si cae, la
    # resolucion ESEF falla explicita (fail-closed), sin identidad inventada.
    assert sin_circuito == {"marketstack", "llm", "fr_inpi", "gleif"}
