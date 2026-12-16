from app.models.entities import (
    AlertAnalysis,
    AlertDelivery,
    AlertRule,
    AlertSubscription,
    AuditLog,
    BudgetUsage,
    CalculatedMetric,
    CalendarFeedToken,
    CallClaim,
    CashBalance,
    CashDailySnapshot,
    Catalyst,
    ChatSession,
    ChatTelemetryEvent,
    Claim,
    ClaimEvidence,
    CommunityProfile,
    Company,
    CompanyForumSanction,
    CompanyKPI,
    CompanyPost,
    CompanyPostReport,
    CompanyPostVote,
    ConnectorState,
    CorporateAction,
    CustomMetricDefinition,
    DailyBrief,
    DcaAlertOverride,
    DcaEvaluationRun,
    DcaSignalState,
    DecisionJournalEntry,
    DecisionLesson,
    DividendRecord,
    Document,
    DocumentChunk,
    DriverAssumptionVersion,
    EarningsDate,
    EarningsRun,
    EmailPreference,
    ErrorEvent,
    ErrorEventBucket,
    ErrorWatchState,
    EvidenceSuggestion,
    ExpectationReview,
    ExternalClaim,
    FactRevision,
    FinancialFact,
    FinancialGoal,
    FinancialStatement,
    FundamentalAssumption,
    FundamentalDriver,
    FundamentalForecast,
    FundamentalModelVersion,
    FundamentalValuationSnapshot,
    FundManager,
    FxConversion,
    FXRate,
    IbkrRawRow,
    InferredInput,
    InsiderFiling,
    InsiderTransaction,
    InvestmentCaseStudy,
    InvestmentPlan,
    InvestmentPrinciple,
    InvestorMovement,
    InvestorPosition,
    ITUNotice,
    KnowledgeChunk,
    KnowledgeCollection,
    KnowledgeDocument,
    KnowledgeGraphEdge,
    KnowledgeGraphNode,
    KPIExtractionCandidate,
    ManagementPromise,
    ManagerHolding,
    ManualNetWorthItem,
    MarketObservation,
    MarketPrice,
    MarketRegimeSnapshot,
    MemoryItem,
    MoatAssessment,
    ModelAlias,
    ModelRun,
    NewsEvent,
    PeerRelationship,
    PersonalFinanceEntry,
    PersonalFinanceSettings,
    PlanContribution,
    Portfolio,
    PortfolioDailySnapshot,
    PortfolioMoveDigest,
    Position,
    PositionDailySnapshot,
    PrimarySourceRecord,
    PrivacyAuditEvent,
    ProcessingJob,
    ProductEvent,
    ProPickCandidate,
    ProPickRun,
    PushPreference,
    PushSubscription,
    RedTeamRun,
    ResearchAlert,
    ResearchReview,
    ResearchSession,
    RiskEvent,
    SavedScreen,
    SavedScreenMatch,
    Schedule13DGFiling,
    SessionBriefingPreference,
    SharedList,
    SourceAudit,
    TaxReport,
    TelegramChatBinding,
    TelegramPreference,
    Tenant,
    TenantLLMSettings,
    TenantOwnedMixin,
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
    ThesisInvestorFollowEvent,
    ThesisNode,
    ThesisOfficialFactSnapshot,
    ThesisSection,
    ThesisShareLink,
    ThesisSocialNotification,
    ThesisSubscription,
    ThesisVersion,
    ThesisVote,
    ThesisWatchEvent,
    ThesisWatchItem,
    Transaction,
    Transcript,
    UserEmailBinding,
    ValuationAssumption,
    ValuationLevelState,
    ValuationModel,
    ValuationOutput,
    WatchItem,
    WorkflowRun,
    WorkflowStepRun,
)

