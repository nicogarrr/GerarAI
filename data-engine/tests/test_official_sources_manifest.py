"""Manifiesto del corpus RAG de fuentes oficiales: derechos coherentes con la politica.

No ingiere nada. Garantiza que cada fuente declara la base de su licencia, que
solo se ingiere lo que la licencia permite y que lo demas queda como enlace.
"""
import json
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import pytest

from app.services.knowledge_rag.domain import DocType, SourceMetadata

MANIFEST = Path(__file__).resolve().parents[1] / "evals" / "rag" / "official_sources_v1.json"
AREAS = {"acciones", "fondos", "derivados", "bróker y margen", "fiscalidad"}
INGESTABLE_RIGHTS = {"public_domain", "open_license", "private_use"}


def _sources():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))["sources"]


def test_ids_and_uris_are_unique_https():
    sources = _sources()
    assert len({s["id"] for s in sources}) == len(sources)
    assert len({s["source_uri"] for s in sources}) == len(sources)
    for s in sources:
        assert urlparse(s["source_uri"]).scheme == "https", s["id"]
        assert urlparse(s["license_basis_url"]).scheme == "https", s["id"]


@pytest.mark.parametrize("source", _sources(), ids=lambda s: s["id"])
def test_each_source_is_valid_and_consistent(source):
    assert source["area"] in AREAS
    assert date.fromisoformat(source["retrieved_on"])
    assert source["license_basis_note"].strip()
    SourceMetadata(
        title=source["title"], source_uri=source["source_uri"], language=source["language"],
        doc_type=DocType(source["doc_type"]), rights=source["rights"], author=source.get("author"),
    ).validate()
    if source["policy"] == "ingest":
        assert source["rights"] in INGESTABLE_RIGHTS
        assert source["inbox_filename"].startswith("official/")
    else:
        assert source["policy"] == "link_only"
        assert source["rights"] == "unknown"
        assert "inbox_filename" not in source
        assert source["summary_status"] == "pending"


def test_aeat_conditions_cite_source_and_date():
    for s in _sources():
        if s["id"].startswith("aeat-"):
            joined = " ".join(s["conditions"]).lower()
            assert "citar la fuente" in joined and "fecha" in joined


def test_cnmv_stays_private_and_faithful():
    cnmv = [s for s in _sources() if s["id"].startswith("cnmv-")]
    assert cnmv
    for s in cnmv:
        assert s["rights"] == "private_use"
        assert any("fiel" in c.lower() for c in s["conditions"])


def test_link_only_hosts_are_never_ingested():
    for s in _sources():
        host = urlparse(s["source_uri"]).hostname or ""
        if host.endswith(("finra.org", "theocc.com", "interactivebrokers.com")):
            assert s["policy"] == "link_only", s["id"]


_HOST_RIGHTS = {
    "investor.gov": "public_domain",
    "irs.gov": "public_domain",
    "agenciatributaria.gob.es": "open_license",
    "cnmv.es": "private_use",
}


def test_license_is_tied_to_host():
    # Cada host solo puede declarar su derecho conocido; un cambio de licencia
    # (p. ej. public_domain -> open_license) debe fallar aqui.
    for s in _sources():
        host = urlparse(s["source_uri"]).hostname or ""
        if s["policy"] == "ingest":
            known = [h for h in _HOST_RIGHTS if host == h or host.endswith("." + h)]
            assert len(known) == 1, s["id"]
            assert s["rights"] == _HOST_RIGHTS[known[0]], s["id"]


def test_investor_gov_entries_cite_sec_evidence_and_attribution():
    entries = [s for s in _sources() if urlparse(s["source_uri"]).hostname.endswith("investor.gov")]
    assert len(entries) == 9
    for s in entries:
        assert s["license_basis_url"] == "https://www.sec.gov/about/privacy-information", s["id"]
        assert s["author"] == "SEC OIEA", s["id"]
        assert any("SEC" in c and "OIEA" in c for c in s["conditions"]), s["id"]
        assert "inferencia" in s["license_basis_note"].lower(), s["id"]
        note = s["license_basis_note"].lower()
        assert "asistente (instinct) de nico" in note and "no por una decision directa de nico" in note, s["id"]
        assert "responsable del proyecto" not in note, s["id"]
