"""Portfolio "X-ray": declarative pass/warn rules over concentration and data health.

Idea taken from Ghostfolio's X-ray report (open-source portfolio tracker): instead of only
showing weights, say when one position, currency, sector, country or account carries too
much of the portfolio, when a price is stale, or when cash sits idle. Pure function over
figures other services already computed; no I/O. One evaluator feeds the portfolio card,
the alerts page and the intelligence report, so the three can never disagree.

Thresholds are diversification heuristics, not advice. Each rule declares its warn and
high thresholds; severity is derived from the measured value, never stored separately.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

POSITION_LIMIT = 0.20
CLUSTER_LIMIT = 0.50
ACCOUNT_LIMIT = 0.85
STALE_PRICE_DAYS = 7.0
IDLE_CASH_LIMIT = 0.20
# Buckets that mean "no data", never a real sector/country/currency/account.
_UNKNOWN = {"", "unknown", "none", "n/a", "nd", "n/d", "sin sector", "sin datos"}


@dataclass(frozen=True)
class XrayRule:
    """One declarative rule: warn above ``threshold``, high above ``high``."""

    id: str
    threshold: float
    high: float
    unit: str = "ratio"  # "ratio" (0-1 weight) or "days"


RULES: dict[str, XrayRule] = {
    rule.id: rule
    for rule in (
        XrayRule("posicion_unica", POSITION_LIMIT, 0.40),
        XrayRule("divisa_unica", CLUSTER_LIMIT, 0.75),
        XrayRule("sector_unico", CLUSTER_LIMIT, 0.75),
        XrayRule("pais_unico", CLUSTER_LIMIT, 0.75),
        # A single account is the normal case, so this only warns when the
        # portfolio is spread over several accounts yet one holds almost all.
        XrayRule("cuenta_unica", ACCOUNT_LIMIT, 0.97),
        XrayRule("precio_obsoleto", STALE_PRICE_DAYS, 30.0, unit="days"),
        XrayRule("efectivo_ocioso", IDLE_CASH_LIMIT, 0.40),
        XrayRule("solapamiento_indirecto", POSITION_LIMIT, 0.40),
    )
}


def portfolio_xray_enabled(env: dict[str, str] | None = None) -> bool:
    """Kill switch ``PORTFOLIO_XRAY``. Read-only rules are visible by default;
    ``0``/``false``/``off`` turns the card and the alerts section off."""
    value = (env if env is not None else os.environ).get("PORTFOLIO_XRAY", "")
    return value.strip().lower() not in {"0", "false", "off", "no"}


def _largest(weights: dict[Any, float] | None, *, skip: set[str] | None = None) -> tuple[str | None, float]:
    best_key: str | None = None
    best = 0.0
    for key, weight in (weights or {}).items():
        name = str(key or "").strip()
        if name.lower() in _UNKNOWN or (skip and name.upper() in skip):
            continue
        if weight > best:
            best_key, best = name, float(weight)
    return best_key, best


def _rule(
    rule_id: str,
    subject: str | None,
    value: float | None,
    *,
    subjects: list[str] | None = None,
    force_ok: bool = False,
) -> dict[str, Any]:
    spec = RULES[rule_id]
    if value is None:
        status, severity = "sin_datos", "none"
    elif force_ok or value <= spec.threshold:
        status, severity = "ok", "none"
    else:
        status = "aviso"
        severity = "high" if value > spec.high else "medium"
    return {
        "id": rule_id,
        "status": status,
        "severity": severity,
        "subject": subject,
        "subjects": subjects or ([subject] if subject else []),
        "value": value,
        "threshold": spec.threshold,
        "unit": spec.unit,
    }


def portfolio_xray(
    concentration: dict[str, Any] | None,
    exposures: dict[str, dict[str, float]] | None,
    base_currency: str | None,
    lookthrough: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return one result per rule: id, status (ok/aviso/sin_datos), severity
    (none/medium/high), subject(s), measured value, threshold and unit.

    ``context`` carries the inputs the concentration/exposure maps do not:
    ``accounts`` (label -> weight), ``stale_days`` (ticker -> price age in
    days) and ``cash_weight`` (idle cash as a weight, or None). A rule whose
    input is absent from ``context`` is not emitted, so callers that cannot
    measure it show no line instead of a fabricated pass.

    With ``lookthrough`` (see portfolio_lookthrough) and at least one held
    fund with a known holdings source, an extra rule checks the largest
    effective exposure to a constituent seen in the covered funds, with
    any direct holding added, against the same single-position limit.
    Direct-only positions are already covered by the first rule. No known fund held means
    no rule: a stock-only portfolio gets no noise line.
    """
    weights = (concentration or {}).get("weights") or {}
    exposures = exposures or {}
    context = context or {}
    if not weights:
        return [
            _rule(rule_id, None, None)
            for rule_id in ("posicion_unica", "divisa_unica", "sector_unico", "pais_unico")
        ]
    top_ticker, top_weight = _largest(weights)
    base = {base_currency.upper()} if base_currency else set()
    # The base currency carries no FX risk for the owner, so it never trips the currency rule.
    currency, currency_weight = _largest(exposures.get("currencies"), skip=base)
    sector, sector_weight = _largest(exposures.get("sectors"))
    country, country_weight = _largest(exposures.get("countries"))
    rules = [
        _rule("posicion_unica", top_ticker, top_weight),
        _rule("divisa_unica", currency, currency_weight if exposures.get("currencies") else None),
        _rule("sector_unico", sector, sector_weight if sector else None),
        _rule("pais_unico", country, country_weight if country else None),
    ]
    if "accounts" in context:
        accounts = {
            str(label).strip(): float(weight)
            for label, weight in (context.get("accounts") or {}).items()
            if str(label or "").strip().lower() not in _UNKNOWN
        }
        account, account_weight = _largest(accounts)
        rules.append(
            _rule(
                "cuenta_unica",
                account,
                account_weight if account else None,
                # One account holding everything is not a finding.
                force_ok=len(accounts) < 2,
            )
        )
    if "stale_days" in context:
        ages = {
            str(ticker).strip(): float(days)
            for ticker, days in (context.get("stale_days") or {}).items()
            if str(ticker or "").strip() and days is not None
        }
        stale = sorted(
            (ticker for ticker, days in ages.items() if days > STALE_PRICE_DAYS),
            key=lambda ticker: ages[ticker],
            reverse=True,
        )
        oldest = stale[0] if stale else None
        rules.append(
            _rule(
                "precio_obsoleto",
                oldest,
                ages[oldest] if oldest else (max(ages.values()) if ages else None),
                subjects=stale,
            )
        )
    if "cash_weight" in context:
        cash_weight = context.get("cash_weight")
        rules.append(
            _rule(
                "efectivo_ocioso",
                None,
                float(cash_weight) if cash_weight is not None else None,
                subjects=[],
            )
        )
    if lookthrough and lookthrough.get("funds"):
        subject, value = _largest(lookthrough.get("effective_by_ticker"))
        # A breach in covered data is still a breach. Without one, missing
        # holdings mean we cannot conclude that the rule passes.
        if subject and (value > POSITION_LIMIT or lookthrough.get("status") == "ok"):
            rules.append(_rule("solapamiento_indirecto", subject, value))
        else:
            rules.append(_rule("solapamiento_indirecto", None, None))
    return rules
