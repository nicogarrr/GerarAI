"""Internal-file producers and consumers share storage without exposing the manual inbox."""

import re
from pathlib import Path

import pytest
import yaml

from app.core.config import Settings
from app.models.knowledge_rag import KnowledgeRagSource
from app.services.knowledge_rag.ingest import InboxPathError
from app.services.knowledge_rag.internal_exports import registered_file_root


def test_prod_internal_staging_is_shared_and_feature_is_off_by_default():
    compose = Path(__file__).resolve().parents[2] / "docker-compose.prod.yml"
    if not compose.exists():
        pytest.skip("repo-root compose not present in the backend image")
    # Compose merge tags are not used by the settings checked here.
    services = yaml.safe_load(re.sub(r"!(?:reset|override)(?=\s)", "", compose.read_text()))["services"]
    participating = ("backend", "worker", "worker-thesis", "worker-knowledge")
    stage_dirs = set()
    for name in participating:
        service = services[name]
        env = service["environment"]
        assert env["KNOWLEDGE_RAG_ENABLED"] == "${KNOWLEDGE_RAG_ENABLED:-0}"
        assert "duckdb_data:/data" in service["volumes"]
        stage_dirs.add(env["KNOWLEDGE_RAG_EXPORT_DIR"])
    assert stage_dirs == {"/data/knowledge-rag-exports"}
    for name in ("backend", "worker-knowledge"):
        assert "./knowledge-inbox:/data/knowledge-inbox:ro" in services[name]["volumes"]


def test_registered_export_must_match_its_documented_owner_and_digest(tmp_path):
    settings = Settings(_env_file=None, knowledge_rag_export_dir=tmp_path)
    digest = "a" * 64
    row = KnowledgeRagSource(
        tenant_id=7, filename=f"internal-exports/theses/t7/{digest}.md", source_uri="app://theses/T/v1",
        rights="private_use", sha256=digest,
    )
    assert registered_file_root(settings, row) == tmp_path.resolve()
    row.tenant_id = 9
    with pytest.raises(InboxPathError, match="provenance"):
        registered_file_root(settings, row)
