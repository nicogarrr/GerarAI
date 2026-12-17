"""Lanzador aislado del puente tesis->gates (lo invoca test_thesis_gates_bridge).

Regla de oro: el bloqueo de egress se instala ANTES de cualquier import de
app y antes de sembrar o generar nada; hay pruebas de bloqueo registradas
antes de importar app y después de generar. El pytest lo ejecuta como
subproceso (y con `unshare -rn` cuando el sistema lo permite, aislamiento
de red de sistema operativo adicional). Escribe un JSON con las pruebas de
aislamiento y la salida del pipeline en la ruta dada como argv[1].

Sin proveedor LLM, sin cuenta, sin red, sin escritura fuera del SQLite
efímero en memoria y el fichero JSON de salida.
"""

import json
import socket
import sys


def _blocked(*args, **kwargs):
    raise AssertionError("egress bloqueado (puente tesis->gates)")


socket.socket.connect = _blocked
socket.socket.connect_ex = _blocked
socket.create_connection = _blocked
socket.getaddrinfo = _blocked


def _egress_proof(when: str) -> dict:
    """Intenta TCP y DNS de verdad: deben fallar por el guard instalado."""
    proof = {"when": when}
    try:
        socket.create_connection(("127.0.0.1", 9), timeout=0.1)
        proof["tcp"] = "SIN_BLOQUEO"
    except AssertionError as exc:
        proof["tcp"] = f"bloqueado: {exc}"
    except OSError as exc:  # sin red de verdad (netns): también vale como evidencia
        proof["tcp"] = f"sin red: {type(exc).__name__}"
    try:
        socket.getaddrinfo("example.com", 443)
        proof["dns"] = "SIN_BLOQUEO"
    except AssertionError as exc:
        proof["dns"] = f"bloqueado: {exc}"
    except OSError as exc:
        proof["dns"] = f"sin red: {type(exc).__name__}"
    return proof


PROOFS = [_egress_proof("antes-de-imports")]

# ---------------------------------------------------------------------------
# A partir de aquí, imports de app: ya bajo el guard.
# ---------------------------------------------------------------------------
from datetime import date  # noqa: E402
from decimal import Decimal  # noqa: E402
from pathlib import Path  # noqa: E402

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.core.database  # noqa: E402, F401  (registra el filtro por tenant)
import app.models  # noqa: E402, F401
from app.models.entities import (  # noqa: E402
    Base,
    Claim,
    ClaimEvidence,
    Company,
    Document,
    FinancialFact,
    MarketPrice,
    SourceAudit,
    Tenant,
    ThesisVersion,
)
import app.services.thesis_service as thesis_service_module  # noqa: E402
from app.services.thesis_service import ThesisService  # noqa: E402

# Doble determinista SOLO de la recuperación RAG/biblioteca: aun con
# stored_evidence_only, retrieve_thesis_context pasa por el embedder de RAG
# (sentence-transformers, que esperaría descarga de modelo = egress). Se
# sustituye por contexto vacío, como hacen los tests de rama del propio repo.
# Lo que NO se prueba así: el enriquecimiento RAG de la tesis (recuperación
# de biblioteca). Lo que SÍ: recolección almacenada, modelo, valoración,
# claims, auditor de fuentes, memo y persistencia, todo real.
thesis_service_module.retrieve_thesis_context = lambda db, company, diagnostics=None: []

FIXTURE_PATH = (
    Path(__file__).resolve().parent
    / "release_thesis_matrix"
    / "fixtures"
    / "us_publicable_same_currency.json"
)
FIXTURE = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
TICKER = FIXTURE["company"]["ticker"]
FILED = date(2026, 2, 15)


def _seed_world(db: Session) -> Company:
    tenant = Tenant(external_id="bridge", name="bridge", metadata_={})
    db.add(tenant)
    db.commit()
    db.info["tenant_id"] = db.scalar(select(Tenant)).id
    raw = FIXTURE["company"]
    company = Company(
        ticker=raw["ticker"],
        name=raw["name"],
        exchange=raw["exchange"],
        currency=raw["currency"],
        sector="Industrials",
        industry="Distribution",
        company_type="standard",
        valuation_model="standard_dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    document = Document(
        company_id=company.id,
        title=f"{raw['ticker']} 10-K FY2025",
        source_type="SEC",
        source_url="https://sec.gov/Archives/edgar/data/0/bridge-10k-2025.htm",
    )
    db.add(document)
    db.commit()
    has_filed = "filed" in FinancialFact.__table__.columns
    for fact in FIXTURE["facts"]:
        kwargs = dict(
            company_id=company.id,
            metric=fact["metric"],
            value=Decimal(fact["value"]),
            unit=fact.get("unit"),
            period=fact.get("period"),
            fiscal_year=2025,
            fiscal_quarter="FY",
            source_type="SEC",
            source_id=document.id,
            accession_number="0000000000-25-000001",
        )
        if has_filed:
            kwargs["filed"] = FILED
        db.add(FinancialFact(**kwargs))
    price = FIXTURE["price"]
    close = Decimal(price["close"])
    db.add(
        MarketPrice(
            company_id=company.id,
            date=date.fromisoformat(price["date"]),
            open=close,
            high=close,
            low=close,
            close=close,
            source="matrix",
            quote_currency=price["quote_currency"],
        )
    )
    db.commit()
    return company


def main() -> int:
    out_path = Path(sys.argv[1])
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        company = _seed_world(db)
        thesis = ThesisService().generate(db, TICKER, stored_evidence_only=True)
        audit = db.scalar(select(SourceAudit).where(SourceAudit.thesis_version_id == thesis.id))
        claims = db.scalars(select(Claim).where(Claim.company_id == company.id)).all()
        output = {
            "rag_context_double": "retrieve_thesis_context sustituido por lista vacía (sin embedder ni descarga)",
            "status": thesis.status,
            "base_value": float(thesis.base_value),
            "scenario_probabilities": dict(thesis.scenario_probabilities or {}),
            "narrative_sections": list(thesis.narrative_sections or []),
            "valuation_basis": dict(thesis.valuation_basis or {}),
            "audit": {
                "passed": audit.passed,
                "unsupported_claims": list(audit.unsupported_claims),
                "required_fixes": list(audit.required_fixes),
                "data_conflicts": list(audit.data_conflicts),
            },
            "claims": [
                {
                    "statement": claim.statement,
                    "metadata": dict(claim.metadata_ or {}),
                    "evidence": [
                        {
                            "id": ev.id,
                            "source_url": ev.source_url,
                            "source_tier": ev.source_tier,
                            "metadata": dict(ev.metadata_ or {}),
                        }
                        for ev in db.scalars(
                            select(ClaimEvidence).where(ClaimEvidence.claim_id == claim.id)
                        )
                    ],
                }
                for claim in claims
            ],
        }
    engine.dispose()
    PROOFS.append(_egress_proof("tras-generar"))
    out_path.write_text(
        json.dumps({"egress_proofs": PROOFS, "output": output}, ensure_ascii=False),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
