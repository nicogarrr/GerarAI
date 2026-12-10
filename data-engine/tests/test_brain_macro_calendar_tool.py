"""Cerebro: calendario macro oficial de EE. UU. (FOMC + BLS) en vivo.

Dobles inyectados sobre ``get_macro_events``; nunca red real.
"""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

from app.services import brain_macro_calendar_tool
from app.services.brain_live_tools import LIVE_FAILURES
from app.services.brain_macro_calendar_tool import answer_macro_calendar_question

_CPI = {
    "kind": "cpi",
    "date": "2026-12-10",
    "start_date": "2026-12-10",
    "time_et": "8:30",
    "title": "IPC de EE. UU. (inflación)",
    "detail": None,
    "source": "BLS",
    "source_url": "https://www.bls.gov/schedule/news_release/",
    "label": "OFICIAL",
}
_EMPLOYMENT = {
    "kind": "employment",
    "date": "2026-12-18",
    "start_date": "2026-12-18",
    "time_et": "8:30",
    "title": "Informe de empleo de EE. UU.",
    "detail": None,
    "source": "BLS",
    "source_url": "https://www.bls.gov/schedule/news_release/",
    "label": "OFICIAL",
}
_FOMC = {
    "kind": "fomc",
    "date": "2027-01-27",
    "start_date": "2027-01-26",
    "time_et": None,
    "title": "Reunión del FOMC (decisión de tipos)",
    "detail": "Con proyecciones económicas",
    "source": "Reserva Federal",
    "source_url": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
    "label": "OFICIAL",
}
_EVENTS = [_CPI, _EMPLOYMENT, _FOMC]

_FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
_BLS_URL = "https://www.bls.gov/schedule/news_release/"


def _source(name, url, status="ready", covered="2027-06-30"):
    return {
        "name": name,
        "url": url,
        "status": status,
        "fetched_at": "2026-12-08T20:00:00+00:00",
        "covered_until": covered,
    }


def _payload(status="ready", events=None, sources=None):
    events = list(_EVENTS if events is None else events)
    return {
        "status": status,
        "from": "2026-12-08",
        "to": "2027-02-08",
        "total": len(events),
        "events": events,
        "sources": (
            [
                _source("Reserva Federal (FOMC)", _FOMC_URL),
                _source("BLS", _BLS_URL),
            ]
            if sources is None
            else sources
        ),
    }


@pytest.fixture(autouse=True)
def _allow_live(monkeypatch):
    monkeypatch.setattr(brain_macro_calendar_tool, "_live_calls_allowed", lambda: True)


@pytest.fixture(autouse=True)
def _freeze_today(monkeypatch):
    """Reloj congelado: la zona es obligatoria (UTC explícita, nunca naive)."""

    class FrozenDateTime:
        @staticmethod
        def now(tz):
            assert tz is not None, "la hora debe ser consciente de zona (UTC)"
            from datetime import datetime as real

            return real(2026, 12, 8, 12, 0, tzinfo=tz)

    monkeypatch.setattr(brain_macro_calendar_tool, "datetime", FrozenDateTime)


@pytest.fixture
def fake_calendar(monkeypatch):
    """Doble del servicio; registra las llamadas y permite excepciones."""
    box = {"payload": _payload(), "calls": []}

    async def fetch(start, end):
        box["calls"].append((start, end))
        payload = box["payload"]
        if isinstance(payload, Exception):
            raise payload
        return payload

    monkeypatch.setattr(brain_macro_calendar_tool, "get_macro_events", fetch)
    return box


@pytest.fixture
def fake_ecb_calendar(monkeypatch):
    """Doble del calendario del BCE: 4 reuniones, la primera ya pasada."""

    async def fetch():
        return [
            (date(2026, 10, 29), "Governing Council of the ECB: monetary policy meeting (Day 1)"),
            (date(2026, 10, 30), "Governing Council of the ECB: monetary policy meeting (Day 2)"),
            (date(2027, 2, 3), "Governing Council of the ECB: monetary policy meeting (Day 1)"),
            (date(2027, 2, 4), "Governing Council of the ECB: monetary policy meeting (Day 2)"),
            (date(2027, 3, 17), "Governing Council of the ECB: monetary policy meeting (Day 1)"),
            (date(2027, 3, 18), "Governing Council of the ECB: monetary policy meeting (Day 2)"),
        ]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_ecb_calendar", fetch)


@pytest.fixture
def fake_boe_calendar(monkeypatch):
    """Doble del calendario del BoE: una pasada y tres futuras (tope 2)."""

    async def fetch():
        return [
            (date(2026, 11, 5), True),
            (date(2026, 12, 17), False),
            (date(2027, 2, 4), True),
            (date(2027, 3, 18), False),
        ]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_boe_calendar", fetch)


@pytest.fixture
def fake_boj_calendar(monkeypatch):
    """Doble del calendario del BoJ: una pasada y tres futuras (tope 2)."""

    async def fetch():
        return [
            (date(2026, 10, 29), date(2026, 10, 30), True),
            (date(2026, 12, 17), date(2026, 12, 18), False),
            (date(2027, 1, 21), date(2027, 1, 22), True),
            (date(2027, 3, 17), date(2027, 3, 18), False),
        ]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_boj_calendar", fetch)


@pytest.fixture
def fake_rba_calendar(monkeypatch):
    """Doble del calendario del RBA: una pasada, una EN CURSO hoy y dos más."""

    async def fetch():
        return [
            (date(2026, 11, 2), date(2026, 11, 3)),
            (date(2026, 12, 7), date(2026, 12, 8)),
            (date(2027, 2, 8), date(2027, 2, 9)),
            (date(2027, 3, 22), date(2027, 3, 23)),
        ]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_rba_calendar", fetch)


@pytest.fixture
def fake_pboc_lpr(monkeypatch):
    """Doble del histórico del LPR: última fijación 20 nov 2026, 3.00/3.50."""

    async def fetch():
        return (date(2026, 11, 20), "3.00", "3.50")

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_pboc_lpr_last", fetch)


@pytest.fixture
def fake_snb_calendar(monkeypatch):
    """Doble de la agenda del SNB: una pasada y tres futuras (tope 2)."""

    async def fetch():
        return [
            (date(2026, 9, 24), "09:30"),
            (date(2026, 12, 10), "09:30"),
            (date(2027, 3, 18), "09:30"),
            (date(2027, 6, 24), "09:30"),
        ]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_snb_calendar", fetch)


@pytest.fixture
def fake_nb_calendar(monkeypatch):
    """Doble del calendario del Norges Bank: una pasada y tres futuras."""

    async def fetch():
        return [
            (date(2026, 11, 5), "10:00", False),
            (date(2026, 12, 17), "10:00", True),
            (date(2027, 1, 21), "10:00", False),
            (date(2027, 3, 18), "10:00", True),
        ]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_nb_calendar", fetch)


@pytest.fixture
def fake_rb_calendar(monkeypatch):
    """Doble del calendario del Riksbank: una pasada y cuatro futuras (tope 3)."""

    async def fetch():
        return [
            (date(2026, 11, 4), date(2026, 11, 5), "09:30", False),
            (date(2026, 12, 15), date(2026, 12, 16), "09:30", True),
            (date(2027, 2, 2), date(2027, 2, 3), "09:30", False),
            (date(2027, 3, 23), date(2027, 3, 24), "09:30", True),
            (date(2027, 5, 4), date(2027, 5, 5), "09:30", False),
        ]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_rb_calendar", fetch)


@pytest.fixture
def fake_bcb_calendar(monkeypatch):
    """Doble del calendario del Copom: una pasada y cuatro futuras (tope 3)."""

    async def fetch():
        return [
            (date(2026, 11, 3), date(2026, 11, 4)),
            (date(2026, 12, 8), date(2026, 12, 9)),
            (date(2027, 1, 26), date(2027, 1, 27)),
            (date(2027, 3, 16), date(2027, 3, 17)),
            (date(2027, 4, 27), date(2027, 4, 28)),
        ]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_bcb_calendar", fetch)


