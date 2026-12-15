"""Track record ProPicks ("Selecciones anteriores") desde propick_snapshots."""

from datetime import UTC, date, datetime
from decimal import Decimal

from app.models import FXRate, MarketPrice
from app.models.benchmark_price import BenchmarkPrice
from app.models.propick_snapshot import PropickSnapshot
from app.services.propicks_track_record_service import (
    build_track_record,
    build_track_record_cached,
    clear_track_record_cache,
    ingest_spy_prices,
)
from tests.test_propicks_funnel import _company, _db

TODAY = date(2026, 10, 19)


def _snapshot(db, month: str, as_of: datetime, picks: list[dict]) -> PropickSnapshot:
    row = PropickSnapshot(
        month=month,
        as_of=as_of,
        funnel_version="test-v1",
        universe_size=10,
        passed_count=len(picks),
        payload={"params": {}, "picks": picks},
    )
    db.add(row)
    db.flush()
    return row


def _price(db, company, day: date, close: str) -> None:
    db.add(
        MarketPrice(
            company_id=company.id,
            date=day,
            open=Decimal(close),
            high=Decimal(close),
            low=Decimal(close),
            close=Decimal(close),
            adj_close=Decimal(close),
            volume=100,
            source="yfinance",
        )
    )


def _fx(db, base: str, quote: str, day: date, rate: str) -> None:
    # Convencion fx_rates: importe en quote x rate = importe en base.
    # Filas BCE: base EUR (EUR por 1 unidad de quote).
    db.add(FXRate(base_currency=base, quote_currency=quote, rate=Decimal(rate), rate_date=day, source="ECB"))


def _spy(db, day: date, close: str) -> None:
    db.add(
        BenchmarkPrice(
            symbol="SPY", date=day, close=Decimal(close), adj_close=Decimal(close), source="yfinance"
        )
    )


def _seed_two_months(db):
    win = _company("WIN")
    out = _company("OUT")
    db.add_all([win, out])
    db.flush()
    # Precio de entrada congelado en el snapshot de septiembre (fecha 2026-09-30).
    _snapshot(
        db,
        "2026-09",
        datetime(2026, 10, 1, tzinfo=UTC),
        [
            {"ticker": "WIN", "name": "WIN Co", "currency": "USD", "score": 80, "price": 100.0, "price_date": "2026-09-30"},
            {"ticker": "OUT", "name": "OUT Co", "currency": "USD", "score": 70, "price": 50.0, "price_date": "2026-09-30"},
        ],
    )
    # En octubre OUT sale del snapshot; WIN se mantiene.
    _snapshot(
        db,
        "2026-10",
        datetime(2026, 10, 19, tzinfo=UTC),
        [
            {"ticker": "WIN", "name": "WIN Co", "currency": "USD", "score": 82, "price": 110.0, "price_date": "2026-10-16"},
        ],
    )
    _price(db, win, date(2026, 10, 16), "120")
    _price(db, out, date(2026, 10, 16), "60")
    _price(db, out, date(2026, 10, 18), "55")
    for d, c in [(date(2026, 9, 30), "500"), (date(2026, 10, 16), "510"), (date(2026, 10, 18), "520")]:
        _spy(db, d, c)
    db.commit()
    return win, out


def test_empty_when_no_snapshots():
    with _db() as db:
        out = build_track_record(db, today=TODAY)
        assert out["snapshots_count"] == 0
        assert out["picks"] == []
        assert out["spy"]["available"] is False
        assert "sin snapshots" in out["history_label"]


