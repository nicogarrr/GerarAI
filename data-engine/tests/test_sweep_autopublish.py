"""Autopublicacion guardada de las tesis del barrido (opcion B de Nico)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services import thesis_approval_service as svc

CONFIRMED = [{"label": "Próximos resultados", "date": "2999-12-20", "source": "earnings_calendar", "confirmed": True}]


def _thesis(status="final", margin=Decimal("0.30"), tid=11, catalysts=CONFIRMED):
    return SimpleNamespace(id=tid, status=status, margin_of_safety=margin, catalysts=catalysts)


class _Db:
    def __init__(self):
        self.rollbacks = 0

    def rollback(self):
        self.rollbacks += 1


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.delenv("THESIS_SWEEP_AUTOPUBLISH", raising=False)
    monkeypatch.setattr(svc, "apply_approval_decision", lambda db, tid, decision, via="x", out=None: seen.append((tid, decision, via)))
    return seen


def test_final_con_margen_acotado_se_publica_con_via_etiquetada(calls):
    assert svc.auto_publish_swept_thesis(_Db(), _thesis()) is True
    assert calls == [(11, svc.DECISION_APPROVE, "universe-sweep")]


@pytest.mark.parametrize("status", ["draft", "insufficient_data", "draft_failed_audit", "published", "changes_requested", None])
def test_nunca_publica_otro_estado(calls, status):
    assert svc.auto_publish_swept_thesis(_Db(), _thesis(status=status)) is False
    assert calls == []


@pytest.mark.parametrize(
    "margin,expected",
    [(None, False), (Decimal("1.0"), True), (Decimal("-1.0"), True), (Decimal("1.01"), False), (Decimal("-1.01"), False), (Decimal("0"), True)],
)
def test_tope_de_margen_en_ambos_signos_e_inclusivo(calls, margin, expected):
    assert svc.auto_publish_swept_thesis(_Db(), _thesis(margin=margin)) is expected
    assert len(calls) == (1 if expected else 0)


@pytest.mark.parametrize("value,enabled", [(None, True), ("1", True), ("true", True), ("", True), ("0", False), ("false", False), ("OFF", False), (" no ", False)])
def test_interruptor_por_entorno(monkeypatch, value, enabled):
    if value is None:
        monkeypatch.delenv("THESIS_SWEEP_AUTOPUBLISH", raising=False)
    else:
        monkeypatch.setenv("THESIS_SWEEP_AUTOPUBLISH", value)
    assert svc.auto_publish_enabled() is enabled


def test_interruptor_apagado_no_publica(calls, monkeypatch):
    monkeypatch.setenv("THESIS_SWEEP_AUTOPUBLISH", "0")
    assert svc.auto_publish_swept_thesis(_Db(), _thesis()) is False
    assert calls == []


def test_fallo_de_la_aprobacion_no_lanza_y_hace_rollback(monkeypatch):
    monkeypatch.delenv("THESIS_SWEEP_AUTOPUBLISH", raising=False)

    def boom(*a, **k):
        raise ValueError("inputs inferidos")

    monkeypatch.setattr(svc, "apply_approval_decision", boom)
    db = _Db()
    assert svc.auto_publish_swept_thesis(db, _thesis()) is False
    assert db.rollbacks == 1


def test_constantes_de_la_decision():
    assert svc.AUTO_PUBLISH_MAX_ABS_MARGIN == 1.0
    assert svc.AUTO_PUBLISH_VIA == "universe-sweep"


def _cat(**kw):
    base = {"label": "x", "date": "2999-12-20", "source": "official_catalyst"}
    base.update(kw)
    return base


@pytest.mark.parametrize(
    "catalysts,expected",
    [
        (None, False),
        ([], False),
        ("no-es-lista", False),
        (["texto"], False),
        ([_cat(estimated=True)], False),
        ([_cat(source="sec_filing_cadence", estimated=True)], False),
        ([_cat(date=None)], False),
        ([_cat(date="  ")], False),
        ([_cat(source="earnings_calendar")], False),
        ([_cat(source="earnings_calendar", confirmed=False)], False),
        ([_cat(source="earnings_calendar", confirmed=True)], True),
        ([_cat()], True),
        ([_cat(source="dividend_calendar")], True),
        ([_cat(estimated=False)], True),
        ([_cat(estimated=True), _cat(source="earnings_calendar", confirmed=True)], True),
    ],
)
def test_solo_se_autopublica_con_catalizador_confirmado(calls, catalysts, expected):
    assert svc.auto_publish_swept_thesis(_Db(), _thesis(catalysts=catalysts)) is expected
    assert len(calls) == (1 if expected else 0)


TODAY = date(2026, 12, 5)


@pytest.mark.parametrize(
    "item,expected",
    [
        (_cat(date="2026-12-05"), True),
        (_cat(date="2026-12-06"), True),
        (_cat(date="2026-12-04"), False),
        (_cat(date="2025-01-15"), False),
        (_cat(date="2026-12-05T10:00:00"), True),
        (_cat(date="2026-12-04T23:59:00"), False),
        (_cat(date="no-es-fecha"), False),
        (_cat(date=20261231), False),
        (_cat(source="earnings_calendar", confirmed=True, date="2026-12-04"), False),
        (_cat(source="earnings_calendar", confirmed=True, date="2026-12-05"), True),
        (_cat(source="dividend_calendar", date="2026-12-04"), False),
        (_cat(source="dividend_calendar", date="2026-12-05"), True),
        (_cat(source="official_catalyst", date="2026-11-01"), False),
    ],
)
def test_el_catalizador_es_un_evento_por_venir(item, expected):
    assert svc.is_confirmed_catalyst(item, TODAY) is expected
    assert svc.has_confirmed_catalyst([item], TODAY) is expected


def test_sin_today_usa_la_fecha_de_hoy():
    from datetime import timedelta

    assert svc.is_confirmed_catalyst(_cat(date=(date.today() + timedelta(days=1)).isoformat())) is True
    assert svc.is_confirmed_catalyst(_cat(date=(date.today() - timedelta(days=1)).isoformat())) is False


def test_today_inyectado_manda_sobre_el_reloj_real():
    far = date(2999, 1, 1)
    item = _cat(date="2998-12-31")
    assert svc.is_confirmed_catalyst(item) is True
    assert svc.is_confirmed_catalyst(item, far) is False
    assert svc.has_confirmed_catalyst([item]) is True
    assert svc.has_confirmed_catalyst([item], far) is False
