"""Chat: opciones europeas solo con datos explicitos (contrato)."""

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base
from app.services.chat_service import ChatService
from app.services.options_chat import options_answer
from app.services.options_education import Inputs, european_greeks, european_price

FULL = (
    "calcula el precio teórico de una call con spot 100, strike 100, plazo 1 año, "
    "tipo 3%, dividendo 0%, volatilidad 20%"
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def test_full_inputs_match_the_reference_model_and_carry_the_warning():
    x = Inputs(100, 100, 1, 0.03, 0.0, 0.20, "call")
    answer = options_answer(FULL).answer
    assert f"{european_price(x):.4f}".replace(".", ",") in answer
    assert f"{european_greeks(x).delta:.4f}".replace(".", ",") in answer
    assert "9,4134" in answer
    assert "modelo europeo" in answer and "americano" in answer and "dividendos discretos" in answer
    assert "no es una cotizacion" in answer.lower() or "No es una cotizacion" in answer


def test_response_is_deterministic_no_llm():
    r = options_answer(FULL)
    assert r.model == "deterministic" and r.llm_trace["provider_calls"] == 0


def test_months_and_days_convert_to_years():
    months = options_answer(FULL.replace("1 año", "6 meses")).answer
    assert "0,5000 años" in months
    days = options_answer(FULL.replace("1 año", "73 días")).answer
    assert "0,2000 años" in days


def test_decimal_comma_is_read():
    answer = options_answer(FULL.replace("tipo 3%", "tipo 2,5%")).answer
    assert "tipo 2,50 %" in answer


@pytest.mark.parametrize(
    ("remove", "expected"),
    [
        ("spot 100, ", "spot"),
        ("strike 100, ", "strike"),
        ("plazo 1 año, ", "plazo"),
        ("tipo 3%, ", "tipo libre de riesgo"),
        ("dividendo 0%, ", "dividendo"),
        (", volatilidad 20%", "volatilidad"),
        ("una call", "tipo de opcion"),
    ],
)
def test_each_missing_input_is_asked_never_invented(remove, expected):
    question = FULL.replace(remove, "", 1)
    if remove == "una call":
        question = FULL.replace("una call", "una opcion")
    answer = options_answer(question).answer
    assert "no voy a suponer" in answer and expected in answer
    assert "Precio teorico por accion" not in answer


def test_missing_dividend_is_not_assumed_zero():
    answer = options_answer(FULL.replace("dividendo 0%, ", "")).answer
    assert "Precio teorico" not in answer and "dividendo" in answer


def test_ambiguous_duplicate_values_are_asked():
    answer = options_answer(FULL + ", strike 110").answer
    assert "strike" in answer and "Precio teorico por accion" not in answer


def test_both_kinds_is_ambiguous():
    answer = options_answer(FULL + " o una put").answer
    assert "tipo de opcion" in answer


def test_thousands_separator_is_not_guessed():
    answer = options_answer(FULL.replace("spot 100", "spot 1.250,5")).answer
    assert "spot" in answer and "Precio teorico por accion" not in answer


def test_rates_without_percent_sign_are_not_accepted():
    answer = options_answer(FULL.replace("volatilidad 20%", "volatilidad 20")).answer
    assert "volatilidad" in answer and "Precio teorico por accion" not in answer


def test_zero_vol_greeks_are_nd_not_zero():
    answer = options_answer(FULL.replace("volatilidad 20%", "volatilidad 0%")).answer
    assert "Griegas: N/D" in answer


def test_invalid_inputs_are_reported():
    answer = options_answer(FULL.replace("spot 100", "spot 0")).answer
    assert "no son validos" in answer


@pytest.mark.parametrize(
    "question",
    [
        "compra una call con spot 100 strike 100 y calcula las griegas",
        "vende una put y calcula el precio teórico",
        "qué tiempo hace hoy",
        "calcula el precio teórico de Apple",
        "¿qué es una call?",
    ],
)
def test_non_matching_or_trade_actions_are_not_answered(question):
    assert options_answer(question) is None


def test_chat_routes_to_the_tool(db):
    resp = asyncio.run(ChatService().answer(db, FULL, "portfolio", None))
    assert resp.llm_trace["path"] == "options_education" and "9,4134" in resp.answer


def test_chat_asks_for_missing_inputs_end_to_end(db):
    resp = asyncio.run(ChatService().answer(db, "griegas de una call spot 100 strike 100", "portfolio", None))
    assert resp.llm_trace["path"] == "options_inputs_needed"


def test_price_fields_reject_a_percent_sign():
    answer = options_answer(FULL.replace("spot 100,", "spot 100%,")).answer
    assert "spot" in answer and "Precio teorico por accion" not in answer
