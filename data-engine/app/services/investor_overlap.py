"""Solape derivado por CUSIP exacto, sin emparejar emisores por nombre."""
from __future__ import annotations

import re

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Company, Position
from app.models.entities import InstrumentReference
from app.services.instrument_reference import (
    normalize_ticker,
    reference_ticker_candidates,
    same_share_class_ticker,
    share_class_key,
)
from app.services.investors import INVESTORS, _latest_view, _manager, _value_usd, most_bought
from app.services.manager_holding_ingestion_service import public_coverage, verification_status


def _isin_cusip(isin: str | None) -> str | None:
    value = isin or ""
    if not re.fullmatch(r"(?:US|CA)[A-Z0-9]{9}\d", value):
        return None
    digits = "".join(str(ord(c) - 55) if c.isalpha() else c for c in value)
    checksum = sum((n * 2 // 10 + n * 2 % 10) if i % 2 else n
                   for i, n in enumerate(map(int, reversed(digits))))
    return value[2:11] if checksum % 10 == 0 else None


def _cusip(company: Company, reference: InstrumentReference | None) -> tuple[str | None, str | None]:
    own = _isin_cusip(company.isin)
    ref_cusip = reference.cusip if reference and reference.cusip else None
    ref_isin = reference.isin if reference and reference.isin else None
    # La referencia puede nombrar la misma clase con otro separador
    # (BRK-B en el seed, BRK.B en el master): misma seguridad. La clase
    # contraria (BRK-A para BRK.B) sigue siendo conflicto, nunca un alias.
    if reference and not same_share_class_ticker(reference.ticker_normalized, company.ticker):
        return None, "Identidad en conflicto: la referencia no corresponde al ticker."
    if company.isin and ref_isin and company.isin != ref_isin:
        return None, "Identidad en conflicto: los ISIN registrados no coinciden."
    if ref_cusip and not re.fullmatch(r"[A-Z0-9*@#]{9}", ref_cusip):
        return None, "Referencia CUSIP inválida."
    derived_ref = _isin_cusip(ref_isin)
    if ref_cusip and derived_ref and ref_cusip != derived_ref:
        return None, "Identidad en conflicto: CUSIP e ISIN de la referencia."
    if own and ref_cusip and own != ref_cusip:
        return None, "Identidad en conflicto: CUSIP de referencia e ISIN de cartera."
    if own:
        return own, "CUSIP derivado del ISIN registrado"
    if company.isin:
        # Un identificador mal formado o no derivable no permite usar un ticker como sustituto.
        return None, "ISIN registrado sin CUSIP derivable verificado."
    if ref_isin and derived_ref is None:
        return None, "ISIN de referencia sin CUSIP derivable verificado."
    if reference and ref_cusip:
        return ref_cusip, f"Referencia {reference.source} · {reference.as_of.isoformat()}"
    if reference and derived_ref:
        # La referencia trae ISIN pero no CUSIP (frecuente en el seed): el
        # CUSIP US/CA es el nucleo del ISIN, derivado y con checksum, no
        # inventado. Antes se caia a sin_identificador con el ISIN delante.
        return derived_ref, f"CUSIP derivado del ISIN de referencia {reference.source} · {reference.as_of.isoformat()}"
    return None, None


def _class_letter(ticker: str) -> str | None:
    key = share_class_key(ticker)
    return key[1] if key else None


def _sibling_bases(ticker: str) -> list[str]:
    """Bases cuyas clases hermanas hay que contrastar para este ticker.

    BRK.B -> [BRK] (hermana BRK.A); HEI -> [HEI] (hermana HEI.A: la
    ordinaria sin letra y la clase A son seguridades distintas); SAN.MC
    -> [] (sufijo de bolsa, no clase).
    """
    key = share_class_key(ticker)
    if key:
        return [key[0]]
    normalized = (ticker or "").strip().upper()
    return [normalized] if re.fullmatch(r"[A-Z0-9]{1,5}", normalized) else []


def _choose_reference(
    ticker: str, refs_by_ticker: dict[str, InstrumentReference]
) -> tuple[InstrumentReference | None, str | None]:
    """Referencia de la misma clase entre las formas candidatas.

    Exacta/canonical manda, pero si dos formas de la misma clase declaran
    CUSIP o ISIN distintos, la identidad esta en conflicto: no se elige
    una en silencio para atribuir tenencias 13F.
    """
    present = [refs_by_ticker[c] for c in reference_ticker_candidates(ticker)
               if c in refs_by_ticker]
    if not present:
        return None, None
    cusips = {r.cusip.strip().upper() for r in present if r.cusip and r.cusip.strip()}
    isins = {r.isin.strip().upper() for r in present if r.isin and r.isin.strip()}
    if len(cusips) > 1 or len(isins) > 1:
        return None, "Identidad en conflicto: las referencias de la misma clase no coinciden."
    return present[0], None


def cusips_for_companies(
    db: Session, companies: list[Company]
) -> dict[str, tuple[str | None, str | None]]:
    """CUSIP verificado por ticker de Company, con clases contrastadas.

    Unico camino de identidad para el cruce 13F/N-PORT: busca la
    referencia por las variantes de separador de la misma clase (BRK-B
    del seed para la Company BRK.B) y, si una clase hermana (BRK.A, o la
    ordinaria HEI frente a HEI.A) resuelve al MISMO CUSIP, marca ambas
    en conflicto en vez de atribuir las tenencias de una clase a la otra.
    """
    by_ticker: dict[str, Company] = {}
    for company in companies:
        by_ticker.setdefault(company.ticker.strip().upper(), company)
    if not by_ticker:
        return {}
    bases = {base for ticker in by_ticker for base in _sibling_bases(ticker)}
    ref_forms: set[str] = set()
    for ticker in by_ticker:
        ref_forms.update(reference_ticker_candidates(ticker))
    # Referencias de clases hermanas (BRK-A para contrastar BRK.B): se
    # buscan por sufijo de clase, no con un IN por cada base del universo.
    class_suffixes = tuple(f"{sep}{letter}" for sep in (".", "-", "/") for letter in ("A", "B"))
    refs_by_ticker: dict[str, InstrumentReference] = {}
    forms = sorted(ref_forms)
    for start in range(0, len(forms), 500):
        for r in db.scalars(select(InstrumentReference).where(
                InstrumentReference.ticker_normalized.in_(forms[start:start + 500]))).all():
            refs_by_ticker[r.ticker_normalized] = r
    if bases:
        for r in db.scalars(select(InstrumentReference).where(or_(*(
                InstrumentReference.ticker_normalized.like(f"%{suffix}")
                for suffix in class_suffixes)))).all():
            key = share_class_key(r.ticker_normalized)
            if key and key[0] in bases:
                refs_by_ticker[r.ticker_normalized] = r
    # Empresas hermanas que no venian en la lista (p. ej. solo BRK.B en
    # cartera): su identidad tambien puede delatar un CUSIP compartido.
    sibling_companies: dict[str, Company] = {}
    base_list = sorted(bases)
    for start in range(0, len(base_list), 500):
        for c in db.scalars(select(Company).where(
                Company.ticker.in_(base_list[start:start + 500]))).all():
            sibling_companies[c.ticker.strip().upper()] = c
    if bases:
        for c in db.scalars(select(Company).where(or_(*(
                Company.ticker.like(f"%{suffix}") for suffix in class_suffixes)))).all():
            key = share_class_key(c.ticker)
            if key and key[0] in bases:
                sibling_companies[c.ticker.strip().upper()] = c

    def resolve(ticker: str, company: Company | None) -> tuple[str | None, str | None]:
        reference, conflict = _choose_reference(ticker, refs_by_ticker)
        if conflict:
            return None, conflict
        probe = company if company is not None else Company(ticker=ticker)
        return _cusip(probe, reference)

    resolved: dict[str, tuple[str | None, str | None]] = {
        ticker: resolve(ticker, company) for ticker, company in by_ticker.items()
    }
    # Contraste entre clases hermanas: mismo CUSIP + letra distinta (o
    # ordinaria frente a clase) = identidad falsa para al menos una.
    # Clave canonica -> ticker tal como vino en la lista (BRK-B en el
    # master se resuelve y se marca bajo su propia clave).
    input_by_canonical = {normalize_ticker(ticker): ticker for ticker in by_ticker}
    sibling_by_canonical = {
        normalize_ticker(ticker): company
        for ticker, company in sibling_companies.items()
    }
    for base in bases:
        members: dict[str, tuple[str | None, str | None]] = {}
        for form in (base, f"{base}.A", f"{base}.B"):
            original = input_by_canonical.get(form)
            company = (
                by_ticker.get(original) if original else sibling_by_canonical.get(form)
            )
            if company is not None or _choose_reference(form, refs_by_ticker)[0] is not None:
                members[form] = (
                    resolved[original] if original in resolved else resolve(form, company)
                )
        by_cusip: dict[str, list[str]] = {}
        for form, (cusip, _source) in members.items():
            if cusip:
                by_cusip.setdefault(cusip, []).append(form)
        for forms in by_cusip.values():
            if len({_class_letter(form) for form in forms}) > 1:
                for form in forms:
                    original = input_by_canonical.get(form)
                    if original in resolved:
                        resolved[original] = (
                            None,
                            "Identidad en conflicto: dos clases de acciones "
                            "comparten el mismo CUSIP.",
                        )
    return resolved


def cusip_for_company(db: Session, company: Company) -> tuple[str | None, str | None]:
    """CUSIP verificado de una Company (ver ``cusips_for_companies``)."""
    return cusips_for_companies(db, [company])[company.ticker.strip().upper()]


def portfolio_overlap(db: Session) -> dict:
    tenant = db.info.get("tenant_id")
    empty = {"status": "sin_datos", "kind": "derivado", "positions": [], "not_owned": [],
             "unresolved_positions": 0, "managers_with_data": 0, "managers_without_data": 0, "managers_partial": 0,
             "report_dates": [], "message": "Cartera sin posiciones abiertas."}
    if tenant is None:
        return empty
    # Sin DISTINCT sobre la entidad: companies tiene columnas JSON y postgres
    # no define operador de igualdad para json (500 en prod). La
    # deduplicacion va en la subquery de ids.
    company_ids = (
        select(Position.company_id)
        .where(Position.tenant_id == tenant, Position.quantity > 0)
        .distinct()
    )
    companies = list(db.scalars(select(Company).where(Company.id.in_(company_ids))).all())
    if not companies:
        return empty
    cusips = cusips_for_companies(db, companies)
    positions = []
    for c in companies:
        cusip, source = cusips[c.ticker.strip().upper()]
        positions.append({"ticker": c.ticker, "name": c.name, "cusip": cusip,
                          "identity_source": source, "holders": [],
                          "status": "sin_identificador" if cusip is None else "sin_coincidencias"})
    by_cusip = {}
    for p in positions:
        if p["cusip"]:
            by_cusip.setdefault(p["cusip"], []).append(p)
    periods = set()
    available = missing = partial = 0
    for inv in INVESTORS:
        if not inv.cik:
            continue
        manager = _manager(db, inv)
        rows = _latest_view(db, manager) if manager else []
        if not rows:
            missing += 1
            continue
        available += 1
        partial += int(public_coverage(manager.coverage) == "partial")
        seen = set()
        for row in rows:
            if row.put_call or row.cusip not in by_cusip or row.cusip in seen:
                continue
            seen.add(row.cusip)
            periods.add(row.report_date.isoformat())
            holder = {"slug": inv.slug, "name": inv.name, "report_date": row.report_date.isoformat(),
                      "filing_date": row.filing_date.isoformat() if row.filing_date else None,
                      "filing_url": row.filing_url, "coverage": public_coverage(manager.coverage),
                      "verification": verification_status(manager.coverage)}
            for position in by_cusip[row.cusip]:
                position["holders"].append(holder)
                position["status"] = "coincidencia"
    unresolved = sum(p["cusip"] is None for p in positions)
    bought = most_bought(db)
    # Sin identidad completa no se puede afirmar que una compra ajena esté fuera de la cartera.
    candidates = [] if unresolved else [i for i in bought["items"]
                                       if i["cusip"] not in by_cusip and i["buyers_count"] >= 2]
    return {**empty, "status": "ok" if available else "sin_datos", "positions": positions,
            "not_owned": candidates, "unresolved_positions": unresolved,
            "managers_with_data": available, "managers_without_data": missing, "managers_partial": partial,
            "report_dates": sorted(periods | set(bought["report_dates"])),
            "message": None if available else "Sin informes 13F sincronizados.",
            "comparison_complete": unresolved == 0 and missing == 0 and partial == 0,
            "limitations": ["Derivado por CUSIP exacto. Sin coincidencia no significa ausencia en todas sus carteras.",
                            "13F histórico, con hasta 45 días de retraso. Solo posiciones largas declaradas; no opciones."]}


_LIMITATIONS_13F = [
    "Derivado por CUSIP exacto. Sin coincidencia no significa ausencia en todas sus carteras.",
    "13F histórico, con hasta 45 días de retraso. Solo posiciones largas declaradas; no opciones.",
]


def holders_by_ticker(db: Session, ticker: str) -> dict | None:
    """Gestores revisados que declaran el ticker en su último 13F (vista inversa).

    Mismo cruce que el solape de cartera: CUSIP exacto con las comprobaciones
    de identidad de `_cusip`; sin identidad verificada no se afirma nada.
    Devuelve None si el ticker no existe en el universo.
    """
    normalized = ticker.strip().upper()
    company = db.scalar(select(Company).where(Company.ticker == normalized))
    if company is None:
        return None
    cusip, source = cusip_for_company(db, company)
    base = {
        "ticker": company.ticker,
        "name": company.name,
        "cusip": cusip,
        "identity_source": source,
        "holders": [],
        "managers_with_data": 0,
        "managers_without_data": 0,
        "managers_partial": 0,
        "limitations": _LIMITATIONS_13F,
    }
    if cusip is None:
        return {**base, "status": "sin_identificador"}
    available = missing = partial = 0
    holders = []
    for inv in INVESTORS:
        if not inv.cik:
            continue
        manager = _manager(db, inv)
        rows = _latest_view(db, manager) if manager else []
        if not rows:
            missing += 1
            continue
        available += 1
        partial += int(public_coverage(manager.coverage) == "partial")
        seen = set()
        for row in rows:
            if row.put_call or row.cusip != cusip or row.cusip in seen:
                continue
            seen.add(row.cusip)
            holders.append({
                "slug": inv.slug,
                "name": inv.name,
                "report_date": row.report_date.isoformat() if row.report_date else None,
                "filing_date": row.filing_date.isoformat() if row.filing_date else None,
                "filing_url": row.filing_url or None,
                "coverage": public_coverage(manager.coverage),
                "verification": verification_status(manager.coverage),
                "value_usd": _value_usd(
                    row.value_usd_thousands,
                    row.report_date.isoformat() if row.report_date else None,
                ),
                "shares": float(row.shares) if row.shares is not None else None,
            })
    holders.sort(key=lambda h: h["value_usd"] or 0.0, reverse=True)
    return {
        **base,
        "status": "ok" if available else "sin_datos",
        "holders": holders,
        "managers_with_data": available,
        "managers_without_data": missing,
        "managers_partial": partial,
    }
