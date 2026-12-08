"""Chat: valoracion Monte Carlo de asiaticas y barreras solo con datos explicitos."""

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base
from app.services.chat_service import ChatService
from app.services.options_chat import options_answer
from app.services.options_education import Inputs
from app.services.options_mc import mc_asian, mc_barrier

BASE = "spot 100, strike 100, plazo 1 año, tipo 3%, dividendo 0%, volatilidad 20%"
ASIAN = f"calcula una call asiatica con {BASE}, 12 pasos"
BARRIER = f"valora una call con barrera up knock-out, barrera 130, {BASE}, 52 pasos"
X = Inputs(100, 100, 1, 0.03, 0.0, 0.20, "call")


def es(v: float) -> str:
    return f"{v:.4f}".replace(".", ",")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def test_asian_is_not_priced_as_a_european_and_matches_the_engine():
    r = options_answer(ASIAN)
    ref = mc_asian(X, steps=12, paths=20_000, seed=12345)
    assert r.llm_trace["path"] == "options_mc"
    assert es(ref.price) in r.answer and es(ref.std_error) in r.answer
    assert es(ref.ci_low) in r.answer and es(ref.ci_high) in r.answer
    assert "9,4134" not in r.answer  # el precio europeo de Black-Scholes
    assert "20.000 caminos" in r.answer and "semilla 12345" in r.answer
    assert "promedio aritmetico discreto" in r.answer.lower()
    assert "no es un precio de mercado" in r.answer


def test_barrier_matches_the_engine_and_declares_discrete_monitoring():
    r = options_answer(BARRIER)
    ref = mc_barrier(X, barrier=130, barrier_type="up", knock="out", steps=52, paths=20_000, seed=12345)
    assert r.llm_trace["path"] == "options_mc"
    assert es(ref.price) in r.answer and es(ref.ci_low) in r.answer
    assert "barrera up knock-out a 130,00" in r.answer and "52 pasos" in r.answer
    assert "monitorizacion discreta" in r.answer


@pytest.mark.parametrize(
    ("question", "kw"),
    [
        (f"valora call con barrera down knock-in, barrera 80, {BASE}, 10 pasos", ("down", "in", 80, 10)),
        (f"valora call barrera superior desactivante barrera 125 {BASE} 20 pasos", ("up", "out", 125, 20)),
        (f"valora call barrier up-and-in barrera 120 {BASE} steps 5", ("up", "in", 120, 5)),
    ],
)
def test_barrier_direction_and_knock_are_read_from_the_text(question, kw):
    d, k, b, n = kw
    r = options_answer(question)
    ref = mc_barrier(X, barrier=b, barrier_type=d, knock=k, steps=n, paths=20_000, seed=12345)
    assert es(ref.price) in r.answer


def test_same_question_same_answer_no_llm():
    a, b = options_answer(ASIAN), options_answer(ASIAN)
    assert a.answer == b.answer
    assert a.llm_trace == {"path": "options_mc", "provider_calls": 0, "generated": False}


def test_missing_steps_are_asked_never_assumed():
    r = options_answer(f"calcula una call asiatica con {BASE}")
    assert r.llm_trace["path"] == "options_mc_inputs_needed"
    assert "numero de pasos" in r.answer and "Valor Monte Carlo" not in r.answer


@pytest.mark.parametrize(
    ("question", "asked"),
    [
        (f"valora call con barrera knock-out, barrera 130, {BASE}, 52 pasos", "direccion"),
        (f"valora call con barrera up, barrera 130, {BASE}, 52 pasos", "knock-in o knock-out"),
        (f"valora call con barrera up knock-in knock-out barrera 130 {BASE} 52 pasos", "knock-in o knock-out"),
        (f"valora call con barrera up knock-out, {BASE}, 52 pasos", "nivel de la barrera"),
        (f"valora call con barrera up knock-out, barrera 130, barrera 140, {BASE}, 52 pasos", "nivel de la barrera"),
        (f"valora call asiatica {BASE}, 12 pasos, 24 pasos", "numero de pasos"),
    ],
)
def test_ambiguous_or_missing_barrier_terms_are_asked(question, asked):
    r = options_answer(question)
    assert r.llm_trace["path"] == "options_mc_inputs_needed" and asked in r.answer


def test_missing_market_input_is_asked():
    r = options_answer("valora call asiatica con spot 100, strike 100, plazo 1 año, tipo 3%, volatilidad 20%, 12 pasos")
    assert r.llm_trace["path"] == "options_mc_inputs_needed" and "dividendo" in r.answer


