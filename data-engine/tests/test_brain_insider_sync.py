"""Insiders bajo demanda: Form 4 directo de la SEC antes de responder.

La pregunta es la real del probing en prod: «¿qué operaciones insider ha
habido en ASTS?» respondía «no tengo operaciones insider guardadas» porque
el valor nunca se había ingerido. Con el cableado, el chat sincroniza los
Form 4 desde SEC EDGAR (gratuito) ANTES de responder, como ya hacía con los
dividendos; sin red, responde con lo guardado (o el hueco declarado).
"""

import asyncio
from datetime import date

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import Company, InsiderFiling, InsiderTransaction
from app.models.entities import Base
from app.services.brain_data_tools import insider_ticker_without_records
from app.services.chat_service import ChatService

NICO_QUESTION = "¿Qué operaciones insider ha habido en ASTS?"


class _LLMCaido:
    name = "caido"

    async def complete(self, request):
        raise RuntimeError("proveedor caido")


@pytest.fixture
def db():
    # La sincronización Form 4 corre en un hilo (asyncio.to_thread) como en
    # prod: sqlite en memoria es por conexión, así que se comparte el pool.
    # StaticPool: la descarga Form 4 usa SU PROPIA sesion en un hilo; con el
    # pool por hilo de sqlite cada hilo veria una BD en memoria distinta.
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        session.add(
            Company(
                ticker="ASTS",
                name="AST SpaceMobile",
                exchange="NASDAQ",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        session.commit()
        yield session


def _filing(db, accession="0001-26-000001", tenant=1):
    filing = InsiderFiling(
        tenant_id=tenant,
        accession_number=accession,
        form="4",
        issuer_cik="0001234567",
        issuer_ticker="ASTS",
        issuer_name="AST SpaceMobile",
        filing_date="2026-11-20",
        parser_version="test",
        status="parsed",
    )
    db.add(filing)
    db.flush()
    return filing


def _tx(db, filing, *, fingerprint="fp-1"):
    row = InsiderTransaction(
        tenant_id=1,
        fingerprint=fingerprint,
        filing_id=filing.id,
        accession_number=filing.accession_number,
        form="4",
        issuer_ticker="ASTS",
        insider="Abel Avellan",
        role="officer",
        officer_title="CEO",
        code="P",
        acquired_disposed="A",
        shares=1000,
        price=50.0,
        value=50000.0,
        tx_date="2026-11-19",
        is_derivative=False,
        rule_10b5_1=False,
    )
    db.add(row)
    db.commit()
    return row


# --- helper ---------------------------------------------------------------


def test_helper_devuelve_ticker_sin_registros(db):
    assert insider_ticker_without_records(db, NICO_QUESTION) == "ASTS"


def test_helper_none_con_registros(db):
    _tx(db, _filing(db))
    assert insider_ticker_without_records(db, NICO_QUESTION) is None


def test_helper_none_sin_pregunta_insider(db):
    assert insider_ticker_without_records(db, "¿cómo está el mercado?") is None


def test_helper_none_con_verbo_de_operar(db):
    assert insider_ticker_without_records(db, "¿debo comprar por los insiders de ASTS?") is None


def test_helper_none_con_mi_cartera(db):
    assert insider_ticker_without_records(db, "¿qué insiders hay en mi cartera?") is None
    assert insider_ticker_without_records(db, "¿insiders de mis posiciones?") is None


def test_helper_none_con_otra_intencion(db):
    assert insider_ticker_without_records(db, "¿dividendos e insiders de ASTS?") is None
    assert insider_ticker_without_records(db, "compara insiders de ASTS") is None
    assert insider_ticker_without_records(db, "¿precio e insiders de ASTS?") is None


def test_helper_none_sin_compania(db):
    assert insider_ticker_without_records(db, "¿qué insiders han vendido este mes?") is None


def test_helper_none_sin_tenant(db):
    db.info.pop("tenant_id", None)
    assert insider_ticker_without_records(db, NICO_QUESTION) is None


def test_helper_none_con_tenant_no_entero(db):
    db.info["tenant_id"] = "tenant-test"
    assert insider_ticker_without_records(db, NICO_QUESTION) is None


# --- wiring ---------------------------------------------------------------


def _fake_sync_inserta_una_compra(ticker, **kwargs):
    db = kwargs["db"]
    company = db.scalars(select(Company).where(Company.ticker == ticker)).one()
    filing = InsiderFiling(
        tenant_id=kwargs["tenant_id"],
        accession_number="0001-26-999999",
        form="4",
        issuer_cik="0001234567",
        issuer_ticker=company.ticker,
        issuer_name=company.name,
        filing_date=str(date(2026, 11, 20)),
        parser_version="test",
        status="parsed",
    )
    db.add(filing)
    db.flush()
    db.add(
        InsiderTransaction(
            tenant_id=kwargs["tenant_id"],
            fingerprint="fp-sync-1",
            filing_id=filing.id,
            accession_number=filing.accession_number,
            form="4",
            issuer_ticker=company.ticker,
            insider="Abel Avellan",
            role="officer",
            officer_title="CEO",
            code="P",
            acquired_disposed="A",
            shares=1000,
            price=50.0,
            value=50000.0,
            tx_date="2026-11-19",
            is_derivative=False,
            rule_10b5_1=False,
        )
    )
    db.commit()
    return {"ticker": ticker, "status": "ok", "signals": []}


def test_chat_sincroniza_form4_antes_de_responder(db, monkeypatch):
    llamadas = []

    def _fake(ticker, **kwargs):
        llamadas.append((ticker, kwargs))
        return _fake_sync_inserta_una_compra(ticker, **kwargs)

    monkeypatch.setattr("app.services.insider_service.get_signals_for_ticker", _fake)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert len(llamadas) == 1
    ticker, kwargs = llamadas[0]
    assert ticker == "ASTS"
    assert kwargs["tenant_id"] == 1
    assert kwargs["entity_name"] == "AST SpaceMobile"
    assert kwargs["exchange"] == "NASDAQ"
    assert "Abel Avellan" in response.answer
    assert "compró" in response.answer
    assert "SEC Form 4" in response.answer


def test_chat_no_sincroniza_cuando_ya_hay_registros(db, monkeypatch):
    _tx(db, _filing(db))
    llamadas = []
    monkeypatch.setattr(
        "app.services.insider_service.get_signals_for_ticker",
        lambda *a, **k: llamadas.append(1),
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert llamadas == []
    assert "Abel Avellan" in response.answer


def test_chat_declara_el_hueco_si_la_sync_falla(db, monkeypatch):
    def _boom(*args, **kwargs):
        raise RuntimeError("sec.gov caido")

    monkeypatch.setattr("app.services.insider_service.get_signals_for_ticker", _boom)
    rollbacks = []
    real_rollback = db.rollback

    def _rollback():
        rollbacks.append(1)
        real_rollback()

    monkeypatch.setattr(db, "rollback", _rollback)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert response is not None
    # Veracidad (NO-FAV A2): la sync se intentó y falló; decir «no he
    # consultado la SEC» sería falso.
    assert "no pude" in response.answer
    assert "No he consultado la SEC en directo" not in response.answer
    assert rollbacks == [1]  # la sesión queda limpia tras el fallo


def test_helper_none_pregunta_de_otro_tipo_con_compania(db):
    assert insider_ticker_without_records(db, "¿cómo ves el gráfico de ASTS, bullish o bearish?") is None
    assert insider_ticker_without_records(db, "¿qué noticias hay de ASTS?") is None


def test_helper_none_insider_de_mi_cartera_con_ticker(db):
    assert insider_ticker_without_records(db, "¿insiders de ASTS de mi cartera?") is None


def test_helper_registros_de_otro_tenant_no_cuentan(db):
    # La fila insider del tenant 2 se escribe con SU contexto; con la sesión
    # del tenant 1 el helper sigue viendo cero registros y pide sincronizar.
    db.info["tenant_id"] = 2
    filing = _filing(db, tenant=2)
    db.add(
        InsiderTransaction(
            tenant_id=2,
            fingerprint="fp-t2",
            filing_id=filing.id,
            accession_number=filing.accession_number,
            form="4",
            issuer_ticker="ASTS",
            insider="Otro Tenant",
            code="P",
            tx_date="2026-11-19",
            is_derivative=False,
            rule_10b5_1=False,
        )
    )
    db.commit()
    db.info["tenant_id"] = 1
    assert insider_ticker_without_records(db, NICO_QUESTION) == "ASTS"


# --- NO-FAV A2 #7256: cooldown, veracidad, timeout, mutantes ----------------

import threading  # noqa: E402
import time  # noqa: E402
from datetime import UTC, datetime, timedelta  # noqa: E402

from app.models import ConnectorState  # noqa: E402
from app.services.brain_data_tools import _INSIDER_SYNC_COOLDOWN  # noqa: E402


def _mark(db, *, tenant=1, outcome="ok", age_hours=0, detail=None):
    company = db.scalars(select(Company).where(Company.ticker == "ASTS")).one()
    mark = ConnectorState(
        tenant_id=tenant,
        connector="sec_form4_chat",
        company_id=company.id,
        last_started_at=datetime.now(UTC) - timedelta(hours=age_hours),
        last_success_at=datetime.now(UTC) - timedelta(hours=age_hours)
        if outcome in ("ok", "no_cik")
        else None,
        consecutive_errors=0 if outcome in ("ok", "no_cik") else 1,
        last_error=detail,
        metadata_={"outcome": outcome},
    )
    db.add(mark)
    db.commit()
    return mark


def _tx_code(db, filing, *, code, form="4", tenant=1, fingerprint="fp-x"):
    row = InsiderTransaction(
        tenant_id=tenant,
        fingerprint=fingerprint,
        filing_id=filing.id,
        accession_number=filing.accession_number,
        form=form,
        issuer_ticker="ASTS",
        insider="Abel Avellan",
        role="officer",
        code=code,
        acquired_disposed="A" if code == "P" else "D",
        shares=1000,
        price=50.0,
        value=50000.0,
        tx_date="2026-11-19",
        is_derivative=False,
        rule_10b5_1=False,
    )
    db.add(row)
    db.commit()
    return row


# cooldown (defecto 1): marca fresca frena la re-descarga aunque no haya filas


def test_helper_none_con_marca_reciente_sin_filas(db):
    _mark(db, outcome="ok", age_hours=1)
    assert insider_ticker_without_records(db, NICO_QUESTION) is None


def test_helper_ticker_con_marca_antigua(db):
    _mark(db, outcome="ok", age_hours=_INSIDER_SYNC_COOLDOWN.total_seconds() / 3600 + 1)
    assert insider_ticker_without_records(db, NICO_QUESTION) == "ASTS"


def test_helper_ticker_tras_fallo_reciente(db):
    _mark(db, outcome="error", age_hours=1, detail="sec.gov caido")
    assert insider_ticker_without_records(db, NICO_QUESTION) is None


def test_chat_no_resincroniza_tras_consulta_vacia(db, monkeypatch):
    llamadas = []
    monkeypatch.setattr(
        "app.services.insider_service.get_signals_for_ticker",
        lambda ticker, **kwargs: llamadas.append(ticker) or {"ticker": ticker, "status": "ok", "signals": []},
    )
    primera = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    segunda = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert llamadas == ["ASTS"]  # la segunda NO vuelve a llamar a la SEC
    assert "Consulte la SEC EDGAR en directo" in segunda.answer
    assert "No he consultado la SEC en directo" not in segunda.answer
    assert "no hay compras/ventas" in primera.answer


# veracidad (defecto 2): consultado-vacio vs no-pude vs nunca-consultado


def test_chat_declara_otros_codigos_amf(db, monkeypatch):
    def _fake(ticker, **kwargs):
        _tx_code(db, _filing(db, accession="0001-26-0000A"), code="A", fingerprint="fp-a")
        return {"ticker": ticker, "status": "ok", "signals": []}

    monkeypatch.setattr("app.services.insider_service.get_signals_for_ticker", _fake)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert "Consulte la SEC EDGAR en directo" in response.answer
    assert "otros codigos" in response.answer and "no se muestran" in response.answer


def test_chat_no_pudo_consultar_tras_error(db, monkeypatch):
    monkeypatch.setattr(
        "app.services.insider_service.get_signals_for_ticker",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("sec.gov caido")),
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert "no pude" in response.answer
    assert "No he consultado la SEC en directo" not in response.answer
    mark = db.scalars(select(ConnectorState)).one()
    assert mark.metadata_["outcome"] == "error"
    assert mark.consecutive_errors == 1


def test_helper_texto_nunca_consultado_sin_marca(db):
    from app.services.brain_data_tools import _insider_no_records_line

    company = db.scalars(select(Company).where(Company.ticker == "ASTS")).one()
    line = _insider_no_records_line(db, 1, company)
    assert "No he consultado la SEC en directo" in line


# timeout (defecto 3)


def test_chat_timeout_declara_hueco_y_marca(db, monkeypatch):
    def _lento(ticker, **kwargs):
        time.sleep(0.3)
        return {"ticker": ticker, "status": "ok", "signals": []}

    monkeypatch.setattr("app.services.insider_service.get_signals_for_ticker", _lento)
    monkeypatch.setattr("app.services.chat_service._INSIDER_SYNC_TIMEOUT_S", 0.05)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert "no pude" in response.answer
    mark = db.scalars(select(ConnectorState)).one()
    assert mark.metadata_["outcome"] == "timeout"
    time.sleep(0.4)  # deja terminar el hilo en segundo plano (no toca la BD)


# mutantes de la puerta: tenant real a dos sesiones, solo S, filtro form, hilo


def test_puerta_dos_sesiones_tenant_aislamiento(db):
    # Tenant 2 escribe sus filas con SU sesion; tenant 1, con la suya, sigue
    # sin registros y pide sincronizar (B no queda bloqueado porque A tenga).
    engine = db.get_bind()
    from sqlalchemy.orm import Session as _Session

    with _Session(engine) as sesion_a:
        sesion_a.info["tenant_id"] = 2
        filing = InsiderFiling(
            tenant_id=2,
            accession_number="0001-26-0000T2",
            form="4",
            issuer_cik="0001234567",
            issuer_ticker="ASTS",
            issuer_name="AST SpaceMobile",
            filing_date="2026-11-20",
            parser_version="test",
            status="parsed",
        )
        sesion_a.add(filing)
        sesion_a.flush()
        sesion_a.add(
            InsiderTransaction(
                tenant_id=2,
                fingerprint="fp-t2-real",
                filing_id=filing.id,
                accession_number=filing.accession_number,
                form="4",
                issuer_ticker="ASTS",
                insider="Otro Tenant",
                code="P",
                tx_date="2026-11-19",
                is_derivative=False,
                rule_10b5_1=False,
            )
        )
        sesion_a.commit()
    assert insider_ticker_without_records(db, NICO_QUESTION) == "ASTS"


def test_helper_solo_ventas_no_dispara_sync(db):
    _tx_code(db, _filing(db), code="S", fingerprint="fp-s")
    assert insider_ticker_without_records(db, NICO_QUESTION) is None
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert "vendió" in response.answer


def test_helper_form3_no_cuenta_como_form4(db):
    _tx_code(db, _filing(db), code="P", form="3", fingerprint="fp-f3")
    assert insider_ticker_without_records(db, NICO_QUESTION) == "ASTS"


def test_chat_sync_corre_en_hilo_separado(db, monkeypatch):
    hilos = []

    def _fake(ticker, **kwargs):
        hilos.append(threading.current_thread())
        return {"ticker": ticker, "status": "ok", "signals": []}

    monkeypatch.setattr("app.services.insider_service.get_signals_for_ticker", _fake)
    asyncio.run(ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False))
    assert hilos and hilos[0] is not threading.main_thread()


# falsos negativos menores: minuscula y «compra/venta de insiders»


def test_helper_ticker_en_minuscula(db):
    assert insider_ticker_without_records(db, "insiders de asts") == "ASTS"


def test_chat_minuscula_responde_con_registros(db):
    _tx(db, _filing(db))
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, "insiders de asts", "portfolio", None, use_jev=False)
    )
    assert "Abel Avellan" in response.answer