def test_active_pick_tracks_entry_current_and_spy():
    with _db() as db:
        _seed_two_months(db)
        out = build_track_record(db, today=TODAY)
        assert out["snapshots_count"] == 2
        assert out["history_label"] == "2 meses de historial"
        win = next(p for p in out["picks"] if p["ticker"] == "WIN" and p["entry_month"] == "2026-09")
        assert win["status"] == "activo"
        assert win["entry_price"] == 100.0 and win["entry_price_date"] == "2026-09-30"
        assert win["current_price"] == 120.0 and win["current_price_date"] == "2026-10-16"
        assert win["current_stale"] is False
        assert abs(win["pct_since_entry"] - 0.20) < 1e-9
        # SPY 500 -> 510 en la misma ventana (+2%).
        assert abs(win["spy_pct_since_entry"] - 0.02) < 1e-9
        # Horizonte 90 dias aun no cumplido: columna vacia honesta.
        assert win["pct_90d"] is None and win["horizon_date"] == "2026-12-29"
        # El pick del segundo snapshot aun no tiene retorno medible propio.
        win_oct = next(p for p in out["picks"] if p["ticker"] == "WIN" and p["entry_month"] == "2026-10")
        assert win_oct["entry_price"] == 110.0
        assert abs(win_oct["pct_since_entry"] - (120 / 110 - 1)) < 1e-9


def test_exit_when_pick_drops_out_of_next_snapshot():
    with _db() as db:
        _seed_two_months(db)
        out = build_track_record(db, today=TODAY)
        out_row = next(p for p in out["picks"] if p["ticker"] == "OUT")
        assert out_row["status"] == "salio"
        assert out_row["exit_month"] == "2026-10"
        # Precio de salida = ultimo cierre a fecha del as_of del snapshot de salida.
        assert out_row["exit_price"] == 55.0 and out_row["exit_price_date"] == "2026-10-18"
        assert abs(out_row["exit_pct"] - 0.10) < 1e-9
        assert abs(out_row["spy_pct_exit"] - 0.04) < 1e-9
        # Un pick salido no compara contra el precio de hoy.
        assert out_row["pct_since_entry"] is None and out_row["current_price"] is None


def test_stale_price_is_reported_as_no_current_data():
    with _db() as db:
        win, _out = _seed_two_months(db)
        # El ultimo cierre de WIN envejece mas alla del umbral de 7 dias.
        for row in db.query(MarketPrice).filter_by(company_id=win.id).all():
            row.date = date(2026, 10, 1)
        db.commit()
        out = build_track_record(db, today=TODAY)
        win_row = next(p for p in out["picks"] if p["ticker"] == "WIN" and p["entry_month"] == "2026-09")
        assert win_row["current_stale"] is True
        assert win_row["current_price"] is None
        assert win_row["current_price_date"] == "2026-10-01"
        assert win_row["pct_since_entry"] is None


def test_horizon_90d_uses_price_at_fixed_date():
    with _db() as db:
        old = _company("OLD")
        db.add(old)
        db.flush()
        _snapshot(
            db,
            "2026-06",
            datetime(2026, 6, 30, tzinfo=UTC),
            [{"ticker": "OLD", "name": "OLD Co", "currency": "USD", "score": 75, "price": 80.0, "price_date": "2026-06-29"}],
        )
        _price(db, old, date(2026, 9, 26), "88")  # cierre en la ventana del dia 90 (2026-09-27)
        _price(db, old, date(2026, 10, 16), "96")
        _spy(db, date(2026, 6, 29), "500")
        _spy(db, date(2026, 9, 26), "550")
        db.commit()
        out = build_track_record(db, today=TODAY)
        (row,) = out["picks"]
        assert row["horizon_date"] == "2026-09-27"
        assert abs(row["pct_90d"] - 0.10) < 1e-9
        assert abs(row["spy_pct_90d"] - 0.10) < 1e-9


