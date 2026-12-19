"""Aprobación de tesis por Telegram (human-in-the-loop mínimo viable).

Enfoque elegido: **poller ligero getUpdates** (no botones URL).

- Al generarse una tesis, si ``TELEGRAM_APPROVAL_ENABLED=true``, se envía un
  ``sendMessage`` en texto plano (sin ``parse_mode``) con ``inline_keyboard``:
  ``✅ Publicar`` / ``✏️ Revisar``. El ``callback_data`` es
  ``thesis:approve:<thesis_id>`` / ``thesis:reject:<thesis_id>``.
- Un poller ligero (``poll_telegram_approvals_once`` + script
  ``scripts/telegram_approval_poll.py``) llama a ``getUpdates`` con offset
  persistido en fichero, procesa los callbacks y actualiza el estado de la
  tesis. Todo es best-effort y nunca rompe la generación: apagado por
  defecto.
- Estado visible: campo ``ThesisVersion.status`` (``published`` /
  ``changes_requested``) + sección ``ThesisSection(section_key="approval")``,
  legible por el endpoint existente
  ``GET /api/memory/thesis/{ticker}/sections`` sin añadir rutas ni tocar
  ``openapi.json`` ni auth.

Sin red en tests: todo el parseo/transiciones es puro o usa ``httpx.Client``
inyectable vía monkeypatch (mismo patrón que ``test_telegram_notifications``).
"""

from __future__ import annotations

import logging
import os
import re
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import redact_secrets
from app.core.tenancy import tenant_filters
from app.models import ThesisSection, ThesisVersion
from app.services.audit_service import record_audit_event

APPROVAL_SECTION_KEY = "approval"
APPROVAL_SECTION_TITLE = "Aprobación Telegram"
APPROVAL_SECTION_ORDER = 900

CALLBACK_PREFIX = "thesis"
DECISION_APPROVE = "approve"
DECISION_REJECT = "reject"
DECISIONS = (DECISION_APPROVE, DECISION_REJECT)

# Límite de texto plano de sendMessage en Telegram.
TELEGRAM_TEXT_LIMIT = 4096

STATUS_PUBLISHED = "published"

logger = logging.getLogger(__name__)

# Autopublicacion guardada de las tesis del barrido del universo (decision de
# Nico, 3-dic-2026, opcion B). Mismas guardas que `generate_missing_theses
# --approve`: solo `final` y |margen de seguridad| acotado. Nunca draft,
# insufficient_data ni draft_failed_audit; apply_approval_decision conserva
# ademas sus propias guardas (inputs inferidos, version vigente).
AUTO_PUBLISH_MAX_ABS_MARGIN = 1.0
AUTO_PUBLISH_VIA = "universe-sweep"


def auto_publish_enabled() -> bool:
    """Interruptor: THESIS_SWEEP_AUTOPUBLISH=0/false/off/no lo apaga (defecto: activo)."""
    raw = os.environ.get("THESIS_SWEEP_AUTOPUBLISH")
    if raw is None:
        return True
    return raw.strip().lower() not in {"0", "false", "off", "no"}


def auto_publish_swept_thesis(db: Session, thesis: ThesisVersion) -> bool:
    """Publica la tesis recien generada por el barrido si pasa las guardas.

    Devuelve True solo si quedo publicada. Nunca lanza: un fallo se registra y
    la tesis queda como estaba (aprobable a mano o con bulk_approve_theses).
    """
    try:
        if not auto_publish_enabled():
            return False
        if thesis.status != "final":
            return False
        margin = thesis.margin_of_safety
        if margin is None or abs(float(margin)) > AUTO_PUBLISH_MAX_ABS_MARGIN:
            return False
        apply_approval_decision(db, thesis.id, DECISION_APPROVE, via=AUTO_PUBLISH_VIA)
        return True
    except Exception as exc:  # noqa: BLE001 - la tesis ya esta confirmada
        db.rollback()
        logger.warning("autopublicacion del barrido omitida: %s", type(exc).__name__)
        return False
STATUS_CHANGES_REQUESTED = "changes_requested"
SECTION_PENDING = "pending"


def build_approval_text(
    ticker: str, version: int, status: str, summary: str | None = None
) -> str:
    """Texto plano (sin parse_mode) del mensaje de aprobación."""
    lines = [
        f"Nueva tesis {ticker.upper()} v{version} pendiente de aprobación",
        f"Estado actual: {status}",
    ]
    if summary:
        lines += ["", summary.strip()]
    lines += ["", "Elige: Publicar o Revisar con los botones."]
    return "\n".join(lines)[: TELEGRAM_TEXT_LIMIT - 6]


