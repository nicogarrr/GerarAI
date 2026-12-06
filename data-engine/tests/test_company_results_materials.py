"""Historico de notas y presentaciones de resultados por empresa, leido de EDGAR bajo demanda."""

import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from app.services import earnings_materials_service as svc

ACC_Q3, ACC_PROD, ACC_Q2 = "0001-26-000003", "0001-26-000002", "0001-26-000001"


def _subs(rows, extra_forms=()):
    forms, items, dates, accs = zip(*rows) if rows else ((), (), (), ())
    return {"filings": {"recent": {
        "form": [*forms, *extra_forms], "items": [*items, *[""] * len(extra_forms)],
        "filingDate": [*dates, *["2026-01-01"] * len(extra_forms)],
        "accessionNumber": [*accs, *[f"x-{i}" for i in range(len(extra_forms))]],
    }}}


def _index(*types, prefix=""):
    rows = "".join(f"<tr><td>{i}</td><td>{t}</td><td><a href='/x'>{prefix}{t.lower().replace('.', '').replace('-', '')}.htm</a></td><td>{t}</td></tr>"
                   for i, t in enumerate(types, 1))
    return f"<table>{rows}</table>"


PRESS = "<html><body><h1>Tesla Announces Third Quarter 2026 Financial Results</h1><p>three months ended September 30, 2026</p></body></html>"
DECK = "<html><body><h1>Q3 2026 Update</h1><p>Presentation</p></body></html>"
PRODUCTION = "<html><body><h1>Tesla Releases Production and Deliveries</h1><p>for the quarter</p></body></html>"
OLD_ONLY = "<html><body><h1>Tesla Announces Financial Results</h1><p>quarter ended September 30, 2025</p></body></html>"


class FakeSEC:
    def __init__(self, submissions, docs, cik="0001318605", fail=()):
        self._subs, self._docs, self._cik, self.fail = submissions, docs, cik, set(fail)
        self.doc_calls = 0

    @staticmethod
    def filing_index_url(cik, accession):
        return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"

    async def cik_for_ticker(self, ticker, entity_name=None, exchange=None):
        if "cik" in self.fail:
            raise RuntimeError("red")
        return self._cik

    async def submissions(self, cik):
        if "submissions" in self.fail:
            raise RuntimeError("403")
        return self._subs

    async def filing_document(self, url):
        self.doc_calls += 1
        name = url.rsplit("/", 1)[-1]
        if name in self.fail or name not in self._docs:
            raise RuntimeError("fallo")
        return self._docs[name].encode(), "text/html"

    async def filing_document_head(self, url, max_bytes=32768):
        raw, _ = await self.filing_document(url)
        return raw[:max_bytes]


def _docs(acc, index, **named):
    base = {f"{acc}-index.htm": index}
    base.update({f"{k}.htm": v for k, v in named.items()})
    return base


TODAY = date(2026, 12, 5)
ROWS = [("8-K", "2.02,9.01", "2026-10-21", ACC_Q3), ("8-K", "2.02,9.01", "2026-10-02", ACC_PROD), ("8-K", "5.07", "2026-06-10", "v-1")]


@pytest.fixture(autouse=True)
def _clear():
    svc.reset_cache()
    yield
    svc.reset_cache()


def _run(sec, **kw):
    return asyncio.run(svc.history_materials(sec=sec, ticker="TSLA", today=TODAY, **kw))


def _docset():
    docs = {}
    docs.update(_docs(ACC_Q3, _index("EX-99.1", "EX-99.2", prefix="q3"), q3ex991=PRESS, q3ex992=DECK))
    docs.update(_docs(ACC_PROD, _index("EX-99.1", prefix="pr"), prex991=PRODUCTION))
    return docs


def test_ok_enlaza_nota_y_presentacion_con_el_periodo_declarado_por_el_propio_documento():
    docs = _docset()
    sec = FakeSEC(_subs(ROWS), docs)
    out = _run(sec, limit=2)
    assert out["status"] == "ok"
    q3 = out["items"][0]
    assert q3["status"] == "ok" and q3["period_label"] == "Sep/2026" and q3["accession"] == ACC_Q3
    assert [(d["kind"], d["exhibit"]) for d in q3["documents"]] == [("nota_prensa", "EX-99.1"), ("presentacion", "EX-99.2")]
    assert all(d["url"].startswith("https://www.sec.gov/Archives/edgar/data/1318605/") for d in q3["documents"])
    assert q3["filed_at"] == "2026-10-21" and q3["filing_url"].endswith(f"{ACC_Q3}-index.htm")


