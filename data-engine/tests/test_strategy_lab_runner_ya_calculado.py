"""Disparo de auditoria idempotente: mismo panel, sin recalcular el lote.

La pagina /propicks/estrategias dispara POST /runs a demanda. Si el
panel exacto (huella) ya tiene veredicto de las tres candidatas, el
runner devuelve ``ya_calculado`` sin correr ``run_lote`` otra vez; con
datos nuevos la huella cambia y la clave ya no coincide.
"""

from __future__ import annotations

from types import SimpleNamespace

from app.services import strategy_lab_runner as runner
from app.services.strategy_lab_candidatas import (
    benchmark_spy_vol10,
    hmp04_erc_filtro12m,
    hmp09_erc_filtro12m_vol10,
)


class _FakeDb:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self, _stmt):
        return SimpleNamespace(all=lambda: list(self._rows))


def _panel():
    return {"estado": "ok", "fechas": ["2026-12-11"], "precios": {},
            "tipos": {}, "huella": "a" * 64, "avisos": []}


def test_ya_calculado_no_recalcula(monkeypatch):
    nombres = [hmp04_erc_filtro12m().nombre, hmp09_erc_filtro12m_vol10().nombre,
               benchmark_spy_vol10().nombre]
    rows = [SimpleNamespace(strategy_key=n, veredicto="dudoso",
                            estado="ok", dsr=0.5) for n in nombres]
    monkeypatch.setattr(runner, "cargar_panel", lambda db: _panel())

    def _boom(*args, **kwargs):
        raise AssertionError("run_lote no debe correr si ya hay veredicto")

    monkeypatch.setattr(runner, "run_lote", _boom)
    out = runner.ejecutar_lote(_FakeDb(rows), tenant_id=1)
    assert out["estado"] == "ya_calculado"
    assert len(out["veredictos"]) == 3
    assert all(v["creada"] is False for v in out["veredictos"])


def test_sin_veredictos_previos_si_corre(monkeypatch):
    monkeypatch.setattr(runner, "cargar_panel", lambda db: _panel())
    called = {}

    def _lote(candidatas, fechas, precios, tipos, *, holdout, seed):
        called["n"] = len(candidatas)
        return {"estado": "ok", "metodo": "x", "contador_total": 3,
                "n_sesiones": 1, "fin_exploracion": None, "pbo": None,
                "avisos": [], "candidatas": []}

    monkeypatch.setattr(runner, "run_lote", _lote)
    out = runner.ejecutar_lote(_FakeDb([]), tenant_id=1)
    assert called["n"] == 3
    assert out["estado"] == "ok"
    assert out["veredictos"] == []