def build_approval_keyboard(thesis_id: int) -> dict:
    """Teclado inline con callback_data (lo consume el poller getUpdates)."""
    return {
        "inline_keyboard": [
            [
                {
                    "text": "✅ Publicar",
                    "callback_data": f"{CALLBACK_PREFIX}:{DECISION_APPROVE}:{thesis_id}",
                },
                {
                    "text": "✏️ Revisar",
                    "callback_data": f"{CALLBACK_PREFIX}:{DECISION_REJECT}:{thesis_id}",
                },
            ]
        ]
    }


def build_approval_payload(thesis_id: int, text: str, chat_id: str) -> dict:
    """Cuerpo del POST sendMessage. Nunca incluye parse_mode ni el token."""
    return {
        "chat_id": chat_id,
        "text": text,
        "reply_markup": build_approval_keyboard(thesis_id),
    }


def parse_approval_callback(data: object) -> dict | None:
    """Parsea ``thesis:<approve|reject>:<thesis_id>``. None si inválido.

    Estricto a propósito: cualquier desviación (prefijo, decisión, id no
    entero positivo, partes extra, espacios) se rechaza para que el poller
    ignore callbacks ajenos o manipulados.
    """
    if not isinstance(data, str):
        return None
    parts = data.strip().split(":")
    if len(parts) != 3:
        return None
    prefix, decision, raw_id = parts
    if prefix != CALLBACK_PREFIX or decision not in DECISIONS:
        return None
    if not raw_id.isdigit():
        return None
    thesis_id = int(raw_id)
    if thesis_id <= 0:
        return None
    return {"decision": decision, "thesis_id": thesis_id}


def iter_callback_decisions(payload: object) -> list[dict]:
    """Extrae decisiones (update_id, decision, thesis_id, callback_query_id).

    Función pura sobre el JSON de getUpdates: ignora updates sin
    callback_query o con callback_data inválido.
    """
    if not isinstance(payload, dict):
        return []
    results = payload.get("result")
    if not isinstance(results, list):
        return []
    out: list[dict] = []
    for update in results:
        if not isinstance(update, dict):
            continue
        update_id = update.get("update_id")
        query = update.get("callback_query")
        if not isinstance(query, dict):
            continue
        parsed = parse_approval_callback(query.get("data"))
        if parsed is None or not isinstance(update_id, int):
            continue
        out.append(
            {
                "update_id": update_id,
                "callback_query_id": query.get("id"),
                "decision": parsed["decision"],
                "thesis_id": parsed["thesis_id"],
            }
        )
    return out


def upsert_approval_section(
    db: Session,
    thesis: ThesisVersion,
    state: str,
    via: str = "telegram",
    note: str = "",
) -> ThesisSection:
    """Crea/actualiza la sección visible ``approval`` de la tesis."""
    section = db.scalar(
        select(ThesisSection).where(
            ThesisSection.thesis_version_id == thesis.id,
            ThesisSection.section_key == APPROVAL_SECTION_KEY,
        )
    )
    if section is None:
        section = ThesisSection(
            thesis_version_id=thesis.id,
            company_id=thesis.company_id,
            section_key=APPROVAL_SECTION_KEY,
            title=APPROVAL_SECTION_TITLE,
            order_index=APPROVAL_SECTION_ORDER,
        )
        db.add(section)
        # Necesario para que tenant_id NOT NULL no falle en SQLite estricto
        # si el modelo lo exigiera en el futuro; hoy es nullable.
    section.status = state
    section.title = APPROVAL_SECTION_TITLE
    section.order_index = APPROVAL_SECTION_ORDER
    body = f"Aprobación vía {via}: {state}."
    if note:
        body += f" {note}"
    section.body = body[:4000]
    section.metadata_ = {
        "via": via,
        "state": state,
        "decided_at": datetime.now(UTC).isoformat(),
    }
    return section


