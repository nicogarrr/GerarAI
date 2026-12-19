"""«Nuestro acierto»: valores razonables de GerarAI contra el precio real.

Servicio con versiones y precios sintéticos (sin lookahead: un precio
posterior al horizonte no cambia nada), idempotencia del job, estado
pendiente con la fecha del primer vencimiento y aislamiento entre tenants
del endpoint.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, MarketPrice, Tenant, ThesisVersion
from app.models.thesis_realized_return import ThesisRealizedReturn
from app.services import thesis_track_record_service as svc
from app.services.thesis_track_record_service import PriceRow, score_version
from tests.auth_helpers import auth_settings, signed_request
from tests.test_cross_tenant_probes import _no_network

SECRET = "thesis-track-record-secret-with-32-chars!!"
ISSUE = date(2026, 1, 5)  # lunes


def _series(start: date, days: int, fn) -> list[PriceRow]:
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        if d.weekday() < 5:
            out.append(PriceRow(day=d, close=fn(i)))
    return out


# ------------------------------------------------------------------ función pura


def test_horizonte_vencido_error_direccion_y_toque():
    # 100 al emitir, sube linealmente a ~130 a los 6 meses; valor razonable 120.
    prices = _series(ISSUE, 400, lambda i: 100 + i * 30 / 181)
    out = score_version(issue=ISSUE, fair_value=120.0, stored_price=100.0, prices=prices,
                        today=date(2026, 7, 10))
    assert out["entry_status"] == "ok" and out["entry_price"] == 100.0
    h6, h12, _h3 = out["horizons"]
    assert h6["status"] == "matured" and h6["target_date"] == "2026-07-05"
    assert h6["price_date"] == "2026-07-06"  # domingo -> primer cierre del lunes
    assert h6["direction_hit"] is True
    assert h6["touched"] is True
    assert h6["signed_error"] < 0  # nos quedamos cortos: 120 frente a ~30% de subida
    assert h6["abs_error"] == pytest.approx(-h6["signed_error"])
    assert h12["status"] == "pending"


def test_sin_lookahead_un_precio_posterior_no_cambia_el_resultado():
    base = _series(ISSUE, 200, lambda i: 100 - i * 0.05)
    today = date(2026, 12, 31)
    a = score_version(issue=ISSUE, fair_value=150.0, stored_price=None, prices=base, today=today)
    # Después del cierre del horizonte de 6 meses el precio se dispara por
    # encima del valor razonable: el 6M ni lo ve (ni el toque ni el error).
    after = [PriceRow(day=date(2026, 7, 7) + timedelta(days=i), close=1000.0, high=1000.0) for i in range(60)]
    b = score_version(issue=ISSUE, fair_value=150.0, stored_price=None, prices=base + after, today=today)
    assert a["horizons"][0]["status"] == "matured"
    assert a["horizons"][0] == b["horizons"][0]
    assert b["horizons"][0]["touched"] is False
    assert b["horizons"][0]["direction_hit"] is False


def test_horizonte_no_vencido_queda_pendiente_aunque_haya_precios_futuros():
    prices = _series(ISSUE, 400, lambda i: 100 + i)
    out = score_version(issue=ISSUE, fair_value=120.0, stored_price=None, prices=prices,
                        today=date(2026, 7, 4))
    assert [h["status"] for h in out["horizons"]] == ["pending", "pending", "matured"]  # el 3M ya vencio
    assert "price" not in out["horizons"][0]


def test_unidades_que_no_casan_no_se_puntuan():
    prices = _series(ISSUE, 400, lambda i: 100.0)
    out = score_version(issue=ISSUE, fair_value=120.0, stored_price=1.0, prices=prices,
                        today=date(2027, 3, 1))
    assert out["entry_status"] == "unit_mismatch"
    assert {h["status"] for h in out["horizons"]} == {"unit_mismatch"}


def test_sin_cierre_al_emitir_no_usa_uno_posterior():
    prices = _series(ISSUE + timedelta(days=20), 400, lambda i: 100.0)
    out = score_version(issue=ISSUE, fair_value=120.0, stored_price=None, prices=prices,
                        today=date(2027, 3, 1))
    assert out["entry_status"] == "no_entry_price"


def test_split_con_serie_ajustada_escala_el_valor_razonable():
    # Split 2:1 a mitad de ventana: close cae a la mitad, adj_close continuo.
    rows = []
    for p in _series(ISSUE, 200, lambda i: 100.0):
        post = p.day >= date(2026, 4, 1)
        rows.append(PriceRow(day=p.day, close=55.0 if post else 100.0, adj_close=55.0 if post else 50.0))
    out = score_version(issue=ISSUE, fair_value=105.0, stored_price=100.0, prices=rows, today=date(2026, 8, 1))
    h6 = out["horizons"][0]
    assert h6["price_basis"] == "adj_close"
    assert h6["realized_return"] == pytest.approx(0.10)
    assert h6["direction_hit"] is True and h6["touched"] is True


def test_mejor_horizonte_exige_muestras_y_prefiere_acierto():
    s = {"6M": {"samples": 5, "direction_samples": 5, "hit_rate": 0.6, "median_abs_error": 0.2},
         "12M": {"samples": 4, "direction_samples": 4, "hit_rate": 0.75, "median_abs_error": 0.3}}
    assert svc.best_horizon(s) == ("12M", "hit_rate")
    s["12M"]["direction_samples"] = 2
    assert svc.best_horizon(s) == ("6M", "hit_rate")
    s["6M"]["direction_samples"] = 1
    assert svc.best_horizon(s) == (None, "insufficient_samples")


# ------------------------------------------------------------------ job con BD


def _company(db, ticker: str) -> Company:
    company = Company(ticker=ticker, name=f"Empresa {ticker}", exchange="NASDAQ", currency="USD",
                      sector="Test", industry="Test", company_type="standard", valuation_model="standard_dcf")
    db.add(company)
    db.flush()
    return company


def _version(company_id: int, tenant_id: int, issued: date, base: str, n: int = 1, status: str = "draft",
             price: str = "100") -> ThesisVersion:
    return ThesisVersion(
        company_id=company_id, tenant_id=tenant_id, version=n, status=status, thesis_markdown="t",
        executive_summary="s", base_value=Decimal(base), current_price=Decimal(price),
        created_at=datetime(issued.year, issued.month, issued.day, 15, tzinfo=UTC),
    )


def _prices(db, company_id: int, start: date, days: int, fn) -> None:
    for row in _series(start, days, fn):
        db.add(MarketPrice(company_id=company_id, date=row.day, close=Decimal(str(round(row.close, 4))),
                           source="test"))


def _tenant(db, label: str) -> int:
    tenant = Tenant(external_id=f"{label}-{uuid4().hex[:8]}", name=label, status="active")
    db.add(tenant)
    db.flush()
    return tenant.id


def test_job_rellena_es_idempotente_y_un_precio_posterior_no_reescribe():
    init_db()
    ticker = f"TR{uuid4().hex[:4].upper()}"
    with SessionLocal() as db:
        tenant_id = _tenant(db, "tr-job")
        company = _company(db, ticker)
        _prices(db, company.id, ISSUE, 220, lambda i: 100 + i * 0.1)
        db.add_all([
            _version(company.id, tenant_id, ISSUE, "130", 1),
            _version(company.id, tenant_id, ISSUE, "131", 2),  # mismo día: una sola muestra
            _version(company.id, tenant_id, ISSUE, "90", 3, status="insufficient_data"),
        ])
        db.commit()
        company_id = company.id

    def run(today: date) -> dict:
        with SessionLocal() as db:
            db.info["tenant_id"] = tenant_id
            return svc.refresh_track_record(db, today=today)

    first = run(date(2026, 7, 20))
    assert (first["versions"], first["created"]) == (2, 2)
    assert run(date(2026, 7, 21))["unchanged"] == 2
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        rows = db.scalars(select(ThesisRealizedReturn).where(ThesisRealizedReturn.company_id == company_id)).all()
        assert {r.judgement_status for r in rows} == {"partial"}
        assert {r.outcome for r in rows} == {"hit"}
        before = [r.horizons[0] for r in rows]
        # Llega un cierre posterior al horizonte de 6 meses: nada cambia.
        row = db.scalar(select(MarketPrice).where(MarketPrice.company_id == company_id,
                                                  MarketPrice.date == date(2026, 7, 22)))
        assert row is not None
        row.close = Decimal("1")
        db.commit()
    assert run(date(2026, 7, 23))["unchanged"] == 2
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        rows = db.scalars(select(ThesisRealizedReturn).where(ThesisRealizedReturn.company_id == company_id)).all()
        assert [r.horizons[0] for r in rows] == before
        assert {r.revision for r in rows} == {1}
        company = db.get(Company, company_id)
        assert company is not None
        payload = svc.company_track_record(db, company)
    assert payload["status"] == "ready"
    assert payload["horizons"]["6M"]["samples"] == 1  # dos versiones el mismo día = una muestra
    assert payload["horizons"]["6M"]["hit_rate"] == 1.0
    assert payload["first_maturity_date"] == "2026-04-05"  # primer vencimiento: el 3M


def test_un_fallo_en_una_empresa_no_tira_el_lote_y_se_informa(monkeypatch):
    """Antes: un solo commit final; una excepcion dejaba sin fila a TODAS las published."""
    init_db()
    with SessionLocal() as db:
        tenant_id = _tenant(db, "tr-aislado")
        good = _company(db, f"TG{uuid4().hex[:4].upper()}")
        bad = _company(db, f"TB{uuid4().hex[:4].upper()}")
        _prices(db, good.id, ISSUE, 220, lambda i: 100 + i * 0.1)
        _prices(db, bad.id, ISSUE, 220, lambda i: 100 + i * 0.1)
        db.add_all([_version(good.id, tenant_id, ISSUE, "130", 1), _version(bad.id, tenant_id, ISSUE, "130", 1)])
        db.commit()
        good_id, bad_id = good.id, bad.id

    real = svc._load_prices

    def flaky(db, company_id, start, end):
        if company_id == bad_id:
            raise RuntimeError("precio roto")
        return real(db, company_id, start, end)

    monkeypatch.setattr(svc, "_load_prices", flaky)
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        out = svc.refresh_track_record(db, today=date(2026, 7, 20))
    assert out["status"] == "partial"
    assert out["created"] == 1 and out["errors_count"] == 1
    assert out["errors"][0]["company_id"] == bad_id and "precio roto" in out["errors"][0]["error"]
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        rows = db.scalars(select(ThesisRealizedReturn).where(ThesisRealizedReturn.tenant_id == tenant_id)).all()
        assert [r.company_id for r in rows] == [good_id]

    # Arreglado el fallo, el siguiente run crea la fila que faltaba y no toca la ya hecha.
    monkeypatch.setattr(svc, "_load_prices", real)
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        again = svc.refresh_track_record(db, today=date(2026, 7, 20))
    assert again["status"] == "ok" and again["created"] == 1 and again["unchanged"] == 1
    assert again["errors_count"] == 0


def test_savepoint_por_empresa_no_deja_estado_a_medias_con_dos_versiones(monkeypatch):
    """Mutante a (sin begin_nested): la v1 de la empresa rota se persistia y la v2 no.

    La empresa rota va PRIMERA (menor company_id): su v1 queda pendiente en la sesion cuando la
    empresa sana hace commit; sin savepoint ese commit la escribiria.
    """
    init_db()
    with SessionLocal() as db:
        tenant_id = _tenant(db, "tr-savepoint")
        bad = _company(db, f"SB{uuid4().hex[:4].upper()}")
        good = _company(db, f"SG{uuid4().hex[:4].upper()}")
        for c in (bad, good):
            _prices(db, c.id, ISSUE, 220, lambda i: 100 + i * 0.1)
        db.add_all([
            _version(bad.id, tenant_id, ISSUE, "130", 1),
            _version(bad.id, tenant_id, ISSUE + timedelta(days=7), "777", 2),  # esta lanza
            _version(good.id, tenant_id, ISSUE, "130", 1),
        ])
        db.commit()
        bad_id, good_id = bad.id, good.id
    assert bad_id < good_id

    real = svc.score_version

    def flaky(**kwargs):
        if kwargs["fair_value"] == 777.0:
            raise RuntimeError("version rota")
        return real(**kwargs)

    monkeypatch.setattr(svc, "score_version", flaky)
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        out = svc.refresh_track_record(db, today=date(2026, 7, 20))
    assert out["status"] == "partial" and out["errors_count"] == 1 and out["created"] == 1
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        rows = db.scalars(select(ThesisRealizedReturn).where(ThesisRealizedReturn.tenant_id == tenant_id)).all()
        # Ni la v1 de la empresa rota: todo o nada por empresa.
        assert [r.company_id for r in rows] == [good_id]


def test_errores_por_empresa_no_filtran_credenciales(monkeypatch):
    init_db()
    with SessionLocal() as db:
        tenant_id = _tenant(db, "tr-redact")
        company = _company(db, f"TS{uuid4().hex[:4].upper()}")
        _prices(db, company.id, ISSUE, 220, lambda i: 100 + i * 0.1)
        db.add(_version(company.id, tenant_id, ISSUE, "130", 1))
        db.commit()

    def boom(db, company_id, start, end):
        raise RuntimeError("GET https://api.example.com/v1?apikey=SUPERSECRET123&x=1 fallo")

    monkeypatch.setattr(svc, "_load_prices", boom)
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        out = svc.refresh_track_record(db, today=date(2026, 7, 20))
    assert out["errors_count"] == 1
    assert "SUPERSECRET123" not in out["errors"][0]["error"]
    assert "REDACTED" in out["errors"][0]["error"]
    assert out["errors"][0]["error"].startswith("RuntimeError: ")


# ------------------------------------------------------------------ API


@pytest.fixture()
def env(monkeypatch):
    _no_network(monkeypatch)
    init_db()
    monkeypatch.setattr(auth_module, "get_settings",
                        lambda: auth_settings(strict=True, secret=SECRET, app_env="test"))
    from app.workers import dramatiq_app

    monkeypatch.setattr(dramatiq_app.broker, "enqueue", lambda message, delay=None: message)
    suffix = uuid4().hex[:8]
    client = TestClient(main.app)

    def call(tenant: str, path: str):
        return signed_request(client, SECRET, f"{tenant}-{suffix}", f"user-{tenant}-{suffix}", "GET", path)

    def tenant_id(tenant: str) -> int:
        assert call(tenant, "/api/thesis-track-record").status_code == 200
        with SessionLocal() as db:
            found = db.scalar(select(Tenant.id).where(Tenant.external_id == f"{tenant}-{suffix}"))
            assert found is not None
            return found

    return {"call": call, "tenant_id": tenant_id, "ticker": f"ZR{suffix[:4].upper()}"}


def test_api_aislada_por_tenant_y_estado_pendiente(env):
    call, ticker = env["call"], env["ticker"]
    a, b = env["tenant_id"]("a"), env["tenant_id"]("b")
    with SessionLocal() as db:
        company = _company(db, ticker)
        _prices(db, company.id, ISSUE, 220, lambda i: 100 + i * 0.1)
        db.add(_version(company.id, a, ISSUE, "130"))
        # B solo tiene una tesis reciente: pendiente, con su fecha de vencimiento.
        db.add(_version(company.id, b, date(2026, 6, 1), "80"))
        db.commit()
    with SessionLocal() as db:
        db.info["tenant_id"] = a
        svc.refresh_track_record(db, today=date(2026, 7, 20))
    with SessionLocal() as db:
        db.info["tenant_id"] = b
        svc.refresh_track_record(db, today=date(2026, 7, 20))

    ra = call("a", f"/api/companies/{ticker}/track-record")
    rb = call("b", f"/api/companies/{ticker}/track-record")
    assert ra.status_code == 200 and rb.status_code == 200
    ja, jb = ra.json(), rb.json()
    assert ja["status"] == "ready" and ja["horizons"]["6M"]["samples"] == 1
    assert ja["first_maturity_date"] == "2026-04-05"
    assert jb["status"] == "pending" and jb["horizons"]["6M"]["samples"] == 0
    assert jb["first_maturity_date"] == "2026-09-01"
    assert jb["versions_tracked"] == 1

    agg_a = call("a", "/api/thesis-track-record").json()
    agg_b = call("b", "/api/thesis-track-record").json()
    assert [t["ticker"] for t in agg_a["tickers"]] == [ticker]
    # La empresa totalmente pendiente tambien se lista (samples=0): la UI
    # deriva de tickers la «muestra pendiente» y excluirla hacia que el
    # conteo de pendientes no cuadrara con el detalle.
    assert [t["ticker"] for t in agg_b["tickers"]] == [ticker]
    assert agg_b["tickers"][0]["horizons"]["6M"]["samples"] == 0
    assert agg_b["tickers"][0]["horizons"]["12M"]["samples"] == 0
    assert agg_b["status"] == "pending"


def test_api_sin_tesis_no_data(env):
    call, ticker = env["call"], env["ticker"]
    env["tenant_id"]("c")
    with SessionLocal() as db:
        _company(db, ticker)
        db.commit()
    body = call("c", f"/api/companies/{ticker}/track-record").json()
    assert body["status"] == "no_data" and body["first_maturity_date"] is None


# ------------------------------------------------------------------ 3M y calibracion


def test_3m_vence_antes_y_no_se_mezcla_con_6m_ni_12m():
    prices = _series(ISSUE, 400, lambda i: 100 + i * 30 / 181)
    out = score_version(issue=ISSUE, fair_value=120.0, stored_price=100.0, prices=prices,
                        today=date(2026, 4, 10))
    by = {h["horizon"]: h for h in out["horizons"]}
    assert by["3M"]["status"] == "matured" and by["3M"]["target_date"] == "2026-04-05"
    assert by["6M"]["status"] == "pending" and by["12M"]["status"] == "pending"
    # Sin lookahead: el 3M no ve cierres posteriores a su vencimiento.
    assert by["3M"]["price_date"] <= "2026-04-13"
    assert svc.HORIZON_LABELS == ("3M", "6M", "12M")


def test_veredicto_usa_el_horizonte_vencido_mas_largo_no_el_ultimo_de_la_lista():
    horizons = [
        {"horizon": "6M", "months": 6, "status": "matured", "direction_hit": False},
        {"horizon": "12M", "months": 12, "status": "pending"},
        {"horizon": "3M", "months": 3, "status": "matured", "direction_hit": True},
    ]
    status, horizon, outcome, counts, _ = svc._judgement(horizons)
    assert (status, horizon, outcome, counts) == ("partial", "6M", "miss", True)


def test_resumen_trae_los_tres_horizontes_en_orden_de_meses():
    assert list(svc._payload({l: svc._summary([]) for l in svc.HORIZON_LABELS}, None, False)["horizons"]) == [
        "3M", "6M", "12M"]


def _sample(expected, realized, hit=True):
    return {"expected_return": expected, "realized_return": realized, "direction_hit": hit}


def test_calibracion_por_cubos_de_potencial_declarado():
    samples = [_sample(-0.2, -0.1), _sample(0.05, 0.02), _sample(0.15, 0.30), _sample(0.20, -0.05, False),
               _sample(0.25, 0.10), _sample(0.40, 0.50), {"expected_return": None, "realized_return": 0.1}]
    cubos = {c["bucket"]: c for c in svc.calibration_buckets(samples)}
    assert cubos["bajista"]["samples"] == 1 and cubos["bajista"]["few_samples"] is True
    assert cubos["0-10%"]["samples"] == 1
    mid = cubos["10-30%"]
    assert mid["samples"] == 3 and mid["few_samples"] is False
    assert mid["median_realized_return"] == 0.10 and mid["median_expected_return"] == 0.20
    assert mid["hit_rate"] == pytest.approx(0.6667, abs=1e-4)
    assert cubos[">30%"]["samples"] == 1
    assert cubos["unscored"]["samples"] == 1  # contada, no descartada en silencio


def test_calibracion_sin_muestras_no_inventa_cifras():
    cubos = svc.calibration_buckets([])
    assert all(c["samples"] == 0 for c in cubos)
    assert all(c.get("median_realized_return") is None for c in cubos if c["bucket"] != "unscored")


def test_limites_de_cubo_van_al_cubo_superior():
    cubos = {c["bucket"]: c["samples"] for c in svc.calibration_buckets(
        [_sample(0.0, 0.0), _sample(0.10, 0.1), _sample(0.30, 0.3)])}
    assert cubos["0-10%"] == 1 and cubos["10-30%"] == 1 and cubos[">30%"] == 1 and cubos["bajista"] == 0


# ------------------------------------------------------------------ ramas de funciones puras


def test_valor_razonable_prefiere_base_luego_esperado_y_si_no_ausente():
    from types import SimpleNamespace as NS

    assert svc.fair_value_of(NS(base_value=10, expected_value=20)) == (10.0, "base_value")
    assert svc.fair_value_of(NS(base_value=None, expected_value=20)) == (20.0, "expected_value")
    assert svc.fair_value_of(NS(base_value=None, expected_value=None)) == (None, "absent")


def test_dia_de_emision_con_y_sin_zona_horaria():
    from types import SimpleNamespace as NS

    naive = datetime(2026, 1, 5, 23, 30)
    aware = datetime(2026, 1, 5, 23, 30, tzinfo=UTC)
    assert svc.issue_day(NS(created_at=naive)) == date(2026, 1, 5)
    assert svc.issue_day(NS(created_at=aware)) == date(2026, 1, 5)
    assert svc.issue_day(NS(created_at=date(2026, 1, 6))) == date(2026, 1, 6)


def test_sin_valor_razonable_o_sin_precio_de_entrada_no_se_puntua():
    prices = _series(ISSUE, 400, lambda i: 100.0)
    nofv = score_version(issue=ISSUE, fair_value=None, stored_price=None, prices=prices, today=date(2026, 7, 10))
    assert nofv["entry_status"] == "no_fair_value"
    assert {h["status"] for h in nofv["horizons"]} == {"no_fair_value"}
    late = score_version(issue=ISSUE, fair_value=120.0, stored_price=None, prices=[], today=date(2026, 7, 10))
    assert late["entry_status"] == "no_entry_price"
    early = score_version(issue=ISSUE, fair_value=120.0, stored_price=None, prices=[], today=ISSUE)
    assert early["entry_status"] == "pending"


def test_horizonte_vencido_sin_cierre_es_pendiente_en_la_ventana_y_no_price_despues():
    only_entry = [PriceRow(day=ISSUE, close=100.0)]
    inside = score_version(issue=ISSUE, fair_value=120.0, stored_price=None, prices=only_entry,
                           today=date(2026, 4, 7))
    assert {h["horizon"]: h["status"] for h in inside["horizons"]}["3M"] == "pending"
    after = score_version(issue=ISSUE, fair_value=120.0, stored_price=None, prices=only_entry,
                          today=date(2026, 4, 30))
    assert {h["horizon"]: h["status"] for h in after["horizons"]}["3M"] == "no_price"


def test_valor_razonable_igual_al_precio_no_cuenta_direccion():
    prices = _series(ISSUE, 400, lambda i: 100.0)
    out = score_version(issue=ISSUE, fair_value=100.0, stored_price=None, prices=prices, today=date(2026, 4, 10))
    h3 = next(h for h in out["horizons"] if h["horizon"] == "3M")
    assert h3["status"] == "matured" and h3["direction_hit"] is None


def test_veredicto_sin_vencidos_y_con_direccion_nula():
    assert svc._judgement([{"status": "pending"}])[:3] == ("pending", "6M", "too_early")
    assert svc._judgement([{"status": "no_price"}, {"status": "unit_mismatch"}]) == (
        "excluded", "6M", "inconclusive", False, "no_price,unit_mismatch")
    done = svc._judgement([{"horizon": "3M", "months": 3, "status": "matured", "direction_hit": None}])
    assert done[:4] == ("complete", "3M", "inconclusive", False)
    hit = svc._judgement([{"horizon": "3M", "months": 3, "status": "matured", "direction_hit": True}])
    assert hit[2] == "hit"


def test_summary_exposes_exact_denominator_of_direction_hit_rate_through_response_model():
    from app.api.routes.thesis_track_record import TrackRecordHorizonOut

    summary = svc._summary([{"direction_hit": value} for value in [True, False, True, None, "false"]])
    response = TrackRecordHorizonOut.model_validate(summary).model_dump()
    assert response["samples"] == 5
    assert response["hits"] == 2
    assert response["hit_rate"] == 0.6667
    assert response["direction_samples"] == 3
    empty = TrackRecordHorizonOut.model_validate(svc._summary([{"direction_hit": None}])).model_dump()
    assert empty["direction_samples"] == 0
    assert empty["hit_rate"] is None

def test_mejor_horizonte_no_cuenta_maduras_sin_direccion_evaluable():
    unscored = [{"direction_hit": True}, {"direction_hit": None}, {}]
    scored = [{"direction_hit": True}, {"direction_hit": False}, {"direction_hit": True}]
    s = svc._summary(unscored)
    assert (s["samples"], s["direction_samples"], s["hit_rate"]) == (3, 1, 1.0)
    assert svc.best_horizon({"6M": s}) == (None, "insufficient_samples")
    assert svc.best_horizon({"6M": s, "12M": svc._summary(scored)}) == ("12M", "hit_rate")
