"""Guardia: ningún dict literal de general_concepts.py repite claves.

En Python gana la última clave repetida y la anterior queda muerta: un alias
con dos destinos cambia de comportamiento sin que nadie lo vea.
"""
import ast
from pathlib import Path

import app.llm.general_concepts as general_concepts


def _claves_duplicadas(source: str) -> list[str]:
    duplicadas: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Dict):
            claves = [k.value for k in node.keys if isinstance(k, ast.Constant)]
            duplicadas += sorted({k for k in claves if claves.count(k) > 1})
    return duplicadas


def test_general_concepts_no_repite_claves_en_sus_dicts():
    source = Path(general_concepts.__file__).read_text(encoding="utf-8")
    assert _claves_duplicadas(source) == []


def test_la_guardia_detecta_claves_repetidas():
    assert _claves_duplicadas('x = {"a": 1, "b": 2, "a": 3}') == ["a"]
    assert _claves_duplicadas('x = {"a": 1}\ny = {"a": 2}') == []