def test_2_02_de_produccion_sin_periodo_declarado_no_enlaza_nada():
    out = _run(FakeSEC(_subs(ROWS), _docset()), limit=2)
    prod = out["items"][1]
    assert prod["accession"] == ACC_PROD
    assert prod["status"] == "periodo_no_verificado" and prod["documents"] == []
    assert prod["filing_url"]


def test_solo_la_nota_de_prensa_declara_el_periodo_un_documento_cualquiera_no():
    prod = "<html><body><h1>Tesla Releases Production and Deliveries</h1><p>quarter ended September 30, 2026</p></body></html>"
    sec = FakeSEC(_subs([("8-K", "2.02", "2026-10-02", ACC_PROD)]), _docs(ACC_PROD, _index("EX-99.1", prefix="pr"), prex991=prod))
    item = _run(sec)["items"][0]
    assert item["status"] == "periodo_no_verificado" and item["documents"] == []


def test_anexo_caido_con_periodo_ya_declarado_se_muestra_parcial_y_no_se_memoriza():
    sec = FakeSEC(_subs(ROWS[:1]), _docs(ACC_Q3, _index("EX-99.1", "EX-99.2", prefix="q3"), q3ex991=PRESS, q3ex992=DECK), fail=("q3ex992.htm",))
    item = _run(sec)["items"][0]
    assert item["status"] == "ok" and item["partial"] is True
    assert [d["exhibit"] for d in item["documents"]] == ["EX-99.1"]
    assert svc._cache == {}
    sec.fail.clear()
    full = _run(sec)["items"][0]
    assert full["partial"] is False and [d["exhibit"] for d in full["documents"]] == ["EX-99.1", "EX-99.2"]


def test_comparativa_del_año_previo_no_es_periodo():
    sec = FakeSEC(_subs(ROWS[:1]), _docs(ACC_Q3, _index("EX-99.1", prefix="q3"), q3ex991=OLD_ONLY))
    item = _run(sec)["items"][0]
    assert item["status"] == "periodo_no_verificado" and item["documents"] == []


def test_anexo_que_contradice_el_periodo_no_se_enlaza():
    other = "<html><body><h1>Q2 2026 Update</h1><p>quarter ended June 30, 2026</p></body></html>"
    sec = FakeSEC(_subs(ROWS[:1]), _docs(ACC_Q3, _index("EX-99.1", "EX-99.2", prefix="q3"), q3ex991=PRESS, q3ex992=other))
    item = _run(sec)["items"][0]
    assert [d["exhibit"] for d in item["documents"]] == ["EX-99.1"]


def test_fallos_de_red_son_no_disponible_nunca_sin_material():
    assert _run(FakeSEC(_subs(ROWS), {}, fail=("cik",))) == {"status": "no_disponible", "items": []}
    assert _run(FakeSEC(_subs(ROWS), {}, fail=("submissions",))) == {"status": "no_disponible", "items": []}
    assert _run(FakeSEC({**_subs(ROWS), "_fallback": True}, {})) == {"status": "no_disponible", "items": []}
    # indice del filing caido: el item sale no_disponible (con su filing), no vacio ni ok
    out = _run(FakeSEC(_subs(ROWS[:1]), {}))
    assert out["status"] == "ok" and out["items"][0]["status"] == "no_disponible" and out["items"][0]["documents"] == []
    # un anexo caido sin periodo ya confirmado: incompleto, no se memoriza y sale no_disponible
    svc.reset_cache()
    sec = FakeSEC(_subs(ROWS[:1]), _docs(ACC_Q3, _index("EX-99.1", prefix="q3"), q3ex991=PRESS), fail=("q3ex991.htm",))
    item = _run(sec)["items"][0]
    assert item["status"] == "no_disponible"
    assert svc._cache == {}


@pytest.mark.parametrize("subs", [
    {"filings": {"recent": {"form": ["8-K"], "items": [], "filingDate": ["2026-10-21"], "accessionNumber": ["a"]}}},
    {"filings": []}, {"filings": {"recent": "x"}}, {},
])
def test_submissions_malformadas_son_no_disponible(subs):
    assert _run(FakeSEC(subs, {}))["status"] == "no_disponible"


def test_sin_cik_y_emisor_extranjero_son_sin_cobertura_no_ausencia():
    assert _run(FakeSEC(_subs(ROWS), {}, cik=None)) == {"status": "sin_cobertura_sec", "items": []}
    foreign = _subs([("6-K", "", "2026-10-21", "f-1"), ("20-F", "", "2026-03-01", "f-2")])
    assert _run(FakeSEC(foreign, {})) == {"status": "sin_cobertura_sec", "items": []}


