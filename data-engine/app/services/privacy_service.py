"""Ciclo de vida de la cuenta: export completo y borrado compensado.

El principal firmado resuelve el tenant; ningun identificador del cliente
decide que se exporta o se borra. El borrado no publica exito hasta que la
base de datos, el almacen de objetos/vectores y la cache LLM del tenant estan
limpios, y deja un tombstone por external_id que impide recrear el tenant.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import Base, SessionLocal, engine
from app.core.tenancy import tenant_filters
from app.llm.response_cache import purge_llm_response_cache
from app.models import (
    AlertDelivery,
    AlertRule,
    AlertSubscription,
    AnalystNote,
    ApiKey,
    BudgetUsage,
    CalendarFeedToken,
    CashBalance,
    CashDailySnapshot,
    ChatSession,
    ChatTelemetryEvent,
    Claim,
    ClaimEvidence,
    CommunityProfile,
    CommunityThesisAdoption,
    CommunityThesisComment,
    CommunityThesisCommentReport,
    CommunityThesisCorrection,
    CommunityThesisEntitlement,
    CommunityThesisLike,
    CommunityThesisPublication,
    CompanyForumSanction,
    CompanyPost,
    CompanyPostReport,
    CompanyPostVote,
    CriptoPaperTrade,
    CustomMetricDefinition,
    DailyBrief,
    DcaAlertOverride,
    DcaAlertSettings,
    DcaEvaluationRun,
    DcaSignalState,
    DecisionJournalEntry,
    DecisionLedgerEntry,
    DecisionLesson,
    DeclaredInputValue,
    Document,
    DriverAssumptionVersion,
    EmailPreference,
    ExpectationReview,
    FinancialGoal,
    FundamentalAssumption,
    FxConversion,
    IBKRConnection,
    IbkrRawRow,
    IBKRSyncReceipt,
    InferredInput,
    InvestmentCaseStudy,
    InvestmentPlan,
    InvestmentPrinciple,
    KnowledgeCollection,
    KnowledgeDocument,
    KnowledgeGraphEdge,
    KnowledgeGraphNode,
    KnowledgeRagParent,
    KnowledgeRagSource,
    ManualNetWorthItem,
    MemoryItem,
    PaperTrade,
    PersonalFinanceEntry,
    PersonalFinanceSettings,
    PlanContribution,
    Portfolio,
    PortfolioDailySnapshot,
    Position,
    PositionDailySnapshot,
    PrivacyAuditEvent,
    ProductEvent,
    PushPreference,
    PushSubscription,
    RecommendationSnapshot,
    ResearchAlert,
    ResearchReview,
    ResearchSession,
    SavedScreen,
    SessionBriefingPreference,
    SharedList,
    StrategyLabPreregistration,
    TaxReport,
    TelegramChatBinding,
    TelegramPreference,
    Tenant,
    TenantLLMSettings,
    TenantProviderSettings,
    ThesisChange,
    ThesisCollection,
    ThesisCollectionItem,
    ThesisComment,
    ThesisCommentLike,
    ThesisCommentReport,
    ThesisDiff,
    ThesisEdge,
    ThesisFork,
    ThesisImprovementProposal,
    ThesisInvestorFollow,
    ThesisNode,
    ThesisOfficialFactSnapshot,
    ThesisProjectionYear,
    ThesisRealizedReturn,
    ThesisSection,
    ThesisShareLink,
    ThesisSocialNotification,
    ThesisSubscription,
    ThesisVersion,
    ThesisVote,
    ThesisWatchEvent,
    ThesisWatchItem,
    Transaction,
    UserEmailBinding,
    ValuationAssumption,
    ValueDriver,
    WatchItem,
    WorkflowRun,
    WorkflowStepRun,
)
from app.services.document_store import DocumentStore
from app.services.rag import RAGIndex

logger = logging.getLogger(__name__)


class PrivacyConfirmationError(ValueError):
    """La frase de confirmacion no coincide; nunca se toca ningun dato."""


class PrivacyPartialFailure(RuntimeError):
    """La limpieza externa no termino: no se publica un 200 ni se borra SQL."""

    def __init__(self, failures: list[str]) -> None:
        super().__init__("External privacy cleanup did not complete")
        self.failures = tuple(failures)

SENSITIVE_COLUMNS = {
    "tenant_id",
    "storage_uri",
    "token_hash",
    "key_hash",
    "chat_id",
    "endpoint",
    "endpoint_hash",
    "p256dh",
    "auth_secret",
    "qdrant_point_id",
    "password",
    "secret",
    "api_key",
    "api_key_ciphertext",
    "api_key_last4",
    "token_ciphertext",
    "password_hash",
    "refresh_token",
    "access_token",
    # Identificadores de OTROS usuarios (a quien sigue el tenant) y retos de
    # vinculacion: no son datos del titular ni deben viajar en su export.
    "followed_user_id",
    "followed_tenant_id",
    "target_tenant_id",
    "candidate_chat_id",
}

# Categorias pedidas por privacidad. No se incluyen las tablas derivadas del
# mercado (hechos, metricas ni chunks crudos) porque no son datos aportados por
# el usuario y multiplicarian el tamano sin valor de portabilidad.
EXPORT_TABLES: tuple[tuple[str, Any], ...] = (
    ("ibkr_raw_rows", IbkrRawRow),
    ("fx_conversions", FxConversion),
    ("dca_signal_states", DcaSignalState),
    ("dca_evaluation_runs", DcaEvaluationRun),
    ("tenant_llm_settings", TenantLLMSettings),
    ("tenant_provider_settings", TenantProviderSettings),
    ("budget_usage", BudgetUsage),
    ("workflow_runs", WorkflowRun),
    ("workflow_step_runs", WorkflowStepRun),
    ("portfolios", Portfolio),
    ("positions", Position),
    ("transactions", Transaction),
    ("cash_balances", CashBalance),
    ("manual_net_worth_items", ManualNetWorthItem),
    ("portfolio_snapshots", PortfolioDailySnapshot),
    ("position_snapshots", PositionDailySnapshot),
    ("cash_snapshots", CashDailySnapshot),
    ("watchlist", WatchItem),
    ("dca_alert_overrides", DcaAlertOverride),
    ("thesis_versions", ThesisVersion),
    # Evidencia oficial congelada de cada versión. No es el catálogo de
    # hechos vivos: reconstruirla hoy cambiaría el historial del titular.
    ("thesis_official_fact_snapshots", ThesisOfficialFactSnapshot),
    ("thesis_sections", ThesisSection),
    ("thesis_votes", ThesisVote),
    ("company_posts", CompanyPost),
    ("company_post_reports", CompanyPostReport),
    ("company_post_votes", CompanyPostVote),
    ("company_forum_sanctions", CompanyForumSanction),
    ("thesis_comments", ThesisComment),
    ("thesis_collections", ThesisCollection),
    ("thesis_collection_items", ThesisCollectionItem),
    ("thesis_comment_likes", ThesisCommentLike),
    ("thesis_forks", ThesisFork),
    ("thesis_improvement_proposals", ThesisImprovementProposal),
    ("thesis_social_notifications", ThesisSocialNotification),
    ("thesis_subscriptions", ThesisSubscription),
    ("thesis_comment_reports", ThesisCommentReport),
    ("thesis_diffs", ThesisDiff),
    ("thesis_changes", ThesisChange),
    ("claims", Claim),
    ("claim_evidence", ClaimEvidence),
    ("alert_rules", AlertRule),
    ("alerts", ResearchAlert),
    ("alert_subscriptions", AlertSubscription),
    ("push_preferences", PushPreference),
    ("push_subscriptions", PushSubscription),
    ("knowledge_collections", KnowledgeCollection),
    ("knowledge_documents", KnowledgeDocument),
    ("knowledge_rag_sources", KnowledgeRagSource),
    ("knowledge_rag_parents", KnowledgeRagParent),
    ("investment_principles", InvestmentPrinciple),
    ("investment_case_studies", InvestmentCaseStudy),
    ("knowledge_graph_nodes", KnowledgeGraphNode),
    ("knowledge_graph_edges", KnowledgeGraphEdge),
    ("memory_items", MemoryItem),
    ("research_sessions", ResearchSession),
    ("chat_sessions", ChatSession),
    ("documents", Document),
    ("investment_plans", InvestmentPlan),
    ("plan_contributions", PlanContribution),
    # Finanzas personales (0196): saldo fuera del bróker, colchón e
    # ingresos/gastos declarados por el titular; sin secretos.
    ("personal_finance_settings", PersonalFinanceSettings),
    ("personal_finance_entries", PersonalFinanceEntry),
    ("tax_reports", TaxReport),
    ("decision_journal_entries", DecisionJournalEntry),
    ("decision_lessons", DecisionLesson),
    ("expectation_reviews", ExpectationReview),
    ("research_reviews", ResearchReview),
    ("paper_trades", PaperTrade),
    ("chat_telemetry_events", ChatTelemetryEvent),
    ("product_events", ProductEvent),
    ("saved_screens", SavedScreen),
    ("custom_metric_definitions", CustomMetricDefinition),
    # Ajustes y consentimientos de canal (antes ausentes: el export decia
    # «ajustes» pero no llevaba ni DCA ni preferencias de correo/Telegram).
    ("dca_alert_settings", DcaAlertSettings),
    ("email_preferences", EmailPreference),
    ("user_email_bindings", UserEmailBinding),
    ("telegram_chat_bindings", TelegramChatBinding),
    ("telegram_preferences", TelegramPreference),
    ("session_briefing_preferences", SessionBriefingPreference),
    ("calendar_feed_tokens", CalendarFeedToken),
    ("thesis_share_links", ThesisShareLink),
    ("alert_deliveries", AlertDelivery),
    ("daily_briefs", DailyBrief),
    # Conexiones del usuario (sin el token cifrado: SENSITIVE_COLUMNS).
    ("ibkr_connections", IBKRConnection),
    ("ibkr_sync_receipts", IBKRSyncReceipt),
    ("crypto_paper_trades", CriptoPaperTrade),
    ("thesis_investor_follows", ThesisInvestorFollow),
    # Trabajo de investigacion del usuario: grafo de tesis, supuestos
    # declarados/inferidos y notas. Sin esto la portabilidad perdia la tesis
    # estructurada aunque llevara sus versiones en texto.
    ("thesis_nodes", ThesisNode),
    ("thesis_edges", ThesisEdge),
    ("thesis_projection_years", ThesisProjectionYear),
    ("thesis_realized_returns", ThesisRealizedReturn),
    ("declared_input_values", DeclaredInputValue),
    ("inferred_inputs", InferredInput),
    ("value_drivers", ValueDriver),
    ("driver_assumption_versions", DriverAssumptionVersion),
    ("fundamental_assumptions", FundamentalAssumption),
    ("valuation_assumptions", ValuationAssumption),
    ("analyst_notes", AnalystNote),
    ("strategy_lab_preregistrations", StrategyLabPreregistration),
    # Seguimiento de hitos de la tesis viva: el item deriva de la version
    # publicada, pero su estado y la decision del usuario sobre cada
    # evidencia (decision/decided_at) no se recalculan desde el resto del
    # export; sin secretos en ninguna de las dos tablas.
    ("thesis_watch_items", ThesisWatchItem),
    ("thesis_watch_events", ThesisWatchEvent),
    # Foto diaria congelada de la recomendacion («que dijimos», 0182): no es
    # recalculable (la senal de ese dia y su resultado a horizontes no se
    # reconstruyen desde el estado actual), asi que viaja como el resto del
    # historico del titular. Sin secretos en la tabla.
    ("recommendation_snapshots", RecommendationSnapshot),
    # Libro de decisiones (0185): lo que se dijo congelado y su resultado;
    # no recalculable desde el estado actual. Sin secretos en la tabla.
    ("decision_ledger_entries", DecisionLedgerEntry),
    # P6: listas compartibles/carteras modelo (sin token_hash: sensible) y
    # objetivos financieros declarados por el titular.
    ("shared_lists", SharedList),
    # Perfil inversor opt-in: viaja con el titular; sin secretos.
    ("community_profiles", CommunityProfile),
    ("financial_goals", FinancialGoal),
    # Comunidad de tesis (0189): publicaciones, adopciones y derechos del
    # titular; las correcciones citan fragmentos de su tesis, asi que
    # tambien viajan. Sin secretos en ninguna de las cuatro tablas.
    ("community_thesis_publications", CommunityThesisPublication),
    ("community_thesis_adoptions", CommunityThesisAdoption),
    ("community_thesis_entitlements", CommunityThesisEntitlement),
    ("community_thesis_corrections", CommunityThesisCorrection),
    # Social sobre tesis subidas (0192): comentarios y me gusta del titular.
    ("community_thesis_comments", CommunityThesisComment),
    ("community_thesis_comment_reports", CommunityThesisCommentReport),
    ("community_thesis_likes", CommunityThesisLike),
    # Claves API del titular (0188): nombre, prefijo publico, scopes y
    # caducidad viajan; key_hash nunca (SENSITIVE_COLUMNS). Sin esta fila
    # la tabla quedaba sin clasificar y el test de deriva en rojo.
    ("api_keys", ApiKey),
)

# Tablas con tenant_id que NO viajan en el export, con el motivo. El test de
# deriva (test_privacy_export_completeness) exige que TODA tabla de tenant
# este en EXPORT_TABLES o aqui: una tabla nueva sin clasificar rompe el test
# en vez de quedar fuera del RGPD en silencio. El borrado de cuenta si las
# purga todas (_tenant_scoped_tables no usa esta lista).
EXPORT_EXCLUDED_TABLES: dict[str, str] = {
    # Datos de mercado/fuentes externas (tenant_id es procedencia, no autoria;
    # son reproducibles desde la fuente y multiplicarian el export).
    **dict.fromkeys(("analyst_consensus_snapshots", "bottleneck_discovery", "bottleneck_signal", "call_claims", "catalysts", "company_kpis", "corporate_actions", "cripto_funding", "cripto_oi_snapshots", "cripto_velas", "crypto_signals", "dividend_records", "earnings_runs", "external_claims", "fact_anchors", "fact_revisions", "fcc_filings", "financial_facts", "financial_statements", "form144_notices", "fund_managers", "fx_rates", "insider_filings", "insider_transactions", "investor_movements", "investor_positions", "itu_notices", "kpi_extraction_candidates", "management_promises", "manager_holdings", "market_bars", "market_gaps", "news_events", "peer_relationships", "primary_source_records", "schedule_13dg_filings", "transcripts"), "dato de mercado/fuente externa, no aportado por el usuario"),
    # Derivados del motor: se recalculan desde los datos exportados.
    **dict.fromkeys(("alert_analyses", "calculated_metrics", "evidence_suggestions", "fundamental_drivers", "fundamental_forecasts", "fundamental_model_versions", "fundamental_valuation_snapshots", "management_alignment_snapshots", "moat_assessments", "model_runs", "portfolio_move_digests", "propick_candidates", "propick_reviews", "propick_runs", "propick_snapshots", "red_team_runs", "risk_events", "saved_screen_matches", "source_audits", "strategy_lab_holdout_entries", "strategy_lab_verdicts", "thesis_argument_checks", "valuation_level_states", "valuation_models", "valuation_outputs"), "derivado recalculable del motor"),
    # Fragmentos crudos: viaja el documento y su recuento (chunk_count), no el
    # troceado interno del indice.
    "document_chunks": "fragmento interno; viajan metadatos y chunk_count",
    "knowledge_chunks": "fragmento interno; viajan metadatos y chunk_count",
    # Operativa interna / seguridad.
    "audit_logs": "registro de seguridad interno (incluye IP); acceso por solicitud",
    "connector_states": "estado interno de sincronizacion",
    "processing_jobs": "cola interna de trabajos",
    "telegram_link_challenges": "reto efimero de vinculacion con hash de token",
    "thesis_investor_follow_events": "contador antiabuso sin destinatario",
}

DELETE_CONFIRMATION = "ELIMINAR MI CUENTA"

# Tipos de aviso cuyo titulo/cuerpo copian texto o identidad de un tercero.
_THIRD_PARTY_NOTIFICATION_KINDS = frozenset({
    "author_comment", "author_forum_post", "author_thesis", "forum_reply",
    "thesis_update", "proposal_received", "proposal_decided",
})


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {
            str(key): _json_value(item) for key, item in value.items()
            if str(key).lower() not in SENSITIVE_COLUMNS
            and not any(part in str(key).lower() for part in ("ciphertext", "password", "secret", "api_key", "access_token", "refresh_token"))
        }
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return value


def _dump_row(row: Any) -> dict[str, Any]:
    """Serializa columnas mapeadas, no atributos homonimos de SQLAlchemy.

    ``mapped_column("metadata", ...)`` expone la columna como ``metadata``
    pero el atributo ORM es ``metadata_``: leer ``row.metadata`` devolveria
    ``Base.metadata`` (un MetaData no serializable). Se resuelve la propiedad
    real via mapper.
    """
    mapper = row.__mapper__
    data: dict[str, Any] = {}
    for column in row.__table__.columns:
        attribute = mapper.get_property_by_column(column).key
        if column.name in SENSITIVE_COLUMNS or attribute in SENSITIVE_COLUMNS:
            continue
        data[column.name] = _json_value(getattr(row, attribute))
    return data


def _tenant_scoped_tables(connection) -> list[sa.Table]:
    """Tablas a purgar cuando un tenant borra su cuenta, hijos primero.

    Incluye las tablas de los modelos y, ademas, cualquier tabla REAL de la
    base con ``tenant_id`` que los modelos ya no conocen: migraciones viejas
    crearon tablas (p. ej. ``thesis_backtest_runs``) cuyo modelo desaparecio,
    y enumerar solo ``Base.metadata`` dejaba sus filas fuera del borrado de
    cuenta. MEDIDO: 7 tablas asi en la cadena 0001->0115.

    Las tablas sin modelo se borran primero y en orden hijos-primero segun
    sus propias FKs (reflejadas por nombre, sin resolver a tablas de modelo):
    pueden tener FKs NO ACTION hacia tablas de modelo, y ningun modelo las
    referencia a ellas.
    """
    model_tables = [
        table
        for table in reversed(Base.metadata.sorted_tables)
        if "tenant_id" in table.columns and table.name != "tenants"
    ]
    known = {table.name for table in Base.metadata.sorted_tables}
    inspector = sa.inspect(connection)
    dead_names = {
        name
        for name in inspector.get_table_names()
        if name not in known
        and any(col["name"] == "tenant_id" for col in inspector.get_columns(name))
    }
    if not dead_names:
        return model_tables
    deps = {
        name: {
            fk["referred_table"]
            for fk in inspector.get_foreign_keys(name)
            if fk["referred_table"] in dead_names
        }
        for name in dead_names
    }
    ordered_names: list[str] = []
    pending = dict(deps)
    while pending:
        ready = sorted(n for n, d in pending.items() if not (d - set(ordered_names)))
        if not ready:  # ciclo entre tablas muertas: orden alfabetico estable
            ready = [sorted(pending)[0]]
        ordered_names.extend(ready)
        for n in ready:
            pending.pop(n)
    md = sa.MetaData()
    dead_tables = [
        sa.Table(name, md, autoload_with=connection) for name in reversed(ordered_names)
    ]
    return dead_tables + model_tables


class PrivacyService:
    def export_account(self, db: Session) -> dict[str, Any]:
        """Exporta los datos del tenant de la sesion, nunca de otro."""
        tenant_id = db.info.get("tenant_id")
        user_id = db.info.get("user_id")
        if tenant_id is None:
            raise ValueError("Tenant context is required to export the account")
        tenant = db.get(Tenant, tenant_id)
        metadata = dict((tenant.metadata_ if tenant else {}) or {})
        # `created_by` es un id interno de autenticacion, no un dato portable.
        metadata.pop("created_by", None)
        data: dict[str, Any] = {
            "schema_version": 3,
            "generated_at": datetime.now(UTC).isoformat(),
            "profile": {
                "tenant": tenant.name if tenant else None,
                "status": tenant.status if tenant else None,
                "created_at": (
                    tenant.created_at.isoformat()
                    if tenant and tenant.created_at
                    else None
                ),
                "metadata": _json_value(metadata),
            },
            "settings": {
                "tax_declarant": _json_value(metadata.get("tax_declarant")),
                "note": (
                    "El plan y sus aportaciones viajan en investment_plans y "
                    "plan_contributions."
                ),
            },
        }
        for key, model in EXPORT_TABLES:
            stmt = select(model).where(*tenant_filters(db, model)).order_by(model.id)
            if model is CommunityThesisCommentReport:
                # A shared workspace is not permission to reveal who reported a comment.
                stmt = stmt.where(CommunityThesisCommentReport.user_id == user_id)
            rows = db.scalars(stmt).all()
            data[key] = [_dump_row(row) for row in rows]
        # Las notificaciones propias copian texto de terceros (comentario,
        # post, resumen de tesis ajena, propuesta): el export del titular
        # conserva tipo/fecha/lectura, no el texto de otra persona.
        for row in data.get("thesis_social_notifications", []):
            if row.get("kind") in _THIRD_PARTY_NOTIFICATION_KINDS:
                row["title"] = "Notificación social"
                row["body"] = ""
        data["knowledge_documents"] = self._with_chunk_counts(
            db, data["knowledge_documents"], KnowledgeDocument, "knowledge_document_id"
        )
        data["documents"] = self._with_chunk_counts(
            db, data["documents"], Document, "document_id"
        )
        self._audit(
            "account.export",
            tenant_id=tenant_id,
            user_id=user_id,
            detail={
                "tables": len(EXPORT_TABLES),
                "rows": sum(len(data[key]) for key, _ in EXPORT_TABLES),
            },
        )
        return data

    @staticmethod
    def _with_chunk_counts(
        db: Session, rows: list[dict], model: Any, fk_name: str
    ) -> list[dict]:
        if not rows:
            return rows
        from app.models import DocumentChunk, KnowledgeChunk

        chunk_model = KnowledgeChunk if model is KnowledgeDocument else DocumentChunk
        fk = getattr(chunk_model, fk_name)
        counts = dict(
            db.execute(
                select(fk, func.count())
                .where(*tenant_filters(db, chunk_model))
                .group_by(fk)
            ).all()
        )
        return [
            {**row, "chunk_count": int(counts.get(row.get("id"), 0))}
            for row in rows
        ]

    def delete_account(
        self,
        db: Session,
        *,
        confirmation: str,
        reason: str = "user_request",
    ) -> dict[str, Any]:
        """Borra el tenant de la sesion de forma compensada e idempotente.

        Orden: limpieza externa (objetos, vectores, cache LLM) -> transaccion
        unica de borrado en Postgres -> auditoria. Si la limpieza externa falla
        no se toca Postgres y se lanza ``PrivacyPartialFailure``: nunca se
        publica un exito parcial. El tenant NO se elimina: queda como tombstone
        ``deleted`` por ``external_id`` para que ``get_db`` no lo recree.
        """
        if confirmation.strip().upper() != DELETE_CONFIRMATION:
            raise PrivacyConfirmationError(
                "La confirmación no coincide con la frase exigida."
            )
        tenant_id = db.info.get("tenant_id")
        user_id = db.info.get("user_id")
        if tenant_id is None:
            raise ValueError("Tenant context is required to delete the account")

        tenant = db.get(Tenant, tenant_id)
        external_id = tenant.external_id if tenant else None
        if tenant is None:
            # Idempotencia: un reintento tras un borrado correcto no falla.
            self._audit(
                "account.delete",
                tenant_id=None,
                user_id=user_id,
                detail={"status": "already_deleted", "reason": reason},
                tenant_external_id=external_id,
            )
            return self._deleted_result(already_deleted=True)

        if tenant.status == "deleted":
            # Tombstone: la cuenta ya se borro y la fila se conserva para que
            # get_db rechace cualquier recreacion del mismo external_id.
            self._audit(
                "account.delete",
                tenant_id=None,
                user_id=user_id,
                detail={"status": "already_deleted", "reason": reason},
                tenant_external_id=external_id,
            )
            return self._deleted_result(already_deleted=True)

        # 1) Externo primero. Si algo falla, Postgres sigue intacto y se puede
        # reintentar sin perder la referencia a los objetos. Se borran tanto
        # las URIs registradas (pueden apuntar a un bucket anterior) como el
        # prefijo actual del tenant. Hay dos indices Qdrant: el de documentos
        # financieros y el de la biblioteca de conocimiento; ambos se limpian.
        store = DocumentStore()
        storage_uris: set[str] = set()
        for model in (Document, KnowledgeDocument):
            storage_uris.update(
                uri
                for uri in db.scalars(
                    select(model.storage_uri)
                    .where(model.storage_uri.is_not(None), *tenant_filters(db, model))
                ).all()
                if uri
            )
        failures: list[str] = []
        objects_removed = 0
        for uri in sorted(storage_uris):
            try:
                objects_removed += int(bool(store.delete(uri)))
            except Exception:  # noqa: BLE001 - se agrega y se falla cerrado
                failures.append("object_storage")
                logger.warning("privacy storage delete failed", exc_info=True)
        try:
            objects_removed += store.delete_tenant_prefix(tenant_id)
        except Exception:  # noqa: BLE001
            failures.append("object_storage_prefix")
            logger.warning("privacy storage prefix delete failed", exc_info=True)
        try:
            RAGIndex().delete_tenant_points(tenant_id)
        except Exception:  # noqa: BLE001
            failures.append("document_vectors")
            logger.warning("privacy document vector delete failed", exc_info=True)
        try:
            knowledge_collections_cleared = self._delete_knowledge_vectors(tenant_id)
        except Exception:  # noqa: BLE001
            failures.append("knowledge_vectors")
            knowledge_collections_cleared = 0
            logger.warning("privacy knowledge vector delete failed", exc_info=True)
        try:
            llm_cache_entries_purged = purge_llm_response_cache(
                tenant_id=external_id
            )
        except Exception:  # noqa: BLE001
            failures.append("llm_cache")
            llm_cache_entries_purged = 0
            logger.warning("privacy LLM cache purge failed", exc_info=True)
        if failures:
            raise PrivacyPartialFailure(sorted(set(failures)))

        # 2) Postgres en una sola transaccion. Orden inverso a las
        # dependencias: hijos antes que padres. La fila ``tenants`` no se
        # borra: se convierte en tombstone sin nombre ni metadata.
        counts: dict[str, int] = {}
        tenant_tables: list[sa.Table] = []
        with engine.connect() as probe:
            tenant_tables = _tenant_scoped_tables(probe)
        with engine.begin() as connection:
            previous = connection.execute(
                select(func.count())
                .select_from(PrivacyAuditEvent.__table__)
                .where(
                    PrivacyAuditEvent.__table__.c.event_type == "account.delete",
                    PrivacyAuditEvent.__table__.c.tenant_external_id == external_id,
                )
            ).scalar_one()
            # Avisos en bandejas AJENAS que copian texto de este tenant
            # (comentario/post/resumen/propuesta): el borrado por tenant_id
            # no los alcanza y el texto sobreviviria al borrado de cuenta.
            # Se recogen los ids propios ANTES de purgar y se borran esos
            # avisos por dedup_key / thesis_version_id en la misma tx.
            def _own_ids(model) -> list[int]:
                return list(connection.execute(
                    select(model.__table__.c.id).where(
                        model.__table__.c.tenant_id == tenant_id)
                ).scalars().all())
            dedup_keys = (
                [f"author_comment:{i}" for i in _own_ids(ThesisComment)]
                + [f"author_forum_post:{i}" for i in _own_ids(CompanyPost)]
                + [f"forum_reply:{i}" for i in _own_ids(CompanyPost)]
                + [f"author_thesis:{i}" for i in _own_ids(ThesisVersion)]
                + [f"thesis_update:{i}" for i in _own_ids(ThesisVersion)]
                + [f"proposal_received:{i}"
                   for i in _own_ids(ThesisImprovementProposal)]
            )
            # Decisiones de este tenant sobre propuestas ajenas: el aviso
            # vive en la bandeja del proponente con la nota de decision.
            incoming_ids = list(connection.execute(
                select(ThesisImprovementProposal.__table__.c.id).where(
                    ThesisImprovementProposal.__table__.c.target_tenant_id
                    == tenant_id,
                    ThesisImprovementProposal.__table__.c.tenant_id
                    != tenant_id)
            ).scalars().all())
            dedup_keys += [
                f"proposal_decided:{i}:{status}"
                for i in incoming_ids for status in ("accepted", "rejected")
            ]
            notif_table = ThesisSocialNotification.__table__
            version_ids = _own_ids(ThesisVersion)
            notif_where = notif_table.c.dedup_key.in_(dedup_keys or [""])
            if version_ids:
                notif_where = sa.or_(
                    notif_where,
                    notif_table.c.thesis_version_id.in_(version_ids),
                )
            foreign_notifs = connection.execute(
                notif_table.delete().where(
                    notif_table.c.tenant_id != tenant_id, notif_where)
            ).rowcount
            if foreign_notifs:
                counts["thesis_social_notifications_foreign"] = int(foreign_notifs)
            # Propuestas ajenas dirigidas a este tenant: sin destinatario
            # tras el borrado, conservaban target_tenant_id y su texto.
            proposal_table = ThesisImprovementProposal.__table__
            incoming_proposals = connection.execute(
                proposal_table.delete().where(
                    proposal_table.c.target_tenant_id == tenant_id,
                    proposal_table.c.tenant_id != tenant_id,
                )
            ).rowcount
            if incoming_proposals:
                counts["thesis_improvement_proposals_incoming"] = int(
                    incoming_proposals)
            for table in tenant_tables:
                where = table.c.tenant_id == tenant_id
                count = connection.execute(
                    select(func.count()).select_from(table).where(where)
                ).scalar_one()
                if count:
                    counts[table.name] = int(count)
                    connection.execute(table.delete().where(where))
            # Follows AJENOS que apuntan a este tenant: llevan el user_id del
            # usuario borrado (followed_user_id) y el borrado por tenant_id no
            # los alcanza porque su tenant_id es el del seguidor.
            follows_table = ThesisInvestorFollow.__table__
            incoming = connection.execute(
                follows_table.delete().where(
                    follows_table.c.followed_tenant_id == tenant_id
                )
            ).rowcount
            if incoming:
                counts[follows_table.name] = counts.get(follows_table.name, 0) + int(
                    incoming
                )
            tombstoned = connection.execute(
                Tenant.__table__.update()
                .where(Tenant.__table__.c.id == tenant_id)
                .values(status="deleted", name="Cuenta eliminada", metadata={})
            ).rowcount
            already_deleted = tombstoned == 0 or (bool(previous) and not counts)
            connection.execute(
                PrivacyAuditEvent.__table__.insert().values(
                    event_type="account.delete",
                    tenant_external_id=external_id,
                    user_id=user_id,
                    detail={
                        "status": "already_deleted" if already_deleted else "deleted",
                        "reason": reason,
                        "tables": counts,
                        "external_objects_removed": objects_removed,
                        "knowledge_vector_collections_cleared": (
                            knowledge_collections_cleared
                        ),
                        "llm_cache_entries_purged": llm_cache_entries_purged,
                    },
                    created_at=datetime.now(UTC),
                )
            )

        # Core SQL bypasses ORM flush/commit listeners; clear in-process caches explicitly.
        from app.core.database import invalidate_tenant_cache
        from app.services.tenant_llm_settings_service import invalidate_tenant_llm_settings_cache

        invalidate_tenant_cache(external_id=external_id, tenant_id=tenant_id)
        invalidate_tenant_llm_settings_cache(tenant_id=tenant_id)

        logger.info(
            "account deleted tenant_external=%s tables=%s objects=%s cache=%s already=%s",
            external_id,
            len(counts),
            objects_removed,
            llm_cache_entries_purged,
            already_deleted,
        )
        return self._deleted_result(
            already_deleted=already_deleted,
            tables=counts,
            external_objects_removed=objects_removed,
            knowledge_collections_cleared=knowledge_collections_cleared,
            llm_cache_entries_purged=llm_cache_entries_purged,
        )

    @staticmethod
    def _deleted_result(
        *,
        already_deleted: bool,
        tables: dict[str, int] | None = None,
        external_objects_removed: int = 0,
        knowledge_collections_cleared: int = 0,
        llm_cache_entries_purged: int = 0,
    ) -> dict[str, Any]:
        return {
            "status": "deleted",
            "already_deleted": already_deleted,
            "tables": tables or {},
            "external_objects_removed": external_objects_removed,
            "knowledge_vector_collections_cleared": (
                knowledge_collections_cleared
            ),
            "llm_cache_entries_purged": llm_cache_entries_purged,
        }

    @staticmethod
    def _delete_knowledge_vectors(tenant_id: int) -> int:
        """Limpia la coleccion Qdrant del RAG de conocimiento, si existe."""
        from qdrant_client import QdrantClient

        from app.services.knowledge_rag.store import KnowledgeStore

        settings = get_settings()
        store = KnowledgeStore(
            QdrantClient(url=settings.qdrant_url),
            settings.knowledge_rag_collection,
            dims=settings.knowledge_rag_dense_dims,
        )
        return store.delete_tenant(tenant_id)

    @staticmethod
    def _audit(
        event_type: str,
        *,
        tenant_id: int | None,
        user_id: str | None,
        detail: dict[str, Any],
        tenant_external_id: str | None = None,
    ) -> None:
        if tenant_external_id is None and tenant_id is not None:
            with SessionLocal() as db:
                tenant = db.get(Tenant, tenant_id)
                tenant_external_id = tenant.external_id if tenant else None
        with SessionLocal() as db:
            db.add(
                PrivacyAuditEvent(
                    event_type=event_type,
                    tenant_external_id=tenant_external_id,
                    user_id=user_id,
                    detail=detail,
                )
            )
            db.commit()
