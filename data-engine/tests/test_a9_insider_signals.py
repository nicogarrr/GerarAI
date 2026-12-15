"""GET /api/insider/signals sirve desde lo persistido y el escaneo live esta acotado (A9).

Incidente 2026-12-11: cada carga de ficha disparaba un escaneo live de
~300 s (20-50 XML de EDGAR en secuencia, 15 s por filing) con 56x 503 por
saturacion del pool; el frontend reintentaba al expirar su presupuesto de
30 s. La liberacion de la transaccion (F370) ya existia y estaba en verde,
asi que el arreglo es quitar las peticiones de ~300 s del camino caliente:
modo persistido por defecto + escaneo live acotado (tope de filings y
presupuesto de tiempo), y unificar la liberacion en el helper canonico
``release_read_transaction`` (EV-5007) en vez del duplicado local.
"""

from app.services import insider_persistence, insider_service, tx_release

XML = """<ownershipDocument>
  <documentType>4</documentType>
  <periodOfReport><value>2024-03-15</value></periodOfReport>
  <issuer><issuerCik>0001234567</issuerCik><issuerName>ACME</issuerName>
    <issuerTradingSymbol>ACME</issuerTradingSymbol></issuer>
  <reportingOwner><reportingOwnerId><rptOwnerCik>1</rptOwnerCik>
    <reportingOwnerName>DOE JANE</reportingOwnerName></reportingOwnerId>
    <reportingOwnerRelationship><isOfficer>1</isOfficer>
    <officerTitle><value>Chief Executive Officer</value></officerTitle>
    </reportingOwnerRelationship></reportingOwner>
  <nonDerivativeTable><nonDerivativeTransaction>
    <securityTitle><value>Common Stock</value></securityTitle>
    <transactionDate><value>2024-03-10</value></transactionDate>
    <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
    <transactionAmounts>
      <transactionShares><value>1000</value></transactionShares>
      <transactionPricePerShare><value>10</value></transactionPricePerShare>
      <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
    </transactionAmounts>
  </nonDerivativeTransaction></nonDerivativeTable>
</ownershipDocument>"""

FILINGS = [
    {"accession_number": f"0001-24-00000{i}", "document_url": f"https://x/{i}.xml",
     "filing_date": "2024-03-15", "form": "4"}
    for i in range(4)
]


def _persisted_buy(insider: str, cik: str, value: float = 2_000_000.0) -> dict:
    """Tx con la forma que _persisted_ticker_transactions devuelve."""
    return {
        "ticker": "ACME",
        "insider": insider,
        "insider_cik": cik,
        "role": "officer",
        "officer_title": "Chief Executive Officer",
        "multi_reporter": False,
        "attribution": None,
        "type": "P",
        "acquired_disposed": "A",
        "shares": 200_000,
        "price": 10.0,
        "value": value,
        "date": "2024-03-10",
        "is_derivative": False,
        "accession_number": "0001-24-000001",
        "tx_line": 0,
        "filing_date": "2024-03-15",
        "source_url": "https://x/1.xml",
        "form": "4",
        "from_persisted": True,
    }


def _stub_live(monkeypatch):
    monkeypatch.setattr(insider_service, "_cik_for_ticker", lambda t, c: "0001234567")
    monkeypatch.setattr(
        insider_service.form4_connector, "recent_form4_filings",
        lambda cik, limit=20, client=None: list(FILINGS),
    )
    monkeypatch.setattr(
        insider_persistence, "persist_filing",
        lambda db, filing, parsed, **kw: None,
    )
    monkeypatch.setattr(
        insider_service, "_persisted_filing_transactions", lambda *a, **k: None
    )


def test_persisted_first_serves_without_network(monkeypatch):
    def boom(filing):
        raise AssertionError("no debe descargar nada en modo persistido")

    monkeypatch.setattr(
        insider_service, "_persisted_ticker_transactions",
        lambda db, tenant_id, ticker, limit=500, *, cik=None: (
            [
                _persisted_buy("DOE JANE", "1"),
                _persisted_buy("SMITH JOHN", "2"),
                _persisted_buy("LEE KIM", "3"),
            ],
            "2024-03-15",
            1,
        ),
    )
    result = insider_service.get_signals_for_ticker(
        "ACME", fetcher=boom, db=object(), tenant_id=1, live_scan=False
    )
    assert result["source"] == "persisted"
    assert result["status"] == "partial"
    assert result["coverage_ratio"] is None
    assert result["provenance"]["coverage"] == "partial"
    assert result["buy_count"] == 3
    assert {s["signal"] for s in result["signals"]} == {
        "cluster_buy", "c_suite_buy", "big_buy",
    }
    assert result["sample_filings"] == 1
    assert result["latest_persisted_filing_date"] == "2024-03-15"
    assert result["fetched_at"] is None  # no se finge una descarga


