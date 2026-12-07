"""Nota por segmento: solo con extracto literal que la nombre; sin extracto se declara."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Claim,
    ClaimEvidence,
    Company,
    Document,
    FundamentalDriver,
    Tenant,
    ThesisVersion,
)
from app.services.moat_segment_notes_service import (
    NO_DATE_LABEL,
    SEGMENT_NOTES_METHOD,
    MoatSegmentNotesService,
)

T1 = 1
T2 = 2


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([Tenant(id=T1, external_id="t1"), Tenant(id=T2, external_id="t2")])
        session.flush()
        session.info["tenant_id"] = T1
        yield session


def _company(db: Session, ticker: str = "SEGA") -> Company:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange="NASDAQ",
        currency="USD",
        sector="Tech",
        industry="Tech",
        company_type="holding",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _segment_fact(db: Session, company_id: int, segment: str) -> FundamentalDriver:
    from sqlalchemy import select as _select

    from app.models.entities import FundamentalModelVersion

    version = db.scalar(
        _select(FundamentalModelVersion).where(FundamentalModelVersion.company_id == company_id)
    )
    if version is None:
        version = FundamentalModelVersion(
            company_id=company_id,
            tenant_id=db.info.get("tenant_id"),
            version=1,
            engine_version="test",
            algorithm_version="test",
            framework_key="dcf",
            horizon_years=10,
            status="ok",
            publishable=True,
            input_fingerprint=f"input-{company_id}",
            forecast_fingerprint="forecast",
            market_snapshot_fingerprint="market",
            valuation_snapshot_fingerprint="valuation",
        )
        db.add(version)
        db.flush()
    row = FundamentalDriver(
        tenant_id=db.info.get("tenant_id"),
        model_version_id=version.id,
        company_id=company_id,
        driver_key=f"segment_{segment}_revenue",
        driver_type="revenue",
        status="measured",
        segment=segment,
    )
    db.add(row)
    db.commit()
    return row


def _claim(db: Session, company_id: int, statement: str) -> Claim:
    claim = Claim(
        tenant_id=db.info.get("tenant_id"),
        company_id=company_id,
        statement=statement,
        status="verified",
    )
    db.add(claim)
    db.commit()
    return claim


def _document(db: Session, published: bool = True) -> Document:
    doc = Document(
        company_id=None,
        title="10-K 2025",
        source_type="10-K",
        source_url="https://sec.gov/example",
        published_at=datetime(2025, 2, 14, tzinfo=UTC) if published else None,
    )
    db.add(doc)
    db.commit()
    return doc


def _evidence(
    db: Session,
    claim_id: int,
    *,
    quote: str | None,
    document_id: int | None = None,
) -> ClaimEvidence:
    row = ClaimEvidence(
        tenant_id=db.info.get("tenant_id"),
        claim_id=claim_id,
        document_id=document_id,
        evidence_type="supports",
        summary="Extracto del 10-K.",
        quote=quote,
        source_tier="primary",
    )
    db.add(row)
    db.commit()
    return row


def test_segment_with_literal_quote_gets_a_dated_note(db):
    company = _company(db)
    _segment_fact(db, company.id, "launch")
    claim = _claim(db, company.id, "El negocio de lanzamientos retiene clientes")
    doc = _document(db)
    _evidence(db, claim.id, quote="Our launch services segment renewed 9 of 10 contracts", document_id=doc.id)
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["method"] == SEGMENT_NOTES_METHOD
    assert payload["segments_without_note"] == []
    note = payload["segments"][0]
    assert note["segment"] == "launch"
    mention = note["mentions"][0]
    assert mention["quote"] == "Our launch services segment renewed 9 of 10 contracts"
    assert mention["source_type"] == "10-K"
    assert mention["as_of"].startswith("2025-02-14")
    assert "as_of_note" not in mention


def test_statement_mention_without_literal_quote_produces_no_note(db):
    # Mutante: casar tambien el statement de la claim -> rojo. La nota cuelga
    # del extracto literal (quote), que es lo verificable.
    company = _company(db)
    _segment_fact(db, company.id, "launch")
    claim = _claim(db, company.id, "El segmento launch es muy defensable")
    _evidence(db, claim.id, quote="Total revenue grew 32% year over year")
    _evidence(db, claim.id, quote=None)
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["segments"] == []
    assert payload["segments_without_note"] == ["launch"]


def test_matching_is_case_insensitive_but_literal(db):
    company = _company(db)
    _segment_fact(db, company.id, "Launch")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="LAUNCH cadence doubled")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert len(payload["segments"]) == 1
    assert payload["segments"][0]["segment"] == "Launch"


def test_quote_with_like_wildcards_is_escaped(db):
    company = _company(db)
    _segment_fact(db, company.id, "50%_share")
    claim = _claim(db, company.id, "x")
    # El extracto habla de otro numero: los comodines del nombre NO casan.
    _evidence(db, claim.id, quote="We hold 5095 share of the market")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["segments"] == []
    assert payload["segments_without_note"] == ["50%_share"]


def test_missing_publication_date_is_declared_not_hidden(db):
    company = _company(db)
    _segment_fact(db, company.id, "launch")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="launch moat", document_id=_document(db, published=False).id)
    payload = MoatSegmentNotesService().segment_notes(db, company)
    mention = payload["segments"][0]["mentions"][0]
    assert mention["as_of"] is None
    assert mention["as_of_note"] == NO_DATE_LABEL


def test_tenant_isolation_and_explicit_predicates(db):
    company = _company(db)
    _segment_fact(db, company.id, "launch")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="launch moat")
    db.info["tenant_id"] = T2
    other = _claim(db, company.id, "Claim de otro tenant")
    _evidence(db, other.id, quote="launch evidence from tenant 2")
    payload_t2 = MoatSegmentNotesService().segment_notes(db, company)
    # El segmento es del tenant 1: para T2 no hay ni segmento ni nota.
    assert payload_t2["segments"] == []
    assert payload_t2["segments_without_note"] == []
    db.info["tenant_id"] = T1
    payload_t1 = MoatSegmentNotesService().segment_notes(db, company)
    assert len(payload_t1["segments"]) == 1
    # Cableado: predicados de tenant explicitos compilados en ambas consultas.
    from app.services.moat_segment_notes_service import mentions_statement, segments_statement

    seg_sql = str(segments_statement(db, company).compile(compile_kwargs={"literal_binds": True})).lower()
    assert "fundamental_drivers.tenant_id = 1" in seg_sql
    men_sql = str(
        mentions_statement(db, company, ["launch"], thesis_version_id=None).compile(
            compile_kwargs={"literal_binds": True}
        )
    ).lower()
    assert "claim_evidence.tenant_id = 1" in men_sql
    assert "claims.tenant_id = 1" in men_sql
    # 4a consulta: Document tambien lleva predicado explicito de tenant.
    from app.services.moat_segment_notes_service import documents_statement

    docs_sql = str(documents_statement(db, [1]).compile(compile_kwargs={"literal_binds": True})).lower()
    assert "documents.tenant_id = 1" in docs_sql


def test_company_without_segment_facts_declares_empty(db):
    company = _company(db)
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["segments"] == []
    assert payload["segments_without_note"] == []
    assert payload["ticker"] == "SEGA"


def _thesis_version(db: Session, company_id: int, version: int, status: str = "published"):
    row = ThesisVersion(
        tenant_id=db.info.get("tenant_id"),
        company_id=company_id,
        version=version,
        status=status,
        thesis_markdown="x",
        executive_summary="x",
    )
    db.add(row)
    db.commit()
    return row


def _claim_of_version(db: Session, company_id: int, statement: str, version_id: int) -> Claim:
    claim = Claim(
        tenant_id=db.info.get("tenant_id"),
        company_id=company_id,
        statement=statement,
        status="verified",
        thesis_version_id=version_id,
    )
    db.add(claim)
    db.commit()
    return claim


def test_substring_is_not_a_match_word_boundaries(db):
    # Mutante: casar subcadena (sin limites de palabra) -> rojo.
    # "Other" NO casa con "Another"; "US" NO casa con "business".
    company = _company(db)
    _segment_fact(db, company.id, "Other")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="Another record year for the group")
    _segment_fact(db, company.id, "US")
    _evidence(db, claim.id, quote="The business grew across segments")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["segments"] == []
    assert payload["segments_without_note"] == ["Other", "US"]


def test_word_boundary_match_with_trailing_punctuation(db):
    company = _company(db)
    _segment_fact(db, company.id, "Other")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="Revenue from Other, net of eliminations, grew")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert len(payload["segments"]) == 1
    assert payload["segments"][0]["segment"] == "Other"


def test_like_escape_percent_character(db):
    # Mutantes comportamentales: cambiar el orden de replace -> el SQL exige
    # "\%" literal y el extracto que casa deja de entrar -> rojo. (Quitar el
    # escape de % solo ensancha el prefiltro: lo mata el test compilado.)
    company = _company(db)
    _segment_fact(db, company.id, "%")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="A 100 % retention rate")
    other_claim = _claim(db, company.id, "y")
    _evidence(db, other_claim.id, quote="Retention stayed high")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert len(payload["segments"]) == 1
    quotes = [m["quote"] for m in payload["segments"][0]["mentions"]]
    assert quotes == ["A 100 % retention rate"]


def test_like_escape_underscore_character(db):
    # El nombre "_" casa SOLO el carácter literal rodeado de no-palabra.
    # (Quitar el escape de _ solo ensancha el prefiltro: lo mata el test
    # compilado.)
    company = _company(db)
    _segment_fact(db, company.id, "_")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="The ratio _ improved")
    other_claim = _claim(db, company.id, "y")
    _evidence(db, other_claim.id, quote="The ratio x improved")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert len(payload["segments"]) == 1
    quotes = [m["quote"] for m in payload["segments"][0]["mentions"]]
    assert quotes == ["The ratio _ improved"]


def test_like_escape_backslash_character(db):
    # Mutante comportamental: quitar el escape de \\ (el patrón pasa a
    # exigir un "%" literal y el extracto que casa deja de entrar) -> rojo.
    company = _company(db)
    _segment_fact(db, company.id, "\\")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="See the \\ folder")
    other_claim = _claim(db, company.id, "y")
    _evidence(db, other_claim.id, quote="See the backslash folder")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert len(payload["segments"]) == 1
    quotes = [m["quote"] for m in payload["segments"][0]["mentions"]]
    assert quotes == ["See the \\ folder"]


def test_like_escapes_compiled_literal(db):
    # Cableado del escape por carácter. Mata los mutantes que el filtro fino
    # de Python salva en comportamiento: quitar el escape de %, de _ o de \\,
    # cambiar el orden de replace o quitar escape="\\" cambian el SQL.
    from app.services.moat_segment_notes_service import mentions_statement

    company = _company(db)
    sql = str(
        mentions_statement(db, company, ["%", "_", "\\"], thesis_version_id=None).compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "%\\%%" in sql  # segmento "%" -> %\\%%
    assert "%\\_%" in sql  # segmento "_" -> %\\_%
    assert "%\\\\%" in sql  # segmento "\\" -> %\\\\%
    assert "ESCAPE '\\'" in sql


def test_consolidated_segment_is_excluded(db):
    # Superviviente: el agregado "consolidated" NO es un segmento editorial.
    company = _company(db)
    _segment_fact(db, company.id, "consolidated")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="On a consolidated basis revenue grew")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["segments"] == []
    assert payload["segments_without_note"] == []


def test_driver_key_underscore_is_literal_not_wildcard(db):
    # Superviviente: driver_key LIKE 'segment\_%' con barra exacta. Sin
    # escape, el _ casaria cualquier carácter y colaria 'segmentx_*'.
    company = _company(db)
    from app.models.entities import FundamentalModelVersion

    version = FundamentalModelVersion(
        company_id=company.id,
        tenant_id=db.info.get("tenant_id"),
        version=1,
        engine_version="test",
        algorithm_version="test",
        framework_key="dcf",
        horizon_years=10,
        status="ok",
        publishable=True,
        input_fingerprint="input-ghost",
        forecast_fingerprint="forecast",
        market_snapshot_fingerprint="market",
        valuation_snapshot_fingerprint="valuation",
    )
    db.add(version)
    db.flush()
    db.add(
        FundamentalDriver(
            tenant_id=db.info.get("tenant_id"),
            model_version_id=version.id,
            company_id=company.id,
            driver_key="segmentx_ghost_revenue",
            driver_type="revenue",
            status="measured",
            segment="ghost",
        )
    )
    db.commit()
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="The ghost segment is real")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["segments"] == []
    assert payload["segments_without_note"] == []


def test_other_company_claim_does_not_enter_same_tenant(db):
    # Superviviente: Claim.company_id == company.id. Dos empresas del mismo
    # tenant: la claim de la otra NO entra en la nota de esta.
    company = _company(db)
    other = _company(db, ticker="SEGB")
    _segment_fact(db, company.id, "launch")
    other_claim = _claim(db, other.id, "Claim de la otra empresa")
    _evidence(db, other_claim.id, quote="The launch segment is durable")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["segments"] == []
    assert payload["segments_without_note"] == ["launch"]


def test_superseded_thesis_claims_do_not_generate_notes(db):
    # Solo claims VIVAS (version vigente o sin tesis, regla live_claims).
    # Mutante: quitar el filtro de version -> rojo.
    company = _company(db)
    _segment_fact(db, company.id, "launch")
    old = _thesis_version(db, company.id, version=1, status="superseded")
    _thesis_version(db, company.id, version=2, status="published")
    stale = _claim_of_version(db, company.id, "Claim vieja", old.id)
    _evidence(db, stale.id, quote="The launch moat is intact")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["segments"] == []
    assert payload["segments_without_note"] == ["launch"]


def test_current_version_and_unattached_claims_do_generate_notes(db):
    company = _company(db)
    _segment_fact(db, company.id, "launch")
    current = _thesis_version(db, company.id, version=2, status="published")
    live = _claim_of_version(db, company.id, "Claim vigente", current.id)
    _evidence(db, live.id, quote="The launch moat is intact")
    loose = _claim(db, company.id, "Claim suelta")
    _evidence(db, loose.id, quote="launch renewals stayed high")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert len(payload["segments"]) == 1
    statements = sorted(m["statement"] for m in payload["segments"][0]["mentions"])
    assert statements == ["Claim suelta", "Claim vigente"]


def test_fixed_query_cap_with_six_segments(db):
    # Anti N+1: 1 (segmentos) + 1 (version vigente) + 1 (menciones) +
    # 1 (documentos IN), independientemente del numero de segmentos.
    from sqlalchemy import event

    company = _company(db)
    doc = _document(db)
    claim = _claim(db, company.id, "x")
    for i in range(6):
        _segment_fact(db, company.id, f"seg{i}")
        _evidence(db, claim.id, quote=f"The seg{i} segment grew", document_id=doc.id)
    statements = []
    engine = db.get_bind()

    def _count(_conn, _cursor, sql, _params, _ctx, _many, /):
        statements.append(sql)

    event.listen(engine, "before_cursor_execute", _count)
    try:
        payload = MoatSegmentNotesService().segment_notes(db, company)
    finally:
        event.remove(engine, "before_cursor_execute", _count)
    selects = [sql for sql in statements if sql.lstrip().upper().startswith("SELECT")]
    assert len(payload["segments"]) == 6
    # 4 del servicio + 1 de refresco del company (expire_on_commit). Tope fijo:
    # no crece con el numero de segmentos (6 aqui).
    assert len(selects) <= 5
