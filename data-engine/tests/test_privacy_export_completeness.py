"""El export RGPD no puede quedarse atras en silencio.

Toda tabla con ``tenant_id`` debe estar clasificada: o viaja en el export o
esta excluida con motivo escrito. Una tabla nueva sin clasificar rompe este
test, no el derecho de portabilidad del usuario. El borrado de cuenta purga
todas las tablas de tenant con independencia de esta clasificacion.
"""

import json

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    CalendarFeedToken,
    DcaAlertSettings,
    EmailPreference,
    IBKRConnection,
    Tenant,
    ThesisInvestorFollow,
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
        db.add(DcaAlertSettings(tenant_id=other.id, up_min_level=4, down_max_level=4))
        db.flush()
        db.info["tenant_id"] = tenant.id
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
    dumped = json.dumps(data)
    for forbidden in ("cipher-do-not-export", "h" * 64, "other-user", "token_hash",
                      "followed_user_id", "followed_tenant_id"):
        assert forbidden not in dumped
