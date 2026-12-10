"""Ranking cross-empresa de volumen corto diario FINRA (solo lectura persistida).

Alcance y veracidad:

- Solo filas YA persistidas en ``connector_states`` por el connector
  ``public_shorts`` (consulta explicita previa, empresa a empresa). Esta
  vista NUNCA llama a FINRA ni a ningun proveedor: lee lo guardado o
  declara que no hay dato. No existe ingesta programada del fichero
  completo: los terminos de FINRA permiten uso personal no comercial pero
  restringen crear bases de datos a partir del sitio salvo permiso expreso,
  asi que ese alcance queda fuera hasta verificacion de derechos.
- La cobertura es el conjunto de empresas con consulta persistida, NO el
  mercado completo: se declara N y las fechas de negociacion vistas.
- El ratio es short_volume / total_volume del fichero consolidado diario
  RegSHO (operaciones reportadas a TRF/ADF/ORF, fuera de bolsa). NO es
  porcentaje del float, NO es posicion corta neta (short interest) y NO es
  cuota del volumen total del mercado (los exchanges no estan en el
  fichero). Mezclarlo con cartera, short interest o float seria inventar
  una lectura que la fuente no sostiene; por eso esta vista no los toca.
- Una empresa sin ratio calculable (volumen total 0, payload que no es
  FINRA, fecha ausente/invalida/futura) aparece en ``not_ranked`` con su
  motivo, NUNCA con un 0: un 0 sin dato es ausencia vestida de veredicto.
- Politica de mercado duplicado: por construccion hay como maximo una fila
  por empresa (fichero consolidado unico + UNIQUE tenant/connector/company/
  feed en connector_states), asi que no se suman mercados ni se deduplica
  nada. El campo ``markets`` se expone tal cual declara FINRA que TRF(s)
  aportaron el volumen de la fila.
- Una fila con mas de ``STALE_AFTER`` dias se marca ``stale`` pero sigue
  rankeando con su fecha: ocultarla inflaria la cobertura aparente; el
  lector ve la antiguedad exacta.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, ConnectorState

CONNECTOR = "public_shorts"

RANKING_METHOD = "SHORT_VOLUME_RANKING_V1"

RANKING_BASIS = (
    "Ranking por ratio volumen corto / volumen total del fichero consolidado "
    "diario RegSHO de FINRA (TRF/ADF/ORF, fuera de bolsa), leido solo de las "
    "consultas persistidas del tenant. No es % del float, no es short interest "
    "quincenal y no cubre el volumen negociado en bolsa."
)

SCOPE_NOTE = (
    "Cobertura limitada a los valores con consulta FINRA persistida por este "
    "tenant; no es el mercado completo. Las fechas de negociacion pueden "
    "diferir por fila: cada una declara la suya."
)

STALE_AFTER = timedelta(days=4)

REASON_NO_PAYLOAD = "Consulta persistida sin dato verificable; el hueco se declara, no se rellena con un 0."
REASON_NOT_FINRA = (
    "La consulta persistida es de posiciones por titular (CNMV/AMF), no "
    "volumen diario FINRA: no comparable en este ranking."
)
REASON_BAD_DATE = (
    "Fecha de negociación ausente, inválida o futura: no se puede verificar la vigencia del dato guardado."
)
REASON_NO_RATIO = (
    "Volumen total 0 o ratio ausente en la fila persistida: ratio no "
    "calculable; un 0 aqui seria un veredicto inventado."
)


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _trade_date(payload: dict, today: date) -> date | None:
    """Fecha de negociacion valida y no futura, o None."""
    raw = payload.get("date")
    if not isinstance(raw, str):
        return None
    try:
        trade = date.fromisoformat(raw)
    except ValueError:
        return None
    return trade if trade <= today else None


def _ratio(payload: dict) -> float | None:
    """Ratio persistido valido en [0, 1]; None si no es calculable o no cuadra."""
    total = payload.get("total_volume")
    ratio = payload.get("short_volume_ratio")
    if not isinstance(total, (int, float)) or total <= 0:
        return None
    if not isinstance(ratio, (int, float)) or not 0.0 <= ratio <= 1.0:
        return None
    return float(ratio)


def ranking_statement(db: Session):
    """Select del ranking con el predicado de tenant EXPLICITO.

    El loader criteria de app/core/database.py es la segunda capa; la
    defensa en profundidad exige que ESTA consulta lleve su propio
    predicado sobre ConnectorState (tenant-owned). Company es catalogo
    compartido sin tenant: no lleva filtro porque no lo tiene. Un test de
    cableado compila este statement y exige el predicado: quitarlo aqui
    tumbra ese test aunque el criteria salve el comportamiento en
    integration.
    """
    return (
        select(ConnectorState, Company)
        .join(Company, Company.id == ConnectorState.company_id)
        .where(ConnectorState.connector == CONNECTOR, *tenant_filters(db, ConnectorState))
    )


class ShortVolumeRankingService:
    def ranking(self, db: Session) -> dict:
        """Lee SOLO filas persistidas. Ninguna llamada a proveedor."""
        now = datetime.now(UTC)
        today = now.date()
        rows = db.execute(ranking_statement(db)).all()

        ranked: list[dict] = []
        not_ranked: list[dict] = []
        for state, company in rows:
            payload = state.metadata_ if isinstance(state.metadata_, dict) else {}
            if not payload:
                not_ranked.append({"ticker": company.ticker, "reason": REASON_NO_PAYLOAD})
                continue
            if payload.get("source") != "FINRA":
                not_ranked.append({"ticker": company.ticker, "reason": REASON_NOT_FINRA})
                continue
            trade = _trade_date(payload, today)
            if trade is None:
                not_ranked.append({"ticker": company.ticker, "reason": REASON_BAD_DATE})
                continue
            ratio = _ratio(payload)
            if ratio is None:
                not_ranked.append({"ticker": company.ticker, "reason": REASON_NO_RATIO})
                continue
            ranked.append(
                {
                    "ticker": company.ticker,
                    "name": company.name,
                    "trade_date": trade.isoformat(),
                    "short_volume": payload.get("short_volume"),
                    "total_volume": payload.get("total_volume"),
                    "short_volume_ratio": ratio,
                    "markets": payload.get("markets"),
                    "stale": today - trade > STALE_AFTER,
                    "fetched_at": (_utc(state.last_success_at) or now).isoformat(),
                }
            )

        # Orden declarado: ratio descendente; desempate estable por ticker.
        ranked.sort(key=lambda row: (-row["short_volume_ratio"], row["ticker"]))
        not_ranked.sort(key=lambda row: row["ticker"])

        return {
            "method": RANKING_METHOD,
            "basis": RANKING_BASIS,
            "generated_at": now.isoformat(),
            "coverage": {
                "companies_ranked": len(ranked),
                "companies_not_ranked": len(not_ranked),
                "trade_dates": sorted({row["trade_date"] for row in ranked}),
                "scope_note": SCOPE_NOTE,
            },
            "ranked": ranked,
            "not_ranked": not_ranked,
        }
