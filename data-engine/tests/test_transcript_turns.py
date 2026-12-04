"""Parser de turnos de hablante de transcripciones oficiales."""

from app.services.transcript_turns import parse_speaker_turns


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
