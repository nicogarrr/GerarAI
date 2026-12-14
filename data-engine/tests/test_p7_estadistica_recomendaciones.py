"""P7 fiabilidad: validación estadística de recomendaciones.

Una tasa sin incertidumbre ni empresas distintas engaña: las fotos son
diarias y se solapan, así que 100 observaciones de 2 empresas no son
100 muestras independientes, y «100 % de acierto» con n=1 no prueba nada.
"""

from app.services.recommendation_history_service import _summary, _wilson_ci95


def test_wilson_n1_no_prueba_acierto() -> None:
    # 1/1: el intervalo sigue siendo anchísimo, no [1, 1].
    ci = _wilson_ci95(1, 1)
    assert ci is not None and ci[0] < 0.25 and ci[1] == 1.0


def test_wilson_sin_muestras_es_none() -> None:
    assert _wilson_ci95(0, 0) is None


def test_wilson_se_estrecha_con_n() -> None:
    small = _wilson_ci95(5, 10)
    big = _wilson_ci95(500, 1000)
    assert small is not None and big is not None
    assert (big[1] - big[0]) < (small[1] - small[0]) / 5
    assert big[0] < 0.5 < big[1]


def test_muchas_observaciones_de_pocas_empresas_es_muestra_pequena() -> None:
    samples = [
        {"company_id": 1 + (i % 2), "realized_return": 0.1, "excess_return": 0.05}
        for i in range(100)
    ]
    summary = _summary(samples)
    assert summary["samples"] == 100
    assert summary["distinct_companies"] == 2
    assert summary["excess_distinct_companies"] == 2
    assert summary["few_samples"] is True
    assert summary["beat_benchmark_rate"] == 1.0
    assert summary["beat_benchmark_rate_ci95"] is not None


def test_sin_exceso_no_hay_tasa_ni_intervalo() -> None:
    summary = _summary(
        [{"company_id": i, "realized_return": -0.1, "excess_return": None} for i in range(5)]
    )
    assert summary["distinct_companies"] == 5
    assert summary["few_samples"] is False
    assert summary["beat_benchmark_rate"] is None
    assert summary["beat_benchmark_rate_ci95"] is None
    assert summary["negative_rate"] == 1.0
    assert summary["negative_rate_ci95"][0] < 1.0
