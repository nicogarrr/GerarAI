"""El export RGPD no puede quedarse atras en silencio.

Toda tabla con ``tenant_id`` debe estar clasificada: o viaja en el export o
esta excluida con motivo escrito. Una tabla nueva sin clasificar rompe este
test, no el derecho de portabilidad del usuario. El borrado de cuenta purga
todas las tablas de tenant con independencia de esta clasificacion.
"""

import json
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    CalendarFeedToken,
    Company,
    DcaAlertSettings,
    EmailPreference,
    IBKRConnection,
    RecommendationSnapshot,
    TelegramPreference,
    Tenant,
    ThesisInvestorFollow,
    ThesisOfficialFactSnapshot,
    ThesisVersion,
    ThesisWatchEvent,
    ThesisWatchItem,
    UserEmailBinding,
)
from app.services.privacy_service import (
    EXPORT_EXCLUDED_TABLES,
    EXPORT_TABLES,
    PrivacyService,
)


def _tenant_tables() -> set[str]:
    return {
        table.name
        for table in Base.metadata.sorted_tables
        if "tenant_id" in table.columns and table.name != "tenants"
    }


def test_every_tenant_table_is_exported_or_excluded_with_reason():
    exported = {model.__tablename__ for _, model in EXPORT_TABLES}
    unclassified = _tenant_tables() - exported - set(EXPORT_EXCLUDED_TABLES)
    assert unclassified == set(), (
        f"Tablas de tenant sin clasificar para el export RGPD: {sorted(unclassified)}. "
        "Anadelas a EXPORT_TABLES o a EXPORT_EXCLUDED_TABLES con motivo."
    )


def test_exclusions_do_not_overlap_export_and_have_reasons():
    exported = {model.__tablename__ for _, model in EXPORT_TABLES}
    assert exported.isdisjoint(EXPORT_EXCLUDED_TABLES)
    assert all(reason.strip() for reason in EXPORT_EXCLUDED_TABLES.values())
    # Sin exclusiones huerfanas de tablas que ya no existen.
    assert set(EXPORT_EXCLUDED_TABLES) <= _tenant_tables()