def test_results_filings_solo_2_02_sin_futuros_una_por_fecha_y_con_limite():
    subs = _subs([
        ("8-K/A", "2.02", "2026-10-21", "a-amend"), ("8-K", "2.02", "2026-10-21", "a-base"),
        ("8-K", "2.02", "2026-12-20", "future"), ("8-K", "5.07", "2026-09-01", "vote"),
        ("10-Q", "2.02", "2026-08-01", "q"), ("8-K", "8.01, 2.02", "2026-07-22", "spaces"),
        ("8-K", "2.02", "no-date", "bad"), ("8-K", "2.02", "2026-05-01", ""),
    ])
    out = svc.results_filings(subs, 5, TODAY)
    assert [f["accession"] for f in out] == ["a-base", "spaces"]
    assert svc.results_filings(subs, 1, TODAY) == [out[0]]
    assert svc.results_filings(subs, 0, TODAY) == []
    only_amend = _subs([("8-K/A", "2.02", "2026-10-21", "a-amend")])
    assert svc.results_filings(only_amend, 3, TODAY)[0]["form"] == "8-K/A"


def test_declared_period_label_ventana_0_a_135_dias():
    html = "<p>quarter ended September 30, 2026</p>"
    assert svc.declared_period_label(html, date(2026, 9, 30)) == "Sep/2026"
    assert svc.declared_period_label(html, date(2026, 9, 29)) is None  # presentado antes del cierre
    assert svc.declared_period_label(html, date(2027, 2, 12)) == "Sep/2026"  # 135 dias
    assert svc.declared_period_label(html, date(2027, 2, 13)) is None
    assert svc.declared_period_label("<p>quarter ended Smarch 30, 2026</p>", date(2026, 10, 1)) is None
    assert svc.declared_period_label("<p>sin periodo</p>", date(2026, 10, 1)) is None
    both = "<p>quarter ended September 30, 2025 compared with quarter ended September 30, 2026</p>"
    assert svc.declared_period_label(both, date(2026, 10, 21)) == "Sep/2026"


def test_limite_se_acota_y_el_resultado_ok_se_memoriza():
    rows = [("8-K", "2.02", f"2026-{m:02d}-15", f"a-{m}") for m in range(1, 12)]
    sec = FakeSEC(_subs(rows), {})
    assert len(_run(sec, limit=100)["items"]) == 8
    assert len(_run(sec, limit=0)["items"]) == 1
    docs = _docs(ACC_Q3, _index("EX-99.1", prefix="q3"), q3ex991=PRESS)
    sec = FakeSEC(_subs(ROWS[:1]), docs)
    assert _run(sec)["items"][0]["status"] == "ok"
    calls = sec.doc_calls
    assert _run(sec)["items"][0]["status"] == "ok"
    assert sec.doc_calls == calls  # segunda lectura sale de cache, sin tocar la SEC


def test_ruta_acota_limit_y_devuelve_404_si_la_empresa_no_existe(monkeypatch):
    from fastapi import HTTPException

    from app.api.routes import company_events as route
    from app.services.connectors import sec as sec_mod

    sec = FakeSEC(_subs(ROWS[:1]), _docs(ACC_Q3, _index("EX-99.1", prefix="q3"), q3ex991=PRESS))
    monkeypatch.setattr(sec_mod, "SECClient", lambda: sec)
    monkeypatch.setattr(route, "resolve_company", lambda db, t: SimpleNamespace(ticker="TSLA", name="Tesla", exchange="NASDAQ") if t == "tsla" else None)
    out = asyncio.run(route.get_company_results_materials("tsla", limit=6, db=None))
    assert out["ticker"] == "TSLA" and out["status"] == "ok" and out["items"][0]["documents"][0]["exhibit"] == "EX-99.1"
    assert out["source"].startswith("SEC EDGAR")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(route.get_company_results_materials("nope", limit=6, db=None))
    assert exc.value.status_code == 404


def test_presupuesto_agotado_devuelve_parcial_con_no_disponible_para_los_pendientes(monkeypatch):
    class Slow(FakeSEC):
        async def filing_document(self, url):
            if ACC_PROD in url:
                await asyncio.sleep(5)
            return await super().filing_document(url)

    monkeypatch.setattr(svc, "TOTAL_BUDGET_S", 0.2)
    out = _run(Slow(_subs(ROWS), _docset()), limit=2)
    assert out["status"] == "ok"
    assert [i["status"] for i in out["items"]] == ["ok", "no_disponible"]
    assert out["items"][1]["accession"] == ACC_PROD and out["items"][1]["documents"] == []
    assert ACC_PROD not in " ".join(svc._cache)