def test_asian_and_barrier_together_are_refused():
    r = options_answer(f"valora call asiatica con barrera up knock-out barrera 130 {BASE} 12 pasos")
    assert r.llm_trace["path"] == "options_mc_ambiguous" and "Valor Monte Carlo" not in r.answer


@pytest.mark.parametrize(
    "question",
    [
        f"valora call con barrera up knock-out, barrera 90, {BASE}, 52 pasos",  # ya rota al inicio
        f"valora call con barrera down knock-out, barrera 110, {BASE}, 52 pasos",
        f"valora call asiatica {BASE}, 251 pasos",  # > MAX_CELLS // paths
        f"valora call asiatica {BASE}, 0 pasos",
        "valora call asiatica spot 100, strike 100, plazo 0 años, tipo 3%, dividendo 0%, volatilidad 20%, 12 pasos",
    ],
)
def test_invalid_terms_are_reported_not_computed(question):
    r = options_answer(question)
    assert r.llm_trace["path"] == "options_mc_invalid" and "Valor Monte Carlo" not in r.answer


def test_out_of_range_inputs_keep_the_existing_guard():
    r = options_answer(f"valora call asiatica spot 100, strike 100, plazo 1 año, tipo 3%, dividendo 0%, volatilidad 500%, 12 pasos")
    assert r.llm_trace["path"] == "options_invalid"


def test_plain_european_question_is_unchanged():
    r = options_answer(f"calcula el precio teórico de una call con {BASE}")
    assert r.llm_trace["path"] == "options_education" and "9,4134" in r.answer


def test_conceptual_question_about_asian_options_is_not_hijacked():
    assert options_answer("que es una opcion asiatica") is None


def test_chat_routes_to_the_tool(db):
    resp = asyncio.run(ChatService().answer(db, ASIAN, "portfolio", None))
    assert resp.llm_trace["path"] == "options_mc"
    assert es(mc_asian(X, steps=12, paths=20_000, seed=12345).price) in resp.answer


def test_step_cap_is_derived_from_cells_and_paths():
    from app.services.options_chat import MC_MAX_STEPS
    from app.services.options_mc import MAX_CELLS

    assert MC_MAX_STEPS == MAX_CELLS // 20_000 == 250
    ok = options_answer(f"valora call asiatica {BASE}, 250 pasos")
    assert ok.llm_trace["path"] == "options_mc"
    bad = options_answer(f"valora call asiatica {BASE}, 251 pasos")
    assert bad.llm_trace["path"] == "options_mc_invalid"
    assert "entre 1 y 250 pasos" in bad.answer and "366" not in bad.answer


def test_up_and_down_together_ask_for_the_direction():
    r = options_answer(f"valora call con barrera up down knock-out, barrera 130, {BASE}, 52 pasos")
    assert r.llm_trace["path"] == "options_mc_inputs_needed" and "direccion" in r.answer


def test_call_and_put_together_ask_for_the_kind():
    r = options_answer(f"valora call put asiatica {BASE}, 12 pasos")
    assert r.llm_trace["path"] == "options_mc_inputs_needed" and "tipo de opcion" in r.answer


@pytest.mark.parametrize(
    ("question", "asked"),
    [
        (f"valora call asiatica spot 100, strike 100, plazo 1 año, tipo 3%, dividendo 0%, dividendo 2%, volatilidad 20%, 12 pasos", "dividendo"),
        (f"valora call asiatica spot 100, strike 100, plazo 1 año, tipo 3%, dividendo 0%, volatilidad 20%, volatilidad 25%, 12 pasos", "volatilidad"),
    ],
)
def test_ambiguous_dividend_or_volatility_are_asked(question, asked):
    r = options_answer(question)
    assert r.llm_trace["path"] == "options_mc_inputs_needed" and asked in r.answer
    assert "Valor Monte Carlo" not in r.answer


def test_nonzero_dividend_is_a_percentage_in_the_engine():
    q = "valora call asiatica spot 100, strike 100, plazo 1 año, tipo 3%, dividendo 2%, volatilidad 20%, 12 pasos"
    r = options_answer(q)
    x = Inputs(100, 100, 1, 0.03, 0.02, 0.20, "call")
    assert es(mc_asian(x, steps=12, paths=20_000, seed=12345).price) in r.answer
    assert "dividendo 2,00 %" in r.answer
    assert es(mc_asian(X, steps=12, paths=20_000, seed=12345).price) not in r.answer


def test_repeated_equal_steps_are_one_value():
    r = options_answer(f"valora call asiatica {BASE}, 12 pasos, 12 pasos")
    assert r.answer == options_answer(ASIAN).answer
