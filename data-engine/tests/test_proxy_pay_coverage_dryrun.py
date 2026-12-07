"""Dry-run de cobertura de proxy_pay_facts: informe por motivo, sin red real."""

import importlib.util
import time
from datetime import date
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "proxy_pay_coverage_dryrun", Path(__file__).parent.parent / "scripts" / "proxy_pay_coverage_dryrun.py"
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

FIX = Path(__file__).parent / "fixtures" / "proxy_pay"
TODAY = date(2026, 12, 7)


def _subs(*filings):
    return {
        "filings": {
            "recent": {
                "form": [f[0] for f in filings],
                "accessionNumber": [f[1] for f in filings],
                "primaryDocument": [f[2] for f in filings],
                "filingDate": [f[3] for f in filings],
            }
        }
    }


def test_latest_def14a_elige_la_mas_reciente_y_solo_def14a():
    s = _subs(
        ("10-K", "1-1-1", "k.htm", "2026-12-01"),
        ("DEF 14A", "0000-26-000002", "new.htm", "2026-02-01"),
        ("DEF 14A", "0000-25-000001", "old.htm", "2025-02-01"),
        ("DEF 14A", "0000-24-000009", "", "2026-09-01"),
        ("DEFA14A", "0000-26-000003", "add.htm", "2026-03-01"),
    )
    url, filed = mod.latest_def14a(s, "0000320193")
    assert filed == "2026-02-01" and url.endswith("/320193/000026000002/new.htm")


def test_latest_def14a_ninguno():
    assert mod.latest_def14a(_subs(("10-K", "a", "k.htm", "2026-01-01")), "5") is None
    assert mod.latest_def14a({}, "5") is None


def _run(world: dict, companies):
    def fj(url):
        key = url.split("CIK")[1][:10]
        v = world[key]
        if isinstance(v, Exception):
            raise v
        return v[0]

    def ft(url):
        return world["TEXT"][url.rsplit("/", 1)[1]]

    return mod.run(companies, fetch_json=fj, fetch_text=ft, today=TODAY)


def test_informe_separa_huecos_por_motivo():
    world = {
        "0000320193": (_subs(("DEF 14A", "0-0-1", "a.htm", "2026-01-08")),),
        "0000000001": (_subs(("10-K", "x", "k.htm", "2026-01-01")),),
        "0000000002": (_subs(("DEF 14A", "0-0-2", "b.htm", "2026-01-08")),),
        "0000000003": RuntimeError("boom"),
        "0000000004": (_subs(("DEF 14A", "0-0-3", "c.htm", "2024-01-08")),),
        "TEXT": {
            "a.htm": (FIX / "AAPL.htm").read_text(),
            "b.htm": (FIX / "INTC.htm").read_text(),
            "c.htm": (FIX / "AAPL.htm").read_text(),
        },
    }
    rep = _run(
        world,
        [("AAPL", "320193"), ("FOREIGN", "1"), ("INTC", "2"), ("BAD", "3"), ("OLD", "4")],
    )
    assert rep["examined"] == 5 and rep["with_ceo_total"] == 2
    assert rep["gaps"]["sin_def14a"] == {"n": 1, "tickers": ["FOREIGN"]}
    assert rep["gaps"]["sin_etiquetas_ecd"]["tickers"] == ["INTC"]
    assert rep["gaps"]["error:RuntimeError"]["tickers"] == ["BAD"]
    assert rep["currencies"] == {"USD": 2}
    assert rep["by_ticker"]["AAPL"]["ceo_years"] == 5
    assert rep["by_ticker"]["AAPL"]["latest_period_end"] == "2025-09-27"
    assert rep["by_ticker"]["AAPL"]["def14a_antiguo"] is False
    assert rep["by_ticker"]["OLD"]["def14a_antiguo"] is True and rep["def14a_antiguo"] == 1
    assert rep["dry_run"] is True


def test_antiguedad_limite_400_dias():
    world = {
        "0000000005": (_subs(("DEF 14A", "0-0-5", "d.htm", "2025-11-02")),),  # 400 dias
        "0000000006": (_subs(("DEF 14A", "0-0-6", "e.htm", "2025-11-01")),),  # 401 dias
        "TEXT": {
            "d.htm": (FIX / "AAPL.htm").read_text(),
            "e.htm": (FIX / "AAPL.htm").read_text(),
        },
    }
    rep = _run(world, [("A", "5"), ("B", "6")])
    assert rep["by_ticker"]["A"]["def14a_antiguo"] is False
    assert rep["by_ticker"]["B"]["def14a_antiguo"] is True


def test_descartes_se_acumulan():
    world = {
        "0000000007": (_subs(("DEF 14A", "0-0-7", "v.htm", "2026-01-01")),),
        "TEXT": {"v.htm": (FIX / "V.htm").read_text()},
    }
    rep = _run(world, [("V", "7")])
    assert rep["discarded_facts"] == {"valor_no_numerico": 4}


def test_suelo_de_peticiones_5_por_segundo():
    assert mod.MIN_INTERVAL >= 0.2
    # el suelo real: dos llamadas seguidas tardan >= MIN_INTERVAL
    from app.services import class_filer_eps_service as http
    from app.services.connectors import sec_pacing

    orig = (http._fetch_json, http._fetch_bytes, sec_pacing.pacer.wait_sync)
    http._fetch_json = lambda u: {}
    http._fetch_bytes = lambda u: b""
    sec_pacing.pacer.wait_sync = lambda: None
    try:
        fj, ft = mod._make_fetchers()
        t0 = time.monotonic()
        fj("u")
        ft("u")
        fj("u")
        assert time.monotonic() - t0 >= 2 * mod.MIN_INTERVAL - 0.01
    finally:
        http._fetch_json, http._fetch_bytes, sec_pacing.pacer.wait_sync = orig


def test_fecha_de_presentacion_malformada_cae_en_error_sin_cortar_el_informe():
    world = {
        "0000000008": (_subs(("DEF 14A", "0-0-8", "f.htm", "no-es-fecha")),),
        "0000000009": (_subs(("DEF 14A", "0-0-9", "g.htm", "2026-01-01")),),
        "TEXT": {"f.htm": (FIX / "AAPL.htm").read_text(), "g.htm": (FIX / "AAPL.htm").read_text()},
    }
    rep = _run(world, [("BADDATE", "8"), ("GOOD", "9")])
    assert rep["gaps"]["error:ValueError"]["tickers"] == ["BADDATE"]
    assert rep["with_ceo_total"] == 1 and rep["examined"] == 2