def test_con_varios_cierres_en_la_ventana_gana_el_mas_reciente_aunque_aparezca_despues():
    # Nota de octubre que cita el trimestre anterior antes que el cerrado: antes devolvia Jun/2026.
    html = "<p>compared with the quarter ended June 30, 2026, the quarter ended September 30, 2026 grew</p>"
    assert svc.declared_period_label(html, date(2026, 10, 21)) == "Sep/2026"
    reverse = "<p>the quarter ended September 30, 2026 versus the quarter ended June 30, 2026</p>"
    assert svc.declared_period_label(reverse, date(2026, 10, 21)) == "Sep/2026"
    # un cierre posterior a la presentacion (futuro) no cuenta aunque sea el mas reciente
    future = "<p>quarter ended June 30, 2026 and outlook for the quarter ending December 31, 2026</p>"
    assert svc.declared_period_label(future, date(2026, 8, 5)) == "Jun/2026"


def test_nota_que_cita_el_trimestre_anterior_etiqueta_el_periodo_correcto_de_extremo_a_extremo():
    press = "<html><body><h1>Tesla Announces Third Quarter 2026 Financial Results</h1><p>quarter ended June 30, 2026 and quarter ended September 30, 2026</p></body></html>"
    sec = FakeSEC(_subs(ROWS[:1]), _docs(ACC_Q3, _index("EX-99.1", prefix="q3"), q3ex991=press))
    item = _run(sec)["items"][0]
    assert item["period_label"] == "Sep/2026" and item["status"] == "ok"


def test_presupuesto_total_acotado_por_debajo_del_corte_del_cliente():
    assert 0 < svc.TOTAL_BUDGET_S < 15
    assert svc.HISTORY_MAX_RESULTS == 8


def _client(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes import company_events as route
    from app.core.database import get_db

    app = FastAPI()
    app.include_router(route.router, prefix="/api/companies")
    app.dependency_overrides[get_db] = lambda: None
    monkeypatch.setattr(route, "resolve_company", lambda db, t: None)
    return TestClient(app)


@pytest.mark.parametrize("limit", [0, 9, -1, "x"])
def test_limit_fuera_de_1_a_8_es_422(monkeypatch, limit):
    assert _client(monkeypatch).get(f"/api/companies/TSLA/results-materials?limit={limit}").status_code == 422


@pytest.mark.parametrize("limit", [1, 8])
def test_limit_en_los_extremos_pasa_la_validacion(monkeypatch, limit):
    # empresa desconocida: 404 prueba que la validacion dejo pasar la peticion
    assert _client(monkeypatch).get(f"/api/companies/TSLA/results-materials?limit={limit}").status_code == 404


@pytest.mark.parametrize("subs", [
    {"_fallback": True},
    {"_fallback": True, "filings": {"recent": {"form": [], "items": [], "filingDate": [], "accessionNumber": []}}},
    {"_fallback": True, "filings": {"recent": {"form": ["10-K"], "items": [""], "filingDate": ["2026-02-01"], "accessionNumber": ["k-1"]}}},
])
def test_submissions_de_respaldo_son_no_disponible_y_nunca_sin_resultados(subs):
    """Un respaldo (_fallback) sin filings 8-K no es "esta empresa no tiene resultados": es un fallo."""
    svc.reset_cache()
    assert _run(FakeSEC(subs, {})) == {"status": "no_disponible", "items": []}
    assert svc._cache == {}
    # contraste: el mismo cuerpo sin _fallback y sin 8-K 2.02 si es "ok" y vacio (ausencia real)
    real = {k: v for k, v in subs.items() if k != "_fallback"}
    if real:
        assert _run(FakeSEC(real, {})) == {"status": "ok", "items": []}


def test_valor_del_marcador_de_respaldo_se_interpreta_por_veracidad_no_por_presencia_ni_tipo():
    """_fallback falsy = lectura completa (ok); cualquier valor verdadero (True, texto, 1) = respaldo parcial."""
    svc.reset_cache()
    for marker in (True, "efts", 1, ["x"]):
        out = _run(FakeSEC({**_subs(ROWS), "_fallback": marker}, {}))
        assert out == {"status": "no_disponible", "items": []}, marker
    for marker in (False, None, 0, ""):
        svc.reset_cache()
        out = _run(FakeSEC({**_subs(ROWS), "_fallback": marker}, {}))
        assert out["status"] == "ok" and out["items"], marker
