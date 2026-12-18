"""Salud de proveedores compartida entre procesos (Redis).

Regresion 2026-12-15: el registro es memoria de cada proceso, la ingesta
corre en los workers y el backend HTTP nunca registraba un exito, asi que
/estado degradaba para siempre con "Proveedores de datos (sin comprobar)"
(15/16) con los proveedores funcionando. Ahora record_* publica en Redis
y overall_status lee lo fresco publicado por otros procesos.
"""

from __future__ import annotations

import time

import pytest

from app.services import data_source_health as dsh
from app.services.data_source_health import get_data_source_registry


class FakeRedis:
    def __init__(self) -> None:
        self.hash: dict[str, str] = {}

    def hset(self, key: str, field: str, value: str) -> None:
        self.hash[field] = value

    def expire(self, key: str, seconds: int) -> None:
        pass

    def hgetall(self, key: str) -> dict[str, str]:
        return dict(self.hash)


@pytest.fixture()
def registry(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(dsh, "_shared_client", lambda: fake)
    # Un registro nuevo evita heredar sondas y tiempos de otra prueba;
    # monkeypatch restaura el singleton original al terminar.
    monkeypatch.setattr(dsh.DataSourceHealthRegistry, "_instance", None)
    return get_data_source_registry(), fake


def test_fallos_al_arrancar_no_acreditan_salud_ni_adelantan_el_circuito(registry):
    reg, fake = registry
    source = reg.get_status("yahoo_finance")
    for n in range(1, source.failure_threshold):
        reg.record_failure("yahoo_finance", "timeout")
        assert source.consecutive_failures == n
        assert source.last_checked_at is not None
        assert source.state == dsh.CircuitState.CLOSED and source.can_attempt()
        assert source.as_dict()["status"] == "unknown"
        assert fake.hash["yahoo_finance"].startswith("unknown|closed|")
        assert reg.overall_status() == "unknown"

    reg.record_failure("yahoo_finance", "timeout")
    assert source.state == dsh.CircuitState.OPEN
    assert reg.overall_status() == "degraded"
    reg.record_success("yahoo_finance", 21.0)
    assert reg.overall_status() == "healthy"


def test_tres_fuentes_solo_con_fallos_no_prueban_salud_en_otro_proceso(registry):
    reg, _fake = registry
    for key in ("yahoo_finance", "ecb", "sec_edgar"):
        reg.record_failure(key, "timeout")
    assert reg._shared_status() is None
    assert reg.summary()["overall_status"] == "unknown"


def test_un_fallo_aislado_tras_exito_mantiene_la_tolerancia_del_circuito(registry):
    reg, _fake = registry
    reg.record_success("yahoo_finance")
    reg.record_failure("yahoo_finance", "timeout")
    assert reg.get_status("yahoo_finance").state == dsh.CircuitState.CLOSED
    assert reg.overall_status() == "healthy"


def test_senal_compartida_sin_circuito_valido_no_prueba_salud(registry):
    reg, fake = registry
    now = time.time()
    for key in ("yahoo_finance", "ecb"):
        fake.hash[key] = f"healthy|closed|{now:.0f}"
    fake.hash["sec_edgar"] = f"healthy|unknown|{now:.0f}"
    assert reg.overall_status() == "unknown"


def test_sin_senal_compartida_sigue_unknown(registry):
    reg, _fake = registry
    assert reg.overall_status() == "unknown"


def test_exitos_de_otros_procesos_dan_healthy_sin_sondeo_local(registry):
    reg, fake = registry
    now = time.time()
    for key in ("yahoo_finance", "ecb", "sec_edgar"):
        fake.hash[key] = f"healthy|closed|{now:.0f}"
    assert reg.overall_status() == "healthy"
    assert reg.summary()["overall_status"] == "healthy"


def test_dos_fuentes_sanas_no_bastan(registry):
    reg, fake = registry
    now = time.time()
    for key in ("yahoo_finance", "ecb"):
        fake.hash[key] = f"healthy|closed|{now:.0f}"
    assert reg.overall_status() == "unknown"


def test_circuito_abierto_fresco_degrada(registry):
    reg, fake = registry
    now = time.time()
    for key in ("yahoo_finance", "ecb", "esef"):
        fake.hash[key] = f"healthy|closed|{now:.0f}"
    fake.hash["sec_edgar"] = f"failing|open|{now:.0f}"
    assert reg.overall_status() == "degraded"


def test_gdelt_suplementario_fresco_no_degrada_el_agregado(registry):
    # #9424 excluyo el freno GDELT del agregado, pero el registro
    # compartido seguia degradando por la misma fuente (429 casi siempre,
    # fallback RSS automatico, news vigila la frescura real).
    reg, fake = registry
    now = time.time()
    for key in ("yahoo_finance", "ecb", "sec_edgar"):
        fake.hash[key] = f"healthy|closed|{now:.0f}"
    fake.hash["gdelt"] = f"failing|open|{now:.0f}"
    assert reg.overall_status() == "healthy"
    # El detalle sigue mostrando la fuente y su estado real.
    gdelt = next(s for s in reg.summary()["sources"] if s["name"] == "GDELT Project")
    assert gdelt["fallback_source"] == "rss"
    assert gdelt["fallback_automatic"] is True


def test_gdelt_sano_no_cuenta_como_prueba_de_salud(registry):
    reg, fake = registry
    now = time.time()
    for key in ("yahoo_finance", "ecb", "gdelt"):
        fake.hash[key] = f"healthy|closed|{now:.0f}"
    assert reg.overall_status() == "unknown"


def test_gdelt_local_con_circuito_abierto_no_degrada(registry):
    reg, _fake = registry
    reg.sources["gdelt"].state = dsh.CircuitState.OPEN
    reg.sources["gdelt"].last_checked_at = "2026-12-15T21:21:00+00:00"
    assert reg.overall_status() == "unknown"


def test_entrada_vieja_no_prueba_nada(registry):
    reg, fake = registry
    viejo = time.time() - reg.SHARED_FRESH_SECONDS - 60
    for key in ("yahoo_finance", "ecb", "esef"):
        fake.hash[key] = f"healthy|closed|{viejo:.0f}"
    fake.hash["sec_edgar"] = f"failing|open|{viejo:.0f}"
    assert reg.overall_status() == "unknown"


def test_record_success_publica_y_record_failure_sin_throttle(registry):
    reg, fake = registry
    reg.record_success("yahoo_finance", 12.0)
    assert fake.hash["yahoo_finance"].startswith("healthy|closed|")
    # Segundo exito inmediato: throttle, no republica.
    fake.hash.clear()
    reg.record_success("yahoo_finance", 12.0)
    assert "yahoo_finance" not in fake.hash
    # Un fallo publica siempre, aunque el throttle este caliente.
    reg.record_failure("yahoo_finance", "boom")
    assert "yahoo_finance" in fake.hash


def test_redis_caido_no_rompe_ni_afirma_salud(registry, monkeypatch):
    reg, _fake = registry

    def explota():
        raise RuntimeError("redis caido")

    monkeypatch.setattr(dsh, "_shared_client", explota)
    reg.record_success("ecb", 1.0)  # no lanza
    for source in reg.sources.values():
        source.last_checked_at = None
    assert reg.overall_status() == "unknown"


def test_fuente_fuera_de_precios_no_degrada_el_agregado(registry):
    # El agregado promete precios/fundamentales: Alpha Vantage (cuota
    # diaria agotada, sin consumidores) o un carril regional con el
    # circuito abierto no pueden dejar «providers» degradado permanente
    # con Yahoo/SEC/BCE sanos. Siguen visibles en el detalle.
    reg, fake = registry
    now = time.time()
    for key in ("yahoo_finance", "ecb", "sec_edgar"):
        fake.hash[key] = f"healthy|closed|{now:.0f}"
    for key in ("alpha_vantage", "subtel", "eurostat"):
        fake.hash[key] = f"failing|open|{now:.0f}"
    assert reg.overall_status() == "healthy"
    reg.sources["alpha_vantage"].state = dsh.CircuitState.OPEN
    reg.sources["alpha_vantage"].last_checked_at = "2026-12-15T23:52:00+00:00"
    assert reg.overall_status() == "healthy"


def test_recuperacion_rapida_reemplaza_el_fallo_compartido_sin_esperar_otro_tick(registry, monkeypatch):
    reg, fake = registry
    now = time.time()
    monkeypatch.setattr(dsh.time, "time", lambda: now)
    for key in ("yahoo_finance", "ecb", "sec_edgar"):
        reg.record_success(key)
    assert reg._shared_status() == "healthy"

    # Tres fallos abren el circuito. Una consulta que ya estaba en vuelo
    # termina bien unos segundos después: la recuperación es una transición,
    # no el latido repetido de una fuente que ya estaba sana.
    for _ in range(reg.sources["yahoo_finance"].failure_threshold):
        reg.record_failure("yahoo_finance", "timeout")
    assert reg._shared_status() == "degraded"
    now += 10
    reg.record_success("yahoo_finance")
    assert reg._shared_status() == reg.overall_status() == "healthy"

    # Se conserva el throttle para los éxitos repetidos.
    published = fake.hash["yahoo_finance"]
    now += 1
    reg.record_success("yahoo_finance")
    assert fake.hash["yahoo_finance"] == published


def test_aggregate_affected_nombra_proveedor_y_motivo_sin_ttl(registry):
    # El detalle publico de /estado y la banda: que proveedor del
    # agregado falla y por que, fusionando local y compartido. Sin
    # fuentes fuera del agregado y sin TTL/conteos/errores.
    reg, fake = registry
    now = time.time()
    fake.hash["sec_edgar"] = f"failing|open|{now:.0f}"
    fake.hash["alpha_vantage"] = f"failing|open|{now:.0f}"
    reg.sources["yahoo_finance"].state = dsh.CircuitState.HALF_OPEN
    affected = reg.aggregate_affected()
    assert affected == [
        {"key": "sec_edgar", "name": "SEC EDGAR", "reason": "circuit_open"},
        {"key": "yahoo_finance", "name": "Yahoo Finance", "reason": "probing"},
    ]


def test_stooq_fuera_del_agregado_no_degrada_ni_prueba_salud(registry):
    # Stooq es respaldo (Finnhub/FMP cubren precio/fundamentales): su
    # circuito abierto no degrada «providers» ni sale en el detalle de
    # la banda, y su éxito no cuenta como prueba de salud del agregado.
    # Sigue en el registro/detalle con su estado real.
    reg, fake = registry
    assert "stooq" not in dsh.AGGREGATE_SOURCES
    now = time.time()
    for key in ("yahoo_finance", "ecb", "sec_edgar"):
        fake.hash[key] = f"healthy|closed|{now:.0f}"
    fake.hash["stooq"] = f"failing|open|{now:.0f}"
    reg.sources["stooq"].state = dsh.CircuitState.OPEN
    reg.sources["stooq"].last_checked_at = "2026-12-18T21:00:00+00:00"
    assert reg.overall_status() == "healthy"
    assert reg.aggregate_affected() == []
    stooq = next(s for s in reg.summary()["sources"] if s["name"] == "Stooq")
    assert stooq["status"] == "failing"
    # Ni prueba salud: dos del agregado + Stooq sano no bastan.
    fake.hash.clear()
    reg.sources["stooq"].state = dsh.CircuitState.CLOSED
    for key in ("yahoo_finance", "ecb", "stooq"):
        fake.hash[key] = f"healthy|closed|{now:.0f}"
    assert reg.overall_status() == "unknown"