def _lean_seal_and_gate(
    db: Session, thesis: ThesisVersion, out: dict | None
) -> None:
    """Sello Lean 4 (Fase 1) y puerta de publicación (Fase 2), tras flag.

    Único punto de publicación: por ``apply_approval_decision`` pasan el
    POST approve, el poller de Telegram y ``auto_publish_swept_thesis``,
    así que el sello/puerta viven aquí y no en cada ruta.

    - Ambos flags apagados (defecto): no se importa el núcleo ni se toca
      nada; comportamiento idéntico al anterior.
    - ``thesis_lean_seal_enabled``: genera el ``.lean`` desde la versión
      persistida, lo compila y persiste el sello en
      ``valuation_basis["lean_seal"]`` (JSON, sin migración). La
      compilación es síncrona pero con presupuesto total acotado
      (``thesis_lean_timeout_seconds``, defecto 15 s y techo duro 30 s
      sonda incluida; la plantilla compila en ~0,4 s en la VM ARM64).
      Si no compila, vence o el núcleo no
      está disponible), no hay sello, el motivo queda en el log y en
      ``out["lean_seal"]`` y la publicación sigue.
    - ``thesis_lean_gate_enabled``: ``publication_gate_decision`` decide;
      si rechaza, ``ValueError`` con motivo claro (la ruta approve ya lo
      mapea a 409; el poller lo cuenta como skipped; el barrido lo
      registra y no publica). Con la puerta encendida, no poder verificar
      (núcleo ausente, sin datos formalizables) también rechaza: una
      puerta que se abre cuando no puede comprobar no es una puerta.
    """
    settings = get_settings()
    seal_enabled = bool(getattr(settings, "thesis_lean_seal_enabled", False))
    gate_enabled = bool(getattr(settings, "thesis_lean_gate_enabled", False))
    if not seal_enabled and not gate_enabled:
        return

    from app.models import Company
    from app.services.thesis_lean_seal import LEAN_SEAL_KEY

    verification = None
    seal = None
    reason: str | None = None
    gate_decision = None
    try:
        # Import perezoso: el núcleo llega en su propia PR y con los flags
        # apagados este módulo no debe depender de él.
        from app.services import thesis_lean

        company = db.get(Company, thesis.company_id)
        ticker = company.ticker if company is not None else ""
        inp = thesis_lean.from_thesis_version(thesis, ticker)
        if inp is None:
            reason = "la tesis no tiene datos formalizables en Lean"
        else:
            source = thesis_lean.generate_lean_source(inp)
            # Presupuesto total acotado (defecto 15 s, techo 30 s en el
            # núcleo): si Lean tarda, se publica sin sello; el sello
            # opcional no retiene la aprobación en la VM.
            verification = thesis_lean.verify_lean_source(
                source,
                timeout=getattr(settings, "thesis_lean_timeout_seconds", 15.0),
            )
            seal = thesis_lean.seal_payload(inp, verification)
            if not getattr(verification, "compiled", False):
                reason = (
                    getattr(verification, "error", None)
                    or "el fichero Lean no compiló"
                )
        gate_decision = thesis_lean.publication_gate_decision(
            verification, gate_enabled
        )
    except Exception as exc:  # noqa: BLE001 - sello best-effort; puerta fail-closed abajo
        reason = f"verificación Lean no disponible: {type(exc).__name__}: {exc}"
        verification = None
        seal = None

    if seal_enabled:
        if seal:
            basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}
            thesis.valuation_basis = {**basis, LEAN_SEAL_KEY: seal}
            if out is not None:
                out["lean_seal"] = {"status": "sealed", "seal": seal}
        else:
            # Sin sello: motivo visible en log y en out, publicación sigue
            # (salvo que la puerta, abajo, la rechace).
            logger.warning(
                "sello Lean no generado para tesis id=%s v%s: %s",
                thesis.id,
                thesis.version,
                reason,
            )
            if out is not None:
                out["lean_seal"] = {"status": "not_sealed", "reason": reason}

    if gate_enabled:
        if gate_decision is None:
            raise ValueError(
                "Publicación rechazada por la puerta Lean: "
                f"{reason or 'no se pudo verificar la tesis'}"
            )
        allowed, gate_reason = gate_decision
        if not allowed:
            raise ValueError(
                "Publicación rechazada por la puerta Lean: "
                f"{gate_reason or reason or 'la tesis no compiló en Lean 4'}"
            )


