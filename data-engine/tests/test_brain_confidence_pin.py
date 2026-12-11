"""Pin de auditoria (ola A, hueco 5): el cerebro no devuelve confianza inventada.

El porcentaje global NO esta calibrado: 0 significa "no calculado" y la UI lo
omite (GlobalBrainPanel solo lo muestra si > 0), mismo criterio que #7723
aplico al equipo de expertos. Servicios ajenos al chat (ingestion, claims,
long_term_model) tienen su propia semantica de confidence y quedan fuera.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "app" / "services"
CHAT_FILES = sorted(
    p
    for p in ROOT.glob("*.py")
    if p.stem.startswith(("brain_", "chat_")) or p.stem in {"options_chat", "personal_answer"}
)
# Literal > 0 o literal condicional: ambos son un numero decidido a mano.
PATRON = re.compile(r"confidence\s*=\s*0\.[0-9]*[1-9][0-9]*\b|confidence\s*=\s*0\.\d+\s+if\s")


def test_ninguna_respuesta_del_cerebro_lleva_confianza_literal_mayor_que_cero():
    malos: list[str] = []
    for path in CHAT_FILES:
        texto = path.read_text(encoding="utf-8")
        if "ChatResponse" not in texto:
            continue
        for i, linea in enumerate(texto.splitlines(), start=1):
            if PATRON.search(linea):
                malos.append(f"{path.name}:{i}")
    assert malos == []


def test_los_archivos_vigilados_existen():
    assert len(CHAT_FILES) > 30  # guarda contra un glob roto que "pase" en vacio
