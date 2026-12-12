"""Ranking cross-empresa de foso: solo lectura sobre ``moat_assessments``.

Regla de veracidad heredada de ``moat_framework``: una empresa sin categorias
evaluadas aparece en la seccion ``not_evaluable`` con su motivo, NUNCA con un
0 (un 0 sin evidencia es ausencia de dato vestida de veredicto). El agregado
por empresa reutiliza ``aggregate_strength``: media ponderada por confianza
solo sobre categorias en ``EVALUATED_CATEGORY_STATUSES``.

Empresas sin ninguna fila en ``moat_assessments`` no entran: no hay corrida
de foso que clasificar. Cada fila expone las versiones de politica vistas en
el trace para que el consumidor no lea el agregado como "nota oficial".
"""

from __future__ import annotations

import csv
import io

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.csv_safe import csv_safe_cell
from app.core.tenancy import tenant_filters
from app.models.entities import Company, MoatAssessment
from app.services.moat_profile import MARKET_STRUCTURE_LABELS, market_structure
from app.valuation.moat_framework import (
    EVALUATED_CATEGORY_STATUSES,
    SCORE_VERSION,
    CategoryScore,
    aggregate_strength,
)

RANKING_METHOD = "MOAT_RANKING_V1"

RANKING_BASIS = (
    "Agregado por empresa = media ponderada por confianza (aggregate_strength, "
    "MOAT_EVIDENCE_V2) solo sobre categorias con evidencia evaluable persistida "
    "en moat_assessments. Las empresas sin ninguna categoria evaluable van a la "
    "seccion not_evaluable con el motivo; nunca reciben un 0."
)

NOT_EVALUABLE_REASON = (
    "Sin categorias con evidencia evaluable persistida; un 0 aqui seria ausencia de dato, no veredicto."
)

STALE_POLICY_REASON = (
    "Solo hay valoraciones de una política antigua: cuentan como histórico "
    "(categorías valoradas y versiones) pero el agregado no mezcla políticas; "
    "hace falta una reevaluación con la política vigente."
)


def _row_score_version(assessment: MoatAssessment) -> str:
    trace = assessment.assessment_trace or {}
    method = trace.get("method")
    return method if isinstance(method, str) and method else "unknown"


def _csv_rows(payload: dict) -> str:
    """Mismo contenido que el JSON, una linea por empresa y seccion."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "section",
            "ticker",
            "name",
            "sector",
            "country",
            "aggregate",
            "evaluated_categories",
            "assessed_categories",
            "market_structure",
            "score_versions",
        ]
    )
    for entry in payload["evaluated"]:
        # Nombre/sector vienen de proveedores: escape anti formula-injection.
        writer.writerow(csv_safe_cell(cell) for cell in [
            "evaluated",
            entry["ticker"],
            entry["name"],
            entry["sector"],
            entry["country"] or "",
            entry["aggregate"],
            entry["evaluated_categories"],
            entry["assessed_categories"],
            entry["market_structure"]["structure"],
            "|".join(entry["score_versions"]),
        ])
    for entry in payload["not_evaluable"]:
        writer.writerow(csv_safe_cell(cell) for cell in [
            "not_evaluable",
            entry["ticker"],
            entry["name"],
            entry["sector"],
            entry["country"] or "",
            "",
            0,
            entry["assessed_categories"],
            entry["market_structure"]["structure"],
            "|".join(entry["score_versions"]),
        ])
    return buffer.getvalue()


def ranking_statement(db: Session, sector: str | None = None):
    """Select del ranking con el predicado de tenant EXPLICITO.

    El loader criteria de app/core/database.py acota los ORM selects como
    segunda capa, pero la defensa en profundidad exige que ESTA consulta
    lleve su propio predicado: si el criteria se pierde (refactor del hook,
    include_all_tenants mal puesto, bump de SQLAlchemy), el filtro explicito
    es la unica barrera. El test de cableado compila este statement y exige
    el predicado de tenant: quitarlo aqui tumbra ese test aunque el criteria
    salve el comportamiento en integration.
    """
    stmt = (
        select(MoatAssessment, Company)
        .join(Company, Company.id == MoatAssessment.company_id)
        .where(*tenant_filters(db, MoatAssessment))
    )
    if sector:
        stmt = stmt.where(Company.sector == sector)
    return stmt


class MoatRankingService:
    def ranking(
        self,
        db: Session,
        *,
        sector: str | None = None,
        min_confidence: float | None = None,
    ) -> dict:
        stmt = ranking_statement(db, sector)
        rows = db.execute(stmt).all()

        by_company: dict[int, list] = {}
        companies: dict[int, Company] = {}
        for assessment, company in rows:
            by_company.setdefault(company.id, []).append(assessment)
            companies[company.id] = company

        evaluated: list[dict] = []
        not_evaluable: list[dict] = []
        for company_id, assessments in by_company.items():
            company = companies[company_id]
            categories: list[CategoryScore] = []
            versions = set()
            for assessment in assessments:
                versions.add(_row_score_version(assessment))
                if assessment.status not in EVALUATED_CATEGORY_STATUSES:
                    continue
                if assessment.strength is None:
                    continue
                # Misma regla que MoatService.read(): solo agrega la política
                # vigente. Las filas antiguas cuentan en assessed_categories y
                # score_versions, pero NO en el agregado.
                if _row_score_version(assessment) != SCORE_VERSION:
                    continue
                if min_confidence is not None and float(assessment.confidence) < min_confidence:
                    continue
                categories.append(
                    CategoryScore(
                        type=assessment.moat_type,
                        status=assessment.status,
                        strength=assessment.strength,
                        trend=assessment.trend,
                        persistence=assessment.persistence,
                        confidence=float(assessment.confidence),
                    )
                )
            structure, _structure_basis = market_structure(company)
            entry = {
                "ticker": company.ticker,
                "name": company.name,
                "sector": company.sector,
                "country": company.domicile_country,
                "market_structure": {
                    "structure": structure,
                    "label": MARKET_STRUCTURE_LABELS[structure],
                },
                "assessed_categories": len(assessments),
                "score_versions": sorted(versions),
                "current_policy_only": versions == {SCORE_VERSION},
            }
            if not categories:
                if versions and SCORE_VERSION not in versions:
                    entry["reason"] = STALE_POLICY_REASON
                else:
                    entry["reason"] = NOT_EVALUABLE_REASON
                not_evaluable.append(entry)
                continue
            aggregate = aggregate_strength(categories)
            entry["evaluated_categories"] = len(categories)
            entry["aggregate"] = aggregate
            evaluated.append(entry)

        # Orden declarado: agregado desc; desempate por mas categorias
        # evaluadas y luego ticker alfabetico (estable, sin azar).
        evaluated.sort(key=lambda item: (-item["aggregate"], -item["evaluated_categories"], item["ticker"]))
        not_evaluable.sort(key=lambda item: item["ticker"])
        return {
            "method": RANKING_METHOD,
            "basis": RANKING_BASIS,
            "filters": {"sector": sector, "min_confidence": min_confidence},
            "evaluated": evaluated,
            "not_evaluable": not_evaluable,
        }

    def ranking_csv(self, payload: dict) -> str:
        return _csv_rows(payload)