def apply_approval_decision(
    db: Session,
    thesis_id: int,
    decision: str,
    via: str = "telegram",
    out: dict | None = None,
    actor: str | None = None,
) -> ThesisVersion:
    """Aplica approve��'published / reject��'changes_requested. Idempotente.

    Lanza ValueError con decisi��n desconocida o tesis inexistente (el poller
    lo convierte en "skipped", la API podr��a mapearlo a 404/400).
    """
    if decision not in DECISIONS:
        raise ValueError(f"Unknown approval decision: {decision!r}")
    thesis = db.get(ThesisVersion, thesis_id)
    if thesis is None:
        raise ValueError(f"Unknown thesis id: {thesis_id}")
    status_before = thesis.status
    # La decision recae sobre la version exacta vista: si ya existe una
    # version posterior, esta quedo superada y no se decide sobre ella
    # (ni se publica la nueva en su lugar ni se audita una aprobacion que
    # nadie dio sobre la nueva). Approve lo revalida en _assert_approvable.
    latest = db.scalar(
        select(ThesisVersion.version)
        .where(
            ThesisVersion.company_id == thesis.company_id,
            *tenant_filters(db, ThesisVersion),
        )
        .order_by(ThesisVersion.version.desc())
        .limit(1)
    )
    if latest is not None and thesis.version != latest:
        raise ValueError(
            f"thesis v{thesis.version} is stale: v{latest} exists. "
            "Review the current version before deciding."
        )
    if decision == DECISION_APPROVE:
        _assert_approvable(db, thesis)
        # Sello Lean + puerta de publicación (tras flag, defecto apagado):
        # antes de STATUS_PUBLISHED para que la puerta pueda rechazar sin
        # dejar la tesis publicada y el sello viaje en la misma transacción.
        _lean_seal_and_gate(db, thesis, out)
        thesis.status = STATUS_PUBLISHED
        upsert_approval_section(
            db, thesis, "approved", via=via, note="Tesis publicada."
        )
    else:
        # Rechazar tampoco decide sobre una version bloqueada/no publicable:
        # pasarla a changes_requested la volvia aprobable (blanqueo) y la UI
        # ya deshabilita ambos botones en esos estados. La unica excepcion
        # es retirar una ya publicada. Sin decision no hay seccion ni rastro.
        _assert_rejectable(db, thesis)
        thesis.status = STATUS_CHANGES_REQUESTED
        upsert_approval_section(
            db, thesis, STATUS_CHANGES_REQUESTED, via=via, note="Pendiente de revisi��n."
        )
    # Rastro inmutable: quien (el principal autenticado que pasa la ruta, nunca el
    # body), que version, estado antes/despues y por que via. Sin contenido de la
    # tesis ni tokens. Se escribe en la misma transaccion que el cambio de estado.
    record_audit_event(
        db,
        action=f"thesis.{decision}",
        resource_type="thesis_version",
        resource_id=str(thesis.id),
        user_id=actor,
        before_state={"status": status_before, "version": thesis.version},
        after_state={"status": thesis.status, "version": thesis.version, "via": via},
    )
    db.commit()
    db.refresh(thesis)
    # Activacion 1.000 MAU: primera tesis publicada del usuario. Solo en la
    # transicion real a published (re-aprobar lo ya publicado no duplica) y
    # solo con usuario en sesion: el barrido y el poller de Telegram no
    # llevan db.info, asi que no cuentan como activacion de nadie.
    if decision == DECISION_APPROVE and status_before != STATUS_PUBLISHED:
        from app.services.product_metrics import emit_product_event_once

        emit_product_event_once(db, "thesis_published")
    # La tesis publicada pasa a ser conocimiento consultable (Biblioteca/RAG);
    # rechazarla o publicar otra version retira la anterior. Nunca rompe la
    # aprobacion: el sync captura y loguea sus propios fallos.
    from app.models import Company
    from app.services.thesis_knowledge_sync import (
        record_thesis_knowledge_sync_failure,
        sync_thesis_knowledge,
    )

    company = db.get(Company, thesis.company_id)
    if company is not None and decision == DECISION_APPROVE:
        # Tesis viva al dia: derivar hitos de lo declarado al publicar.
        # Flag apagado = no-op; un fallo aqui nunca rompe la aprobacion.
        try:
            from app.services.thesis_watch import derive_watch_items

            derive_watch_items(db, thesis)
            db.commit()
        except Exception:
            db.rollback()
    if company is not None:
        knowledge_sync = sync_thesis_knowledge(
            db, company, thesis, published=decision == DECISION_APPROVE
        )
        # La UI cuenta el indexado con lo devuelto, sin suponerlo: el sync
        # nunca rompe la aprobacion y un fallo queda como "failed".
        if out is not None:
            out["knowledge_sync"] = knowledge_sync
        # W-G7: el fallo queda persistido para el panel de sincronizaciones
        # fallidas de /knowledge (con reintento); sin fila, solo existia en
        # el log. Nunca rompe la aprobacion: la funcion no lanza.
        if knowledge_sync.get("status") == "failed":
            record_thesis_knowledge_sync_failure(
                db,
                company=company,
                thesis=thesis,
                published=decision == DECISION_APPROVE,
                result=knowledge_sync,
            )
    return thesis


# States that can never be published: there is nothing to approve.
NON_APPROVABLE_STATUSES = frozenset({"insufficient_data", "draft_failed_audit"})
# quema_de_caja es un veredicto veraz con dato reportado (decision 7-dic-2026):
# la tesis se aprueba y publica como veredicto, sin rango de valoracion.
APPROVABLE_STATUSES = frozenset(
    {"draft", "final", STATUS_CHANGES_REQUESTED, STATUS_PUBLISHED, "quema_de_caja"}
)


# Contenido minimo publicable: mismo criterio que la UI
# (lib/research/thesis-publication.ts). Un placeholder («Sin datos»), el
# aviso de tesis archivada o solo la salvedad no son una tesis.
_MIN_MEANINGFUL_CHARS = 20
_PLACEHOLDER_PARAGRAPHS = frozenset(
    {"sin datos", "no data", "n/d", "sin resumen", "no summary"}
)


