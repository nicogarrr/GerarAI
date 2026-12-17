"""Veredictos del Strategy Lab en el Cerebro (PR-B): solo lo guardado.

El DSR ausente se declara N/D; los avisos del motor salen verbatim (umbrales
sin calibrar); sin estrategia nombrada y varias guardadas, se pide el nombre
en vez de adivinar.
"""

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base
from app.models.strategy_lab_verdict import StrategyLabVerdict
from app.services import brain_strategy_lab_tool as tool
from app.services.brain_strategy_lab_tool import answer_strategy_lab_question
from app.services.chat_service import ChatService


class _LLMCaido:
    name = "caido"

    async def complete(self, request):
        raise RuntimeError("proveedor caido")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


_SEQ = [0]


def _verdict(db, tenant=1, **over):
    _SEQ[0] += 1
    row = StrategyLabVerdict(
        tenant_id=tenant,
        run_key=over.get("run_key", f"run-{_SEQ[0]}"),
        strategy_key=over.get("strategy_key", "mom-12-1"),
        as_of=over.get("as_of", datetime(2026, 12, 5, tzinfo=UTC)),
        n_trials=over.get("n_trials", 12),
        n_obs=over.get("n_obs", 500),
        sr_periodo=over.get("sr_periodo", 0.08),
        sr0_periodo=over.get("sr0_periodo", 0.05),
        dsr=over.get("dsr", 0.97),
        veredicto=over.get("veredicto", "sin_senal_de_overfitting_detectada"),
        estado=over.get("estado", "ok"),
        avisos=over.get("avisos", ["Umbrales del veredicto sin calibrar con datos."]),
        raw=over.get("raw", {}),
        dedupe_key=over.get("dedupe_key", f"dk-{_SEQ[0]}"),
    )
    prev = db.info.get("tenant_id")
    if tenant != prev:
        db.info["tenant_id"] = tenant
    db.add(row)
    db.commit()
    if tenant != prev:
        db.info["tenant_id"] = prev
    return row


# --- routing ---------------------------------------------------------------


def test_sin_palabra_lab_devuelve_none(db):
    assert answer_strategy_lab_question(db, "dame el precio de ASTS") is None


def test_concepto_devuelve_none(db):
    assert answer_strategy_lab_question(db, "¿qué es el DSR?") is None
    assert answer_strategy_lab_question(db, "what is overfitting?") is None


def test_backtest_enruta(db):
    _verdict(db)
    resp = answer_strategy_lab_question(db, "¿cómo salió el backtest?")
    assert resp is not None and resp.llm_trace["path"] == "strategy_lab"


# --- contenido -------------------------------------------------------------


def test_veredicto_traducido_con_dsr_y_fecha(db):
    _verdict(db)
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert resp.confidence == 0
    assert "sin señal de overfitting detectada" in resp.answer
    assert "0.97" in resp.answer
    assert "05/12/2026" in resp.answer
    assert "12 pruebas" in resp.answer


def test_avisos_verbatim(db):
    _verdict(db)
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert "Umbrales del veredicto sin calibrar con datos." in resp.answer


def test_fecha_ausente_nd(db):
    _verdict(db, as_of=None)
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert "(N/D)" in resp.answer


def test_dsr_ausente_nd(db):
    _verdict(db, dsr=None, veredicto="no_calculable", estado="muestra_insuficiente")
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert "N/D" in resp.answer
    assert "no calculable" in resp.answer
    assert "0" not in resp.answer.split("DSR")[1].split("\n")[0]


def test_veredicto_desconocido_no_se_traduce(db):
    _verdict(db, veredicto=None, estado="formula_no_definida")
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert "no lo traduzco" in resp.answer
    assert "formula_no_definida" in resp.answer


def test_estrategia_nombrada(db):
    _verdict(db, strategy_key="mom-12-1", dedupe_key="dk-a")
    _verdict(
        db, strategy_key="rsi-2", dedupe_key="dk-b", dsr=0.3, veredicto="probablemente_ajustado_al_pasado"
    )
    resp = answer_strategy_lab_question(db, "¿qué tal la estrategia rsi-2 en el laboratorio?")
    assert "rsi-2" in resp.answer
    assert "probablemente ajustado al pasado" in resp.answer


