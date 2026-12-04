"""Parser de turnos de hablante de transcripciones oficiales."""

import pytest

from app.services.transcript_turns import _person_shaped, parse_speaker_turns


def test_operator_line_creates_turn():
    turns = parse_speaker_turns("Operator\nGood afternoon, everyone.\n")
    assert len(turns) == 1
    assert turns[0]["speaker"] == "Operator"
    assert turns[0]["role"] == "Operator"
    assert "Good afternoon" in turns[0]["text"]


def test_name_comma_role_header():
    text = "María García, Chief Financial Officer\nThanks, operator. Revenue grew.\n"
    turns = parse_speaker_turns(text)
    assert turns[0]["speaker"] == "María García"
    assert turns[0]["role"] == "Chief Financial Officer"
    assert "Revenue grew" in turns[0]["text"]


def test_name_dash_role_header():
    text = "John Smith - CEO\nWe are pleased with the quarter.\n"
    turns = parse_speaker_turns(text)
    assert turns[0]["speaker"] == "John Smith"
    assert turns[0]["role"] == "CEO"


def test_prose_before_first_header_is_preamble_turn():
    text = "ASTS Q3 2026 earnings call transcript.\n\nOperator\nWelcome.\n"
    turns = parse_speaker_turns(text)
    assert turns[0]["speaker"] is None
    assert "ASTS Q3 2026" in turns[0]["text"]
    assert turns[1]["speaker"] == "Operator"


def test_sentence_with_comma_is_not_a_header():
    text = "Operator\nRevenue grew 12%, driven by international expansion across segments.\n"
    turns = parse_speaker_turns(text)
    assert len(turns) == 1
    assert turns[0]["speaker"] == "Operator"
    assert "driven by" in turns[0]["text"]


def test_long_line_with_comma_is_not_a_header():
    long_line = "Some Executive Name, " + "word " * 40
    text = f"Operator\nIntro.\n{long_line}\n"
    turns = parse_speaker_turns(text)
    assert all(t["speaker"] != "Some Executive Name" for t in turns)


def test_no_headers_returns_single_plain_turn():
    text = "Full transcript without any speaker marks.\nSecond paragraph here.\n"
    turns = parse_speaker_turns(text)
    assert len(turns) == 1
    assert turns[0]["speaker"] is None
    assert turns[0]["role"] is None
    assert "Second paragraph" in turns[0]["text"]


def test_multiple_turns_keep_order_and_bodies():
    text = (
        "Operator\nLadies and gentlemen, welcome.\n"
        "Abel Avellan, Chairman and CEO\nThank you. We launched five satellites.\n"
        "Operator\nOur first question comes from the line of...\n"
    )
    turns = parse_speaker_turns(text)
    assert [t["speaker"] for t in turns] == ["Operator", "Abel Avellan", "Operator"]
    assert turns[1]["role"] == "Chairman and CEO"
    assert "five satellites" in turns[1]["text"]


# --- Endurecimiento (auditoria 4-dic-2026): ante la duda, prosa -----------


def test_metric_sentence_is_not_a_speaker():
    text = "Operator\nRevenue, which grew 12% year over year, was a record.\n"
    turns = parse_speaker_turns(text)
    assert all(t["speaker"] != "Revenue" for t in turns)
    assert turns[-1]["speaker"] == "Operator"
    assert "Revenue, which grew" in turns[-1]["text"]


def test_thanks_name_is_not_a_speaker():
    text = "Jane Doe, CFO\nThanks, John\nWe now open the Q&A session.\n"
    turns = parse_speaker_turns(text)
    assert all(t["speaker"] != "Thanks" for t in turns)
    assert turns[-1]["speaker"] == "Jane Doe"
    assert "Thanks, John" in turns[-1]["text"]


def test_section_title_with_digits_is_not_a_speaker():
    text = "Operator\nQ3 Results - Revenue grew\nMore prose follows here.\n"
    turns = parse_speaker_turns(text)
    assert all(t["speaker"] != "Q3 Results" for t in turns)
    assert "Q3 Results - Revenue grew" in turns[-1]["text"]


def test_gaap_line_is_not_a_speaker():
    text = "Operator\nNet Income - GAAP\nThe metric reached 42 million.\n"
    turns = parse_speaker_turns(text)
    assert all(t["speaker"] != "Net Income" for t in turns)
    assert "Net Income - GAAP" in turns[-1]["text"]


def test_repeated_header_without_cargo_word_is_a_speaker():
    # Sin vocabulario de cargo pero repetida en cada turno: es una cabecera
    # real (un titulo de seccion aparece una sola vez).
    text = (
        "Operator\nWelcome.\n"
        "Sam Altman, OpenAI\nFirst answer.\n"
        "Operator\nNext question.\n"
        "Sam Altman, OpenAI\nSecond answer.\n"
    )
    turns = parse_speaker_turns(text)
    speakers = [t["speaker"] for t in turns]
    assert speakers.count("Sam Altman") == 2
    assert turns[1]["role"] == "OpenAI"



# --- Ronda 2 (auditor 1, FAV con reservas): la repeticion sola no basta ----