# Espejo de lib/research/thesis-placeholder.ts: el texto de hueco que el
# motor persiste cuando aun no hay analisis. Un placeholder largo no suma
# contenido publicable aunque supere el minimo de caracteres.
_PLACEHOLDER_OPENING = re.compile(
    r"^(?:tesis\s+(?:de\s+\S+\s+)?no\s+publicable\s+todav[i\u00ed]a"
    r"|tesis\s+provisional\b|versi[o\u00f3]n\s+provisional\b"
    r"|borrador\s*(?:de\s+tesis)?\s*:|an[a\u00e1]lisis\s+pendiente\b"
    r"|no\s+se\s+puede\s+valorar\s+todav[i\u00ed]a\b"
    r"|sin\s+hip[o\u00f3]tesis\s+comprobable\s+todav[i\u00ed]a"
    r"|hip[o\u00f3]tesis\s+en\s+formaci[o\u00f3]n\b"
    r"|hip[o\u00f3]tesis\s+(?:a[u\u00fa]n\s+)?sin\s+confirmar\b"
    r"|hip[o\u00f3]tesis\s+no\s+confirmada\b|sin\s+confirmar\s*:"
    r"|por\s+confirmar\s*:|unconfirmed\s+hypothesis\b|pendiente\s*:"
    r"|sin\s+datos\s+(?:suficientes|disponibles|verificables)\b"
    r"|contenido\s+(?:de\s+)?plantilla\b|texto\s+de\s+plantilla\b"
    r"|lorem\s+ipsum\b|unpublished\s+draft\b|draft\s+thesis\b"
    r"|thesis\s+draft\b|this\s+thesis\s+is\s+not\s+(?:yet\s+)?publishable\b"
    r"|no\s+publishable\s+thesis\b|placeholder\b"
    r"|valoraci[oó]n\s+no\s+disponible\b|valuation\s+not\s+available\b"
    r"|el\s+modelo\s+no\s+es\s+publicable\b"
    r"|no\s+hay\s+un\s+modelo\s+publicable\s+verificado\b"
    r"|the\s+model\s+is\s+not\s+publishable\b"
    r"|there\s+is\s+no\s+verified\s+publishable\s+model\b)",
    re.IGNORECASE,
)
_PLACEHOLDER_MARKER = re.compile(
    r"\{\{\s*[^}]+\}\}|\{(?:ticker|empresa|company|nombre|name)\}"
    r"|\[[^\]]*(?:placeholder|pendiente|por\s+completar|todo|xxx)\b[^\]]*\]",
    re.IGNORECASE,
)
_MARKDOWN_PREFIX = re.compile(r"^(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|>\s*|\*\*|__|\*|_|`)+")
_EVIDENCE_GAP_OPENING = re.compile(r"^(?:sin\s+evidencia|no\s+hay\s+evidencia)\b", re.IGNORECASE)
_FOLLOWING_CLAUSE = re.compile(
    r"[,.;:!?]\s+\S|\b(?:pero|aunque|sin embargo|no obstante|en cambio|"
    r"mientras que|but|although|however|whereas|nevertheless|yet)\b",
    re.IGNORECASE,
)


def _is_placeholder_unit(unit: str) -> bool:
    trimmed = _MARKDOWN_PREFIX.sub("", unit.strip()).strip()
    if not trimmed:
        return True
    if trimmed.lower().startswith(("tesis archivada", "archived thesis")):
        return True
    if trimmed.lower().rstrip(". ") in _PLACEHOLDER_PARAGRAPHS:
        return True
    if _PLACEHOLDER_MARKER.search(trimmed):
        return True
    gap = _EVIDENCE_GAP_OPENING.match(trimmed)
    if gap:
        # Espejo de isEvidenceGapParagraph: con fuente citada o con una
        # clausula que afirma algo despues, el parrafo no es solo el hueco.
        if "http://" in trimmed or "https://" in trimmed:
            return False
        return not _FOLLOWING_CLAUSE.search(trimmed[gap.end():])
    return bool(_PLACEHOLDER_OPENING.match(trimmed))


def _meaningful_chars(text: str | None) -> int:
    if not text:
        return 0
    # Cada parrafo, encabezado o vineta se juzga por separado: el
    # placeholder no suma y tampoco tapa el contenido real de las demas
    # unidades. Mismo criterio que thesisContentState en la UI.
    units: list[str] = []
    prose: list[str] = []

    def flush() -> None:
        if prose:
            units.append(" ".join(prose))
            prose.clear()

    for raw_line in str(text).splitlines():
        line = raw_line.strip()
        if not line:
            flush()
        elif re.match(r"#{1,6}\s+", line) or re.match(r"(?:[-*+]|\d+[.)])\s+", line):
            flush()
            units.append(re.sub(r"^#{1,6}\s+", "", line).strip())
        else:
            prose.append(line)
    flush()
    return sum(len(unit) for unit in units if not _is_placeholder_unit(unit))