def test_cpi_question_lists_next_cpi_exact_answer_and_contract(fake_calendar):
    response = asyncio.run(answer_macro_calendar_question("¿Cuándo sale el próximo CPI?"))
    assert response is not None
    assert response.answer == (
        "Próximas fechas oficiales de IPC de EE. UU. (inflación):\n"
        "- IPC de EE. UU. (inflación): 10 dic 2026, 8:30 ET (fuente oficial: BLS).\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )
    assert response.model == "deterministic"
    assert response.confidence == 0.9
    assert response.prompt_version == "brain-macro-calendar-v1"
    assert response.llm_trace == {"path": "macro_calendar_live", "provider_calls": 0, "generated": False}
    assert response.sources == [
        {
            "type": "macro_calendar",
            "id": "macro_calendar:Reserva Federal (FOMC)",
            "title": "Reserva Federal (FOMC) (official calendar)",
            "url": _FOMC_URL,
        },
        {
            "type": "macro_calendar",
            "id": "macro_calendar:BLS",
            "title": "BLS (official calendar)",
            "url": _BLS_URL,
        },
    ]
    # La ventana pedida: de hoy (congelado) a hoy + 62 días.
    assert fake_calendar["calls"] == [(date(2026, 12, 8), date(2027, 2, 8))]


def test_fetch_timeout_is_hard_capped(monkeypatch, fake_calendar):
    calls = {}
    real_wait_for = asyncio.wait_for

    async def spy(coro, timeout):
        calls["timeout"] = timeout
        return await real_wait_for(coro, timeout=timeout)

    monkeypatch.setattr(asyncio, "wait_for", spy)
    asyncio.run(answer_macro_calendar_question("¿Cuándo sale el próximo CPI?"))
    assert calls["timeout"] == 8.0


def test_employment_question_lists_only_employment_releases(fake_calendar):
    response = asyncio.run(answer_macro_calendar_question("¿cuándo salen las próximas nóminas no agrícolas?"))
    assert response.answer == (
        "Próximas fechas oficiales de informe de empleo de EE. UU.:\n"
        "- Informe de empleo de EE. UU.: 18 dic 2026, 8:30 ET (fuente oficial: BLS).\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )


def test_english_fomc_question_answers_exact_english(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    response = asyncio.run(answer_macro_calendar_question("when is the next FOMC meeting?"))
    assert response.answer == (
        "Next official FOMC meeting dates:\n"
        "- FOMC meeting (rate decision): Jan 27, 2027 (official source: Reserva Federal).\n"
        "Official calendars queried right now; always confirm the time zone (ET)."
    )


def test_generic_us_calendar_question_lists_next_events_across_kinds(fake_calendar):
    response = asyncio.run(
        answer_macro_calendar_question("¿cómo viene el calendario macro de EE.UU. las próximas semanas?")
    )
    assert response.answer == (
        "Próximas fechas oficiales del calendario macro de EE. UU. (FOMC y BLS):\n"
        "- IPC de EE. UU. (inflación): 10 dic 2026, 8:30 ET (fuente oficial: BLS).\n"
        "- Informe de empleo de EE. UU.: 18 dic 2026, 8:30 ET (fuente oficial: BLS).\n"
        "- Reunión del FOMC (decisión de tipos): 27 ene 2027 (fuente oficial: Reserva Federal).\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )


def test_generic_question_shows_at_most_five_events(fake_calendar):
    many = [
        {**_CPI, "date": f"2026-12-{10 + i:02d}", "title": f"Publicación {i}", "kind": "cpi"}
        for i in range(7)
    ]
    fake_calendar["payload"] = _payload(events=many)
    response = asyncio.run(answer_macro_calendar_question("¿qué fechas macro de EE.UU. vienen?"))
    assert response.answer.count("\n- ") == 5


def test_kind_question_shows_at_most_three_events(fake_calendar):
    many = [{**_CPI, "date": f"2026-12-{10 + i:02d}", "title": f"IPC {i}"} for i in range(5)]
    fake_calendar["payload"] = _payload(events=many)
    response = asyncio.run(answer_macro_calendar_question("¿cuándo sale el próximo CPI?"))
    assert response.answer.count("\n- ") == 3


def test_multi_topic_question_answers_every_topic(fake_calendar):
    """«El informe de empleo y la reunión de la Fed»: responde AMBOS, en el
    orden de solape de tipos; omitir uno sin decirlo sería mentir."""
    response = asyncio.run(
        answer_macro_calendar_question("¿cuándo sale el informe de empleo y la reunión de la Fed?")
    )
    assert response.answer == (
        "Próximas fechas oficiales de reuniones del FOMC:\n"
        "- Reunión del FOMC (decisión de tipos): 27 ene 2027 (fuente oficial: Reserva Federal).\n"
        "Próximas fechas oficiales de informe de empleo de EE. UU.:\n"
        "- Informe de empleo de EE. UU.: 18 dic 2026, 8:30 ET (fuente oficial: BLS).\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )
    assert "IPC" not in response.answer


def test_multi_topic_question_answers_every_topic_english(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    response = asyncio.run(
        answer_macro_calendar_question("when is the next CPI release and the FOMC meeting?")
    )
    assert response.answer == (
        "Next official FOMC meeting dates:\n"
        "- FOMC meeting (rate decision): Jan 27, 2027 (official source: Reserva Federal).\n"
        "Next official US CPI dates:\n"
        "- US CPI (inflation): Dec 10, 2026, 8:30 ET (official source: BLS).\n"
        "Official calendars queried right now; always confirm the time zone (ET)."
    )


def test_multi_topic_declares_absence_of_the_missing_one(fake_calendar):
    fake_calendar["payload"] = _payload(events=[_FOMC])
    response = asyncio.run(answer_macro_calendar_question("¿cuándo sale el IPC y el FOMC?"))
    assert response.answer == (
        "Próximas fechas oficiales de reuniones del FOMC:\n"
        "- Reunión del FOMC (decisión de tipos): 27 ene 2027 (fuente oficial: Reserva Federal).\n"
        "No hay publicaciones programadas de IPC de EE. UU. (inflación) entre el 8 dic 2026 "
        "y el 8 feb 2027 en el calendario oficial.\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )


def test_multi_topic_fails_closed_if_one_requested_source_is_down(fake_calendar):
    fake_calendar["payload"] = _payload(
        status="partial",
        events=[_FOMC],
        sources=[
            _source("Reserva Federal (FOMC)", _FOMC_URL),
            _source("BLS", _BLS_URL, status="unavailable", covered=None),
        ],
    )
    sink = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo sale el IPC y el FOMC?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario oficial de BLS"]


def test_effect_impact_question_is_none(fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("qué efecto tiene el CPI cuando sale al alza")) is None
    assert (
        asyncio.run(answer_macro_calendar_question("what impact does the CPI release have on markets?"))
        is None
    )
    assert (
        asyncio.run(
            answer_macro_calendar_question("¿cómo afecta el informe de empleo al mercado cuando se publica?")
        )
        is None
    )


def test_concept_question_is_none(fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿qué es el FOMC y cuándo se reúne?")) is None
    assert asyncio.run(answer_macro_calendar_question("what is the BLS and when does it publish?")) is None


def test_value_question_is_none(fake_calendar):
    assert (
        asyncio.run(answer_macro_calendar_question("¿a cuánto está el CPI y cuándo sale el próximo?")) is None
    )
    assert (
        asyncio.run(answer_macro_calendar_question("what's the current CPI and when is the next one?"))
        is None
    )
    assert (
        asyncio.run(
            answer_macro_calendar_question("¿cuál fue el último dato de inflación y cuándo sale el próximo?")
        )
        is None
    )


def test_prediction_question_is_none(fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo bajará la Fed los tipos?")) is None
    assert asyncio.run(answer_macro_calendar_question("when will the Fed cut rates?")) is None


def test_europe_question_is_none(fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BCE y la Fed?")) is None
    assert asyncio.run(answer_macro_calendar_question("when do the ECB and the Fed meet?")) is None


def test_earnings_question_is_none(fake_calendar):
    assert (
        asyncio.run(answer_macro_calendar_question("¿cuándo son los resultados de Apple y el próximo FOMC?"))
        is None
    )
    assert asyncio.run(answer_macro_calendar_question("when are Apple's earnings and the next FOMC?")) is None


def test_non_macro_question_is_none(fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo cobro el dividendo?")) is None
    assert asyncio.run(answer_macro_calendar_question("precio de AAPL")) is None
    # Término macro USA sin marcador de fecha/calendario tampoco es su pregunta.
    assert asyncio.run(answer_macro_calendar_question("el FOMC decidió mantener tipos")) is None


def test_empty_or_missing_question_is_none(fake_calendar):
    assert asyncio.run(answer_macro_calendar_question(None)) is None
    assert asyncio.run(answer_macro_calendar_question("")) is None
    assert asyncio.run(answer_macro_calendar_question("   ")) is None


def test_partial_coverage_is_declared(fake_calendar):
    fake_calendar["payload"] = _payload(
        status="partial",
        sources=[
            _source("Reserva Federal (FOMC)", _FOMC_URL, status="partial", covered="2026-12-31"),
            _source("BLS", _BLS_URL),
        ],
    )
    response = asyncio.run(answer_macro_calendar_question("¿cuándo es el próximo FOMC?"))
    assert response.answer == (
        "Próximas fechas oficiales de reuniones del FOMC:\n"
        "- Reunión del FOMC (decisión de tipos): 27 ene 2027 (fuente oficial: Reserva Federal).\n"
        "El calendario oficial de Reserva Federal (FOMC) solo llega hasta el 31 dic 2026; "
        "más allá de esa fecha no se puede descartar que haya más publicaciones.\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )


def test_partial_coverage_declared_in_english(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    fake_calendar["payload"] = _payload(
        status="partial",
        sources=[
            _source("Reserva Federal (FOMC)", _FOMC_URL),
            _source("BLS", _BLS_URL, status="partial", covered="2026-12-31"),
        ],
    )
    response = asyncio.run(answer_macro_calendar_question("when is the next CPI release?"))
    assert response.answer == (
        "Next official US CPI dates:\n"
        "- US CPI (inflation): Dec 10, 2026, 8:30 ET (official source: BLS).\n"
        "The official BLS calendar only goes as far as Dec 31, 2026; beyond that date "
        "it cannot be ruled out that more releases exist.\n"
        "Official calendars queried right now; always confirm the time zone (ET)."
    )


def test_one_source_down_is_declared_and_the_other_answers(fake_calendar):
    # BLS caída y PRIMERA en la lista: un «break» en vez de «continue»
    # perdería la cita del FOMC que viene detrás.
    fake_calendar["payload"] = _payload(
        status="partial",
        events=[_FOMC],
        sources=[
            _source("BLS", _BLS_URL, status="unavailable", covered=None),
            _source("Reserva Federal (FOMC)", _FOMC_URL),
        ],
    )
    response = asyncio.run(answer_macro_calendar_question("¿cuándo es el próximo FOMC?"))
    assert response.answer == (
        "Próximas fechas oficiales de reuniones del FOMC:\n"
        "- Reunión del FOMC (decisión de tipos): 27 ene 2027 (fuente oficial: Reserva Federal).\n"
        "BLS no responde ahora mismo; sus fechas no se muestran.\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )
    assert [c["url"] for c in response.sources] == [_FOMC_URL]


def test_one_source_down_declared_in_english(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    fake_calendar["payload"] = _payload(
        status="partial",
        events=[_FOMC],
        sources=[
            _source("BLS", _BLS_URL, status="unavailable", covered=None),
            _source("Reserva Federal (FOMC)", _FOMC_URL),
        ],
    )
    response = asyncio.run(answer_macro_calendar_question("when is the next FOMC meeting?"))
    assert response.answer == (
        "Next official FOMC meeting dates:\n"
        "- FOMC meeting (rate decision): Jan 27, 2027 (official source: Reserva Federal).\n"
        "BLS did not answer right now; its dates are not shown.\n"
        "Official calendars queried right now; always confirm the time zone (ET)."
    )


def test_all_sources_down_fails_closed_with_live_notice(fake_calendar):
    fake_calendar["payload"] = _payload(
        status="unavailable",
        events=[],
        sources=[
            _source("BLS", _BLS_URL, status="unavailable", covered=None),
            _source("Reserva Federal (FOMC)", _FOMC_URL, status="unavailable", covered=None),
        ],
    )
    sink = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo es el próximo FOMC?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario macro oficial de EE. UU. (FOMC y BLS)"]


def test_all_sources_down_fails_closed_with_live_notice_english(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    fake_calendar["payload"] = _payload(
        status="unavailable",
        events=[],
        sources=[_source("BLS", _BLS_URL, status="unavailable", covered=None)],
    )
    sink = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("when is the next CPI release?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["the official US macro calendar (FOMC and BLS)"]


def test_fetch_exception_fails_closed_with_live_notice_and_logs(fake_calendar, monkeypatch):
    fake_calendar["payload"] = RuntimeError("red caída")
    warnings = []

    def spy_warning(message, **kwargs):
        warnings.append((message, kwargs))

    monkeypatch.setattr(brain_macro_calendar_tool.logger, "warning", spy_warning)
    sink = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo es el próximo CPI?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario macro oficial de EE. UU. (FOMC y BLS)"]
    assert warnings == [("macro calendar fetch failed", {"exc_info": True})]


def test_no_events_in_window_declares_honest_absence(fake_calendar):
    fake_calendar["payload"] = _payload(events=[])
    response = asyncio.run(answer_macro_calendar_question("¿cuándo es el próximo CPI?"))
    assert response.answer == (
        "No hay publicaciones programadas de IPC de EE. UU. (inflación) "
        "entre el 8 dic 2026 y el 8 feb 2027 en el calendario oficial.\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )


def test_no_events_in_window_declares_honest_absence_english(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    fake_calendar["payload"] = _payload(events=[])
    response = asyncio.run(answer_macro_calendar_question("when is the next CPI release?"))
    assert response.answer == (
        "There are no scheduled releases for US CPI between Dec 8, 2026 and "
        "Feb 8, 2027 in the official calendar.\n"
        "Official calendars queried right now; always confirm the time zone (ET)."
    )


def test_no_events_generic_question_honest_absence(fake_calendar):
    fake_calendar["payload"] = _payload(events=[])
    response = asyncio.run(answer_macro_calendar_question("¿qué fechas macro de EE.UU. vienen?"))
    assert response.answer == (
        "No hay publicaciones programadas entre el 8 dic 2026 y el 8 feb 2027 "
        "en el calendario oficial.\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )


def test_no_events_generic_question_honest_absence_english(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    fake_calendar["payload"] = _payload(events=[])
    response = asyncio.run(answer_macro_calendar_question("what U.S. macro dates are coming?"))
    assert response.answer == (
        "There are no scheduled releases between Dec 8, 2026 and Feb 8, 2027 "
        "in the official calendar.\n"
        "Official calendars queried right now; always confirm the time zone (ET)."
    )


def test_event_without_title_or_source_renders_empty_never_invented(fake_calendar):
    bare = {"kind": "cpi", "date": "2026-12-10", "time_et": None}
    fake_calendar["payload"] = _payload(events=[bare], sources=[])
    response = asyncio.run(answer_macro_calendar_question("¿cuándo sale el próximo CPI?"))
    assert response.answer == (
        "Próximas fechas oficiales de IPC de EE. UU. (inflación):\n"
        "- : 10 dic 2026 (fuente oficial: ).\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )
    assert response.sources == []


def test_unknown_kind_keeps_original_title_in_english(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    weird = {
        "kind": "xyz",
        "date": "2026-12-15",
        "time_et": None,
        "title": "Publicación rara",
        "source": "BLS",
    }
    fake_calendar["payload"] = _payload(events=[weird])
    response = asyncio.run(answer_macro_calendar_question("when is the next BLS release?"))
    assert response.answer == (
        "Next official US macro calendar dates (FOMC and BLS):\n"
        "- Publicación rara: Dec 15, 2026 (official source: BLS).\n"
        "Official calendars queried right now; always confirm the time zone (ET)."
    )


def test_source_without_url_adds_no_citation(fake_calendar):
    fake_calendar["payload"] = _payload(
        events=[_FOMC],
        sources=[_source("Reserva Federal (FOMC)", None)],
    )
    response = asyncio.run(answer_macro_calendar_question("¿cuándo es el próximo FOMC?"))
    assert response.sources == []


def test_guard_off_is_none(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_live_calls_allowed", lambda: False)
    assert asyncio.run(answer_macro_calendar_question("¿cuándo es el próximo CPI?")) is None


def test_chat_service_routes_macro_calendar_questions(monkeypatch, fake_calendar):
    """Cableado: /api/chat intenta la herramienta tras la macro europea en
    vivo y antes del resto de rutas."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base
    from app.services.chat_service import ChatService

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        response = asyncio.run(ChatService().answer(db, "¿Cuándo sale el próximo CPI?", "portfolio", None))
    assert "IPC de EE. UU. (inflación)" in response.answer
    assert response.llm_trace["path"] == "macro_calendar_live"


_JOLTS = {
    "kind": "jolts",
    "date": "2026-12-09",
    "start_date": "2026-12-09",
    "time_et": "10:00",
    "title": "JOLTS: ofertas de empleo",
    "detail": None,
    "source": "BLS",
    "source_url": _BLS_URL,
    "label": "OFICIAL",
}
_ECI = {
    "kind": "eci",
    "date": "2027-01-29",
    "start_date": "2027-01-29",
    "time_et": "8:30",
    "title": "Índice de costes laborales",
    "detail": None,
    "source": "BLS",
    "source_url": _BLS_URL,
    "label": "OFICIAL",
}
_PPI = {
    "kind": "ppi",
    "date": "2026-12-11",
    "start_date": "2026-12-11",
    "time_et": "8:30",
    "title": "IPP de EE. UU. (precios al productor)",
    "detail": None,
    "source": "BLS",
    "source_url": _BLS_URL,
    "label": "OFICIAL",
}


def test_jolts_question_classifies_as_jolts_not_employment(fake_calendar):
    fake_calendar["payload"] = _payload(events=[_JOLTS, _EMPLOYMENT])
    response = asyncio.run(
        answer_macro_calendar_question("¿cuándo sale el próximo JOLTS de ofertas de empleo?")
    )
    assert response.answer == (
        "Próximas fechas oficiales de JOLTS (ofertas de empleo):\n"
        "- JOLTS: ofertas de empleo: 9 dic 2026, 10:00 ET (fuente oficial: BLS).\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )


def test_eci_question_classifies_as_eci_not_employment(fake_calendar):
    fake_calendar["payload"] = _payload(events=[_ECI, _EMPLOYMENT])
    response = asyncio.run(
        answer_macro_calendar_question("¿cuándo sale el próximo índice de costes laborales?")
    )
    assert response.answer == (
        "Próximas fechas oficiales de índice de costes laborales:\n"
        "- Índice de costes laborales: 29 ene 2027, 8:30 ET (fuente oficial: BLS).\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )


def test_eci_english_classifies_as_eci_not_employment(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    fake_calendar["payload"] = _payload(events=[_ECI, _EMPLOYMENT])
    response = asyncio.run(answer_macro_calendar_question("when is the next Employment Cost Index release?"))
    assert response.answer == (
        "Next official Employment Cost Index dates:\n"
        "- Employment Cost Index: Jan 29, 2027, 8:30 ET (official source: BLS).\n"
        "Official calendars queried right now; always confirm the time zone (ET)."
    )


def test_ppi_question_classifies_as_ppi(fake_calendar):
    fake_calendar["payload"] = _payload(events=[_PPI, _CPI])
    response = asyncio.run(answer_macro_calendar_question("¿cuándo sale el próximo IPP?"))
    assert response.answer == (
        "Próximas fechas oficiales de IPP de EE. UU. (precios al productor):\n"
        "- IPP de EE. UU. (precios al productor): 11 dic 2026, 8:30 ET (fuente oficial: BLS).\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )


def test_english_employment_branch(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    response = asyncio.run(answer_macro_calendar_question("when is the next employment report?"))
    assert response.answer == (
        "Next official US Employment Situation report dates:\n"
        "- US Employment Situation report: Dec 18, 2026, 8:30 ET (official source: BLS).\n"
        "Official calendars queried right now; always confirm the time zone (ET)."
    )


def test_fedex_is_not_the_fed(fake_calendar):
    assert (
        asyncio.run(answer_macro_calendar_question("¿cuál es la fecha de pago del dividendo de Fed Ex?"))
        is None
    )
    assert asyncio.run(answer_macro_calendar_question("when is the next FedEx earnings release?")) is None


def test_option_expiry_is_not_a_release_date(fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo vence mi opción sobre el IPC?")) is None
    assert asyncio.run(answer_macro_calendar_question("when does my CPI option expire?")) is None


def test_uncovered_fed_topics_are_none(fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo publica la Fed el balance?")) is None
    assert asyncio.run(answer_macro_calendar_question("when does the Fed publish its minutes?")) is None
    assert asyncio.run(answer_macro_calendar_question("¿cuándo salen las actas del FOMC?")) is None


def test_kind_source_down_fails_closed(fake_calendar):
    fake_calendar["payload"] = _payload(
        status="partial",
        events=[_FOMC],
        sources=[
            _source("Reserva Federal (FOMC)", _FOMC_URL),
            _source("BLS", _BLS_URL, status="unavailable", covered=None),
        ],
    )
    sink = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo sale el próximo CPI?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario oficial de BLS"]


def test_kind_source_down_fails_closed_english(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    fake_calendar["payload"] = _payload(
        status="partial",
        events=[_FOMC],
        sources=[
            _source("Reserva Federal (FOMC)", _FOMC_URL),
            _source("BLS", _BLS_URL, status="unavailable", covered=None),
        ],
    )
    sink = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("when is the next CPI release?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["the official BLS calendar"]


def test_fomc_source_down_fails_closed_on_fomc_question(fake_calendar):
    fake_calendar["payload"] = _payload(
        status="partial",
        events=[_CPI],
        sources=[
            _source("Reserva Federal (FOMC)", _FOMC_URL, status="unavailable", covered=None),
            _source("BLS", _BLS_URL),
        ],
    )
    sink = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo es el próximo FOMC?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario oficial de Reserva Federal (FOMC)"]


def test_kind_partial_without_events_says_not_in_covered_stretch(fake_calendar):
    fake_calendar["payload"] = _payload(
        status="partial",
        events=[],
        sources=[
            _source("Reserva Federal (FOMC)", _FOMC_URL),
            _source("BLS", _BLS_URL, status="partial", covered="2026-12-31"),
        ],
    )
    response = asyncio.run(answer_macro_calendar_question("¿cuándo sale el próximo CPI?"))
    assert response.answer == (
        "No consta ninguna publicación de IPC de EE. UU. (inflación) en el tramo "
        "cubierto del calendario oficial, que llega hasta el 31 dic 2026; más allá "
        "de esa fecha no se puede descartar que haya una.\n"
        "El calendario oficial de BLS solo llega hasta el 31 dic 2026; más allá de "
        "esa fecha no se puede descartar que haya más publicaciones.\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )
    assert "No hay publicaciones programadas" not in response.answer


def test_kind_partial_without_events_says_not_in_covered_stretch_english(monkeypatch, fake_calendar):
    monkeypatch.setattr(brain_macro_calendar_tool, "_english", lambda: True)
    fake_calendar["payload"] = _payload(
        status="partial",
        events=[],
        sources=[
            _source("Reserva Federal (FOMC)", _FOMC_URL),
            _source("BLS", _BLS_URL, status="partial", covered="2026-12-31"),
        ],
    )
    response = asyncio.run(answer_macro_calendar_question("when is the next CPI release?"))
    assert response.answer == (
        "No US CPI appears in the covered stretch of the official calendar, "
        "which only goes as far as Dec 31, 2026; beyond that date it cannot be "
        "ruled out that one exists.\n"
        "The official BLS calendar only goes as far as Dec 31, 2026; beyond that "
        "date it cannot be ruled out that more releases exist.\n"
        "Official calendars queried right now; always confirm the time zone (ET)."
    )


def test_jolts_and_employment_together_answer_both(fake_calendar):
    fake_calendar["payload"] = _payload(events=[_JOLTS, _EMPLOYMENT])
    response = asyncio.run(answer_macro_calendar_question("¿cuándo sale el JOLTS y el informe de empleo?"))
    assert response.answer == (
        "Próximas fechas oficiales de JOLTS (ofertas de empleo):\n"
        "- JOLTS: ofertas de empleo: 9 dic 2026, 10:00 ET (fuente oficial: BLS).\n"
        "Próximas fechas oficiales de informe de empleo de EE. UU.:\n"
        "- Informe de empleo de EE. UU.: 18 dic 2026, 8:30 ET (fuente oficial: BLS).\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )


def test_kind_source_absent_from_payload_still_answers_honestly(fake_calendar):
    """La fuente del tipo pedido no viene en la respuesta del servicio (ni
    siquiera como unavailable): no es fail-closed, es ausencia declarada."""
    fake_calendar["payload"] = _payload(events=[], sources=[_source("Reserva Federal (FOMC)", _FOMC_URL)])
    response = asyncio.run(answer_macro_calendar_question("¿cuándo sale el próximo CPI?"))
    assert response.answer == (
        "No hay publicaciones programadas de IPC de EE. UU. (inflación) entre el 8 dic 2026 "
        "y el 8 feb 2027 en el calendario oficial.\n"
        "Calendarios oficiales consultados ahora mismo; horas en horario del este (ET)."
    )


def test_kinds_for_adjacent_spans_do_not_consume(monkeypatch):
    """Borde del solape: un tramo que termina justo donde empieza otro NO lo
    consume (son dos temas). Patrones sintéticos para fijar el borde exacto."""
    import re as _re

    monkeypatch.setattr(
        brain_macro_calendar_tool,
        "_KIND_RES",
        (("alfa", _re.compile("ab")), ("beta", _re.compile("cd"))),
    )
    assert brain_macro_calendar_tool._kinds_for("abcd") == ["alfa", "beta"]
    monkeypatch.setattr(
        brain_macro_calendar_tool,
        "_KIND_RES",
        (("alfa", _re.compile("cd")), ("beta", _re.compile("ab"))),
    )
    assert brain_macro_calendar_tool._kinds_for("abcd") == ["alfa", "beta"]


# --- Rama BCE: calendario oficial del Consejo de Gobierno --------------------


def test_bce_nombrado_responde_su_calendario(fake_ecb_calendar):
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el BCE?"))
    assert response is not None
    # Solo reuniones futuras (la de octubre de 2026 no puede aparecer),
    # Day 1 y Day 2 presentados como una sola reunión, máximo dos.
    assert response.answer == (
        "Próximas reuniones de política monetaria del BCE (calendario oficial):\n"
        "- 3 feb 2027 y 4 feb 2027: reunión de política monetaria; la decisión y "
        "la rueda de prensa son el segundo día.\n"
        "- 17 mar 2027 y 18 mar 2027: reunión de política monetaria; la decisión y "
        "la rueda de prensa son el segundo día.\n"
        "Calendario oficial consultado ahora mismo."
    )
    assert response.model == "deterministic"
    assert response.sources[0]["url"] == (
        "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"
    )
    assert "BLS" not in response.answer and "FOMC" not in response.answer


def test_bce_en_ingles(monkeypatch, fake_ecb_calendar):
    from app.core import i18n

    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(answer_macro_calendar_question("when does the ECB meet next?"))
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Next ECB monetary policy meetings (official calendar):" in response.answer
    assert "Feb 3, 2027 and Feb 4, 2027" in response.answer
    assert "ecb.europa.eu" in response.sources[0]["url"]


def test_bce_mixta_con_fed_es_none(fake_ecb_calendar, fake_calendar):
    # Mixta: responder solo la parte europea omitiendo la Fed sería mentir.
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BCE y la Fed?")) is None
    assert asyncio.run(answer_macro_calendar_question("when do the ECB and the Fed meet?")) is None


def test_euribor_no_es_esta_rama(fake_ecb_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se publica el euríbor?")) is None
    assert (
        asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el BCE y cuándo sale el euríbor?"))
        is None
    )


def test_bce_caido_fail_closed(monkeypatch, fake_ecb_calendar):
    async def _down():
        return None

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_ecb_calendar", _down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el BCE?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario oficial del Consejo de Gobierno del BCE"]


def test_bce_sin_reuniones_futuras_fail_closed(monkeypatch, fake_ecb_calendar):
    async def _solo_pasadas():
        return [(date(2026, 10, 30), "Governing Council of the ECB: monetary policy meeting")]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_ecb_calendar", _solo_pasadas)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el BCE?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario oficial del Consejo de Gobierno del BCE"]


def test_fetch_ecb_calendar_ok(monkeypatch):
    html = (
        "<dl>"
        "<dt> 29/10/2026 </dt> <dd> Governing Council of the ECB: monetary policy meeting in "
        "Frankfurt (Day 1)<br> </dd>"
        "<dt> 30/10/2026 </dt> <dd> Governing Council of the ECB: monetary policy meeting in "
        "Frankfurt (Day 2), followed by press conference<br> </dd>"
        "<dt> 17/12/2026 </dt> <dd> Press conference following the Governing Council meeting "
        "of the ECB in Frankfurt<br> </dd>"
        "<dt> 24/02/2027 </dt> <dd> Governing Council of the ECB: non-monetary policy meeting "
        "(virtual)<br> </dd>"
        "</dl>"
    )

    class _Resp:
        text = html

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _Resp()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_ecb_calendar()) == [
        (date(2026, 10, 29), "Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 1)"),
        (
            date(2026, 10, 30),
            "Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 2), followed by press conference",
        ),
    ]


def test_fetch_ecb_calendar_formato_roto_o_caido(monkeypatch):
    # Cero filas de política monetaria = formato cambiado, nunca ausencia.
    class _RespVacia:
        text = "<html><body>sin calendario</body></html>"

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _RespVacia()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_ecb_calendar()) is None

    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_macro_calendar_tool._fetch_ecb_calendar()) is None


# --- Rama BoE: fechas oficiales del MPC ---------------------------------------


def test_boe_nombrado_responde_su_calendario(fake_boe_calendar):
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Banco de Inglaterra?"))
    assert response is not None
    # Solo futuras (la del 5 nov 2026 no puede aparecer), tope de dos.
    assert response.answer == (
        "Próximas reuniones de política monetaria del Banco de Inglaterra (calendario oficial):\n"
        "- 17 dic 2026: anuncio del MPC de la Bank Rate.\n"
        "- 4 feb 2027: anuncio del MPC de la Bank Rate (con el informe trimestral "
        "de política monetaria).\n"
        "Calendario oficial consultado ahora mismo."
    )
    assert response.sources[0]["url"] == (
        "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates"
    )
    assert "BLS" not in response.answer and "FOMC" not in response.answer


def test_boe_en_ingles(monkeypatch, fake_boe_calendar):
    from app.core import i18n

    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(answer_macro_calendar_question("when does the Bank of England next meet?"))
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Next Bank of England monetary policy (MPC) dates (official calendar):" in response.answer
    assert "Dec 17, 2026: MPC announcement of Bank Rate." in response.answer
    assert "bankofengland.co.uk" in response.sources[0]["url"]


def test_boe_mixta_es_none(fake_boe_calendar, fake_ecb_calendar, fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BoE y la Fed?")) is None
    assert (
        asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BCE y el Banco de Inglaterra?"))
        is None
    )


def test_boe_caido_fail_closed(monkeypatch, fake_boe_calendar):
    async def _down():
        return None

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_boe_calendar", _down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Banco de Inglaterra?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario oficial del MPC del Banco de Inglaterra"]


def test_fetch_boe_calendar_ok(monkeypatch):
    html = (
        "<h2>2026 confirmed dates</h2>"
        "<table><tbody>"
        "<tr><td>Thursday&nbsp;17 December</td><td><a href='/x'>December MPC Summary and minutes</a></td></tr>"
        "</tbody></table>"
        "<h2>2027 confirmed dates</h2>"
        "<table><tbody>"
        "<tr><td>Thursday 4 February</td><td><a href='/y'>February MPC Summary and minutes</a> and "
        "<a href='/z'>February Monetary Policy Report</a></td></tr>"
        "<tr><td>Wednesday 18 March</td><td><a href='/w'>March MPC Summary and minutes</a></td></tr>"
        "</tbody></table>"
    )

    class _Resp:
        text = html

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _Resp()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_boe_calendar()) == [
        (date(2026, 12, 17), False),
        (date(2027, 2, 4), True),
        (date(2027, 3, 18), False),
    ]


def test_fetch_boe_calendar_formato_roto_o_caido(monkeypatch):
    class _RespVacia:
        text = "<html><body>sin calendario</body></html>"

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _RespVacia()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_boe_calendar()) is None

    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_macro_calendar_tool._fetch_boe_calendar()) is None


# --- Rama BoJ: fechas oficiales de las reuniones ------------------------------


def test_boj_nombrado_responde_su_calendario(fake_boj_calendar):
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Banco de Japón?"))
    assert response is not None
    # Solo futuras (la del 29-30 oct 2026 no puede aparecer), tope de dos.
    assert response.answer == (
        "Próximas reuniones de política monetaria del Banco de Japón (calendario oficial):\n"
        "- 17 dic 2026 y 18 dic 2026: reunión de política monetaria.\n"
        "- 21 ene 2027 y 22 ene 2027: reunión de política monetaria (con el informe trimestral "
        "de perspectivas, el Outlook Report).\n"
        "Calendario oficial consultado ahora mismo."
    )
    assert response.sources[0]["url"] == "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm"
    assert "BLS" not in response.answer and "FOMC" not in response.answer


def test_boj_en_ingles(monkeypatch, fake_boj_calendar):
    from app.core import i18n

    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(answer_macro_calendar_question("when does the Bank of Japan next meet?"))
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Next Bank of Japan monetary policy meetings (official calendar):" in response.answer
    assert "Dec 17, 2026 and Dec 18, 2026: monetary policy meeting." in response.answer
    assert "boj.or.jp" in response.sources[0]["url"]


def test_boj_mixta_es_none(fake_boj_calendar, fake_ecb_calendar, fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BoJ y la Fed?")) is None
    assert (
        asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BCE y el Banco de Japón?")) is None
    )
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BoE y el BoJ?")) is None


def test_boj_caido_fail_closed(monkeypatch, fake_boj_calendar):
    async def _down():
        return None

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_boj_calendar", _down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Banco de Japón?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario oficial del Banco de Japón"]


def test_fetch_boj_calendar_ok(monkeypatch):
    html = (
        '<h2 id="p2026">2026</h2><div class="tbl-box"><table><tbody>'
        '<tr><td><a href="/en/mopo/mpmdeci/mpr_2026/k261030a.pdf">Oct. 29 (Thurs.), 30 (Fri.) [PDF 172KB]</a></td>'
        '<td><a href="/en/mopo/outlook/gor2610b.pdf">Oct. 30 (Fri.) [PDF 1,561KB]</a></td>'
        "<td>Nov. 10 (Tues.)</td><td>Dec. 23 (Wed.)</td></tr>"
        '<tr><td><a href="/en/mopo/mpmdeci/mpr_2026/k261218a.pdf">Dec. 17 (Thurs.), 18 (Fri.) [PDF 150KB]</a></td>'
        "<td>-</td><td>Dec. 28 (Mon.)</td><td>Jan. 27 (Wed.), 2027</td></tr>"
        "</tbody></table></div>"
        '<h2 id="p2027">2027</h2><div class="tbl-box"><table><tbody>'
        "<tr><td>Jan. 21 (Thurs.), 22 (Fri.)</td><td>Jan. 22 (Fri.)</td><td>Feb. 1 (Mon.)</td>"
        "<td>Mar. 24 (Wed.)</td></tr>"
        "<tr><td>Mar. 17 (Wed.), 18 (Thurs.)</td><td>-</td><td>Mar. 29 (Mon.)</td><td>May 7 (Fri.)</td></tr>"
        "<tr><td>June 10 (Thurs.), 11 (Fri.)</td><td>-</td><td>June 21 (Mon.)</td><td>July 27 (Tues.)</td></tr>"
        "<tr><td>Sept. 21 (Tues.), 22 (Wed.)</td><td>-</td><td>Oct. 1 (Fri.)</td><td>Nov. 4 (Thurs.)</td></tr>"
        "</tbody></table></div>"
    )

    class _Resp:
        text = html

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _Resp()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_boj_calendar()) == [
        (date(2026, 10, 29), date(2026, 10, 30), True),
        (date(2026, 12, 17), date(2026, 12, 18), False),
        (date(2027, 1, 21), date(2027, 1, 22), True),
        (date(2027, 3, 17), date(2027, 3, 18), False),
        (date(2027, 6, 10), date(2027, 6, 11), False),
        (date(2027, 9, 21), date(2027, 9, 22), False),
    ]


def test_fetch_boj_calendar_solo_filas_mpm(monkeypatch):
    # Las columnas «Summary of Opinions» y «MPM Minutes» llevan el mismo
    # formato de fecha: solo la PRIMERA celda de la fila es la reunión.
    html = (
        '<h2 id="p2027">2027</h2><table><tbody>'
        "<tr><td>Mar. 17 (Wed.), 18 (Thurs.)</td><td>-</td><td>Mar. 29 (Mon.)</td><td>May 7 (Fri.)</td></tr>"
        "</tbody></table>"
    )
    assert brain_macro_calendar_tool._parse_boj_calendar(html) == [
        (date(2027, 3, 17), date(2027, 3, 18), False)
    ]


def test_boj_reunion_en_curso_sigue_siendo_la_proxima(monkeypatch):
    # Una reunión empezada ayer y terminando mañana cuenta como «la
    # próxima»: el filtro es por fecha FIN, no por inicio.
    async def fetch():
        return [
            (date(2026, 10, 29), date(2026, 10, 30), True),
            (date(2026, 12, 7), date(2026, 12, 9), False),
            (date(2027, 1, 21), date(2027, 1, 22), True),
        ]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_boj_calendar", fetch)
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Banco de Japón?"))
    assert response is not None
    assert response.answer.startswith(
        "Próximas reuniones de política monetaria del Banco de Japón (calendario oficial):\n"
        "- 7 dic 2026 y 9 dic 2026: reunión de política monetaria.\n"
        "- 21 ene 2027 y 22 ene 2027: reunión de política monetaria (con el informe trimestral "
        "de perspectivas, el Outlook Report).\n"
    )


def test_parse_boj_calendar_reunion_que_cruza_de_ano():
    # Una reunión dic→ene TERMINA al año siguiente: pinea el end_year+1.
    html = (
        '<h2 id="p2026">2026</h2><table><tbody>'
        "<tr><td>Dec. 29 (Tues.), Jan. 9 (Fri.)</td><td>-</td><td>x</td><td>y</td></tr>"
        "</tbody></table>"
    )
    assert brain_macro_calendar_tool._parse_boj_calendar(html) == [
        (date(2026, 12, 29), date(2027, 1, 9), False)
    ]


def test_fetch_boj_calendar_formato_roto_o_caido(monkeypatch):
    class _RespVacia:
        text = "<html><body>sin calendario</body></html>"

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _RespVacia()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_boj_calendar()) is None

    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_macro_calendar_tool._fetch_boj_calendar()) is None


# --- Rama RBA: fechas oficiales del Monetary Policy Board ----------------------


def test_rba_nombrado_responde_su_calendario(fake_rba_calendar):
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el RBA?"))
    assert response is not None
    # La reunión del 7-8 dic TERMINA hoy: en curso, sigue siendo «la próxima».
    assert response.answer == (
        "Próximas reuniones de política monetaria del RBA (calendario oficial):\n"
        "- 7 dic 2026 y 8 dic 2026: reunión de política monetaria; la decisión de la cash rate "
        "se anuncia el segundo día.\n"
        "- 8 feb 2027 y 9 feb 2027: reunión de política monetaria; la decisión de la cash rate "
        "se anuncia el segundo día.\n"
        "Calendario oficial consultado ahora mismo."
    )
    assert (
        response.sources[0]["url"] == "https://www.rba.gov.au/schedules-events/board-meeting-schedules.html"
    )
    assert "BLS" not in response.answer and "FOMC" not in response.answer


def test_rba_en_ingles(monkeypatch, fake_rba_calendar):
    from app.core import i18n

    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(
            answer_macro_calendar_question("when does the Reserve Bank of Australia next meet?")
        )
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Next RBA Monetary Policy Board meetings (official calendar):" in response.answer
    assert "Dec 7, 2026 and Dec 8, 2026: monetary policy meeting" in response.answer
    assert "rba.gov.au" in response.sources[0]["url"]


def test_rba_mixta_es_none(fake_rba_calendar, fake_boj_calendar, fake_ecb_calendar, fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el RBA y la Fed?")) is None
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BCE y el RBA?")) is None
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el RBA y el BoJ?")) is None


def test_rba_caido_fail_closed(monkeypatch, fake_rba_calendar):
    async def _down():
        return None

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_rba_calendar", _down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el RBA?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario oficial del Monetary Policy Board del RBA"]


def test_fetch_rba_calendar_ok(monkeypatch):
    html = (
        "<caption>Board meeting schedule 2026</caption><table><tbody>"
        '<tr><th colspan="3">January</th></tr>'
        '<tr><th scope="row">February</th><td>2&ndash;3 February</td><td></td></tr>'
        '<tr><th scope="row">December</th><td>7&ndash;8 December</td><td></td></tr>'
        "</tbody></table>"
        "<caption>Board meeting schedule 2028</caption><table><tbody>"
        '<tr><th scope="row">August</th><td>31 July&ndash;1 August</td><td></td></tr>'
        "</tbody></table>"
    )

    class _Resp:
        text = html

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _Resp()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_rba_calendar()) == [
        (date(2026, 2, 2), date(2026, 2, 3)),
        (date(2026, 12, 7), date(2026, 12, 8)),
        (date(2028, 7, 31), date(2028, 8, 1)),
    ]


def test_fetch_rba_calendar_solo_mpb(monkeypatch):
    # La segunda celda es el Payments System Board (no decide tipos):
    # «27 August» no puede colar como reunión de política monetaria.
    html = (
        "<caption>Board meeting schedule 2026</caption><table><tbody>"
        '<tr><th scope="row">August</th><td>10&ndash;11 August</td><td>27 August</td></tr>'
        "</tbody></table>"
    )
    assert brain_macro_calendar_tool._parse_rba_calendar(html) == [(date(2026, 8, 10), date(2026, 8, 11))]


def test_fetch_rba_calendar_formato_roto_o_caido(monkeypatch):
    class _RespVacia:
        text = "<html><body>sin calendario</body></html>"

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _RespVacia()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_rba_calendar()) is None

    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_macro_calendar_tool._fetch_rba_calendar()) is None


# --- Rama PBoC: regla oficial de publicación del LPR ---------------------------


def test_pboc_lpr_nombrado_responde_regla_y_ultima(fake_pboc_lpr):
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se publica el próximo LPR?"))
    assert response is not None
    # Hoy congelado: 8 dic 2026. El día 20 cae en domingo -> lunes 21 (rodado).
    assert response.answer == (
        "El LPR se publica el día 20 de cada mes a las 9:00 (hora de China); si es festivo, "
        "se aplaza al siguiente día hábil (regla oficial del Centro Nacional de "
        "Financiación Interbancaria).\n"
        "- Última fijación: 20 nov 2026 (1 año 3,00%, 5 años 3,50%).\n"
        "- Siguiendo la regla, la próxima publicación sería el 21 dic 2026 (el día 20 cae en "
        "fin de semana); un festivo en China podría aplazarla. No hay calendario adelantado publicado."
    )
    assert response.sources[0]["url"] == "https://www.chinamoney.com.cn/chinese/bklpr/"


def test_pboc_lpr_en_ingles(monkeypatch, fake_pboc_lpr):
    from app.core import i18n

    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(answer_macro_calendar_question("when is the next LPR publication?"))
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "published on the 20th of each month" in response.answer
    assert "Latest fixing: Nov 20, 2026 (1-year 3.00%, 5-year 3.50%)." in response.answer
    assert "would be Dec 21, 2026 (the 20th falls on a weekend)" in response.answer
    assert "chinamoney.com.cn" in response.sources[0]["url"]


def test_pboc_mixta_es_none(fake_pboc_lpr, fake_ecb_calendar, fake_calendar):
    assert (
        asyncio.run(answer_macro_calendar_question("¿cuándo se publican el LPR y las decisiones del BCE?"))
        is None
    )
    assert asyncio.run(answer_macro_calendar_question("¿cuándo anuncian tipos el PBoC y la Fed?")) is None


def test_pboc_valor_es_none_lo_atiende_la_herramienta_de_tipos(fake_pboc_lpr):
    assert asyncio.run(answer_macro_calendar_question("¿a cuánto está el LPR?")) is None


def test_pboc_caido_fail_closed(monkeypatch, fake_pboc_lpr):
    async def _down():
        return None

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_pboc_lpr_last", _down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo se publica el próximo LPR?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el histórico oficial del LPR (Centro Nacional de Financiación Interbancaria de China)"]


def test_next_lpr_candidate_rodadura():
    next_candidate = brain_macro_calendar_tool._next_lpr_candidate
    # 8 dic 2026: el 20 cae en domingo -> lunes 21, rodado.
    assert next_candidate(date(2026, 12, 8)) == (date(2026, 12, 21), True)
    # 10 nov 2026: el 20 cae en viernes -> sin rodadura.
    assert next_candidate(date(2026, 11, 10)) == (date(2026, 11, 20), False)
    # 21 nov 2026 (día después de la fijación): el siguiente es el de diciembre.
    assert next_candidate(date(2026, 11, 21)) == (date(2026, 12, 21), True)
    # 31 dic 2026: el siguiente día 20 es el de enero de 2027 (miércoles).
    assert next_candidate(date(2026, 12, 31)) == (date(2027, 1, 20), False)


def test_fetch_pboc_lpr_last_transporte(monkeypatch):
    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"records": [{"showDateCN": "2026-11-20", "1Y": "3.00", "5Y": "3.50"}]}

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _Resp()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_pboc_lpr_last()) == (
        date(2026, 11, 20),
        "3.00",
        "3.50",
    )

    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_macro_calendar_tool._fetch_pboc_lpr_last()) is None


def test_fetch_pboc_lpr_last_ok_y_formato_roto(monkeypatch):
    payload = {"records": [{"showDateCN": "2026-11-20", "1Y": "3.00", "5Y": "3.50"}]}
    assert brain_macro_calendar_tool._parse_pboc_lpr_last(payload) == (date(2026, 11, 20), "3.00", "3.50")
    # Sin filas o con fecha rota: None (la fuente caída no rompe el chat).
    assert brain_macro_calendar_tool._parse_pboc_lpr_last({"records": []}) is None
    assert brain_macro_calendar_tool._parse_pboc_lpr_last({"records": [{"showDateCN": "ayer"}]}) is None
    assert brain_macro_calendar_tool._parse_pboc_lpr_last("no es un dict") is None


# --- Rama SNB: agenda oficial de evaluaciones trimestrales ---------------------


def test_snb_nombrado_responde_su_calendario(fake_snb_calendar):
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Banco Nacional Suizo?"))
    assert response is not None
    # Solo futuras (la del 24 sep 2026 no puede aparecer), tope de dos.
    assert response.answer == (
        "Próximas evaluaciones de política monetaria del Banco Nacional Suizo (calendario oficial):\n"
        "- 10 dic 2026: evaluación de política monetaria y decisión de tipos "
        "(comunicado a las 9:30, hora de Suiza).\n"
        "- 18 mar 2027: evaluación de política monetaria y decisión de tipos "
        "(comunicado a las 9:30, hora de Suiza).\n"
        "Calendario oficial consultado ahora mismo."
    )
    assert (
        response.sources[0]["url"] == "https://www.snb.ch/en/services-events/digital-services/event-schedule"
    )
    assert "BLS" not in response.answer and "FOMC" not in response.answer


def test_snb_en_ingles(monkeypatch, fake_snb_calendar):
    from app.core import i18n

    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(answer_macro_calendar_question("when does the SNB hold its next assessment?"))
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Next SNB monetary policy assessments (official schedule):" in response.answer
    assert (
        "Dec 10, 2026: monetary policy assessment and policy decision (press release at 9:30, Switzerland time)."
        in response.answer
    )
    assert "snb.ch" in response.sources[0]["url"]


def test_snb_mixta_es_none(fake_snb_calendar, fake_ecb_calendar, fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el SNB y la Fed?")) is None
    assert (
        asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BCE y el Banco Nacional Suizo?"))
        is None
    )


def test_snb_caido_fail_closed(monkeypatch, fake_snb_calendar):
    async def _down():
        return None

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_snb_calendar", _down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el SNB?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["la agenda oficial de eventos del Banco Nacional Suizo"]


def test_fetch_snb_calendar_ok(monkeypatch):
    html = (
        '<li class="col-12 link-list-item"><a href="/x.ics">'
        '<span class="publication-date h-typo-small">24.09.2026</span>'
        '<span class="publication-type h-typo-small-bold">09:30</span>'
        '<h3 class="h-typo-t5">Monetary policy assessment of 24 September 2026 (press release)</h3></a></li>'
        '<li class="col-12 link-list-item"><a href="/y.ics">'
        '<span class="publication-date h-typo-small">24.09.2026</span>'
        '<span class="publication-type h-typo-small-bold">10:00</span>'
        '<h3 class="h-typo-t5">Monetary policy assessment of 24 September 2026 (introductory remarks, news conference)</h3></a></li>'
        '<li class="col-12 link-list-item"><a href="/z.ics">'
        '<span class="publication-date h-typo-small">13.01.2027</span>'
        '<span class="publication-type h-typo-small-bold">09:30</span>'
        '<h3 class="h-typo-t5">Summary of monetary policy discussion</h3></a></li>'
        '<li class="col-12 link-list-item"><a href="/w.ics">'
        '<span class="publication-date h-typo-small">18.03.2027</span>'
        '<span class="publication-type h-typo-small-bold">09:30</span>'
        '<h3 class="h-typo-t5">Monetary policy assessment of 18 March 2027 (press release)</h3></a></li>'
    )

    class _Resp:
        text = html

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _Resp()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    # Solo «press release»: ni la news conference del mismo día ni el
    # «Summary of monetary policy discussion» (no es decisión) cuelan.
    assert asyncio.run(brain_macro_calendar_tool._fetch_snb_calendar()) == [
        (date(2026, 9, 24), "09:30"),
        (date(2027, 3, 18), "09:30"),
    ]


def test_parse_snb_calendar_fecha_y_titulo_del_mismo_evento():
    # Regresión real: un «.*?» que cruce <li> empareja la fecha de un
    # evento con el título del siguiente (11.12.2026 con «18 March 2027»).
    html = (
        '<li class="col-12 link-list-item">'
        '<span class="publication-date h-typo-small">11.12.2026</span>'
        '<span class="publication-type h-typo-small-bold">09:00</span>'
        '<h3 class="h-typo-t5">Swiss balance of payments</h3></li>'
        '<li class="col-12 link-list-item">'
        '<span class="publication-date h-typo-small">18.03.2027</span>'
        '<span class="publication-type h-typo-small-bold">09:30</span>'
        '<h3 class="h-typo-t5">Monetary policy assessment of 18 March 2027 (press release)</h3></li>'
    )
    assert brain_macro_calendar_tool._parse_snb_calendar(html) == [(date(2027, 3, 18), "09:30")]


def test_fetch_snb_calendar_formato_roto_o_caido(monkeypatch):
    class _RespVacia:
        text = "<html><body>sin calendario</body></html>"

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _RespVacia()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_snb_calendar()) is None

    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_macro_calendar_tool._fetch_snb_calendar()) is None


# --- Rama Norges Bank: decisiones de tipos ------------------------------------


def test_nb_nombrado_responde_su_calendario(fake_nb_calendar):
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Norges Bank?"))
    assert response is not None
    # Solo futuras (la del 5 nov 2026 no puede aparecer), tope de dos.
    assert response.answer == (
        "Próximas decisiones de tipos del Norges Bank (calendario oficial):\n"
        "- 17 dic 2026: decisión de tipos con el informe de política monetaria "
        "(anuncio a las 10:00, hora de Noruega).\n"
        "- 21 ene 2027: decisión de tipos (anuncio a las 10:00, hora de Noruega).\n"
        "Calendario oficial consultado ahora mismo."
    )
    assert response.sources[0]["url"] == (
        "https://www.norges-bank.no/en/news-events/calendar/?tags=Policy+rate+decisions"
    )
    assert "BLS" not in response.answer and "FOMC" not in response.answer


def test_nb_en_ingles(monkeypatch, fake_nb_calendar):
    from app.core import i18n

    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(
            answer_macro_calendar_question("when does Norges Bank announce its next rate decision?")
        )
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Next Norges Bank policy rate decisions (official calendar):" in response.answer
    assert (
        "Dec 17, 2026: policy rate decision with the Monetary Policy Report (announced at 10:00, Norway time)."
        in response.answer
    )
    assert "norges-bank.no" in response.sources[0]["url"]


def test_nb_mixta_es_none(fake_nb_calendar, fake_ecb_calendar, fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el Norges Bank y la Fed?")) is None
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BCE y el Norges Bank?")) is None


def test_nb_caido_fail_closed(monkeypatch, fake_nb_calendar):
    async def _down():
        return None

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_nb_calendar", _down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Norges Bank?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario oficial de decisiones de tipos del Norges Bank"]


def test_fetch_nb_calendar_ok(monkeypatch):
    html = (
        '<div class="news-hit news-hit--calendar-event"><h3 class="news-hit__title">'
        '<a class="news-hit__link" href="/en/news-events/calendar/policy-rate-decisions/26-12-17/">'
        "Policy rate decision and Monetary Policy Report</a></h3>"
        '<p class="news-hit__tag"><span>Policy rate decisions</span></p>'
        '<time class="news-hit__date news-hit__date--event" dateTime="2026-12-17T10:00:00+01:00">17 Dec 2026</time>'
        '<p class="news-hit__time">Thursday 10:00</p></div>'
        '<div class="news-hit news-hit--calendar-event"><h3 class="news-hit__title">'
        '<a class="news-hit__link" href="/en/news-events/calendar/speeches/27-01-15/">'
        "Speech by Governor</a></h3>"
        '<time class="news-hit__date news-hit__date--event" dateTime="2027-01-15T18:00:00+01:00">15 Jan 2027</time></div>'
        '<div class="news-hit news-hit--calendar-event"><h3 class="news-hit__title">'
        '<a class="news-hit__link" href="/en/news-events/calendar/policy-rate-decisions/27-01-21/">'
        "Policy rate decision</a></h3>"
        '<time class="news-hit__date news-hit__date--event" dateTime="2027-01-21T10:00:00+01:00">21 Jan 2027</time></div>'
    )

    class _Resp:
        text = html

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _Resp()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    # El discurso comparte el bloque visual pero no es decisión de tipos.
    assert asyncio.run(brain_macro_calendar_tool._fetch_nb_calendar()) == [
        (date(2026, 12, 17), "10:00", True),
        (date(2027, 1, 21), "10:00", False),
    ]


def test_parse_nb_calendar_fecha_y_titulo_del_mismo_bloque():
    # Fecha y título se leen dentro del mismo bloque: el dateTime de un
    # evento nunca se empareja con el título del siguiente.
    html = (
        '<div class="news-hit news-hit--calendar-event"><h3 class="news-hit__title">'
        '<a class="news-hit__link" href="/en/news-events/calendar/speeches/27-01-15/">Speech</a></h3>'
        '<time dateTime="2027-01-15T18:00:00+01:00">15 Jan 2027</time></div>'
        '<div class="news-hit news-hit--calendar-event"><h3 class="news-hit__title">'
        '<a class="news-hit__link" href="/en/news-events/calendar/policy-rate-decisions/27-01-21/">'
        "Policy rate decision</a></h3>"
        '<time dateTime="2027-01-21T10:00:00+01:00">21 Jan 2027</time></div>'
    )
    assert brain_macro_calendar_tool._parse_nb_calendar(html) == [(date(2027, 1, 21), "10:00", False)]


def test_fetch_nb_calendar_formato_roto_o_caido(monkeypatch):
    class _RespVacia:
        text = "<html><body>sin calendario</body></html>"

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _RespVacia()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_nb_calendar()) is None

    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_macro_calendar_tool._fetch_nb_calendar()) is None


def _rb_block(day: int, month_year: str, name: str, time_s: str | None = "Tue 09:30") -> str:
    """Bloque HTML de un evento del calendario anual del Riksbank."""
    time_html = f'<span class="time"><span>{time_s}</span></span>' if time_s else ""
    return (
        '<li class="event js-event   " data-month="2">'
        '<div class="event-col-left"><span class="date">'
        f'<span class="day">{day}</span>'
        f'<span class="month-year">{month_year}</span>'
        "</span></div>"
        '<div class="event-col-right"><span class="event-name-and-time">'
        '<span class="name js-ga-tracking-calendar-event-click-name" '
        f'data-ga-tracking="{day} {month_year}">{name}'
        '<span class="icon icon--link-arrow" aria-hidden="true"></span></span>'
        f"{time_html}</span></div></li>"
    )


def _rb_http(pages: dict[str, tuple[int, str]]):
    """Cliente HTTP falso que sirve páginas del Riksbank por URL."""

    class _Resp:
        def __init__(self, status: int, text: str):
            self.status_code = status
            self.text = text

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            for fragment, (status, text) in pages.items():
                if fragment in url:
                    return _Resp(status, text)
            raise AssertionError(f"URL inesperada: {url}")

    return _HTTP


def test_rb_nombrado_responde_su_calendario(fake_rb_calendar):
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Riksbank?"))
    assert response is not None
    # Solo futuras (la del 4 nov 2026 no puede aparecer), tope de tres.
    assert response.answer == (
        "Próximas decisiones de tipos del Riksbank (calendario oficial):\n"
        "- 15 dic 2026: reunión de política monetaria; la decisión se publica el 16 dic 2026 "
        "con el Monetary Policy Report (a las 09:30, hora de Suecia).\n"
        "- 2 feb 2027: reunión de política monetaria; la decisión se publica el 3 feb 2027 "
        "con el Monetary Policy Update (a las 09:30, hora de Suecia).\n"
        "- 23 mar 2027: reunión de política monetaria; la decisión se publica el 24 mar 2027 "
        "con el Monetary Policy Report (a las 09:30, hora de Suecia).\n"
        "Calendario oficial consultado ahora mismo."
    )
    assert response.sources[0]["url"] == (
        "https://www.riksbank.se/en-gb/press-and-published/calendar/calendar-2026/"
    )
    assert "BLS" not in response.answer and "FOMC" not in response.answer


def test_rb_en_ingles(monkeypatch, fake_rb_calendar):
    from app.core import i18n

    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(
            answer_macro_calendar_question("when does the Riksbank announce its next rate decision?")
        )
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Next Riksbank policy rate decisions (official calendar):" in response.answer
    assert (
        "Dec 15, 2026: monetary policy meeting; the decision is published on Dec 16, 2026 "
        "with the Monetary Policy Report (at 09:30, Sweden time)." in response.answer
    )
    assert "riksbank.se" in response.sources[0]["url"]


def test_rb_mixta_es_none(fake_rb_calendar, fake_ecb_calendar, fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el Riksbank y la Fed?")) is None
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BCE y el Riksbank?")) is None


def test_rb_caido_fail_closed(monkeypatch, fake_rb_calendar):
    async def _down():
        return None

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_rb_calendar", _down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Riksbank?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario oficial de decisiones de tipos del Riksbank"]


def test_rb_reunion_en_curso_sigue_siendo_la_proxima(monkeypatch):
    # Reunión celebrada ayer cuya decisión se publica mañana: sigue
    # siendo «la próxima», el filtro es por fecha de PUBLICACIÓN.
    async def fetch():
        return [
            (date(2026, 10, 28), date(2026, 10, 29), "09:30", False),
            (date(2026, 12, 7), date(2026, 12, 9), "09:30", True),
            (date(2027, 2, 2), date(2027, 2, 3), "09:30", False),
        ]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_rb_calendar", fetch)
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Riksbank?"))
    assert response is not None
    assert response.answer.startswith(
        "Próximas decisiones de tipos del Riksbank (calendario oficial):\n"
        "- 7 dic 2026: reunión de política monetaria; la decisión se publica el 9 dic 2026 "
        "con el Monetary Policy Report (a las 09:30, hora de Suecia).\n"
        "- 2 feb 2027:"
    )


def test_rb_sin_hora_de_publicacion(monkeypatch):
    # La hora se cita solo si el calendario la publica.
    async def fetch():
        return [(date(2026, 12, 15), date(2026, 12, 16), None, True)]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_rb_calendar", fetch)
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Riksbank?"))
    assert response is not None
    assert response.answer == (
        "Próximas decisiones de tipos del Riksbank (calendario oficial):\n"
        "- 15 dic 2026: reunión de política monetaria; la decisión se publica el 16 dic 2026 "
        "con el Monetary Policy Report.\n"
        "Calendario oficial consultado ahora mismo."
    )


def test_fetch_rb_calendar_ok(monkeypatch):
    meeting = "Monetary policy meeting: Decision on monetary policy including the policy rate"
    pub_r = (
        "Publication of monetary policy decision, including the policy rate, and the Monetary Policy Report"
    )
    pub_u = (
        "Publication of monetary policy decision, including the policy rate, and the Monetary Policy Update"
    )
    html_2026 = (
        _rb_block(27, "Jan 2026", "Meeting of the Executive Board of the Riksbank", "Wed 09:00")
        + _rb_block(15, "Dec 2026", meeting, "Tue 09:00")
        + _rb_block(16, "Dec 2026", pub_r, "Wed 09:30")
    )
    html_2027 = (
        _rb_block(9, "Feb 2027", "Publication of the minutes from the monetary policy meeting", "Tue 09:30")
        + _rb_block(2, "Feb 2027", "Press conference on the February monetary policy decision", "Tue 11:00")
        + _rb_block(2, "Feb 2027", meeting, "Tue 09:00")
        + _rb_block(3, "Feb 2027", pub_u, "Wed 09:30")
    )
    monkeypatch.setattr(
        brain_macro_calendar_tool.httpx,
        "AsyncClient",
        _rb_http({"calendar-2026": (200, html_2026), "calendar-2027": (200, html_2027)}),
    )
    # Reuniones del Executive Board, actas y ruedas de prensa no cuentan.
    assert asyncio.run(brain_macro_calendar_tool._fetch_rb_calendar()) == [
        (date(2026, 12, 15), date(2026, 12, 16), "09:30", True),
        (date(2027, 2, 2), date(2027, 2, 3), "09:30", False),
    ]


def test_fetch_rb_calendar_pagina_ano_siguiente_ausente(monkeypatch):
    # Un 404 en la página del año siguiente no tumba lo del año en curso.
    meeting = "Monetary policy meeting: Decision on monetary policy including the policy rate"
    pub_r = (
        "Publication of monetary policy decision, including the policy rate, and the Monetary Policy Report"
    )
    html_2026 = _rb_block(15, "Dec 2026", meeting, "Tue 09:00") + _rb_block(16, "Dec 2026", pub_r)
    monkeypatch.setattr(
        brain_macro_calendar_tool.httpx,
        "AsyncClient",
        _rb_http({"calendar-2026": (200, html_2026), "calendar-2027": (404, "not found")}),
    )
    assert asyncio.run(brain_macro_calendar_tool._fetch_rb_calendar()) == [
        (date(2026, 12, 15), date(2026, 12, 16), "09:30", True)
    ]


def test_fetch_rb_calendar_error_http_fail_closed(monkeypatch):
    meeting = "Monetary policy meeting: Decision on monetary policy including the policy rate"
    pub_r = (
        "Publication of monetary policy decision, including the policy rate, and the Monetary Policy Report"
    )
    html_2026 = _rb_block(15, "Dec 2026", meeting, "Tue 09:00") + _rb_block(16, "Dec 2026", pub_r)
    # 404 en la página del año EN CURSO: fail-closed (no es «aún no existe»).
    monkeypatch.setattr(
        brain_macro_calendar_tool.httpx,
        "AsyncClient",
        _rb_http({"calendar-2026": (404, "not found"), "calendar-2027": (200, html_2026)}),
    )
    assert asyncio.run(brain_macro_calendar_tool._fetch_rb_calendar()) is None
    # 500 en la página del año siguiente: fail-closed (no es un 404).
    monkeypatch.setattr(
        brain_macro_calendar_tool.httpx,
        "AsyncClient",
        _rb_http({"calendar-2026": (200, html_2026), "calendar-2027": (500, "server error")}),
    )
    assert asyncio.run(brain_macro_calendar_tool._fetch_rb_calendar()) is None


def test_parse_rb_events_salta_eventos_irreconocibles():
    # Mes desconocido, fecha imposible o evento sin nombre/fecha se
    # saltan sin romper el resto del calendario.
    meeting = "Monetary policy meeting: Decision on monetary policy including the policy rate"
    html = (
        _rb_block(5, "Foo 2027", meeting, "Tue 09:00")
        + _rb_block(32, "Jan 2027", meeting, "Tue 09:00")
        + '<li class="event js-event   "><div class="event-col-left"></div></li>'
        + _rb_block(2, "Feb 2027", meeting, "Tue 09:00")
        + _rb_block(3, "Feb 2027", "Meeting of the Executive Board of the Riksbank", None)
    )
    assert brain_macro_calendar_tool._parse_rb_events(html) == [
        (date(2027, 2, 2), meeting, "09:00"),
        (date(2027, 2, 3), "Meeting of the Executive Board of the Riksbank", None),
    ]


def test_pair_rb_meetings_empareja_con_la_primera_publicacion_posterior():
    meeting = "Monetary policy meeting: Decision on monetary policy including the policy rate"
    pub_u = (
        "Publication of monetary policy decision, including the policy rate, and the Monetary Policy Update"
    )
    pub_r = (
        "Publication of monetary policy decision, including the policy rate, and the Monetary Policy Report"
    )
    events = [
        # Publicación huérfana ANTERIOR a todas las reuniones: nunca empareja.
        (date(2027, 1, 10), pub_r, "09:30"),
        (date(2027, 3, 24), pub_u, "09:30"),
        (
            date(2027, 3, 23),
            "Monetary policy meeting: Decision on monetary policy including the policy rate",
            "09:00",
        ),
        # Publicación el MISMO día que la reunión: no es la suya (la suya es al día siguiente).
        (date(2027, 2, 2), pub_r, "09:30"),
        (date(2027, 2, 2), meeting, "09:00"),
        (date(2027, 2, 3), pub_u, "09:30"),
    ]
    assert brain_macro_calendar_tool._pair_rb_meetings(events) == [
        (date(2027, 2, 2), date(2027, 2, 3), "09:30", False),
        (date(2027, 3, 23), date(2027, 3, 24), "09:30", False),
    ]


def test_pair_rb_meetings_reunion_sin_publicacion_es_none():
    meeting = "Monetary policy meeting: Decision on monetary policy including the policy rate"
    assert brain_macro_calendar_tool._pair_rb_meetings([(date(2027, 2, 2), meeting, "09:00")]) is None


def test_pair_rb_meetings_publicacion_irreconocible_es_none():
    meeting = "Monetary policy meeting: Decision on monetary policy including the policy rate"
    rara = "Publication of monetary policy decision, including the policy rate, and the minutes"
    events = [(date(2027, 2, 2), meeting, "09:00"), (date(2027, 2, 3), rara, "09:30")]
    assert brain_macro_calendar_tool._pair_rb_meetings(events) is None


def test_fetch_rb_calendar_formato_roto_o_caido(monkeypatch):
    monkeypatch.setattr(
        brain_macro_calendar_tool.httpx,
        "AsyncClient",
        _rb_http(
            {
                "calendar-2026": (200, "<html><body>sin calendario</body></html>"),
                "calendar-2027": (200, "<html><body>sin calendario</body></html>"),
            }
        ),
    )
    assert asyncio.run(brain_macro_calendar_tool._fetch_rb_calendar()) is None

    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_macro_calendar_tool._fetch_rb_calendar()) is None


def _bcb_event(day_s: str, summary: str = "Reunião do Copom", dtstamp: str = "20250626T121500") -> str:
    """VEVENT del feed ICS oficial del BCB (DTSTAMP distinto del DTSTART)."""
    return (
        "BEGIN:VEVENT\n"
        "UID:agendaics192ReuniãodoCopom\n"
        f"DTSTAMP:{dtstamp}\n"
        f"DTSTART;TZID=America/Sao_Paulo:{day_s}T000000\n"
        f"DTEND;TZID=America/Sao_Paulo:{day_s}T000000\n"
        f"SUMMARY:{summary}\n"
        f"DESCRIPTION:{summary}\n"
        "END:VEVENT\n"
    )


def test_bcb_nombrado_responde_su_calendario(fake_bcb_calendar):
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Copom?"))
    assert response is not None
    # Solo futuras (la del 3-4 nov 2026 no puede aparecer), tope de tres.
    assert response.answer == (
        "Próximas reuniones del Copom (Banco Central de Brasil, calendario oficial):\n"
        "- 8 dic 2026 y 9 dic 2026: reunión del Copom (la decisión de la Selic se anuncia el segundo día).\n"
        "- 26 ene 2027 y 27 ene 2027: reunión del Copom (la decisión de la Selic se anuncia el segundo día).\n"
        "- 16 mar 2027 y 17 mar 2027: reunión del Copom (la decisión de la Selic se anuncia el segundo día).\n"
        "Calendario oficial consultado ahora mismo."
    )
    assert response.sources[0]["url"] == brain_macro_calendar_tool._BCB_CAL_URL
    assert "BLS" not in response.answer and "FOMC" not in response.answer


def test_bcb_alias_banco_central_de_brasil(fake_bcb_calendar):
    for pregunta in (
        "¿cuándo se reúne el Banco Central de Brasil?",
        "¿cuándo se reúne el banco central brasileño?",
        "¿cuándo se reúne el BCB?",
    ):
        assert asyncio.run(answer_macro_calendar_question(pregunta)) is not None


def test_bcb_en_ingles(monkeypatch, fake_bcb_calendar):
    from app.core import i18n

    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(answer_macro_calendar_question("when does the Copom meet next?"))
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Next Copom meetings (Central Bank of Brazil, official calendar):" in response.answer
    assert (
        "Dec 8, 2026 and Dec 9, 2026: Copom meeting (the Selic decision is announced on the second day)."
        in response.answer
    )
    assert "bcb.gov.br" in response.sources[0]["url"]


def test_bcb_mixta_es_none(fake_bcb_calendar, fake_ecb_calendar, fake_calendar):
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el Copom y la Fed?")) is None
    assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúnen el BCE y el Copom?")) is None


def test_bcb_caido_fail_closed(monkeypatch, fake_bcb_calendar):
    async def _down():
        return None

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_bcb_calendar", _down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Copom?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario oficial de reuniones del Copom (Banco Central de Brasil)"]


def test_bcb_reunion_en_curso_sigue_siendo_la_proxima(monkeypatch):
    # Reunión empezada ayer que decide mañana: sigue siendo «la
    # próxima», el filtro es por fecha de DECISIÓN (segundo día).
    async def fetch():
        return [
            (date(2026, 10, 27), date(2026, 10, 28)),
            (date(2026, 12, 7), date(2026, 12, 9)),
            (date(2027, 1, 26), date(2027, 1, 27)),
        ]

    monkeypatch.setattr(brain_macro_calendar_tool, "_fetch_bcb_calendar", fetch)
    response = asyncio.run(answer_macro_calendar_question("¿cuándo se reúne el Copom?"))
    assert response is not None
    assert response.answer.startswith(
        "Próximas reuniones del Copom (Banco Central de Brasil, calendario oficial):\n"
        "- 7 dic 2026 y 9 dic 2026: reunión del Copom (la decisión de la Selic se anuncia el segundo día).\n"
        "- 26 ene 2027 y 27 ene 2027:"
    )


def test_fetch_bcb_calendar_ok(monkeypatch):
    ics = (
        "BEGIN:VCALENDAR\n"
        # Reunión pasada con hora en el DTSTART (formato antiguo).
        + _bcb_event("20181211").replace("T000000", "T100000")
        + _bcb_event("20181212").replace("T000000", "T220000")
        # Evento de otro tipo: no cuenta.
        + _bcb_event("20261210", summary="Outro evento do BC")
        # Reunión futura: dos días consecutivos (con duplicado DTEND mismo día).
        + _bcb_event("20261208")
        + _bcb_event("20261209")
        + _bcb_event("20270126")
        + _bcb_event("20270127")
        + "END:VCALENDAR\n"
    )

    class _Resp:
        text = ics

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _Resp()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_bcb_calendar()) == [
        (date(2018, 12, 11), date(2018, 12, 12)),
        (date(2026, 12, 8), date(2026, 12, 9)),
        (date(2027, 1, 26), date(2027, 1, 27)),
    ]


def test_parse_bcb_calendar_fecha_del_dtstart_no_del_dtstamp():
    # El DTSTAMP (fecha de exportación) nunca es la fecha de la reunión.
    ics = _bcb_event("20261208", dtstamp="20250626T121500") + _bcb_event(
        "20261209", dtstamp="20250626T121600"
    )
    assert brain_macro_calendar_tool._parse_bcb_calendar(ics) == [(date(2026, 12, 8), date(2026, 12, 9))]


def test_parse_bcb_calendar_grupo_distinto_de_dos_dias_es_none():
    # Un día suelto o tres seguidos rompen el supuesto «reunión = 2 días».
    assert brain_macro_calendar_tool._parse_bcb_calendar(_bcb_event("20261208")) is None
    tres = _bcb_event("20261208") + _bcb_event("20261209") + _bcb_event("20261210")
    assert brain_macro_calendar_tool._parse_bcb_calendar(tres) is None


def test_parse_bcb_calendar_dias_desordenados_y_duplicados():
    # El ICS no garantiza orden y puede repetir el mismo día (DTEND).
    ics = (
        _bcb_event("20270127")
        + _bcb_event("20261208")
        + _bcb_event("20261208")
        + _bcb_event("20270126")
        + _bcb_event("20261209")
    )
    assert brain_macro_calendar_tool._parse_bcb_calendar(ics) == [
        (date(2026, 12, 8), date(2026, 12, 9)),
        (date(2027, 1, 26), date(2027, 1, 27)),
    ]


def test_fetch_bcb_calendar_formato_roto_o_caido(monkeypatch):
    class _RespVacia:
        text = "<html><body>sin calendario</body></html>"

        def raise_for_status(self):
            return None

    class _HTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _RespVacia()

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _HTTP)
    assert asyncio.run(brain_macro_calendar_tool._fetch_bcb_calendar()) is None

    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_macro_calendar_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_macro_calendar_tool._fetch_bcb_calendar()) is None


# --- Índice agregado: «¿qué bancos centrales se reúnen esta semana?» ---

_ECB_D1 = "Governing Council of the ECB: monetary policy meeting (Day 1)"
_ECB_D2 = "Governing Council of the ECB: monetary policy meeting (Day 2)"


def _agg_data() -> dict:
    """Los 8 calendarios; hoy congelado = mar 2026-12-08 (semana 8-13 dic)."""
    return {
        "_fetch_ecb_calendar": [(date(2026, 12, 10), _ECB_D1), (date(2026, 12, 11), _ECB_D2)],
        "_fetch_boe_calendar": [(date(2026, 12, 17), True)],
        "_fetch_boj_calendar": [(date(2026, 12, 7), date(2026, 12, 8), False)],
        "_fetch_rba_calendar": [(date(2026, 12, 1), date(2026, 12, 2))],
        "_fetch_snb_calendar": [(date(2026, 12, 10), "09:30")],
        "_fetch_nb_calendar": [(date(2026, 12, 17), "10:00", True)],
        "_fetch_rb_calendar": [(date(2026, 12, 15), date(2026, 12, 16), "09:30", True)],
        "_fetch_bcb_calendar": [(date(2026, 12, 8), date(2026, 12, 9))],
    }


def _agg_install(monkeypatch, **overrides):
    data = _agg_data() | overrides
    for name, value in data.items():

        async def fetch(value=value):
            return value

        monkeypatch.setattr(brain_macro_calendar_tool, name, fetch)


def _freeze(monkeypatch, y: int, m: int, d: int):
    class Frozen:
        @staticmethod
        def now(tz):
            from datetime import datetime as real

            return real(y, m, d, 12, 0, tzinfo=tz)

    monkeypatch.setattr(brain_macro_calendar_tool, "datetime", Frozen)


def _agg(question: str):
    return asyncio.run(answer_macro_calendar_question(question))


def test_agregado_esta_semana_exacto(monkeypatch):
    _agg_install(monkeypatch)
    response = _agg("¿qué bancos centrales se reúnen esta semana?")
    assert response is not None
    assert response.answer == (
        "Decisiones de bancos centrales, 8 dic 2026 - 13 dic 2026 (calendarios oficiales):\n"
        "- 8 dic 2026: Banco de Japón.\n"
        "- 9 dic 2026: Copom (Brasil).\n"
        "- 10 dic 2026: Banco Nacional Suizo.\n"
        "- 11 dic 2026: BCE.\n"
        "Sin reunión en este periodo: Banco de Inglaterra, RBA (Australia), Norges Bank, Riksbank.\n"
        "No cubre: la Reserva Federal (pregunta por el calendario de EE. UU.) ni el LPR de China."
    )
    assert [s["title"] for s in response.sources][0] == "BCE"
    assert len(response.sources) == 8
    assert response.model == "deterministic"
    assert "BLS" not in response.answer


def test_agregado_en_ingles(monkeypatch):
    from app.core import i18n

    _agg_install(monkeypatch)
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = _agg("which central banks meet this week?")
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert response.answer.startswith(
        "Central bank decisions, Dec 8, 2026 - Dec 13, 2026 (official calendars):\n"
    )
    assert "- Dec 11, 2026: ECB.\n" in response.answer
    assert "No meeting in this period: Bank of England," in response.answer
    assert response.answer.endswith(
        "Not covered here: the Fed (ask about the U.S. calendar) and China's LPR."
    )


def test_agregado_hoy_y_reunion_en_curso(monkeypatch):
    _agg_install(monkeypatch)
    response = _agg("¿qué bancos centrales deciden hoy?")
    assert response is not None
    # BoJ decide hoy; Copom empezó hoy y decide mañana (en curso): ambos cuentan.
    assert "- 8 dic 2026: Banco de Japón.\n- 9 dic 2026: Copom (Brasil).\n" in response.answer
    assert "Decisiones de bancos centrales, 8 dic 2026 (calendarios oficiales)" in response.answer
    assert "BCE" not in response.answer.split("Sin reunión")[0]


def test_agregado_reunion_empezada_antes_del_periodo_cuenta(monkeypatch):
    # Empezó el sábado 5, decide el miércoles 9: cuenta esta semana (inicio < periodo).
    _agg_install(monkeypatch, _fetch_boj_calendar=[(date(2026, 12, 5), date(2026, 12, 9), False)])
    response = _agg("¿qué bancos centrales se reúnen esta semana?")
    assert "- 9 dic 2026: Banco de Japón.\n" in response.answer


def test_agregado_reunion_que_termina_tras_el_periodo_cuenta(monkeypatch):
    # Empieza el domingo 13 y decide el lunes 14: se solapa con la semana.
    _agg_install(monkeypatch, _fetch_boj_calendar=[(date(2026, 12, 13), date(2026, 12, 14), False)])
    response = _agg("¿qué bancos centrales se reúnen esta semana?")
    assert "- 14 dic 2026: Banco de Japón.\n" in response.answer


def test_agregado_reunion_fuera_del_periodo_no_cuenta(monkeypatch):
    _agg_install(monkeypatch, _fetch_boj_calendar=[(date(2026, 12, 14), date(2026, 12, 15), False)])
    response = _agg("¿qué bancos centrales se reúnen esta semana?")
    assert "Banco de Japón.\n" not in response.answer.split("Sin reunión")[0]
    assert "Banco de Japón" in response.answer.split("Sin reunión")[1]


def test_agregado_semana_que_viene(monkeypatch):
    _agg_install(monkeypatch)
    response = _agg("¿qué bancos centrales se reúnen la semana que viene?")
    assert response is not None
    assert response.answer.startswith(
        "Decisiones de bancos centrales, 14 dic 2026 - 20 dic 2026 (calendarios oficiales):\n"
        "- 16 dic 2026: Riksbank.\n"
        "- 17 dic 2026: Banco de Inglaterra.\n"
        "- 17 dic 2026: Norges Bank.\n"
    )


def test_agregado_semana_que_viene_desde_domingo(monkeypatch):
    # Domingo 13 dic: «la próxima semana» empieza mañana lunes 14.
    _freeze(monkeypatch, 2026, 12, 13)
    _agg_install(monkeypatch)
    response = _agg("which central banks meet next week?")
    assert response is not None
    assert "14 dic 2026 - 20 dic 2026" in response.answer or "Dec 14, 2026 - Dec 20, 2026" in response.answer


def test_agregado_esta_semana_desde_domingo_es_solo_hoy(monkeypatch):
    _freeze(monkeypatch, 2026, 12, 13)
    _agg_install(monkeypatch)
    response = _agg("¿qué bancos centrales se reúnen esta semana?")
    assert response is not None
    assert (
        "13 dic 2026 - 13 dic 2026" in response.answer
        or "Decisiones de bancos centrales, 13 dic 2026 (" in response.answer
    )


def test_agregado_este_mes_cruza_fin_de_anio(monkeypatch):
    # Diciembre: el fin de mes es el 31 dic 2026, no el 31 dic 2025 ni enero.
    _agg_install(
        monkeypatch,
        _fetch_rba_calendar=[(date(2026, 12, 30), date(2026, 12, 31)), (date(2027, 1, 5), date(2027, 1, 6))],
    )
    response = _agg("¿qué bancos centrales se reúnen este mes?")
    assert response is not None
    assert "8 dic 2026 - 31 dic 2026" in response.answer
    assert "- 31 dic 2026: RBA (Australia).\n" in response.answer
    assert "6 ene 2027" not in response.answer


def test_agregado_este_mes_no_diciembre(monkeypatch):
    _freeze(monkeypatch, 2026, 6, 10)
    _agg_install(monkeypatch)
    response = _agg("¿qué bancos centrales se reúnen este mes?")
    assert response is not None
    assert "10 jun 2026 - 30 jun 2026" in response.answer


def test_agregado_banco_caido_se_declara(monkeypatch):
    _agg_install(monkeypatch, _fetch_snb_calendar=None)
    response = _agg("¿qué bancos centrales se reúnen esta semana?")
    assert response is not None
    assert "- 11 dic 2026: BCE.\n" in response.answer
    assert "Banco Nacional Suizo" not in response.answer.split("No responden")[0]
    assert "No responden ahora mismo (sus reuniones NO se incluyen): Banco Nacional Suizo." in response.answer
    assert len(response.sources) == 7
    assert all(s["title"] != "Banco Nacional Suizo" for s in response.sources)


def test_agregado_todos_caidos_fail_closed(monkeypatch):
    _agg_install(monkeypatch, **dict.fromkeys(_agg_data()))
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert _agg("¿qué bancos centrales se reúnen esta semana?") is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["los calendarios oficiales de bancos centrales"]


def test_agregado_sin_decisiones_en_el_periodo(monkeypatch):
    _agg_install(
        monkeypatch,
        _fetch_ecb_calendar=[(date(2027, 2, 3), _ECB_D1), (date(2027, 2, 4), _ECB_D2)],
        _fetch_snb_calendar=[(date(2027, 3, 18), "09:30")],
        _fetch_boj_calendar=[(date(2027, 1, 21), date(2027, 1, 22), False)],
        _fetch_bcb_calendar=[(date(2027, 1, 26), date(2027, 1, 27))],
    )
    response = _agg("¿qué bancos centrales se reúnen esta semana?")
    assert response is not None
    assert "- Ninguna decisión prevista en este periodo.\n" in response.answer


def test_agregado_periodo_sin_resolver_o_mixta_o_concepto_es_none(monkeypatch):
    _agg_install(monkeypatch)
    assert _agg("¿qué bancos centrales se reúnen en enero?") is None
    assert _agg("¿qué bancos centrales se reúnen?") is None
    assert _agg("¿qué bancos centrales y el BCE se reúnen esta semana?") is None
    assert _agg("¿qué bancos centrales se reúnen esta semana, la Fed incluida?") is None
    assert _agg("¿qué es un banco central? ¿se reúnen esta semana los bancos centrales?") is None
    assert _agg("¿bajarán los bancos centrales los tipos esta semana?") is None
    assert _agg("¿subirá el banco central los tipos esta semana?") is None
    assert _agg("¿cuándo recortarán los tipos los bancos centrales esta semana?") is None
    assert _agg("¿qué bancos centrales cambian los tipos del euríbor esta semana?") is None


def test_agregado_no_cae_al_calendario_de_ee_uu(monkeypatch, fake_calendar):
    _agg_install(monkeypatch, **dict.fromkeys(_agg_data()))
    assert _agg("¿qué bancos centrales se reúnen esta semana?") is None
    assert fake_calendar["calls"] == []