def test_helper_compra_de_insiders_enruta(db):
    assert insider_ticker_without_records(db, "compra de insiders de ASTS") == "ASTS"
    assert insider_ticker_without_records(db, "venta de insiders de ASTS") == "ASTS"
    assert insider_ticker_without_records(db, "¿debo comprar por los insiders de ASTS?") is None


def test_chat_compra_de_insiders_responde(db):
    _tx(db, _filing(db))
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, "compra de insiders de ASTS", "portfolio", None, use_jev=False)
    )
    assert "Abel Avellan" in response.answer


# --- Delta pre-merge A2 #7256: sesion del hilo, tz-aware, ok/error ----------


def test_hilo_usa_sesion_propia_con_tenant(db, monkeypatch):
    sesiones = []

    def _fake(ticker, **kwargs):
        sesiones.append(kwargs["db"])
        return _fake_sync_inserta_una_compra(ticker, **kwargs)

    monkeypatch.setattr("app.services.insider_service.get_signals_for_ticker", _fake)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert "Abel Avellan" in response.answer
    assert sesiones and sesiones[0] is not db  # nunca la sesion del chat
    assert sesiones[0].info.get("tenant_id") == 1


def test_sesion_del_hilo_se_cierra(db, monkeypatch):
    cerradas = []

    def _fake(ticker, **kwargs):
        return {"ticker": ticker, "status": "ok", "signals": []}

    monkeypatch.setattr("app.services.insider_service.get_signals_for_ticker", _fake)
    real_sessionmaker = __import__("sqlalchemy.orm", fromlist=["sessionmaker"]).sessionmaker
    fabrica = real_sessionmaker(bind=db.get_bind())

    def _fabrica_espia():
        sesion = fabrica()
        real_close = sesion.close

        def _close():
            cerradas.append(1)
            real_close()

        sesion.close = _close
        return sesion

    monkeypatch.setattr("app.services.chat_service.sessionmaker", lambda **kwargs: _fabrica_espia)
    asyncio.run(ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False))
    assert cerradas == [1]