def thesis_has_publishable_content(thesis: ThesisVersion) -> bool:
    """True si hay contenido real minimo que publicar (no placeholder)."""
    if _meaningful_chars(getattr(thesis, "executive_summary", None)) >= _MIN_MEANINGFUL_CHARS:
        return True
    if _meaningful_chars(getattr(thesis, "thesis_markdown", None)) >= _MIN_MEANINGFUL_CHARS:
        return True
    narrative_chars = 0
    for section in getattr(thesis, "narrative_sections", None) or []:
        if not isinstance(section, dict) or section.get("titulo") == "Salvedad":
            continue
        for paragraph in section.get("parrafos") or []:
            narrative_chars += _meaningful_chars(str(paragraph))
    return narrative_chars >= _MIN_MEANINGFUL_CHARS


# Estados de valoración que nunca se publican aunque la tesis sea borrador.
_NON_PUBLISHABLE_VALUATION_STATUSES = frozenset(
    {"insufficient_data", "blocked", "preview_only", "missing", "empty", "not_generated"}
)
# Ratings que declaran la valoración bloqueada/sin datos.
_BLOCKED_RATINGS = frozenset({"blocked", "insufficient_data"})


def _latest_model_blocker(db: Session, thesis: ThesisVersion) -> str | None:
    """Bloqueo del modelo fundamental vigente: no publicable o inputs pendientes.

    Misma señal que la ficha (``model_summary`` + ``missing_inputs`` del
    modelo más reciente): antes solo iba a la confirmación de riesgo de la
    UI y el backend publicaba igual. Sin modelo persistido no hay señal
    (versiones antiguas) y no se inventa un bloqueo.

    El modelo vigente es el del tenant de la tesis (o legacy sin tenant):
    sin ese scope, el modelo bloqueado de otro tenant vetaba una tesis
    publicable y, peor, un modelo publicable ajeno con versión mayor
    enmascaraba el bloqueado propio. Se scopea por ``thesis.tenant_id``
    y no por el contexto de sesión porque el poller de Telegram y el
    barrido aprueban sin contexto de petición.
    """
    from app.models import FundamentalModelVersion

    def _latest(tenant_id: int | None):
        return db.scalar(
            select(FundamentalModelVersion)
            .where(
                FundamentalModelVersion.company_id == thesis.company_id,
                FundamentalModelVersion.tenant_id == tenant_id,
            )
            .order_by(
                FundamentalModelVersion.version.desc(),
                FundamentalModelVersion.id.desc(),
            )
            .limit(1)
        )

    # Primero el modelo del tenant de la tesis; el legacy sin tenant solo
    # es la señal si ese tenant aún no tiene modelo propio (si no, un
    # legacy publicable enmascararía el bloqueado propio).
    model = _latest(thesis.tenant_id)
    if model is None and thesis.tenant_id is not None:
        model = _latest(None)
    if model is None:
        return None
    if not model.publishable:
        return "el modelo vigente no es publicable"
    # Misma lectura de pendientes que la ficha (missing_inputs_from_model),
    # importada tarde para no crear ciclo con thesis_service.
    from app.services.thesis_service import missing_inputs_from_model

    missing = missing_inputs_from_model(model)
    if missing:
        return f"faltan {len(missing)} inputs del modelo por completar"
    return None


def _thesis_block_reason(db: Session, thesis: ThesisVersion) -> str | None:
    """Motivo por el que la versión no es decidible, o None si lo es.

    Puerta única para aprobar y rechazar (UI, API, Telegram, bulk y
    autopublicación del barrido pasan por ``apply_approval_decision``):
    estado no aprobable, inputs inferidos que retienen, valoración no
    publicable (de la versión o del modelo vigente), inputs pendientes,
    evidencia degradada/sin verificar y contenido vacío/placeholder.
    ``quema_de_caja`` es un veredicto sin rango: la valoración no
    publicable y los inputs del modelo no lo vetan; el resto sí.
    """
    if thesis.status not in APPROVABLE_STATUSES:
        return f"estado {thesis.status!r} no aprobable"
    from app.schemas.api import valuation_uses_inferred_inputs

    basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}
    if valuation_uses_inferred_inputs(basis):
        return "usa inputs inferidos: valoración no disponible"
    cash_burn_verdict = thesis.status == "quema_de_caja"
    if not cash_burn_verdict:
        if basis.get("valuation_publishable") is False:
            return "la valoración de esta versión no es publicable"
        valuation_status = str(basis.get("valuation_status") or "").strip().lower()
        if valuation_status in _NON_PUBLISHABLE_VALUATION_STATUSES:
            return f"la valoración está en estado {valuation_status!r}, no publicable"
        if getattr(thesis, "rating", None) in _BLOCKED_RATINGS:
            return f"rating {thesis.rating!r}: valoración bloqueada"
        model_blocker = _latest_model_blocker(db, thesis)
        if model_blocker:
            return model_blocker
    if basis.get("evidence_degraded") is True:
        return "evidencia documental incompleta, sin verificar"
    if not thesis_has_publishable_content(thesis):
        return "esta vacia (sin contenido minimo)"
    return None


