"""RM-01: la rama HTTP de DailyResearchWorkflow sigue la política de
POST /api/news/ingest — bajo autenticación ordinaria la ingesta es
privada del tenant (is_public=False, fuente forzada a «manual», tanda
acotada ANTES de abrir el run); nunca publica entre tenants con el
default del servicio.
"""

from sqlalchemy import select

import main
from app.core.database import SessionLocal, init_db
from app.models import NewsEvent, WorkflowRun
from tests.auth_helpers import csrf_client

client = csrf_client(main.app)


def _news_rows() -> list[NewsEvent]:
    db = SessionLocal()
    try:
        return list(db.scalars(select(NewsEvent)).all())
    finally:
        db.close()


def _runs() -> list[WorkflowRun]:
    db = SessionLocal()
    try:
        return list(db.scalars(
            select(WorkflowRun).where(WorkflowRun.workflow_name == "DailyResearchWorkflow")
        ).all())
    finally:
        db.close()


def test_workflow_http_ingiere_privado_para_cuenta_ordinaria():
    init_db()
    marker = "rm01v3-workflow-privado"
    response = client.post(
        "/api/workflows/DailyResearchWorkflow/run",
        json={
            "params": {
                "news_items": [{
                    "title": f"Titular inyectado {marker}",
                    "text": "Texto enviado por la petición HTTP.",
                    # La petición intenta suplantar una fuente pública.
                    "source": "SEC",
                    "url": f"https://example.com/{marker}",
                }],
                "source": "SEC",
            },
        },
    )
    assert response.status_code == 200, response.text
    rows = [row for row in _news_rows() if marker in (row.title or "")]
    assert len(rows) == 1
    # Privada: el marcador público apagado y la fuente forzada a manual
    # (sin suplantación de SEC aunque la petición lo pidiera).
    assert (rows[0].metadata_ or {}).get("public") is False
    assert rows[0].source == "manual"


def test_workflow_http_acota_la_tanda_sin_dejar_run():
    """La tanda se valida ANTES de open_envelope: el 422 no deja un run
    «running» colgado que la repetición idempotente devolvería."""
    init_db()
    before = len(_runs())
    response = client.post(
        "/api/workflows/DailyResearchWorkflow/run",
        json={
            "params": {
                "news_items": [
                    {"title": f"Tanda {i}", "text": "x", "url": f"https://example.com/tanda-{i}"}
                    for i in range(21)
                ],
            },
        },
    )
    assert response.status_code == 422, response.text
    assert len(_runs()) == before
