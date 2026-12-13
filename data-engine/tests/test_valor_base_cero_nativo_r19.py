"""Guard r19: ninguna superficie resucita un market_value viejo.

Inicio/Cartera se corrigio en r17 (cero nativo es un valor real), pero
Inteligencia, la Matriz de riesgo y el analisis de cartera del Cerebro
seguian con ``market_value_native or market_value`` / igualdad estricta
de divisa: la misma posicion pesaba distinto segun la pantalla. La
regla vive en ``position_base_value`` y en los dos servicios de pesos;
este pin impide que el patron ``or`` vuelva a esas superficies.
"""
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[1] / "app" / "services"


def test_sin_resurreccion_de_market_value_viejo():
    for name in (
        "position_value.py",
        "portfolio_intelligence_service.py",
        "portfolio_risk_matrix_service.py",
        "chat_service.py",
        "risk_service.py",
        "user_context.py",
        "materiality_service.py",
        "brain_account_tools.py",
    ):
        source = (SERVICES / name).read_text(encoding="utf-8")
        assert "market_value_native or" not in source, name


def test_matriz_normaliza_divisa_como_inteligencia():
    source = (SERVICES / "portfolio_risk_matrix_service.py").read_text(encoding="utf-8")
    assert "position.currency == base_currency" not in source
