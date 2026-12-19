from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import case, desc, func, select
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session, aliased, defer

from app.core.local_date import as_date as _as_date
from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import (
    CalculatedMetric,
    Claim,
    Company,
    Document,
    FinancialFact,
    FundamentalModelVersion,
    NewsEvent,
    Position,
    ResearchAlert,
    ResearchReview,
    ThesisChange,
    ThesisVersion,
    ValuationModel,
    ValuationOutput,
)
from app.schemas import CompanySnapshotOut
from app.services.decision_valuation_units import snapshot_valuation_units
from app.services.document_visibility import without_archive_duplicates
from app.services.fair_value_service import (
    THESIS_MAX_AGE_DAYS,
    listed_scenario_value,
    shared_final_valuation_models,
)
from app.services.news_headline_translation import display_translation, original_headline
from app.services.shared_public_fundamentals import (
    public_financial_fact_filter,
    resolved_snapshot_counts,
)
from app.services.thesis_change_identity import ChangeItem, group_change_items
from app.services.thesis_publication_gate import model_withheld_reason, withhold_thesis_payload
from app.valuation.margin_convention import known_margin_status, margin_convention_known


class CompanySnapshotService:
    _UNUSED_PAYLOADS = {
        ThesisVersion: ("thesis_markdown", "narrative_sections", "invalidation_rules"),
        FundamentalModelVersion: ("model_snapshot",),
        ValuationModel: ("calculation_trace",),
    }

    @classmethod
    def _defer_payloads(cls, entity, target=None) -> tuple:
        target = entity if target is None else target
        return tuple(
            defer(getattr(target, name), raiseload=True)
            for name in cls._UNUSED_PAYLOADS.get(entity, ())
        )

    @staticmethod
    def _held_company_ids(db: Session, company_ids: list[int]) -> set[int]:
        """company_ids con posicion viva (cantidad > 0) del tenant actual.

        La tenencia es por tenant y vive en ``positions``;
        ``companies.company_type`` es una etiqueta estatica fijada en el
        alta de la ficha (F143). Sin tenant en la sesion no se afirma
        tenencia. El filtro de tenant es explicito: los criterios de carga
        no alcanzan consultas de agregacion.
        """
        tenant_id = db.info.get("tenant_id")
        if tenant_id is None or not company_ids:
            return set()
        return set(
            db.scalars(
                select(Position.company_id)
                .where(
                    Position.tenant_id == tenant_id,
                    Position.company_id.in_(company_ids),
                    Position.quantity > 0,
                )
                .distinct()
            ).all()
        )

    """Build the small workspace bootstrap exclusively from persisted rows.

    This service deliberately contains no calculator, model builder, graph
    builder, document chunk loader or commit. Refreshes belong to explicit POST
    endpoints so a GET can be cached, retried and observed without side effects.
    """

    def build(self, db: Session, company: Company) -> CompanySnapshotOut:
        thesis = db.scalar(
            select(ThesisVersion)
            .where(ThesisVersion.company_id == company.id)
            .order_by(desc(ThesisVersion.version))
            .limit(1)
            .options(*self._defer_payloads(ThesisVersion))
        )
        shared_thesis = False
        if thesis is None or thesis.status != "published":
            shared_map, own_map = self._published_theses_by_scope(db, [int(company.id)])
            # La publicada propia (aunque sea anterior al borrador nuevo)
            # gana a la compartida y al borrador: el snapshot es la vista
            # publicada. Antes own_ids solo bloqueaba la compartida y el
            # borrador tapaba la publicada propia («Tesis sin publicar» y
            # margen indicativo en casi todo el indice, auditoria 14-dic).
            own = own_map.get(int(company.id))
            shared = shared_map.get(int(company.id))
            if own is not None:
                thesis = own
            elif shared is not None:
                thesis = shared
                shared_thesis = True
        model = db.scalar(
            select(FundamentalModelVersion)
            .where(FundamentalModelVersion.company_id == company.id)
            .order_by(desc(FundamentalModelVersion.version))
            .limit(1)
            .options(*self._defer_payloads(FundamentalModelVersion))
        )
        valuation_model = db.scalar(
            select(ValuationModel)
            .where(ValuationModel.company_id == company.id)
            .order_by(desc(ValuationModel.version), desc(ValuationModel.created_at))
            .limit(1)
            .options(*self._defer_payloads(ValuationModel))
        )
        shared_valuation_model = False
        if valuation_model is None:
            shared_vm = shared_final_valuation_models(db, [int(company.id)]).get(int(company.id))
            if shared_vm is not None:
                valuation_model = shared_vm
                shared_valuation_model = True
        engine_payloads = (
            self._engine_outputs_by_model(db, [(valuation_model, shared_valuation_model)])
            if valuation_model is not None and valuation_model.status in ("final", "draft")
            else {}
        )
        recent_changes = self._enrich_changes_many(
            db,
            {
                company.id: list(
                    db.scalars(
                        select(ThesisChange)
                        .where(ThesisChange.company_id == company.id)
                        .order_by(desc(ThesisChange.created_at), desc(ThesisChange.id))
                        .limit(10)
                    ).all()
                )
            },
        )[company.id]
        counts = self._counts(db, company.id)
        held = self._held_company_ids(db, [company.id])
        return self._assemble(
            company,
            thesis,
            model,
            valuation_model,
            recent_changes,
            counts,
            in_portfolio=company.id in held,
            shared_thesis=shared_thesis,
            valuation_output_payload=(
                engine_payloads.get(valuation_model.id) if valuation_model is not None else None
            ),
        )

    def _core_many(self, db: Session, companies: list[Company]) -> dict | None:
        """Parte comun de build_many y build_lean_many: tesis, modelo, valoracion y
        payloads del motor para N empresas. Sin conteos ni cambios recientes."""
        if not companies:
            return None
        # inspect().identity da la PK SIN consulta aunque la instancia venga
        # expirada (leer .id re-SELECTaria una por una); las filas se
        # refrescan en UNA query por IN.
        company_ids = [
            int(identity[0])
            for company in companies
            if (identity := sa_inspect(company).identity) is not None
        ]
        if not company_ids:
            return None
        companies = list(
            db.scalars(select(Company).where(Company.id.in_(company_ids))).all()
        )
        theses = self._latest_by_company(
            db, ThesisVersion, company_ids, desc(ThesisVersion.version)
        )
        shared_theses, own_theses = self._published_theses_by_scope(db, company_ids)
        shared_ids: set[int] = set()
        for company_id in company_ids:
            current = theses.get(company_id)
            if current is None or current.status != "published":
                # Publicada propia > compartida > borrador (ver build()).
                if company_id in own_theses:
                    theses[company_id] = own_theses[company_id]
                elif company_id in shared_theses:
                    theses[company_id] = shared_theses[company_id]
                    shared_ids.add(company_id)
        models = self._latest_by_company(
            db, FundamentalModelVersion, company_ids, desc(FundamentalModelVersion.version)
        )
        valuations = self._latest_by_company(
            db,
            ValuationModel,
            company_ids,
            desc(ValuationModel.version),
            desc(ValuationModel.created_at),
        )
        missing_vm_cids = [cid for cid in company_ids if cid not in valuations]
        shared_vm_ids: set[int] = set()
        if missing_vm_cids:
            for cid, shared_vm in shared_final_valuation_models(db, missing_vm_cids).items():
                valuations[cid] = shared_vm
                shared_vm_ids.add(cid)
        vm_pairs = [
            (vm, cid in shared_vm_ids)
            for cid, vm in valuations.items()
            if vm.status in ("final", "draft")
        ]
        engine_payloads = self._engine_outputs_by_model(db, vm_pairs)
        return {
            "company_ids": company_ids,
            "companies": companies,
            "theses": theses,
            "shared_ids": shared_ids,
            "models": models,
            "valuations": valuations,
            "shared_vm_ids": shared_vm_ids,
            "engine_payloads": engine_payloads,
        }

    def build_lean_many(
        self, db: Session, companies: list[Company]
    ) -> dict[int, dict]:
        """Subconjunto del snapshot para CLASIFICAR (indice de research).

        Mismas tesis/modelo/valoracion que build_many (misma logica de
        _assemble), pero SIN los 8 conteos, SIN research_health (depende de
        los conteos) y SIN cambios recientes: esas queries eran ~49 % del lote
        frio en prod. Los campos que no se calculan NO aparecen (nunca un 0
        inventado). Devuelve dicts con latest_thesis, valuation_summary y
        model_summary, ya serializables.
        """
        core = self._core_many(db, companies)
        if core is None:
            return {}
        zero_counts = {
            "facts": 0, "calculated_metrics": 0, "documents": 0, "claims": 0,
            "thesis_versions": 0, "model_versions": 0, "open_reviews": 0, "open_alerts": 0,
        }
        out: dict[int, dict] = {}
        for company in core["companies"]:
            valuation = core["valuations"].get(company.id)
            snapshot = self._assemble(
                company,
                core["theses"].get(company.id),
                core["models"].get(company.id),
                valuation,
                [],
                zero_counts,
                shared_thesis=company.id in core["shared_ids"],
                valuation_output_payload=(
                    core["engine_payloads"].get(valuation.id) if valuation else None
                ),
            )
            out[company.id] = {
                "latest_thesis": snapshot.latest_thesis,
                "valuation_summary": snapshot.valuation_summary,
                "model_summary": snapshot.model_summary,
            }
        return out

    def build_many(
        self, db: Session, companies: list[Company]
    ) -> dict[int, CompanySnapshotOut]:
        """Snapshots de N empresas con queries agregadas (anti fan-out del indice).

        El indice de research pedia un snapshot por empresa: 5 round trips x
        40 empresas = ~200 queries contra Postgres y 40 llamadas HTTP por
        visita. Aqui el ultimo thesis/modelo/valoracion por empresa sale con
        row_number() particionado por company_id, los ultimos 10 cambios por
        empresa con la misma ventana, y los 8 conteos agrupados con GROUP BY:
        ~13 queries para TODO el lote, independientemente de N. El caller
        acota el lote (MAX_SNAPSHOT_BATCH_TICKERS en la ruta). Los payloads
        completos que no forman parte del bootstrap quedan diferidos con
        raiseload; acceder a uno por accidente falla en vez de generar N+1.
        """
        core = self._core_many(db, companies)
        if core is None:
            return {}
        company_ids = core["company_ids"]
        companies = core["companies"]
        theses = core["theses"]
        shared_ids = core["shared_ids"]
        models = core["models"]
        valuations = core["valuations"]
        engine_payloads = core["engine_payloads"]
        changes = self._enrich_changes_many(db, self._recent_changes_many(db, company_ids))
        counts = self._counts_many(db, company_ids)
        held = self._held_company_ids(db, company_ids)
        return {
            company.id: self._assemble(
                company,
                theses.get(company.id),
                models.get(company.id),
                valuations.get(company.id),
                changes.get(company.id, []),
                counts[company.id],
                in_portfolio=company.id in held,
                shared_thesis=company.id in shared_ids,
                valuation_output_payload=(
                    engine_payloads.get(valuations[company.id].id)
                    if company.id in valuations
                    else None
                ),
            )
            for company in companies
        }

    @staticmethod
    def _latest_by_company(
        db: Session, entity: type, company_ids: list[int], *order_by
    ) -> dict[int, object]:
        """La fila mas reciente por company_id en UNA query (window function)."""
        ranked = (
            select(
                entity,
                func.row_number()
                .over(partition_by=entity.company_id, order_by=[*order_by])
                .label("rank_"),
            )
            .where(entity.company_id.in_(company_ids))
            .subquery()
        )
        aliased_entity = aliased(entity, ranked)
        # The bootstrap never reads these full report/model payloads. Keep
        # them deferred with raiseload so an accidental consumer cannot turn
        # this into one payload query per company.
        rows = db.scalars(
            select(aliased_entity)
            .where(ranked.c.rank_ == 1)
            .options(*CompanySnapshotService._defer_payloads(entity, aliased_entity))
        ).all()
        return {row.company_id: row for row in rows}

    @staticmethod
    def _engine_outputs_by_model(
        db: Session, model_pairs: list[tuple[ValuationModel, bool]]
    ) -> dict[int, dict]:
        """Carga en lote los ``output_payload`` del escenario principal para modelos final/draft."""
        if not model_pairs or not sa_inspect(db.get_bind()).has_table(ValuationOutput.__tablename__):
            return {}
        own_ids = [model.id for model, is_shared in model_pairs if not is_shared]
        shared_ids = [model.id for model, is_shared in model_pairs if is_shared]
        # Paso 1: SOLO metadatos (id, modelo, escenario) de todos los outputs de
        # esos modelos; output_payload (JSON grande, valuation_outputs pesa GBs)
        # no se lee aqui. Paso 2: el payload del output elegido por modelo.
        meta: list[tuple[int, int, str]] = []
        for ids, shared in ((own_ids, False), (shared_ids, True)):
            if not ids:
                continue
            statement = select(
                ValuationOutput.id, ValuationOutput.valuation_model_id, ValuationOutput.scenario
            ).where(ValuationOutput.valuation_model_id.in_(ids))
            if shared:
                statement = statement.execution_options(include_all_tenants=True)
            else:
                statement = statement.where(*tenant_filters(db, ValuationOutput))
            meta.extend(
                (int(oid), int(mid), scen)
                for oid, mid, scen in db.execute(
                    statement.order_by(
                        ValuationOutput.valuation_model_id,
                        desc(ValuationOutput.created_at),
                        desc(ValuationOutput.id),
                    )
                ).all()
            )
        by_model: dict[int, list[tuple[int, str]]] = {}
        for oid, mid, scen in meta:
            by_model.setdefault(mid, []).append((oid, scen))
        # Candidato preferido por modelo: el escenario base mas reciente; si no
        # hay, el mas reciente.
        preferred: dict[int, int] = {}
        for mid, items in by_model.items():
            preferred[mid] = next((oid for oid, scen in items if scen == "base"), items[0][0])
        payloads = CompanySnapshotService._output_payloads(db, list(preferred.values()))
        out: dict[int, dict] = {}
        for mid, items in by_model.items():
            chosen = payloads.get(preferred[mid])
            if not isinstance(chosen, dict):
                # Semantica previa: base con payload dict, si no el primero con dict.
                rest = [oid for oid, _ in items if oid != preferred[mid]]
                more = CompanySnapshotService._output_payloads(db, rest) if rest else {}
                # Misma semantica que antes: el primero base con payload dict;
                # si no, el primero con payload dict. Un dict vacio ({}) es un
                # dict valido: se compara con isinstance, nunca por veracidad.
                chosen = None
                for oid, scen in items:
                    if scen == "base" and isinstance(more.get(oid), dict):
                        chosen = more[oid]
                        break
                if chosen is None:
                    for oid, _scen in items:
                        if isinstance(more.get(oid), dict):
                            chosen = more[oid]
                            break
            if isinstance(chosen, dict):
                out[mid] = chosen
        return out

    @staticmethod
    def _output_payloads(db: Session, output_ids: list[int]) -> dict[int, object]:
        """output_payload por id de ValuationOutput (ids ya acotados por modelo/tenant)."""
        if not output_ids:
            return {}
        rows = db.execute(
            select(ValuationOutput.id, ValuationOutput.output_payload)
            .where(ValuationOutput.id.in_(output_ids))
            .execution_options(include_all_tenants=True)
        ).all()
        return {int(oid): payload for oid, payload in rows}

    @staticmethod
    def _decimal_or_none(raw: object) -> Decimal | None:
        if raw is None or isinstance(raw, bool):
            return None
        try:
            parsed = Decimal(str(raw))
        except (InvalidOperation, ValueError):
            return None
        return parsed if parsed.is_finite() else None

    @staticmethod
    def _shared_published_theses(
        db: Session, company_ids: list[int]
    ) -> dict[int, ThesisVersion]:
        """Última tesis publicada por empresa, de cualquier tenant (solo lectura)."""
        return CompanySnapshotService._published_theses_by_scope(db, company_ids)[0]

    @staticmethod
    def _published_theses_by_scope(
        db: Session, company_ids: list[int]
    ) -> tuple[dict[int, ThesisVersion], dict[int, ThesisVersion]]:
        """(última publicada por empresa de cualquier tenant, última publicada PROPIA).

        Una sola query: el segundo mapa sale de las mismas filas (las del
        tenant activo), sin leer nada más. La publicada propia, aunque sea
        anterior a un borrador nuevo, gana a la compartida y al borrador.

        La investigación sobre empresas públicas se comparte; la cartera,
        watchlist, notas y alertas no. Se pide el escape explícito del filtro
        de tenant y se filtra por ``published``: nunca se expone un borrador
        de otro workspace.
        """
        if not company_ids:
            return {}, {}
        own_tenant = session_tenant_id(db)
        # UNA fila (la ultima publicada) por empresa, con los payloads grandes
        # diferidos: antes se traian TODAS las versiones publicadas de TODOS los
        # tenants con thesis_markdown/narrative_sections completos, para quedarse
        # con una por empresa (lotes de 50 empresas en /research).
        ranked = (
            select(
                ThesisVersion,
                func.row_number()
                .over(
                    partition_by=ThesisVersion.company_id,
                    order_by=[desc(ThesisVersion.version), desc(ThesisVersion.created_at)],
                )
                .label("rank_"),
                # Ultima publicada PROPIA por empresa, en la misma query:
                # ventana ordenada poniendo primero las del tenant activo.
                func.row_number()
                .over(
                    partition_by=ThesisVersion.company_id,
                    order_by=[
                        desc(case((ThesisVersion.tenant_id == own_tenant, 1), else_=0)),
                        desc(ThesisVersion.version),
                        desc(ThesisVersion.created_at),
                    ],
                )
                .label("own_rank_"),
            )
            .where(
                ThesisVersion.company_id.in_(company_ids),
                ThesisVersion.status == "published",
            )
            .subquery()
        )
        aliased_thesis = aliased(ThesisVersion, ranked)
        rows = db.execute(
            select(aliased_thesis, ranked.c.rank_)
            .where(
                (ranked.c.rank_ == 1)
                | (
                    (ranked.c.own_rank_ == 1)
                    & (aliased_thesis.tenant_id == own_tenant)
                )
            )
            .options(*CompanySnapshotService._defer_payloads(ThesisVersion, aliased_thesis))
            .execution_options(include_all_tenants=True)
        ).all()
        out: dict[int, ThesisVersion] = {
            int(row[0].company_id): row[0] for row in rows if row[1] == 1
        }
        own: dict[int, ThesisVersion] = (
            {
                int(row[0].company_id): row[0]
                for row in rows
                if row[0].tenant_id == own_tenant
            }
            if own_tenant is not None
            else {}
        )
        return out, own

    @staticmethod
    def _recent_changes_many(
        db: Session, company_ids: list[int], per_company: int = 10
    ) -> dict[int, list[ThesisChange]]:
        """Los ultimos ``per_company`` cambios de cada empresa en UNA query."""
        ranked = (
            select(
                ThesisChange,
                func.row_number()
                .over(
                    partition_by=ThesisChange.company_id,
                    order_by=[desc(ThesisChange.created_at), desc(ThesisChange.id)],
                )
                .label("rank_"),
            )
            .where(ThesisChange.company_id.in_(company_ids))
            .subquery()
        )
        aliased_change = aliased(ThesisChange, ranked)
        # ORDER BY externo: la window numera cada particion, pero sin orden
        # de la consulta exterior las filas salen en orden arbitrario.
        rows = db.scalars(
            select(aliased_change)
            .where(ranked.c.rank_ <= per_company)
            .order_by(ranked.c.company_id, desc(ranked.c.created_at), desc(ranked.c.id))
        ).all()
        grouped: dict[int, list[ThesisChange]] = {}
        for row in rows:
            grouped.setdefault(row.company_id, []).append(row)
        return grouped

    @staticmethod
    def _enrich_changes_many(
        db: Session, changes_by_company: dict[int, list[ThesisChange]]
    ) -> dict[int, list[dict]]:
        """Cambios recientes con identidad atribuida de su evento, en lote.

        La misma noticia en dos idiomas genera un ThesisChange por idioma
        (QA ASTS 21-oct-2026: el par ES/EN salía duplicado en «Últimos
        cambios»). ThesisChange no enlaza con NewsEvent; la ResearchReview
        creada con él sí. Dos queries para TODO el lote (reviews + eventos),
        no una por empresa ni por cambio; la agrupación es la misma regla de
        identidad atribuida que «Desde tu última visita» (nunca similitud) y
        conserva las fuentes absorbidas en ``tambien_en`` con su URL.
        """
        all_changes = [change for rows in changes_by_company.values() for change in rows]
        if not all_changes:
            return {cid: [] for cid in changes_by_company}
        review_rows = db.execute(
            select(ResearchReview.thesis_change_id, ResearchReview.news_event_id).where(
                ResearchReview.thesis_change_id.in_([c.id for c in all_changes]),
                ResearchReview.news_event_id.is_not(None),
                *tenant_filters(db, ResearchReview),
            )
        ).all()
        event_id_by_change: dict[int, int] = {}
        for change_id, event_id in review_rows:
            event_id_by_change.setdefault(change_id, event_id)
        event_ids = set(event_id_by_change.values())
        events = (
            {e.id: e for e in db.scalars(select(NewsEvent).where(NewsEvent.id.in_(event_ids))).all()}
            if event_ids
            else {}
        )
        out: dict[int, list[dict]] = {}
        for company_id, rows in changes_by_company.items():
            items: list[ChangeItem] = []
            for orden, change in enumerate(rows):
                event = events.get(event_id_by_change.get(change.id))
                translation = display_translation(event) if event is not None else None
                items.append(
                    ChangeItem(
                        resumen=change.summary,
                        direccion=change.impact_direction,
                        requiere_revision=bool(change.requires_review),
                        fecha=None,
                        orden=orden,
                        news_event_id=event.id if event is not None else None,
                        fuente_url=event.url if event is not None else None,
                        fuente_nombre=event.source if event is not None else None,
                        titular_original=original_headline(event) if event is not None else None,
                        traduccion_titular=(
                            translation["text"]
                            if isinstance(translation, dict) and isinstance(translation.get("text"), str)
                            else None
                        ),
                        extra={"change": change},
                    )
                )
            out[company_id] = []
            for item in group_change_items(items):
                change = item.extra["change"]
                out[company_id].append(
                    {
                        "id": change.id,
                        "company_id": change.company_id,
                        "change_type": change.change_type,
                        "impact_direction": change.impact_direction,
                        "materiality_score": change.materiality_score,
                        "summary": change.summary,
                        "affected_metrics": change.affected_metrics or [],
                        "requires_review": item.requiere_revision,
                        "created_at": change.created_at,
                        "fuente_url": item.fuente_url,
                        "fuente_nombre": item.fuente_nombre,
                        "tambien_en": item.tambien_en or None,
                    }
                )
        return out

    @staticmethod
    def _counts_many(db: Session, company_ids: list[int]) -> dict[int, dict[str, int]]:
        """Los 8 conteos por empresa: una query GROUP BY por tabla, no por empresa."""

        # F315: medido en SQLAlchemy 2.1.6, with_loader_criteria SI alcanza
        # a los agregados (func.count() select_from); aun asi TODAS las
        # entidades tenant-owned se filtran explicitamente, no solo
        # documents, como segunda capa y fail-closed. Company es global y
        # compartida entre tenants; sin ninguna de las dos capas un snapshot
        # sumaba los facts/metrics/claims/versions/reviews/alerts de otros
        # tenants.
        tenant_id = db.info.get("tenant_id")

        def grouped(entity: type, *extra_where) -> dict[int, int]:
            stmt = (
                select(entity.company_id, func.count())
                .where(entity.company_id.in_(company_ids), *extra_where)
                .group_by(entity.company_id)
            )
            if tenant_id is not None:
                stmt = stmt.where(entity.tenant_id == tenant_id)
            return {int(cid): int(n) for cid, n in db.execute(stmt).all()}

        facts = resolved_snapshot_counts(
            db,
            FinancialFact,
            company_ids,
            public_where=(public_financial_fact_filter(),),
        )
        calculated_metrics = resolved_snapshot_counts(
            db,
            CalculatedMetric,
            company_ids,
            ok_column=CalculatedMetric.status,
        )
        # F304: el contador debe contar lo que la ficha deja VER. La lista de
        # documentos colapsa las re-ingestas del mismo filing de archivo
        # (without_archive_duplicates); contar filas crudas declaraba el
        # doble de documentos de los accesibles (KO: «DOCUMENTOS 40» con 20
        # enlaces). Misma regla de visibilidad que la lista y que
        # /documents/count.
        documents_stmt = without_archive_duplicates(
            select(Document.company_id, func.count())
            .where(Document.company_id.in_(company_ids))
            .group_by(Document.company_id),
            company_ids=company_ids,
            # El statement se acota a este tenant justo debajo: el ranking tambien.
            tenant_id=tenant_id,
        )
        # El filtro explícito es segunda capa sobre with_loader_criteria
        # (que medido en SQLAlchemy 2.1.6 SI alcanza a los agregados):
        # sin ninguna de las dos capas una empresa compartida entre
        # tenants sumaría los documentos de todos. Mismo patrón que
        # /documents/count.
        if tenant_id is not None:
            documents_stmt = documents_stmt.where(Document.tenant_id == tenant_id)
        documents = {int(cid): int(n) for cid, n in db.execute(documents_stmt).all()}
        claims = grouped(Claim)
        thesis_versions = grouped(ThesisVersion)
        model_versions = grouped(FundamentalModelVersion)
        open_reviews = grouped(
            ResearchReview, ResearchReview.status.in_(["open", "in_progress"])
        )
        open_alerts = grouped(
            ResearchAlert, ResearchAlert.status.in_(["open", "snoozed"])
        )
        return {
            company_id: {
                "facts": facts.get(company_id, 0),
                "calculated_metrics": calculated_metrics.get(company_id, 0),
                "documents": documents.get(company_id, 0),
                "claims": claims.get(company_id, 0),
                "thesis_versions": thesis_versions.get(company_id, 0),
                "model_versions": model_versions.get(company_id, 0),
                "open_reviews": open_reviews.get(company_id, 0),
                "open_alerts": open_alerts.get(company_id, 0),
            }
            for company_id in company_ids
        }

    def _assemble(
        self,
        company: Company,
        thesis: ThesisVersion | None,
        model: FundamentalModelVersion | None,
        valuation_model: ValuationModel | None,
        recent_changes: list[dict],
        counts: dict[str, int],
        in_portfolio: bool = False,
        shared_thesis: bool = False,
        valuation_output_payload: dict | None = None,
    ) -> CompanySnapshotOut:
        missing: list[str] = []
        if counts["documents"] == 0:
            missing.append("documents")
        if counts["facts"] == 0:
            missing.append("financial_facts")
        if thesis is None:
            missing.append("thesis")
        if model is None:
            missing.append("long_term_model")

        review_required = counts["open_reviews"] > 0 or counts["open_alerts"] > 0
        completed = 4 - len(missing)
        score = completed * 20
        if counts["calculated_metrics"] > 0:
            score += 10
        if counts["claims"] > 0:
            score += 10
        # Anti-falsa-seguridad: sin tesis no hay nota alta aunque haya
        # hechos+documentos+modelo (era 70/100 con 0 afirmaciones y sin
        # tesis). Sin afirmaciones tampoco se supera el notable.
        # Ponderación: 20 por capa (docs, facts, tesis, modelo) +10 métricas +10 claims.
        if thesis is None:
            score = min(score, 59)
        elif counts["claims"] == 0:
            score = min(score, 69)
        # Coherencia indice/ficha (auditoria 14-dic): «Capas 100/100» no
        # puede convivir con sector sin dato ni con una tesis sin publicar.
        # La clasificacion no es una capa de research, pero sin ella la
        # ficha no esta completa; y un borrador no es una tesis publicada.
        classification_missing = all(
            (value or "").strip().casefold() in {"", "unknown"}
            for value in (company.sector, company.industry)
        )
        thesis_unpublished = thesis is not None and thesis.status != "published"
        if classification_missing or thesis_unpublished:
            score = min(score, 89)
        if counts["documents"] == counts["facts"] == counts["claims"] == 0:
            health_status = "empty"
        elif review_required:
            health_status = "review_required"
        elif missing or counts["claims"] == 0 or classification_missing or thesis_unpublished:
            # Sin afirmaciones el score queda topado (<=69): la etiqueta debe
            # acompañar al numero; "healthy" con nota topada era contradictorio.
            health_status = "incomplete"
        else:
            health_status = "healthy"

        margin_fields = {
            "margin_of_safety": None,
            "archived_margin_of_safety": thesis.margin_of_safety if thesis else None,
            "margin_of_safety_convention": (thesis.valuation_basis or {}).get("margin_of_safety_convention") if thesis else None,
            "margin_of_safety_status": "missing" if thesis is None or thesis.margin_of_safety is None else "unknown_convention",
        }
        if thesis and thesis.margin_of_safety is not None and margin_convention_known(thesis.valuation_basis):
            margin_fields["margin_of_safety"] = thesis.margin_of_safety
            margin_fields["margin_of_safety_status"] = known_margin_status(thesis.status)
        thesis_summary = None
        if thesis is not None:
            thesis_summary = {
                "id": thesis.id,
                "version": thesis.version,
                "status": thesis.status,
                "shared": shared_thesis,
                "executive_summary": thesis.executive_summary,
                "rating": thesis.rating,
                "current_price": thesis.current_price,
                "bear_value": thesis.bear_value,
                "base_value": thesis.base_value,
                "bull_value": thesis.bull_value,
                "expected_value": thesis.expected_value,
                **margin_fields,
                "data_confidence_score": thesis.data_confidence_score,
                "source_coverage_score": thesis.source_coverage_score,
                "hypothesis": getattr(thesis, "hypothesis", None),
                "catalysts": getattr(thesis, "catalysts", None),
                "invalidation_criteria": getattr(thesis, "invalidation_criteria", None),
                "scenario_probabilities": getattr(thesis, "scenario_probabilities", None),
                "created_at": thesis.created_at,
            }

            # Una tesis publicada compartida ya pasó la puerta de publicación:
            # el modelo del tenant actual puede no existir y no debe retenerla.
            thesis_summary = withhold_thesis_payload(
                thesis_summary,
                thesis,
                None if shared_thesis else model_withheld_reason(thesis, model),
            )

            if thesis_summary["margin_of_safety_status"] != "withheld":
                thesis_summary["decision_valuation"] = snapshot_valuation_units(company, thesis)

        if thesis_summary and thesis_summary["margin_of_safety_status"] == "withheld":
            margin_fields = {key: thesis_summary[key] for key in margin_fields}

        thesis_basis = thesis.valuation_basis if thesis and isinstance(thesis.valuation_basis, dict) else {}
        thesis_withheld = bool(thesis_summary and thesis_summary.get("margin_of_safety_status") == "withheld")
        thesis_published = thesis is not None and thesis.status == "published" and not thesis_withheld
        thesis_date = _as_date(thesis.updated_at or thesis.created_at) if thesis is not None else None
        thesis_fresh = (
            thesis_published
            and thesis_date is not None
            and (date.today() - thesis_date).days <= THESIS_MAX_AGE_DAYS
        )

        # Valores ADR-safe de la tesis si es utilizable (publicada vigente o borrador visible).
        thesis_bear = (
            self._decimal_or_none(listed_scenario_value(thesis_basis, "bear", thesis_summary["bear_value"]))
            if thesis_summary and not thesis_withheld
            else None
        )
        thesis_base = (
            self._decimal_or_none(listed_scenario_value(thesis_basis, "base", thesis_summary["base_value"]))
            if thesis_summary and not thesis_withheld
            else None
        )
        thesis_bull = (
            self._decimal_or_none(listed_scenario_value(thesis_basis, "bull", thesis_summary["bull_value"]))
            if thesis_summary and not thesis_withheld
            else None
        )
        thesis_expected = (
            self._decimal_or_none(listed_scenario_value(thesis_basis, "expected", thesis_summary["expected_value"]))
            if thesis_summary and not thesis_withheld
            else None
        )

        # Valores ADR-safe del motor persistido (final/draft) cuando existe payload.
        engine_payload = (
            valuation_output_payload
            if valuation_model is not None
            and valuation_model.status in ("final", "draft")
            and isinstance(valuation_output_payload, dict)
            else None
        )
        engine_expected = (
            self._decimal_or_none(
                listed_scenario_value(
                    engine_payload,
                    "expected",
                    engine_payload.get("expected_value") or engine_payload.get("base_value"),
                )
            )
            if engine_payload is not None
            else None
        )
        engine_bear = (
            self._decimal_or_none(listed_scenario_value(engine_payload, "bear", engine_payload.get("bear_value")))
            if engine_payload is not None
            else None
        )
        engine_base = (
            self._decimal_or_none(listed_scenario_value(engine_payload, "base", engine_payload.get("base_value")))
            if engine_payload is not None
            else None
        )
        engine_bull = (
            self._decimal_or_none(listed_scenario_value(engine_payload, "bull", engine_payload.get("bull_value")))
            if engine_payload is not None
            else None
        )
        engine_has_value = engine_expected is not None and engine_expected > 0
        engine_is_final = valuation_model is not None and valuation_model.status == "final" and engine_has_value

        # Alineado con fair_value_service.resolve_fair_values:
        # tesis publicada vigente > motor final > tesis publicada (antigua) > motor orientativo.
        use_engine_summary = (
            (engine_is_final and (not thesis_fresh or thesis_expected is None))
            or (
                not thesis_published
                and engine_has_value
                and (thesis is None or not thesis_withheld)
            )
        )

        if use_engine_summary and engine_payload is not None and valuation_model is not None:
            val_current_price = self._decimal_or_none(engine_payload.get("current_price")) or (
                thesis.current_price if thesis and not thesis_withheld else None
            )
            val_bear = engine_bear
            val_base = engine_base
            val_bull = engine_bull
            val_expected = engine_expected
            engine_trace = engine_payload.get("trace") if isinstance(engine_payload.get("trace"), dict) else {}
            engine_mos = self._decimal_or_none(engine_payload.get("margin_of_safety"))
            val_margin_fields = {
                "margin_of_safety": None,
                "archived_margin_of_safety": engine_mos,
                "margin_of_safety_convention": engine_trace.get("margin_of_safety_convention"),
                "margin_of_safety_status": (
                    "missing" if engine_mos is None else "unknown_convention"
                ),
            }
            if engine_mos is not None and margin_convention_known(engine_trace):
                val_margin_fields["margin_of_safety"] = engine_mos
                val_margin_fields["margin_of_safety_status"] = known_margin_status(valuation_model.status)
        else:
            val_current_price = thesis.current_price if thesis and not thesis_withheld else None
            val_bear = thesis_bear
            val_base = thesis_base
            val_bull = thesis_bull
            val_expected = thesis_expected
            val_margin_fields = margin_fields

        model_summary = None
        if model is not None:
            model_summary = {
                "id": model.id,
                "version": model.version,
                "engine_version": model.engine_version,
                "algorithm_version": model.algorithm_version,
                "framework_key": model.framework_key,
                "horizon_years": model.horizon_years,
                "status": model.status,
                "publishable": model.publishable,
                "input_fingerprint": model.input_fingerprint,
                "forecast_fingerprint": model.forecast_fingerprint,
                "market_snapshot_fingerprint": model.market_snapshot_fingerprint,
                "valuation_snapshot_fingerprint": model.valuation_snapshot_fingerprint,
                "code_commit_sha": model.code_commit_sha,
                "scenario_probabilities": {
                    str(key): float(value) if value is not None else None
                    for key, value in (model.scenario_probabilities or {}).items()
                },
                "created_at": model.created_at,
            }

        return CompanySnapshotOut.model_validate(
            {
                "company": company,
                "in_portfolio": in_portfolio,
                "latest_thesis": thesis_summary,
                "valuation_summary": {
                    "model_id": valuation_model.id if valuation_model else None,
                    "model_type": (
                        valuation_model.model_type
                        if valuation_model
                        else company.valuation_model
                    ),
                    "version": valuation_model.version if valuation_model else None,
                    "status": (
                        valuation_model.status if valuation_model else "not_generated"
                    ),
                    "current_price": val_current_price,
                    "bear_value": val_bear,
                    "base_value": val_base,
                    "bull_value": val_bull,
                    "expected_value": val_expected,
                    **val_margin_fields,
                    "updated_at": (
                        valuation_model.updated_at if valuation_model else None
                    ),
                },
                "model_summary": model_summary,
                "research_health": {
                    "score": min(100, score),
                    "status": health_status,
                    "missing": missing,
                    "review_required": review_required,
                },
                "counts": counts,
                "recent_changes": recent_changes,
            },
            from_attributes=True,
        )

    @staticmethod
    def _counts(db: Session, company_id: int) -> dict[str, int]:
        """Los 8 conteos en UNA sola query (anti 8 round-trips por snapshot)."""
        # Filtro de tenant explicito: segunda capa y fail-closed; medido
        # en SQLAlchemy 2.1.6, with_loader_criteria SI alcanza a los
        # agregados func.count().select_from(...) — ver _counts_many.
        tenant_id = db.info.get("tenant_id")
        documents_subquery = without_archive_duplicates(
            select(func.count()).select_from(Document).where(Document.company_id == company_id),
            company_ids=[company_id],
        )
        if tenant_id is not None:
            documents_subquery = documents_subquery.where(Document.tenant_id == tenant_id)

        # F315: las 7 entidades tenant-owned se cuentan con filtro de
        # tenant explícito como segunda capa (medido en SQLAlchemy 2.1.6,
        # los agregados SI heredan with_loader_criteria); Company es global
        # y compartida entre tenants.
        def scoped_count(entity: type, *extra_where):
            stmt = (
                select(func.count())
                .select_from(entity)
                .where(entity.company_id == company_id, *extra_where)
            )
            if tenant_id is not None:
                stmt = stmt.where(entity.tenant_id == tenant_id)
            return stmt.scalar_subquery()

        row = db.execute(
            select(
                scoped_count(FinancialFact).label("facts"),
                scoped_count(CalculatedMetric).label("calculated_metrics"),
                documents_subquery.scalar_subquery().label("documents"),
                scoped_count(Claim).label("claims"),
                scoped_count(ThesisVersion).label("thesis_versions"),
                scoped_count(FundamentalModelVersion).label("model_versions"),
                scoped_count(
                    ResearchReview,
                    ResearchReview.status.in_(["open", "in_progress"]),
                ).label("open_reviews"),
                scoped_count(
                    ResearchAlert,
                    ResearchAlert.status.in_(["open", "snoozed"]),
                ).label("open_alerts"),
            )
        ).one()
        facts_count = int(row.facts or 0)
        calculated_metrics_count = int(row.calculated_metrics or 0)
        if tenant_id is not None:
            if facts_count == 0:
                facts_count = resolved_snapshot_counts(
                    db,
                    FinancialFact,
                    [company_id],
                    public_where=(public_financial_fact_filter(),),
                ).get(company_id, 0)
            if calculated_metrics_count == 0:
                calculated_metrics_count = resolved_snapshot_counts(
                    db,
                    CalculatedMetric,
                    [company_id],
                    ok_column=CalculatedMetric.status,
                ).get(company_id, 0)
        return {
            "facts": facts_count,
            "calculated_metrics": calculated_metrics_count,
            "documents": int(row.documents or 0),
            "claims": int(row.claims or 0),
            "thesis_versions": int(row.thesis_versions or 0),
            "model_versions": int(row.model_versions or 0),
            "open_reviews": int(row.open_reviews or 0),
            "open_alerts": int(row.open_alerts or 0),
        }