def test_cooldown_con_marca_tz_aware(db, monkeypatch):
    # Postgres timestamptz devuelve datetimes tz-aware; sqlite no lo ejerce.
    from types import SimpleNamespace

    company = db.scalars(select(Company).where(Company.ticker == "ASTS")).one()
    aware = datetime.now(UTC) - timedelta(hours=1)
    monkeypatch.setattr(
        "app.services.brain_data_tools._insider_sync_mark",
        lambda db_, tenant, comp: SimpleNamespace(last_started_at=aware),
    )
    assert insider_ticker_without_records(db, NICO_QUESTION) is None
    vieja = datetime.now(UTC) - timedelta(hours=13)
    monkeypatch.setattr(
        "app.services.brain_data_tools._insider_sync_mark",
        lambda db_, tenant, comp: SimpleNamespace(last_started_at=vieja),
    )
    assert insider_ticker_without_records(db, NICO_QUESTION) == "ASTS"


def test_outcome_no_cik_por_reason(db, monkeypatch):
    monkeypatch.setattr(
        "app.services.insider_service.get_signals_for_ticker",
        lambda ticker, **kwargs: {
            "ticker": ticker,
            "status": "unavailable",
            "reason": "not a US SEC filer",
            "signals": [],
        },
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    mark = db.scalars(select(ConnectorState)).one()
    assert mark.metadata_["outcome"] == "no_cik"
    assert mark.consecutive_errors == 0  # no-SEC no es un fallo
    assert "Consulte la SEC EDGAR en directo" in response.answer


def test_outcome_error_por_reason(db, monkeypatch):
    monkeypatch.setattr(
        "app.services.insider_service.get_signals_for_ticker",
        lambda ticker, **kwargs: {"ticker": ticker, "status": "error", "reason": "parse roto", "signals": []},
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    mark = db.scalars(select(ConnectorState)).one()
    assert mark.metadata_["outcome"] == "error"
    assert mark.consecutive_errors == 1
    assert "no pude (parse roto)" in response.answer