def test_settings_and_consents_travel_without_secrets_or_other_users(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(PrivacyService, "_audit", lambda *a, **kw: None)
    with Session(engine) as db:
        tenant = Tenant(external_id="export-settings", name="Tenant")
        other = Tenant(external_id="export-other", name="Other")
        db.add_all([tenant, other])
        db.flush()
        # Fila de otro tenant (se inserta en su contexto): nunca debe viajar.
        db.info["tenant_id"] = other.id
        db.add_all(
            [
                RecommendationSnapshot(
                    tenant_id=other.id, company_id=1, ticker="OTRA",
                    snapshot_date=date(2026, 12, 13),
                    verdict="evitar",
                ),
                DcaAlertSettings(tenant_id=other.id, up_min_level=4, down_max_level=4),
                TelegramPreference(
                    tenant_id=other.id, user_id="other-user",
                    quiet_start="03:00", quiet_end="04:00",
                ),
            ]
        )
        db.flush()
        db.info["tenant_id"] = tenant.id
        company = Company(
            ticker="ACME", name="Acme", exchange="NASDAQ",
            company_type="standard", valuation_model="standard_dcf",
        )
        db.add(company)
        db.flush()
        version = ThesisVersion(
            tenant_id=tenant.id, company_id=company.id,
            thesis_markdown="tesis", executive_summary="resumen",
        )
        db.add(version)
        db.flush()
        watch_item = ThesisWatchItem(
            tenant_id=tenant.id, company_id=company.id,
            thesis_version_id=version.id, watch_key="hito-1",
            label="Primer lanzamiento", state="en_curso",
        )
        db.add(watch_item)
        db.flush()
        db.add(
            RecommendationSnapshot(
                tenant_id=tenant.id, company_id=company.id, ticker="ACME",
                snapshot_date=date(2026, 12, 14),
                verdict="estudiar", score=80,
            )
        )
        db.add(
            ThesisWatchEvent(
                tenant_id=tenant.id, company_id=company.id,
                watch_item_id=watch_item.id, evidence_identity="ev-1",
                quote="cita exacta", decision="mantener",
            )
        )
        db.add_all(
            [
                DcaAlertSettings(tenant_id=tenant.id, up_min_level=2, down_max_level=1),
                EmailPreference(
                    tenant_id=tenant.id, user_id="u1", event_type="price_alert",
                    enabled=True,
                ),
                UserEmailBinding(
                    tenant_id=tenant.id, user_id="u1", address="u1@example.com"
                ),
                CalendarFeedToken(tenant_id=tenant.id, token_hash="h" * 64),
                IBKRConnection(
                    tenant_id=tenant.id, token_ciphertext="cipher-do-not-export",
                    query_id="q1", account_id="U123",
                ),
                ThesisInvestorFollow(
                    tenant_id=tenant.id, user_id="u1",
                    followed_tenant_id=other.id, followed_user_id="other-user",
                ),
                TelegramPreference(
                    tenant_id=tenant.id, user_id="u1",
                    quiet_start="23:00", quiet_end="08:00",
                    timezone="Europe/Madrid", max_per_hour=5,
                ),
            ]
        )
        db.flush()
        data = PrivacyService().export_account(db)

    assert data["schema_version"] == 3
    assert data["dca_alert_settings"] == [
        {"id": data["dca_alert_settings"][0]["id"], "up_min_level": 2,
         "down_max_level": 1,
         "created_at": data["dca_alert_settings"][0]["created_at"],
         "updated_at": data["dca_alert_settings"][0]["updated_at"]}
    ]
    assert data["email_preferences"][0]["event_type"] == "price_alert"
    assert data["user_email_bindings"][0]["address"] == "u1@example.com"
    assert data["calendar_feed_tokens"][0]["scope"] == "followed"
    assert data["ibkr_connections"][0]["account_id"] == "U123"
    # Preferencias de Telegram y seguimiento de hitos: ajustes y decisiones
    # del titular, viajan; la fila de otro tenant (03:00) no.
    assert len(data["telegram_preferences"]) == 1
    assert data["telegram_preferences"][0]["quiet_start"] == "23:00"
    assert data["telegram_preferences"][0]["max_per_hour"] == 5
    assert data["thesis_watch_items"][0]["watch_key"] == "hito-1"
    assert data["thesis_watch_items"][0]["state"] == "en_curso"
    assert data["thesis_watch_events"][0]["decision"] == "mantener"
    # Foto congelada de la recomendacion (0182): historico no recalculable
    # del titular; la del otro tenant (OTRA) nunca viaja.
    assert [row["ticker"] for row in data["recommendation_snapshots"]] == ["ACME"]
    assert data["recommendation_snapshots"][0]["verdict"] == "estudiar"
    dumped = json.dumps(data)
    for forbidden in ("cipher-do-not-export", "h" * 64, "other-user", "token_hash",
                      "followed_user_id", "followed_tenant_id", "03:00"):
        assert forbidden not in dumped


def test_exports_frozen_official_facts_for_the_owners_thesis_only(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(PrivacyService, "_audit", lambda *a, **kw: None)
    with Session(engine) as db:
        own = Tenant(external_id="snapshot-export-own", name="Own")
        other = Tenant(external_id="snapshot-export-other", name="Other")
        company = Company(ticker="FCT", name="Fixture", exchange="NASDAQ",
                          company_type="standard", valuation_model="standard_dcf")
        db.add_all([own, other, company])
        db.flush()
        versions = {}
        for owner, value in [(own, 123), (other, 456)]:
            db.info["tenant_id"] = owner.id
            version = ThesisVersion(tenant_id=owner.id, company_id=company.id,
                                    thesis_markdown="fixture", executive_summary="fixture")
            db.add(version)
            db.flush()
            versions[owner.id] = version.id
            db.add(ThesisOfficialFactSnapshot(
                tenant_id=owner.id, thesis_version_id=version.id, company_id=company.id,
                metric="revenue", period="2025-12-31:FY", unit="USD", value=value,
                source_type="SEC", filed=date(2026, 2, 10),
            ))
            db.flush()
        db.info["tenant_id"] = own.id
        data = PrivacyService().export_account(db)
        rows = data["thesis_official_fact_snapshots"]
        assert [(row["thesis_version_id"], row["value"], row["filed"]) for row in rows] == [
            (versions[own.id], 123.0, "2026-02-10"),
        ]
        assert "tenant_id" not in rows[0]
    engine.dispose()
