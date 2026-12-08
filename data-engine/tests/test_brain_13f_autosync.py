"""El 13F sin datos del Cerebro encola la descarga como la pantalla /investors.

Antes solo list_investors y la ruta ownership encolaban el sync; quien
preguntaba al Cerebro sin haber abierto /investors recibia el N/D para
siempre. Ahora el propio N/D encola (mismo actor, mismo cooldown) y lo
declara; si no se puede encolar, sale el N/D de siempre sin inventar.
"""

from unittest.mock import Mock

from sqlalchemy.orm import Session

from app.services import brain_13f_tools as brain
from app.services import investor_autosync
from app.services import investor_portfolio as portfolios


def _sin_datos(monkeypatch, queued):
    monkeypatch.setattr(portfolios, "investor_portfolio", Mock(return_value={"status": "sin_datos"}))
    sync = Mock(return_value=queued)
    monkeypatch.setattr(investor_autosync, "maybe_autosync_holdings", sync)
    return sync


def test_sin_datos_encola_y_lo_declara(monkeypatch):
    sync = _sin_datos(monkeypatch, queued=True)
    answer = brain.answer_13f_question(Mock(spec=Session), "¿Qué dice el 13F de Buffett este trimestre?")
    assert answer is not None
    sync.assert_called_once()
    assert "Acabo de pedir su descarga a la SEC" in answer.answer
    assert "vuelve a preguntar en unos minutos" in answer.answer
    assert "todavía no hay ningún 13F ingerido de este gestor" in answer.answer  # el motivo se sigue diciendo


def test_sin_datos_encola_y_lo_declara_en(monkeypatch):
    _sin_datos(monkeypatch, queued=True)
    monkeypatch.setattr(brain, "_english", lambda: True)
    answer = brain.answer_13f_question(Mock(spec=Session), "What does Buffett's latest 13F say?")
    assert answer is not None
    assert "I have just requested the download from the SEC" in answer.answer
    assert "no 13F has been ingested" in answer.answer


def test_sin_encolar_sale_el_nd_de_siempre(monkeypatch):
    sync = _sin_datos(monkeypatch, queued=False)
    answer = brain.answer_13f_question(Mock(spec=Session), "¿Qué dice el 13F de Buffett este trimestre?")
    assert answer is not None
    sync.assert_called_once()  # se intenta; el cooldown o la falta de Redis deciden
    assert "Acabo de pedir" not in answer.answer
    assert answer.answer.startswith("N/D: falta el 13F de Berkshire Hathaway")


def test_cola_rota_no_rompe_la_respuesta(monkeypatch):
    monkeypatch.setattr(portfolios, "investor_portfolio", Mock(return_value={"status": "sin_datos"}))
    boom = Mock(side_effect=RuntimeError("redis caido"))
    monkeypatch.setattr(investor_autosync, "maybe_autosync_holdings", boom)
    answer = brain.answer_13f_question(Mock(spec=Session), "¿Qué dice el 13F de Buffett este trimestre?")
    assert answer is not None
    assert "Acabo de pedir" not in answer.answer
    assert "N/D: falta el 13F" in answer.answer


def test_con_datos_no_se_encola(monkeypatch):
    monkeypatch.setattr(
        portfolios,
        "investor_portfolio",
        Mock(
            return_value={
                "status": "ok",
                "as_of": "2026-06-30",
                "coverage": "ok",
                "positions": [
                    {
                        "issuer": "Local Inc",
                        "shares": {"value": 100},
                        "value_usd": {"value": 200},
                        "weight_pct": None,
                    }
                ],
                "movements": [],
            }
        ),
    )
    sync = Mock(return_value=True)
    monkeypatch.setattr(investor_autosync, "maybe_autosync_holdings", sync)
    answer = brain.answer_13f_question(Mock(spec=Session), "¿Qué dice el 13F de Buffett este trimestre?")
    assert answer is not None
    sync.assert_not_called()
    assert "100 acciones" in answer.answer


def test_body_none_no_encola(monkeypatch):
    monkeypatch.setattr(portfolios, "investor_portfolio", Mock(return_value=None))
    sync = Mock(return_value=True)
    monkeypatch.setattr(investor_autosync, "maybe_autosync_holdings", sync)
    answer = brain.answer_13f_question(Mock(spec=Session), "¿Qué dice el 13F de Buffett este trimestre?")
    assert answer is not None
    sync.assert_not_called()
    assert "N/D: falta el 13F" in answer.answer
    assert "Acabo de pedir" not in answer.answer


def test_estado_anomalo_no_ok_no_encola(monkeypatch):
    # Un estado distinto de "sin_datos" y de "ok" (p. ej. "partial") es
    # conservador: N/D de siempre, sin tocar la cola.
    monkeypatch.setattr(portfolios, "investor_portfolio", Mock(return_value={"status": "partial"}))
    sync = Mock(return_value=True)
    monkeypatch.setattr(investor_autosync, "maybe_autosync_holdings", sync)
    answer = brain.answer_13f_question(Mock(spec=Session), "¿Qué dice el 13F de Buffett este trimestre?")
    assert answer is not None
    sync.assert_not_called()
    assert "N/D: falta el 13F" in answer.answer