def test_persisted_empty_never_starts_live(monkeypatch):
    _stub_live(monkeypatch)
    monkeypatch.setattr(
        insider_service, "_persisted_ticker_transactions",
        lambda db, tenant_id, ticker, limit=500, *, cik=None: ([], None, 0),
    )
    result = insider_service.get_signals_for_ticker(
        "ACME", fetcher=lambda f: XML, db=object(), tenant_id=1, live_scan=False
    )
    assert result["source"] == "persisted"
    assert result["status"] == "unavailable"
    assert result["reason"] == "no_persisted_data"


def test_live_scan_budget_truncates(monkeypatch):
    _stub_live(monkeypatch)
    monkeypatch.setattr(insider_service, "LIVE_SCAN_BUDGET_SECONDS", 0)
    calls: list[str] = []

    def fetcher(filing):
        calls.append(filing["accession_number"])
        return XML

    result = insider_service.get_signals_for_ticker(
        "ACME", fetcher=fetcher, db=object(), tenant_id=1
    )
    assert result["live_scan_budget_exceeded"] is True
    assert calls == []  # con presupuesto 0 no se descarga nada
    assert result["coverage_ratio"] is None
    assert result["status"] == "degraded"
    assert result["reason"] == "fuente_no_disponible"


def test_live_scan_limit_is_clamped(monkeypatch):
    _stub_live(monkeypatch)
    monkeypatch.setattr(insider_service, "MAX_LIVE_SCAN_FILINGS", 2)
    result = insider_service.get_signals_for_ticker(
        "ACME", fetcher=lambda f: XML, db=object(), tenant_id=1, limit=50
    )
    assert result["filings_scanned"] == 2
    assert result["filings_parsed"] == 2
    assert result["source"] == "live"


def test_canonical_release_is_used_and_local_helper_is_gone():
    assert insider_service.release_read_transaction is tx_release.release_read_transaction
    assert not hasattr(insider_service, "_release_session_connection")


def test_persisted_path_releases_connection(monkeypatch, tmp_path):
    """Sesion real + lookup previo (como get_db) + pool de tamano 1.

    Tras servir desde lo persistido no queda ninguna conexion fuera del
    pool: la lectura persistida es corta y se libera antes de devolver.
    """
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import QueuePool

    engine = create_engine(
        f"sqlite:///{tmp_path / 'p.db'}",
        poolclass=QueuePool, pool_size=1, max_overflow=0, pool_timeout=1,
        connect_args={"check_same_thread": False},
    )
    db = sessionmaker(bind=engine)()
    db.info["tenant_id"] = 7
    db.execute(text("select 1"))  # lookup de tenant de get_db: abre transaccion
    assert engine.pool.checkedout() == 1

    monkeypatch.setattr(
        insider_service, "_persisted_ticker_transactions",
        lambda db, tenant_id, ticker, limit=500, *, cik=None: (
            [_persisted_buy("DOE JANE", "1")], "2024-03-15", 1
        ),
    )
    result = insider_service.get_signals_for_ticker(
        "ACME", db=db, tenant_id=7, live_scan=False
    )
    assert result["source"] == "persisted"
    assert engine.pool.checkedout() == 0
    assert db.info["tenant_id"] == 7
    db.execute(text("select 1"))  # la sesion sigue usable
    db.close()
    engine.dispose()