def test_ingest_spy_prices_upserts_bars():
    from app.services.propicks_price_service import PriceBar

    bars = [
        PriceBar(day=date(2026, 10, 16), close=Decimal("510"), adj_close=Decimal("509"), volume=1),
        PriceBar(day=date(2026, 10, 17), close=Decimal("512"), adj_close=Decimal("511"), volume=1),
    ]
    with _db() as db:
        result = ingest_spy_prices(db, fetcher=lambda symbols, period="1y": {"SPY": bars})
        assert result["status"] == "ok" and result["bars_written"] == 2
        assert result["latest_date"] == "2026-10-17"
        # Reingesta idempotente: mismas fechas, filas actualizadas, no duplicadas.
        bars2 = [PriceBar(day=date(2026, 10, 17), close=Decimal("513"), adj_close=Decimal("513"), volume=1)]
        ingest_spy_prices(db, fetcher=lambda symbols, period="1y": {"SPY": bars2})
        stored = db.query(BenchmarkPrice).filter_by(symbol="SPY", date=date(2026, 10, 17)).all()
        assert len(stored) == 1 and float(stored[0].close) == 513.0


def test_split_between_entry_and_now_is_not_a_crash():
    """Split 4:1 tras la entrada: el cierre sin ajustar cae de 400 a 110.

    Entrada congelada 400 (2026-09-30); tras el split Yahoo reescribe el
    adj_close de esa fecha a 100. Hoy cierra 110 (adj 110). Rentabilidad real
    = 110/100 - 1 = +10 %; con cierres sin ajustar salia 110/400 - 1 = -72,5 %.
    """
    with _db() as db:
        split = _company("SPLT")
        db.add(split)
        db.flush()
        _snapshot(
            db,
            "2026-10",
            datetime(2026, 10, 1, tzinfo=UTC),
            [{"ticker": "SPLT", "name": "Split Co", "currency": "USD", "score": 75, "price": 400.0, "price_date": "2026-09-30"}],
        )
        for day, close, adj in [(date(2026, 9, 30), "400", "100"), (date(2026, 10, 16), "110", "110")]:
            db.add(
                MarketPrice(
                    company_id=split.id, date=day, open=Decimal(close), high=Decimal(close),
                    low=Decimal(close), close=Decimal(close), adj_close=Decimal(adj),
                    volume=100, source="yfinance",
                )
            )
        for d, c in [(date(2026, 9, 30), "500"), (date(2026, 10, 16), "510")]:
            _spy(db, d, c)
        db.commit()
        out = build_track_record(db, today=TODAY)
        pick = next(p for p in out["picks"] if p["ticker"] == "SPLT")
        assert pick["status"] == "activo"
        assert pick["current_price"] == 110.0
        assert abs(pick["pct_since_entry"] - 0.10) < 1e-9
        assert abs(pick["spy_pct_since_entry"] - 0.02) < 1e-9


def test_track_record_batches_market_price_reads():
    """Perf: build_track_record hacia hasta ~5 SELECTs a market_prices por pick
    (salida/actual/horizonte/entrada). Medido en el barrido 2026-10-31: 855 ms
    el endpoint. La precarga por lotes deja los SELECTs a market_prices en 1
    (constante, no crece con picks x meses)."""
    from sqlalchemy import event

    with _db() as db:
        _seed_two_months(db)
        engine = db.get_bind()
        statements: list[str] = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            if "market_prices" in statement:
                statements.append(statement)

        event.listen(engine, "before_cursor_execute", capture)
        try:
            result = build_track_record(db, today=TODAY)
        finally:
            event.remove(engine, "before_cursor_execute", capture)

        assert result["picks"], "fixture vacio"
        assert len(statements) <= 2, (
            f"N+1: {len(statements)} SELECTs a market_prices "
            f"(esperado <= 2 con precarga por lotes)"
        )


