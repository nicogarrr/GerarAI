"""Puerta anti-silos: lo nuevo nace cableado o CI falla.

Verificado 2026-12-12: lo nuevo no nacía cableado al Cerebro (moat,
avisos de tesis viva, INE, doctrina sin registrar...). Este test hace
cumplir el registro único de cableado
(``app.providers.wiring_registry``; procedimiento en docs/CABLEADO.md):

- Alta obligatoria: todo proveedor de ``PROVIDER_INVENTORY`` tiene
  exactamente una entrada de cableado y no sobra ninguna.
- Consumidor real: cada consumidor declarado aporta evidencia
  (archivo + símbolo) que existe en el repo; una vía muerta
  (archivo borrado o símbolo renombrado) rompe CI.
- Flag real: todo flag declarado aparece en ``data-engine/app``;
  un flag inexistente rompe CI.
- Huecos sin silencio: ``KNOWN_GAPS`` es exactamente el conjunto de
  productores no cableados (lista decreciente: cablear un hueco sin
  retirarlo de la lista también rompe CI).

La evidencia es a nivel de import/referencia en código: prueba que hay
un consumidor en código, no un recorrido UX extremo a extremo.
"""

from __future__ import annotations

from pathlib import Path

from app.providers.registry import PROVIDER_INVENTORY
from app.providers.wiring_registry import KNOWN_GAPS, WIRING, validate_wiring

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "data-engine" / "app"


def test_registro_internamente_valido() -> None:
    assert validate_wiring() == []


def test_todo_proveedor_tiene_alta_de_cableado() -> None:
    proveedores = {card.key for card in PROVIDER_INVENTORY}
    cableados = {p.key for p in WIRING if p.tipo == "proveedor"}
    assert cableados == proveedores, (
        "alta de cableado obligatoria (docs/CABLEADO.md): "
        f"sin entrada={sorted(proveedores - cableados)} "
        f"sobran={sorted(cableados - proveedores)}"
    )


def test_consumidores_con_evidencia_real_en_codigo() -> None:
    vias_muertas: list[str] = []
    for productor in WIRING:
        for consumidor in productor.consumidores:
            archivo = REPO / consumidor.evidencia_archivo
            if not archivo.is_file():
                vias_muertas.append(
                    f"{productor.key}->{consumidor.nombre}: "
                    f"archivo ausente {consumidor.evidencia_archivo}"
                )
            elif consumidor.evidencia_simbolo not in archivo.read_text(
                encoding="utf-8", errors="ignore"
            ):
                vias_muertas.append(
                    f"{productor.key}->{consumidor.nombre}: símbolo "
                    f"{consumidor.evidencia_simbolo!r} ausente en "
                    f"{consumidor.evidencia_archivo}"
                )
    assert vias_muertas == []


def test_flags_declarados_existen_en_codigo() -> None:
    textos = [
        p.read_text(encoding="utf-8", errors="ignore")
        for p in APP.rglob("*.py")
    ]
    inexistentes = [
        f"{p.key}: {p.flag}"
        for p in WIRING
        if p.flag and not any(p.flag in texto for texto in textos)
    ]
    assert inexistentes == []


def test_huecos_conocidos_exactos_y_con_motivo() -> None:
    no_cableados = {p.key for p in WIRING if p.estado != "cableado"}
    assert set(KNOWN_GAPS) == no_cableados
    assert all(motivo.strip() for motivo in KNOWN_GAPS.values())
