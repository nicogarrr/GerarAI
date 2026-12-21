"""``_resultado_veredicto``: forma exacta de lo que se guarda, sin correr el lote (rapido)."""
from __future__ import annotations

from app.services import strategy_lab_runner as rn

LOTE = {"metodo": "lote_v1", "contador_total": 7, "n_sesiones": 1500, "fin_exploracion": 996,
        "pbo": {"valor": 0.2}, "avisos": ["a-lote"]}
FILA = {"estado": "ok", "avisos": ["a-fila"], "metricas": {"sharpe": 0.5}, "delta_sharpe_vs_benchmark": 0.1,
        "bate_benchmark": True, "rotacion_anual": 1.5, "coste_lado": 0.001,
        "coste_equilibrio_bp_lado": 25.0}


def test_con_dsr_conserva_el_dsr_y_junta_avisos_sin_duplicar():
    dsr = {"estado": "ok", "veredicto": "dudoso", "dsr": 0.9, "avisos": ["a-dsr", "a-lote"]}
    out = rn._resultado_veredicto({**FILA, "dsr": dsr}, LOTE)
    assert out["veredicto"] == "dudoso" and out["dsr"] == 0.9 and out["estado"] == "ok"
    assert out["avisos"] == ["a-dsr", "a-lote", "a-fila"]
    assert dsr["avisos"] == ["a-dsr", "a-lote"]  # no muta la entrada


def test_sin_dsr_es_no_calculable_con_el_estado_de_la_fila():
    out = rn._resultado_veredicto({**FILA, "estado": "muestra_insuficiente"}, LOTE)
    assert (out["estado"], out["veredicto"]) == ("muestra_insuficiente", "no_calculable")
    assert out["avisos"] == ["a-fila", "a-lote"]


def test_sin_dsr_ni_estado_declara_no_declarado():
    out = rn._resultado_veredicto({"avisos": []}, {"avisos": []})
    assert (out["estado"], out["veredicto"], out["avisos"]) == ("no_declarado", "no_calculable", [])


def test_bloque_lote_exacto():
    lote = rn._resultado_veredicto(FILA, LOTE)["lote"]
    assert lote.pop("comprobaciones")["n_comprobaciones"] == 9
    assert lote == {
        "metodo": "lote_v1", "contador_total": 7, "es_benchmark": False, "n_pruebas": None,
        "n_sesiones": 1500, "fin_exploracion": 996,
        "estado_candidata": "ok", "metricas": {"sharpe": 0.5}, "delta_sharpe_vs_benchmark": 0.1,
        "bate_benchmark": True, "rotacion_anual": 1.5, "estabilidad_tramos": None,
        "coste_lado_bp": 10.0,
        "coste_equilibrio_bp_lado": 25.0, "pbo": {"valor": 0.2}, "prereg": None, "auditoria": None}


def test_sin_coste_no_inventa_bp_y_campos_ausentes_son_none():
    lote = rn._resultado_veredicto({"estado": "ok", "avisos": []}, {"avisos": []})["lote"]
    assert lote["coste_lado_bp"] is None
    assert all(lote[k] is None for k in (
        "metodo", "contador_total", "n_sesiones", "fin_exploracion", "metricas", "delta_sharpe_vs_benchmark",
        "bate_benchmark", "rotacion_anual", "coste_equilibrio_bp_lado", "pbo", "prereg", "auditoria"))
    assert lote["estado_candidata"] == "ok"


def test_sin_ningun_aviso_en_las_entradas_queda_lista_vacia():
    out = rn._resultado_veredicto({"estado": "ok", "dsr": {"veredicto": "x"}}, {})
    assert out["avisos"] == []
    sin_dsr = rn._resultado_veredicto({"estado": "ok"}, {})
    assert sin_dsr["avisos"] == [] and set(sin_dsr) == {"estado", "veredicto", "avisos", "lote"}


def test_prereg_se_guarda_tal_cual_en_el_bloque_lote():
    prereg = {"estado": "preregistrada", "sha": "ab" * 32, "datos_nuevos": True}
    assert rn._resultado_veredicto(FILA, LOTE, prereg)["lote"]["prereg"] == prereg
    expl = {"estado": "exploratoria", "aviso": "x"}
    assert rn._resultado_veredicto(FILA, LOTE, expl)["lote"]["prereg"] is expl


def test_verde_con_fallos_se_degrada_a_dudoso():
    # Regresion: «Sin senal de sobreajuste» con comprobaciones en Falla
    # (sin pre-registro ya es una). El DSR solo no da el verde. El runner
    # real siempre pasa el prereg de estado_prereg: sin registro es
    # «exploratoria» (Falla); None seria «sin dato» (nd, no falla).
    dsr = {"estado": "ok", "veredicto": "sin_senal_de_overfitting_detectada", "dsr": 0.9999, "avisos": []}
    out = rn._resultado_veredicto({**FILA, "dsr": dsr}, LOTE, {"estado": "exploratoria"})
    assert out["lote"]["comprobaciones"]["n_falla"] >= 1
    assert out["veredicto"] == "dudoso"
    assert any("degradado a dudoso" in a for a in out["avisos"])


def test_benchmark_es_referencia_sin_veredicto_ni_dsr():
    dsr = {"estado": "ok", "veredicto": "sin_senal_de_overfitting_detectada", "dsr": 0.9999, "avisos": []}
    out = rn._resultado_veredicto({**FILA, "dsr": dsr, "es_benchmark": True}, LOTE)
    assert out["veredicto"] == "referencia" and out["dsr"] is None
    assert out["lote"]["es_benchmark"] is True