def _assert_rejectable(db: Session, thesis: ThesisVersion) -> None:
    """Refuse to decide on a blocked/non-publishable thesis by rejecting it.

    Mirror of the UI, where both buttons are disabled in every blocked
    state. Rejecting a blocked version used to move it to
    changes_requested -- an approvable state -- laundering it for a later
    approve. The only exception is withdrawing an already published
    version, whatever its content.
    """
    if thesis.status == STATUS_PUBLISHED:
        return
    reason = _thesis_block_reason(db, thesis)
    if reason is not None:
        raise ValueError(
            f"thesis v{thesis.version} {reason}: "
            "there is nothing to approve or reject"
        )


def _thesis_is_decidable(db: Session, thesis: ThesisVersion) -> bool:
    """True si ofrecer aprobar/rechazar tiene sentido (botones Telegram)."""
    if thesis.status not in APPROVABLE_STATUSES or thesis.status == STATUS_PUBLISHED:
        return False
    return _thesis_block_reason(db, thesis) is None


def _assert_approvable(db: Session, thesis: ThesisVersion) -> None:
    """Refuse to publish a thesis that says it must not be published.

    The REST route assigned ``thesis.status = payload.decision`` with no check
    at all, so a version generated as ``insufficient_data`` (or one that failed
    the source audit) could be marked approved while its own memo still read
    "NO VALUATION - insufficient data". The two write paths also used
    different vocabularies ("approved" vs "published"), so neither could
    constrain the other. La puerta es la misma que para rechazar
    (``_thesis_block_reason``): valoración no publicable, inputs
    inferidos/pendientes o evidencia degradada tampoco se publican.
    """
    if thesis.status in NON_APPROVABLE_STATUSES:
        raise ValueError(
            f"thesis v{thesis.version} is {thesis.status}: there is nothing to publish"
        )
    if thesis.status not in APPROVABLE_STATUSES:
        raise ValueError(
            f"thesis v{thesis.version} is {thesis.status!r}, which is not an approvable state"
        )
    reason = _thesis_block_reason(db, thesis)
    if reason is not None:
        raise ValueError(
            f"thesis v{thesis.version} {reason}: no se puede publicar"
        )
    latest = db.scalar(
        select(ThesisVersion.version)
        .where(
            ThesisVersion.company_id == thesis.company_id,
            *tenant_filters(db, ThesisVersion),
        )
        .order_by(ThesisVersion.version.desc())
        .limit(1)
    )
    if latest is not None and thesis.version != latest:
        raise ValueError(
            f"thesis v{thesis.version} is stale: v{latest} exists. "
            "Approve the current version."
        )


def send_thesis_approval_request(
    db: Session,
    thesis: ThesisVersion,
    ticker: str,
    settings=None,
) -> dict:
    """Envía el sendMessage con botones inline. No lanza por red.

    - Flag apagado → ``{"status": "skipped"}`` sin red ni escritura.
    - Sin token/chat → ``not_configured`` (igual que notification_service).
    - Éxito → marca sección ``approval=pending`` y ``delivered``.
    - Fallo red → ``failed`` (nunca rompe al llamante).
    """
    settings = settings or get_settings()
    if not getattr(settings, "telegram_approval_enabled", False):
        return {"status": "skipped", "reason": "approval_disabled"}
    # Sin botones para una tesis bloqueada/no publicable o sin contenido
    # real: ambas decisiones responderian 409, igual que en la ficha.
    if not _thesis_is_decidable(db, thesis):
        return {"status": "skipped", "reason": "not_publishable"}
    token = settings.telegram_bot_token
    chat_id = settings.telegram_chat_id
    if not settings.telegram_enabled or not token or not chat_id:
        return {
            "status": "not_configured",
            "error": "Telegram approval requires TELEGRAM_ENABLED, TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID",
        }
    from app.services.owner_destination import NOT_OWNER_ERROR, may_use_global_destination

    # TELEGRAM_CHAT_ID es el chat del propietario: la tesis de otra cuenta no
    # se manda alli (ni se aprueba desde alli).
    if not may_use_global_destination(db, getattr(thesis, "tenant_id", None), settings):
        return {"status": "not_configured", "error": NOT_OWNER_ERROR}
    text = build_approval_text(
        ticker, thesis.version, thesis.status, thesis.executive_summary
    )
    endpoint = f"{settings.telegram_api_base_url.rstrip('/')}/bot{token}/sendMessage"
    try:
        with httpx.Client(timeout=settings.telegram_timeout_seconds) as client:
            response = client.post(
                endpoint, json=build_approval_payload(thesis.id, text, chat_id)
            )
            response.raise_for_status()
    except Exception as exc:
        return {"status": "failed", "error": redact_secrets(f"{type(exc).__name__}: {exc}")}
    upsert_approval_section(db, thesis, SECTION_PENDING, note="Mensaje enviado.")
    db.commit()
    return {"status": "delivered", "thesis_id": thesis.id}