def test_live_deadline_includes_slow_inventory_and_coalesces_repeats(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from time import monotonic

    entered, release = Event(), Event()
    calls = []
    def slow(cik, **_kw):
        calls.append(cik)
        entered.set()
        assert release.wait(3)
        raise RuntimeError("inventory unavailable")
    monkeypatch.setattr(insider_service.form4_connector, "recent_form4_filings", slow)
    monkeypatch.setattr(insider_service, "LIVE_SCAN_BUDGET_SECONDS", 0.20)
    def scan():
        return insider_service.get_signals_for_ticker("SLOW", cik="997", live_scan=True)
    try:
        with ThreadPoolExecutor(max_workers=2) as waiters:
            begin = monotonic()
            first = waiters.submit(scan)
            assert entered.wait(1)
            second = waiters.submit(scan)
            assert first.result(1)["live_scan_budget_exceeded"] is True
            assert second.result(1)["live_scan_budget_exceeded"] is True
            assert monotonic() - begin < 0.9
        assert scan()["live_scan_budget_exceeded"] is True
    finally:
        release.set()
    for _ in range(2):
        assert scan()["status"] == "degraded"
    assert len(calls) == 1
    with insider_service._live_lock:
        assert any(key[0] == "SLOW" for key in insider_service._live_cache)


def test_persisted_read_is_tenant_scoped_and_honors_explicit_cik(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base, InsiderFiling, InsiderTransaction

    engine = create_engine(f"sqlite:///{tmp_path / 'sample.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for index, (filing_tenant, tx_tenant, cik) in enumerate([(1, 1, "0001234567"), (1, 1, "3000"), (2, 2, "1234567"), (2, 1, "1234567")]):
            filing = InsiderFiling(tenant_id=filing_tenant, accession_number=f"test{index}", form="4", issuer_cik=cik,
                                   issuer_ticker="ACME", filing_date="2024-03-15", parser_version="test")
            db.add(filing)
            db.flush()
            db.add(InsiderTransaction(tenant_id=tx_tenant, fingerprint=f"row{index}", filing_id=filing.id,
                                     accession_number=filing.accession_number, form="4", issuer_ticker="ACME",
                                     insider=f"Insider{index}", code="P", acquired_disposed="A", shares=1, price=100))
        db.commit()
        db.info["tenant_id"] = 1
        result = insider_service.get_signals_for_ticker("ACME", cik="1234567", db=db, tenant_id=1, live_scan=False)
        assert result["sample_transactions"] == 1
        assert result["coverage_ratio"] is None
        assert result["status"] == "partial"
        other = insider_service.get_signals_for_ticker("ACME", cik="7654321", db=db, tenant_id=1, live_scan=False)
        assert other["status"] == "unavailable"


def test_persisted_query_failure_does_not_start_live(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("database error")
    def must_not_start(*args, **kwargs):
        raise AssertionError("unexpected live scan")
    monkeypatch.setattr(insider_service, "_persisted_ticker_transactions", fail)
    monkeypatch.setattr(insider_service, "_read_live_filings", must_not_start)
    result = insider_service.get_signals_for_ticker("ACME", db=object(), tenant_id=1, live_scan=False)
    assert result["status"] == "degraded"
    assert result["source"] == "persisted"


def _buy(insider, date, shares, price, accession, *, derivative=False, code="P", disposed="A"):
    return {
        "ticker": "ASTS", "insider": insider, "insider_cik": insider, "role": "director",
        "type": code, "acquired_disposed": disposed, "shares": shares, "price": price,
        "value": shares * price, "date": date, "is_derivative": derivative,
        "accession_number": accession, "form": "4", "source_url": "https://sec.gov/x",
    }


def test_big_buy_aggregates_tranches_of_one_filing_cisneros_asts():
    # SEC Form 4 0001104659-26-131559 (2026-11-20): 21,250 @ 23.54 direct +
    # 21,250 @ 23.54 by entity + 1,064 @ 23.45 by spouse = $1,025,400.80.
    # No line alone clears $1M; the purchase does.
    txs = [
        _buy("Cisneros Adriana", "2026-11-20", 21250, 23.54, "0001104659-26-131559"),
        _buy("Cisneros Adriana", "2026-11-20", 21250, 23.54, "0001104659-26-131559"),
        _buy("Cisneros Adriana", "2026-11-20", 1064, 23.45, "0001104659-26-131559"),
        _buy("Seller", "2026-12-07", 100, 20.0, "recent", code="S", disposed="D"),
    ]
    signals = insider_service.detect_signals(txs)
    assert len(signals) == 1
    assert signals[0]["signal"] == "big_buy"
    assert signals[0]["value"] == 1025400.8
    assert signals[0]["shares"] == 43564
    assert signals[0]["tranches"] == 3


def test_signals_are_recent_and_derivative_debt_never_signals():
    txs = [
        _buy("Old Buyer", "2021-04-08", 1_000_000, 10.0, "old"),
        # Vodafone/ASTS convertible note: principal in both fields.
        _buy("Vodafone Ventures Ltd", "2024-01-16", 25_000_000, 25_000_000,
             "0001062993-24-001034", derivative=True),
        _buy("Cisneros Adriana", "2026-11-20", 43564, 23.54, "new"),
        _buy("Seller", "2026-12-07", 100, 20.0, "recent", code="S", disposed="D"),
    ]
    signals = insider_service.detect_signals(txs)
    assert [(s["signal"], s["insider"]) for s in signals] == [("big_buy", "Cisneros Adriana")]