__all__ = [
    "WorkflowStepRun",
    "WorkflowRun",
    "FxConversion",
    "IbkrRawRow",
    "InsiderTransaction",
    "ITUNotice",
    "InsiderFiling",
    "Schedule13DGFiling",
    "InvestorMovement",
    "InvestorPosition",
    "ManagerHolding",
    "FundManager",
    "DividendRecord",
    "BudgetUsage",
    "AlertRule",
    "AlertSubscription",
    "AuditLog",
    "PushPreference",
    "EmailPreference",
    "UserEmailBinding",
    "PushSubscription",
    "CallClaim",
    "CashBalance",
    "CashDailySnapshot",
    "Catalyst",
    "CalculatedMetric",
    "ChatSession",
    "ChatTelemetryEvent",
    "ProductEvent",
    "Claim",
    "ClaimEvidence",
    "Company",
    "CompanyKPI",
    "CorporateAction",
    "ConnectorState",
    "DailyBrief",
    "DcaAlertOverride",
    "DcaAlertSettings",
    "DcaEvaluationRun",
    "DcaSignalState",
    "Document",
    "InferredInput",
    "DocumentChunk",
    "DecisionJournalEntry",
    "DecisionLesson",
    "DriverAssumptionVersion",
    "CustomMetricDefinition",
    "EarningsRun",
    "ProPickCandidate",
    "ProPickRun",
    "EvidenceSuggestion",
    "ExternalClaim",
    "ExpectationReview",
    "FinancialFact",
    "FactRevision",
    "KPIExtractionCandidate",
    "InvestmentCaseStudy",
    "InvestmentPrinciple",
    "KnowledgeChunk",
    "KnowledgeCollection",
    "KnowledgeDocument",
    "KnowledgeGraphEdge",
    "KnowledgeGraphNode",
    "FinancialStatement",
    "FundamentalAssumption",
    "FundamentalDriver",
    "FundamentalForecast",
    "FundamentalModelVersion",
    "FundamentalValuationSnapshot",
    "FXRate",
    "InvestmentPlan",
    "MarketObservation",
    "MarketRegimeSnapshot",
    "ManualNetWorthItem",
    "MarketPrice",
    "ManagementPromise",
    "ModelAlias",
    "ModelRun",
    "MoatAssessment",
    "NewsEvent",
    "PeerRelationship",
    "PersonalFinanceEntry",
    "PersonalFinanceSettings",
    "PlanContribution",
    "Position",
    "PositionDailySnapshot",
    "Portfolio",
    "PortfolioDailySnapshot",
    "PortfolioMoveDigest",
    "PrimarySourceRecord",
    "PrivacyAuditEvent",
    "ProcessingJob",
    "RedTeamRun",
    "AlertAnalysis",
    "AlertDelivery",
    "ResearchAlert",
    "SavedScreen",
    "SavedScreenMatch",
    "SessionBriefingPreference",
    "ResearchReview",
    "RiskEvent",
    "MemoryItem",
    "ResearchSession",
    "SourceAudit",
    "TaxReport",
    "ThesisChange",
    "ThesisSubscription",
    "ThesisSocialNotification",
    "ThesisImprovementProposal",
    "ThesisFork",
    "ThesisCommentLike",
    "ThesisCollectionItem",
    "ThesisCollection",
    "ThesisDiff",
    "ThesisEdge",
    "ThesisNode",
    "ThesisOfficialFactSnapshot",
    "ThesisSection",
    "CompanyForumSanction",
    "CompanyPost",
    "CompanyPostReport",
    "CompanyPostVote",
    "FinancialGoal",
    "CommunityProfile",
    "SharedList",
    "ThesisComment",
    "ThesisCommentReport",
    "ThesisInvestorFollow",
    "ThesisInvestorFollowEvent",
    "ThesisVote",
    "ThesisShareLink",
    "ThesisVersion",
    "ThesisWatchEvent",
    "ThesisWatchItem",
    "Tenant",
    "TenantLLMSettings",
    "TelegramChatBinding",
    "TelegramPreference",
    "TenantProviderSettings",
    "TenantOwnedMixin",
    "Transaction",
    "ErrorEvent",
    "ErrorEventBucket",
    "ErrorWatchState",
    "Transcript",
    "ValuationAssumption",
    "ValuationLevelState",
    "ValuationModel",
    "ValuationOutput",
    "WatchItem",
    "CalendarFeedToken",
    "EarningsDate",
]

from app.models.paper_trading import PaperTrade as PaperTrade  # noqa: E402

__all__.append("PaperTrade")

from app.models.propick_snapshot import PropickSnapshot as PropickSnapshot  # noqa: E402

__all__.append("PropickSnapshot")

from app.models.propick_review import PropickReview as PropickReview  # noqa: E402

__all__.append("PropickReview")

from app.models.bottleneck import BottleneckSignal as BottleneckSignal  # noqa: E402

__all__.append("BottleneckSignal")

from app.models.bottleneck_discovery import BottleneckDiscovery as BottleneckDiscovery  # noqa: E402

__all__.append("BottleneckDiscovery")

from app.models.thesis_projection import ThesisProjectionYear as ThesisProjectionYear  # noqa: E402

__all__.append("ThesisProjectionYear")

from app.models.thesis_realized_return import ThesisRealizedReturn as ThesisRealizedReturn  # noqa: E402

__all__.append("ThesisRealizedReturn")

from app.models.benchmark_price import BenchmarkPrice as BenchmarkPrice  # noqa: E402

__all__.append("BenchmarkPrice")

from app.models.recommendation_snapshot import (  # noqa: E402
    RecommendationSnapshot as RecommendationSnapshot,
)

__all__.append("RecommendationSnapshot")

from app.models.decision_ledger import DecisionLedgerEntry as DecisionLedgerEntry  # noqa: E402