def test_currency_note_del_snapshot_se_reenvia_y_solo_cuando_existe():
    """Un pick congelado sin divisa declarada (currency None + currency_note) llega asi al track record: N/D con motivo."""
    with _db() as db:
        sin = _company("NOCCY")
        con = _company("WITHCCY")
        db.add_all([sin, con])
        db.flush()
        _snapshot(
            db,
            "2026-09",
            datetime(2026, 10, 1, tzinfo=UTC),
            [
                {"ticker": "NOCCY", "name": "NOCCY Co", "currency": None, "currency_note": "divisa no declarada",
                 "score": 80, "price": 100.0, "price_date": "2026-09-30"},
                {"ticker": "WITHCCY", "name": "W Co", "currency": "USD", "score": 70, "price": 50.0, "price_date": "2026-09-30"},
            ],
        )
        db.commit()
        out = build_track_record(db, today=TODAY)
        by = {p["ticker"]: p for p in out["picks"]}
        assert by["NOCCY"]["currency"] is None and by["NOCCY"]["currency_note"] == "divisa no declarada"
        assert by["WITHCCY"]["currency"] == "USD" and "currency_note" not in by["WITHCCY"]


def test_avisos_pit_siempre_presentes_y_declaran_no_medido():
    from app.services.propicks_track_record_service import AVISOS_PIT

    assert len(AVISOS_PIT) == 6
    assert AVISOS_PIT[0] == (
        "Solo hacia delante: cada selección se congela una vez al mes (el primer congelado del mes gana) "
        "y no se edita después."
    )
    assert "NO_MEDIDO (no PIT)" in AVISOS_PIT[1]
    assert "se fechan por cuándo los guardamos, no por su fecha de presentación" in AVISOS_PIT[1]
    assert "sin retraso de ejecución" in AVISOS_PIT[2] and "sin costes ni impuestos" in AVISOS_PIT[2]
    assert "al cierre del mes" not in AVISOS_PIT[0]
    # El historial incluye a todas las selecciones, no solo a las ganadoras:
    # el titulo honesto es "Selecciones anteriores".
    assert "no solo las ganadoras" in AVISOS_PIT[3]
    assert "con retorno negativo sigue en la tabla" in AVISOS_PIT[3]
    assert "se convierte a USD con el FX" in AVISOS_PIT[4] and "no se compara" in AVISOS_PIT[4]
    assert "menos de 12 cohortes" in AVISOS_PIT[5] and "no prueban comportamiento" in AVISOS_PIT[5]
    with _db() as db:
        vacio = build_track_record(db, today=TODAY)
    assert vacio["avisos_pit"] == AVISOS_PIT
    assert vacio["history_scope"] == "all_picks"


def test_avisos_pit_con_snapshots_y_copia_independiente():
    from app.services.propicks_track_record_service import AVISOS_PIT

    with _db() as db:
        _seed_two_months(db)
        out = build_track_record(db, today=TODAY)
    assert out["avisos_pit"] == AVISOS_PIT
    assert out["history_scope"] == "all_picks"
    out["avisos_pit"].append("x")
    assert len(AVISOS_PIT) == 6


def test_avisos_pit_en_ingles_mismo_numero_y_orden():
    from app.services.propicks_track_record_service import AVISOS_PIT, AVISOS_PIT_EN

    assert len(AVISOS_PIT_EN) == len(AVISOS_PIT)
    assert "first freeze of the month wins" in AVISOS_PIT_EN[0]
    assert "NOT MEASURED" in AVISOS_PIT_EN[1] and "filing date" in AVISOS_PIT_EN[1]
    assert "no costs or taxes" in AVISOS_PIT_EN[2]
    assert "not just the winners" in AVISOS_PIT_EN[3]
    assert "converted to USD" in AVISOS_PIT_EN[4] and "not compared" in AVISOS_PIT_EN[4]
    assert "fewer than 12 monthly cohorts" in AVISOS_PIT_EN[5]


