"""#6300 (solo tests): los fallbacks IR/SEC de ThesisService._catalysts leen documentos de
otros tenants con el filtro de tenant REAL activo (sin explicit_scope_only), y solo del
source_type declarado."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import Company, Document, Tenant
from app.models.entities import Base
from app.services import official_catalysts
from app.services.thesis_service import ThesisService

TODAY = date.today()
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]


def _long(day: date) -> str:
    return f"{MONTHS[day.month - 1]} {day.day}, {day.year}"


def _at(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 12, 0, tzinfo=UTC)


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(official_catalysts, "catalysts_for", lambda _db, _company: [])
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        t1, t2 = Tenant(external_id="t1", name="mine"), Tenant(external_id="t2", name="other")
        setup.add_all([t1, t2])
        mine = Company(
            ticker="XTN", name="Xtn Inc", exchange="NASDAQ", currency="USD", sector="Tech",
            industry="Software", company_type="mature", valuation_model="dcf",
            special_sources=[], special_risks=[], factor_tags=[],
        )
        setup.add(mine)
        other_company = Company(
            ticker="OTC", name="Otc Inc", exchange="NASDAQ", currency="USD", sector="Tech",
            industry="Software", company_type="mature", valuation_model="dcf",
            special_sources=[], special_risks=[], factor_tags=[],
        )
        setup.add(other_company)
        setup.commit()
        ids = {"t1": t1.id, "t2": t2.id, "company": mine.id, "other_company": other_company.id}

    sessions: list[Session] = []

    def session_for(tenant_id: int) -> Session:
        session = Session(engine, expire_on_commit=False)
        session.info["tenant_id"] = tenant_id
        sessions.append(session)
        return session

    class World:
        def __init__(self):
            self.ids = ids
            self.me = session_for(ids["t1"])
            self.other = session_for(ids["t2"])
            self.company = self.me.get(Company, ids["company"])

        def add_doc(self, session: Session, title, source_type, *, published=None, url=None, company_id=None):
            session.add(Document(
                company_id=company_id or ids["company"], title=title, source_type=source_type,
                source_url=url, published_at=published,
            ))
            session.commit()

        def catalysts(self) -> list[dict]:
            return ThesisService()._catalysts({}, db=self.me, company=self.company)

    yield World()
    for session in sessions:
        session.close()
    engine.dispose()


def _only(catalysts: list[dict], source: str) -> list[dict]:
    return [c for c in catalysts if c.get("source") == source]


# ---------------------------------------------------------------- scope sanity


def test_tenant_scope_is_really_active_in_this_setup(world):
    """Sin include_all_tenants el tenant 1 NO ve documentos del tenant 2."""
    world.add_doc(world.other, "Resultados", "IR")
    assert world.me.query(Document).count() == 0
    assert world.other.query(Document).count() == 1


# ---------------------------------------------------------------- IR


def test_ir_announcement_from_another_tenant_is_used(world):
    day = TODAY + timedelta(days=30)
    world.add_doc(world.other, f"Xtn announces results on {_long(day)}", "IR",
                  url="https://ir.example/xtn-q3")
    found = _only(world.catalysts(), "ir_announcement")
    assert len(found) == 1
    assert found[0]["date"] == day.isoformat()
    assert found[0]["url"] == "https://ir.example/xtn-q3"
    assert found[0]["basis"].startswith("Xtn announces results")


def test_ir_announcement_of_own_tenant_is_still_used(world):
    day = TODAY + timedelta(days=40)
    world.add_doc(world.me, f"Xtn announces earnings on {_long(day)}", "IR")
    assert [c["date"] for c in _only(world.catalysts(), "ir_announcement")] == [day.isoformat()]


def test_ir_ignores_other_source_types_even_with_a_matching_title_and_earlier_date(world):
    good = TODAY + timedelta(days=60)
    early = TODAY + timedelta(days=20)
    world.add_doc(world.other, f"Xtn announces results on {_long(good)}", "IR", url="https://ir.example/ok")
    for source_type in ("manual_upload", "SEC", "user", "news", "ir"):
        world.add_doc(world.other, f"Xtn announces results on {_long(early)}", source_type,
                      url=f"https://evil.example/{source_type}")
    found = _only(world.catalysts(), "ir_announcement")
    assert [c["date"] for c in found] == [good.isoformat()]
    assert found[0]["url"] == "https://ir.example/ok"


def test_ir_only_other_source_types_gives_no_ir_catalyst(world):
    day = TODAY + timedelta(days=25)
    world.add_doc(world.other, f"Xtn announces results on {_long(day)}", "manual_upload")
    world.add_doc(world.me, f"Xtn announces results on {_long(day)}", "SEC")
    assert _only(world.catalysts(), "ir_announcement") == []


def test_ir_documents_of_another_company_or_without_matching_title_are_ignored(world):
    day = TODAY + timedelta(days=25)
    world.add_doc(world.other, f"Otc announces results on {_long(day)}", "IR",
                  company_id=world.ids["other_company"])
    world.add_doc(world.other, f"Xtn hires a new CFO on {_long(day)}", "IR")
    assert _only(world.catalysts(), "ir_announcement") == []


# ---------------------------------------------------------------- SEC


def test_sec_cadence_from_another_tenant_is_used(world):
    latest = TODAY - timedelta(days=30)
    world.add_doc(world.other, "10-Q quarterly report", "SEC", published=_at(latest))
    found = _only(world.catalysts(), "sec_filing_cadence")
    assert len(found) == 1
    assert found[0]["date"] == (latest + timedelta(days=90)).isoformat()
    assert found[0]["estimated"] is True


def test_sec_cadence_of_own_tenant_is_still_used(world):
    latest = TODAY - timedelta(days=45)
    world.add_doc(world.me, "10-K annual report", "SEC", published=_at(latest))
    found = _only(world.catalysts(), "sec_filing_cadence")
    assert [c["date"] for c in found] == [(latest + timedelta(days=90)).isoformat()]


def test_sec_ignores_other_source_types_with_a_later_10q_title(world):
    real = TODAY - timedelta(days=30)
    later = TODAY - timedelta(days=5)
    world.add_doc(world.other, "10-Q quarterly report", "SEC", published=_at(real))
    for source_type in ("manual_upload", "IR", "user", "sec"):
        world.add_doc(world.other, "10-Q fake", source_type, published=_at(later))
    found = _only(world.catalysts(), "sec_filing_cadence")
    assert [c["date"] for c in found] == [(real + timedelta(days=90)).isoformat()]


def test_sec_only_other_source_types_gives_no_cadence(world):
    world.add_doc(world.other, "10-Q quarterly report", "manual_upload",
                  published=_at(TODAY - timedelta(days=30)))
    assert _only(world.catalysts(), "sec_filing_cadence") == []


def test_sec_ignores_other_titles_company_and_missing_dates(world):
    world.add_doc(world.other, "8-K current report", "SEC", published=_at(TODAY - timedelta(days=10)))
    world.add_doc(world.other, "10-Q without date", "SEC", published=None)
    world.add_doc(world.other, "10-Q other company", "SEC", published=_at(TODAY - timedelta(days=10)),
                  company_id=world.ids["other_company"])
    assert _only(world.catalysts(), "sec_filing_cadence") == []


def test_ir_announced_date_window_is_after_today_and_up_to_400_days(world):
    for offset in (0, 401, 800):
        world.add_doc(world.other, f"Xtn announces results on {_long(TODAY + timedelta(days=offset))}", "IR")
    assert _only(world.catalysts(), "ir_announcement") == []
    far = TODAY + timedelta(days=400)
    world.add_doc(world.other, f"Xtn announces results on {_long(far)}", "IR")
    assert [c["date"] for c in _only(world.catalysts(), "ir_announcement")] == [far.isoformat()]
    soon = TODAY + timedelta(days=1)
    world.add_doc(world.other, f"Xtn announces results on {_long(soon)}", "IR")
    assert [c["date"] for c in _only(world.catalysts(), "ir_announcement")] == [soon.isoformat()]