def test_repeated_gaap_line_is_still_prose():
    # Repetida dos veces: la repeticion sola no basta sin nombre de persona.
    text = (
        "Operator\nFirst section.\nNet Income - GAAP\nSome prose.\n"
        "Net Income - GAAP\nMore prose.\n"
    )
    turns = parse_speaker_turns(text)
    assert all(t["speaker"] != "Net Income" for t in turns)
    assert turns[-1]["speaker"] == "Operator"
    assert "Net Income - GAAP" in turns[-1]["text"]


def test_thanks_with_cargo_role_is_still_prose():
    # "Chairman" es cargo, pero "Thanks" no es nombre de persona.
    text = "Jane Doe, CFO\nThanks, Chairman\nOpening the Q&A now.\n"
    turns = parse_speaker_turns(text)
    assert all(t["speaker"] != "Thanks" for t in turns)
    assert turns[-1]["speaker"] == "Jane Doe"
    assert "Thanks, Chairman" in turns[-1]["text"]


def test_person_shaped_particulas():
    # "Carlos de la Cruz, CEO": las particulas en minuscula no descartan.
    assert _person_shaped("Carlos de la Cruz")
    assert _person_shaped("Ludwig van Beethoven")
    assert _person_shaped("Wernher von Braun")
    # La particula no abre el nombre y una sola capital no basta.
    assert not _person_shaped("de la Cruz")
    assert not _person_shaped("Carlos de")
    # "Good Afternoon" / saludos repetidos no son hablantes.
    assert not _person_shaped("Good Afternoon")
    assert not _person_shaped("Good Morning Everyone")
    assert not _person_shaped("Hello Everyone")


def test_person_shaped_saludos_nuevos_y_particulas_extra():
    # Pin de la reserva del auditor: cada saludo nuevo queda descartado
    # aunque la linea se repita, y las particulas y/e/di se admiten dentro
    # del nombre pero no lo abren ni bastan solas.
    assert not _person_shaped("Good Morning")
    assert not _person_shaped("Good Evening")
    assert not _person_shaped("Welcome Everyone")
    assert not _person_shaped("Hello Everybody")
    assert not _person_shaped("Thank You")
    assert not _person_shaped("Buenas Tardes")
    assert _person_shaped("Maria de los Angeles")
    assert _person_shaped("Juan Garcia y Martinez")
    assert _person_shaped("Leonardo di Caprio")
    assert not _person_shaped("y Martinez")
    assert not _person_shaped("Maria y")
@pytest.mark.parametrize("name", [
    "Good Garcia", "Morning Garcia", "Afternoon Garcia", "Evening Garcia",
    "Hello Garcia", "Hi Garcia", "Hey Garcia", "Everyone Garcia",
    "Everybody Garcia", "Ladies Garcia", "Gentlemen Garcia",
    "Welcome Garcia", "Greetings Garcia", "Bonjour Garcia",
    "Buenos Garcia", "Buenas Garcia", "Hola Garcia", "Thank Garcia",
    "Thanks Garcia",
])
def test_person_shaped_saludos_parametrizado(name):
    # Cada palabra de saludo queda pineada por separado: ni abriendo el
    # nombre ni como segunda palabra puede colar una persona falsa.
    assert not _person_shaped(name)


@pytest.mark.parametrize("name", [
    "Leonardo di Caprio",
    "Juan Garcia y Martinez",
    "Maria de los Angeles e Iglesias",
])
def test_headers_particulas_y_e_di_parse(name):
    # Las particulas y/e/di tambien pasan por el regex _HEADER: la cabecera
    # "Nombre, Cargo" crea el hablante completo (regresion del corte en la
    # primera minuscula).
    turns = parse_speaker_turns(name + ", CEO\nGracias por asistir.\n")
    assert turns[0]["speaker"] == name
    assert turns[0]["role"] == "CEO"


def test_headers_particulas_y_saludos():
    # "Good Afternoon" repetido (operadora saludando en varios cortes) no
    # crea hablante; "Carlos de la Cruz, CEO" si.
    text = (
        "Good Afternoon\n"
        "Welcome to the call.\n"
        "Good Afternoon\n"
        "Carlos de la Cruz, CEO\n"
        "Gracias y buenas tardes a todos.\n"
    )
    turns = parse_speaker_turns(text)
    speakers = {t["speaker"] for t in turns}
    assert "Good Afternoon" not in speakers
    assert "Carlos de la Cruz" in speakers
    assert next(t["speaker"] for t in turns if t["speaker"]) == "Carlos de la Cruz"


def test_typographic_apostrophe_name_with_cargo_is_a_speaker():
    text = "Sean O\u2019Brien, CFO\nMargins expanded in the quarter.\n"
    turns = parse_speaker_turns(text)
    assert turns[0]["speaker"] == "Sean O\u2019Brien"
    assert turns[0]["role"] == "CFO"


def test_spanish_cargo_is_a_speaker():
    text = "Ana L\u00f3pez, Analista\nLa pregunta es sobre margenes.\n"
    turns = parse_speaker_turns(text)
    assert turns[0]["speaker"] == "Ana L\u00f3pez"
    assert turns[0]["role"] == "Analista"


def test_single_word_name_with_cargo_is_prose():
    # Conservador: una sola palabra no es nombre de persona aunque el rol
    # nombre un cargo.
    text = "Operator\nMadonna, CEO\nStill prose here.\n"
    turns = parse_speaker_turns(text)
    assert all(t["speaker"] != "Madonna" for t in turns)
