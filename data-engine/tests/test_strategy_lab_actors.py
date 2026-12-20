"""Actor del holdout: cierra sesion siempre, no reintenta y traduce HoldoutYaUsado."""
import pytest

from app.services import strategy_lab_holdout_store as st
from app.services.strategy_lab_holdout_ledger import HoldoutYaUsado
from app.workers import dramatiq_app as w
from app.workers import strategy_lab_actors as a


class _DB:
    def __init__(self):
        self.seen = []

    def rollback(self):
        self.seen.append("rollback")

    def close(self):
        self.seen.append("closed")


@pytest.fixture
def db(monkeypatch):
    d = _DB()
    monkeypatch.setattr(a, "_session", lambda *x: d)
    return d


def test_sin_reintentos():
    assert a.evaluar_holdout_lab.options["max_retries"] == 0


def test_ok(monkeypatch, db):
    monkeypatch.setattr(st, "evaluar_holdout_persistido", lambda d, t, n: {"estado": "ok", "nombre": n})
    out = a.evaluar_holdout_lab.fn("hmp04_erc_filtro12m", tenant_id=7)
    assert out == {"estado": "ok", "nombre": "hmp04_erc_filtro12m", "actor": "evaluar_holdout_lab", "tenant_id": 7}
    assert db.seen == ["closed"]


def test_ya_usado(monkeypatch, db):
    def boom(*x):
        raise HoldoutYaUsado("ya")
    monkeypatch.setattr(st, "evaluar_holdout_persistido", boom)
    out = a.evaluar_holdout_lab.fn("x", tenant_id=7)
    assert out["estado"] == "holdout_ya_usado" and out["detalle"] == "ya" and db.seen == ["rollback", "closed"]


def test_error_generico(monkeypatch, db):
    def boom(*x):
        raise RuntimeError("fallo")
    monkeypatch.setattr(st, "evaluar_holdout_persistido", boom)
    monkeypatch.setattr(a, "_handle_actor_error", lambda n, e: {"status": "caught", "n": n})
    assert a.evaluar_holdout_lab.fn("x") == {"status": "caught", "n": "evaluar_holdout_lab"}
    assert db.seen == ["rollback", "closed"]


def test_sesion_falla(monkeypatch):
    def boom(*x):
        raise RuntimeError("sin sesion")
    monkeypatch.setattr(a, "_session", boom)
    monkeypatch.setattr(a, "_handle_actor_error", lambda n, e: {"status": "caught"})
    assert a.evaluar_holdout_lab.fn("x") == {"status": "caught"}


def test_registrado_en_dramatiq_app():
    assert w.broker.get_declared_actors() >= {"evaluar_holdout_lab", "ejecutar_lote_lab"}


def test_lote_sin_flag_corre_igual_que_el_manual(monkeypatch, db):
    # Regresion: el flag nace a 0 en compose y solo gateaba la corrida
    # programada, asi que Estrategia nunca tenia veredicto salvo clic.
    from app.services import strategy_lab_runner as runner
    monkeypatch.delenv("CAVAAI_ENABLE_STRATEGY_LAB", raising=False)
    monkeypatch.setattr(runner, "ejecutar_lote",
                        lambda d, t: {"estado": "ok", "veredictos": [{"estrategia": "a"}]})
    out = a.ejecutar_lote_lab.fn(tenant_id=7, user_id="u1")
    assert out == {"estado": "ok", "faltan": [], "veredictos": 1,
                   "actor": "ejecutar_lote_lab", "tenant_id": 7}
    assert db.seen == ["closed"]


def test_lote_ok_resume_veredictos(monkeypatch, db):
    from app.services import strategy_lab_runner as runner
    monkeypatch.setattr(runner, "ejecutar_lote",
                        lambda d, t: {"estado": "ok", "veredictos": [{"estrategia": "a"}, {"estrategia": "b"}]})
    out = a.ejecutar_lote_lab.fn(tenant_id=7, user_id="u1")
    assert out == {"estado": "ok", "faltan": [], "veredictos": 2,
                   "actor": "ejecutar_lote_lab", "tenant_id": 7}
    assert db.seen == ["closed"]


def test_lote_datos_pendientes_no_escribe(monkeypatch, db):
    from app.services import strategy_lab_runner as runner
    monkeypatch.setattr(runner, "ejecutar_lote",
                        lambda d, t: {"estado": "datos_pendientes", "faltan": ["DTB3"], "veredictos": []})
    out = a.ejecutar_lote_lab.fn(tenant_id=7)
    assert out["estado"] == "datos_pendientes" and out["faltan"] == ["DTB3"] and out["veredictos"] == 0
    assert db.seen == ["closed"]
