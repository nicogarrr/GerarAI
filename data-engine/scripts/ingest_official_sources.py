"""Descarga, registra e indexa las fuentes oficiales del manifiesto (por pasos).

Por defecto es DRY-RUN: solo imprime el plan. Cada paso es explicito:

    python scripts/ingest_official_sources.py --owner-tenant 2            # plan
    python scripts/ingest_official_sources.py --owner-tenant 2 --fetch    # baja lo que falte al inbox
    python scripts/ingest_official_sources.py --owner-tenant 2 --register # registra en cola (BD)
    python scripts/ingest_official_sources.py --owner-tenant 2 --index    # embeddings + Qdrant

Reglas: solo entradas ``policy=ingest`` del manifiesto (las ``link_only`` no se
descargan nunca); solo https; robots.txt respetado; 1 peticion por segundo por
host; el tipo de contenido debe coincidir con la extension del manifiesto; nada
se sobrescribe. ``--index`` NO exige ``knowledge_rag_enabled`` y no lo cambia: el
flag gobierna la recuperacion en el chat, no esta herramienta puntual. Escribe en
la coleccion de ``knowledge_rag_collection`` (haz backup/snapshot antes si ya hay datos).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.robotparser
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.knowledge_rag.official_sources import (  # noqa: E402
    OfficialEntry,
    entry_from_manifest,
    ingest_official_sources,
    load_manifest,
    tenant_for,
)

MANIFEST = Path(__file__).resolve().parent.parent / "evals" / "rag" / "official_sources_v1.json"
USER_AGENT = "GerarAI-knowledge-ingest/1.0 (public official sources only)"
CONTENT_TYPES = {".pdf": ("application/pdf",), ".html": ("text/html", "application/xhtml+xml")}
MAX_BYTES = 60 * 1024 * 1024

# http_get(url) -> (status, content_type, body_bytes, location). Sin seguir redirects.
HttpGet = Callable[[str], tuple[int, str, bytes, str]]
RobotsOk = Callable[[str], bool]
MAX_REDIRECTS = 3


def ingest_entries(raw_sources: list[dict]) -> list[OfficialEntry]:
    return [entry_from_manifest(raw) for raw in raw_sources if raw.get("policy") == "ingest"]


def fetch_missing(
    entries: list[OfficialEntry],
    inbox: Path,
    *,
    http_get: HttpGet,
    robots_ok: RobotsOk,
    sleep: Callable[[float], None] = time.sleep,
    delay_s: float = 1.0,
) -> dict[str, list[str]]:
    """Baja a ``inbox`` solo lo que falta. Devuelve ids por resultado.

    Cada salto de redirect se revalida (https, mismo host que el original, robots
    y espaciado de 1 peticion/s por host); cualquier otra cosa falla cerrado.
    """
    result: dict[str, list[str]] = {"fetched": [], "present": [], "refused": [], "failed": []}
    last_host_hit: dict[str, float] = {}
    for entry in entries:
        target = inbox / entry.inbox_filename
        if target.exists():
            result["present"].append(entry.id)
            continue
        suffix = Path(entry.inbox_filename).suffix.lower()
        origin_host = urlparse(entry.meta.source_uri).hostname
        url = entry.meta.source_uri
        outcome = "failed"
        for _hop in range(MAX_REDIRECTS + 1):
            parsed = urlparse(url)
            if (
                parsed.scheme != "https"
                or suffix not in CONTENT_TYPES
                or parsed.hostname != origin_host
                or not robots_ok(url)
            ):
                outcome = "refused"
                break
            wait = delay_s - (time.monotonic() - last_host_hit.get(parsed.hostname or "", -1e9))
            if wait > 0:
                sleep(wait)
            last_host_hit[parsed.hostname or ""] = time.monotonic()
            status, content_type, body, location = http_get(url)
            if status in (301, 302, 303, 307, 308) and location:
                url = urljoin(url, location)
                continue
            ctype = content_type.split(";")[0].strip().lower()
            if status == 200 and ctype in CONTENT_TYPES[suffix] and body and len(body) <= MAX_BYTES:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)
                outcome = "fetched"
            break
        result[outcome].append(entry.id)
    return result


def index_pending(db, entries: list[OfficialEntry], inbox: Path, *, index_fn, max_mb: int) -> dict[str, list]:
    """Indexa las fuentes en cola de ``entries`` (publicas y privadas) y avisa de las que no.

    La consulta es explicita (uri + estado) con ``include_all_tenants``; cada fuente se
    indexa con ``db.info["tenant_id"]`` de su propio dueno (None = publica).
    """
    from sqlalchemy import select

    from app.models.knowledge_rag import SOURCE_STATUS_QUEUED, KnowledgeRagSource
    from app.services.knowledge_rag.ingest import resolve_inbox_path

    wanted = {e.meta.source_uri: e for e in entries}
    queued = db.scalars(
        select(KnowledgeRagSource)
        .where(
            KnowledgeRagSource.status == SOURCE_STATUS_QUEUED, KnowledgeRagSource.source_uri.in_(list(wanted))
        )
        .execution_options(include_all_tenants=True)
    ).all()
    indexed, errors = [], []
    seen: set[str] = set()
    for source in list(queued):
        seen.add(source.source_uri)
        if source.tenant_id is None:
            db.info.pop("tenant_id", None)
        else:
            db.info["tenant_id"] = source.tenant_id
        try:
            path = resolve_inbox_path(inbox, source.filename, max_mb)
            indexed.append({"source_id": source.id, "title": source.title, **index_fn(db, source.id, path)})
        except Exception as exc:  # noqa: BLE001 - se informa por fuente, no se esconde
            db.rollback()
            errors.append({"source_id": source.id, "title": source.title, "error": type(exc).__name__})
    db.info.pop("tenant_id", None)
    from app.models.knowledge_rag import SOURCE_STATUS_INDEXED

    done = set(
        db.scalars(
            select(KnowledgeRagSource.source_uri)
            .where(
                KnowledgeRagSource.status == SOURCE_STATUS_INDEXED,
                KnowledgeRagSource.source_uri.in_(list(wanted)),
            )
            .execution_options(include_all_tenants=True)
        ).all()
    )
    not_queued = sorted(e.id for uri, e in wanted.items() if uri not in seen and uri not in done)
    return {"indexed": indexed, "errors": errors, "not_in_queue": not_queued}


def _real_http_get(url: str) -> tuple[int, str, bytes, str]:
    import httpx

    with httpx.stream(
        "GET", url, headers={"User-Agent": USER_AGENT}, timeout=30.0, follow_redirects=False
    ) as response:
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > MAX_BYTES:  # corta al pasar el tope: no se baja todo a memoria
                break
        return (
            response.status_code,
            response.headers.get("content-type", ""),
            bytes(body),
            response.headers.get("location", ""),
        )


def _real_robots_ok(url: str) -> bool:
    import httpx

    parsed = urlparse(url)
    parser = urllib.robotparser.RobotFileParser()
    try:
        response = httpx.get(
            f"{parsed.scheme}://{parsed.netloc}/robots.txt",
            headers={"User-Agent": USER_AGENT},
            timeout=15.0,
            follow_redirects=False,
        )
    except httpx.HTTPError:
        return False  # sin robots verificable no se descarga
    if response.status_code == 404:
        return True
    if response.status_code != 200:
        return False
    parser.parse(response.text.splitlines())
    return parser.can_fetch(USER_AGENT, url)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--owner-tenant", type=int, required=True, help="Tenant dueno de lo private_use (CNMV)"
    )
    parser.add_argument("--inbox", default="", help="Por defecto knowledge_rag_inbox_dir")
    parser.add_argument("--only", default="", help="ids separados por comas")
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--index", action="store_true")
    args = parser.parse_args()

    from app.core.config import get_settings

    settings = get_settings()
    inbox = Path(args.inbox) if args.inbox else settings.knowledge_rag_inbox_dir
    raws = load_manifest(MANIFEST)
    only = {item.strip() for item in args.only.split(",") if item.strip()}
    if only:
        raws = [raw for raw in raws if raw["id"] in only]
    entries = ingest_entries(raws)
    plan = [
        {
            "id": e.id,
            "uri": e.meta.source_uri,
            "rights": e.rights,
            "tenant": tenant_for(e, args.owner_tenant),
            "file": e.inbox_filename,
            "in_inbox": (inbox / e.inbox_filename).exists(),
        }
        for e in entries
    ]
    failed = False
    out: dict = {
        "dry_run": not (args.fetch or args.register or args.index),
        "skipped_link_only": [r["id"] for r in raws if r.get("policy") != "ingest"],
        "plan": plan,
    }
    if args.fetch:
        out["fetch"] = fetch_missing(entries, inbox, http_get=_real_http_get, robots_ok=_real_robots_ok)
    if args.register or args.index:
        from app.core.database import SessionLocal

        db = SessionLocal()
        try:
            if args.register:
                report = ingest_official_sources(
                    db, raw_sources=raws, inbox=inbox, owner_tenant_id=args.owner_tenant
                )
                out["register"] = report.__dict__
            if args.index:
                from app.services.knowledge_rag import runtime
                from app.services.knowledge_rag.ingest import index_source

                store = runtime.make_store(settings)
                embedder = runtime.make_embedder(settings)
                extractor = runtime.make_extractor(settings)
                counter = runtime.make_counter(settings.knowledge_rag_dense_model)
                config = runtime.chunk_config(settings)

                def index_fn(session, source_id, path):
                    return index_source(
                        session,
                        source_id,
                        path=path,
                        store=store,
                        embedder=embedder,
                        extractor=extractor,
                        counter=counter,
                        config=config,
                    )

                out["index"] = index_pending(
                    db, entries, inbox, index_fn=index_fn, max_mb=settings.knowledge_rag_max_file_mb
                )
                if out["index"]["errors"] or out["index"]["not_in_queue"]:
                    failed = True
        finally:
            db.close()
    if "fetch" in out and (out["fetch"]["refused"] or out["fetch"]["failed"]):
        failed = True
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