def test_summary_90d_counts_losers_missing_and_costs():
    with _db() as db:
        win = _company("WIN")
        lose = _company("LOSE")
        gone = _company("GONE")
        db.add_all([win, lose, gone])
        db.flush()
        # Cohorte madura (entrada 2026-06-01, horizonte 2026-08-30): un
        # ganador, un perdedor en EUR y uno sin precio al horizonte.
        _snapshot(
            db,
            "2026-06",
            datetime(2026, 6, 1, tzinfo=UTC),
            [
                {"ticker": "WIN", "name": "WIN", "currency": "USD", "score": 90, "price": 100.0, "price_date": "2026-06-01"},
                {"ticker": "LOSE", "name": "LOSE", "currency": "EUR", "score": 80, "price": 100.0, "price_date": "2026-05-20"},
                {"ticker": "GONE", "name": "GONE", "currency": "USD", "score": 70, "price": 10.0, "price_date": "2026-06-01"},
            ],
        )
        _price(db, win, date(2026, 8, 30), "120")
        _price(db, lose, date(2026, 8, 18), "80")  # horizonte de LOSE: entrada 05-20 + 90d
        _spy(db, date(2026, 6, 1), "500")
        _spy(db, date(2026, 5, 20), "500")
        _spy(db, date(2026, 8, 18), "550")
        _spy(db, date(2026, 8, 30), "550")
        # EUR/USD sin cambio (1 EUR = 1 USD en entrada y salida): el retorno
        # en USD de LOSE es el mismo -20% local.
        _fx(db, "EUR", "USD", date(2026, 5, 20), "1.0")
        _fx(db, "EUR", "USD", date(2026, 8, 18), "1.0")
        db.commit()
        out = build_track_record(db, today=date(2026, 10, 19))
        s = out["summary_90d"]
        assert s["picks_total"] == 3 and s["picks_matured_90d"] == 3
        # LOSE entro con precio de 12 dias: fuera de la cifra 90d, contado.
        assert s["picks_measured_90d"] == 1 and s["picks_missing_outcome_90d"] == 1
        assert s["picks_stale_entry_90d"] == 1
        assert s["distinct_tickers_measured_90d"] == 1
        assert abs(s["median_pct_90d"] - 0.20) < 1e-9  # solo WIN sostiene la cifra
        assert s["share_negative_90d"] == 0.0 and s["share_beating_spy_90d"] == 1.0
        # Una cohorte medida no prueba comportamiento: muestra insuficiente.
        assert s["cohorts_matured_90d"] == 1 and s["cohorts_measured_90d"] == 1
        assert s["min_cohorts_for_claim"] == 12
        assert s["evidence_status"] == "insufficient_sample"
        # Neto estimado por debajo del bruto (costes declarados, no cero).
        assert s["median_pct_90d_net_est"] < s["median_pct_90d"]
        assert out["cost_model"]["version"] == "costs-v1-assumed"
        assert out["benchmark"]["fx_applied"] is True and out["benchmark"]["comparison_currency"] == "USD"
        assert s["currency"] == "USD" and s["picks_missing_fx_90d"] == 0
        assert out["selection_scope"] == "all_funnel_passers_not_top_n"
        cohort = out["cohorts"][0]
        assert cohort["funnel_version"] == "test-v1" and cohort["passed_count"] == 3
        assert cohort["non_usd_picks"] == 1 and cohort["entry_price_stale_gt_7d"] == 1
        lose_row = next(p for p in out["picks"] if p["ticker"] == "LOSE")
        assert lose_row["rank"] == 2 and lose_row["score"] == 80
        assert lose_row["entry_price_age_days"] == 12
        # EUR: 80 bps ida y vuelta sobre el -20% bruto en USD.
        assert abs(lose_row["pct_90d_usd"] - (-0.20)) < 1e-9
        assert abs(lose_row["pct_90d_net_est"] - (0.8 * 0.992 - 1)) < 1e-9