__all__.append("DecisionLedgerEntry")

from app.models.declared_input_value import DeclaredInputValue as DeclaredInputValue  # noqa: E402

__all__.append("DeclaredInputValue")

from app.models.value_driver import ValueDriver as ValueDriver  # noqa: E402

__all__.append("ValueDriver")

from app.models.knowledge_rag import (  # noqa: E402
    KnowledgeRagParent as KnowledgeRagParent,
)
from app.models.knowledge_rag import (
    KnowledgeRagSource as KnowledgeRagSource,
)

__all__.extend(["KnowledgeRagParent", "KnowledgeRagSource"])

from app.models.ibkr_connection import IBKRConnection as IBKRConnection  # noqa: E402

__all__.append("IBKRConnection")

from app.models.ibkr_connection import IBKRSyncReceipt as IBKRSyncReceipt  # noqa: E402

__all__.append("IBKRSyncReceipt")
from app.models.dca_alert_settings import DcaAlertSettings
from app.models.propicks_radar import ProPicksRadarCursor as ProPicksRadarCursor
from app.models.propicks_radar import ProPicksRadarSnapshot as ProPicksRadarSnapshot

__all__.extend(["ProPicksRadarCursor", "ProPicksRadarSnapshot"])

# Invalidacion de la cache Redis (app.core.cache): los listeners ORM se
# instalan aqui, al final, porque todo proceso que toca la base de datos
# (API, workers, scheduler, tests) importa app.models. Idempotente.
from app.core.cache_invalidation import (  # noqa: E402
    install_invalidation_listeners as _install_cache_invalidation,
)

_install_cache_invalidation()
del _install_cache_invalidation


# Additive public-data foundation; no tenant-owned class changes.
from app.models.analyst_note import AnalystNote as AnalystNote  # noqa: E402
from app.models.public_market_data import (  # noqa: F401
    PublicAnalystTargets,
    PublicFinancialFact,
    PublicFinancialStatement,
    PublicSourceDocument,
)

__all__.append("AnalystNote")

from app.models.analyst_consensus_snapshot import (
    AnalystConsensusSnapshot as AnalystConsensusSnapshot,  # noqa: E402
)

__all__.append("AnalystConsensusSnapshot")

from app.models.fcc_filing import FccFiling as FccFiling  # noqa: E402

__all__.append("FccFiling")

from app.models.public_deal import PublicDeal as PublicDeal  # noqa: E402

__all__.append("PublicDeal")

from app.models.strategy_lab_verdict import StrategyLabVerdict as StrategyLabVerdict  # noqa: E402

__all__.append("StrategyLabVerdict")

from app.models.thesis_argument_check import ThesisArgumentCheck as ThesisArgumentCheck  # noqa: E402

__all__.append("ThesisArgumentCheck")

from app.models.cripto_derivados import CriptoFunding as CriptoFunding  # noqa: E402
from app.models.cripto_derivados import CriptoOiSnapshot as CriptoOiSnapshot  # noqa: E402
from app.models.cripto_derivados import CriptoVela as CriptoVela  # noqa: E402
from app.models.cripto_paper import CriptoPaperTrade as CriptoPaperTrade  # noqa: E402
from app.models.cripto_signal import CriptoSignal as CriptoSignal  # noqa: E402
from app.models.market_bar import MarketBar as MarketBar  # noqa: E402
from app.models.market_bar import MarketGap as MarketGap  # noqa: E402

__all__.append("CriptoPaperTrade")
__all__.append("CriptoSignal")
__all__.append("CriptoVela")
__all__.append("CriptoFunding")
__all__.append("CriptoOiSnapshot")
__all__.append("MarketBar")
__all__.append("MarketGap")
from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as StrategyLabHoldoutEntry  # noqa: E402

__all__.append("StrategyLabHoldoutEntry")
from app.models.api_key import ApiKey as ApiKey  # noqa: E402
from app.models.strategy_lab_preregistration import StrategyLabPreregistration as StrategyLabPreregistration  # noqa: E402

__all__.append("ApiKey")

from app.models.community_thesis import (  # noqa: E402
    CommunityThesisAdoption as CommunityThesisAdoption,
)
from app.models.community_thesis import (
    CommunityThesisComment as CommunityThesisComment,
)
from app.models.community_thesis import (
    CommunityThesisCommentReport as CommunityThesisCommentReport,
)
from app.models.community_thesis import (
    CommunityThesisCorrection as CommunityThesisCorrection,
)
from app.models.community_thesis import (
    CommunityThesisEntitlement as CommunityThesisEntitlement,
)
from app.models.community_thesis import (
    CommunityThesisLike as CommunityThesisLike,
)
from app.models.community_thesis import (
    CommunityThesisPublication as CommunityThesisPublication,
)