def maybe_request_thesis_approval(
    db: Session, thesis: ThesisVersion, ticker: str
) -> dict | None:
    """Hook best-effort tras generar tesis. Nunca lanza."""
    try:
        settings = get_settings()
        if not getattr(settings, "telegram_approval_enabled", False):
            return None
        result = send_thesis_approval_request(db, thesis, ticker, settings)
        return result if result.get("status") == "delivered" else None
    except Exception:
        return None


def read_offset(state_path: str | Path) -> int:
    """Lee el offset persistido de getUpdates. 0 si falta o es corrupto."""
    try:
        raw = Path(state_path).read_text(encoding="utf-8").strip()
    except OSError:
        return 0
    return int(raw) if raw.isdigit() else 0


def write_offset(state_path: str | Path, offset: int) -> None:
    path = Path(state_path)
    if path.parent and str(path.parent) not in {"", "."}:
        path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(int(offset)), encoding="utf-8")


def _answer_callback(
    client: httpx.Client,
    base_url: str,
    token: str,
    callback_query_id: object,
    text: str,
) -> None:
    if not isinstance(callback_query_id, str) or not callback_query_id:
        return
    # nosemgrep: gerarai-broad-except-pass -- answerCallbackQuery de Telegram es cosmetico (quita el spinner); la decision ya se guardo
    try:
        response = client.post(
            f"{base_url}/bot{token}/answerCallbackQuery",
            json={"callback_query_id": callback_query_id, "text": text[:190]},
        )
        response.raise_for_status()
    except Exception:
        pass


def poll_telegram_approvals_once(
    db: Session,
    settings=None,
    state_path: str | Path | None = None,
) -> dict:
    """Una pasada getUpdates: procesa callbacks y persiste el offset.

    Devuelve ``{"status", "processed", "approved", "rejected", "skipped",
    "last_update_id"}``. Con flag apagado o sin credenciales no toca red.
    Los callbacks inválidos o sobre tesis inexistentes se cuentan como
    ``skipped`` sin abortar la pasada.
    """
    settings = settings or get_settings()
    if not getattr(settings, "telegram_approval_enabled", False):
        return {
            "status": "disabled",
            "processed": 0,
            "approved": 0,
            "rejected": 0,
            "skipped": 0,
            "last_update_id": None,
        }
    token = settings.telegram_bot_token
    chat_id = settings.telegram_chat_id
    if not settings.telegram_enabled or not token or not chat_id:
        return {
            "status": "not_configured",
            "processed": 0,
            "approved": 0,
            "rejected": 0,
            "skipped": 0,
            "last_update_id": None,
        }
    path = state_path or settings.telegram_approval_state_path
    offset = read_offset(path)
    base_url = settings.telegram_api_base_url.rstrip("/")
    result: dict = {
        "status": "ok",
        "processed": 0,
        "approved": 0,
        "rejected": 0,
        "skipped": 0,
        "last_update_id": None,
    }
    try:
        with httpx.Client(timeout=settings.telegram_timeout_seconds) as client:
            response = client.get(
                f"{base_url}/bot{token}/getUpdates",
                params={
                    "offset": offset,
                    "timeout": 0,
                    "allowed_updates": ["callback_query"],
                },
            )
            response.raise_for_status()
            payload = response.json()
            updates = payload.get("result") if isinstance(payload, dict) else None
            if not isinstance(updates, list):
                updates = []
            max_update_id: int | None = None
            for update in updates:
                if not isinstance(update, dict) or not isinstance(
                    update.get("update_id"), int
                ):
                    continue
                max_update_id = update["update_id"]
                query = update.get("callback_query")
                parsed = (
                    parse_approval_callback(query.get("data"))
                    if isinstance(query, dict)
                    else None
                )
                if parsed is None:
                    result["skipped"] += 1
                    continue
                try:
                    apply_approval_decision(
                        db, parsed["thesis_id"], parsed["decision"]
                    )
                except ValueError:
                    result["skipped"] += 1
                else:
                    result["processed"] += 1
                    if parsed["decision"] == DECISION_APPROVE:
                        result["approved"] += 1
                        _answer_callback(
                            client,
                            base_url,
                            token,
                            query.get("id"),
                            "Tesis publicada ✅",
                        )
                    else:
                        result["rejected"] += 1
                        _answer_callback(
                            client,
                            base_url,
                            token,
                            query.get("id"),
                            "Tesis marcada para revisar ✏️",
                        )
            if max_update_id is not None:
                write_offset(path, max_update_id + 1)
                result["last_update_id"] = max_update_id
    except Exception as exc:
        result["status"] = "failed"
        result["error"] = redact_secrets(f"{type(exc).__name__}: {exc}")
    return result