def test_varias_sin_nombre_pide_nombre(db):
    _verdict(db, strategy_key="mom-12-1", dedupe_key="dk-a")
    _verdict(db, strategy_key="rsi-2", dedupe_key="dk-b")
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert resp.insufficient_data is True
    assert "nómbrala" in resp.answer
    assert "mom-12-1" in resp.answer and "rsi-2" in resp.answer


def test_sin_filas_hueco(db):
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert resp.insufficient_data is True and resp.confidence == 0
    assert "hueco declarado" in resp.answer


def test_no_mezcla_otro_tenant(db):
    _verdict(db, tenant=2)
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert resp.insufficient_data is True


def test_ingles(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    _verdict(db)
    resp = answer_strategy_lab_question(db, "is my backtest overfitted?")
    assert "no overfitting signal detected" in resp.answer
    assert "12 trials" in resp.answer


def test_ingles_hueco_sin_ingest(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    resp = answer_strategy_lab_question(db, "is my backtest overfitted?")
    assert "gap declared" in resp.answer
    assert "ingest" not in resp.answer


# --- wiring ----------------------------------------------------------------


def _chat(db, q):
    return asyncio.run(ChatService(_LLMCaido()).answer(db, q, "portfolio", None, use_jev=False))


def test_wiring_chat_sin_llm(db):
    _verdict(db)
    resp = _chat(db, "¿hay overfitting en mi estrategia?")
    assert "sin señal de overfitting detectada" in resp.answer


def test_wiring_excepcion_hace_rollback(db, monkeypatch):
    """Convención hermana: sesión sucia + conteo de rollbacks + la fila sucia
    no se cuela + la sesión sigue sirviendo otra pregunta."""
    from app.models import Company

    _verdict(db)
    rollbacks = []
    original_rollback = db.rollback
    monkeypatch.setattr(db, "rollback", lambda: (rollbacks.append(1), original_rollback()))

    def boom(db_, q):
        db_.add(
            Company(
                ticker="DIRTY",
                name="DIRTY",
                exchange="X",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        raise RuntimeError("tabla rota")

    monkeypatch.setattr(tool, "answer_strategy_lab_question", boom)
    resp = _chat(db, "¿hay overfitting en mi estrategia?")
    assert resp is not None and resp.answer
    assert rollbacks, "el wiring debe hacer rollback cuando el tool rompe la sesión"
    assert db.query(Company).filter(Company.ticker == "DIRTY").count() == 0

    monkeypatch.undo()  # devolver el tool real antes de la segunda pregunta
    resp2 = _chat(db, "¿hay overfitting en mi estrategia?")
    assert resp2 is not None and resp2.answer


def _ask(db, q="¿cómo salió el backtest?"):
    return answer_strategy_lab_question(db, q).answer


def _holdout(db, n):
    from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as E
    for i in range(1, n + 1):
        db.add(E(tenant_id=1, huella=f"h{i}", nombre=f"n{i}", orden=i, estado="ok", resultado={}))
    db.commit()


def test_coste_equilibrio_y_holdout_sin_evaluar(db):
    _verdict(db, raw={"lote": {"coste_lado_bp": 10.0, "coste_equilibrio_bp_lado": 25.5}})
    out = _ask(db)
    assert "Coste por lado: 10 bp (supuesto editable); coste de equilibrio: 25.5 bp." in out
    assert "Holdout sin evaluar todavía (ninguna estrategia)." in out and "Sesgo de supervivencia: NO_MEDIDO." in out


def test_equilibrio_no_calculable(db):
    _verdict(db, raw={"lote": {"coste_lado_bp": 10.0, "coste_equilibrio_bp_lado": None}})
    assert "coste de equilibrio: no calculable." in _ask(db)


def test_sin_lote_no_inventa_coste(db):
    _verdict(db, raw={})
    out = _ask(db)
    assert "Coste por lado" not in out and "Holdout sin evaluar todavía (ninguna estrategia)" in out


def test_libro_holdout_una_y_varias(db):
    _verdict(db)
    _holdout(db, 1)
    assert "Libro del holdout (todas las estrategias, no solo esta): 1 evaluación(es) final(es) con resultado." in _ask(db)
    from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as E
    db.add(E(tenant_id=1, huella="h2", nombre="n2", orden=2, estado="ok", resultado={}))
    db.commit()
    assert "2 evaluación(es) final(es) con resultado; contaminado desde el segundo intento." in _ask(db)


def test_libro_de_otro_tenant_no_cuenta(db):
    _verdict(db)
    from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as E
    db.info["tenant_id"] = 2
    db.add(E(tenant_id=2, huella="x", nombre="n", orden=1, estado="ok", resultado={}))
    db.commit()
    db.info["tenant_id"] = 1
    assert "Holdout sin evaluar todavía (ninguna estrategia)" in _ask(db)


def test_ingles_coste_y_holdout(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    _verdict(db, raw={"lote": {"coste_lado_bp": 10.0, "coste_equilibrio_bp_lado": None}})
    _holdout(db, 2)
    out = _ask(db)
    assert "Cost per side: 10 bp (editable assumption); break-even cost: not computable." in out
    assert "Holdout ledger (all strategies, not only this one): 2 final evaluation(s) with result; contaminated from the second attempt." in out
    assert "Survivorship bias: NOT MEASURED." in out
    monkeypatch.setattr(tool, "_english", lambda: True)
    _verdict(db, strategy_key="otra", raw={"lote": {"coste_lado_bp": 5.0, "coste_equilibrio_bp_lado": 7.0}})
    assert "break-even cost: 7 bp" in _ask(db, "dsr de otra")


def test_intentos_no_finales_no_cuentan_como_finales(db):
    from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as E
    _verdict(db)
    for i, estado in enumerate(["ok", "en_curso", "muestra_insuficiente"], start=1):
        db.add(E(tenant_id=1, huella=f"q{i}", nombre=f"n{i}", orden=i, estado=estado, resultado={}))
    db.commit()
    out = _ask(db)
    assert "1 evaluación(es) final(es) con resultado, 2 otro(s) intento(s) (en curso, fallidos o sin muestra)" in out
    assert "contaminado desde el segundo intento." in out
    db.query(E).delete()
    db.add(E(tenant_id=1, huella="z", nombre="n", orden=1, estado="en_curso", resultado={}))
    db.commit()
    assert "0 evaluación(es) final(es) con resultado, 1 otro(s) intento(s)" in _ask(db)


def test_sin_tabla_del_libro_degrada(db):
    from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as E
    _verdict(db)
    E.__table__.drop(db.get_bind())
    out = _ask(db)
    assert "Libro del holdout: no disponible (migración pendiente)." in out and "Veredicto guardado" in out


def test_sin_tabla_del_libro_ingles(db, monkeypatch):
    from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as E
    monkeypatch.setattr(tool, "_english", lambda: True)
    _verdict(db)
    E.__table__.drop(db.get_bind())
    assert "Holdout ledger: unavailable (migration pending)." in _ask(db)


def test_libro_filtra_por_tenant_explicitamente(db):
    from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as E
    _verdict(db)
    for i, tenant in enumerate([2, 2, 3], start=1):
        db.info["tenant_id"] = tenant
        db.add(E(tenant_id=tenant, huella=f"t{i}", nombre="n", orden=i, estado="ok", resultado={}))
        db.commit()
    db.info["tenant_id"] = 1
    # La sesion de test no acota sola (solo lo hace la de la app): el filtro explicito es lo que aisla.
    assert "(ninguna estrategia)" in _ask(db)


def test_libro_usa_el_predicado_explicito_de_tenant(db, monkeypatch):
    from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as E
    _verdict(db)
    db.add(E(tenant_id=1, huella="a", nombre="n", orden=1, estado="ok", resultado={}))
    db.commit()
    pedidos = []
    real = tool.tenant_filters

    def espia(sesion, *modelos):
        pedidos.append(modelos)
        return real(sesion, *modelos)

    monkeypatch.setattr(tool, "tenant_filters", espia)
    assert "1 evaluación(es) final(es)" in _ask(db)
    assert (E,) in pedidos
    # Un predicado explicito que excluye la fila gana: la capa de la sesion no sustituye a la explicita.
    monkeypatch.setattr(tool, "tenant_filters", lambda s, *m: [E.tenant_id == 99] if m == (E,) else real(s, *m))
    assert "(ninguna estrategia)" in _ask(db)


def test_varias_corridas_de_la_misma_estrategia_da_la_mas_reciente(db):
    _verdict(db, strategy_key="hmp04", dsr=0.1, as_of=datetime(2026, 1, 1, tzinfo=UTC))
    _verdict(db, strategy_key="hmp04", dsr=0.2, as_of=datetime(2026, 2, 1, tzinfo=UTC))
    _verdict(db, strategy_key="otra", dsr=0.3)
    out = _ask(db, "dsr de hmp04")
    assert "**hmp04**" in out and "DSR 0.2," in out


def test_dos_estrategias_nombradas_no_se_adivina(db):
    _verdict(db, strategy_key="hmp04")
    _verdict(db, strategy_key="hmp09")
    out = _ask(db, "dsr de hmp04 y hmp09")
    assert "nómbrala" in out and "**" not in out


def test_orden_por_fecha_y_luego_id_con_nulos_al_final(db):
    _verdict(db, dsr=0.1, as_of=datetime(2026, 3, 1, tzinfo=UTC))   # id menor, fecha mas reciente
    _verdict(db, dsr=0.2, as_of=datetime(2026, 1, 1, tzinfo=UTC))
    _verdict(db, dsr=0.3, as_of=None)
    assert "DSR 0.1," in _ask(db)


def test_desempate_por_id_con_la_misma_fecha(db):
    mismo = datetime(2026, 3, 1, tzinfo=UTC)
    _verdict(db, dsr=0.1, as_of=mismo)
    _verdict(db, dsr=0.2, as_of=mismo)
    assert "DSR 0.2," in _ask(db)


def test_pregunta_vacia_en_find_verdict_no_nombra_nada(db):
    _verdict(db, strategy_key="xxxx")
    _verdict(db, strategy_key="otra")
    assert tool._find_verdict(db, None) is None


def test_veredictos_usan_el_predicado_explicito_de_tenant(db, monkeypatch):
    _verdict(db)
    real = tool.tenant_filters
    monkeypatch.setattr(tool, "tenant_filters", lambda s, *m: [m[0].tenant_id == 99] if m == (StrategyLabVerdict,)
                        else real(s, *m))
    assert "No tengo ningún veredicto del Laboratorio guardado" in _ask(db)


def test_formatos_exactos():
    dia = datetime(2026, 12, 5, 13, 0, tzinfo=UTC)
    assert tool._fmt_day(dia, False) == "05/12/2026" and tool._fmt_day(dia, True) == "2026-12-05"
    assert tool._fmt_day(None, False) == "N/D" and tool._fmt_day(None, True) == "N/D"
    assert tool._fmt_num(None) == "N/D"
    assert (tool._fmt_num(0.97), tool._fmt_num(1.0), tool._fmt_num(10), tool._fmt_num(0.12345)) == (
        "0.97", "1", "10", "0.1235")


def _lineas(db, q="¿cómo salió el backtest?"):
    return _ask(db, q).split("\n")


def test_lineas_exactas_del_libro_en_es_y_en(db, monkeypatch):
    from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as E
    _verdict(db)
    assert "Holdout sin evaluar todavía (ninguna estrategia)." in _lineas(db)
    monkeypatch.setattr(tool, "_english", lambda: True)
    assert "Holdout not evaluated yet (any strategy)." in _lineas(db)
    E.__table__.drop(db.get_bind())
    assert "Holdout ledger: unavailable (migration pending)." in _lineas(db)
    monkeypatch.setattr(tool, "_english", lambda: False)
    assert "Libro del holdout: no disponible (migración pendiente)." in _lineas(db)


def test_supervivencia_y_libro_en_ingles_exactos(db, monkeypatch):
    from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as E
    _verdict(db)
    assert "Sesgo de supervivencia: NO_MEDIDO." in _lineas(db)
    monkeypatch.setattr(tool, "_english", lambda: True)
    assert "Survivorship bias: NOT MEASURED." in _lineas(db)
    db.add(E(tenant_id=1, huella="a", nombre="n", orden=1, estado="ok", resultado={}))
    db.commit()
    assert ("Holdout ledger (all strategies, not only this one): 1 final evaluation(s) with result."
            in _lineas(db))
    db.add(E(tenant_id=1, huella="b", nombre="n", orden=2, estado="en_curso", resultado={}))
    db.commit()
    assert ("Holdout ledger (all strategies, not only this one): 1 final evaluation(s) with result, "
            "1 other attempt(s) (in progress, failed or short sample) that also spent holdout; "
            "contaminated from the second attempt.") in _lineas(db)


def test_varias_estrategias_sin_nombre_lista_cada_una_una_vez(db, monkeypatch):
    for key in ("b", "a", "b", "a", "a"):
        _verdict(db, strategy_key=key)
    assert _ask(db) == "No nombras estrategia y tengo varias guardadas (a, b); nómbrala."
    monkeypatch.setattr(tool, "_english", lambda: True)
    assert _ask(db) == "You name no strategy and I have several saved (a, b); name one."


def test_sin_veredictos_mensaje_exacto_en_ingles(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    assert _ask(db) == ("I have no saved Strategy Lab verdict yet "
                        "(gap declared; verdicts are saved when a run closes).")


_TRACE = {"path": "strategy_lab", "provider_calls": 0, "generated": False}


def test_respuesta_sin_veredicto_completa(db):
    r = answer_strategy_lab_question(db, "¿cómo salió el backtest?")
    assert r.answer == "No tengo ningún veredicto del Laboratorio guardado todavía (hueco declarado; se guardan al cerrar un run)."
    assert (r.confidence, r.insufficient_data, r.llm_trace, r.sources) == (0, True, _TRACE, [])


def test_respuesta_con_veredicto_completa(db):
    saved = _verdict(db, strategy_key="hmp04")
    r = answer_strategy_lab_question(db, "¿cómo salió el backtest?")
    assert (r.confidence, r.insufficient_data, r.llm_trace) == (0, False, _TRACE)
    assert r.sources == [{
        "type": "strategy_lab_verdict", "id": saved.id,
        "title": "Veredicto Lab hmp04", "url": "/propicks/estrategias",
    }]


def test_varias_sin_nombre_respuesta_completa(db):
    _verdict(db, strategy_key="a")
    _verdict(db, strategy_key="b")
    r = answer_strategy_lab_question(db, "¿cómo salió el backtest?")
    assert (r.confidence, r.insufficient_data, r.llm_trace, r.sources) == (0, True, _TRACE, [])


def test_linea_de_veredicto_exacta_es_en_con_y_sin_pruebas(db, monkeypatch):
    dia = datetime(2026, 12, 5, 13, 0, tzinfo=UTC)
    _verdict(db, veredicto="dudoso", dsr=0.2, n_trials=None, as_of=dia)
    assert "Veredicto guardado (05/12/2026): dudoso, DSR 0.2." in _lineas(db)
    monkeypatch.setattr(tool, "_english", lambda: True)
    assert "Saved verdict (2026-12-05): doubtful, DSR 0.2." in _lineas(db)
    db.query(StrategyLabVerdict).delete()
    _verdict(db, veredicto="dudoso", dsr=0.2, n_trials=12, as_of=dia)
    assert "Saved verdict (2026-12-05): doubtful, DSR 0.2, 12 trials." in _lineas(db)
    monkeypatch.setattr(tool, "_english", lambda: False)
    assert "Veredicto guardado (05/12/2026): dudoso, DSR 0.2, 12 pruebas." in _lineas(db)


def test_estado_desconocido_en_ingles_y_espanol(db, monkeypatch):
    _verdict(db, veredicto="inventado", estado="raro")
    assert "Veredicto guardado: el motor devolvió un estado no reconocido (raro); no lo traduzco." in _lineas(db)
    monkeypatch.setattr(tool, "_english", lambda: True)
    assert "Saved verdict: the engine returned an unrecognized state (raro); I don't translate it." in _lineas(db)


def test_cabecera_y_lineas_de_avisos_exactas(db, monkeypatch):
    _verdict(db, avisos=["uno", "dos"])
    assert _lineas(db)[-3:] == ["Avisos del motor (verbatim):", "- uno", "- dos"]
    monkeypatch.setattr(tool, "_english", lambda: True)
    assert _lineas(db)[-3:] == ["Engine warnings (verbatim):", "- uno", "- dos"]
    db.query(StrategyLabVerdict).delete()
    _verdict(db, avisos=[])
    assert not any("verbatim" in linea for linea in _lineas(db))
    assert tool.answer_strategy_lab_question(db, "¿cómo salió el backtest?").sources[0]["url"] == "/propicks/estrategias"