def test_summary_90d_multidivisa_convertida_a_usd_con_fx_fechado():
    """EUR/GBp/JPY vs SPY USD con FX de entrada y salida; cuadre a mano.

    Entrada 2026-06-01, horizonte 2026-08-30, SPY 500->550 (+10%).
    - EUR: 100->90 EUR (-10% local); 1 EUR pasa de 1,00 a 1,25 USD:
      USD = 0,90 x 1,25/1,00 - 1 = +12,5% (bate a SPY pese a caer en EUR).
    - GBp: 10000p->11000p (+10%); 1 GBP = 1,20 USD en ambas fechas:
      USD = +10,0% (empata, no bate).
    - JPY: 10000->11000 JPY (+10%); 1 JPY pasa de 0,010 a 0,008 USD:
      USD = 1,10 x 0,8 - 1 = -12,0% (pierde y es negativo en USD).
    - USD: 100->120 = +20%.
    - CHF: +50% local pero SIN filas FX: no comparable, fuera de toda
      afirmacion vs SPY y contado en picks_missing_fx_90d.
    Medidos=4; mediana USD de (-12, +10, +12,5, +20) = +11,25%;
    exceso mediano vs SPY = +1,25%; bate 2/4; negativo 1/4.
    Filas FX en convencion BCE (base EUR, EUR por 1 quote):
    EUR/USD entrada 1,00 (1 EUR=1 USD), salida 0,80 (1 EUR=1,25 USD);
    EUR/GBP entrada 1,20 (1 GBP=1,20 EUR=1,20 USD),
    salida 0,96 (1 GBP=0,96 EUR x 1,25 USD/EUR=1,20 USD);
    EUR/JPY entrada 0,010, salida 0,0064 (0,0064 x 1,25 = 0,008 USD).
    """
    with _db() as db:
        companies = {t: _company(t) for t in ["EURP", "GBPP", "JPYP", "USDP", "CHFP"]}
        db.add_all(companies.values())
        db.flush()
        entry, horizon = date(2026, 6, 1), date(2026, 8, 30)
        picks = [
            {"ticker": "EURP", "name": "EURP", "currency": "EUR", "score": 90, "price": 100.0, "price_date": "2026-06-01"},
            {"ticker": "GBPP", "name": "GBPP", "currency": "GBp", "score": 85, "price": 10000.0, "price_date": "2026-06-01"},
            {"ticker": "JPYP", "name": "JPYP", "currency": "JPY", "score": 80, "price": 10000.0, "price_date": "2026-06-01"},
            {"ticker": "USDP", "name": "USDP", "currency": "USD", "score": 75, "price": 100.0, "price_date": "2026-06-01"},
            {"ticker": "CHFP", "name": "CHFP", "currency": "CHF", "score": 70, "price": 100.0, "price_date": "2026-06-01"},
        ]
        _snapshot(db, "2026-06", datetime(2026, 6, 1, tzinfo=UTC), picks)
        for ticker, close in [("EURP", "90"), ("GBPP", "11000"), ("JPYP", "11000"), ("USDP", "120"), ("CHFP", "150")]:
            _price(db, companies[ticker], horizon, close)
        _spy(db, entry, "500")
        _spy(db, horizon, "550")
        _fx(db, "EUR", "USD", entry, "1.0")
        _fx(db, "EUR", "USD", horizon, "0.8")
        _fx(db, "EUR", "GBP", entry, "1.2")
        _fx(db, "EUR", "GBP", horizon, "0.96")
        _fx(db, "EUR", "JPY", entry, "0.01")
        _fx(db, "EUR", "JPY", horizon, "0.0064")
        db.commit()
        out = build_track_record(db, today=date(2026, 10, 19))
        by = {p["ticker"]: p for p in out["picks"]}
        assert abs(by["EURP"]["pct_90d"] - (-0.10)) < 1e-9
        assert abs(by["EURP"]["pct_90d_usd"] - 0.125) < 1e-9
        assert by["EURP"]["fx_90d"]["usd_per_unit_entry"] == 1.0
        assert by["EURP"]["fx_90d"]["usd_per_unit_exit"] == 1.25
        assert by["EURP"]["fx_90d"]["fx_rate_dates_entry"] == ["2026-06-01"]
        assert by["EURP"]["fx_90d"]["fx_rate_dates_exit"] == ["2026-08-30"]
        assert abs(by["GBPP"]["pct_90d_usd"] - 0.10) < 1e-9
        assert abs(by["GBPP"]["fx_90d"]["usd_per_unit_entry"] - 0.012) < 1e-12
        assert abs(by["JPYP"]["pct_90d_usd"] - (-0.12)) < 1e-9
        assert abs(by["USDP"]["pct_90d_usd"] - 0.20) < 1e-9
        # Sin FX fechado no hay retorno comparable ni afirmacion vs SPY.
        assert abs(by["CHFP"]["pct_90d"] - 0.50) < 1e-9
        assert by["CHFP"]["pct_90d_usd"] is None and by["CHFP"]["fx_90d"] is None
        s = out["summary_90d"]
        assert s["picks_total"] == 5 and s["picks_matured_90d"] == 5
        assert s["picks_measured_90d"] == 4
        assert s["picks_missing_fx_90d"] == 1 and s["picks_missing_outcome_90d"] == 0
        assert abs(s["median_pct_90d"] - 0.1125) < 1e-9
        assert abs(s["median_spy_pct_90d"] - 0.10) < 1e-9
        assert abs(s["median_excess_vs_spy_90d"] - 0.0125) < 1e-9
        assert s["share_beating_spy_90d"] == 0.5 and s["share_negative_90d"] == 0.25


