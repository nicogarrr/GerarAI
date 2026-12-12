"""Caducidad de arrastres (art. 49.1.b) y cuenta atrás al 31-dic."""

from datetime import date
from decimal import Decimal

from app.services.tax_harvest_service import TaxHarvestService
from app.services.tax_irpf_filing import build_loss_compensation


def test_arrastre_caduca_tras_cuatro_ejercicios():
    # Pérdida de 2022: último ejercicio aprovechable 2026.
    out = build_loss_compensation(
        [], Decimal("0"), Decimal("0"), 2026,
        declared_pending={2022: Decimal("1000"), 2024: Decimal("500")},
    )
    by_year = {i["year"]: i for i in out["prior_losses"]}
    assert by_year[2022]["last_usable_year"] == 2026
    assert by_year[2022]["expires_this_year"] is True
    assert by_year[2022]["years_remaining"] == 0
    assert by_year[2024]["last_usable_year"] == 2028
    assert by_year[2024]["expires_this_year"] is False
    assert out["expiring_this_year_base"] == 1000.0


def test_lo_absorbido_este_ano_ya_no_caduca():
    out = build_loss_compensation(
        [], Decimal("400"), Decimal("0"), 2026,
        declared_pending={2022: Decimal("1000")},
    )
    assert out["prior_losses"][0]["remaining_base"] == 600.0
    assert out["expiring_this_year_base"] == 600.0


def test_sin_arrastres_caducando_es_cero_no_ausente():
    out = build_loss_compensation(
        [], Decimal("0"), Decimal("0"), 2026,
        declared_pending={2025: Decimal("10")},
    )
    assert out["expiring_this_year_base"] == 0.0


def test_cosecha_fuera_de_temporada_trae_cuenta_atras():
    out = TaxHarvestService().scan(
        None, fiscal_year=2026, today=date(2026, 9, 15)  # type: ignore[arg-type]
    )
    assert out["available"] is False
    assert out["year_end"]["sell_by"] == "2026-12-31"
    assert out["year_end"]["days_left"] == 107
    assert "33.5.f" in out["year_end"]["note"]
