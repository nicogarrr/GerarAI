"""Sorpresa de BPA recalculada desde el par mostrado (auditorias 9/10/11,
hallazgo 8): 1,87 frente a 1,79 es +4,5 % (la ficha ponia +4,3 %) y 1,62
frente a 1,56 es +3,8 % (ponia +3,6 %). La cifra del proveedor se calculaba
con valores sin redondear y no cuadraba con las cifras de la propia tabla.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from datetime import date as _date

from app.models.entities import Base
from app.services.company_events_service import (
    CompanyEventsService,
    _eps_surprise_percent,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _service(db):
    return CompanyEventsService(
        db,
        calendar_fetcher=lambda *_: None,
        eps_history_fetcher=lambda *_: None,
    )


def test_casos_de_la_auditoria():
    assert _eps_surprise_percent(1.87, 1.79) == 4.5
    assert _eps_surprise_percent(1.62, 1.56) == 3.8


def test_bpa_redondeado_y_estimaciones_negativas():
    assert _eps_surprise_percent(1.8655, 1.7886) == 4.5
    assert _eps_surprise_percent(-0.804, -1.004) == 20.0
    assert _eps_surprise_percent(-1.205, -1.005) == -19.8


def test_sin_par_completo_o_estimacion_visible_cero_no_hay_sorpresa():
    assert _eps_surprise_percent(1.87, None) is None
    assert _eps_surprise_percent(None, 1.79) is None
    assert _eps_surprise_percent(1.87, 0.004) is None
    assert _eps_surprise_percent(None, None) is None

def test_history_recalcula_y_no_inventa_sin_par(db):
    service = _service(db)
    history = service._history(
        [
            {"date": "2026-10-28", "quarter": 3, "year": 2026,
             "epsEstimate": 1.7886, "epsActual": 1.8655,
             "revenueEstimate": None, "revenueActual": None},
            {"date": "2026-07-30", "quarter": 2, "year": 2026,
             "epsEstimate": 1.56, "epsActual": 1.62,
             "revenueEstimate": None, "revenueActual": None},
            {"date": "2026-04-29", "quarter": 1, "year": 2026,
             "epsEstimate": None, "epsActual": 1.40,
             "revenueEstimate": None, "revenueActual": None},
        ],
        [
            {"period": "2026-10-28", "quarter": 3, "year": 2026,
             "estimate": 1.79, "actual": 1.87, "surprisePercent": 4.3},
        ],
        today=_date(2026, 12, 11),
    )
    by_period = {row["period"]: row for row in history}
    assert by_period["2026-10-28"]["eps_surprise_percent"] == 4.5
    assert by_period["2026-07-30"]["eps_surprise_percent"] == 3.8
    assert by_period["2026-04-29"]["eps_surprise_percent"] is None