def test_renamed_ticker_keeps_series_by_company_id():
    with _db() as db:
        company = _company("NEW")
        db.add(company)
        db.flush()
        _snapshot(db, "2026-09", datetime(2026, 10, 1, tzinfo=UTC), [
            {"ticker": "OLD", "company_id": company.id, "name": "Co", "currency": "USD",
             "score": 80, "price": 100.0, "price_date": "2026-09-30"},
        ])
        _snapshot(db, "2026-10", datetime(2026, 10, 19, tzinfo=UTC), [
            {"ticker": "NEW", "company_id": company.id, "name": "Co", "currency": "USD",
             "score": 82, "price": 110.0, "price_date": "2026-10-16"},
        ])
        _price(db, company, date(2026, 10, 16), "120")
        _spy(db, date(2026, 9, 30), "500")
        _spy(db, date(2026, 10, 16), "510")
        db.commit()
        out = build_track_record(db, today=TODAY)
        by_month = {p["entry_month"]: p for p in out["picks"]}
        # Sin identidad por company_id, OLD saldria «salio» y sin precio.
        assert by_month["2026-09"]["status"] == "activo"
        assert by_month["2026-09"]["current_price"] == 120.0
        assert abs(by_month["2026-09"]["pct_since_entry"] - 0.20) < 1e-9



def test_cached_track_record_is_dated_and_invalidates_on_new_snapshot():
    """Caché fechada: segunda lectura sin reconstruir (mismo generated_at),
    copia defensiva, expiración por TTL e invalidación al congelar un mes."""
    clear_track_record_cache()
    clock = {"now": 1000.0}
    try:
        with _db() as db:
            _seed_two_months(db)
            first = build_track_record_cached(db, today=TODAY, clock=lambda: clock["now"])
            assert first["generated_at"]
            first["picks"].clear()
            clock["now"] += 60
            second = build_track_record_cached(db, today=TODAY, clock=lambda: clock["now"])
            assert second["generated_at"] == first["generated_at"]
            assert second["picks"], "la copia mutada no debe vaciar la entrada cacheada"
            clock["now"] += 901
            third = build_track_record_cached(db, today=TODAY, clock=lambda: clock["now"])
            assert third["snapshots_count"] == 2
            _snapshot(
                db,
                "2026-11",
                datetime(2026, 11, 1, tzinfo=UTC),
                [{"ticker": "WIN", "name": "WIN Co", "currency": "USD", "score": 82,
                  "price": 115.0, "price_date": "2026-10-30"}],
            )
            db.commit()
            clock["now"] += 1
            fourth = build_track_record_cached(db, today=TODAY, clock=lambda: clock["now"])
            assert fourth["snapshots_count"] == 3
            assert "2026-11" in fourth["months"]
    finally:
        clear_track_record_cache()
